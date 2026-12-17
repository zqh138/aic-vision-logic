#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""定点补测：把平台生成的所有 angle_* 缺陷纹理合成到白盘上，跑分类器。

用法：
    python3 tools/angle_composite_test.py

目的：真机相机图里 angle_obtuse 的描边被抗锯齿磨平，规则法容易判成划痕。
这里用平台的原始纹理（二值、无相机退化）单独验证“形状本身”是否可判。
"""
import cv2, numpy as np, glob, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))   # legacy/tools -> 竞赛开发
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "legacy"))
import classifier_rules as classifier   # v1 规则法（已退役）

R, CAN = 225, 700
TEX = os.path.join(ROOT, '真实纹理', 'defect_angle_*.png')


def make_disc(path):
    tex = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    img = np.full((CAN, CAN, 3), 40, np.uint8)
    c = CAN // 2
    cv2.circle(img, (c, c), R, (255, 255, 255), -1)
    tex_r = cv2.resize(tex, (2 * R, 2 * R), interpolation=cv2.INTER_AREA)
    disc = np.zeros((2 * R, 2 * R), np.uint8)
    cv2.circle(disc, (R, R), R, 1, -1)
    m = ((tex_r < 128).astype(np.uint8)) & disc
    img[c - R:c + R, c - R:c + R][m > 0] = (0, 0, 0)
    return img


def main():
    files = sorted(glob.glob(TEX))
    if not files:
        sys.exit(f'没找到纹理：{TEX}')
    ok = 0
    by_type = {}
    for p in files:
        kind = re.search(r'defect_(angle_\w+)_', os.path.basename(p)).group(1)
        cls, info = classifier.analyze(make_disc(p))
        good = cls == '破损'
        ok += good
        by_type.setdefault(kind, [0, 0])
        by_type[kind][0] += good
        by_type[kind][1] += 1
        print('%-45s -> %-4s %s' % (os.path.basename(p), cls, 'OK' if good else 'WRONG'))
    print('\nangle 纹理判为破损：%d/%d' % (ok, len(files)))
    for k, (a, n) in sorted(by_type.items()):
        print('  %-14s %d/%d' % (k, a, n))


if __name__ == '__main__':
    main()
