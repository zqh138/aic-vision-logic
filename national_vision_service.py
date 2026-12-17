#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
national_vision_service.py —— 2026 全国视觉逻辑算法应用赛（国赛）视觉识别服务。

相对省赛 vision_service.py 的国赛适配：
  1) 识别引擎换为 national_classifier.analyze_national（4 类独立多标签，支持单缺陷及 2/3/4 种组合，
     4-bit 掩码 1..15，涵盖 缺失/破损/划痕/脏污 及全部组合）。
  2) 库位分配支持国赛"赛题一一对应放置"（由 national_slot_map.json / NAT_SLOT_MAP 配置）：
     - exact_1to1 模式：每个库位 1..12 对应赛题指定的单一或组合缺陷（如 "缺失+破损" -> 5 号位）；
       若同一种组合有多个库位，按序号取下一个空位。
     - grouped_4col 模式：4 列分组兼容模式。
     - 满/未匹配止损：按概率向量的期望得分匹配最相近空位（best_hamming），绝不重复占用同一库位。
  3) 保留全部鲁棒特性：同一件物料重复触发幂等返回原库位、Camera:Reset=True 清轮、
     5001 相机自动重连与积压丢弃、--offline-dir / --once 脱机自测。

用法：
    python3 national_vision_service.py
    python3 national_vision_service.py --slot-map national_slot_map.json
    python3 national_vision_service.py --offline-dir ./imgs --once
