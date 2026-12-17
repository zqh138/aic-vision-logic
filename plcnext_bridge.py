#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
plcnext_bridge.py —— 国赛 PLCnext（J24001 -QX-VC1000-V6.0）视觉变量桥接器。

直接对接《J24001 -QX-VC1000-V6.0.pcwex》（VPLCNEXT CONTROL 1000 ARM64 / epc-1502-lan1-1）：
  PLCnext 变量协议（参见 MainChain.pou/CHAIN.st 与 imageClassify.pou/Code.st）：
    - PLC -> 视觉：
        Rsc_xExecute (BOOL) / Camera.Start (BOOL) : 拍照触发上升沿
        Camera.Reset (BOOL)                       : 清轮复位（对应 ClearStore / 长按复位）
    - 视觉 -> PLC：
        Camera.CommOK (BOOL)                      : 通信心跳（TRUE）
        Camera.Ready  (BOOL)                      : 相机/模型就绪（TRUE）
        Camera.Prog   (INT)                       : 4-bit 缺陷组合掩码 1..15（供 eHMI 显示中文标签）
        Camera.Data   (INT)                       : 目标库位 1..12（xDirectSlotMode=TRUE）或掩码 1..15；失败填 100
        Camera.Done   (BOOL)                      : 本次拍照识别完成

支持三种传输后端：
  1) rest   : PLCnext 内置 eHMI/REST 变量接口（https://<plc-ip>/_pxc_api/api/variables，无需额外装包）
  2) opcua  : PLCnext OPC UA 服务（opc.tcp://<plc-ip>:4840，需环境装有 opcua 或 asyncua）
  3) mock   : 本地内存模拟 PLC（用于脱机单元测试和流程演练）

用法：
    python3 plcnext_bridge.py --backend rest --plc-ip 192.168.3.99 --cam-host 127.0.0.1
    python3 plcnext_bridge.py --backend opcua --plc-ip 192.168.3.99 --camera-device 0
    python3 plcnext_bridge.py --backend mock --offline-dir ./test_imgs
