#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端合成回归：平台生成器移植版造纹理 -> 渲染成与真机同几何的相机图 -> 完整识别流程。

与训练集用不同随机种子，且走"相机图 -> 圆盘检测 -> 反算纹理坐标"整条链路，
所以它同时检验了几何归一化和分类器。

用法：
    python3 tools/eval_synth.py                    # 每种形态 50 张（共 600）
    python3 tools/eval_synth.py --per-type 20 --scale 0.5    # 相机分辨率减半（2048x1500）
    python3 tools/eval_synth.py --tex 1000                   # 平台代码默认 1000x1000 纹理
    python3 tools/eval_synth.py --legacy                     # 对照：v1 规则法
"""
import argparse, os, sys, time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import vnp_defects as V


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--per-type', type=int, default=50)
    ap.add_argument('--seed', type=int, default=20261018)
    ap.add_argument('--scale', type=float, default=1.0, help='相机分辨率相对 4096x3000 的比例')
    ap.add_argument('--tex', type=int, default=512, help='纹理边长（平台场景值 512，代码默认 1000）')
    ap.add_argument('--legacy', action='store_true')
    ap.add_argument('--fail-dir', default=None, help='把错例相机图存到此目录')
    args = ap.parse_args()
    if args.legacy:
        sys.path.insert(0, os.path.join(ROOT, 'legacy'))
        import classifier_rules as C
    else:
        import classifier as C
    rng = np.random.default_rng(args.seed)
    rnd = V.NetRandom(args.seed + 1)
    size = (int(V.CAM_W * args.scale), int(V.CAM_H * args.scale))
    conf = np.zeros((4, 4), int)
    per_type = np.zeros((12, 2), int)
    margins, times, fails = [], [], []
    for t in range(12):
        for i in range(args.per_type):
            ink, meta = V.generate(t, rnd, size=args.tex)
            if args.tex != V.TEX:
                ink = (cv2.resize(ink.astype(np.float32), (V.TEX, V.TEX), interpolation=cv2.INTER_AREA) > 0.35)
            img = V.render_camera(ink.astype(np.uint8), rng, size=size)
            t0 = time.time()
            cls, info = C.analyze(img)
            times.append(time.time() - t0)
            truth = V.CLASS_OF_TYPE[t]
            pred = cls if cls in V.CLASSES else None
            if pred is not None:
                conf[t // 3, V.CLASSES.index(pred)] += 1
            per_type[t] += [pred == truth, 1]
            if not args.legacy and 'class_probs' in info:
                pc = sorted(info['class_probs'], reverse=True)
                margins.append(pc[0] - pc[1])
            if pred != truth:
                fails.append((V.TYPES[t], i, pred, info.get('type', '')))
                if args.fail_dir:
                    os.makedirs(args.fail_dir, exist_ok=True)
                    cv2.imwrite(os.path.join(args.fail_dir, f'{V.TYPES[t]}_{i:03d}_as_{pred}.png'), img)
    n = per_type[:, 1].sum()
    ok = per_type[:, 0].sum()
    print(f'端到端合成（纹理 {args.tex}，相机 {size[0]}x{size[1]}）：{ok}/{n} = {100*ok/n:.2f}%  '
          f'单张平均 {1000*np.mean(times):.0f} ms')
    for t in range(12):
        print(f'  {V.TYPES[t]:16s} {per_type[t,0]}/{per_type[t,1]}')
    print('混淆矩阵（行=真值，列=预测）：' + ' '.join(V.CLASSES))
    for c, row in zip(V.CLASSES, conf):
        print(f'  {c}  ' + ' '.join(f'{v:4d}' for v in row))
    for f in fails[:20]:
        print('  错: %s #%d -> %s %s' % f)
    if margins:
        print(f'类别置信度差 最小 {min(margins):.4f}，1% 分位 {np.percentile(margins, 1):.4f}')


if __name__ == '__main__':
    main()
