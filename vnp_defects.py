#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
vnp_defects.py —— 平台缺陷纹理生成器的 Python 逐行移植 + 相机成像几何。

来源：平台程序集 Assembly-CSharp.dll 反编译出的 FailureImageGenerator.cs
（12 种生成函数、DrawLine/DrawCurve/FillPolygon/GetRandomPositionInsideCircle 全部照搬）。
随机数分布与 C# 一致：random.Next(a, b) 取 [a, b) 整数，NextDouble 取 [0, 1)。

要点（都是从源码读出来的，不是猜的）：
  * 纹理 512x512（场景序列化值；代码默认 1000）。每张图同一种形状画 1~3 个（random.Next(1,4)）。
  * 线宽参数 2~4，但 DrawLine 画的是 (2*(t//2)+1) 见方的笔刷 -> 实际 3 或 5 像素。
  * 形状**方向固定**（不旋转）：三角朝下、钝角/锐角开口朝下、直角是 "⌟"、S 曲线水平……
  * 空心形状都有缺口：三角/方形在随机一条边的 30%~40% 处断开；椭圆断开 0~5 段（0 = 闭合）。
  * Unity 的 Texture2D 原点在左下，EncodeToPNG 输出时上下翻转 -> 本模块最后做一次 flipud。
  * 平台把纹理贴到圆盘顶面：相机图（4096x3000）里 纹理像素 -> 相机像素 是纯缩放+平移，
    由 14 组实心块质心标定：scale=2.8636，残差 0.19 px（见 CAM_* 常量）。

本模块被三处共用：train_cnn.py（训练数据）、mock_platform.py（假平台出图）、tools/*（验证）。
"""
import math

import cv2
import numpy as np

TYPES = ['hollow_triangle', 'hollow_ellipse', 'hollow_square',
         'solid_triangle', 'solid_ellipse', 'solid_square',
         'curve_s', 'curve_l', 'curve_hook',
         'angle_obtuse', 'angle_right', 'angle_acute']
CLASSES = ['孔洞', '污渍', '划痕', '破损']
CLASS_OF_TYPE = [CLASSES[i // 3] for i in range(12)]

TEX = 512

# ---- 相机几何（真机标定）----
# 相机图中圆盘（16 边形）外接圆：中心 (1980.7, 1530.2)，半径 732.4 px。
# 纹理像素 (u, v) -> 相机像素 (CAM_S*u + CAM_OX, CAM_S*v + CAM_OY)。
# 写成与圆盘相关的形式，以便圆盘位置/相机分辨率变化时仍然成立：
#   s = R_disc / DISC_R_TEX，  cam = disc_c + s * (tex - TEX_C)
CAM_W, CAM_H = 4096, 3000
CAM_S, CAM_OX, CAM_OY = 2.86364, 1250.72, 800.04
DISC_C_CAM = (1980.7, 1530.2)
DISC_R_CAM = 732.4
DISC_R_TEX = DISC_R_CAM / CAM_S                                   # ≈255.76
TEX_C = ((DISC_C_CAM[0] - CAM_OX) / CAM_S, (DISC_C_CAM[1] - CAM_OY) / CAM_S)   # ≈(254.9, 255.0)


class NetRandom:
    """C# System.Random 的取值语义（分布一致，序列不需要一致）"""

    def __init__(self, seed=None):
        self.r = np.random.default_rng(seed)

    def next(self, a, b):
        return int(self.r.integers(a, b))

    def next_double(self):
        return float(self.r.random())


# ---------------------------------------------------------------- 画图原语（Unity 坐标：y 向上）
def _bresenham(x0, y0, x1, y1):
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    pts = []
    while True:
        pts.append((x0, y0))
        if x0 == x1 and y0 == y1:
            return pts
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy


class Canvas:
    """只记录"墨迹"掩码：线条点集（之后统一按笔刷膨胀）+ 实心填充区域"""

    def __init__(self, size):
        self.size = size
        self.line = np.zeros((size, size), np.uint8)
        self.fill = np.zeros((size, size), np.uint8)

    def draw_line(self, x0, y0, x1, y1):
        n = self.size
        for x, y in _bresenham(int(x0), int(y0), int(x1), int(y1)):
            if 0 <= x < n and 0 <= y < n:
                self.line[y, x] = 1

    def draw_curve(self, pts):
        num = 20 * len(pts)
        prev = _bezier(pts, 0.0)
        for i in range(1, num + 1):
            cur = _bezier(pts, i / num)
            # Mathf.RoundToInt = 四舍六入五成双，与 Python round 一致
            self.draw_line(round(prev[0]), round(prev[1]), round(cur[0]), round(cur[1]))
            prev = cur

    def fill_polygon(self, pts):
        pts = np.asarray(pts, float)
        n = self.size
        x0 = max(0, math.floor(pts[:, 0].min())); x1 = min(n - 1, math.ceil(pts[:, 0].max()))
        y0 = max(0, math.floor(pts[:, 1].min())); y1 = min(n - 1, math.ceil(pts[:, 1].max()))
        if x1 < x0 or y1 < y0:
            return
        X, Y = np.meshgrid(np.arange(x0, x1 + 1, dtype=float), np.arange(y0, y1 + 1, dtype=float))
        inside = np.zeros(X.shape, bool)
        j = len(pts) - 1
        for i in range(len(pts)):                   # IsPointInPolygon（奇偶规则，逐边照搬）
            xi, yi = pts[i]
            xj, yj = pts[j]
            cond = (yi > Y) != (yj > Y)
            with np.errstate(divide='ignore', invalid='ignore'):
                xc = (xj - xi) * (Y - yi) / (yj - yi) + xi
            inside ^= cond & (X < xc)
            j = i
        self.fill[y0:y1 + 1, x0:x1 + 1] |= inside.astype(np.uint8)

    def render(self, thickness):
        h = thickness // 2                           # DrawLine: for i in -t/2..t/2（整除）
        k = np.ones((2 * h + 1, 2 * h + 1), np.uint8)
        ink = cv2.dilate(self.line, k) | self.fill
        return np.flipud(ink).copy()                 # Unity 左下原点 -> PNG 左上原点


def _bezier(pts, t):
    pts = [np.asarray(p, float) for p in pts]
    while len(pts) > 1:
        pts = [(1 - t) * a + t * b for a, b in zip(pts, pts[1:])]
    return pts[0]


def _pos_in_circle(rnd, w, h, margin):
    cx, cy = w // 2, h // 2
    rad = float(min(w, h) // 2)
    if w >= 2300 or h >= 2300:
        rad = min(w, h) * 0.4
    rad -= margin
    f = rnd.next_double() * 2.0 * math.pi
    r = math.sqrt(rnd.next_double()) * 0.9 * rad
    return int(cx + r * math.cos(f)), int(cy + r * math.sin(f))


def _polygon_with_gap(cv, rnd, pts, gap_start=0.3, gap_size=0.1):
    n = len(pts)
    edge = rnd.next(0, n)
    s = gap_start if 0.3 <= gap_start <= 0.6 else 0.3 + rnd.next_double() * 0.3
    g = gap_size if 0.1 <= gap_size <= 0.3 else 0.1 + rnd.next_double() * 0.2
    if s + g > 0.9:
        g = 0.9 - s
    for i in range(n):
        a, b = np.asarray(pts[i], float), np.asarray(pts[(i + 1) % n], float)
        if i == edge:
            v1, v2 = a + (b - a) * s, a + (b - a) * (s + g)
            cv.draw_line(int(a[0]), int(a[1]), int(v1[0]), int(v1[1]))
            cv.draw_line(int(v2[0]), int(v2[1]), int(b[0]), int(b[1]))
        else:
            cv.draw_line(int(a[0]), int(a[1]), int(b[0]), int(b[1]))


def _square_pts(rnd, w, h):
    a = rnd.next(20, min(w, h) // 10)
    x, y = _pos_in_circle(rnd, w, h, a + 10)
    return [(x - a, y - a), (x + a, y - a), (x + a, y + a), (x - a, y + a)]


def _triangle_pts(rnd, w, h, n=None):
    if n is None:
        n = rnd.next(30, min(w, h) // 10)
    x, y = _pos_in_circle(rnd, w, h, n)
    return [(x, y - n), (x - n * 0.866, y + n * 0.5), (x + n * 0.866, y + n * 0.5)]


def _ellipse_pts(rnd, w, h):
    rx = rnd.next(30, min(w, h) // 10)
    ry = rnd.next(30, min(w, h) // 10)
    x, y = _pos_in_circle(rnd, w, h, max(rx, ry) + 10)
    return [(x + rx * math.cos(2 * i * math.pi / 72), y + ry * math.sin(2 * i * math.pi / 72))
            for i in range(72)]


def _angle(cv, rnd, w, h, deg):
    n = rnd.next(80, min(w, h) // 4)
    x, y = _pos_in_circle(rnd, w, h, n)
    a = ((180 - deg) // 2) * math.pi / 180.0      # C# 整数除法：45° -> 67°
    f = math.pi - a
    p2 = (x + n * math.cos(a), y - n * math.sin(a))
    p3 = (x + n * math.cos(f), y - n * math.sin(f))
    cv.draw_line(int(p2[0]), int(p2[1]), x, y)
    cv.draw_line(x, y, int(p3[0]), int(p3[1]))


def generate(type_idx, rnd=None, size=TEX):
    """按平台源码生成一张缺陷纹理；返回 (ink 掩码 uint8 0/1，PNG 坐标系, 参数说明)"""
    rnd = rnd or NetRandom()
    w = h = size
    cv = Canvas(size)
    t = rnd.next(2, 5)
    count = rnd.next(1, 4)
    name = TYPES[type_idx]
    if type_idx == 0:                                           # hollow_triangle
        for _ in range(count):
            n = rnd.next(50, min(w, h) // 4)
            x, y = _pos_in_circle(rnd, w, h, n)
            _polygon_with_gap(cv, rnd, [(x, y - n), (x - n * 0.866, y + n * 0.5),
                                        (x + n * 0.866, y + n * 0.5)])
    elif type_idx == 1:                                         # hollow_ellipse
        for _ in range(count):
            pts = _ellipse_pts(rnd, w, h)
            start = rnd.next(0, 72)
            gap = rnd.next(0, 6)
            for j in range(72):
                j2 = (j + 1) % 72
                skip = gap > 0 and any(j == (start + k) % 72 or j2 == start for k in range(gap))
                if not skip:
                    cv.draw_line(int(pts[j][0]), int(pts[j][1]), int(pts[j2][0]), int(pts[j2][1]))
    elif type_idx == 2:                                         # hollow_square
        for _ in range(count):
            _polygon_with_gap(cv, rnd, _square_pts(rnd, w, h))
    elif type_idx in (3, 4, 5):                                 # solid_*
        t = 0
        for _ in range(count):
            pts = {3: _triangle_pts, 4: _ellipse_pts, 5: _square_pts}[type_idx](rnd, w, h)
            cv.fill_polygon(pts)
    elif type_idx in (6, 7, 8):                                 # curve_*
        for _ in range(count):
            n = rnd.next(80, min(w, h) // 4)
            x, y = _pos_in_circle(rnd, w, h, n)
            if type_idx == 6:
                pts = [(x - n // 2, y), (x - n // 6, y - n * 1.5 / 2),
                       (x + n // 6, y + n * 1.5 / 2), (x + n // 2, y)]
            elif type_idx == 7:
                pts = [(x - n // 3, y - n // 3), (x - n // 3, y + n // 6), (x + n // 3, y + n // 6)]
            else:
                pts = [(x - n // 3, y), (x, y - n // 4), (x + n // 4, y), (x, y + n // 3)]
            cv.draw_curve(pts)
    elif type_idx == 9:                                         # angle_obtuse
        for _ in range(count):
            _angle(cv, rnd, w, h, 120)
    elif type_idx == 10:                                        # angle_right
        for _ in range(count):
            n = rnd.next(80, min(w, h) // 4)
            x, y = _pos_in_circle(rnd, w, h, n)
            cv.draw_line(x - n // 2, y, x, y)
            cv.draw_line(x, y, x, y + n // 2)
    elif type_idx == 11:                                        # angle_acute
        for _ in range(count):
            _angle(cv, rnd, w, h, 45)
    else:
        raise ValueError(type_idx)
    return cv.render(t), {'type': name, 'count': count, 'thickness': t}


def texture_png_to_ink(path_or_img):
    """平台落盘的 defect_*.png（RGBA，墨迹 RGB=0）-> ink 掩码 0/1"""
    img = cv2.imread(path_or_img, cv2.IMREAD_UNCHANGED) if isinstance(path_or_img, str) else path_or_img
    if img.ndim == 2:
        return (img < 128).astype(np.uint8)
    return (img[:, :, :3].max(axis=2) < 128).astype(np.uint8)


# ---------------------------------------------------------------- 相机成像（假平台用）
def disc_polygon(cx=DISC_C_CAM[0], cy=DISC_C_CAM[1], r=DISC_R_CAM, n=16, phase=math.pi / 16):
    a = phase + np.arange(n) * 2 * math.pi / n
    return np.c_[cx + r * np.cos(a), cy + r * np.sin(a)].astype(np.float32)


def render_camera(ink, rng=None, size=(CAM_W, CAM_H)):
    """把纹理贴到圆盘上，渲染一张与平台相机同几何的 BGR 图（用于假平台/离线自测）。

    只需要"几何与明暗关系"与真机一致：深色背景 + 白色 16 边形圆盘 + 深色墨迹。
    """
    rng = rng or np.random.default_rng()
    W, H = size
    k = W / CAM_W
    img = np.empty((H, W, 3), np.uint8)
    img[:] = (80, 73, 53)                                       # 平台背景（BGR，青灰）
    cx, cy, r = DISC_C_CAM[0] * k, DISC_C_CAM[1] * k, DISC_R_CAM * k
    cv2.rectangle(img, (int(cx - 1.25 * r), int(cy - 2.05 * r)), (int(cx + 1.25 * r), int(cy + 1.65 * r)),
                  (22, 22, 24), -1)                             # 黑色治具
    poly = disc_polygon() * k
    plate = cv2.fillPoly(np.zeros((H, W), np.uint8), [np.round(poly * 16).astype(np.int32)], 255,
                         cv2.LINE_AA, 4)
    s = CAM_S * k
    A = np.float32([[s, 0, CAM_OX * k], [0, s, CAM_OY * k]])
    tex = cv2.warpAffine(ink.astype(np.float32), A, (W, H), flags=cv2.INTER_LINEAR)
    white = float(rng.uniform(235, 255))
    darkv = float(rng.uniform(30, 70))
    gray = white - (white - darkv) * np.clip(tex, 0, 1)
    alpha = plate.astype(np.float32) / 255.0
    for c in range(3):
        img[:, :, c] = np.clip(img[:, :, c] * (1 - alpha) + gray * alpha, 0, 255).astype(np.uint8)
    return img


if __name__ == '__main__':
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else 'vnp_defects_preview.png'
    rnd = NetRandom(1)
    tiles = []
    for ti in range(12):
        for _ in range(4):
            ink, meta = generate(ti, rnd)
            t = cv2.cvtColor(((1 - ink) * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
            t = cv2.resize(t, (200, 200), interpolation=cv2.INTER_AREA)
            cv2.putText(t, meta['type'], (3, 195), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)
            cv2.rectangle(t, (0, 0), (199, 199), (0, 0, 255), 1)
            tiles.append(t)
    rows = [np.hstack(tiles[i:i + 8]) for i in range(0, len(tiles), 8)]
    cv2.imwrite(out, np.vstack(rows))
    print('preview ->', out)
