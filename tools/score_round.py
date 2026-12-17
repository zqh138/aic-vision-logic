#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真机一轮复盘：用平台落盘纹理当真值，逐件核对视觉给的库位是否在正确的列。

平台每生成一件物料就写 FailureImages/defect_<形态>_<YYYYMMDD_HHMMSS>_512x512.png，
视觉日志每次触发写一行 "-> 识别=... ；返回 Camera:Result=N"。按时间把每次触发配到
"触发前最近生成的那张纹理"，即可得到该件的真实形态 -> 应进的列。

用法（文件可先从 VM 拷回）：
    python3 tools/score_round.py vision.log FailureImages目录 [--since HH:MM:SS]
"""
import argparse, datetime as dt, glob, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from vnp_defects import CLASS_OF_TYPE, CLASSES, TYPES

MAP = ['孔洞', '污渍', '划痕', '破损']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('log')
    ap.add_argument('tex_dir')
    ap.add_argument('--since', default='00:00:00')
    args = ap.parse_args()
    tex = []
    for p in glob.glob(os.path.join(args.tex_dir, 'defect_*.png')):
        m = re.search(r'defect_(\w+?)_(\d{8}_\d{6})_', os.path.basename(p))
        if m:
            tex.append((dt.datetime.strptime(m.group(2), '%Y%m%d_%H%M%S'), m.group(1)))
    tex.sort()
    if not tex:
        sys.exit('没找到纹理')
    day = tex[-1][0].date()
    since = dt.datetime.combine(day, dt.time.fromisoformat(args.since))
    trig = None
    rows = []
    for line in open(args.log, encoding='utf-8', errors='ignore'):
        m = re.match(r'(\d\d:\d\d:\d\d) - (.*)', line.strip())
        if not m:
            continue
        t = dt.datetime.combine(day, dt.time.fromisoformat(m.group(1)))
        if t < since:
            continue
        if '收到触发命令' in m.group(2):
            trig = t
        r = re.search(r'返回 Camera:Result=(-?\d+)', m.group(2))
        if r and trig:
            prev = [x for x in tex if x[0] <= trig]
            kind = prev[-1][1] if prev else '?'
            rows.append((m.group(1), kind, int(r.group(1)), m.group(2)))
            trig = None
    ok = 0
    for when, kind, slot, msg in rows:
        want = CLASS_OF_TYPE[TYPES.index(kind)] if kind in TYPES else '?'
        got = MAP[(slot - 1) // 3] if 1 <= slot <= 12 else f'错误码{slot}'
        good = want == got
        ok += good
        print(f'{when}  真值 {kind:16s}({want})  -> {slot:3d} 号（{got}列）  {"✓" if good else "✗"}')
    print(f'\n本轮 {len(rows)} 次触发，放对列 {ok} 件')


if __name__ == '__main__':
    main()
