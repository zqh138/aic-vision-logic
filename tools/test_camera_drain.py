#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vision_service._drain_camera 测试：平台画面"拍照"按钮会不经请求往 5001
连接推一张图，grab_image 必须先丢弃这些积压数据，否则会把旧图当成本次取图结果。

    python3 tools/test_camera_drain.py
"""
import os, socket, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import vision_service as VS

A = b'A' * 123     # 平台主动推送的图（"拍照"按钮产生）
B = b'B' * 456     # 收到 Camera:Start=True 后真正要取的图


def frame(data):
    return len(data).to_bytes(4, 'big') + data


def fake_camera(port, push_a, ready):
    """假平台相机：客户端连上后可选地立刻主动推图 A（模拟"拍照"按钮），
    收到 Camera:Start=True 后回图 B。"""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', port))
    srv.listen(1)
    ready.set()
    conn, _ = srv.accept()
    try:
        if push_a:
            conn.sendall(frame(A))
        buf = b''
        while VS.VIRTUAL_CMD_CAMERA_START.encode('utf-8') not in buf:
            buf += conn.recv(1024)
        conn.sendall(frame(B))
    finally:
        conn.close()
        srv.close()


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def make_service(port):
    cfg = VS.Cfg()
    cfg.plc_host = '127.0.0.1'
    cfg.plc_port = 0
    cfg.cam_host = '127.0.0.1'
    cfg.cam_port = port
    cfg.timeout = 5
    cfg.save_dir = tempfile.mkdtemp()
    cfg.overflow = 'best'
    cfg.offline_dir = None
    cfg.slot_map = ['孔洞', '污渍', '划痕', '破损']
    return VS.VisionService(cfg)


def run_case(push_a):
    port = free_port()
    ready = threading.Event()
    t = threading.Thread(target=fake_camera, args=(port, push_a, ready), daemon=True)
    t.start()
    ready.wait(5)
    svc = make_service(port)
    assert svc.connect_camera(), '连接假相机失败'
    time.sleep(0.3)                    # 让主动推送的图 A 落到接收缓冲
    data, err = svc.grab_image()
    assert err is None and data == B, (err, None if data is None else data[:8])
    svc._drop_camera()
    t.join(5)


def main():
    run_case(push_a=True)
    print('场景1 平台主动推图 A：grab_image 丢弃 A，拿到本次取图 B  OK')
    run_case(push_a=False)
    print('场景2 无主动推送：grab_image 照常拿到 B  OK')
    print('全部通过')


if __name__ == '__main__':
    main()
