#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
classifier.py —— 缺陷识别（v2）：相机图 -> 纹理坐标系 -> 轻量 CNN（纯 numpy 推理）。

为什么换掉 v1 的规则法（legacy/classifier_rules.py）：
  v1 的阈值是在"自造的随机旋转合成图"上调出来的，和平台真实缺陷分布不一致；真机上细笔画被
  缩放磨平后，钝角/曲线的规则判据互相打架（angle_obtuse 反复误判划痕），一个错点又通过库位
  退让连锁，最后一轮 12 件只判绿约 8 件。

v2 的做法（全部基于平台源码和真机标定，不靠猜）：
  1) 几何归一化：平台把 512x512 缺陷纹理贴在圆盘顶面，相机图里 纹理像素 -> 相机像素 是纯
     缩放+平移（14 组实心块质心标定，残差 0.19 px）。检测圆盘 16 边形外接圆 -> 反算回纹理坐标，
     取盘内"比白底暗"的像素 = 墨迹。真机 73 张相机图还原出的掩码与平台落盘纹理 IoU 均值 0.95。
  2) 分类：平台 FailureImageGenerator 已逐行移植为 vnp_defects.py，可以无限生成与真机
     **同分布**的带标签纹理；用它训练一个 6 层小 CNN（12 种形态 -> 4 类），全局最大池化
     天然支持"一张图 1~3 个、互相重叠"的情况。权重存 model/defect_cnn.npz，推理只用 numpy。

接口与 v1 相同：
    analyze(bgr, verbose=False) -> (类别 或 None, info)
    classify_bytes(png_bytes)   -> 1..4 / -1（解码失败）/ 0（无墨迹）
单张调试：
    python3 classifier.py some.png --verbose
