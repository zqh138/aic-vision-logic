#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
plc_controller.py —— 运动控制逻辑参考实现（可直接跑，也是 C# 版 RunCycle() 的改写依据）。

平台自带的 C# 控制程序 RunCycle() 有三个必须修掉的问题：
    1. 没有库位占用表 -> 会往同一库位重复放（赛题规定"每库位只有一个正确物料，堆叠不得分"）
    2. 等待视觉反馈没有超时 -> 反馈为 0 时死等（case 3）
    3. 逐轴串行移动 -> 节拍慢；应 X/Y 平面联动、最后降 Z

本文件按"先保证 12/12 全对，再压时间"的策略实现，并把节拍打点输出，便于量化优化效果。

协议（与平台源码一致）：
    机器服务(50005)：本程序是客户端，收发 Machine 的 JSON
        X/Y/Z: SpeedSetting PositionSetting Start ->  SpeedFeedback PositionFeedback Moving Arrived
        DIO  : MaterialFeed SuctionEnable SuctionDisable -> SuctionEnabled SuctionDisabled
               MaterialInPosition Start
    视觉服务(50050)：本程序是客户端，发 "Camera:Trigger=True"，收 "Camera:Result={值}"
        值 1..12 = 库位号；负值 = 错误码(-1 图像不完整 / -2 超时 / -3 通信错误 / -4 连接拒绝)

用法：
    python3 plc_controller.py                       # 连本机 50005 / 50050
    python3 plc_controller.py --pieces 12 --verbose
