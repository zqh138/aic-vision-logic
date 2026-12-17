#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
national_classifier.py —— 2026 全国视觉逻辑算法应用赛（国赛）多标签缺陷识别器。

支持单一缺陷及 2/3/4 种组合缺陷（4 类独立判定，4-bit 掩码 1..15）：
  - bit 0 (1): 缺失  （圆盘外缘缺口）
  - bit 1 (2): 破损  （内部白底黑边空心缺陷：锯齿/星形/不规则椭圆）
  - bit 2 (4): 划痕  （细长暗色单线：折线/弯弧/S形等）
  - bit 3 (8): 脏污  （实心暗色块斑：月牙/五边形/不规则块）

兼容两种图像输入：
  1) 真实相机 / 仿真平台图像（暗色传送带背景 + 亮圆盘，任意分辨率）
  2) 赛题参考图 / 渲染图（白底灰圆盘，如《缺陷赛题_参考图形内容.pdf》）

架构：圆盘拟合归一化（512×512，R=200） + 几何拓扑分析 + 轻量多标签 numpy CNN 融合。
"""
import os
import sys

import cv2
import numpy as np

from national_defects import (DISC_CENTER, DISC_RADIUS, NAT_BITS, NAT_CLASSES,
                              TEX_SIZE, mask_to_classes, mask_to_label)

NAT_MODEL_PATH = os.environ.get(
    'NATIONAL_DEFECT_MODEL',
    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'model', 'national_defect_cnn.npz'),
)
NET_IN = 128
MIN_DEFECT_PX = 35


def _conv3x3(x, w, b):
    C, H, W = x.shape
    xp = np.pad(x, ((0, 0), (1, 1), (1, 1)))
    cols = np.lib.stride_tricks.sliding_window_view(xp, (3, 3), axis=(1, 2))
    cols = cols.transpose(1, 2, 0, 3, 4).reshape(H * W, C * 9)
    y = cols @ w.reshape(w.shape[0], -1).T + b
    return y.T.reshape(-1, H, W)


class _MultiLabelNet:
    def __init__(self, path):
        d = np.load(path)
        self.n = int(d['n_conv'])
        self.convs = [(d[f'w{i}'].astype(np.float32), d[f'b{i}'].astype(np.float32),
                       bool(d[f'pool{i}'])) for i in range(self.n)]
        self.fc_w = d['fc_w'].astype(np.float32)
        self.fc_b = d['fc_b'].astype(np.float32)
        self.version = str(d['version']) if 'version' in d else '?'

    def probs(self, x3):
        x = x3.astype(np.float32)
        for w, b, pool in self.convs:
            x = np.maximum(_conv3x3(x, w, b), 0.0)
            if pool:
                C, H, W = x.shape
                x = x.reshape(C, H // 2, 2, W // 2, 2).max(axis=(2, 4))
        z = self.fc_w @ x.max(axis=(1, 2)) + self.fc_b
        z = np.clip(z, -40.0, 40.0)
        return 1.0 / (1.0 + np.exp(-z))


_NET = None


def load_national_model(optional=True):
    global _NET
    if _NET is not None:
        return _NET.version
    if not os.path.exists(NAT_MODEL_PATH):
        if optional:
            return None
        raise FileNotFoundError(f'缺少国赛模型权重 {NAT_MODEL_PATH}（用 train_national_cnn.py 生成）')
    _NET = _MultiLabelNet(NAT_MODEL_PATH)
    return _NET.version


def _locate_disc(gray):
    """兼容白底参考图与暗底相机图，拟合圆盘真实外接圆 (cx, cy, R, bg_val, is_white_bg, ok)"""
    H, W = gray.shape
    p = max(4, min(H, W) // 40)
    corners = np.concatenate([
        gray[:p, :p].ravel(), gray[:p, -p:].ravel(),
        gray[-p:, :p].ravel(), gray[-p:, -p:].ravel(),
    ])
    bg = float(np.median(corners))
    is_white_bg = bg > 225.0

    det = min(1.0, 800.0 / max(H, W))
    small = cv2.resize(gray, None, fx=det, fy=det, interpolation=cv2.INTER_AREA) if det < 1.0 else gray
    if is_white_bg:
        bw = (small < bg - 18.0).astype(np.uint8) * 255
    else:
        _, bw = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    cs, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if cs:
        cnt = max(cs, key=cv2.contourArea)
        hull = cv2.convexHull(cnt).reshape(-1, 2).astype(np.float32) / det
        (cx, cy), R = cv2.minEnclosingCircle(hull)
        area_hull = cv2.contourArea(hull)
        fill = area_hull / max(np.pi * R * R, 1.0)
        if fill > 0.80 and R > 0.08 * min(H, W):
            return float(cx), float(cy), float(R), bg, is_white_bg, True

    return W * 0.5, H * 0.5, min(H, W) * 0.39, bg, is_white_bg, False


def normalize_disc(bgr):
    """将任意输入图归一到 512x512（圆心 256,256，半径 200），并提取 3 通道结构图。"""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    H, W = gray.shape
    cx, cy, R, bg, is_white_bg, ok = _locate_disc(gray)
    s = R / DISC_RADIUS

    x0 = max(0, int(cx - R) - 10)
    x1 = min(W, int(cx + R) + 11)
    y0 = max(0, int(cy - R) - 10)
    y1 = min(H, int(cy + R) + 11)
    crop = gray[y0:y1, x0:x1]
    k = int(round(s))
    if k > 1:
        crop = cv2.blur(crop, (k, k))

    A = np.float32([[s, 0, cx - s * DISC_CENTER[0] - x0],
                    [0, s, cy - s * DISC_CENTER[1] - y0]])
    tex = cv2.warpAffine(crop, A, (TEX_SIZE, TEX_SIZE),
                         flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                         borderValue=int(round(bg)))

    yy, xx = np.ogrid[:TEX_SIZE, :TEX_SIZE]
    dist = np.sqrt((xx - DISC_CENTER[0]) ** 2 + (yy - DISC_CENTER[1]) ** 2)
    r_norm = dist / DISC_RADIUS

    # 估计盘面正常灰阶（避开极黑/极白缺陷与最外圈边线）
    mid_ring = tex[(r_norm >= 0.20) & (r_norm <= 0.86)]
    surf = float(np.median(mid_ring)) if mid_ring.size else 210.0

    # 1) 暗像素掩码（划痕/脏污/黑边轮廓）
    dark_thr = max(35.0, surf - max(36.0, 0.20 * surf))
    dark_mask = ((tex < dark_thr) & (r_norm < 0.968)).astype(np.uint8)

    # 2) 亮/背景缺损掩码（白孔洞、外缘缺口）
    if is_white_bg:
        bright_raw = ((tex > surf + 18.0) & (r_norm < 0.988)).astype(np.uint8)
    else:
        # 暗背景下：既可能是比盘面更亮的孔洞，也可能是外缘被背景吃掉的缺口
        bright_hole = (tex > surf + 16.0) & (r_norm < 0.960)
        bg_intrusion = (tex < min(surf - 45.0, bg + 38.0)) & (r_norm >= 0.72) & (r_norm < 0.988)
        bright_raw = (bright_hole | bg_intrusion).astype(np.uint8)

    # 额外补充：若盘面本身极亮（如 245~255）导致白孔对比度不足，用暗框闭合拓扑孔洞兜底
    holes_from_dark = np.zeros((TEX_SIZE, TEX_SIZE), np.uint8)
    dark_closed = cv2.morphologyEx(dark_mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, hier = cv2.findContours(dark_closed, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is not None:
        for i, h in enumerate(hier[0]):
            if h[3] >= 0:  # 内孔
                area_h = abs(cv2.contourArea(contours[i]))
                if 30 <= area_h <= 15000:
                    cv2.drawContours(holes_from_dark, contours, i, 1, -1)

    bright_all = np.clip(bright_raw | (holes_from_dark & (r_norm < 0.955).astype(np.uint8)), 0, 1).astype(np.uint8)

    # 区分"外缘缺口 (缺失)"与"内部白底破损 (破损)"
    missing_map = np.zeros((TEX_SIZE, TEX_SIZE), np.uint8)
    breakage_map = np.zeros((TEX_SIZE, TEX_SIZE), np.uint8)
    nb, lb, sb, _ = cv2.connectedComponentsWithStats(bright_all)
    for k_id in range(1, nb):
        area = int(sb[k_id, cv2.CC_STAT_AREA])
        if area < 35:
            continue
        comp = (lb == k_id)
        max_rn = float(r_norm[comp].max())
        if max_rn >= 0.955 and area >= 120:
            missing_map[comp] = 1
        elif max_rn < 0.955 and area >= 40:
            breakage_map[comp] = 1

    # 对暗背景相机图：再检查拟合圆最外圈 (0.94..0.985) 是否有大幅缺失轮廓（抗平滑边）
    if not is_white_bg:
        rim_bg = ((tex < min(surf - 40.0, bg + 40.0)) & (r_norm >= 0.85) & (r_norm < 0.988)).astype(np.uint8)
        nb2, lb2, sb2, _ = cv2.connectedComponentsWithStats(rim_bg)
        for k_id in range(1, nb2):
            if sb2[k_id, cv2.CC_STAT_AREA] >= 180:
                comp = (lb2 == k_id)
                if float(r_norm[comp].max()) >= 0.955:
                    missing_map[comp] = 1

    # 3 通道网络输入：Ch0=暗像素，Ch1=内部破损亮块，Ch2=外缘缺失
    x512 = np.stack([dark_mask, breakage_map, missing_map], axis=0).astype(np.float32)
    return tex, x512, {
        'disc': (cx, cy, R),
        'disc_ok': ok,
        'bg': bg,
        'is_white_bg': is_white_bg,
        'surf': surf,
        'scale': float(s),
        'r_norm': r_norm,
    }


def features_to_net_input(x512):
    """(3, 512, 512) -> (3, 128, 128)"""
    return np.stack([
        cv2.resize(x512[c], (NET_IN, NET_IN), interpolation=cv2.INTER_AREA)
        for c in range(x512.shape[0])
    ], axis=0).astype(np.float32)


def _geometric_scores(x512):
    """基于 512x512 归一化几何与拓扑的 4 类得分 [缺失, 破损, 划痕, 脏污]"""
    dark = x512[0].astype(np.uint8)
    brk = x512[1].astype(np.uint8)
    mis = x512[2].astype(np.uint8)

    # 1) 缺失：外缘缺口像素数
    mis_px = int(mis.sum())
    s_missing = min(1.0, mis_px / 450.0) if mis_px >= 140 else mis_px / 450.0 * 0.4

    # 2) 破损：内部白底空心像素数
    brk_px = int(brk.sum())
    s_breakage = min(1.0, brk_px / 180.0) if brk_px >= 45 else brk_px / 180.0 * 0.4

    # 3) 划痕 vs 脏污：先剔除纯粹属于缺失/破损的边框像素
    outline_zone = cv2.dilate((brk | mis), np.ones((7, 7), np.uint8))
    outline_tight = cv2.dilate((brk | mis), np.ones((5, 5), np.uint8))
    nd, ld, sd, _ = cv2.connectedComponentsWithStats(dark)
    rem_dark = np.zeros_like(dark)
    for k_id in range(1, nd):
        area = int(sd[k_id, cv2.CC_STAT_AREA])
        if area < 20:
            continue
        comp = (ld == k_id).astype(np.uint8)
        overlap = float((comp & outline_zone).sum()) / max(area, 1)
        # 若该暗连通域超过 55% 都紧贴白底洞/缺口边缘，则是破损/缺失的黑边轮廓，不计入划痕/脏污
        if overlap > 0.55:
            continue
        # 若只有局部碰触，扣除 2px 边框带后再分析剩余主体
        if overlap > 0.05:
            comp = comp & (1 - outline_tight)
            if comp.sum() < 35:
                continue
        rem_dark |= comp

    # 对剩余暗像素按连通域 + 距离变换分离"粗厚脏污"与"细长划痕"
    s_scratch = 0.0
    s_stain = 0.0
    if rem_dark.sum() >= 25:
        k_thick = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
        nr, lr, sr, _ = cv2.connectedComponentsWithStats(rem_dark)
        scratch_px = 0
        for k_id in range(1, nr):
            area = int(sr[k_id, cv2.CC_STAT_AREA])
            if area < 35:
                continue
            comp = (lr == k_id).astype(np.uint8)
            dt_c = cv2.distanceTransform(comp, cv2.DIST_L2, 5)
            max_dt = float(dt_c.max())
            mean_dt = float(dt_c[comp > 0].mean())
            core = cv2.morphologyEx(comp, cv2.MORPH_OPEN, k_thick)
            if core.sum() >= 35 or (max_dt >= 4.2 and mean_dt >= 2.25):
                s_stain = max(s_stain, min(1.0, 0.72 + max(0.0, max_dt - 4.0) * 0.08))
                # 若同一连通域内同时存在细长划痕交叉，用大半径掩去厚核及月牙尖角，只保留真正伸出的长划痕枝干
                if core.sum() >= 35:
                    core_halo = cv2.dilate(core, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (33, 33)))
                    tail = comp & (1 - core_halo)
                    nt, lt, st, _ = cv2.connectedComponentsWithStats(tail)
                    for t_id in range(1, nt):
                        t_area = int(st[t_id, cv2.CC_STAT_AREA])
                        t_span = max(int(st[t_id, cv2.CC_STAT_WIDTH]), int(st[t_id, cv2.CC_STAT_HEIGHT]))
                        if t_area >= 160 and t_span >= 30:
                            scratch_px += t_area
            else:
                scratch_px += area

        if scratch_px >= 60:
            s_scratch = min(1.0, 0.75 + (scratch_px - 60) / 800.0)
        elif scratch_px >= 25:
            s_scratch = scratch_px / 80.0 * 0.5

    return np.array([s_missing, s_breakage, s_scratch, s_stain], dtype=np.float32), rem_dark


def analyze_national(bgr, verbose=False, keep_ink=False, use_cnn=True, thr=0.50):
    """识别国赛多标签缺陷，返回 (mask_int, label_str, info)。

    mask_int: 4-bit 掩码 (1..15)，0 表示无有效缺陷。
    """
    tex, x512, info = normalize_disc(bgr)
    geo_p, rem_dark = _geometric_scores(x512)
    ink = ((x512[0] > 0.5) | (x512[1] > 0.5) | (x512[2] > 0.5)).astype(np.uint8)
    ink_px = int(ink.sum())
    if keep_ink:
        info['ink'] = ink
    info['ink_px'] = ink_px
    info['geo_probs'] = [round(float(v), 4) for v in geo_p]

    if ink_px < MIN_DEFECT_PX:
        info['error'] = 'no defect'
        info['probs'] = [0.0, 0.0, 0.0, 0.0]
        return 0, '无缺陷', info

    cnn_ver = load_national_model(optional=True) if use_cnn else None
    if cnn_ver is not None:
        cnn_p = _NET.probs(features_to_net_input(x512))
        # 白底参考图/高清渲染图无成像模糊，结合几何拓扑；暗底相机图存在模糊与退化，以多标签 CNN 为主
        if info['is_white_bg']:
            w_geo = np.array([0.55, 0.55, 0.48, 0.48], dtype=np.float32)
        else:
            w_geo = np.array([0.10, 0.10, 0.0, 0.0], dtype=np.float32)
        probs = w_geo * geo_p + (1.0 - w_geo) * cnn_p
        info['cnn_probs'] = [round(float(v), 4) for v in cnn_p]
        info['model'] = f'hybrid-{cnn_ver}'
    else:
        probs = geo_p
        info['model'] = 'geo-only'

    mask = 0
    for idx, bit in enumerate(NAT_BITS):
        if probs[idx] >= thr:
            mask |= bit

    # 若全部略低于阈值但确有较大墨迹，兜底取概率最高的一类
    if mask == 0 and ink_px >= 120:
        best_i = int(np.argmax(probs))
        if probs[best_i] >= 0.35:
            mask = NAT_BITS[best_i]

    label = mask_to_label(mask)
    info.update({
        'mask': mask,
        'classes': mask_to_classes(mask),
        'label': label,
        'probs': [round(float(v), 4) for v in probs],
        'confidence': float(min(probs[i] if (mask & b) else (1.0 - probs[i]) for i, b in enumerate(NAT_BITS))),
    })
    info.pop('r_norm', None)

    if verbose:
        cx, cy, R = info['disc']
        print(f'圆盘: ({cx:.0f},{cy:.0f}) R={R:.0f} bg={info["bg"]:.0f} surf={info["surf"]:.0f} '
              f'ink={ink_px}px [{info["model"]}]')
        print('  geo:', dict(zip(NAT_CLASSES, info['geo_probs'])))
        if 'cnn_probs' in info:
            print('  cnn:', dict(zip(NAT_CLASSES, info['cnn_probs'])))
        print(f'  融合: {dict(zip(NAT_CLASSES, info["probs"]))} -> mask={mask} ({label})')
    return mask, label, info


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit('用法: python3 national_classifier.py 图片.png [--verbose] [--no-cnn]')
    im = cv2.imread(sys.argv[1], cv2.IMREAD_COLOR)
    if im is None:
        sys.exit(f'读不了图片: {sys.argv[1]}')
    m, lbl, info = analyze_national(im, verbose='--verbose' in sys.argv, use_cnn='--no-cnn' not in sys.argv)
    print(f'>>> 判定: {lbl} (mask={m})')