"""
import argparse
import glob
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request

import cv2
import numpy as np

from national_classifier import analyze_national, load_national_model
from national_vision_service import CameraLink, NationalRoundTable, load_slot_config, piece_signature


def log(msg):
    print(f'{time.strftime("%H:%M:%S")} [PLCnextBridge] {msg}', flush=True)


class PLCnextRestBackend:
    """PLCnext 内置 HTTPS REST API 变量读写（兼容 VPLCNEXT CONTROL 1000 / AXC F / EPC1502）"""

    def __init__(self, ip, prefix='Arp.Plc.Eclr/', verify_ssl=False, token=None):
        self.base = f'https://{ip}/_pxc_api/api/variables'
        self.prefix = prefix
        self.token = token
        self.ctx = ssl.create_default_context()
        if not verify_ssl:
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE

    def _var(self, name):
        return f'{self.prefix}{name}'

    def read(self, names):
        paths = ','.join(self._var(n) for n in names)
        req = urllib.request.Request(f'{self.base}?paths={paths}', method='GET')
        if self.token:
            req.add_header('Authorization', f'Bearer {self.token}')
        with urllib.request.urlopen(req, context=self.ctx, timeout=3.0) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        out = {}
        for item in data.get('variables', []):
            path = item.get('path', '')
            short = path[len(self.prefix):] if path.startswith(self.prefix) else path
            out[short] = item.get('value')
        return out

    def write(self, mapping):
        payload = {
            'pathPrefix': self.prefix,
            'variables': [{'path': k, 'value': v, 'valueType': 'Constant'} for k, v in mapping.items()],
        }
        body = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(self.base, data=body, method='PUT')
        req.add_header('Content-Type', 'application/json')
        if self.token:
            req.add_header('Authorization', f'Bearer {self.token}')
        with urllib.request.urlopen(req, context=self.ctx, timeout=3.0) as resp:
            return resp.status


class PLCnextOpcUaBackend:
    """PLCnext OPC UA 客户端（端口 4840，变量需在工程里勾选 OPC 或 GDS Ports=All/Marked）"""

    def __init__(self, ip, port=4840, ns_prefix='ns=6;s=Arp.Plc.Eclr/'):
        try:
            from opcua import Client, ua
        except ImportError as e:
            raise RuntimeError('OPC UA 模式需要 python-opcua (`pip install opcua`)') from e
        self.ua = ua
        self.client = Client(f'opc.tcp://{ip}:{port}')
        self.ns_prefix = ns_prefix
        self.client.connect()
        log(f'OPC UA 已连接 opc.tcp://{ip}:{port}')

    def read(self, names):
        return {n: self.client.get_node(f'{self.ns_prefix}{n}').get_value() for n in names}

    def write(self, mapping):
        for k, v in mapping.items():
            node = self.client.get_node(f'{self.ns_prefix}{k}')
            if isinstance(v, bool):
                node.set_value(self.ua.Variant(v, self.ua.VariantType.Boolean))
            elif isinstance(v, int):
                node.set_value(self.ua.Variant(v, self.ua.VariantType.Int16))
            else:
                node.set_value(v)

    def close(self):
        try:
            self.client.disconnect()
        except Exception:
            pass


class MockPLCnextBackend:
    """离线测试用模拟 PLCnext 寄存器"""

    def __init__(self):
        self.regs = {
            'Rsc_xExecute': False,
            'Camera.Start': False,
            'Camera.Reset': False,
            'Camera.CommOK': False,
            'Camera.Ready': False,
            'Camera.Done': False,
            'Camera.Prog': 0,
            'Camera.Data': 0,
        }

    def read(self, names):
        return {n: self.regs.get(n) for n in names}

    def write(self, mapping):
        self.regs.update(mapping)


def grab_image(args, cam_link, offline_files, offline_idx):
    if offline_files:
        p = offline_files[offline_idx[0] % len(offline_files)]
        offline_idx[0] += 1
        return cv2.imread(p, cv2.IMREAD_COLOR), os.path.basename(p)
    if args.camera_device is not None:
        cap = cv2.VideoCapture(args.camera_device)
        ok, frame = cap.read()
        cap.release()
        return (frame if ok else None), f'cam{args.camera_device}'
    if cam_link is not None:
        raw, err = cam_link.capture()
        if err is not None or not raw:
            return None, f'err={err}'
        return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR), 'tcp5001'
    return None, 'no-source'


def run_step(backend, table, args, cam_link, offline_files, offline_idx, prev_state):
    """单步轮询 PLCnext 状态并响应拍照/复位请求"""
    vals = backend.read(['Rsc_xExecute', 'Camera.Start', 'Camera.Reset'])
    trig = bool(vals.get('Rsc_xExecute') or vals.get('Camera.Start'))
    rst = bool(vals.get('Camera.Reset'))

    if rst and not prev_state['rst']:
        table.reset()
        backend.write({'Camera.Data': 0, 'Camera.Prog': 0, 'Camera.Done': False})
        log('响应 PLC Camera.Reset：视觉库位占用表已清轮')
    prev_state['rst'] = rst

    if trig and not prev_state['trig']:
        t0 = time.time()
        backend.write({'Camera.Done': False, 'Camera.Data': 0})
        img, src = grab_image(args, cam_link, offline_files, offline_idx)
        if img is None:
            backend.write({'Camera.Data': 100, 'Camera.Prog': 0, 'Camera.Done': True})
            log(f'触发拍照但取图失败（{src}） -> 写入 Camera.Data=100')
        else:
            mask, lbl, info = analyze_national(img, keep_ink=True)
            dt_ms = (time.time() - t0) * 1000
            if mask == 0:
                backend.write({'Camera.Data': 100, 'Camera.Prog': 0, 'Camera.Done': True})
                log(f'触发拍照（{src}）未检出缺陷（{dt_ms:.0f}ms） -> Camera.Data=100')
            else:
                slot, _, why = table.decide(mask, info['probs'], piece_signature(info))
                out_data = mask if args.output_mode == 'mask' else (slot if slot > 0 else 100)
                backend.write({
                    'Camera.Prog': int(mask),
                    'Camera.Data': int(out_data),
                    'Camera.Done': True,
                })
                log(f'触发拍照（{src}）{lbl} mask={mask} -> Camera.Data={out_data}, Prog={mask} ({dt_ms:.0f}ms) | {why}')
    prev_state['trig'] = trig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--backend', choices=['rest', 'opcua', 'mock'], default='rest')
    ap.add_argument('--plc-ip', default=os.environ.get('PLCNEXT_IP', '192.168.3.99'))
    ap.add_argument('--opcua-port', type=int, default=4840)
    ap.add_argument('--cam-host', default=os.environ.get('CAM_HOST', '127.0.0.1'))
    ap.add_argument('--cam-port', type=int, default=int(os.environ.get('CAM_PORT', '5001')))
    ap.add_argument('--camera-device', type=int, default=None, help='可选：直接用 USB/工业相机索引')
    ap.add_argument('--offline-dir', default=None, help='可选：从目录顺序取图（无相机调试用）')
    ap.add_argument('--slot-map', default=None)
    ap.add_argument('--output-mode', choices=['slot', 'mask'], default='slot',
                    help='slot=写入库位号 1..12（配合 xDirectSlotMode=TRUE）；mask=写入 1..15 组合掩码')
    ap.add_argument('--poll-ms', type=int, default=50)
    args = ap.parse_args()

    slot_cfg = load_slot_config(args.slot_map)
    ver = load_national_model(optional=True) or 'geo-only'
    table = NationalRoundTable(slot_cfg)

    offline_files = []
    if args.offline_dir:
        offline_files = sorted(glob.glob(os.path.join(args.offline_dir, '*.png')) +
                               glob.glob(os.path.join(args.offline_dir, '*.jpg')))
    cam_link = None if (offline_files or args.camera_device is not None) else CameraLink(args.cam_host, args.cam_port)

    if args.backend == 'rest':
        backend = PLCnextRestBackend(args.plc_ip)
    elif args.backend == 'opcua':
        backend = PLCnextOpcUaBackend(args.plc_ip, port=args.opcua_port)
    else:
        backend = MockPLCnextBackend()

    log(f'桥接器就绪 backend={args.backend} plc={args.plc_ip} model={ver} output={args.output_mode}')
    backend.write({'Camera.CommOK': True, 'Camera.Ready': True})

    prev_state = {'trig': False, 'rst': False}
    offline_idx = [0]
    try:
        while True:
            try:
                run_step(backend, table, args, cam_link, offline_files, offline_idx, prev_state)
            except (urllib.error.URLError, OSError) as e:
                log(f'PLCnext 通信异常: {e}，1s 后重试...')
                time.sleep(1.0)
            time.sleep(args.poll_ms / 1000.0)
    except KeyboardInterrupt:
        log('桥接器已退出')


if __name__ == '__main__':
    main()
