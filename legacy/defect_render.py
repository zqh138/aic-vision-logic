#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
defect_render.py —— 缺陷物料图渲染器（唯一实现）。

gen_dataset.py（离线造样本集）与 mock_platform.py（假平台实时出图）**共用**本模块，
避免"评估用的图和联调时相机给的图不是一套画法"这种隐蔽不一致——那会让离线指标
虚高、一联调就崩。

形态取自仿真平台的缺陷生成器（12 种），并按赛题真机口径补一种边缘缺角：

    孔洞: hollow_square / hollow_ellipse / hollow_triangle   空心轮廓（数量随机 1~3）
    污渍: solid_square  / solid_ellipse  / solid_triangle    实心块
    划痕: curve_s       / curve_l        / curve_hook        平滑曲线笔画
    破损: angle_obtuse  / angle_right    / angle_acute       尖角折线
          chip_edge                                          圆盘边缘缺角

几何约束（都是调试中踩出来的，改动前先读）：
  * 笔画类缺陷的特征尺寸必须 ≫ 有效笔画宽，否则锐角退化成楔形、与污渍不可分；
  * 平滑曲线的曲率半径必须 ≳7 倍笔画宽，且圆弧与直线**切向连续**（否则画出来是发夹弯，
    分类器会正确地判成尖角）。
