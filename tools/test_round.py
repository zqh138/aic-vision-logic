#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""库位决策（vision_service.RoundTable）的场景测试，不需要平台/相机。

    python3 tools/test_round.py
"""
import os, sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import vision_service as VS
from vnp_defects import CLASS_OF_TYPE, CLASSES, TYPES

MAP = ['孔洞', '污渍', '划痕', '破损']


def probs(t, p=0.999, alt=None, p_alt=0.0):
    v = np.full(12, (1 - p - p_alt) / 10.0)
    v[t] = p
    if alt is not None:
        v[alt] = p_alt
    return v / v.sum()


def sig(i):
    s = np.zeros((64, 64), bool)
    s[(i * 5) % 60:(i * 5) % 60 + 4, i % 60:i % 60 + 4] = True
    return s


def correct_col(slot, t):
    return MAP[(slot - 1) // 3] == CLASS_OF_TYPE[t]


def run(order, overrides=None, overflow='best'):
    tb = VS.RoundTable(MAP, overflow)
    ok, slots = 0, []
    for i, t in enumerate(order):
        p = (overrides or {}).get(i, probs(t))
        s, cls, why = tb.decide(p, sig(i))
        slots.append(s)
        ok += correct_col(s, t)
    return ok, slots, tb


def main():
    rng = np.random.default_rng(0)
    # 1) 全部识别正确：12/12，库位不重复
    for _ in range(50):
        order = list(rng.permutation(12))
        ok, slots, _ = run(order)
        assert ok == 12 and sorted(slots) == list(range(1, 13)), (order, slots)
    print('场景1 全部识别正确：50 轮均 12/12、库位不重复  OK')

    # 2) 一件认错（钝角 -> 曲线，置信 0.90），且发生在同类曲线都还没出现之前
    order = [9, 0, 6, 3, 7, 1, 8, 4, 10, 2, 5, 11]
    bad = {0: probs(9, p=0.08, alt=7, p_alt=0.90)}
    ok_best, slots_best, _ = run(order, bad, 'best')
    ok_any, slots_any, _ = run(order, bad, 'anywhere')
    print(f'场景2 一件认错：best 策略 {ok_best}/12  {slots_best}')
    print(f'                anywhere 策略 {ok_any}/12  {slots_any}')
    assert ok_best == 10 and ok_best > ok_any, '一个错点应止损在 2 件以内（认错的 1 件 + 被挤出的 1 件）'

    # 3) 同一形态先出现过，再来一件犹豫的认错 -> 形态去重把它纠正回来
    order = [7, 9, 0, 6, 3, 1, 8, 4, 10, 2, 5, 11]
    bad = {1: probs(9, p=0.08, alt=7, p_alt=0.90)}
    ok3, slots3, _ = run(order, bad)
    print(f'场景3 形态去重纠错：{ok3}/12  {slots3}')
    assert ok3 == 12

    # 4) 同一件物料被重复触发（控制侧重发/拒放重来）：幂等返回原库位，不再分配
    tb = VS.RoundTable(MAP)
    s1, _, _ = tb.decide(probs(0), sig(1))
    s2, _, why = tb.decide(probs(0), sig(1))
    assert (s1, s2) == (1, 1) and '重复触发' in why, (s1, s2, why)
    s3, _, _ = tb.decide(probs(1), sig(2))
    assert s3 == 2, s3
    print('场景4 重复触发：仍返回 1 号（幂等），下一件同类形态进本列下一个空位  OK')

    # 5) 结果没发出去：撤销分配
    tb = VS.RoundTable(MAP)
    s1, _, _ = tb.decide(probs(6), sig(1))
    tb.release_last()
    s2, _, _ = tb.decide(probs(6), sig(1))
    assert s1 == s2 == 7, (s1, s2)
    print('场景5 发送失败撤销：库位 7 被重新分配  OK')

    # 6) 一轮放满后自动开新一轮（必须是"新物料"才开：指纹与本轮任何历史都不像）
    tb = VS.RoundTable(MAP)
    for i, t in enumerate(range(12)):
        tb.decide(probs(t), sig(i))
    s, _, _ = tb.decide(probs(11), sig(99))
    assert s == 10, s
    print('场景6 12 个库位分配完 -> 新物料触发新一轮从头分配  OK')

    # 7) VM 实测事故回归：一轮放满后"同一件"被反复触发（控制侧库位表未复位、
    #    逐次拒放）。必须始终返回原库位，绝不能像旧版一样吃光整列再溢出到其他列
    #    （旧版实测给出 10->11->12->1->2->3->4 连环错放）。
    tb = VS.RoundTable(MAP)
    for i, t in enumerate(range(12)):
        tb.decide(probs(t), sig(i))
    stuck = sig(11)                          # 上一轮最后一件（11 号型 -> 12 号库位）
    for k in range(6):
        s, cls, why = tb.decide(probs(11), stuck)
        assert s == 12 and '重复触发' in why, (k, s, cls, why)
    assert all(v is not None for v in tb.state().values()), '重复触发不得新开一轮'
    print('场景7 满轮后同一件重复触发 x6：恒定返回原库位 12，无级联错放  OK')
    print('全部通过')


if __name__ == '__main__':
    main()
