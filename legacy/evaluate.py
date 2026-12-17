#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
evaluate.py —— 评估流程：跑数据集 -> 混淆矩阵/指标 -> 失败样本拼图 -> 阈值建议

输出（默认写到 <data>/../report/）：
    report.txt / report.json   指标、每类 P/R/F1、13 种形态准确率、失败清单
    failures.png               失败样本拼图（真值 -> 预测），用于肉眼定位问题
    thresholds.txt             关键特征在各类上的分布，给出阈值建议（调试用）

用法：
    python3 evaluate.py --data dataset
    python3 evaluate.py --data dataset_hard --out report_hard
"""
import argparse
import json
import os
import time
from collections import Counter, defaultdict

import cv2
import numpy as np

from classifier_rules import CLASSES, TH, analyze   # v1 规则法（已退役）

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def build_index(root):
    items = []
    for cls in sorted(os.listdir(root)):
        d = os.path.join(root, cls)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if fn.startswith('._') or fn.startswith('.'):     # 跳过 macOS 旁路文件
                continue
            if fn.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp')):
                typ = fn.rsplit('_', 1)[0]
                items.append((os.path.join(d, fn), cls, typ))
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='dataset')
    ap.add_argument('--out', default=None)
    ap.add_argument('--max-fail-shots', type=int, default=40)
    args = ap.parse_args()
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.data)), 'report')
    os.makedirs(out, exist_ok=True)

    items = build_index(args.data)
    if not items:
        raise SystemExit(f'{args.data} 下没有图片，先生成数据集')

    cm = np.zeros((len(CLASSES) + 1, len(CLASSES) + 1), int)   # 末行/列为 unknown
    type_stat = defaultdict(Counter)
    failures, feat_by = [], defaultdict(lambda: defaultdict(list))
    t0 = time.time()

    for path, cls, typ in items:
        img = cv2.imread(path)
        pred, info = analyze(img)
        p = CLASSES.index(pred) if pred in CLASSES else len(CLASSES)
        t = CLASSES.index(cls)
        cm[t, p] += 1
        type_stat[typ][pred or 'unknown'] += 1
        for f in info.get('comps', []):
            for k in ('bend_ratio', 'bend_radius', 'skel_turn', 'span_ratio', 'solidity', 'extent', 'hole_ratio', 'mean_width'):
                feat_by[cls][k].append(f[k])
        feat_by[cls]['chip_depth'].append(info.get('chip_depth', 0.0))
        if pred != cls:
            failures.append((path, cls, pred, info))

    dt = time.time() - t0
    total = cm.sum()
    acc = np.trace(cm[:len(CLASSES), :len(CLASSES)]) / total
    lines, res = [], {'total': int(total), 'accuracy': round(float(acc), 4),
                      'seconds': round(dt, 2), 'ms_per_image': round(dt / total * 1000, 1),
                      'per_class': {}, 'per_type': {}, 'failures': []}
    lines.append(f'样本总数 {total}   四分类准确率 {acc*100:.2f}%   '
                 f'耗时 {dt:.1f}s（{dt/total*1000:.1f} ms/张）')
    lines.append('')
    lines.append('混淆矩阵（行=真值，列=预测，最后一列/行为 unknown）')
    head = '           ' + ''.join(f'{c:>8s}' for c in CLASSES) + f'{"unknown":>9s}'
    lines.append(head)
    for i, c in enumerate(CLASSES):
        lines.append(f'{c:>8s}   ' + ''.join(f'{cm[i, j]:>8d}' for j in range(len(CLASSES) + 1)))
    lines.append(f'{"unknown":>8s}   ' + ''.join(f'{cm[len(CLASSES), j]:>8d}'
                                                 for j in range(len(CLASSES) + 1)))
    lines.append('')
    for i, c in enumerate(CLASSES):
        tp = cm[i, i]
        fn = cm[i, :len(CLASSES)].sum() - tp
        fp = cm[:len(CLASSES), i].sum() - tp
        prec = tp / max(tp + fp, 1)
        rec = tp / max(tp + fn, 1)
        f1 = 2 * prec * rec / max(prec + rec, 1e-9)
        res['per_class'][c] = {'precision': round(prec, 3), 'recall': round(rec, 3),
                               'f1': round(f1, 3), 'support': int(cm[i, :].sum())}
        lines.append(f'{c}: 精确率 {prec:.3f}  召回率 {rec:.3f}  F1 {f1:.3f}  '
                     f'（{int(cm[i, :].sum())} 张）')
    lines.append('')
    lines.append('各形态准确率（13 种）')
    for typ in sorted(type_stat):
        st = type_stat[typ]
        n = sum(st.values())
        ok = st.get([k for k in st if k in CLASSES][0], 0) if False else None
        # 真值类别取自适应：形态名->类别由目录决定，这里直接用多数正确项统计
        truth = Counter({k: v for k, v in st.items() if k in CLASSES})
        correct = st.get(next(iter(truth), ''), 0)
        # 更稳妥：直接从失败/成功记录里算
        lines.append(f'  {typ}: {n} 张 -> {dict(st)}')
        res['per_type'][typ] = dict(st)

    if failures:
        lines.append('')
        lines.append(f'失败样本 {len(failures)} 张（前 20 条）')
        for path, cls, pred, info in failures[:20]:
            d = {'真值': cls, '预测': pred}
            if info.get('comps'):
                f = max(info['comps'], key=lambda x: x['area'])
                d.update({'填充率': round(f['extent'], 2), '凸度': round(f['solidity'], 2),
                          '孔洞率': round(f['hole_ratio'], 2), '笔画宽': round(f['mean_width'], 1),
                          '弯折比': round(f['bend_ratio'], 2), '中心线转角': round(f['skel_turn']), '曲率半径': round(f['bend_radius'], 2), '跨度比': round(f['span_ratio'], 1)})
            d['边缘凹陷'] = round(info.get('chip_depth', 0) * 100, 1)
            lines.append(f'  {os.path.basename(path)}  {d}')
            res['failures'].append({'file': path, 'true': cls, 'pred': pred})

    # 阈值建议：各类关键特征的分布
    lines.append('')
    lines.append('关键特征分布（用于调 TH 阈值）')
    for k in ('bend_ratio', 'bend_radius', 'skel_turn', 'span_ratio', 'solidity', 'hole_ratio', 'mean_width', 'chip_depth'):
        row = []
        for c in CLASSES:
            v = feat_by[c][k]
            row.append(f'{c}:中位{np.median(v):.2f}' if v else f'{c}:-')
        lines.append(f'  {k:16s} ' + '  '.join(row))

    with open(os.path.join(out, 'report.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    with open(os.path.join(out, 'report.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=2)

    # 失败样本拼图
    if failures:
        n = min(len(failures), args.max_fail_shots)
        cols = 5
        rows = (n + cols - 1) // cols
        plt.figure(figsize=(cols * 3.2, rows * 2.6))
        for i, (path, cls, pred, _) in enumerate(failures[:n]):
            img = cv2.cvtColor(cv2.imread(path), cv2.COLOR_BGR2RGB)
            plt.subplot(rows, cols, i + 1)
            plt.imshow(img)
            plt.title(f'真:{cls} -> 预:{pred}', fontsize=9,
                      color='red' if pred == 'unknown' else 'black')
            plt.axis('off')
        plt.tight_layout()
        plt.savefig(os.path.join(out, 'failures.png'), dpi=110)
        plt.close()

    print('\n'.join(lines[:40]))
    print(f'\n报告已写入 {out}/report.txt, report.json' +
          (f', failures.png（{len(failures)} 张）' if failures else ''))


if __name__ == '__main__':
    main()
