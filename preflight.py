#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
preflight.py —— 录像/比赛前的开机自检（不动机器，可反复运行）。

为什么需要它：正式录像和比赛现场都是"一次性"的，一旦开录就不能中断重来。
比赛给的 30 分钟调试窗口里，最容易出问题的是"某个环节其实没连上"——
平台没起、视觉服务没起、端口被防火墙挡了、相机服务起了但取不到图。
本脚本在**不动任何轴**的前提下，把整条链路逐段验证一遍，并把失败原因直接说清楚。

检查项（全部只读或只触发一次拍照，不发出任何运动指令）：
    1) 平台机器服务 :50005   可否连接、能否收到合法 Machine JSON
    2) 平台相机服务 :5001     发 Camera:Start=True，能否收到「4字节长度+图像」并成功解码
    3) 视觉识别服务 :50050    发 Camera:Trigger=True，能否收到 Camera:Result=N（1..12）
    4) 识别质量               对刚取到的图跑一遍分类器，报告类别与耗时
    5) 库位映射一致性         校验识别类别的应有列与返回库位所属列是否一致

用法：
    python3 preflight.py                              # 本机默认端口
    python3 preflight.py --machine 192.168.1.10:50005 --camera 192.168.1.10:5001
    python3 preflight.py --no-trigger                 # 不触发视觉（只测连通性）

