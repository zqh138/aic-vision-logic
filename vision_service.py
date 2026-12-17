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
    额外命令 "Camera:Reset=True"：清空本轮状态（reset.py / preflight.py 使用）

库位分配（识别结果 -> 库位号）：
    列 = 缺陷类别，行 = 该列下一个空位（自上而下）。列↔类别映射默认 孔洞,污渍,划痕,破损，
    从平台程序集 examCheck 逆向证实（见 列类别映射_已证实.md）。

    一轮的结构也来自平台源码：model_generator.SelectUniqueRandom 从 1..12 **不放回**抽取，
    即每轮 12 件 = 12 种形态各一次 = 每类恰好 3 件、每列恰好放满。据此做"带约束的决策"：
      * 本轮已出现过的形态是软约束：概率乘 USED_TYPE_PENALTY。识别很确定时不受影响，
        只在识别犹豫时把票投给"还没出现过的形态"；
      * 列已满是硬约束（再放就是堆叠）：说明这件或之前放进该列的某件认错了。取该列里最不像
        该类的那件，若它比这件更可疑，就把这件放进"它真正的类别列"（那一列最终会空出一格），
        否则按这件自己的次选类别放。v1 是"第一个空位"，一个错点会连锁错 3 件；
        现在一个错点止损在一件；
      * 同一件物料被重复触发（控制侧重发或库位被拒后重来）：用墨迹掩码与本轮全部
        历史比对，命中就原样返回它当初分到的库位（幂等重答）——不新占库位、不改
        形态计数、不换列，从源头避免"拒放 -> 换空位 -> 连环错放"的级联。
    新一轮的判定：
      * 当前无任何存活连接时到来的首个 PLC 连接 = 新会话（控制程序启动）；
        已有连接存活时的附加连接是同一控制端的重连/孤儿连接，绝不清轮；
      * 控制侧显式发 Camera:Reset=True（启动对表 + 操作员按"复位"）；
      * 12 个库位分配完后到来的"新物料"（指纹与本轮历史都不像）触发新一轮——
        同一件物料即使把库位顶满也只会拿到自己原来的库位，不会开新轮。

配置全部可用环境变量覆盖（容器里用 env 传参）：
    PLC_HOST(0.0.0.0) PLC_PORT(50050) CAM_HOST(127.0.0.1) CAM_PORT(5001)
    SLOT_MAP(孔洞,污渍,划痕,破损) TIMEOUT(15) SAVE_DIR(received_images) OVERFLOW(best)

用法：
    python3 vision_service.py                          # 正常服务
    python3 vision_service.py --offline-dir ./imgs     # 离线：不连相机，从目录取图（自测用）
    python3 vision_service.py --once                   # 处理一张后退出（自测用）
