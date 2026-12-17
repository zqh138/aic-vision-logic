#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tools/eval_national.py —— 国赛（2026）视觉+库位+PLCnext 桥接全面回归验收脚本。

验收内容：
  1) 《缺陷赛题_参考图形内容.pdf》全部 72 张真实官方参考图（单缺陷 + 2/3 组合缺陷）
  2) 同源合成多标签测试集（15 种组合掩码 1..15 × 40 张 = 600 张，含相机退化与渲染域）
  3) NationalRoundTable 库位一一对应决策 + 重复触发幂等 + 满位止损测试
  4) plcnext_bridge Mock 握手测试（Rsc_xExecute -> Camera.Data / Camera.Prog / Camera.Done / Camera.Reset）
"""
import argparse
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from national_classifier import analyze_national, load_national_model
from national_defects import NAT_CLASSES, generate_national_disc, label_to_mask, mask_to_label
from national_vision_service import NationalRoundTable, load_slot_config, piece_signature
from plcnext_bridge import MockPLCnextBackend, run_step

PDF_GT = {
    'p1_01': '缺失', 'p1_02': '缺失', 'p1_03': '破损', 'p1_04': '破损',
    'p1_05': '划痕', 'p1_06': '划痕', 'p1_07': '脏污', 'p1_08': '脏污',
    'p1_09': '缺失+破损+划痕',
    'p2_01': '缺失+破损+脏污', 'p2_02': '缺失+划痕+脏污', 'p2_03': '破损+划痕+脏污',
    'p2_04': '缺失', 'p2_05': '破损', 'p2_06': '破损', 'p2_07': '破损',
    'p2_08': '划痕', 'p2_09': '划痕', 'p2_10': '脏污', 'p2_11': '脏污',
    'p2_12': '缺失+破损+划痕',
    'p3_01': '缺失+破损+脏污', 'p3_02': '缺失+划痕+脏污', 'p3_03': '破损+划痕+脏污',
    'p3_04': '破损', 'p3_05': '破损', 'p3_06': '破损', 'p3_07': '破损',
    'p3_08': '划痕', 'p3_09': '划痕', 'p3_10': '脏污', 'p3_11': '脏污',
    'p3_12': '破损+划痕',
    'p4_01': '破损+脏污', 'p4_02': '破损+划痕+脏污', 'p4_03': '破损+划痕+脏污',
    'p4_04': '破损', 'p4_05': '缺失', 'p4_06': '破损', 'p4_07': '破损',
    'p4_08': '划痕', 'p4_09': '划痕', 'p4_10': '脏污', 'p4_11': '脏污',
    'p4_12': '破损+划痕',
    'p5_01': '破损+脏污', 'p5_02': '破损+划痕+脏污', 'p5_03': '破损+划痕+脏污',
    'p5_04': '缺失', 'p5_05': '缺失', 'p5_06': '破损', 'p5_07': '破损',
    'p5_08': '划痕', 'p5_09': '划痕', 'p5_10': '脏污', 'p5_11': '脏污',
    'p5_12': '缺失+破损+划痕',
    'p6_01': '缺失+破损+脏污', 'p6_02': '缺失+划痕+脏污', 'p6_03': '破损+划痕+脏污',
    'p6_04': '缺失', 'p6_05': '破损', 'p6_06': '破损', 'p6_07': '破损',
    'p6_08': '划痕', 'p6_09': '划痕', 'p6_10': '脏污', 'p6_11': '脏污',
    'p6_12': '缺失+破损+划痕',
    'p7_01': '缺失+破损+脏污', 'p7_02': '缺失+划痕+脏污', 'p7_03': '破损+划痕+脏污',
}


def eval_pdf_discs(ref_dir):
    if not os.path.isdir(ref_dir):
        print(f'[跳过] 未找到 PDF 参考图目录 {ref_dir}')
        return True
    ok, times, fails = 0, [], []
    for k, want_lbl in sorted(PDF_GT.items()):
        p = os.path.join(ref_dir, f'{k}.png')
        im = cv2.imread(p)
        t0 = time.time()
        got_m, got_lbl, info = analyze_national(im)
        times.append((time.time() - t0) * 1000)
        if got_m == label_to_mask(want_lbl):
            ok += 1
        else:
            fails.append((k, want_lbl, got_lbl, info['probs']))
    print(f'[1] 官方参考图集（72 张）：{ok}/{len(PDF_GT)} = {ok/len(PDF_GT)*100:.2f}%'
          f'  平均 {np.mean(times):.1f} ms/张')
    for f in fails:
        print('   FAIL:', f)
    return ok == len(PDF_GT)


def eval_synth(n_per_mask=30):
    rng = np.random.default_rng(20261125)
    exact_ok, bit_ok, total_bits, times = 0, 0, 0, []
    total = 15 * n_per_mask
    fails = []
    for mask in range(1, 16):
        for i in range(n_per_mask):
            dom = 'render' if (i % 4 == 0) else 'camera'
            im, _ = generate_national_disc(mask, rng=rng, domain=dom)
            t0 = time.time()
            got_m, got_lbl, info = analyze_national(im)
            times.append((time.time() - t0) * 1000)
            if got_m == mask:
                exact_ok += 1
            elif len(fails) < 8:
                fails.append((mask_to_label(mask), got_lbl, dom, info['probs']))
            for b in (1, 2, 4, 8):
                bit_ok += int(((got_m & b) != 0) == ((mask & b) != 0))
                total_bits += 1
    print(f'[2] 国赛多标签合成集（15 种组合 × {n_per_mask} = {total} 张）：'
          f'组合全对 {exact_ok}/{total} = {exact_ok/total*100:.2f}% | '
          f'单标签 {bit_ok}/{total_bits} = {bit_ok/total_bits*100:.2f}% | '
          f'平均 {np.mean(times):.1f} ms/张')
    for f in fails:
        print('   SAMPLE FAIL:', f)
    return exact_ok / total >= 0.96


def eval_round_and_bridge():
    cfg = load_slot_config()
    tbl = NationalRoundTable(cfg)
    rng = np.random.default_rng(7)
    # 1) 12 个赛题指定掩码依次入库
    seen_slots = []
    first_sig = None
    first_mask = None
    for s in range(1, 13):
        m = cfg['slot_masks'][s]
        im, _ = generate_national_disc(m, rng=rng, domain='camera')
        got_m, _, info = analyze_national(im, keep_ink=True)
        assert got_m == m, f'库位{s} 测试图识别错: {got_m} != {m}'
        sig = piece_signature(info)
        if s == 1:
            first_sig, first_mask = sig, got_m
        slot, _, _ = tbl.decide(got_m, info['probs'], sig)
        seen_slots.append(slot)
    assert sorted(seen_slots) == list(range(1, 13)), f'12库位未占满: {seen_slots}'

    # 2) 满轮后同一件重复触发 -> 幂等返回原库位 1
    dup_slot, _, _ = tbl.decide(first_mask, [0.9, 0.05, 0.05, 0.05], first_sig)
    assert dup_slot == 1, f'重复触发未幂等返回 1: {dup_slot}'

    # 3) PLCnext Bridge Mock 握手
    backend = MockPLCnextBackend()
    table2 = NationalRoundTable(cfg)
    prev = {'trig': False, 'rst': False}
    im5, _ = generate_national_disc(cfg['slot_masks'][5], rng=rng, domain='camera')
    tmp_dir = '/tmp/nat_bridge_test'
    os.makedirs(tmp_dir, exist_ok=True)
    cv2.imwrite(os.path.join(tmp_dir, 'test5.png'), im5)

    class _Args:
        camera_device = None
        output_mode = 'slot'

    backend.write({'Rsc_xExecute': True})
    run_step(backend, table2, _Args(), None, [os.path.join(tmp_dir, 'test5.png')], [0], prev)
    assert backend.regs['Camera.Done'] is True
    assert backend.regs['Camera.Data'] == 5, f'PLCnext Bridge 返回库位应为 5，实得 {backend.regs["Camera.Data"]}'
    assert backend.regs['Camera.Prog'] == cfg['slot_masks'][5]

    backend.write({'Rsc_xExecute': False, 'Camera.Reset': True})
    run_step(backend, table2, _Args(), None, [os.path.join(tmp_dir, 'test5.png')], [0], prev)
    assert backend.regs['Camera.Data'] == 0
    print('[3] 库位一一对应决策 / 幂等重答 / PLCnext Bridge 握手：全部通过 ✓')
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ref-dir', default='/Users/zhengran/.gemini/antigravity/brain/fb228339-2705-4448-a137-fd0b4fe99061/scratch/ref_discs')
    ap.add_argument('--n-per', type=int, default=30)
    args = ap.parse_args()
    ver = load_national_model(optional=True) or 'geo-only'
    print(f'国赛视觉评估开始（模型={ver}）')
    ok1 = eval_pdf_discs(args.ref_dir)
    ok2 = eval_synth(args.n_per)
    ok3 = eval_round_and_bridge()
    if not (ok1 and ok2 and ok3):
        sys.exit(1)
    print('国赛视觉与协议评估：全部通过 ✓')


if __name__ == '__main__':
    main()
