#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gen_dataset.py —— 生成带标签的缺陷样本集，用于离线评估视觉算法（不依赖平台授权）。

渲染逻辑全部在 defect_render.py（与假平台共用同一实现，保证"离线评估的图"和
"联调时相机给的图"是一套画法）。13 种形态 / 4 类缺陷，见 defect_render 的说明。

每张图随机化：标记位置/大小/旋转/数量、线宽、圆盘位置与半径、亮度对比度、
光照梯度、模糊、噪声 —— 对应赛场"不允许外接光源"下的成像波动。

用法：
    python3 gen_dataset.py --per-type 20 --out dataset
    python3 gen_dataset.py --per-type 20 --out dataset_hard --hard    # 低对比/强噪声压力集
"""
import argparse
import json
import os

import cv2

from defect_render import LABELS, make_image


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--per-type', type=int, default=20)
    ap.add_argument('--out', default='dataset')
    ap.add_argument('--seed', type=int, default=20261017)
    ap.add_argument('--hard', action='store_true', help='低对比/强噪声/强模糊的压力集')
    args = ap.parse_args()

    import numpy as np
    rng = np.random.default_rng(args.seed)
    n = 0
    for kind, cls in LABELS.items():
        d = os.path.join(args.out, cls)
        os.makedirs(d, exist_ok=True)
        for i in range(args.per_type):
            cv2.imwrite(os.path.join(d, f'{kind}_{i:03d}.png'), make_image(kind, rng, hard=args.hard))
            n += 1
    with open(os.path.join(args.out, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump({'per_type': args.per_type, 'types': LABELS, 'count': n,
                   'hard': args.hard, 'seed': args.seed}, f, ensure_ascii=False, indent=2)
    print(f'已生成 {n} 张样本 -> {args.out}/  ({len(LABELS)} 种形态 / 4 类)')


if __name__ == '__main__':
    main()