"""
import numpy as np
import cv2

W, H = 720, 540

# 形态 -> 类别
LABELS = {
    'hollow_square': '孔洞', 'hollow_ellipse': '孔洞', 'hollow_triangle': '孔洞',
    'solid_square': '污渍', 'solid_ellipse': '污渍', 'solid_triangle': '污渍',
    'curve_s': '划痕', 'curve_l': '划痕', 'curve_hook': '划痕',
    'angle_obtuse': '破损', 'angle_right': '破损', 'angle_acute': '破损',
    'chip_edge': '破损',
}
# 类别 -> 形态列表
KINDS_BY_CLASS = {}
for _k, _c in LABELS.items():
    KINDS_BY_CLASS.setdefault(_c, []).append(_k)


def rand_pt(cx, cy, rmax, rng):
    """在以 (cx,cy) 为心、rmax 为半径的圆内随机取点"""
    while True:
        dx, dy = rng.uniform(-rmax, rmax, 2)
        if dx * dx + dy * dy <= rmax * rmax:
            return cx + dx, cy + dy


def rot(pts, ang, c):
    a = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
    return np.array([a @ (np.asarray(p, float) - c) + c for p in pts], np.int32)


def draw_mark(img, kind, center, size, ang, thick, rng, r_disc=None):
    """在图上画一个缺陷标记（kind 见 LABELS）"""
    cx, cy = center
    ink = int(rng.integers(42, 88))            # 墨色：比圆盘暗但对比度适中
    c = (int(cx), int(cy))
    s = size
    if kind.startswith('hollow'):
        # 空心轮廓：闭合线框，内部仍是圆盘底色 -> 拓扑孔洞
        if kind.endswith('square'):
            pts = rot([(cx - s, cy - s), (cx + s, cy - s), (cx + s, cy + s), (cx - s, cy + s)], ang, c)
            cv2.polylines(img, [pts], True, (ink,) * 3, thick, cv2.LINE_AA)
        elif kind.endswith('ellipse'):
            cv2.ellipse(img, c, (int(s), int(s * rng.uniform(0.6, 1.0))),
                        np.degrees(ang), 0, 360, (ink,) * 3, thick, cv2.LINE_AA)
        else:
            pts = rot([(cx, cy - s), (cx + s, cy + s), (cx - s, cy + s)], ang, c)
            cv2.polylines(img, [pts], True, (ink,) * 3, thick, cv2.LINE_AA)
    elif kind.startswith('solid'):
        # 实心块：凸、实、无孔洞 -> 污渍
        k = rng.integers(0, 3)
        if k == 0:
            pts = rot([(cx - s, cy - s), (cx + s, cy - s), (cx + s, cy + s), (cx - s, cy + s)], ang, c)
            cv2.fillPoly(img, [pts], (ink,) * 3, cv2.LINE_AA)
        elif k == 1:
            cv2.ellipse(img, c, (int(s), int(s * rng.uniform(0.6, 1.0))),
                        np.degrees(ang), 0, 360, (ink,) * 3, -1, cv2.LINE_AA)
        else:
            pts = rot([(cx, cy - s), (cx + s, cy + s), (cx - s, cy + s)], ang, c)
            cv2.fillPoly(img, [pts], (ink,) * 3, cv2.LINE_AA)
    elif kind == 'curve_s':
        # S 形 = 两段相切圆弧（拐点处切向连续），半径 R 明确 ≳7 倍有效笔画宽
        R = max(0.55 * s, 7.0 * (thick + 2.0))
        a1 = [(R * np.cos(t), R * np.sin(t)) for t in np.linspace(np.pi, 1.5 * np.pi, 20)]
        a2 = [(R * np.cos(t), -2 * R + R * np.sin(t)) for t in np.linspace(0.5 * np.pi, 0, 20)]
        loc = np.array(a1 + a2, float)
        loc -= loc.mean(0)
        pts = rot(loc.tolist(), ang, (0.0, 0.0)) + np.array([cx, cy], np.int32)
        cv2.polylines(img, [pts.astype(np.int32)], False, (ink,) * 3, thick, cv2.LINE_AA)
    elif kind == 'curve_l':
        # 圆角直角弯：两段直线 + 明确半径的圆弧过渡。
        # 圆心在 (-R, R)：由 (-R,0) 逆时针转到 (0,R)，两段直线与圆弧相切（切向连续），
        # 臂沿 y=0 从 -L 到 -R，再沿 x=0 从 R 到 L。
        L = 2.2 * s
        R = min(9.0 * (thick + 2.0), L * 0.9)
        xc = -R
        arc = [(xc + R * np.cos(a), R + R * np.sin(a)) for a in np.linspace(-np.pi / 2, 0, 24)]
        loc = np.array([(-L, 0.0)] + arc + [(0.0, L)], float)
        loc -= loc.mean(0)
        pts = rot(loc.tolist(), ang, (0.0, 0.0)) + np.array([cx, cy], np.int32)
        cv2.polylines(img, [pts.astype(np.int32)], False, (ink,) * 3, thick, cv2.LINE_AA)
    elif kind == 'curve_hook':
        # 钩形：200~320° 的大圆弧，半径同样远大于笔画宽
        rh = max(s, 7.0 * (thick + 2.0))
        cv2.ellipse(img, c, (int(rh), int(rh)), np.degrees(ang),
                    rng.integers(0, 180), rng.integers(200, 320), (ink,) * 3, thick, cv2.LINE_AA)
    elif kind.startswith('angle'):
        # 尖角折线：钝角/直角/锐角
        deg = {'angle_obtuse': rng.uniform(110, 150),
               'angle_right': rng.uniform(85, 95),
               'angle_acute': rng.uniform(30, 60)}[kind]
        half = np.radians(deg / 2)
        # 臂长必须远大于"根部合并区"（≈有效笔画宽 / sin(θ/2)），否则锐角退化成一块楔形，
        # 任何算法都无法与圆角弯曲线条区分；同时限制不超出圆盘。
        eff_w = max(thick + 2.0, 4.0)          # 含抗锯齿/二值化后的有效笔画宽
        arm = max(s * 1.6, 3.5 * eff_w / max(np.sin(half), 0.18))
        if r_disc:
            arm = min(arm, 0.42 * r_disc)
        v = np.array([cx, cy], float)
        p1 = v + np.array([np.cos(ang + half), np.sin(ang + half)]) * arm
        p2 = v + np.array([np.cos(ang - half), np.sin(ang - half)]) * arm
        cv2.polylines(img, [np.array([p1, v, p2], np.int32)], False, (ink,) * 3, thick, cv2.LINE_AA)
    elif kind == 'chip_edge':
        # 圆盘边缘缺损（真机"缺角"）：用背景色在圆盘边上啃出一个楔形缺口
        r_edge = s
        bgcol = tuple(int(v) for v in img[2, 2])
        a0 = ang
        span = rng.uniform(0.25, 0.6)
        depth = rng.uniform(0.10, 0.22) * r_edge
        inner = []
        for t in np.linspace(-span / 2, span / 2, 14):
            k = abs(t) / (span / 2)
            rr = r_edge - depth * (1 - k)
            inner.append((cx + rr * np.cos(a0 + t), cy + rr * np.sin(a0 + t)))
        outer = [(cx + (r_edge + 60) * np.cos(a0 + t), cy + (r_edge + 60) * np.sin(a0 + t))
                 for t in np.linspace(span / 2, -span / 2, 14)]
        cv2.fillPoly(img, [np.array(inner + outer, np.int32)], bgcol, cv2.LINE_AA)
        return 'chip'


def make_image(kind, rng, hard=False):
    """渲染一张物料图：浅色圆盘 + 指定形态的缺陷标记 + 成像扰动"""
    bg = int(rng.integers(22, 46))
    img = np.full((H, W, 3), bg, np.uint8)
    img[:] = (bg, bg + int(rng.integers(0, 6)), bg + int(rng.integers(0, 4)))   # 轻微偏色

    cx = W / 2 + rng.uniform(-30, 30)
    cy = H / 2 + rng.uniform(-30, 30)
    r = rng.uniform(160, 190)
    disc = int(rng.integers(205, 242))
    cv2.circle(img, (int(cx), int(cy)), int(r), (disc, disc, disc), -1, cv2.LINE_AA)

    if kind == 'chip_edge':
        draw_mark(img, kind, (cx, cy), r * rng.uniform(0.8, 0.95), rng.uniform(0, 6.28), 0, rng)
    else:
        n = 1
        if kind.startswith('hollow') and rng.random() < 0.5:
            n = int(rng.integers(2, 4))                      # 孔洞数量随机 1~3
        for _ in range(n):
            if kind.startswith('angle'):
                mx, my = rand_pt(cx, cy, r * 0.35, rng)
                base = r * rng.uniform(0.18, 0.26)
            else:
                mx, my = rand_pt(cx, cy, r * 0.55, rng)
                base = r * rng.uniform(0.10, 0.22)
            thick = int(rng.integers(1, 3)) if kind.startswith('angle') else int(rng.integers(1, 4))
            # 笔画类缺陷（划痕/角形）必须"细长可分辨"：特征尺寸 ≫ 有效笔画宽
            if kind.startswith(('curve', 'angle')):
                base = max(base, 4.5 * (thick + 2))
                mx, my = rand_pt(cx, cy, r - base * 1.8, rng)
            draw_mark(img, kind, (mx, my), base, rng.uniform(0, 6.28), thick, rng, r_disc=r)

    f = img.astype(np.float32)
    # 光照梯度（模拟环境光不均，赛场不允许带光源）+ 亮度/对比度扰动
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    g = 1.0 + rng.uniform(-0.08, 0.08) * ((xx / W - 0.5) * np.cos(rng.uniform(0, 6.28)) +
                                          (yy / H - 0.5) * np.sin(rng.uniform(0, 6.28)))
    f *= g[..., None]
    f = (f - 128) * rng.uniform(0.72 if hard else 0.86, 1.06) + 128 + rng.uniform(-8, 8)
    if hard:
        f += rng.normal(0, 9, f.shape)
        f = cv2.GaussianBlur(f, (0, 0), rng.uniform(0.6, 1.8))
    else:
        f += rng.normal(0, rng.uniform(0, 4), f.shape)
        f = cv2.GaussianBlur(f, (0, 0), rng.uniform(0, 0.8))
    return np.clip(f, 0, 255).astype(np.uint8)


def render_class(cls, rng, hard=False):
    """按类别渲染一张图（形态在类内随机），返回 (ndarray, 形态名)"""
    kinds = KINDS_BY_CLASS[cls]
    kind = kinds[int(rng.integers(0, len(kinds)))]
    return make_image(kind, rng, hard=hard), kind


def encode_png(img):
    ok, buf = cv2.imencode('.png', img)
    if not ok:
        raise RuntimeError('PNG 编码失败')
    return buf.tobytes()