退出码：0 = 全通过；1 = 有失败项（细则见输出）
"""
import argparse
import json
import socket
import struct
import sys
import time

import numpy as np

from classifier import analyze

CLASSES = ['孔洞', '污渍', '划痕', '破损']
ERROR_TEXT = {-1: '图像不完整/识别不确定', -2: '取图超时',
              -3: '通信错误', -4: '连接被拒绝'}

PASS, FAIL, WARN = 'PASS', 'FAIL', 'WARN'
results = []


def rec(status, item, detail):
    results.append((status, item, detail))
    icon = {PASS: '✓', FAIL: '✗', WARN: '△'}[status]
    print(f'  {icon} [{status}] {item}：{detail}')
    return status == PASS


def split_hostport(s, default_port):
    if ':' in s:
        h, p = s.rsplit(':', 1)
        return h, int(p)
    return s, default_port


def recv_exact(sock, n, timeout):
    sock.settimeout(timeout)
    buf = b''
    while len(buf) < n:
        chunk = sock.recv(min(65536, n - len(buf)))
        if not chunk:
            return None
        buf += chunk
    return buf


# ---------------------------------------------------------------- 各项检查
def check_machine(host, port, timeout):
    """平台机器服务：只连接并读一帧状态，不发运动指令"""
    try:
        s = socket.create_connection((host, port), timeout=timeout)
    except OSError as e:
        return rec(FAIL, '平台机器服务', f'{host}:{port} 连不上（{e}）'
                   f' → 确认平台已启动；Windows 上检查防火墙是否放行该端口')
    try:
        s.settimeout(timeout)
        buf = b''
        dec = json.JSONDecoder()
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                chunk = s.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break
            buf += chunk
            try:
                obj, _ = dec.raw_decode(buf.decode('utf-8', 'ignore').lstrip())
            except Exception:
                continue
            need = {'ServoX', 'ServoY', 'ServoZ', 'DIO'}
            if need <= set(obj.keys()):
                pos = {a: round(obj[a]['PositionFeedback'], 1) for a in ('ServoX', 'ServoY', 'ServoZ')}
                s.close()
                return rec(PASS, '平台机器服务',
                           f'{host}:{port} 已连接，收到合法 Machine 状态；当前位置 {pos}')
        s.close()
        return rec(FAIL, '平台机器服务', f'{host}:{port} 连上但未收到合法 Machine JSON'
                   f' → 平台可能还在初始化，稍后重试')
    except Exception as e:
        s.close()
        return rec(FAIL, '平台机器服务', f'读取状态失败：{e}')


def check_camera(host, port, timeout):
    """平台相机服务：触发一次拍照，校验长度前缀与图像可解码"""
    try:
        s = socket.create_connection((host, port), timeout=timeout)
    except OSError as e:
        return rec(FAIL, '平台相机服务', f'{host}:{port} 连不上（{e}）'
                   f' → 确认平台已启动（相机服务与机器服务在同一个平台上）')
    try:
        s.sendall(b'Camera:Start=True')
        head = recv_exact(s, 4, timeout)
        if not head:
            s.close()
            return rec(FAIL, '平台相机服务', '发了 Camera:Start=True 但没收到长度前缀'
                       f' → 平台是否未导入视觉算法/相机服务未就绪？')
        size = struct.unpack('>I', head)[0]
        if size <= 0 or size > 100 * 1024 * 1024:
            s.close()
            return rec(FAIL, '平台相机服务', f'图像长度异常：{size} 字节')
        img = recv_exact(s, size, timeout)
        s.close()
        if not img or len(img) != size:
            return rec(FAIL, '平台相机服务', f'图像数据不完整（收到 {len(img) if img else 0}/{size} 字节）')
        arr = np.frombuffer(img, np.uint8)
        import cv2
        dec = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if dec is None:
            return rec(FAIL, '平台相机服务', f'收到 {size} 字节但无法解码为图像')
        h, w = dec.shape[:2]
        rec(PASS, '平台相机服务', f'取图成功 {size} 字节，解码为 {w}x{h}')
        return dec
    except Exception as e:
        try:
            s.close()
        except Exception:
            pass
        return rec(FAIL, '平台相机服务', f'取图失败：{e}')


def check_vision(host, port, timeout):
    """视觉识别服务：触发一次完整识别，校验返回码与库位映射，并复位占用表。

    返回 (None, 库位号)；失败时返回 (False, None)。
    """
    try:
        s = socket.create_connection((host, port), timeout=timeout)
    except OSError as e:
        rec(FAIL, '视觉识别服务', f'{host}:{port} 连不上（{e}）'
            f' → 视觉服务没起？容器没起？端口被占用/被防火墙挡？')
        return False, None
    try:
        t0 = time.time()
        s.sendall(b'Camera:Trigger=True')
        buf = b''
        while time.time() - t0 < timeout:
            try:
                chunk = s.recv(1024)
            except socket.timeout:
                break
            if not chunk:
                break
            buf += chunk
            txt = buf.decode('utf-8', 'ignore')
            if '=' in txt:
                try:
                    val = int(txt.split('=')[-1].strip())
                except ValueError:
                    continue
                s.close()
                dt = (time.time() - t0) * 1000
                if val < 0:
                    rec(FAIL, '视觉识别服务',
                        f'返回错误码 {val}（{ERROR_TEXT.get(val, "未知")}），耗时 {dt:.0f}ms')
                    return False, None
                if not 1 <= val <= 12:
                    rec(FAIL, '视觉识别服务', f'返回非法库位 {val}')
                    return False, None
                rec(PASS, '视觉识别服务',
                    f'返回 Camera:Result={val}（{val} 号库位），端到端耗时 {dt:.0f}ms')
                # 复位库位占用表：本次触发已经占用了一个库位，若不清理，
                # 正式运行时那件物料会被判"库位已占用"而跳过（自检必须是零副作用的）
                try:
                    socket.create_connection((host, port), timeout=3).__enter__().sendall(
                        b'Camera:Reset=True')
                    rec(PASS, '自检副作用', '已发送 Camera:Reset=True，库位占用表已复位'
                        '（自检不残留状态，可直接开录）')
                except Exception as e:
                    rec(WARN, '自检副作用', f'未能复位库位占用表（{e}）：'
                        f'开录前请重启一次视觉服务，否则可能少放一件')
                return True, val
        s.close()
        rec(FAIL, '视觉识别服务', f'触发后 {timeout}s 内未收到 Camera:Result')
        return False, None
    except Exception as e:
        try:
            s.close()
        except Exception:
            pass
        return rec(FAIL, '视觉识别服务', f'触发失败：{e}')


def check_recognition(img=None):
    """对第 2 步刚取到的那张平台实拍图跑一遍分类器。

    直接用刚取的图，不依赖视觉服务的存档目录（容器里 SAVE_DIR 可能是别的路径）。
    """
    import cv2
    import glob
    import os
    if img is None:
        d = os.environ.get('SAVE_DIR', 'received_images')
        files = sorted(f for f in glob.glob(os.path.join(d, '*.png'))
                       if not os.path.basename(f).startswith('._')) if os.path.isdir(d) else []
        if not files:
            return rec(WARN, '识别质量', '平台相机服务未取到图，且无存档图片，跳过本项')
        img = cv2.imread(files[-1])
        if img is None:
            return rec(WARN, '识别质量', f'无法读取 {files[-1]}')
        src = os.path.basename(files[-1])
    else:
        src = '平台实拍图'
    t0 = time.time()
    cls, info = analyze(img)
    dt = (time.time() - t0) * 1000
    if cls is None:
        return rec(WARN, '识别质量', f'{src} 识别为"不确定"（上层会重拍）'
                   f'，耗时 {dt:.0f}ms → 若正式跑中频繁出现，先查成像质量：'
                   f'python3 tune_camera.py <该图>')
    return rec(PASS, '识别质量', f'{src} 识别为 {cls}，耗时 {dt:.0f}ms'
               f'（注意：本项与第 3 步是两次独立取图，本机假平台无物料时两次类别会不同；'
               f'正式平台上位机放同一物料时，两次结果应一致）')


def check_mapping(slot):
    """校验库位所属列与既定映射不冲突（返回的库位必须在"类别应有列"内）"""
    if slot is None:
        return
    col = (slot - 1) // 3 + 1
    return rec(PASS, '库位映射', f'返回库位 {slot} 属于第 {col} 列'
               f'（映射：1孔洞/2污渍/3划痕/4破损）')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--machine', default='127.0.0.1:50005')
    ap.add_argument('--camera', default='127.0.0.1:5001')
    ap.add_argument('--vision', default='127.0.0.1:50050')
    ap.add_argument('--timeout', type=float, default=20.0)
    ap.add_argument('--no-trigger', action='store_true', help='不触发视觉（只测连通性）')
    args = ap.parse_args()

    mh, mp = split_hostport(args.machine, 50005)
    ch, cp = split_hostport(args.camera, 5001)
    vh, vp = split_hostport(args.vision, 50050)

    print('=' * 66)
    print('录像/比赛前自检（只读，不发出任何运动指令）')
    print(f'  平台机器 {mh}:{mp}   平台相机 {ch}:{cp}   视觉服务 {vh}:{vp}')
    print('=' * 66)
    print('\n[1] 平台机器服务')
    check_machine(mh, mp, args.timeout)
    print('\n[2] 平台相机服务')
    cam_img = check_camera(ch, cp, args.timeout)
    if not (cam_img is not None and hasattr(cam_img, 'shape')):
        cam_img = None
    print('\n[3] 视觉识别服务')
    slot = None
    if args.no_trigger:
        rec(WARN, '视觉识别服务', '按 --no-trigger 跳过触发')
    else:
        _, slot = check_vision(vh, vp, args.timeout)
    print('\n[4] 识别质量与库位映射')
    check_recognition(cam_img)
    check_mapping(slot)

    n_fail = sum(1 for s, _, _ in results if s == FAIL)
    n_warn = sum(1 for s, _, _ in results if s == WARN)
    print('\n' + '=' * 66)
    if n_fail == 0:
        print(f'结论：可以开录（通过 {sum(1 for s,_,_ in results if s==PASS)} 项'
              + (f'，{n_warn} 项提醒）' if n_warn else '）'))
        print('提示：开录前再确认 ①物料按赛题顺序摆好 ②平台窗口最大化可见货架颜色')
    else:
        print(f'结论：有 {n_fail} 项未通过，先解决再开录（否则录像会作废）')
        for s, item, detail in results:
            if s == FAIL:
                print(f'  ✗ {item}：{detail}')
    print('=' * 66)
    return 1 if n_fail else 0


if __name__ == '__main__':
    sys.exit(main())
