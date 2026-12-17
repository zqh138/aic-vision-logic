#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
vision_service.py —— 无界面视觉识别服务（可容器化部署）。

这是**比赛交付形态**：官方给的 VisionApp 是带 Tkinter 界面的开发调试工具，
不能直接用于 Podman/Docker 脱机部署；本文件把它的通信部分（协议与错误码完全一致）
保留、把界面部分去掉，并把 process_image 换成 classifier 的真实识别 + 库位分配。

通信（与手册 3.2.3 一致）：
    PLC -> 本服务(server, 默认 50050)   : "Camera:Trigger=True"
    本服务 -> 平台相机(client, 5001)     : "Camera:Start=True"
    平台相机 -> 本服务                   : 4 字节大端长度 + 图像字节
    本服务 -> PLC                        : "Camera:Result={值}"
        {值} = 1..12 库位号（放对得分）；错误码 -1 图像不完整 / -2 超时 / -3 通信错误 / -4 连接拒绝

库位分配（识别结果 -> 库位号）：
    列 = 缺陷类别，行 = 该列下一个空位（自上而下）。
    列↔类别映射默认 孔洞,污渍,划痕,破损 —— 这不是假设，是从平台程序集
    Assembly-CSharp.dll 逆向证实的：缺陷生成器注册顺序（hollow_* / solid_* /
    curve_* / angle_* 各占连续三个下标）与 examCheck 的判分 tag 分组完全对应。
    证据链见 列类别映射_已证实.md。仅当真机四列物理排列不同才需用 SLOT_MAP 覆盖。
    平台判分规则：放对本列得绿，放错不得分；同一库位不得重复放。
    若目标列已满 -> 按 --overflow 策略处理（error 报错 / anywhere 退让到空位）。

配置全部可用环境变量覆盖（容器里用 env 传参）：
    PLC_HOST(0.0.0.0) PLC_PORT(50050) CAM_HOST(127.0.0.1) CAM_PORT(5001)
    SLOT_MAP(孔洞,污渍,划痕,破损) TIMEOUT(15) SAVE_DIR(received_images) OVERFLOW(anywhere)

用法：
    python3 vision_service.py                          # 正常服务
    python3 vision_service.py --offline-dir ./imgs     # 离线：不连相机，从目录取图（自测用）
    python3 vision_service.py --once                   # 处理一张后退出（自测用）