"""
import argparse
import json
import socket
import struct
import time

# ---- 机械坐标（取自平台控制程序源码）----
WAIT = [0.0, 240.0, 48.0]              # 等待位
GRIP_ABOVE = [266.0, 240.0, 48.0]      # 抓取位上方
GRIP = [266.0, 283.0, 48.0]            # 抓取位
SLOT_X = [19.0, 84.0, 149.0, 214.0]    # 四列
SLOT_Y = [30.0, 150.0, 270.0]          # 三行
SLOT_Z = 184.0                         # 放置高度

# 库位号 -> 坐标（列自上而下编号：1,2,3 / 4,5,6 / ...）
SLOT_POS = {}
for _c in range(4):
    for _r in range(3):
        SLOT_POS[_c * 3 + _r + 1] = (SLOT_X[_c], SLOT_Y[_r], SLOT_Z)

MAX_SPEED = 5                          # 速度档 1-5（平台限制），5 最快
POS_EPS = 0.5

ERROR_TEXT = {-1: '图像不完整/识别不确定', -2: '取图超时',
              -3: '通信错误', -4: '连接被拒绝'}


def log(msg, quiet=False):
    if not quiet:
        print(f'{time.strftime("%H:%M:%S")} - {msg}', flush=True)


def connect_with_retry(host, port, deadline=30.0, what='服务'):
    """带重试的连接：比赛中某个程序还没起来时不要直接崩，等一会儿并给出明确提示"""
    t0 = time.time()
    last = None
    while time.time() - t0 < deadline:
        try:
            s = socket.create_connection((host, port), timeout=5.0)
            log(f'{what} {host}:{port} 连接成功（等待 {time.time()-t0:.1f}s）')
            return s
        except OSError as e:
            last = e
            log(f'{what} {host}:{port} 未就绪（{e}），1s 后重试...')
            time.sleep(1.0)
    raise SystemExit(f'无法连接{what} {host}:{port}（已重试 {deadline:.0f}s）：{last}\n'
                     f'请确认该程序已启动、端口未被占用/防火墙未拦截。')


class MachineClient:
    """与平台机器服务的 TCP 客户端（JSON 收发，增量解析）"""

    def __init__(self, host, port, timeout=5.0):
        self.sock = connect_with_retry(host, port, what='机器服务')
        self.sock.settimeout(0.5)
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self.buf = ''
        self.dec = json.JSONDecoder()
        self.state = None
        self.cmd = {
            'ServoX': {'Name': 'X', 'SpeedSetting': 0.0, 'PositionSetting': 0.0,
                       'Acceleration': 0.0, 'Start': False},
            'ServoY': {'Name': 'Y', 'SpeedSetting': 0.0, 'PositionSetting': 0.0,
                       'Acceleration': 0.0, 'Start': False},
            'ServoZ': {'Name': 'Z', 'SpeedSetting': 0.0, 'PositionSetting': 0.0,
                       'Acceleration': 0.0, 'Start': False},
            'DIO': {'SuctionEnable': False, 'SuctionDisable': True, 'MaterialFeed': False},
        }
        self.last_tx = 0.0

    def pump(self, timeout=0.3):
        """收一帧最新状态"""
        t_end = time.time() + timeout
        self.sock.settimeout(0.05)
        while time.time() < t_end:
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not chunk:
                break
            self.buf += chunk.decode('utf-8', 'ignore')
            while self.buf.strip():
                try:
                    obj, end = self.dec.raw_decode(self.buf.lstrip())
                except ValueError:
                    self.buf = self.buf.lstrip()
                    break
                self.state = obj
                self.buf = self.buf.lstrip()[end:]
        return self.state

    def send(self):
        # 平台侧 TCPServer2PLC 用单对象反序列化，紧邻发包易 TCP 粘包报 '{' is invalid
        gap = 0.08 - (time.time() - self.last_tx)
        if gap > 0:
            time.sleep(gap)
        self.sock.sendall(json.dumps(self.cmd, ensure_ascii=False).encode('utf-8'))
        self.last_tx = time.time()

    # ---- 命令封装 ----
    def set_speed(self, v):
        for ax in ('ServoX', 'ServoY', 'ServoZ'):
            self.cmd[ax]['SpeedSetting'] = float(v)

    def move_to(self, pos, speed=MAX_SPEED):
        """下发目标位置（三轴同时给目标，平台按各自速度并行运动）"""
        self.set_speed(speed)
        for ax, v in zip(('ServoX', 'ServoY', 'ServoZ'), pos):
            self.cmd[ax]['PositionSetting'] = float(v)
            self.cmd[ax]['Start'] = True
        self.send()

    def stop_axes(self):
        for ax in ('ServoX', 'ServoY', 'ServoZ'):
            self.cmd[ax]['Start'] = False
        self.send()

    def suction(self, on):
        self.cmd['DIO']['SuctionEnable'] = bool(on)
        self.cmd['DIO']['SuctionDisable'] = not on
        self.send()

    def feed(self, on):
        self.cmd['DIO']['MaterialFeed'] = bool(on)
        self.send()

    # ---- 状态查询 ----
    def arrived(self, pos):
        s = self.state
        if not s:
            return False
        for ax, t in zip(('ServoX', 'ServoY', 'ServoZ'), pos):
            v = s[ax]
            if not v['Arrived'] or abs(v['PositionFeedback'] - t) > POS_EPS:
                return False
        return True

    def dio(self, key):
        return bool((self.state or {}).get('DIO', {}).get(key, False))

    def pos(self):
        s = self.state or {}
        return [s[a]['PositionFeedback'] for a in ('ServoX', 'ServoY', 'ServoZ')]


class VisionClient:
    """与视觉服务的 TCP 客户端（断线自动重连一次）"""

    def __init__(self, host, port, timeout=20.0):
        self.host, self.port, self.timeout = host, port, timeout
        self.sock = connect_with_retry(host, port, what='视觉服务')
        self.sock.settimeout(timeout)

    def _reconnect(self):
        try:
            self.sock.close()
        except Exception:
            pass
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=5.0)
            self.sock.settimeout(self.timeout)
            log('视觉服务已重连')
            return True
        except OSError as e:
            log(f'视觉服务重连失败: {e}')
            return False

    def trigger(self):
        """发触发命令并读结果；返回 int（1..12 库位号 或 负错误码）。

        视觉服务中途挂掉时先尝试重连一次，仍失败则返回错误码——绝不挂死，
        由上层决定重拍还是跳过，保证整条线能继续循环到结束。
        """
        for attempt in (1, 2):
            try:
                self.sock.sendall(b'Camera:Trigger=True')
                buf = b''
                t_end = time.time() + self.timeout
                while time.time() < t_end:
                    try:
                        chunk = self.sock.recv(1024)
                    except socket.timeout:
                        return -2
                    if not chunk:
                        raise ConnectionError('视觉服务关闭了连接')
                    buf += chunk
                    txt = buf.decode('utf-8', 'ignore')
                    if '=' in txt:
                        try:
                            return int(txt.split('=')[-1].strip())
                        except ValueError:
                            continue
                return -2
            except (ConnectionError, OSError) as e:
                log(f'触发视觉失败（第 {attempt} 次）: {e}')
                if attempt == 1 and self._reconnect():
                    continue
                return -3
        return -3


class Controller:
    def __init__(self, mach, vis, verbose=False):
        self.m = mach
        self.v = vis
        self.verbose = verbose
        self.log = []
        self.placed = {}                 # 库位 -> 是否成功（由平台判分，这里只记录落点）
        self.marks = {}

    def wait(self, pred, timeout, what):
        """带超时的状态等待（对应修掉 RunCycle 里的死等）"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.m.pump(0.05)
            if pred():
                return True
        self.note(f'超时等待：{what}（{timeout}s）')
        return False

    def note(self, msg):
        self.log.append(msg)
        if self.verbose:
            log(msg)

    def run_piece(self, idx, total):
        """搬运一件物料的完整步序；返回 (是否成功, 耗时秒, 库位号 或 错误码)"""
        t0 = time.time()
        m = self.m

        # 0) 回等待位
        m.move_to(WAIT)
        if not self.wait(lambda: m.arrived(WAIT), 8, '回等待位'):
            return False, time.time() - t0, None

        # 1) 上料 -> 物料到位
        m.feed(True)
        ok = self.wait(lambda: m.dio('MaterialInPosition'), 6, '物料到位')
        m.feed(False)
        if not ok:
            return False, time.time() - t0, None
        self.note(f'[{idx}/{total}] 物料到位')

        # 2) 触发视觉（识别 + 库位分配都在视觉服务里完成）
        slot = self.v.trigger()
        if slot is None or slot < 0:
            self.note(f'[{idx}/{total}] 视觉返回错误码 {slot}（{ERROR_TEXT.get(slot, "未知")}）')
            return False, time.time() - t0, slot
        if slot not in SLOT_POS:
            self.note(f'[{idx}/{total}] 视觉返回非法库位 {slot}')
            return False, time.time() - t0, slot
        self.note(f'[{idx}/{total}] 视觉返回库位 {slot}')

        # 3) 到抓取位上方 -> 下降 -> 吸取 -> 抬起
        m.move_to(GRIP_ABOVE)
        if not self.wait(lambda: m.arrived(GRIP_ABOVE), 8, '到抓取位上方'):
            return False, time.time() - t0, slot
        m.move_to(GRIP)
        if not self.wait(lambda: m.arrived(GRIP), 6, '到抓取位'):
            return False, time.time() - t0, slot
        m.suction(True)
        if not self.wait(lambda: m.dio('SuctionEnabled'), 5, '吸盘吸住'):
            return False, time.time() - t0, slot
        m.move_to(GRIP_ABOVE)
        if not self.wait(lambda: m.arrived(GRIP_ABOVE), 6, '抬起'):
            return False, time.time() - t0, slot

        # 4) 去库位：X/Y 平面联动，最后降 Z（比逐轴串行快）
        x, y, z = SLOT_POS[slot]
        m.move_to([x, y, GRIP_ABOVE[2]])
        if not self.wait(lambda: m.arrived([x, y, GRIP_ABOVE[2]]), 10, f'到{slot}号库位上方'):
            return False, time.time() - t0, slot
        m.move_to([x, y, z])
        if not self.wait(lambda: m.arrived([x, y, z]), 6, f'下降到{slot}号库位'):
            return False, time.time() - t0, slot

        # 5) 释放 -> 平台判分
        m.suction(False)
        self.wait(lambda: not m.dio('SuctionEnabled'), 4, '吸盘释放')
        self.placed[slot] = True
        dt = time.time() - t0
        self.note(f'[{idx}/{total}] 放置完成 库位{slot} 耗时 {dt:.2f}s')
        return True, dt, slot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--machine', default='127.0.0.1:50005')
    ap.add_argument('--vision', default='127.0.0.1:50050')
    ap.add_argument('--pieces', type=int, default=12)
    ap.add_argument('--verbose', action='store_true')
    args = ap.parse_args()

    mh, mp = args.machine.split(':')
    vh, vp = args.vision.split(':')
    log(f'连接机器服务 {mh}:{mp} ...')
    mach = MachineClient(mh, int(mp))
    mach.pump(0.5)
    log(f'连接视觉服务 {vh}:{vp} ...')
    vis = VisionClient(vh, int(vp))
    log('连接成功，开始搬运')

    ctl = Controller(mach, vis, verbose=args.verbose)
    ok_n, times, slots = 0, [], []
    t_all = time.time()
    for i in range(1, args.pieces + 1):
        ok, dt, slot = ctl.run_piece(i, args.pieces)
        times.append(dt)
        slots.append(slot)
        if ok:
            ok_n += 1
    total = time.time() - t_all

    mach.stop_axes()
    print('\n' + '=' * 56)
    print(f'搬运完成：{ok_n}/{args.pieces} 件成功送入库位')
    print(f'总耗时 {total:.1f}s（{total/60:.2f} 分钟），平均 {total/max(ok_n,1):.2f}s/件')
    if times:
        print(f'单件节拍：最快 {min(times):.2f}s / 最慢 {max(times):.2f}s')
    print(f'落位序列：{slots}')
    print(f'库位占用：{sorted(ctl.placed)}')
    print('（是否正确得分以平台判分为准，见假平台/平台日志）')
    print('=' * 56)


if __name__ == '__main__':
    main()
