#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
e2e_national_test.py —— 国赛全链路端到端验收（假平台 + 国赛视觉服务 + 控制逻辑）。

验证：
  - mock_platform_national.py 按 national_slot_map.json 随机打乱 12 件多标签物料上料
  - national_vision_service.py 识别 1..4 种组合缺陷并返回精确对应的 1..12 号库位
  - plc_controller.py 驱动搬运至对应库位，核对 12/12 全对且总耗时 ≤ 180s
"""
import os
import socket
import subprocess
import sys
import time

from mock_platform_national import run_mock
from national_vision_service import NationalVisionService, load_slot_config
from national_classifier import load_national_model

HERE = os.path.dirname(os.path.abspath(__file__))


def port_open(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


def main():
    for p in (50005, 5001, 50050):
        if port_open('127.0.0.1', p):
            sys.exit(f'端口 {p} 已被占用，请先关闭已有服务')

    cfg = load_slot_config()
    load_national_model(optional=True)
    sim, stop_ev = run_mock(50005, 5001, cam_scale=0.5, seed=20261125)
    vis = NationalVisionService('127.0.0.1', 50050, '127.0.0.1', 5001, cfg)
    import threading
    threading.Thread(target=vis.serve, daemon=True).start()
    time.sleep(0.8)

    t0 = time.time()
    try:
        r = subprocess.run(
            [sys.executable, '-u', os.path.join(HERE, 'plc_controller.py'),
             '--machine', '127.0.0.1:50005', '--vision', '127.0.0.1:50050', '--pieces', '12'],
            capture_output=True, text=True, timeout=180,
        )
        print(r.stdout)
        if r.stderr:
            print(r.stderr)
    finally:
        vis.stop_event.set()
        stop_ev.set()

    dt = time.time() - t0
    ok_cnt = sum(1 for _, _, _, ok in sim.records if ok)
    total = len(sim.records)
    print('=' * 60)
    print(f'国赛 e2e 结果：放置 {total}/12 件，赛题库位判分 {ok_cnt}/12 正确，耗时 {dt:.1f}s')
    print('=' * 60)
    if ok_cnt != 12 or dt > 180.0:
        sys.exit(1)


if __name__ == '__main__':
    main()
