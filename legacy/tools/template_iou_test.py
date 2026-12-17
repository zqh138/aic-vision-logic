#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模板匹配验证：用平台自己的缺陷纹理做模板库，匹配真实相机图。

方法：
  1. 相机图里取白盘内最暗的像素（缺陷墨迹），裁外接框，归一化到 64x64；
  2. 模板纹理同样取黑像素、归一化到 64x64；
  3. 两边各膨胀 3x3 后算 IoU，取最高分的模板类别。

用法：
    python3 tools/template_iou_test.py

留出泛化测试（下一步）：
  模板库只取时间戳早于某个截止时刻的纹理（文件名含 _YYYYMMDD_HHMMSS_），
  用截止时刻之后的相机图测试；标签来自同一轮 FailureImages 的纹理名。
"""
import cv2, numpy as np, glob, os, re, json, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))   # legacy/tools -> 竞赛开发
TEX_DIR = os.path.join(ROOT, '真实纹理')
SAMPLE_DIR = os.path.join(ROOT, '真实样本')
LABELS = os.path.join(SAMPLE_DIR, 'labels.json')


def type_of(name):
    m = re.search(r'defect_(\w+?)_\d{8}_', name)
    return m.group(1) if m else ''


def class_of(kind):
    if kind.startswith('hollow'): return '孔洞'
    if kind.startswith('solid'): return '污渍'
    if kind.startswith('curve'): return '划痕'
    if kind.startswith('angle'): return '破损'
    return '?'


def camera_mark(path):
    g = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    _, bw = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return None
    disc = max(cnts, key=cv2.contourArea)
    (x, y), r = cv2.minEnclosingCircle(disc)
    mask = np.zeros(g.shape, np.uint8)
    cv2.circle(mask, (int(x), int(y)), int(r * 0.92), 255, -1)
    dark = ((g < 100) & (mask > 0)).astype(np.uint8) * 255
    n, lab, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    keep = np.zeros_like(dark)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= 30:
            keep[lab == i] = 255
    return keep


def template_mark(path):
    g = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    return ((g < 128).astype(np.uint8)) * 255


def norm(mask, size=64):
    ys, xs = np.where(mask > 0)
    if len(ys) == 0:
        return np.zeros((size, size), np.uint8)
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = crop.shape
    s = (size - 8) / max(h, w)
    r = cv2.resize(crop, (max(1, int(round(w * s))), max(1, int(round(h * s)))),
                   interpolation=cv2.INTER_NEAREST)
    out = np.zeros((size, size), np.uint8)
    y0 = (size - r.shape[0]) // 2
    x0 = (size - r.shape[1]) // 2
    out[y0:y0 + r.shape[0], x0:x0 + r.shape[1]] = r
    return out


K = np.ones((3, 3), np.uint8)


def iou(a, b):
    da = cv2.dilate((a > 0).astype(np.uint8), K)
    db = cv2.dilate((b > 0).astype(np.uint8), K)
    inter = np.count_nonzero(da & db)
    union = np.count_nonzero(da | db)
    return inter / max(union, 1)


def main():
    bank = []
    for p in glob.glob(os.path.join(TEX_DIR, 'defect_*.png')):
        bank.append((type_of(os.path.basename(p)), norm(template_mark(p))))
    if not bank:
        sys.exit(f'模板库为空：{TEX_DIR}')
    labels = json.load(open(LABELS, encoding='utf-8')) if os.path.exists(LABELS) else {}
    ok = 0
    for p in sorted(glob.glob(os.path.join(SAMPLE_DIR, '*.png'))):
        name = os.path.basename(p)
        truth = labels.get(name, '?')
        m = norm(camera_mark(p))
        scored = sorted(((iou(m, t), k) for k, t in bank), reverse=True)
        pred = class_of(scored[0][1])
        good = pred == truth
        ok += good
        print('%-32s truth=%-4s pred=%-4s %s  top3=%s' % (
            name, truth, pred, 'OK' if good else 'WRONG',
            ', '.join('%s:%.2f' % (k, s) for s, k in scored[:3])))
    print('\n模板 IoU：%d/%d' % (ok, len(glob.glob(os.path.join(SAMPLE_DIR, '*.png')))))


if __name__ == '__main__':
    main()
