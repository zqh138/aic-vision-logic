#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tune_camera.py —— 成像质量检查器，支撑赛题"安装与调试"里"视觉部分调节，图像成像清晰且视野合适"（5 分）。

现场 30 分钟调试里，光圈/焦距/曝光是凭肉眼调；本工具把"清晰、曝光合适、视野合适"
变成可量化指标，给出**明确的调节方向**，避免反复试错。

检查项：
    1) 圆盘能否稳定检出（Otsu + 最大连通域 + 圆拟合）—— 决定后续所有算法是否可用
    2) 曝光：亮区/背景灰度与饱和像素比例（过曝会让缺陷细节丢失，欠曝会抬噪声）
    3) 清晰度：拉普拉斯方差（对焦是否实）；再用缺陷区域的边缘梯度做局部确认
    4) 视野：圆盘在画面中的占比与四周留白（太小浪费分辨率，太满可能裁掉边缘缺陷）
    5) 缺陷对比度：圆盘内墨迹与底色的灰度差（直接决定识别余量）

用法：
    python3 tune_camera.py 图片.png
    python3 tune_camera.py received_images/          # 目录：批量统计
    python3 tune_camera.py 图片.png --json           # 只输出 JSON（便于脚本判读）
"""
import argparse
import glob
import json
import os
import sys

import cv2
import numpy as np

# 阈值。注意：清晰度（拉普拉斯方差）**强烈依赖相机与噪声水平**——
# 合成图干净所以数值低，真实相机有传感器噪声所以数值高，不存在通用绝对阈值。
# 现场正确做法（二选一）：
#   a) 先拍一张"对焦良好"的图，用 --reference 指定为基准，之后按相对比例判断；
#   b) 用 --min-lap 显式指定本机可接受的下限（先用 a) 摸清本机量级）。
TH = {
    'laplacian_good': 100.0,     # 相对基准的比例阈值（--reference 模式用）
    'laplacian_low': 25.0,       # 绝对下限（默认按合成图量级给，实机请用 --min-lap 覆盖）
    'disc_area_min': 0.10,       # 圆盘面积占画面比下限（太小 = 视野太远）
    'disc_area_max': 0.55,       # 上限（太大 = 可能裁到边缘）
    'disc_margin_min': 8,        # 圆盘到画面边缘的最小像素留白
    'sat_ratio_max': 0.01,       # 过曝（≥250）像素比例上限
    'dark_ratio_max': 0.60,      # 过暗（≤15）像素比例上限
    'ink_contrast_min': 25.0,    # 墨迹与圆盘底色的灰度差下限
}


def check(path):
    img = cv2.imread(path)
    if img is None:
        return {'file': path, 'error': '无法读取'}
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    r = {'file': os.path.basename(path), 'size': f'{w}x{h}'}

    # 1) 圆盘检出
    _, bw = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        r['error'] = '未检出任何亮区（曝光过低或镜头遮挡）'
        return r
    disc = max(cnts, key=cv2.contourArea)
    (cx, cy), rad = cv2.minEnclosingCircle(disc)
    area_ratio = float(cv2.contourArea(disc)) / (w * h)
    # 圆度：轮廓面积 / 外接圆面积，接近 1 说明是完整圆盘
    circularity = float(cv2.contourArea(disc)) / max(np.pi * rad * rad, 1.0)
    margin = int(min(cx, cy, w - cx, h - cy) - rad)
    r.update({'disc_center': [round(float(cx), 1), round(float(cy), 1)],
              'disc_radius': round(float(rad), 1),
              'disc_area_ratio': round(area_ratio, 3),
              'disc_circularity': round(circularity, 3),
              'disc_margin_px': margin})

    # 2) 曝光
    sat = float(np.count_nonzero(gray >= 250)) / gray.size
    dark = float(np.count_nonzero(gray <= 15)) / gray.size
    r.update({'bg_gray': int(np.median(gray)),
              'disc_gray': int(np.median(gray[bw > 0])) if np.any(bw > 0) else None,
              'saturated_ratio': round(sat, 4),
              'dark_ratio': round(dark, 4)})

    # 3) 清晰度：拉普拉斯方差（全图 + 圆盘内）
    lap = float(cv2.Laplacian(blur, cv2.CV_64F).var())
    mask = np.zeros(gray.shape, np.uint8)
    cv2.circle(mask, (int(round(cx)), int(round(cy))), int(rad * 0.96), 255, -1)
    lap_in = float(cv2.Laplacian(blur, cv2.CV_64F)[mask > 0].var())
    r.update({'laplacian_var': round(lap, 1), 'laplacian_var_in_disc': round(lap_in, 1)})

    # 4) 缺陷对比度：黑帽响应在圆盘内的分布
    k = 121
    bh = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT,
                          cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    vals = bh[mask > 0]
    if vals.size:
        thr = max(float(cv2.threshold(vals.astype(np.uint8)[:, None], 0, 255,
                                      cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0]), 18.0)
        ink = vals[vals > thr]
        r['ink_contrast'] = round(float(np.median(ink)) if ink.size else 0.0, 1)
        r['ink_area_ratio'] = round(float(ink.size) / max(vals.size, 1), 5)
    else:
        r['ink_contrast'] = 0.0
    return r


def advice(r, use_relative=False):
    """把指标翻译成现场可执行的调节动作"""
    out = []
    if 'error' in r:
        return [f"✗ {r['error']}"]
    if use_relative:
        out.append(r['sharp_verdict'])          # 已按基准比例判断，不再用绝对阈值
    elif r['laplacian_var'] < TH['laplacian_low']:
        out.append(f"✗ 清晰度不足（拉普拉斯方差 {r['laplacian_var']} < {TH['laplacian_low']}）"
                   f" → 重新对焦（调焦距，必要时缩小光圈增大景深）")
    elif r['laplacian_var'] < TH['laplacian_good']:
        out.append(f"△ 清晰度偏低（{r['laplacian_var']}）→ 建议微调焦距")
    else:
        out.append(f"✓ 清晰度良好（{r['laplacian_var']}）")

    if r['saturated_ratio'] > TH['sat_ratio_max']:
        out.append(f"✗ 过曝（饱和像素 {r['saturated_ratio']*100:.2f}%）→ 降低曝光/缩小光圈")
    if r['dark_ratio'] > TH['dark_ratio_max']:
        out.append(f"✗ 过暗（暗像素 {r['dark_ratio']*100:.1f}%）→ 提高曝光/开大光圈")

    if r['disc_area_ratio'] < TH['disc_area_min']:
        out.append(f"✗ 圆盘过小（占画面 {r['disc_area_ratio']*100:.1f}%）→ 拉近/变焦，让圆盘更大")
    elif r['disc_area_ratio'] > TH['disc_area_max']:
        out.append(f"✗ 圆盘过大（占画面 {r['disc_area_ratio']*100:.1f}%）→ 稍拉远，避免裁掉边缘缺陷")
    else:
        out.append(f"✓ 视野合适（圆盘占画面 {r['disc_area_ratio']*100:.1f}%）")

    if r['disc_margin_px'] < TH['disc_margin_min']:
        out.append(f"✗ 圆盘贴边（留白 {r['disc_margin_px']}px）→ 平移视野，四周留出余量")
    if r['disc_circularity'] < 0.85:
        out.append(f"✗ 圆盘轮廓不圆整（圆度 {r['disc_circularity']}）"
                   f" → 检查是否被裁切、或有遮挡/过曝溢出")

    if r['ink_contrast'] < TH['ink_contrast_min']:
        out.append(f"✗ 缺陷对比度偏低（{r['ink_contrast']} < {TH['ink_contrast_min']}）"
                   f" → 提高照明均匀性/降低环境杂光；若圆盘上有反光，调整角度")
    else:
        out.append(f"✓ 缺陷对比度足够（{r['ink_contrast']}）")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('path', help='图片文件或目录')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--min-lap', type=float, default=None,
                    help='清晰度（拉普拉斯方差）下限；不指定则用默认值（建议现场先标定）')
    ap.add_argument('--reference', default=None,
                    help='基准图（对焦良好的一张）。给出后按"当前值/基准值"比例判断清晰度，'
                         '比绝对阈值稳健得多——这是现场推荐用法')
    args = ap.parse_args()
    if args.min_lap is not None:
        TH['laplacian_low'] = args.min_lap

    files = []
    if os.path.isdir(args.path):
        for ext in ('*.png', '*.jpg', '*.jpeg', '*.bmp'):
            files += glob.glob(os.path.join(args.path, ext))
        files = sorted(f for f in files if not os.path.basename(f).startswith('._'))
    else:
        files = [args.path]
    if not files:
        raise SystemExit(f'{args.path} 下没有图片')

    reports = [check(f) for f in files]

    # 参考图模式：用相对比例判断清晰度（消除相机/噪声差异带来的绝对量级差异）
    ref = None
    if args.reference:
        ref = check(args.reference)
        if 'error' in ref:
            raise SystemExit(f'基准图不可用：{ref["error"]}')
        ref_lap = ref['laplacian_var']
        for r in reports:
            if 'error' in r or not ref_lap:
                continue
            ratio = r['laplacian_var'] / ref_lap
            r['sharpness_ratio'] = round(ratio, 3)
            if ratio < 0.5:
                r['sharp_verdict'] = f'✗ 明显比基准糊（{ratio:.2f}×）→ 重新对焦'
            elif ratio < 0.8:
                r['sharp_verdict'] = f'△ 略糊于基准（{ratio:.2f}×）→ 建议微调焦距'
            else:
                r['sharp_verdict'] = f'✓ 清晰度与基准相当（{ratio:.2f}×）'

    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
        return

    if ref:
        print(f"基准图: {ref['file']}（拉普拉斯方差 {ref['laplacian_var']}）")
    for r in reports:
        print('=' * 62)
        print(f"{r['file']}  {r.get('size','')}")
        if 'error' in r:
            print('  ✗', r['error']); continue
        print(f"  圆盘: 中心({r['disc_center'][0]:.0f},{r['disc_center'][1]:.0f}) "
              f"半径{r['disc_radius']:.0f}px  占画面{r['disc_area_ratio']*100:.1f}%  "
              f"圆度{r['disc_circularity']:.2f}  留白{r['disc_margin_px']}px")
        print(f"  曝光: 背景{r['bg_gray']}  圆盘{r['disc_gray']}  "
              f"饱和{r['saturated_ratio']*100:.2f}%  暗{r['dark_ratio']*100:.1f}%")
        print(f"  清晰: 拉普拉斯方差 {r['laplacian_var']}（圆盘内 {r['laplacian_var_in_disc']}）")
        print(f"  缺陷: 对比度 {r['ink_contrast']}  墨迹占比 {r.get('ink_area_ratio',0)*100:.2f}%")
        if 'sharp_verdict' in r:
            print(f"  清晰度相对基准: {r['sharpness_ratio']}×  {r['sharp_verdict']}")
        print('  调节建议:')
        for a in advice(r, use_relative='sharp_verdict' in r):
            print('   ', a)

    if len(reports) > 1:
        ok = [r for r in reports if 'error' not in r]
        if ok:
            print('=' * 62)
            print(f"批量统计（{len(ok)} 张）:")
            for k, label, pct in (('laplacian_var', '清晰度', False),
                                  ('disc_area_ratio', '圆盘占比', True),
                                  ('ink_contrast', '缺陷对比度', False)):
                v = [r[k] for r in ok if r.get(k) is not None]
                if not v:
                    continue
                f = (lambda x: f'{x*100:.1f}%') if pct else (lambda x: f'{x:.1f}')
                print(f"  {label}: 最小 {f(min(v))} / 中位 {f(float(np.median(v)))} / 最大 {f(max(v))}")
            worst = min(ok, key=lambda r: r['laplacian_var'])
            print(f"  最糊的一张: {worst['file']}（拉普拉斯方差 {worst['laplacian_var']}）")


if __name__ == '__main__':
    main()