"""
import argparse
import glob
import json
import os
import socket
import sys
import threading
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

import cv2
import numpy as np

from national_classifier import analyze_national, load_national_model
from national_defects import NAT_BITS, NAT_CLASSES, label_to_mask, mask_to_label

PLC_CMD_CAMERA_TRIGGER = 'Camera:Trigger=True'
VIRTUAL_CMD_CAMERA_START = 'Camera:Start=True'
PLC_RESPONSE_RESULT = 'Camera:Result={}'

ERROR_INCOMPLETE_IMAGE = -1
ERROR_CONNECTION_TIMEOUT = -2
ERROR_COMMUNICATION_ERROR = -3
ERROR_CONNECTION_REFUSED = -4

N_SLOTS = 12
SAME_PIECE_IOU = 0.60
HERE = os.path.dirname(os.path.abspath(__file__))


def log(msg):
    print(f'{time.strftime("%H:%M:%S")} - {msg}', flush=True)


def load_slot_config(path=None):
    """加载国赛 12 库位映射配置，返回 dict: {slot(1..12): mask(1..15)} 与元信息"""
    cfg_path = path or os.environ.get('NAT_SLOT_MAP') or os.path.join(HERE, 'national_slot_map.json')
    if os.path.exists(cfg_path):
        with open(cfg_path, 'r', encoding='utf-8') as f:
            raw = json.load(f)
    else:
        raw = {
            'mode': 'exact_1to1',
            'layout': 'col_major',
            'overflow': 'best_hamming',
            'slots': {str(i): NAT_CLASSES[(i - 1) // 3] for i in range(1, 13)},
        }
    slot_masks = {}
    for k, v in raw.get('slots', {}).items():
        slot_masks[int(k)] = label_to_mask(v)
    for s in range(1, N_SLOTS + 1):
        slot_masks.setdefault(s, 0)
    return {
        'path': cfg_path,
        'mode': raw.get('mode', 'exact_1to1'),
        'layout': raw.get('layout', 'col_major'),
        'overflow': raw.get('overflow', 'best_hamming'),
        'slot_masks': slot_masks,
    }


def piece_signature(info):
    ink = info.get('ink')
    if ink is None:
        return None
    small = cv2.resize(ink.astype(np.float32), (64, 64), interpolation=cv2.INTER_AREA) > 0.05
    return cv2.dilate(small.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)


class NationalRoundTable:
    """国赛一轮（12 件）库位决策器：支持一比一精确库位映射、重复触发幂等、安全溢出止损"""

    def __init__(self, slot_cfg):
        self.lock = threading.Lock()
        self.slot_masks = dict(slot_cfg['slot_masks'])   # 1..12 -> 4-bit mask
        self.overflow = slot_cfg.get('overflow', 'best_hamming')
        self.reset()

    def reset(self):
        with self.lock:
            self._clear()

    def _clear(self):
        self.occupied = {s: None for s in range(1, N_SLOTS + 1)}
        self.history = []

    def _match_piece(self, sig):
        if sig is None:
            return None
        best, hit = 0.0, None
        for h in self.history:
            hs = h.get('sig')
            if hs is None:
                continue
            iou = float((sig & hs).sum()) / max(int((sig | hs).sum()), 1)
            if iou > best:
                best, hit = iou, h
        return hit if best >= SAME_PIECE_IOU else None

    @staticmethod
    def _slot_prob_score(probs, target_mask):
        """给定四类独立概率 [p0,p1,p2,p3]，计算与目标掩码的对数似然相似度"""
        eps = 1e-4
        score = 0.0
        for i, bit in enumerate(NAT_BITS):
            p = float(np.clip(probs[i], eps, 1.0 - eps))
            score += float(np.log(p)) if (target_mask & bit) else float(np.log(1.0 - p))
        return score

    def decide(self, mask, probs, sig):
        """返回 (库位号 或 错误码, 组合标签, 说明)"""
        with self.lock:
            lbl = mask_to_label(mask)
            dup = self._match_piece(sig)
            if dup is not None:
                dup['sig'] = sig
                return dup['slot'], dup['label'], f'同一件物料重复触发，原分配 {dup["slot"]} 号，幂等返回'

            if all(v is not None for v in self.occupied.values()):
                self._clear()
                log('上一轮 12 个库位已分配完，自动开启新一轮')

            free_slots = [s for s in range(1, N_SLOTS + 1) if self.occupied[s] is None]
            exact_free = [s for s in free_slots if self.slot_masks.get(s) == mask]

            if exact_free:
                slot = exact_free[0]
                why = f'精确匹配 {lbl}(mask={mask}) -> {slot}号库位'
            else:
                if self.overflow == 'error':
                    return ERROR_INCOMPLETE_IMAGE, lbl, f'{lbl}(mask={mask}) 无匹配空库位，按 error 策略报错'
                # 按四类概率对所有空闲库位计算匹配度（优先未占用且最相似的赛题库位）
                if self.overflow == 'anywhere':
                    slot = free_slots[0]
                else:
                    slot = max(free_slots, key=lambda s: self._slot_prob_score(probs, self.slot_masks.get(s, 0)))
                want_lbl = mask_to_label(self.slot_masks.get(slot, 0))
                why = f'{lbl}(mask={mask}) 原匹配位已满或未定义 -> 止损分派 {slot}号位(原定:{want_lbl})'

            self.occupied[slot] = mask
            self.history.append({'slot': slot, 'mask': mask, 'label': lbl, 'probs': list(probs), 'sig': sig})
            return slot, lbl, why


def recv_exact(sock, n, timeout):
    sock.settimeout(timeout)
    buf = b''
    while len(buf) < n:
        try:
            chunk = sock.recv(min(65536, n - len(buf)))
        except socket.timeout:
            raise TimeoutError(f'接收超时（已收 {len(buf)}/{n} 字节）')
        if not chunk:
            raise ConnectionError(f'对端关闭连接（已收 {len(buf)}/{n} 字节）')
        buf += chunk
    return buf


class CameraLink:
    def __init__(self, host, port, timeout=15.0):
        self.host, self.port, self.timeout = host, port, timeout
        self.sock = None
        self.lock = threading.Lock()

    def connect(self):
        try:
            s = socket.create_connection((self.host, self.port), timeout=5.0)
            s.settimeout(self.timeout)
            self.sock = s
            log(f'已连接平台相机 {self.host}:{self.port}')
            return True
        except OSError as e:
            self.sock = None
            log(f'连接平台相机失败 {self.host}:{self.port}: {e}')
            return False

    def _drain(self):
        self.sock.setblocking(False)
        dropped = 0
        try:
            while True:
                d = self.sock.recv(65536)
                if not d:
                    raise ConnectionError('相机断开连接')
                dropped += len(d)
        except BlockingIOError:
            pass
        finally:
            self.sock.setblocking(True)
            self.sock.settimeout(self.timeout)
        if dropped:
            log(f'已丢弃相机积压数据 {dropped} 字节')

    def capture(self):
        with self.lock:
            for attempt in range(2):
                if self.sock is None and not self.connect():
                    return None, ERROR_CONNECTION_REFUSED
                try:
                    self._drain()
                    self.sock.sendall(VIRTUAL_CMD_CAMERA_START.encode('utf-8'))
                    head = recv_exact(self.sock, 4, self.timeout)
                    size = int.from_bytes(head, 'big')
                    if size <= 0 or size > 50 * 1024 * 1024:
                        raise ValueError(f'异常图像长度: {size}')
                    data = recv_exact(self.sock, size, self.timeout)
                    return data, None
                except TimeoutError as e:
                    log(f'取图超时: {e}')
                    self._close()
                    return None, ERROR_CONNECTION_TIMEOUT
                except (ConnectionError, OSError, ValueError) as e:
                    log(f'相机通信异常（第 {attempt + 1} 次）: {e}')
                    self._close()
                    if attempt == 0:
                        continue
                    return None, ERROR_COMMUNICATION_ERROR
        return None, ERROR_COMMUNICATION_ERROR

    def _close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


class NationalVisionService:
    def __init__(self, plc_host, plc_port, cam_host, cam_port, slot_cfg, timeout=15.0, save_dir=None):
        self.plc_host, self.plc_port = plc_host, plc_port
        self.cam = CameraLink(cam_host, cam_port, timeout)
        self.table = NationalRoundTable(slot_cfg)
        self.save_dir = save_dir
        self.seq = 0
        self.clients_lock = threading.Lock()
        self.active_clients = 0
        self.stop_event = threading.Event()
        self.srv = None
        if save_dir:
            os.makedirs(save_dir, exist_ok=True)

    def _save(self, img_bytes):
        if not self.save_dir:
            return
        self.seq += 1
        name = f'Image_Nat_{time.strftime("%Y%m%d_%H%M%S")}_{self.seq:04d}.png'
        with open(os.path.join(self.save_dir, name), 'wb') as f:
            f.write(img_bytes)

    def process_once(self):
        t0 = time.time()
        data, err = self.cam.capture()
        if err is not None:
            return err, f'取图失败（错误码 {err}）'
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return ERROR_INCOMPLETE_IMAGE, '图像解码失败'
        self._save(data)
        mask, lbl, info = analyze_national(img, keep_ink=True)
        dt_ms = (time.time() - t0) * 1000
        if mask == 0:
            return ERROR_INCOMPLETE_IMAGE, f'未检出缺陷（{dt_ms:.0f}ms）'
        sig = piece_signature(info)
        slot, _, why = self.table.decide(mask, info['probs'], sig)
        return slot, f'识别={lbl}（probs={info["probs"]}，{dt_ms:.0f}ms）{why}'

    def _handle_plc(self, conn, addr):
        with self.clients_lock:
            self.active_clients += 1
            first = (self.active_clients == 1)
        if first:
            self.table.reset()
            log(f'PLC 客户端已连接 {addr[0]}:{addr[1]}（新会话，本轮状态已清空）')
        else:
            log(f'PLC 附加连接 {addr[0]}:{addr[1]}（保留当前轮次状态）')

        buf = ''
        try:
            while not self.stop_event.is_set():
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk.decode('utf-8', errors='ignore')
                while buf:
                    if PLC_CMD_CAMERA_TRIGGER in buf:
                        idx = buf.index(PLC_CMD_CAMERA_TRIGGER)
                        buf = buf[idx + len(PLC_CMD_CAMERA_TRIGGER):]
                        log(f'收到触发命令: {PLC_CMD_CAMERA_TRIGGER}')
                        val, desc = self.process_once()
                        resp = PLC_RESPONSE_RESULT.format(val)
                        conn.sendall(resp.encode('utf-8'))
                        log(f'-> {desc}；返回 {resp}')
                    elif 'Camera:Reset=True' in buf:
                        idx = buf.index('Camera:Reset=True')
                        buf = buf[idx + len('Camera:Reset=True'):]
                        self.table.reset()
                        log('收到复位命令，本轮状态已清空')
                    elif 'PING' in buf:
                        idx = buf.index('PING')
                        buf = buf[idx + 4:]
                        conn.sendall(b'PONG')
                    else:
                        if len(buf) > 4096:
                            buf = ''
                        break
        except (ConnectionError, OSError) as e:
            log(f'PLC 连接异常: {e}')
        finally:
            try:
                conn.close()
            except OSError:
                pass
            with self.clients_lock:
                self.active_clients -= 1
            log(f'PLC 客户端断开 {addr[0]}:{addr[1]}')

    def serve(self):
        self.cam.connect()
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind((self.plc_host, self.plc_port))
        self.srv.listen(4)
        self.srv.settimeout(1.0)
        log(f'国赛视觉服务端已启动 {self.plc_host}:{self.plc_port}，等待 PLC 连接...')
        while not self.stop_event.is_set():
            try:
                conn, addr = self.srv.accept()
            except socket.timeout:
                continue
            threading.Thread(target=self._handle_plc, args=(conn, addr), daemon=True).start()


def run_offline(img_dir, slot_cfg, once=False):
    files = sorted(glob.glob(os.path.join(img_dir, '*.png')) + glob.glob(os.path.join(img_dir, '*.jpg')))
    if not files:
        sys.exit(f'离线目录无图片: {img_dir}')
    table = NationalRoundTable(slot_cfg)
    for p in files:
        im = cv2.imread(p)
        if im is None:
            continue
        t0 = time.time()
        mask, lbl, info = analyze_national(im, keep_ink=True)
        dt_ms = (time.time() - t0) * 1000
        if mask == 0:
            print(f'{os.path.basename(p)}: 未检出缺陷 ({dt_ms:.1f}ms)')
        else:
            slot, _, why = table.decide(mask, info['probs'], piece_signature(info))
            print(f'{os.path.basename(p)}: {lbl} (mask={mask}, probs={info["probs"]}, {dt_ms:.1f}ms) -> {slot}号库位 ({why})')
        if once:
            break


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--plc-host', default=os.environ.get('PLC_HOST', '0.0.0.0'))
    ap.add_argument('--plc-port', type=int, default=int(os.environ.get('PLC_PORT', '50050')))
    ap.add_argument('--cam-host', default=os.environ.get('CAM_HOST', '127.0.0.1'))
    ap.add_argument('--cam-port', type=int, default=int(os.environ.get('CAM_PORT', '5001')))
    ap.add_argument('--slot-map', default=None, help='国赛 12 库位映射 JSON 路径')
    ap.add_argument('--timeout', type=float, default=float(os.environ.get('TIMEOUT', '15')))
    ap.add_argument('--save-dir', default=os.environ.get('SAVE_DIR', 'received_images_national'))
    ap.add_argument('--offline-dir', default=None)
    ap.add_argument('--once', action='store_true')
    args = ap.parse_args()

    slot_cfg = load_slot_config(args.slot_map)
    ver = load_national_model(optional=True) or 'geo-only'
    log('=' * 60)
    log(f'国赛视觉识别服务启动 | 模型={ver} | 模式={slot_cfg["mode"]} | 布局={slot_cfg["layout"]}')
    for s in range(1, 13):
        log(f'  库位 {s:2d} <-> {mask_to_label(slot_cfg["slot_masks"][s])} (mask={slot_cfg["slot_masks"][s]})')
    log('=' * 60)

    if args.offline_dir:
        run_offline(args.offline_dir, slot_cfg, once=args.once)
        return

    svc = NationalVisionService(args.plc_host, args.plc_port, args.cam_host, args.cam_port,
                                slot_cfg, timeout=args.timeout, save_dir=args.save_dir)
    try:
        svc.serve()
    except KeyboardInterrupt:
        log('收到退出信号')


if __name__ == '__main__':
    main()