"""
import os
import sys

import cv2
import numpy as np

from vnp_defects import (CAM_W, CLASS_OF_TYPE, CLASSES, DISC_C_CAM, DISC_R_CAM, DISC_R_TEX,
                         TEX, TEX_C, TYPES)

MODEL_PATH = os.environ.get('DEFECT_MODEL',
                            os.path.join(os.path.dirname(os.path.abspath(__file__)), 'model', 'defect_cnn.npz'))
NET_IN = 256                 # 网络输入边长（纹理 512 -> 256）
INK_RATIO = 0.64             # 墨迹阈值 = 0.64 × 白底亮度（真机：白 255、线 74、实心 66，取中点）
MIN_INK_PX = 40              # 纹理坐标系下少于此像素数视为"没有缺陷标记"


# ---------------------------------------------------------------- 1) 几何归一化
def _find_disc(gray):
    """返回 (cx, cy, R, hull[N,2], ok)；ok=False 时用标定几何兜底"""
    H, W = gray.shape
    det = min(1.0, 1024.0 / max(H, W))
    small = cv2.resize(gray, None, fx=det, fy=det, interpolation=cv2.INTER_AREA) if det < 1 else gray
    _, bw = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    cs, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    k = W / CAM_W
    fallback = (DISC_C_CAM[0] * k, DISC_C_CAM[1] * k, DISC_R_CAM * k)
    if cs:
        hull = cv2.convexHull(max(cs, key=cv2.contourArea)).reshape(-1, 2).astype(np.float32) / det
        (cx, cy), R = cv2.minEnclosingCircle(hull)
        fill = cv2.contourArea(hull) / max(np.pi * R * R, 1.0)
        # 合法性：形状接近圆（16 边形填充率 ≈0.97）、整盘在画面内、不至于太小。
        # 不限定与标定值一致：相机视野/分辨率变了，按检测到的圆盘反算纹理坐标照样成立。
        inside = cx - R > 2 and cy - R > 2 and cx + R < W - 2 and cy + R < H - 2
        if fill > 0.9 and inside and R > 0.05 * min(H, W):
            return cx, cy, R, hull, True
    cx, cy, R = fallback
    a = np.pi / 16 + np.arange(16) * np.pi / 8
    return cx, cy, R, np.c_[cx + R * np.cos(a), cy + R * np.sin(a)].astype(np.float32), False


def to_texture(bgr):
    """相机图 -> 纹理坐标系（512x512）的墨迹掩码 uint8 0/1，以及几何信息"""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    H, W = gray.shape
    cx, cy, R, hull, ok = _find_disc(gray)
    s = R / DISC_R_TEX                                   # 每个纹理像素对应的相机像素数
    x0 = max(0, int(cx - R) - 8); x1 = min(W, int(cx + R) + 9)
    y0 = max(0, int(cy - R) - 8); y1 = min(H, int(cy + R) + 9)
    crop = gray[y0:y1, x0:x1]
    k = int(round(s))
    if k > 1:                                            # 先按缩放倍数做盒式平均，避免下采样混叠
        crop = cv2.blur(crop, (k, k))
    A = np.float32([[s, 0, cx - s * TEX_C[0] - x0], [0, s, cy - s * TEX_C[1] - y0]])
    tex = cv2.warpAffine(crop, A, (TEX, TEX), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                         borderValue=0)
    hull_t = (hull - np.float32([cx, cy])) / s + np.float32(TEX_C)
    plate = cv2.fillPoly(np.zeros((TEX, TEX), np.uint8), [np.round(hull_t).astype(np.int32)], 1)
    plate = cv2.erode(plate, np.ones((5, 5), np.uint8))
    vals = tex[plate > 0]
    white = float(np.percentile(vals, 75)) if vals.size else 255.0
    ink = ((tex < INK_RATIO * white) & (plate > 0)).astype(np.uint8)
    return ink, {'disc': (float(cx), float(cy), float(R)), 'disc_ok': ok, 'scale': float(s),
                 'white': white, 'ink_px': int(ink.sum())}


def ink_to_input(ink):
    """512 掩码 -> 256 网络输入（面积平均，细线变成灰度而不是消失）"""
    return cv2.resize(ink.astype(np.float32), (NET_IN, NET_IN), interpolation=cv2.INTER_AREA)


# ---------------------------------------------------------------- 2) CNN（numpy 推理）
def _conv3x3(x, w, b):
    """x: (C,H,W)  w: (O,C,3,3)  same padding，与 torch.nn.Conv2d(padding=1) 逐元素一致"""
    C, H, W = x.shape
    xp = np.pad(x, ((0, 0), (1, 1), (1, 1)))
    cols = np.lib.stride_tricks.sliding_window_view(xp, (3, 3), axis=(1, 2))   # (C,H,W,3,3)
    cols = cols.transpose(1, 2, 0, 3, 4).reshape(H * W, C * 9)
    y = cols @ w.reshape(w.shape[0], -1).T + b
    return y.T.reshape(-1, H, W)


class _Net:
    def __init__(self, path):
        d = np.load(path)
        self.n = int(d['n_conv'])
        self.convs = [(d[f'w{i}'].astype(np.float32), d[f'b{i}'].astype(np.float32),
                       bool(d[f'pool{i}'])) for i in range(self.n)]
        self.fc_w, self.fc_b = d['fc_w'].astype(np.float32), d['fc_b'].astype(np.float32)
        self.version = str(d['version']) if 'version' in d else '?'

    def logits(self, x):
        x = x[None].astype(np.float32)
        for w, b, pool in self.convs:
            x = np.maximum(_conv3x3(x, w, b), 0)         # BN 已在导出时折叠进 w/b
            if pool:
                C, H, W = x.shape
                x = x.reshape(C, H // 2, 2, W // 2, 2).max(axis=(2, 4))
        return self.fc_w @ x.max(axis=(1, 2)) + self.fc_b


_NET = None


def _net():
    global _NET
    if _NET is None:
        if not os.path.exists(MODEL_PATH):
            raise FileNotFoundError(f'缺少模型权重 {MODEL_PATH}（用 train_cnn.py 生成）')
        _NET = _Net(MODEL_PATH)
    return _NET


def load_model():
    """启动时调用：权重缺失立即报错，而不是等到第一次触发"""
    return _net().version


def predict_types(ink):
    """返回 12 种形态的概率（顺序同 vnp_defects.TYPES）"""
    z = _net().logits(ink_to_input(ink))
    e = np.exp(z - z.max())
    return e / e.sum()


def class_probs(type_probs):
    return np.array([type_probs[3 * i:3 * i + 3].sum() for i in range(4)])


def analyze(bgr, verbose=False, keep_ink=False):
    """返回 (类别 或 None, info)；keep_ink=True 时 info['ink'] 带回纹理坐标系掩码"""
    ink, info = to_texture(bgr)
    if keep_ink:
        info['ink'] = ink
    if info['ink_px'] < MIN_INK_PX:
        info['error'] = 'no ink'
        return None, info
    p = predict_types(ink)
    pc = class_probs(p)
    t = int(np.argmax(p))
    info.update({'type': TYPES[t], 'type_probs': p.tolist(), 'class_probs': pc.tolist(),
                 'confidence': float(pc.max()), 'model': _net().version})
    cls = CLASSES[int(np.argmax(pc))]
    if verbose:
        cx, cy, R = info['disc']
        print(f'圆盘: 中心=({cx:.0f},{cy:.0f}) R={R:.0f}{"" if info["disc_ok"] else "（检测失败，用标定值）"} '
              f'缩放={info["scale"]:.3f} 白底={info["white"]:.0f} 墨迹={info["ink_px"]}px')
        for i in np.argsort(-p)[:4]:
            print(f'  {TYPES[i]:16s} {p[i]:.4f}  ({CLASS_OF_TYPE[i]})')
        print('  类别概率: ' + '  '.join(f'{c}={v:.4f}' for c, v in zip(CLASSES, pc)))
    return cls, info


def classify_bytes(data):
    """输入图片字节，返回 1..4（类别序号）/ -1 解码失败 / 0 没有缺陷标记"""
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return -1
    cls, _ = analyze(img)
    return 0 if cls is None else CLASSES.index(cls) + 1


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit('用法: python3 classifier.py 图片.png [--verbose] [--dump 掩码输出.png]')
    img = cv2.imread(sys.argv[1], cv2.IMREAD_COLOR)
    if img is None:
        sys.exit(f'读不了图片: {sys.argv[1]}')
    cls, info = analyze(img, verbose='--verbose' in sys.argv)
    if '--dump' in sys.argv:
        out = sys.argv[sys.argv.index('--dump') + 1]
        cv2.imwrite(out, (1 - to_texture(img)[0]) * 255)
        print(f'纹理坐标系掩码 -> {out}')
    print(f'>>> 判定: {cls}' + (f'（{info["type"]}，置信度 {info["confidence"]:.3f}）' if cls else ''))