"""
import argparse
import io
import os
import socket
import struct
import sys
import threading
import time

import numpy as np

from classifier import CLASSES, analyze

# ---- 协议常量（与官方 config.py 一致）----
PLC_CMD_CAMERA_TRIGGER = 'Camera:Trigger=True'
VIRTUAL_CMD_CAMERA_START = 'Camera:Start=True'
PLC_RESPONSE_RESULT = 'Camera:Result={}'

ERROR_INCOMPLETE_IMAGE = -1
ERROR_CONNECTION_TIMEOUT = -2
ERROR_COMMUNICATION_ERROR = -3
ERROR_CONNECTION_REFUSED = -4

COLUMNS = 4
ROWS = 3
N_SLOTS = COLUMNS * ROWS


def log(msg):
    print(f'{time.strftime("%H:%M:%S")} - {msg}', flush=True)


def slot_no(col, row):
    """列(1-4) 行(1-3) -> 库位号 1-12（按手册：列自上而下编号）"""
    return (col - 1) * ROWS + row


class SlotTable:
    """库位占用表：类别 -> 该列下一个空位；并记录已放明细"""

    def __init__(self, slot_map):
        self.lock = threading.Lock()
        self.slot_map = list(slot_map)              # 列 -> 类别
        self.reset()

    def reset(self):
        with self.lock:
            self.occupied = {s: None for s in range(1, N_SLOTS + 1)}
            self.history = []

    def _col_of(self, cls):
        return self.slot_map.index(cls) + 1 if cls in self.slot_map else None

    def allocate(self, cls, overflow='anywhere'):
        """给识别出的类别分配库位号；返回 (库位号, 说明)"""
        with self.lock:
            col = self._col_of(cls)
            if col is None:
                return None, f'类别 {cls} 不在映射表内'
            free = [slot_no(col, r) for r in range(1, ROWS + 1) if self.occupied[slot_no(col, r)] is None]
            if free:
                s = free[0]
                self.occupied[s] = cls
                self.history.append((s, cls))
                return s, f'第{col}列({cls}) 下一个空位 -> {s}号库位'
            # 目标列已满
            if overflow == 'error':
                return ERROR_INCOMPLETE_IMAGE, f'第{col}列({cls})已满，按 error 策略报错'
            free_all = [s for s, v in self.occupied.items() if v is None]
            if not free_all:
                return ERROR_INCOMPLETE_IMAGE, '12 个库位已全部占满'
            s = free_all[0]
            self.occupied[s] = cls
            self.history.append((s, cls))
            return s, f'警告：第{col}列({cls})已满，退让到 {s}号库位（此件不得分）'

    def state(self):
        with self.lock:
            return dict(self.occupied)


class VisionService:
    def __init__(self, cfg):
        self.cfg = cfg
        self.table = SlotTable(cfg.slot_map)
        self.cam_sock = None
        self.cam_lock = threading.Lock()
        self.stop = threading.Event()
        self.stats = {'ok': 0, 'error': 0, 'by_class': {}}
        os.makedirs(cfg.save_dir, exist_ok=True)
        self.offline_files = []
        if cfg.offline_dir:
            self.offline_files = sorted(
                os.path.join(cfg.offline_dir, f) for f in os.listdir(cfg.offline_dir)
                if f.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp')) and not f.startswith('._'))
            log(f'离线模式：从 {cfg.offline_dir} 取图（{len(self.offline_files)} 张）')
        self.offline_idx = 0

    # ---------------------------------------------------------- 与平台相机的连接
    def connect_camera(self):
        with self.cam_lock:
            if self.cam_sock:
                return True
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(self.cfg.timeout)
                s.connect((self.cfg.cam_host, self.cfg.cam_port))
                self.cam_sock = s
                log(f'已连接平台相机 {self.cfg.cam_host}:{self.cfg.cam_port}')
                return True
            except Exception as e:
                log(f'连接平台相机失败: {e}')
                self.cam_sock = None
                return False

    def grab_image(self):
        """向平台相机取图；返回 (图像字节 或 None, 错误码 或 None)"""
        if self.cfg.offline_dir:
            if not self.offline_files:
                return None, ERROR_INCOMPLETE_IMAGE
            p = self.offline_files[self.offline_idx % len(self.offline_files)]
            self.offline_idx += 1
            with open(p, 'rb') as f:
                log(f'离线取图 {os.path.basename(p)}')
                return f.read(), None
        if not self.connect_camera():
            return None, ERROR_CONNECTION_REFUSED
        try:
            with self.cam_lock:
                self.cam_sock.sendall(VIRTUAL_CMD_CAMERA_START.encode('utf-8'))
                head = self._recv_exact(4)
                if head is None or len(head) < 4:
                    return None, ERROR_INCOMPLETE_IMAGE
                size = int.from_bytes(head, byteorder='big')
                if size <= 0 or size > 100 * 1024 * 1024:
                    log(f'图像长度非法: {size}')
                    return None, ERROR_INCOMPLETE_IMAGE
                data = self._recv_exact(size)
                if data is None or len(data) != size:
                    return None, ERROR_INCOMPLETE_IMAGE
                return data, None
        except socket.timeout:
            log(f'取图超时（{self.cfg.timeout}s）')
            return None, ERROR_CONNECTION_TIMEOUT
        except ConnectionRefusedError:
            log('平台相机拒绝连接')
            self.cam_sock = None
            return None, ERROR_CONNECTION_REFUSED
        except Exception as e:
            log(f'取图通信错误: {e}')
            self.cam_sock = None
            return None, ERROR_COMMUNICATION_ERROR

    def _recv_exact(self, n):
        buf = b''
        while len(buf) < n:
            chunk = self.cam_sock.recv(min(65536, n - len(buf)))
            if not chunk:
                return None
            buf += chunk
        return buf

    # ---------------------------------------------------------- 识别 + 分配
    def process(self):
        """一次完整流程：取图 -> 识别 -> 分配库位。返回 (结果值, 说明)"""
        data, err = self.grab_image()
        if err is not None:
            self.stats['error'] += 1
            return err, f'取图失败，返回错误码 {err}'
        # 存档（与平台一致：图片落到 received_images/，便于复盘与提交"视觉识别图集"）
        try:
            fn = os.path.join(self.cfg.save_dir, f'Image_{time.strftime("%Y%m%d_%H%M%S")}_{self.stats["ok"]:04d}.png')
            with open(fn, 'wb') as f:
                f.write(data)
        except Exception as e:
            log(f'存档失败（不影响识别）: {e}')
        arr = np.frombuffer(data, np.uint8)
        import cv2
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            self.stats['error'] += 1
            return ERROR_INCOMPLETE_IMAGE, '图像解码失败，返回 -1'
        cls, info = analyze(img)
        if cls is None:
            self.stats['error'] += 1
            return ERROR_INCOMPLETE_IMAGE, '识别不确定（宁可不判），返回 -1 交上层重拍'
        self.stats['by_class'][cls] = self.stats['by_class'].get(cls, 0) + 1
        slot, why = self.table.allocate(cls, self.cfg.overflow)
        if slot is None:
            self.stats['error'] += 1
            return ERROR_INCOMPLETE_IMAGE, why
        self.stats['ok'] += 1
        return slot, f'识别={cls}  {why}'

    # ---------------------------------------------------------- PLC 服务端
    def serve(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.cfg.plc_host, self.cfg.plc_port))
        srv.listen(5)
        log(f'PLC 服务端已启动 {self.cfg.plc_host}:{self.cfg.plc_port}，等待 PLC 连接...')
        if not self.cfg.offline_dir:
            self.connect_camera()
        while not self.stop.is_set():
            try:
                conn, addr = srv.accept()
            except OSError:
                break
            log(f'PLC 客户端已连接 {addr[0]}:{addr[1]}')
            threading.Thread(target=self.handle_plc, args=(conn, addr), daemon=True).start()

    def handle_plc(self, conn, addr):
        conn.settimeout(None)
        try:
            while not self.stop.is_set():
                data = conn.recv(1024)
                if not data:
                    log(f'PLC 客户端断开 {addr[0]}:{addr[1]}')
                    return
                msg = data.decode('utf-8', 'ignore').strip()
                norm = msg.replace(' ', '').replace('\r', '').replace('\n', '').lower()
                if PLC_CMD_CAMERA_TRIGGER.lower().replace(' ', '') in norm:
                    log(f'收到触发命令: {msg}')
                    result, why = self.process()
                    log(f'-> {why}；返回 {PLC_RESPONSE_RESULT.format(result)}')
                    conn.sendall(PLC_RESPONSE_RESULT.format(result).encode('utf-8'))
                elif 'camera:reset=true' in norm:
                    self.table.reset()
                    log('收到复位命令，库位占用表已清空')
                else:
                    log(f'忽略未识别命令: {msg!r}')
        except Exception as e:
            log(f'处理 PLC 连接出错: {e}')
        finally:
            try:
                conn.close()
            except Exception:
                pass


class Cfg:
    pass


def load_cfg(args):
    c = Cfg()
    c.plc_host = args.plc_host or os.environ.get('PLC_HOST', '0.0.0.0')
    c.plc_port = int(args.plc_port or os.environ.get('PLC_PORT', 50050))
    c.cam_host = args.cam_host or os.environ.get('CAM_HOST', '127.0.0.1')
    c.cam_port = int(args.cam_port or os.environ.get('CAM_PORT', 5001))
    c.timeout = float(args.timeout or os.environ.get('TIMEOUT', 15))
    c.save_dir = args.save_dir or os.environ.get('SAVE_DIR', 'received_images')
    c.overflow = args.overflow or os.environ.get('OVERFLOW', 'anywhere')
    c.offline_dir = args.offline_dir
    raw = args.slot_map or os.environ.get('SLOT_MAP', '孔洞,污渍,划痕,破损')
    c.slot_map = [x.strip() for x in raw.split(',') if x.strip()]
    for x in c.slot_map:
        if x not in CLASSES:
            raise SystemExit(f'SLOT_MAP 含未知类别 {x!r}，可选 {CLASSES}')
    if len(c.slot_map) != COLUMNS:
        raise SystemExit(f'SLOT_MAP 必须正好 {COLUMNS} 项（四列），当前 {len(c.slot_map)} 项')
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--plc-host', default=None)
    ap.add_argument('--plc-port', type=int, default=None)
    ap.add_argument('--cam-host', default=None)
    ap.add_argument('--cam-port', type=int, default=None)
    ap.add_argument('--timeout', type=float, default=None)
    ap.add_argument('--save-dir', default=None)
    ap.add_argument('--slot-map', default=None, help='四列对应的缺陷类别，逗号分隔')
    ap.add_argument('--overflow', default=None, choices=['anywhere', 'error'],
                    help='目标列已满时的策略')
    ap.add_argument('--offline-dir', default=None, help='离线自测：从目录取图，不连相机')
    ap.add_argument('--once', action='store_true', help='离线自测：处理一张后打印结果并退出')
    args = ap.parse_args()
    cfg = load_cfg(args)

    log('=' * 60)
    log('视觉识别服务启动')
    log(f'  列↔类别映射: {cfg.slot_map}')
    log(f'  库位: 列自上而下编号，{COLUMNS} 列 x {ROWS} 行 = {N_SLOTS} 个')
    log('=' * 60)

    svc = VisionService(cfg)
    if args.once:
        result, why = svc.process()
        log(f'{why}；结果={result}')
        log(f'库位占用: {svc.table.state()}')
        return
    try:
        svc.serve()
    except KeyboardInterrupt:
        log('收到中断，退出')
    finally:
        svc.stop.set()
        log(f'统计: 成功 {svc.stats["ok"]} / 错误 {svc.stats["error"]}，分类计数 {svc.stats["by_class"]}')
        log(f'库位占用: {svc.table.state()}')


if __name__ == '__main__':
    main()
