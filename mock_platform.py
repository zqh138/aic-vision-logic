#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mock_platform.py —— 本地"假平台"，用于在没有 VirtualNext Smart 授权时调试自己的
视觉算法与 PLC 控制逻辑（不是平台本身，也不替代平台，只为端到端联调）。

模拟 VirtualNext Smart 对外暴露的两个服务端（端口与协议取自平台源码/手册）：

  1) 机器服务  TCP 50005   —— PLC 控制程序作为客户端连上来，双方互发 Machine 的 JSON
     收： ServoX/Y/Z.{SpeedSetting,PositionSetting,Start}, DIO.{MaterialFeed,SuctionEnable}
     发： ServoX/Y/Z.{SpeedFeedback,PositionFeedback,Moving,Arrived},
         DIO.{SuctionEnabled,SuctionDisabled,MaterialInPosition,Start}
  2) 相机服务  TCP 5001    —— 视觉程序作为客户端连上来，发送 "Camera:Start=True"
     回： 4 字节大端长度 + 图像数据（PNG）

另外内置：物料生成/到位、吸盘取放、按库位判分（绿/红）与计分，方便自测。

物料与相机图和真平台同源：上料按 model_generator 的规则从 12 种形态里不放回抽取（每轮 12 件
各一次），缺陷纹理用 vnp_defects.generate（FailureImageGenerator 逐行移植），再按真机标定的
几何贴到 4096x3000 相机画面的圆盘上。

用法：
    python3 mock_platform.py                        # 默认：自动上料、平台同源缺陷图
    python3 mock_platform.py --images ./my_imgs     # 用自己采集的图片（按文件名循环）
    python3 mock_platform.py --no-auto-start        # 手动按 s 触发"启动"按钮（DIO.Start）
    python3 mock_platform.py --cam-scale 0.5        # 相机图缩小一半（联调更快）

