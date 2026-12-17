#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
train_cnn.py —— 用"平台生成器的逐行移植"在线造数据，训练缺陷分类 CNN，导出 numpy 权重。

开发机专用（需要 PyTorch）；部署端只需要 classifier.py + model/defect_cnn.npz（numpy 推理）。

数据：每个样本 = vnp_defects.generate(随机形态) -> 成像扰动 -> 与真机同一条预处理。
  成像扰动只模拟"相机 -> 纹理坐标系"这一步真实存在的误差（真机 73 张实测 IoU 0.84~0.99）：
    亚像素平移/缩放（±1.5px / ±1.2%）、轻微模糊 + 随机阈值（线条变粗/变细 ±1px）、
    20% 样本按 1000x1000 纹理生成再缩到 512（平台代码默认尺寸，防止场景参数变化）。
  不做旋转/翻转：平台生成器方向固定，旋转反而会把 ⌟ 与方框角、Λ 与 ▽ 搞混。

用法：
    python3 train_cnn.py                       # 训练并导出 model/defect_cnn.npz
    python3 train_cnn.py --steps 6000 --batch 96
"""
import argparse
import math
import os
import time

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

import vnp_defects as V
from classifier import NET_IN, ink_to_input

HERE = os.path.dirname(os.path.abspath(__file__))
CHANNELS = [16, 32, 64, 64, 128, 128]
POOL = [True, True, True, True, False, False]


def plate_mask():
    a = math.pi / 16 + np.arange(16) * math.pi / 8
    poly = np.c_[V.TEX_C[0] + V.DISC_R_TEX * np.cos(a), V.TEX_C[1] + V.DISC_R_TEX * np.sin(a)]
    m = cv2.fillPoly(np.zeros((V.TEX, V.TEX), np.uint8), [np.round(poly).astype(np.int32)], 1)
    return cv2.erode(m, np.ones((5, 5), np.uint8))


PLATE = plate_mask()


def degrade(ink, rng):
    """模拟相机成像 + 归一化引入的误差，返回 512 掩码 0/1"""
    f = ink.astype(np.float32)
    s = 1.0 + rng.uniform(-0.012, 0.012)
    tx, ty = rng.uniform(-1.5, 1.5, 2)
    c = V.TEX / 2.0
    A = np.float32([[s, 0, (1 - s) * c + tx], [0, s, (1 - s) * c + ty]])
    f = cv2.warpAffine(f, A, (V.TEX, V.TEX), flags=cv2.INTER_LINEAR)
    sig = rng.uniform(0.0, 0.9)
    if sig > 0.15:
        f = cv2.GaussianBlur(f, (0, 0), sig)
    out = (f > rng.uniform(0.3, 0.65)).astype(np.uint8)
    if rng.random() < 0.1:                                   # 零星噪点（防御性）
        for _ in range(int(rng.integers(1, 4))):
            x, y = rng.integers(20, V.TEX - 20, 2)
            r = int(rng.integers(0, 2))
            out[y - r:y + r + 1, x - r:x + r + 1] = 1
    return out & PLATE


def sample(rng, rnd):
    t = int(rng.integers(0, 12))
    if rng.random() < 0.2:
        big, _ = V.generate(t, rnd, size=1000)
        ink = (cv2.resize(big.astype(np.float32), (V.TEX, V.TEX), interpolation=cv2.INTER_AREA) > 0.35)
        ink = ink.astype(np.uint8)
    else:
        ink, _ = V.generate(t, rnd)
    return ink_to_input(degrade(ink, rng)), t


class Stream(torch.utils.data.IterableDataset):
    def __init__(self, seed):
        self.seed = seed

    def __iter__(self):
        wi = torch.utils.data.get_worker_info()
        sd = self.seed * 1000 + (wi.id if wi else 0)
        rng = np.random.default_rng(sd)
        rnd = V.NetRandom(sd + 7)
        while True:
            x, t = sample(rng, rnd)
            yield torch.from_numpy(x)[None], t


class Net(nn.Module):
    def __init__(self):
        super().__init__()
        layers, c = [], 1
        for o in CHANNELS:
            layers.append(nn.Sequential(nn.Conv2d(c, o, 3, padding=1, bias=False), nn.BatchNorm2d(o)))
            c = o
        self.convs = nn.ModuleList(layers)
        self.drop = nn.Dropout(0.2)
        self.fc = nn.Linear(c, 12)

    def forward(self, x):
        for m, p in zip(self.convs, POOL):
            x = F.relu(m(x))
            if p:
                x = F.max_pool2d(x, 2)
        return self.fc(self.drop(torch.amax(x, dim=(2, 3))))


def export(net, path, version):
    net = net.cpu().eval()
    d = {'n_conv': np.int64(len(CHANNELS)), 'version': np.str_(version)}
    for i, (seq, p) in enumerate(zip(net.convs, POOL)):
        conv, bn = seq[0], seq[1]
        g = (bn.weight / torch.sqrt(bn.running_var + bn.eps)).detach()
        d[f'w{i}'] = (conv.weight.detach() * g[:, None, None, None]).numpy().astype(np.float32)
        d[f'b{i}'] = (bn.bias - bn.running_mean * g).detach().numpy().astype(np.float32)
        d[f'pool{i}'] = np.bool_(p)
    d['fc_w'] = net.fc.weight.detach().numpy().astype(np.float32)
    d['fc_b'] = net.fc.bias.detach().numpy().astype(np.float32)
    np.savez_compressed(path, **d)


def fixed_val(n_per, seed):
    rng = np.random.default_rng(seed)
    rnd = V.NetRandom(seed + 1)
    X, Y = [], []
    for t in range(12):
        for _ in range(n_per):
            ink, _ = V.generate(t, rnd)
            X.append(ink_to_input(degrade(ink, rng)))
            Y.append(t)
    return torch.from_numpy(np.stack(X))[:, None], torch.tensor(Y)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--steps', type=int, default=5000)
    ap.add_argument('--batch', type=int, default=96)
    ap.add_argument('--lr', type=float, default=2e-3)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--out', default=os.path.join(HERE, 'model', 'defect_cnn.npz'))
    args = ap.parse_args()
    torch.manual_seed(args.seed)
    dev = 'mps' if torch.backends.mps.is_available() else 'cpu'
    net = Net().to(dev)
    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=args.lr, total_steps=args.steps, pct_start=0.1)
    dl = torch.utils.data.DataLoader(Stream(args.seed), batch_size=args.batch, num_workers=args.workers,
                                     persistent_workers=True, prefetch_factor=4)
    Xv, Yv = fixed_val(40, 999)
    t0, run = time.time(), 0.0
    for step, (x, y) in enumerate(dl, 1):
        net.train()
        loss = F.cross_entropy(net(x.to(dev)), y.to(dev), label_smoothing=0.02)
        opt.zero_grad()
        loss.backward()
        opt.step()
        sched.step()
        run = 0.98 * run + 0.02 * loss.item() if step > 1 else loss.item()
        if step % 250 == 0 or step == args.steps:
            net.eval()
            with torch.no_grad():
                pv = torch.cat([net(Xv[i:i + 256].to(dev)).argmax(1).cpu() for i in range(0, len(Xv), 256)])
            acc_t = (pv == Yv).float().mean().item()
            acc_c = ((pv // 3) == (Yv // 3)).float().mean().item()
            print(f'step {step:5d}  loss {run:.4f}  val 形态 {acc_t*100:.2f}%  类别 {acc_c*100:.2f}%  '
                  f'{(time.time()-t0)/60:.1f} min', flush=True)
        if step >= args.steps:
            break
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    export(net, args.out, time.strftime('%Y%m%d_%H%M%S'))
    print('权重已导出 ->', args.out)


if __name__ == '__main__':
    main()
