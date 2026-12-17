#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
national_defects.py —— 2026 全国视觉逻辑算法应用赛（国赛）缺陷定义与同源合成生成器。

对照《视觉逻辑算法应用赛国赛规则通知》（V00）及《缺陷赛题_参考图形内容.pdf》：
1) 四类基本缺陷（可单一出现，也可 2/3/4 种组合同时出现在同一圆盘上）：
   - bit 0 (1): 缺失  —— 圆盘外缘缺口（破坏圆周轮廓的白色/背景缺口）
   - bit 1 (2): 破损  —— 圆盘内部白底黑边空心缺陷（锯齿双线/多角星形/不规则椭圆）
   - bit 2 (4): 划痕  —— 细长暗色单线划痕（V/L 折线、C/M 弯弧、S/Z 曲线）
   - bit 3 (8): 脏污  —— 实心暗色块斑（月牙、不规则块、五边形等）

2) 4-bit 掩码编码（1..15）：
   单一缺陷：1=缺失, 2=破损, 4=划痕, 8=脏污
   组合缺陷：按位或，如 3=缺失+破损, 6=破损+划痕, 12=划痕+脏污, 15=缺失+破损+划痕+脏污。
"""
import math
import random
import cv2
import numpy as np

NAT_CLASSES = ['缺失', '破损', '划痕', '脏污']
NAT_BITS = [1, 2, 4, 8]
NAME_TO_BIT = {name: bit for name, bit in zip(NAT_CLASSES, NAT_BITS)}

TEX_SIZE = 512
DISC_CENTER = (256.0, 256.0)
DISC_RADIUS = 200.0


def mask_to_classes(mask):
    """4-bit 掩码 -> 规范有序类别名列表，例如 3 -> ['缺失', '破损']"""
    return [name for name, bit in zip(NAT_CLASSES, NAT_BITS) if (int(mask) & bit)]


def mask_to_label(mask):
    """4-bit 掩码 -> 规范字符串，例如 3 -> '缺失+破损'；0 -> '无缺陷'"""
    cls = mask_to_classes(mask)
    return '+'.join(cls) if cls else '无缺陷'


def label_to_mask(spec):
    """将各种写法统一解析为 4-bit 掩码 1..15。

    支持：
      - int / 数字字符串: 3, '3' -> 3
      - 组合名: '缺失+破损', '破损+缺失', '缺失,破损', '缺失 破损' -> 3
      - 列表/元组: ['缺失', '破损'] -> 3
    """
    if isinstance(spec, (int, np.integer)):
        return int(spec) & 0xF
    if isinstance(spec, (list, tuple, set)):
        m = 0
        for item in spec:
            m |= label_to_mask(item)
        return m
    s = str(spec).strip()
    if not s:
        return 0
    if s.isdigit():
        return int(s) & 0xF
    for sep in ('+', ',', '，', '/', '|', ' '):
        s = s.replace(sep, '+')
    m = 0
    for tok in s.split('+'):
        tok = tok.strip()
        if not tok:
            continue
        if tok in NAME_TO_BIT:
            m |= NAME_TO_BIT[tok]
        else:
            raise ValueError(f'未知国赛缺陷类别: {tok!r}（有效值: {NAT_CLASSES}）')
    return m


def _random_pos_in_disc(rng, max_r_frac=0.62, min_r_frac=0.10):
    ang = rng.uniform(0, 2 * math.pi)
    rad = rng.uniform(min_r_frac, max_r_frac) * DISC_RADIUS
    return DISC_CENTER[0] + rad * math.cos(ang), DISC_CENTER[1] + rad * math.sin(ang)


def _draw_missing(img, rng, bg_val, existing_centers):
    """绘制外缘缺口（缺失）：V 形 / 圆弧 U 形 / 斜角缺口"""
    for _ in range(12):
        theta = rng.uniform(0, 2 * math.pi)
        px = DISC_CENTER[0] + DISC_RADIUS * math.cos(theta)
        py = DISC_CENTER[1] + DISC_RADIUS * math.sin(theta)
        if all(math.hypot(px - ex, py - ey) > 75 for ex, ey in existing_centers):
            break
    existing_centers.append((px, py))

    # 缺口朝向圆心内凹
    inward = theta + math.pi
    depth = rng.uniform(0.18, 0.34) * DISC_RADIUS
    half_ang = rng.uniform(0.14, 0.24)
    kind = int(rng.integers(0, 3))

    p_left = (
        DISC_CENTER[0] + (DISC_RADIUS + 4) * math.cos(theta - half_ang),
        DISC_CENTER[1] + (DISC_RADIUS + 4) * math.sin(theta - half_ang),
    )
    p_right = (
        DISC_CENTER[0] + (DISC_RADIUS + 4) * math.cos(theta + half_ang),
        DISC_CENTER[1] + (DISC_RADIUS + 4) * math.sin(theta + half_ang),
    )

    if kind == 0:
        # 尖角楔形缺口
        tip_ang = theta + rng.uniform(-0.06, 0.06)
        p_tip = (
            DISC_CENTER[0] + (DISC_RADIUS - depth) * math.cos(tip_ang),
            DISC_CENTER[1] + (DISC_RADIUS - depth) * math.sin(tip_ang),
        )
        poly = np.array([p_left, p_tip, p_right], dtype=np.int32)
    elif kind == 1:
        # 弧形圆润缺口（用多段点近似内凸贝塞尔）
        pts = [p_left]
        n_arc = 10
        for i in range(1, n_arc):
            t = i / n_arc
            a = (theta - half_ang) + t * (2 * half_ang)
            w = math.sin(math.pi * t)
            r = DISC_RADIUS - depth * (w ** 0.85) + rng.uniform(-2, 2)
            pts.append((DISC_CENTER[0] + r * math.cos(a), DISC_CENTER[1] + r * math.sin(a)))
        pts.append(p_right)
        poly = np.array(pts, dtype=np.int32)
    else:
        # 折线多边形缺口
        a1 = theta - half_ang * 0.45
        a2 = theta + half_ang * 0.35
        p1 = (DISC_CENTER[0] + (DISC_RADIUS - depth * 0.72) * math.cos(a1),
              DISC_CENTER[1] + (DISC_RADIUS - depth * 0.72) * math.sin(a1))
        p2 = (DISC_CENTER[0] + (DISC_RADIUS - depth * 0.98) * math.cos(a2),
              DISC_CENTER[1] + (DISC_RADIUS - depth * 0.98) * math.sin(a2))
        poly = np.array([p_left, p1, p2, p_right], dtype=np.int32)

    # 填充白色或背景色，并在内部边界加细黑边
    fill_val = int(rng.integers(242, 256)) if bg_val > 200 else int(
        bg_val if rng.random() < 0.45 else rng.integers(235, 256)
    )
    cv2.fillPoly(img, [poly], fill_val)
    # 只给圆盘内部那几条切边画黑线，外圆弧不封死（保留"缺失"开口）
    for i in range(len(poly) - 1):
        cv2.line(img, tuple(poly[i]), tuple(poly[i + 1]), int(rng.integers(25, 55)),
                 thickness=2, lineType=cv2.LINE_AA)


def _pick_free_center(rng, existing_centers, max_r_frac=0.60, min_dist=76):
    best_p, best_d = None, -1.0
    for _ in range(25):
        px, py = _random_pos_in_disc(rng, max_r_frac=max_r_frac, min_r_frac=0.05)
        if not existing_centers:
            existing_centers.append((px, py))
            return px, py
        d = min(math.hypot(px - ex, py - ey) for ex, ey in existing_centers)
        if d >= min_dist:
            existing_centers.append((px, py))
            return px, py
        if d > best_d:
            best_d, best_p = d, (px, py)
    existing_centers.append(best_p)
    return best_p


def _draw_breakage(img, rng, existing_centers):
    """绘制内部白底黑边破损：锯齿双线 / 八角星孔 / 不规则圆或胶囊椭圆"""
    kind = int(rng.integers(0, 3))
    cx, cy = _pick_free_center(rng, existing_centers, max_r_frac=0.62 if kind != 2 else 0.72)
    rot = rng.uniform(0, 2 * math.pi)
    fill_val = int(rng.integers(244, 256))
    edge_val = int(rng.integers(22, 50))
    thick = int(rng.integers(2, 4))

    if kind == 0:
        # 锯齿状双线白底空心折线（保证内部白底宽度明显大于黑边线宽，不糊成实心）
        n_zig = int(rng.integers(4, 7))
        step = rng.uniform(13, 18)
        amp = rng.uniform(10, 15)
        half_w = rng.uniform(5.8, 8.2)
        thick = 2
        pts_c = []
        x0 = -(n_zig - 1) * step * 0.5
        for i in range(n_zig):
            pts_c.append((x0 + i * step, amp if i % 2 == 0 else -amp))
        # 构造带厚度的封闭多边形
        pts_c = np.array(pts_c, dtype=np.float32)
        upper, lower = [], []
        for i in range(len(pts_c)):
            if i == 0:
                t = pts_c[1] - pts_c[0]
            elif i == len(pts_c) - 1:
                t = pts_c[-1] - pts_c[-2]
            else:
                t = pts_c[i + 1] - pts_c[i - 1]
            nrm = np.array([-t[1], t[0]], dtype=np.float32)
            ln = np.linalg.norm(nrm)
            if ln > 1e-6:
                nrm /= ln
            upper.append(pts_c[i] + nrm * half_w)
            lower.append(pts_c[i] - nrm * half_w)
        poly = np.vstack([upper, lower[::-1]])
    elif kind == 1:
        # 多角星形（7~9 尖角）白底空心
        n_pts = int(rng.integers(7, 10))
        r_out = rng.uniform(22, 32)
        r_in = r_out * rng.uniform(0.65, 0.78)
        poly = []
        for i in range(2 * n_pts):
            a = i * math.pi / n_pts + rng.uniform(-0.08, 0.08)
            r = r_out if i % 2 == 0 else r_in
            poly.append((r * math.cos(a), r * math.sin(a)))
        poly = np.array(poly, dtype=np.float32)
    else:
        # 不规则椭圆 / 胶囊形白底空心
        n_pts = 16
        rx = rng.uniform(14, 24)
        ry = rng.uniform(9, 18)
        poly = []
        for i in range(n_pts):
            a = 2 * math.pi * i / n_pts
            jitter = rng.uniform(0.84, 1.12)
            poly.append((rx * jitter * math.cos(a), ry * jitter * math.sin(a)))
        poly = np.array(poly, dtype=np.float32)

    ca, sa = math.cos(rot), math.sin(rot)
    R = np.array([[ca, -sa], [sa, ca]], dtype=np.float32)
    pts = np.round(poly @ R.T + np.array([cx, cy], dtype=np.float32)).astype(np.int32)
    cv2.fillPoly(img, [pts], fill_val)
    cv2.polylines(img, [pts], isClosed=True, color=edge_val, thickness=thick, lineType=cv2.LINE_AA)


def _draw_scratch(img, rng, existing_centers):
    """绘制细长暗色划痕：V/L 折线、C/M 波浪弧、S/Z 曲线"""
    cx, cy = _pick_free_center(rng, existing_centers, max_r_frac=0.60)
    rot = rng.uniform(0, 2 * math.pi)
    kind = int(rng.integers(0, 3))
    col = int(rng.integers(22, 55))
    thick = int(rng.integers(2, 4))

    if kind == 0:
        # V / L / 三段折线
        n_seg = int(rng.integers(3, 5))
        pts = [(0.0, 0.0)]
        a = rng.uniform(-0.5, 0.5)
        for _ in range(n_seg - 1):
            step = rng.uniform(22, 36)
            pts.append((pts[-1][0] + step * math.cos(a), pts[-1][1] + step * math.sin(a)))
            a += rng.choice([-1, 1]) * rng.uniform(0.8, 2.0)
        pts = np.array(pts, dtype=np.float32)
        pts -= pts.mean(axis=0)
    elif kind == 1:
        # C / M 多拱波浪线
        n_lobe = int(rng.integers(2, 4))
        ts = np.linspace(-1.0, 1.0, 36)
        w = rng.uniform(22, 32)
        h = rng.uniform(10, 18)
        xs = ts * w
        ys = h * np.sin(n_lobe * math.pi * (ts + 1.0) * 0.5)
        pts = np.column_stack([xs, ys]).astype(np.float32)
    else:
        # S / Z 连续弯折曲线
        ts = np.linspace(-1.0, 1.0, 40)
        w = rng.uniform(24, 34)
        h = rng.uniform(12, 20)
        xs = ts * w + 6.0 * np.sin(2 * math.pi * ts)
        ys = h * np.sin(1.5 * math.pi * ts)
        pts = np.column_stack([xs, ys]).astype(np.float32)

    ca, sa = math.cos(rot), math.sin(rot)
    R = np.array([[ca, -sa], [sa, ca]], dtype=np.float32)
    pts_i = np.round(pts @ R.T + np.array([cx, cy], dtype=np.float32)).astype(np.int32)
    cv2.polylines(img, [pts_i], isClosed=False, color=col, thickness=thick, lineType=cv2.LINE_AA)


def _draw_stain(img, rng, existing_centers):
    """绘制实心暗色脏污：月牙 / 不规则L块 / 五边形黑斑"""
    cx, cy = _pick_free_center(rng, existing_centers, max_r_frac=0.64)
    rot = rng.uniform(0, 2 * math.pi)
    kind = int(rng.integers(0, 3))
    col = int(rng.integers(18, 46))

    if kind == 0:
        # 月牙形：外圆减去偏移内圆（涵盖从偏瘦月牙到粗厚月牙）
        r_out = rng.uniform(15, 23)
        r_in = r_out * rng.uniform(0.75, 0.92)
        dx = r_out * rng.uniform(0.24, 0.50)
        mask = np.zeros((TEX_SIZE, TEX_SIZE), np.uint8)
        c1 = (int(round(cx)), int(round(cy)))
        c2 = (int(round(cx + dx * math.cos(rot))), int(round(cy + dx * math.sin(rot))))
        cv2.circle(mask, c1, int(round(r_out)), 1, -1, lineType=cv2.LINE_AA)
        cv2.circle(mask, c2, int(round(r_in)), 0, -1, lineType=cv2.LINE_AA)
        img[mask > 0] = col
        return
    elif kind == 1:
        # 五边形 / 多边形实心黑斑
        n_v = int(rng.integers(5, 8))
        r0 = rng.uniform(11, 18)
        poly = []
        for i in range(n_v):
            a = 2 * math.pi * i / n_v + rng.uniform(-0.15, 0.15)
            r = r0 * rng.uniform(0.75, 1.2)
            poly.append((r * math.cos(a), r * math.sin(a)))
        poly = np.array(poly, dtype=np.float32)
    else:
        # 粗厚 L / 钩状实心污渍块
        w = rng.uniform(9, 13)
        l1 = rng.uniform(16, 24)
        l2 = rng.uniform(12, 18)
        poly = np.array([
            [-w * 0.5, -l1 * 0.5],
            [w * 0.5, -l1 * 0.5],
            [w * 0.5, l1 * 0.5 - w],
            [l2, l1 * 0.5 - w],
            [l2, l1 * 0.5],
            [-w * 0.5, l1 * 0.5],
        ], dtype=np.float32)
        poly -= poly.mean(axis=0)

    ca, sa = math.cos(rot), math.sin(rot)
    R = np.array([[ca, -sa], [sa, ca]], dtype=np.float32)
    pts = np.round(poly @ R.T + np.array([cx, cy], dtype=np.float32)).astype(np.int32)
    cv2.fillPoly(img, [pts], col, lineType=cv2.LINE_AA)


def generate_national_disc(mask, rng=None, domain='camera'):
    """生成一张 512x512 的国赛风格圆盘灰度图，返回 (gray_uint8, mask_int)。

    domain='render': 白底灰盘（对齐参考 PDF 风格）
    domain='camera': 暗色工作台底 + 亮灰盘 + 轻微光照/模糊/噪声（对齐真实相机）
    """
    if rng is None:
        rng = np.random.default_rng()
    mask = int(mask) & 0xF
    if mask == 0:
        mask = int(rng.integers(1, 16))

    if domain == 'render':
        bg_val = 255
        surf_val = int(rng.integers(200, 220))
    else:
        bg_val = int(rng.integers(32, 85))
        surf_val = int(rng.integers(212, 245))

    img = np.full((TEX_SIZE, TEX_SIZE), bg_val, dtype=np.uint8)
    c = (int(DISC_CENTER[0]), int(DISC_CENTER[1]))
    r = int(DISC_RADIUS)
    cv2.circle(img, c, r, surf_val, -1, lineType=cv2.LINE_AA)
    rim_col = int(rng.integers(135, 175)) if domain == 'render' else int(surf_val - 25)
    cv2.circle(img, c, r, rim_col, 2, lineType=cv2.LINE_AA)

    centers = []
    # 按规则可同时出现 1~4 类缺陷；破损允许偶尔出现 2 个形态（如参考图 p4_01）
    if mask & 2:
        n_b = 2 if (rng.random() < 0.20) else 1
        for _ in range(n_b):
            _draw_breakage(img, rng, centers)
    if mask & 4:
        _draw_scratch(img, rng, centers)
    if mask & 8:
        _draw_stain(img, rng, centers)
    if mask & 1:
        _draw_missing(img, rng, bg_val, centers)

    if domain == 'camera':
        # 轻微光照渐变 + 模糊 + 噪声，模拟真实工业相机退化
        yy, xx = np.mgrid[0:TEX_SIZE, 0:TEX_SIZE].astype(np.float32)
        gx = rng.uniform(-12, 12) / TEX_SIZE
        gy = rng.uniform(-12, 12) / TEX_SIZE
        f = img.astype(np.float32) + gx * (xx - 256) + gy * (yy - 256)
        sig = float(rng.uniform(0.3, 1.3))
        f = cv2.GaussianBlur(f, (0, 0), sig)
        noise = rng.normal(0.0, float(rng.uniform(0.5, 3.0)), f.shape)
        img = np.clip(f + noise, 0, 255).astype(np.uint8)

    return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), mask
