#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
classifier.py —— 缺陷四分类（传统视觉/规则法），特征全部暴露出来便于调试。

判据主干：
    1) 找圆盘 ROI（最亮的大连通域 + 最小二乘圆拟合）
    2) 平场校正（除大尺度亮度背景）-> 圆盘内 Otsu 取"墨迹"（缺陷标记）
    3) 逐连通域算特征：真实墨迹面积/周长/填充率/凸度/拓扑孔洞率/笔画宽度/
       弯折拟合残差（区分"尖角折线"与"平滑曲线"）
    4) 规则：
       圆盘边缘局部凹陷(缺口)              -> 破损(缺角)
       任一连通域有拓扑孔洞(闭合轮廓)      -> 孔洞
       凸且实心(无孔洞、凸度高)            -> 污渍
       细笔画：两段直线拟合残差小(尖角)    -> 破损
               拟合残差大(平滑弯曲)        -> 划痕
       以上都不满足                        -> unknown（宁可不判，不要猜错）

单独调试某张图：
    python3 classifier.py some.png --verbose
"""
import sys

import cv2
import numpy as np

CLASSES = ['孔洞', '污渍', '划痕', '破损']

TH = {
    'min_area_ratio': 0.0006,    # 连通域最小墨迹面积 / 圆盘面积
    'hole_ratio': 0.25,          # 拓扑孔洞面积 / 墨迹面积
    'hole_ratio_gapped': 0.05,   # 带缺口的空心轮廓（真机 hollow_triangle 只有 0.17）
    'gapped_width': 4.0,         # 上述判据只对细笔画成立
    'gapped_span': 30.0,         # 且形状要大（跨度/笔画宽），避免把短小环当孔洞
    'loopiness': 2.0,            # 仅留作调试特征
    'loop_width': 8.0,
    'end_ratio': 0.25,           # 中心线两端距离/路径长：带缺口空心轮廓的两端很近
    'end_width': 8.0,            # 上述判据只对细笔画成立
    'end_min_corners': 3,        # 空心多边形至少 3 个大弯；钩形划痕两端也近，但大弯为 0
    'corner_deg': 30.0,          # 统计急转角（度）用于数"几个弯"
    'corner_sep': 3,             # 同一弯的连续点合并阈值
    'big_corner_deg': 60.0,      # 计入"第几个大弯"的最小转角
    'multi_bend_ratio': 30.0,    # 多折划痕的折线拟合残差下限（真机细笔画噪声大）
    'extreme_radius': 1.0,       # 极尖角：曲率半径/笔画宽 小于此值
    'extreme_turn': 120.0,       # 且局部转角大于此值 -> 单个尖角，优先于多折判据
    'multi_bend_curvature': 1.2, # 多折划痕：两段拟合残差/笔画宽（弧线大，折角小）
    'straight_bend': 1.0,        # 两臂很直的折角 -> 破损
    'solid_solidity': 0.92,      # 判定实心的凸度(墨迹/凸包)；楔形/凹形不足此值
    'solid_extent': 0.35,        # 判定实心的填充率(墨迹/外接矩形)
    'solid_circularity': 0.45,   # 判定实心的紧凑度 4πA/P²：细弧不满足
    'solid_min_width': 8.0,      # 判定实心的最小笔画宽：实心块就是厚的，粗笔画弧不算
    'span_ratio_elongated': 3.0, # 细长判据（跨度/笔画宽）：钝角折线臂长，粗短弧不满足
    'bend_ratio': 2.6,           # 两段拟合残差 / 半笔画宽：小于此值判为尖角
    'bend_radius': 2.5,          # 中心线最小曲率半径 / 笔画宽：小于此值判为尖角
    'skel_turn_sharp': 38.0,     # 短弧内转角：大于此值判为尖角（配合上一条）
    'chip_depth_ratio': 0.10,    # 边缘凹陷深度 / 半径
    'chip_span_min': 0.02,
    'chip_span_max': 0.35,
    'chip_area_deficit': 0.06,   # 缺口吃掉圆盘面积的 6% 以上也算缺角
}


def _fit_circle(pts):
    x, y = pts[:, 0].astype(float), pts[:, 1].astype(float)
    A = np.c_[2 * x, 2 * y, np.ones(len(x))]
    b = x ** 2 + y ** 2
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    cx, cy, c = sol
    return cx, cy, np.sqrt(c + cx ** 2 + cy ** 2)


REF_R = 225.0          # 合成数据集圆盘半径基准；所有绝对阈值按这个尺度标定
_DETECT_SIDE = 1200    # 只为找圆盘用的缩略图边长（找 ROI 很快，黑帽才是瓶颈）


def _rescale_to_ref(gray):
    """把真机大图缩到"圆盘半径≈225"的基准尺度，阈值不必改。

    真机 RenderTexture 是 4096x3000，圆盘半径约 733px；合成数据是 225px。
    直接在大图上做 121x121 黑帽是 O(W*H*k^2)，实测 176s。缩到基准尺度再算，
    几何比例与训练时完全一致。
    """
    h, w = gray.shape[:2]
    det = min(1.0, _DETECT_SIDE / max(h, w))
    small = cv2.resize(gray, None, fx=det, fy=det, interpolation=cv2.INTER_AREA) if det < 1 else gray
    _, bw = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return gray
    _, _, r_small = _fit_circle(max(cnts, key=cv2.contourArea)[:, 0, :])
    r_full = r_small / det
    if r_full <= 1.0:
        return gray
    s = REF_R / r_full
    if s >= 0.999:                     # 已经不大于基准尺度就不动，避免无谓插值
        return gray
    return cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)


def _line_span(Y):
    """一组像素对最佳拟合直线的垂直跨度（≈笔画宽度或弧的矢高）"""
    if len(Y) < 4:
        return 0.0
    Yc = Y - Y.mean(0)
    _, _, v = np.linalg.svd(Yc, full_matrices=False)
    r = Yc @ v[1]
    return float(r.max() - r.min())


def _bend_residual(pix_xy, width):
    """在多个切分位置里找"两段直线拟合"的最优解，返回 (残差/半笔画宽, 整体跨度/笔画宽)

    尖角折线：总能在顶点处切开 -> 两段各自是直线 -> 比值 ≈ 1
    平滑曲线：任何切法都留弧的矢高 -> 比值大
    """
    if len(pix_xy) < 12:
        return 0.0, 0.0
    c = pix_xy.mean(0)
    X = pix_xy - c
    _, _, vt = np.linalg.svd(X, full_matrices=False)
    ax, perp_ax = vt[0], vt[1]
    span = float((X @ perp_ax).max() - (X @ perp_ax).min())
    Xo = X[np.argsort(X @ ax)]
    n = len(Xo)
    best = float('inf')
    for frac in np.arange(0.12, 0.89, 0.02):
        k = int(n * frac)
        if k < 4 or n - k < 4:
            continue
        best = min(best, max(_line_span(Xo[:k]), _line_span(Xo[k:])))
    if not np.isfinite(best):
        best = span
    hw = max(width * 0.5, 0.7)
    return best / hw, span / max(width, 1e-6)


def _thin(img):
    """Zhang-Suen 细化（输入 0/1，输出 1px 骨架）"""
    img = (img > 0).astype(np.uint8)
    while True:
        removed = False
        for step in (0, 1):
            p = np.pad(img, 1)
            P2, P3, P4 = p[:-2, 1:-1], p[:-2, 2:], p[1:-1, 2:]
            P5, P6, P7 = p[2:, 2:], p[2:, 1:-1], p[2:, :-2]
            P8, P9 = p[1:-1, :-2], p[:-2, :-2]
            B = P2 + P3 + P4 + P5 + P6 + P7 + P8 + P9
            seq = [P2, P3, P4, P5, P6, P7, P8, P9, P2]
            A = sum(((seq[i] == 0) & (seq[i + 1] == 1)).astype(np.uint8) for i in range(8))
            if step == 0:
                cond = (img == 1) & (B >= 2) & (B <= 6) & (A == 1) & \
                       ((P2 * P4 * P6) == 0) & ((P4 * P6 * P8) == 0)
            else:
                cond = (img == 1) & (B >= 2) & (B <= 6) & (A == 1) & \
                       ((P2 * P4 * P8) == 0) & ((P2 * P6 * P8) == 0)
            if cond.any():
                img = img & ~cond.astype(np.uint8)
                removed = True
        if not removed:
            break
    return img


def _skeleton_metrics(mask_patch, width, k=5):
    """细化出中心线，取"端点对之间的最长路径"，返回 (局部最大转角°, 最小曲率半径/笔画宽)

    用"曲率半径"而不是"转角"区分尖角与圆弯：
      尖角（含两条臂在根部合并的锐角）：转得又快又急 -> 半径 ≈ 0~2 个笔画宽
      平滑曲线：同样能转 90°，但散布在十几个像素上 -> 半径 ≈ 5~10 个笔画宽
    路径必须取端点间最长路：否则在分叉（锐角根部常出现小毛刺）处会提前停止，
    只走完一条臂，把尖角误判成直线。
    """
    from collections import deque
    sk = _thin(mask_patch > 0)
    S = set(map(tuple, np.argwhere(sk)))
    if len(S) < 8:
        return 0.0, 99.0, 0.0, 1.0, 0, 0, 0, 0, 0.0
    nb = {p: [q for q in ((p[0] + dy, p[1] + dx)
                          for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx) if q in S]
          for p in S}
    ends = [p for p in S if len(nb[p]) == 1]
    if len(ends) < 2:                                   # 闭环/退化：任取两点
        ends = sorted(S)[:1] + sorted(S)[-1:]

    def bfs(src):
        dist, prev = {src: 0}, {src: None}
        dq = deque([src])
        while dq:
            u = dq.popleft()
            for v in nb[u]:
                if v not in dist:
                    dist[v] = dist[u] + 1
                    prev[v] = u
                    dq.append(v)
        return dist, prev

    best = (0, None, None)
    for src in ends[:8]:
        dist, _ = bfs(src)
        for dst in ends[:8]:
            if dst != src and dist.get(dst, -1) > best[0]:
                best = (dist[dst], src, dst)
    if best[1] is None:
        return 0.0, 99.0, 0.0, 1.0, 0, 0, 0, 0, 0.0
    _, src, _dst = best
    dist, _ = bfs(src)
    # 按"图距离"分层、层内取均值 -> 得到平滑中心线：
    # 既压掉骨架台阶抖动，也避免沿 8 连通对角线抄近路把平滑弯折算成尖角
    levels = {}
    for p_, d_ in dist.items():
        levels.setdefault(d_, []).append(p_)
    P = np.array([np.mean(levels[d_], axis=0) for d_ in sorted(levels)], float)
    if len(P) < 2 * k + 3:
        return 0.0, 99.0, 0.0, 1.0, 0, 0, 0, 0, 0.0
    if len(P) >= 7:
        ker = np.ones(3) / 3.0
        P = np.c_[np.convolve(P[:, 0], ker, 'valid'), np.convolve(P[:, 1], ker, 'valid')]
    if len(P) < 2 * k + 3:
        return 0.0, 99.0, 0.0, 1.0, 0, 0, 0, 0, 0.0
    # 闭环度：中心线自身围成的面积 / 笔画面积。空心轮廓（哪怕有缺口）远高于
    # 单折线（≈0）和多折划痕（折叠抵消，通常 <1）。
    dd = np.linalg.norm(np.diff(P, axis=0), axis=1)
    path_len = float(dd.sum()) if len(dd) else 0.0
    px, py = P[:, 0], P[:, 1]
    poly = 0.5 * abs(np.dot(px, np.roll(py, 1)) - np.dot(py, np.roll(px, 1)))
    loopiness = float(poly / max(path_len * width, 1e-6))
    end_ratio = float(np.linalg.norm(P[-1] - P[0]) / max(path_len, 1e-6))
    v1 = P[k:-k] - P[:-2 * k]
    v2 = P[2 * k:] - P[k:-k]
    n1, n2 = np.linalg.norm(v1, axis=1), np.linalg.norm(v2, axis=1)
    ok = (n1 > 1e-6) & (n2 > 1e-6)
    if not ok.any():
        return 0.0, 99.0, loopiness, end_ratio, 0, 0, 0, 0, 0.0
    cosv = np.clip((v1[ok] * v2[ok]).sum(1) / (n1[ok] * n2[ok]), -1, 1)
    turn = np.arccos(cosv)
    arc = n1[ok] + n2[ok]
    max_turn = float(np.degrees(turn).max())
    # 数"几个弯"及其转向：S 形两弯方向相反（交替），单个折线的两处同向。
    cross = v1[:, 0] * v2[:, 1] - v1[:, 1] * v2[:, 0]
    sgn = np.sign(cross)[ok]                  # 与 turn 同为"有效三元组"长度
    flags = np.degrees(turn) > TH['corner_deg']
    corners, prev, corner_sgns, corner_turns, corner_idx = 0, -10 ** 9, [], [], []
    for idx in np.flatnonzero(flags):
        if idx - prev > TH['corner_sep']:
            corners += 1
            corner_sgns.append(0)
            corner_turns.append(0.0)
            corner_idx.append(int(idx))
        if sgn[idx] != 0:
            corner_sgns[-1] = int(sgn[idx])
        corner_turns[-1] = max(corner_turns[-1], float(np.degrees(turn[idx])))
        prev = idx
    sign_changes = sum(1 for a, b in zip(corner_sgns, corner_sgns[1:]) if a and b and a != b)
    # 以最大转角处为顶点把中心线分成两半，各自做直线拟合；角的两臂很直 -> 残差小，
    # S 形划痕/钩形每半段都是弧 -> 残差大。这是区分"折角"和"弯曲划痕"的关键。
    vP = int(np.argmax(np.abs(turn))) + k

    def _line_res(pts):
        if len(pts) < 3:
            return 0.0
        c = pts.mean(0)
        _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
        return float(np.abs((pts - c) @ vt[0]).max())

    skel_bend = max(_line_res(P[:max(3, vP)]), _line_res(P[vP:])) / max(width, 0.7)
    # 只统计"大弯"（>60°）且不在路径两端：笔画端帽的圆头往往也会转出 60-90°，
    # 那不是真实折角。真机 curve_s 有两个内部大弯 -> 多折划痕；钝角折线只有一个内部大弯。
    n_pts = len(turn)
    margin = max(3, int(0.12 * n_pts))
    big = [(s_, t_, i_) for s_, t_, i_ in zip(corner_sgns, corner_turns, corner_idx)
           if t_ > TH['big_corner_deg'] and margin <= i_ <= n_pts - margin]
    big_corners = len(big)
    big_sign_changes = sum(1 for a, b in zip(big, big[1:]) if a[0] and b[0] and a[0] != b[0])
    sel = turn > 0.12                                   # 忽略近似直线段
    if not sel.any():
        return max_turn, 99.0, loopiness, end_ratio, corners, sign_changes, big_corners, big_sign_changes, skel_bend
    radius = arc[sel] / turn[sel]
    return max_turn, float(radius.min() / max(width, 0.7)), loopiness, end_ratio, corners, sign_changes, big_corners, big_sign_changes, skel_bend


def _component_features(masks, contours, area_disc):
    feats = []
    for m, cnt in zip(masks, contours):
        ink_area = float(np.count_nonzero(m))               # 真实墨迹面积
        if ink_area < TH['min_area_ratio'] * area_disc:
            continue
        per = float(cv2.arcLength(cnt, True))
        x, y, w, h = cv2.boundingRect(cnt)
        hull_area = max(float(cv2.contourArea(cv2.convexHull(cnt))), 1.0)
        enc_area = float(cv2.contourArea(cnt))              # 外轮廓包围面积

        # 拓扑孔洞：只在连通域外接框内做 floodFill（省时间）
        pad = 2
        sub = m[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
        ff = cv2.copyMakeBorder(sub, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0).copy()
        cv2.floodFill(ff, np.zeros((ff.shape[0] + 2, ff.shape[1] + 2), np.uint8),
                      (0, 0), 128)
        holes_area = float(np.count_nonzero(ff == 0))

        width = 2 * ink_area / max(per, 1.0)                # 平均笔画宽度（几何近似）
        sk0 = _thin(m > 0)                                  # 距离变换估更准的笔画宽
        sk_pts = np.argwhere(sk0)
        if len(sk_pts):
            dt = cv2.distanceTransform((m > 0).astype(np.uint8), cv2.DIST_L2, 3)
            w_dt = 2.0 * float(np.median(dt[sk_pts[:, 0], sk_pts[:, 1]]))
            if w_dt > 0.5:
                width = w_dt
        pix = np.c_[cnt[:, 0, 0].astype(float), cnt[:, 0, 1].astype(float)]
        bend, span_ratio = _bend_residual(pix, width)
        approx = cv2.approxPolyDP(cnt, 0.02 * per, True)
        skel_turn, bend_radius, loopiness, end_ratio, corners, sign_changes, big_corners, big_sign_changes, skel_bend = 0.0, 99.0, 0.0, 1.0, 0, 0, 0, 0, 0.0
        if width < 16.0:                                    # 只对"细笔画"做中心线分析
            skel_turn, bend_radius, loopiness, end_ratio, corners, sign_changes, big_corners, big_sign_changes, skel_bend = _skeleton_metrics(
                m[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad], width)
        feats.append({
            'area': ink_area, 'perimeter': per,
            'extent': ink_area / max(w * h, 1.0),
            'solidity': ink_area / hull_area,
            'enc_ratio': enc_area / max(ink_area, 1.0),
            'circularity': 4 * np.pi * ink_area / max(per ** 2, 1.0),
            'holes_area': holes_area,
            'hole_ratio': holes_area / max(ink_area, 1.0),
            'mean_width': width,
            'bend_ratio': bend, 'span_ratio': span_ratio,
            'skel_turn': skel_turn, 'bend_radius': bend_radius,
            'loopiness': loopiness,
            'end_ratio': end_ratio, 'corners': corners, 'sign_changes': sign_changes,
            'big_corners': big_corners, 'big_sign_changes': big_sign_changes,
            'skel_bend': skel_bend,
            'vertices': int(len(approx)), 'bbox': (x, y, w, h),
        })
    return feats


def analyze(bgr, verbose=False):
    """返回 (类别, 特征字典)；类别为 None 表示不确定"""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    gray = _rescale_to_ref(gray)

    # 1) 圆盘 ROI
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    cnts, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return None, {'error': 'no contour'}
    disc_cnt = max(cnts, key=cv2.contourArea)
    cx, cy, r = _fit_circle(disc_cnt[:, 0, :])
    area_disc = float(np.pi * r * r)
    disc_mask = np.zeros(gray.shape, np.uint8)
    cv2.circle(disc_mask, (int(round(cx)), int(round(cy))), int(r * 0.96), 255, -1)

    # 圆盘边缘缺口（真机"缺角"）：用最小外接圆而不是最小二乘圆——
    # 大缺口会把最小二乘圆"拉小"，反而看不出亏损
    (mex, mey), r_me = cv2.minEnclosingCircle(disc_cnt)
    d = np.linalg.norm(disc_cnt[:, 0, :].astype(float) - np.array([mex, mey]), axis=1)
    dev = r_me - d
    dent = dev > TH['chip_depth_ratio'] * r_me
    chip_span = float(np.count_nonzero(dent)) / len(dev)
    chip_depth = float(np.max(dev)) / max(r_me, 1e-6)
    # 大面积缺口用"面积亏损"兜底（大切角时轮廓占比会超过上限）
    area_deficit = 1.0 - float(cv2.contourArea(disc_cnt)) / max(np.pi * r_me * r_me, 1.0)

    # 2) 黑帽变换：亮面上"比周围暗的小结构"= 缺陷；对大尺度光照不均天然免疫
    #    只在圆盘外接框内做：全图面积可能是圆盘的 20 倍，而黑帽是 O(面积*k²)
    pad = int(round(0.04 * r))
    x0 = max(0, int(np.floor(cx - r)) - pad); x1 = min(gray.shape[1], int(np.ceil(cx + r)) + pad)
    y0 = max(0, int(np.floor(cy - r)) - pad); y1 = min(gray.shape[0], int(np.ceil(cy + r)) + pad)
    g_crop, dm_crop = gray[y0:y1, x0:x1], disc_mask[y0:y1, x0:x1]
    k = 121                      # 结构元大于缺陷尺寸、远小于圆盘
    bh = cv2.morphologyEx(g_crop, cv2.MORPH_BLACKHAT,
                          cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    vals = bh[dm_crop > 0]
    if vals.size == 0:
        return None, {'error': 'empty roi'}
    thr, _ = cv2.threshold(vals.astype(np.uint8)[:, None], 0, 255,
                           cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thr = max(float(thr), 18.0)
    ink = ((bh > thr) & (dm_crop > 0)).astype(np.uint8) * 255
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))   # 收口；不做 open 以免抹掉 1px 细笔画

    # 3) 连通域
    n, lab = cv2.connectedComponents(ink)
    masks, contours = [], []
    for i in range(1, n):
        m = (lab == i).astype(np.uint8) * 255
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if cs:
            masks.append(m); contours.append(max(cs, key=cv2.contourArea))
    feats = _component_features(masks, contours, area_disc)

    info = {'cx': cx, 'cy': cy, 'r': r, 'thr': float(thr),
            'chip_depth': chip_depth, 'chip_span': chip_span, 'area_deficit': area_deficit,
            'n_comp': len(feats), 'comps': feats}
    if verbose:
        print(f'圆盘: 中心=({cx:.0f},{cy:.0f}) r={r:.0f} 黑帽阈值={thr:.0f}')
        print(f'边缘: 凹陷={chip_depth*r:.1f}px ({chip_depth*100:.1f}% r) 占比={chip_span*100:.1f}%')
        for i, f in enumerate(feats):
            print(f'  连通域{i}: 墨迹={f["area"]:.0f} 周长={f["perimeter"]:.0f} '
                  f'填充率={f["extent"]:.2f} 凸度={f["solidity"]:.2f} '
                  f'孔洞率={f["hole_ratio"]:.2f} 笔画宽={f["mean_width"]:.1f} '
                  f'弯折残差比={f["bend_ratio"]:.2f} 跨度比={f["span_ratio"]:.1f} '
                  f'中心线转角={f["skel_turn"]:.0f}° 曲率半径/宽={f["bend_radius"]:.2f}')

    # 4) 规则（缺角要先判：它可能完全没有墨迹，不能先被"无连通域"挡掉）
    if (chip_depth > TH['chip_depth_ratio'] and
            TH['chip_span_min'] < chip_span < TH['chip_span_max']) or \
            area_deficit > TH['chip_area_deficit']:
        return '破损', info

    if not feats:
        return None, info

    if any(f['hole_ratio'] > TH['hole_ratio'] or
           (f['enc_ratio'] > 2.0 and f['mean_width'] < 12.0) or
           (f['hole_ratio'] > TH['hole_ratio_gapped'] and
            f['mean_width'] < TH['gapped_width'] and
            f['span_ratio'] > TH['gapped_span']) or
           (f['end_ratio'] < TH['end_ratio'] and
            f['mean_width'] < TH['end_width'] and
            f['big_corners'] >= TH['end_min_corners']) for f in feats):
        return '孔洞', info
    solid = [f for f in feats if f['solidity'] >= TH['solid_solidity'] and
             f['extent'] >= TH['solid_extent'] and f['hole_ratio'] <= TH['hole_ratio'] and
             f['circularity'] >= TH['solid_circularity'] and
             f['mean_width'] >= TH['solid_min_width']]
    if solid and max(f['area'] for f in solid) >= 0.5 * max(f['area'] for f in feats):
        return '污渍', info
    dom = max(feats, key=lambda f: f['area'])          # 以最大笔画为准
    if dom['span_ratio'] < 2.0:                        # 基本是直的 -> 划痕
        return '划痕', info
    # 尖角判据（三条互补，任一成立即判尖角）：
    #   1) 中心线曲率半径 < 2.5 个笔画宽       —— 直角/锐角的急转
    #   2) 短弧内转角 > 32°                    —— 同上，另一种度量
    #   3) 两段直线拟合极好 且 形状细长(跨度≫宽) —— 钝角折线：臂长且直，但顶点转得缓
    # 第 3 条必须带"细长"条件：粗短的钩形划痕也能被两段直线拟合得不错，否则会误报。
    # 极尖角优先：真机 angle_acute 细而长，中心线抖动会数出多个弯，
    # 但 168°/0.7 个笔画宽的急转是单个尖角，不能当成多折划痕。
    if (dom['bend_radius'] < TH['extreme_radius'] and
            dom['skel_turn'] > TH['extreme_turn']):
        return '破损', info
    # 多个急转角 = 多折划痕（真机 curve_s 是波浪线，会被单角判据误判成破损）
    if (dom['big_corners'] >= 2 and dom['bend_ratio'] > TH['multi_bend_ratio']
            and dom['skel_bend'] > TH['multi_bend_curvature']
            and dom['mean_width'] < TH['loop_width']):
        return '划痕', info
    if (dom['bend_radius'] < TH['bend_radius'] or
            dom['skel_turn'] > TH['skel_turn_sharp'] or
            (dom['skel_bend'] < TH['straight_bend'] and dom['big_corners'] >= 1) or
            (dom['bend_ratio'] < TH['bend_ratio'] and
             dom['span_ratio'] > TH['span_ratio_elongated'])):
        return '破损', info
    return '划痕', info


def classify_bytes(data):
    """给 VisionApp / 假平台用的入口：输入图片字节，返回 1..4（类别序号）或错误码"""
    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return -1                      # 图像不完整/解码失败
    cls, _ = analyze(img)
    if cls is None:
        return 0                       # 不确定：不猜，交由上层重拍
    return CLASSES.index(cls) + 1


if __name__ == '__main__':
    cls, info = analyze(cv2.imread(sys.argv[1]), verbose='--verbose' in sys.argv)
    print(f'>>> 判定: {cls}')
