#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
train_national_cnn.py —— 训练国赛多标签缺陷分类 CNN（4 类独立 Sigmoid），导出纯 numpy 权重。

输入：national_classifier.normalize_disc 产出的 3 通道 128×128 归一化图
      (Ch0=暗像素掩码, Ch1=内部破损亮块, Ch2=外缘缺失缺口)
输出：4 维 logits（BCEWithLogitsLoss），对应 [缺失, 破损, 划痕, 脏污]，
      天然支持单一及 2/3/4 种组合缺陷（4-bit 掩码 1..15）。

用法：
    python3 train_national_cnn.py
    python3 train_national_cnn.py --samples 6000 --epochs 30
"""
import argparse
import concurrent.futures
import os
import time

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from national_classifier import NET_IN, features_to_net_input, normalize_disc
from national_defects import NAT_BITS, generate_national_disc

HERE = os.path.dirname(os.path.abspath(__file__))
CHANNELS = [16, 32, 64, 64, 96, 128]
POOL = [True, True, True, True, False, False]


def _make_chunk(args):
    n, seed = args
    rng = np.random.default_rng(seed)
    X = np.empty((n, 3, NET_IN, NET_IN), dtype=np.float32)
    Y = np.empty((n, 4), dtype=np.float32)
    for i in range(n):
        mask = (i % 15) + 1
        domain = 'render' if rng.random() < 0.30 else 'camera'
        bgr, mask = generate_national_disc(mask, rng=rng, domain=domain)
        if rng.random() < 0.45:
            scale = float(rng.uniform(0.70, 1.30))
            sz = int(round(512 * scale))
            bgr = cv2.resize(bgr, (sz, sz), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
        _, x512, _ = normalize_disc(bgr)
        X[i] = features_to_net_input(x512)
        Y[i] = [1.0 if (mask & b) else 0.0 for b in NAT_BITS]
    return X, Y


class MultiLabelNet(nn.Module):
    def __init__(self):
        super().__init__()
        layers, c = [], 3
        for o in CHANNELS:
            layers.append(nn.Sequential(nn.Conv2d(c, o, 3, padding=1, bias=False), nn.BatchNorm2d(o)))
            c = o
        self.convs = nn.ModuleList(layers)
        self.drop = nn.Dropout(0.2)
        self.fc = nn.Linear(c, 4)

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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--samples', type=int, default=4500)
    ap.add_argument('--val-samples', type=int, default=450)
    ap.add_argument('--epochs', type=int, default=28)
    ap.add_argument('--batch', type=int, default=64)
    ap.add_argument('--lr', type=float, default=2e-3)
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 8)
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--out', default=os.path.join(HERE, 'model', 'national_defect_cnn.npz'))
    args = ap.parse_args()
    torch.set_num_threads(os.cpu_count() or 8)

    t0 = time.time()
    print(f'生成国赛训练集 {args.samples} 张 + 验证集 {args.val_samples} 张...', flush=True)
    n_w = max(1, args.workers)
    per = args.samples // n_w
    tasks = [(per if i < n_w - 1 else args.samples - per * (n_w - 1), args.seed * 100 + i) for i in range(n_w)]
    with concurrent.futures.ProcessPoolExecutor(max_workers=n_w) as ex:
        parts = list(ex.map(_make_chunk, tasks))
    Xtr = torch.from_numpy(np.concatenate([p[0] for p in parts], axis=0))
    Ytr = torch.from_numpy(np.concatenate([p[1] for p in parts], axis=0))
    Xv_np, Yv_np = _make_chunk((args.val_samples, 2026))
    Xv, Yv = torch.from_numpy(Xv_np), torch.from_numpy(Yv_np)
    print(f'数据准备完成（{time.time() - t0:.1f}s），开始训练...', flush=True)

    torch.manual_seed(args.seed)
    dev = 'mps' if torch.backends.mps.is_available() else 'cpu'
    net = MultiLabelNet().to(dev)
    ds = torch.utils.data.TensorDataset(Xtr, Ytr)
    dl = torch.utils.data.DataLoader(ds, batch_size=args.batch, shuffle=True)
    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=args.lr, epochs=args.epochs, steps_per_epoch=len(dl))

    best_exact = -1.0
    best_state = None
    for ep in range(1, args.epochs + 1):
        net.train()
        tot_loss = 0.0
        for x, y in dl:
            loss = F.binary_cross_entropy_with_logits(net(x.to(dev)), y.to(dev))
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
            tot_loss += loss.item()
        if ep % 4 == 0 or ep == args.epochs:
            net.eval()
            with torch.no_grad():
                logits = torch.cat([net(Xv[i:i + 128].to(dev)).cpu() for i in range(0, len(Xv), 128)])
            pred = (torch.sigmoid(logits) >= 0.5).float()
            exact = (pred == Yv).all(dim=1).float().mean().item()
            bit_acc = (pred == Yv).float().mean().item()
            print(f'epoch {ep:2d}/{args.epochs}  loss {tot_loss/len(dl):.4f}  val 组合全对 {exact*100:.2f}%  单类 {bit_acc*100:.2f}%', flush=True)
            if exact >= best_exact:
                best_exact = exact
                best_state = {k: v.cpu().clone() for k, v in net.state_dict().items()}

    if best_state is not None:
        net.load_state_dict(best_state)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    export(net, args.out, time.strftime('nat_%Y%m%d_%H%M%S'))
    print(f'国赛权重已导出（最佳 val={best_exact*100:.2f}%，总耗时 {time.time() - t0:.1f}s）-> {args.out}')


if __name__ == '__main__':
    main()