交互：运行后按 s 切换"启动"信号，按 m 手动上料，按 q 退出并打印得分。
"""
import argparse
import json
import os
import random
import socket
import struct
import sys
import threading
import time

import cv2
import numpy as np

import vnp_defects as V

# ---------------------------------------------------------------- 库位几何
# 取自平台控制程序源码：X 四列 19/84/149/214，Y 三行 30/150/270，放置高度 Z=184
SLOT_X = [19.0, 84.0, 149.0, 214.0]
SLOT_Y = [30.0, 150.0, 270.0]
SLOT_Z = 184.0
# 库位编号：按列自上而下 1,2,3 / 4,5,6 / 7,8,9 / 10,11,12
SLOT_POS = []
for _c, _x in enumerate(SLOT_X):
    for _r, _y in enumerate(SLOT_Y):
        SLOT_POS.append((_x, _y, SLOT_Z))


def slot_index(x, y):
    """由坐标反推库位号(1-12)，不在任何库位附近则返回 None"""
    for i, (sx, sy, _) in enumerate(SLOT_POS):
        if abs(x - sx) <= 12 and abs(y - sy) <= 25:
            return i + 1
    return None


# ---------------------------------------------------------------- 物料图
DEFECTS = V.CLASSES                    # 列 1..4 = 孔洞,污渍,划痕,破损（examCheck 证实）


# ---------------------------------------------------------------- 运动模型
# 平台真实运动律（从 Assembly-CSharp.dll 逆向得到，见 运动模型_已证实.md）：
#   TCPServer2PLC.Deal:  PLC.SpeedSetting -> MoverX/Y/Z.setpara(maxSpeed)
#   MoverX.FixedUpdate:  smoothTime = |target - current| / maxSpeed
#                        然后 Vector3.SmoothDamp(当前位置, 目标, ref 速度, smoothTime)
# 单位：世界单位 = 100mm（step() 里 *0.01 与 *100 互相印证），
#       故 SpeedSetting 1..5 对应 100..500 mm/s。
# 「到位」判据：平台把位置换算成 mm 后取整，PLC 侧再判 |偏差| < 0.5mm。
#
# 注意：SmoothDamp 是临界阻尼弹簧，**不是匀速**——它按 smoothTime 收敛，
# 但真正稳定到公差内需要更长时间（约 3~4 倍 smoothTime）。
# 因此匀速模型（linear）会**低估**节拍。评估节拍时请用 smoothdamp 模型。
UNITY_FIXED_DT = 0.02          # Unity 默认 FixedUpdate 步长（50Hz）
MM_PER_UNIT = 100.0            # 1 世界单位 = 100mm


def smoothdamp(current, target, velocity, smooth_time, dt):
    """Unity Vector3.SmoothDamp 的标量实现（临界阻尼弹簧），逐轴独立调用"""
    smooth_time = max(1e-4, smooth_time)
    omega = 2.0 / smooth_time
    x = omega * dt
    exp = 1.0 / (1.0 + x + 0.48 * x * x + 0.235 * x * x * x)
    change = current - target
    temp = (velocity + omega * change) * dt
    new_vel = (velocity - omega * temp) * exp
    return target + (change + temp) * exp, new_vel


# ---------------------------------------------------------------- 机器模拟
class MachineSim:
    def __init__(self, auto_start=True, feed_interval=0.0, feed_sequence=None,
                 motion='smoothdamp'):
        self.lock = threading.Lock()
        self.auto_start = auto_start
        self.feed_interval = feed_interval
        # 'smoothdamp' = 平台真实运动律（默认）；'linear' = 匀速简化模型（模型偏乐观，仅对照用）
        self.motion = motion
        # 世界坐标下的当前值与速度（SmoothDamp 需要连续速度状态）
        self._wx = [0.0, 0.0, 0.0]
        self._wv = [0.0, 0.0, 0.0]
        self._smooth_time = [0.3, 0.3, 0.3]
        # 上料序列：形态下标 0..11 的列表；None = 与平台一致，每轮 12 种形态不放回随机抽取
        self.feed_sequence = list(feed_sequence) if feed_sequence else None
        self.feed_count = 0
        self.pool = []
        self.material_type = None
        self.material_ink = None
        self.on_stand = False
        self.tex_rnd = V.NetRandom()
        self.servos = {ax: {'name': ax, 'SpeedSetting': 0.0, 'PositionSetting': 0.0,
                            'Acceleration': 0.0, 'Start': False,
                            'SpeedFeedback': 0.0, 'PositionFeedback': 0.0,
                            'Moving': False, 'Arrived': True} for ax in ('X', 'Y', 'Z')}
        self.dio = {'SuctionEnable': False, 'SuctionDisable': False, 'MaterialFeed': False,
                    'SuctionEnabled': False, 'SuctionDisabled': True,
                    'MaterialInPosition': False, 'Start': False}
        self.material_defect = None
        self.last_feed = False
        self.feed_at = 0.0
        self.pending_release = False
        self.score = {'correct': 0, 'wrong': 0, 'placed': {}}
        self.log = []

    def _tick_axis(self, idx, ax, dt):
        """单轴一步。idx: 0=X 1=Y 2=Z"""
        s = self.servos[ax]
        tgt_mm = s['PositionSetting']
        if not s['Start']:
            s['SpeedFeedback'] = 0.0
            s['Moving'] = False
            self._wv[idx] = 0.0
            return
        if self.motion == 'linear':
            spd = max(0.0, s['SpeedSetting']) * 100.0        # SpeedSetting 1-5 -> 100..500 mm/s
            cur = s['PositionFeedback']
            d = tgt_mm - cur
            if abs(d) <= spd * dt:
                s['PositionFeedback'] = tgt_mm
            else:
                s['PositionFeedback'] = cur + (spd * dt) * (1 if d > 0 else -1)
                # 反馈速度：按本步位移折算
                s['SpeedFeedback'] = abs(s['PositionFeedback'] - cur) / max(dt, 1e-6)
            s['Arrived'] = abs(s['PositionFeedback'] - tgt_mm) < 0.5
            s['Moving'] = not s['Arrived']
            return
        # --- 平台真实运动律：smoothTime = dist/maxSpeed，再 SmoothDamp ---
        cur_w = self._wx[idx]
        tgt_w = tgt_mm / MM_PER_UNIT
        max_speed = max(1e-3, float(s['SpeedSetting']))      # 世界单位/s
        self._smooth_time[idx] = abs(tgt_w - cur_w) / max_speed
        nxt, vel = smoothdamp(cur_w, tgt_w, self._wv[idx], self._smooth_time[idx], dt)
        self._wx[idx] = nxt
        self._wv[idx] = vel
        mm = nxt * MM_PER_UNIT
        s['SpeedFeedback'] = abs(vel) * MM_PER_UNIT          # mm/s
        s['PositionFeedback'] = mm
        s['Arrived'] = abs(mm - tgt_mm) < 0.5
        s['Moving'] = not s['Arrived']

    def _tick(self, dt):
        for idx, ax in enumerate(('X', 'Y', 'Z')):
            self._tick_axis(idx, ax, dt)
        # IO
        # 平台：置物台上已有物料时不再生成（model_generator.canGen）
        if self.dio['MaterialFeed'] and not self.last_feed and not self.on_stand:
            self.feed_at = time.time() + 0.4                # 上料 0.4s 后到位
            if self.feed_sequence:
                t = self.feed_sequence[self.feed_count % len(self.feed_sequence)]
            else:
                if not self.pool:
                    self.pool = list(range(12))
                t = self.pool.pop(random.randrange(len(self.pool)))
            self.material_type = t
            self.material_defect = V.CLASS_OF_TYPE[t]
            self.material_ink, _ = V.generate(t, self.tex_rnd)
            self.on_stand = True
            self.feed_count += 1
            self.emit(f'[上料] 第 {self.feed_count} 件：{V.TYPES[t]}（{self.material_defect}）')
        self.last_feed = self.dio['MaterialFeed']
        if self.feed_at and time.time() >= self.feed_at:
            self.dio['MaterialInPosition'] = True
            self.feed_at = 0.0
        # 吸盘
        if self.dio['SuctionEnable']:
            if self.dio['MaterialInPosition']:
                self.dio['MaterialInPosition'] = False      # 取走物料
                self.on_stand = False
                self.pending_release = True
            self.dio['SuctionEnabled'] = True
            self.dio['SuctionDisabled'] = False
        else:
            self.dio['SuctionEnabled'] = False
            self.dio['SuctionDisabled'] = True
            if self.pending_release:
                self.pending_release = False
                self._judge()

    def emit(self, msg):
        self.log.append(msg)
        print(msg)

    def _judge(self):
        """释放物料时按落点判分（对齐平台的绿/红判分语义）"""
        if self.material_defect is None:
            return
        pos = {ax: s['PositionFeedback'] for ax, s in self.servos.items()}
        if abs(pos['Z'] - SLOT_Z) > 15:
            self.emit('[判分] 未在库位高度释放，忽略')
            return
        idx = slot_index(pos['X'], pos['Y'])
        if idx is None:
            self.emit('[判分] 释放点不在任何库位上，忽略')
            return
        col = (idx - 1) // 3
        want = DEFECTS[col]
        ok = (self.material_defect == want)
        tag = '正确(绿)' if ok else '错误(红)'
        self.score['correct' if ok else 'wrong'] += 1
        self.score['placed'][idx] = (self.material_defect, tag)
        self.emit(f'[判分] 库位 {idx}（第{col+1}列，应为 {want}）'
                  f'放入 {self.material_defect} -> {tag}  '
                  f'累计 正确{self.score["correct"]}/错误{self.score["wrong"]}')
        self.material_defect = None

    def snapshot(self):
        with self.lock:
            return {'ServoX': dict(self.servos['X']), 'ServoY': dict(self.servos['Y']),
                    'ServoZ': dict(self.servos['Z']), 'DIO': dict(self.dio)}

    def apply(self, msg):
        """把 PLC 发来的 Machine JSON 落到模拟器里"""
        with self.lock:
            for ax in ('ServoX', 'ServoY', 'ServoZ'):
                m = msg.get(ax) or {}
                s = self.servos[ax[5]]
                for k in ('SpeedSetting', 'PositionSetting', 'Acceleration', 'Start'):
                    if k in m:
                        s[k] = m[k]
            d = msg.get('DIO') or {}
            for k in ('SuctionEnable', 'SuctionDisable', 'MaterialFeed'):
                if k in d:
                    self.dio[k] = d[k]

    def press_start(self):
        with self.lock:
            self.dio['Start'] = not self.dio['Start']
            return self.dio['Start']


class MachineServer(threading.Thread):
    def __init__(self, sim, port):
        super().__init__(daemon=True)
        self.sim, self.port = sim, port
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(('0.0.0.0', port))
        self.srv.listen(2)

    def run(self):
        print(f'[机器服务] 监听 {self.port}，等待 PLC 控制程序连接...')
        while True:
            conn, addr = self.srv.accept()
            print(f'[机器服务] PLC 已连接 {addr[0]}:{addr[1]}')
            threading.Thread(target=self.serve, args=(conn,), daemon=True).start()

    def serve(self, conn):
        last_tx = 0.0
        buf = ''
        dec = json.JSONDecoder()
        conn.settimeout(0.02)
        while True:
            try:
                chunk = conn.recv(65536)
                if not chunk:
                    print('[机器服务] PLC 断开')
                    return
                buf += chunk.decode('utf-8', 'ignore')
                while buf.strip():
                    try:                                  # 增量解析：一次消费一个完整 JSON
                        obj, end = dec.raw_decode(buf.lstrip())
                    except ValueError:
                        buf = buf.lstrip()
                        break
                    self.sim.apply(obj)
                    buf = buf.lstrip()[end:]
            except socket.timeout:
                pass
            except Exception as e:
                print(f'[机器服务] 接收错误: {e}')
                return
            now = time.time()
            if now - last_tx >= 0.02:                    # 20ms 回一次状态
                # 用真实经过时间推进物理，并按 FixedUpdate(0.02s) 定步长积分，贴近平台
                elapsed = min(0.5, now - last_tx) if last_tx else 0.02
                last_tx = now
                steps = max(1, int(round(elapsed / UNITY_FIXED_DT)))
                for _ in range(steps):
                    self.sim._tick(UNITY_FIXED_DT)
                try:
                    conn.sendall(json.dumps(self.sim.snapshot(),
                                            ensure_ascii=False).encode('utf-8'))
                except Exception:
                    return


class CameraServer(threading.Thread):
    def __init__(self, sim, port, images_dir=None, cam_scale=1.0):
        super().__init__(daemon=True)
        self.sim, self.port, self.dir = sim, port, images_dir
        self.size = (int(V.CAM_W * cam_scale), int(V.CAM_H * cam_scale))
        self.files = []
        if images_dir and os.path.isdir(images_dir):
            self.files = sorted(os.path.join(images_dir, f) for f in os.listdir(images_dir)
                                if f.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp')))
            print(f'[相机服务] 使用目录图片 {len(self.files)} 张: {images_dir}')
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(('0.0.0.0', port))
        self.srv.listen(2)
        self.idx = 0
        self.rng = np.random.default_rng(20261017)

    def run(self):
        print(f'[相机服务] 监听 {self.port}，等待视觉程序连接...')
        while True:
            conn, addr = self.srv.accept()
            print(f'[相机服务] 视觉程序已连接 {addr[0]}:{addr[1]}')
            threading.Thread(target=self.serve, args=(conn,), daemon=True).start()

    def _image(self):
        """出图：优先用 --images 指定的目录，否则把当前物料的纹理贴到圆盘上渲染"""
        if self.files:
            p = self.files[self.idx % len(self.files)]
            self.idx += 1
            with open(p, 'rb') as f:
                return p, f.read()
        with self.sim.lock:
            ink, t = (self.sim.material_ink, self.sim.material_type) if self.sim.on_stand else (None, None)
        if ink is None:                                  # 置物台为空：只有白色圆盘
            ink, name = np.zeros((V.TEX, V.TEX), np.uint8), '空'
        else:
            name = f'{V.TYPES[t]}/{V.CLASS_OF_TYPE[t]}'
        img = V.render_camera(ink, self.rng, size=self.size)
        ok, buf = cv2.imencode('.png', img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        return f'<{name}>', buf.tobytes()

    def serve(self, conn):
        while True:
            try:
                data = conn.recv(1024)
                if not data:
                    print('[相机服务] 视觉程序断开')
                    return
                cmd = data.decode('utf-8', 'ignore').strip()
                if 'camera:start' in cmd.lower().replace(' ', ''):
                    name, img = self._image()
                    conn.sendall(struct.pack('>I', len(img)) + img)
                    print(f'[相机服务] 收到 "{cmd}" -> 已回图 {name} ({len(img)} 字节)')
                else:
                    print(f'[相机服务] 忽略未知命令: {cmd!r}')
            except Exception as e:
                print(f'[相机服务] 错误: {e}')
                return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--machine-port', type=int, default=50005)
    ap.add_argument('--camera-port', type=int, default=5001)
    ap.add_argument('--images', default=None, help='用自己的图片目录（按文件名顺序循环）')
    ap.add_argument('--no-auto-start', action='store_true', help='不自动按下启动按钮，改为按 s 切换')
    ap.add_argument('--feed-sequence', default=None,
                    help='预设上料形态序列（逗号分隔，形态名见 vnp_defects.TYPES），循环使用；'
                         '默认与平台一致：每轮 12 种形态不放回随机抽取')
    ap.add_argument('--cam-scale', type=float, default=1.0, help='相机图分辨率比例（1.0 = 4096x3000）')
    ap.add_argument('--motion', default='smoothdamp', choices=['smoothdamp', 'linear'],
                    help='运动模型：smoothdamp=平台真实运动律（默认）；linear=匀速简化（偏乐观）')
    args = ap.parse_args()

    seq = None
    if args.feed_sequence:
        seq = [V.TYPES.index(x.strip()) for x in args.feed_sequence.split(',') if x.strip()]
    sim = MachineSim(auto_start=not args.no_auto_start, feed_sequence=seq,
                     motion=args.motion)
    if sim.auto_start:
        threading.Timer(1.0, sim.press_start).start()

    MachineServer(sim, args.machine_port).start()
    CameraServer(sim, args.camera_port, args.images, args.cam_scale).start()

    print(__doc__.split('用法：')[0])
    print(f'>>> 假平台已就绪：机器 {args.machine_port} / 相机 {args.camera_port}')
    print(f'>>> 上料序列: {[V.TYPES[t] for t in seq] if seq else "与平台一致（每轮 12 种形态不放回）"}')
    print(f'>>> 运动模型: {args.motion}'
          + ('（平台真实：smoothTime=d/maxSpeed + SmoothDamp，速度档 1-5 = 100-500mm/s）'
             if args.motion == 'smoothdamp' else '（匀速简化，节拍偏乐观）'))
    print('>>> 按键：s=切换启动信号  m=手动上料  q=退出并打印得分')
    if not sys.stdin.isatty():
        while True:
            time.sleep(1)
    for line in sys.stdin:
        c = line.strip().lower()
        if c == 'q':
            break
        if c == 's':
            print(f'[启动信号] DIO.Start = {sim.press_start()}')
        if c == 'm':
            with sim.lock:
                sim.dio['MaterialFeed'] = True
            time.sleep(0.5)
            with sim.lock:
                sim.dio['MaterialFeed'] = False
            print(f'[上料] 已生成本轮物料: {sim.material_defect}')
    for l in sim.log:
        print(l)
    tot = sim.score['correct'] + sim.score['wrong']
    print(f'得分为：正确 {sim.score["correct"]} / 错误 {sim.score["wrong"]}'
          + (f'  （{sim.score["correct"]}/{tot} = {100*sim.score["correct"]/tot:.0f}%）' if tot else ''))
    print(f'库位明细: {sim.score["placed"]}')


if __name__ == '__main__':
    main()
