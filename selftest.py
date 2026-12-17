#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selftest.py —— 用与 C# 控制程序相同的握手过程验证 mock_platform 是否可用"""
import json
import socket
import struct
import time

MACHINE = ('127.0.0.1', 50005)
CAMERA = ('127.0.0.1', 5001)


def machine_msg(x, y, z, spd=5, start=True, suction=None, feed=None):
    return {
        "ServoX": {"Name": "X", "SpeedSetting": spd, "PositionSetting": x, "Acceleration": 0, "Start": start},
        "ServoY": {"Name": "Y", "SpeedSetting": spd, "PositionSetting": y, "Acceleration": 0, "Start": start},
        "ServoZ": {"Name": "Z", "SpeedSetting": spd, "PositionSetting": z, "Acceleration": 0, "Start": start},
        "DIO": {"SuctionEnable": bool(suction), "SuctionDisable": suction is False,
                "MaterialFeed": bool(feed)},
    }


class Reader:
    """按增量 JSON 解析读取状态（假平台每 20ms 回一帧，只保留最新一帧）"""

    def __init__(self, sock):
        self.sock = sock
        self.buf = ''
        self.dec = json.JSONDecoder()
        self.last = None

    def pump(self, timeout=0.3):
        self.sock.settimeout(timeout)
        t_end = time.time() + timeout
        while time.time() < t_end:
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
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
                self.last = obj
                self.buf = self.buf.lstrip()[end:]
        return self.last

    def wait_for(self, pred, timeout=6.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            st = self.pump(0.3)
            if st and pred(st):
                return st
        return None


def recv_state(sock, timeout=0.5):
    return Reader(sock).pump(timeout)


def main():
    print('--- 1) 机器服务握手 ---')
    m = socket.create_connection(MACHINE, timeout=3)
    rd = Reader(m)
    m.sendall(json.dumps(machine_msg(0, 240, 48)).encode())
    st = rd.wait_for(lambda s: 'DIO' in s, 3)
    print('   首次回包字段:', sorted(st.keys()), '| DIO:', sorted(st['DIO'].keys()))

    print('--- 2) 上料：MaterialFeed -> MaterialInPosition ---')
    m.sendall(json.dumps(machine_msg(0, 240, 48, start=False, feed=True)).encode())
    st = rd.wait_for(lambda s: s['DIO']['MaterialInPosition'], 3)
    print('   物料到位:', bool(st))
    m.sendall(json.dumps(machine_msg(0, 240, 48, start=False, feed=False)).encode())

    print('--- 3) 运动：移动到抓取位 (266,283,48) ---')
    t0 = time.time()
    m.sendall(json.dumps(machine_msg(266, 283, 48, spd=5)).encode())
    st = rd.wait_for(lambda s: all(s[a]['Arrived'] for a in ('ServoX', 'ServoY', 'ServoZ')), 8)
    if st:
        print(f'   到位耗时 {time.time()-t0:.2f}s 位置=',
              {a: round(st[a]['PositionFeedback'], 1) for a in ('ServoX', 'ServoY', 'ServoZ')})
    else:
        print('   !! 未在 8s 内到位')

    print('--- 4) 取料：吸盘使能 ---')
    m.sendall(json.dumps(machine_msg(266, 283, 48, suction=True)).encode())
    st = rd.wait_for(lambda s: s['DIO']['SuctionEnabled'], 3)
    print('   SuctionEnabled=', bool(st), ' 料已取走(MaterialInPosition 应为 False)=',
          not (st or {}).get('DIO', {}).get('MaterialInPosition', True))

    print('--- 5) 放到 1 号库位（第1列，应为 孔洞）后释放 ---')
    m.sendall(json.dumps(machine_msg(19, 30, 184, suction=True)).encode())
    rd.wait_for(lambda s: all(s[a]['Arrived'] for a in ('ServoX', 'ServoY', 'ServoZ')), 8)
    m.sendall(json.dumps(machine_msg(19, 30, 184, suction=False)).encode())
    time.sleep(0.4)
    rd.pump(0.3)

    print('--- 6) 相机服务：Camera:Start=True -> 4字节长度 + 图像 ---')
    c = socket.create_connection(CAMERA, timeout=3)
    c.sendall(b'Camera:Start=True')
    head = b''
    while len(head) < 4:
        head += c.recv(4 - len(head))
    size = struct.unpack('>I', head)[0]
    img = b''
    while len(img) < size:
        img += c.recv(size - len(img))
    png = img[:8] == b'\x89PNG\r\n\x1a\n'
    print(f'   图像 {size} 字节, PNG 合法: {png}')
    with open('/tmp/mock_shot.png', 'wb') as f:
        f.write(img)

    print('--- 7) 再上料并直接放到 4 号库位（第2列）看判分 ---')
    m.sendall(json.dumps(machine_msg(0, 240, 48, start=False, feed=True)).encode())
    rd.wait_for(lambda s: s['DIO']['MaterialInPosition'], 3)
    m.sendall(json.dumps(machine_msg(0, 240, 48, start=False, feed=False)).encode())
    m.sendall(json.dumps(machine_msg(84, 30, 184, suction=True)).encode())
    rd.wait_for(lambda s: s['DIO']['SuctionEnabled'], 3)
    rd.wait_for(lambda s: all(s[a]['Arrived'] for a in ('ServoX', 'ServoY', 'ServoZ')), 8)
    m.sendall(json.dumps(machine_msg(84, 30, 184, suction=False)).encode())
    time.sleep(0.4)
    rd.pump(0.3)
    print('   完成（判分结果见 mock 进程日志）')
    print('测试结束')


if __name__ == '__main__':
    main()
