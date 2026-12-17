#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mock_platform_national.py —— 国赛（2026 多标签缺陷 + 12 库位一一对应）本地假平台。

与 mock_platform.py 共用相同的 50005 / 5001 TCP 协议和 SmoothDamp 运动模型，
但上料图与判分规则按国赛标准切换：
  - 按 national_slot_map.json 的 1..12 号赛题映射，随机打乱顺序依次上料 12 件；
  - 每件用 national_defects.generate_national_disc(..., domain='camera') 贴到 4096×3000 相机图上；
  - 放料后校验实际落位是否与该件在赛题映射中指定的库位（或同掩码库位）一致，输出真值判分。
"""
import argparse
import json
import os
import random
import socket
import struct
import threading
import time

import cv2
import numpy as np

from national_defects import generate_national_disc, mask_to_label
from national_vision_service import load_slot_config

SLOT_X = [19.0, 84.0, 149.0, 214.0]
SLOT_Y = [30.0, 150.0, 270.0]
SLOT_Z = 184.0
SLOT_POS = [(x, y, SLOT_Z) for x in SLOT_X for y in SLOT_Y]

UNITY_FIXED_DT = 0.02
MM_PER_UNIT = 100.0
CAM_W, CAM_H = 4096, 3000
DISC_C_CAM = (2246.0, 1498.0)
DISC_R_CAM = 210.0 * 2.8636


def slot_index(x, y):
    for i, (sx, sy, _) in enumerate(SLOT_POS):
        if abs(x - sx) <= 12 and abs(y - sy) <= 25:
            return i + 1
    return None


def smoothdamp(current, target, velocity, smooth_time, dt):
    smooth_time = max(1e-4, smooth_time)
    omega = 2.0 / smooth_time
    x = omega * dt
    exp = 1.0 / (1.0 + x + 0.48 * x * x + 0.235 * x * x * x)
    change = current - target
    temp = (velocity + omega * change) * dt
    new_vel = (velocity - omega * temp) * exp
    return target + (change + temp) * exp, new_vel


def render_camera_frame(mask, rng, cam_scale=1.0):
    disc_bgr, _ = generate_national_disc(mask, rng=rng, domain='camera')
    # 将 512x512（圆心 256, 半径 200）贴到 4096x3000 暗灰工作台中央圆盘位置
    w = int(round(CAM_W * cam_scale))
    h = int(round(CAM_H * cam_scale))
    bg = np.full((h, w, 3), 58, dtype=np.uint8)
    s = (DISC_R_CAM * cam_scale) / 200.0
    cx = DISC_C_CAM[0] * cam_scale
    cy = DISC_C_CAM[1] * cam_scale
    # 把圆盘区域提取后按比例缩放到相机帧
    x0 = int(round(cx - 256.0 * s))
    y0 = int(round(cy - 256.0 * s))
    sz = int(round(512.0 * s))
    resized = cv2.resize(disc_bgr, (sz, sz), interpolation=cv2.INTER_LINEAR)
    yy, xx = np.ogrid[:sz, :sz]
    r_d = np.sqrt((xx - sz * 0.5) ** 2 + (yy - sz * 0.5) ** 2)
    alpha = (r_d <= (200.0 * s + 1.5))
    roi = bg[y0:y0 + sz, x0:x0 + sz]
    roi[alpha] = resized[alpha]
    ok, enc = cv2.imencode('.png', bg)
    return enc.tobytes() if ok else b''


class NationalMachineSim:
    def __init__(self, slot_cfg, seed=2026):
        self.lock = threading.Lock()
        self.slot_masks = dict(slot_cfg['slot_masks'])
        self.rng = np.random.default_rng(seed)
        self.py_rng = random.Random(seed)
        self._wx = [0.0, 2.40, 0.48]
        self._wv = [0.0, 0.0, 0.0]
        self._smooth_time = [0.3, 0.3, 0.3]
        self.pool = []
        self.current_mask = 1
        self.current_png = b''
        self.on_stand = False
        self.servos = {
            ax: {'name': ax, 'SpeedSetting': 0.0, 'PositionSetting': 0.0, 'Acceleration': 0.0,
                 'Start': False, 'SpeedFeedback': 0.0,
                 'PositionFeedback': self._wx[i] * MM_PER_UNIT, 'Moving': False, 'Arrived': True}
            for i, ax in enumerate(('ServoX', 'ServoY', 'ServoZ'))
        }
        self.dio = {'SuctionEnable': False, 'SuctionDisable': True, 'MaterialFeed': False,
                    'SuctionEnabled': False, 'SuctionDisabled': True,
                    'MaterialInPosition': False, 'Start': True}
        self.holding = None
        self.occupied = {}
        self.records = []
        self.last_feed = False
        self.last_suction = False

    def _refill_pool(self):
        self.pool = [self.slot_masks[s] for s in range(1, 13)]
        self.py_rng.shuffle(self.pool)

    def spawn_material(self, cam_scale=1.0):
        if not self.pool:
            self._refill_pool()
        self.current_mask = self.pool.pop(0)
        self.current_png = render_camera_frame(self.current_mask, self.rng, cam_scale=cam_scale)
        self.on_stand = True
        self.dio['MaterialInPosition'] = True

    def step(self, dt=UNITY_FIXED_DT, cam_scale=1.0):
        with self.lock:
            feed = self.dio['MaterialFeed']
            if feed and not self.on_stand and self.holding is None:
                self.spawn_material(cam_scale=cam_scale)
            self.last_feed = feed

            suc = self.dio['SuctionEnable']
            if suc and not self.last_suction and self.on_stand and self.holding is None:
                x, y, z = [self._wx[i] * MM_PER_UNIT for i in range(3)]
                if abs(x - 266.0) < 15 and abs(y - 283.0) < 15 and abs(z - 48.0) < 15:
                    self.holding = self.current_mask
                    self.on_stand = False
                    self.dio['MaterialInPosition'] = False
                    self.dio['SuctionEnabled'] = True
                    self.dio['SuctionDisabled'] = False
            elif not suc and self.last_suction and self.holding is not None:
                x, y, z = [self._wx[i] * MM_PER_UNIT for i in range(3)]
                s = slot_index(x, y)
                placed_mask = self.holding
                self.holding = None
                self.dio['SuctionEnabled'] = False
                self.dio['SuctionDisabled'] = True
                if s is not None and s not in self.occupied:
                    self.occupied[s] = placed_mask
                    ok = (self.slot_masks.get(s) == placed_mask)
                    self.records.append((s, placed_mask, self.slot_masks.get(s), ok))
                    print(f'[国赛假平台] 放置库位 {s:2d}: 实测={mask_to_label(placed_mask)} '
                          f'| 库位要求={mask_to_label(self.slot_masks.get(s, 0))} -> {"正确 ✓" if ok else "错误 ✗"}',
                          flush=True)
                else:
                    self.records.append((s, placed_mask, None, False))
                    print(f'[国赛假平台] 非法/重复放置库位 {s} -> 错误 ✗', flush=True)
            self.last_suction = suc

            for i, ax in enumerate(('ServoX', 'ServoY', 'ServoZ')):
                sv = self.servos[ax]
                if not sv['Start']:
                    sv['Moving'] = False
                    sv['SpeedFeedback'] = 0.0
                    self._wv[i] = 0.0
                    continue
                spd = max(1.0, min(5.0, float(sv['SpeedSetting'] or 2.0)))
                tgt_w = float(sv['PositionSetting']) / MM_PER_UNIT
                self._smooth_time[i] = abs(tgt_w - self._wx[i]) / spd
                nxt, vel = smoothdamp(self._wx[i], tgt_w, self._wv[i], self._smooth_time[i], dt)
                self._wx[i], self._wv[i] = nxt, vel
                pos_mm = nxt * MM_PER_UNIT
                sv['PositionFeedback'] = round(pos_mm, 2)
                sv['SpeedFeedback'] = round(abs(vel) * MM_PER_UNIT, 1)
                sv['Arrived'] = abs(pos_mm - sv['PositionSetting']) < 0.5
                sv['Moving'] = not sv['Arrived']

    def snapshot(self):
        with self.lock:
            return {
                'ServoX': dict(self.servos['ServoX']),
                'ServoY': dict(self.servos['ServoY']),
                'ServoZ': dict(self.servos['ServoZ']),
                'DIO': dict(self.dio),
            }

    def apply_cmd(self, obj):
        with self.lock:
            for ax in ('ServoX', 'ServoY', 'ServoZ'):
                if ax in obj:
                    for k in ('SpeedSetting', 'PositionSetting', 'Acceleration', 'Start'):
                        if k in obj[ax]:
                            self.servos[ax][k] = obj[ax][k]
            if 'DIO' in obj:
                for k in ('SuctionEnable', 'SuctionDisable', 'MaterialFeed'):
                    if k in obj['DIO']:
                        self.dio[k] = bool(obj['DIO'][k])


def run_mock(machine_port=50005, camera_port=5001, slot_map=None, cam_scale=0.5, seed=2026):
    cfg = load_slot_config(slot_map)
    sim = NationalMachineSim(cfg, seed=seed)
    stop_ev = threading.Event()

    def sim_loop():
        while not stop_ev.is_set():
            sim.step(UNITY_FIXED_DT, cam_scale=cam_scale)
            time.sleep(UNITY_FIXED_DT)

    def handle_machine(conn):
        dec = json.JSONDecoder()
        buf = ''
        try:
            conn.settimeout(0.02)
            while not stop_ev.is_set():
                try:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    buf += chunk.decode('utf-8', 'ignore')
                    while buf.strip():
                        try:
                            obj, end = dec.raw_decode(buf.lstrip())
                        except ValueError:
                            buf = buf.lstrip()
                            break
                        buf = buf.lstrip()[end:]
                        sim.apply_cmd(obj)
                except socket.timeout:
                    pass
                conn.sendall(json.dumps(sim.snapshot()).encode('utf-8'))
        except OSError:
            pass
        finally:
            conn.close()

    def machine_srv():
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('0.0.0.0', machine_port))
        s.listen(2)
        s.settimeout(0.5)
        while not stop_ev.is_set():
            try:
                c, _ = s.accept()
                threading.Thread(target=handle_machine, args=(c,), daemon=True).start()
            except socket.timeout:
                continue
        s.close()

    def camera_srv():
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('0.0.0.0', camera_port))
        s.listen(2)
        s.settimeout(0.5)
        while not stop_ev.is_set():
            try:
                c, _ = s.accept()
            except socket.timeout:
                continue
            try:
                c.settimeout(0.5)
                while not stop_ev.is_set():
                    try:
                        d = c.recv(1024)
                    except socket.timeout:
                        continue
                    if not d:
                        break
                    if b'Camera:Start=True' in d:
                        with sim.lock:
                            png = sim.current_png
                        if not png:
                            png = render_camera_frame(1, sim.rng, cam_scale=cam_scale)
                        c.sendall(struct.pack('>I', len(png)) + png)
            except OSError:
                pass
            finally:
                c.close()
        s.close()

    threading.Thread(target=sim_loop, daemon=True).start()
    threading.Thread(target=machine_srv, daemon=True).start()
    threading.Thread(target=camera_srv, daemon=True).start()
    return sim, stop_ev


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--machine-port', type=int, default=50005)
    ap.add_argument('--camera-port', type=int, default=5001)
    ap.add_argument('--slot-map', default=None)
    ap.add_argument('--cam-scale', type=float, default=0.5)
    ap.add_argument('--seed', type=int, default=2026)
    args = ap.parse_args()
    sim, stop_ev = run_mock(args.machine_port, args.camera_port, args.slot_map, args.cam_scale, args.seed)
    print(f'国赛假平台已启动：机器 {args.machine_port} / 相机 {args.camera_port}')
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        stop_ev.set()