"""
import argparse
import os
import socket
import sys
import threading
import time

# Windows 中文系统 stdout 默认 GBK，日志里的 ↔→ 等字符会直接让进程崩掉
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

import cv2
import numpy as np

from classifier import CLASSES, TYPES, analyze, load_model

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
USED_TYPE_PENALTY = 0.02     # 本轮已出现过的形态再次出现的先验（平台不放回抽取，理论上为 0）
SAME_PIECE_IOU = 0.6         # 两次触发的墨迹掩码 IoU 超过此值视为同一件物料


def log(msg):
    print(f'{time.strftime("%H:%M:%S")} - {msg}', flush=True)


def slot_no(col, row):
    """列(1-4) 行(1-3) -> 库位号 1-12（按手册：列自上而下编号）"""
    return (col - 1) * ROWS + row


def piece_signature(info):
    """同一件物料的指纹：纹理坐标系墨迹掩码缩到 64x64 再膨胀（容忍 1~2px 抖动）"""
    ink = info.get('ink')
    if ink is None:
        return None
    small = cv2.resize(ink.astype(np.float32), (64, 64), interpolation=cv2.INTER_AREA) > 0.05
    return cv2.dilate(small.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)


class RoundTable:
    """一轮（12 件）的库位与形态状态"""

    def __init__(self, slot_map, overflow='best'):
        self.lock = threading.Lock()
        self.slot_map = list(slot_map)              # 列 -> 类别
        self.overflow = overflow
        self.reset()

    def reset(self):
        with self.lock:
            self._clear()

    def _clear(self):
        self.occupied = {s: None for s in range(1, N_SLOTS + 1)}
        self.history = []                           # 每件：slot / t / cls / pc(类别概率) / counted / sig

    def _col_of(self, cls):
        return self.slot_map.index(cls) + 1

    def _free_in(self, cls):
        col = self._col_of(cls)
        return [slot_no(col, r) for r in range(1, ROWS + 1) if self.occupied[slot_no(col, r)] is None]

    def _used_types(self):
        return {h['t'] for h in self.history if h['counted']}

    def _take(self, s, t, cls, pc, sig, counted):
        self.occupied[s] = cls
        self.history.append({'slot': s, 't': t, 'cls': cls, 'pc': pc, 'counted': counted, 'sig': sig})

    @staticmethod
    def _best_free(pc, candidates):
        return max(candidates, key=lambda c: pc[CLASSES.index(c)]) if candidates else None

    def _match_piece(self, sig):
        """与本轮已分配的每件物料比对墨迹指纹，IoU 最高且过阈值者视为同一件。"""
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

    def decide(self, type_probs, sig):
        """返回 (库位号 或 错误码, 类别, 说明)"""
        with self.lock:
            p = np.asarray(type_probs, float)
            pc = p.reshape(4, 3).sum(1)
            # ---- 同一件物料被再次触发（控制侧重发、或库位被拒后重来）：
            # 和本轮全部历史比对墨迹指纹，命中就原样返回它当初分到的库位——幂等重答，
            # 不新占库位、不改形态计数、不换列。真实平台教训：旧版给"下一个空位"，
            # 同一件被拒三次就把整列吃光并溢到其他列（10->11->12->1..4 连环错放）；
            # 而且只比最后一件会漏判——必须比全部历史。
            dup = self._match_piece(sig)
            if dup is not None:
                dup['sig'] = sig            # 指纹随最新一帧更新，容忍物料轻微挪动
                return dup['slot'], dup['cls'], (f'同一件物料重复触发，原分配 {dup["slot"]} 号，'
                                               f'返回原库位，不再分配')
            # ---- 新的一件；上一轮 12 个库位已分配完则开新一轮
            if all(v is not None for v in self.occupied.values()):
                self._clear()
                log('上一轮 12 个库位已分配完，开始新一轮')
            score = p.copy()
            for t in self._used_types():                # 平台不放回抽取：已出现的形态降权
                score[t] *= USED_TYPE_PENALTY
            sc = score.reshape(4, 3).sum(1)
            want = CLASSES[int(np.argmax(sc))]
            notes = []
            if want != CLASSES[int(np.argmax(pc))]:
                notes.append(f'形态去重修正：{CLASSES[int(np.argmax(pc))]} -> {want}')
            cls = want
            free_cls = [c for c in CLASSES if self._free_in(c)]
            if not self._free_in(want):
                if self.overflow == 'error':
                    return ERROR_INCOMPLETE_IMAGE, want, f'{want}列已满，按 error 策略报错'
                if self.overflow == 'anywhere':
                    cls = free_cls[0]
                else:
                    # 满列 = 该类 3 件已放完：要么这件认错，要么之前放进该列的某件认错。
                    # 找出该列里最不像该类的那件；若它比这件更可疑，它真正的类别列最终会空出一格，
                    # 就把这件放过去——不去占用其他类别还需要的库位，把一个错误止损在一件。
                    k = CLASSES.index(want)
                    weakest = min((h for h in self.history if h['cls'] == want), key=lambda h: h['pc'][k])
                    ref = weakest['pc'] if weakest['pc'][k] < pc[k] else sc
                    cls = self._best_free(ref, free_cls)
                notes.append(f'{want}列已满 -> 改放{cls}列（此件大概率不得分，但不连锁占位）')
            s = self._free_in(cls)[0]
            k = CLASSES.index(cls)
            t = 3 * k + int(np.argmax(score[3 * k:3 * k + 3]))
            self._take(s, t, cls, pc, sig, counted=True)
            why = f'{TYPES[t]}，第{self._col_of(cls)}列({cls}) -> {s}号库位'
            return s, cls, '；'.join(notes + [why])

    def release_last(self):
        """结果没能发给 PLC 时撤销本次分配（库位并未被使用）"""
        with self.lock:
            if self.history:
                self.occupied[self.history.pop()['slot']] = None

    def state(self):
        with self.lock:
            return dict(self.occupied)


class VisionService:
    def __init__(self, cfg):
        self.cfg = cfg
        self.table = RoundTable(cfg.slot_map, cfg.overflow)
        self.cam_sock = None
        self.cam_lock = threading.Lock()
        self.proc_lock = threading.Lock()
        self.stop = threading.Event()
        self.stats = {'ok': 0, 'error': 0, 'by_class': {}}
        self.n_img = 0
        self.n_clients = 0            # 当前存活的 PLC 连接数
        self.cli_lock = threading.Lock()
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

    def _drop_camera(self):
        try:
            self.cam_sock.close()
        except Exception:
            pass
        self.cam_sock = None

    def _drain_camera(self):
        """丢弃相机连接上积压的数据。

        平台画面"拍照"按钮(CameraCaptureExample)会不经请求直接往 5001 连接推一张图；
        若不清掉，下一次取图读到的长度头其实是这张旧图的，新旧数据错位。
        须在持有 cam_lock 时调用。
        """
        n = 0
        try:
            self.cam_sock.settimeout(0.05)
            while True:
                try:
                    chunk = self.cam_sock.recv(1 << 20)
                except socket.timeout:
                    break                       # 没有积压数据，缓冲已干净
                if not chunk:
                    raise ConnectionError('平台相机在清缓冲时断开')
                n += len(chunk)
        finally:
            self.cam_sock.settimeout(self.cfg.timeout)
        if n:
            log(f'丢弃平台主动推送的 {n} 字节（平台画面"拍照"按钮产生），不参与分配')

    def grab_image(self):
        """向平台相机取图；返回 (图像字节 或 None, 错误码 或 None)。连接断了自动重连重试一次。"""
        if self.cfg.offline_dir:
            if not self.offline_files:
                return None, ERROR_INCOMPLETE_IMAGE
            p = self.offline_files[self.offline_idx % len(self.offline_files)]
            self.offline_idx += 1
            with open(p, 'rb') as f:
                log(f'离线取图 {os.path.basename(p)}')
                return f.read(), None
        err = ERROR_CONNECTION_REFUSED
        for attempt in range(2):
            if not self.connect_camera():
                return None, ERROR_CONNECTION_REFUSED
            try:
                with self.cam_lock:
                    self._drain_camera()
                    self.cam_sock.sendall(VIRTUAL_CMD_CAMERA_START.encode('utf-8'))
                    head = self._recv_exact(4)
                    if head is not None and len(head) == 4:
                        size = int.from_bytes(head, byteorder='big')
                        if 0 < size <= 100 * 1024 * 1024:
                            data = self._recv_exact(size)
                            if data is not None and len(data) == size:
                                return data, None
                        else:
                            log(f'图像长度非法: {size}')
                    err = ERROR_INCOMPLETE_IMAGE
                    self._drop_camera()                 # 流已错位，必须重连
            except socket.timeout:
                log(f'取图超时（{self.cfg.timeout}s）')
                with self.cam_lock:
                    self._drop_camera()
                return None, ERROR_CONNECTION_TIMEOUT
            except Exception as e:
                log(f'取图通信错误: {e}（第 {attempt + 1} 次）')
                with self.cam_lock:
                    self._drop_camera()
                err = ERROR_COMMUNICATION_ERROR
        return None, err

    def _recv_exact(self, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.cam_sock.recv(min(1 << 20, n - len(buf)))
            if not chunk:
                return None
            buf += chunk
        return bytes(buf)

    # ---------------------------------------------------------- 识别 + 分配
    def process(self):
        """一次完整流程：取图 -> 识别 -> 分配库位。返回 (结果值, 说明)"""
        data, err = self.grab_image()
        if err is not None:
            self.stats['error'] += 1
            return err, f'取图失败，返回错误码 {err}'
        # 存档（与平台一致：图片落到 received_images/，便于复盘与提交"视觉识别图集"）
        try:
            fn = os.path.join(self.cfg.save_dir, f'Image_{time.strftime("%Y%m%d_%H%M%S")}_{self.n_img:04d}.png')
            self.n_img += 1
            with open(fn, 'wb') as f:
                f.write(data)
        except Exception as e:
            log(f'存档失败（不影响识别）: {e}')
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            self.stats['error'] += 1
            return ERROR_INCOMPLETE_IMAGE, '图像解码失败，返回 -1'
        t0 = time.time()
        cls, info = analyze(img, keep_ink=True)
        dt = (time.time() - t0) * 1000
        if cls is None:
            self.stats['error'] += 1
            return ERROR_INCOMPLETE_IMAGE, f'圆盘内没有缺陷标记（墨迹 {info.get("ink_px")} px），返回 -1'
        slot, cls, why = self.table.decide(info['type_probs'], piece_signature(info))
        if slot < 1:
            self.stats['error'] += 1
            return slot, why
        self.stats['ok'] += 1
        self.stats['by_class'][cls] = self.stats['by_class'].get(cls, 0) + 1
        return slot, f'识别={cls}（置信度 {info["confidence"]:.3f}，{dt:.0f}ms） {why}'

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
            # 只有在"当前没有任何存活连接"时到来的连接才算新会话，才清轮。
            # 控制程序的 TCP 重连/孤儿连接（BeginConnect 竞速会同时成功多条）到达时
            # 若已有存活连接，一律视为同一会话——绝不能在轮次中途清状态，
            # 否则两侧库位表错位，又是 10->11->12->1..4 那种连环错放。
            with self.cli_lock:
                fresh = self.n_clients == 0
                self.n_clients += 1
            if fresh:
                self.table.reset()
                log(f'PLC 客户端已连接 {addr[0]}:{addr[1]}（新会话，本轮状态已清空）')
            else:
                log(f'PLC 附加连接 {addr[0]}:{addr[1]}（同一会话，本轮状态保留）')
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
                    with self.proc_lock:
                        result, why = self.process()
                        log(f'-> {why}；返回 {PLC_RESPONSE_RESULT.format(result)}')
                        try:
                            conn.sendall(PLC_RESPONSE_RESULT.format(result).encode('utf-8'))
                        except OSError:
                            if result >= 1:
                                self.table.release_last()
                                log(f'结果没能发出，已撤销 {result} 号库位的分配')
                            raise
                elif 'camera:reset=true' in norm:
                    self.table.reset()
                    log('收到复位命令，本轮状态已清空')
                else:
                    log(f'忽略未识别命令: {msg!r}')
        except Exception as e:
            log(f'处理 PLC 连接出错: {e}')
        finally:
            try:
                conn.close()
            except Exception:
                pass
            with self.cli_lock:
                self.n_clients -= 1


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
    c.overflow = args.overflow or os.environ.get('OVERFLOW', 'best')
    if c.overflow not in ('best', 'anywhere', 'error'):
        raise SystemExit(f'OVERFLOW 只能是 best/anywhere/error，当前 {c.overflow!r}')
    c.offline_dir = args.offline_dir
    raw = args.slot_map or os.environ.get('SLOT_MAP', '孔洞,污渍,划痕,破损')
    c.slot_map = [x.strip() for x in raw.split(',') if x.strip()]
    for x in c.slot_map:
        if x not in CLASSES:
            raise SystemExit(f'SLOT_MAP 含未知类别 {x!r}，可选 {CLASSES}')
    if len(c.slot_map) != COLUMNS or len(set(c.slot_map)) != COLUMNS:
        raise SystemExit(f'SLOT_MAP 必须是 {COLUMNS} 个不重复的类别（四列），当前 {c.slot_map}')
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
    ap.add_argument('--overflow', default=None, choices=['best', 'anywhere', 'error'],
                    help='目标列已满时：best=在有空位的类别里按概率重选（默认）/anywhere=任意空位/error=报错')
    ap.add_argument('--offline-dir', default=None, help='离线自测：从目录取图，不连相机')
    ap.add_argument('--once', action='store_true', help='离线自测：处理一张后打印结果并退出')
    args = ap.parse_args()
    cfg = load_cfg(args)

    log('=' * 60)
    log('视觉识别服务启动')
    log(f'  列↔类别映射: {cfg.slot_map}   满列策略: {cfg.overflow}')
    log(f'  库位: 列自上而下编号，{COLUMNS} 列 x {ROWS} 行 = {N_SLOTS} 个')
    log('=' * 60)

    log(f'  识别模型: {load_model()}')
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
