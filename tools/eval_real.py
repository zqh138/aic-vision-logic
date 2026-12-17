#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真机回归：真实相机图（带平台纹理标签）+ 平台落盘纹理，全部过一遍识别。

标签来源：平台每生成一件物料就把纹理写到 FailureImages/defect_<形态>_<时间>.png，
相机图按"拍照时间之前最近的一张纹理"配对（见 真实相机图/labels.json）。

用法：
    python3 tools/eval_real.py                 # 用当前 classifier
    python3 tools/eval_real.py --legacy        # 对照：v1 规则法
"""
import glob, json, os, sys, time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import vnp_defects as V

CAM_DIR = os.path.join(ROOT, '真实相机图')
TEX_DIR = os.path.join(ROOT, '真实纹理')


def main():
    legacy = '--legacy' in sys.argv
    if legacy:
        sys.path.insert(0, os.path.join(ROOT, 'legacy'))
        import classifier_rules as C
    else:
        import classifier as C
    labels = json.load(open(os.path.join(CAM_DIR, 'labels.json'), encoding='utf-8'))
    conf = np.zeros((4, 4), int)
    wrong, times, margins = [], [], []
    for name, lab in sorted(labels.items()):
        img = cv2.imread(os.path.join(CAM_DIR, name), cv2.IMREAD_COLOR)
        truth = V.CLASS_OF_TYPE[V.TYPES.index(lab['type'])]
        t0 = time.time()
        cls, info = C.analyze(img)
        times.append(time.time() - t0)
        ti = V.CLASSES.index(truth)
        if cls is None:
            wrong.append((name, lab['type'], 'None', ''))
            continue
        conf[ti, V.CLASSES.index(cls)] += 1
        extra = ''
        if not legacy:
            pc = sorted(info['class_probs'], reverse=True)
            margins.append(pc[0] - pc[1])
            extra = f'{info["type"]} p={info["confidence"]:.4f}'
        if cls != truth:
            wrong.append((name, lab['type'], cls, extra))
    n = len(labels)
    ok = int(np.trace(conf))
    print(f'真实相机图：{ok}/{n} = {100*ok/n:.2f}%   单张平均 {1000*np.mean(times):.0f} ms（最慢 {1000*max(times):.0f} ms）')
    print('混淆矩阵（行=真值，列=预测）：' + ' '.join(V.CLASSES))
    for c, row in zip(V.CLASSES, conf):
        print(f'  {c}  ' + ' '.join(f'{v:4d}' for v in row))
    for w in wrong:
        print('  错: %s 真=%s 判=%s %s' % w)
    if margins:
        print(f'类别置信度差（第一-第二）最小 {min(margins):.4f}，中位数 {np.median(margins):.4f}')

    if not legacy:
        files = sorted(glob.glob(os.path.join(TEX_DIR, 'defect_*.png')))
        ok_t = ok_c = 0
        for p in files:
            kind = os.path.basename(p)[7:].rsplit('_', 3)[0]
            probs = C.predict_types(V.texture_png_to_ink(p))
            t = int(np.argmax(probs))
            ok_t += V.TYPES[t] == kind
            good = V.CLASS_OF_TYPE[t] == V.CLASS_OF_TYPE[V.TYPES.index(kind)]
            ok_c += good
            if not good:
                print('  纹理错:', os.path.basename(p), '->', V.TYPES[t])
        print(f'平台落盘纹理：类别 {ok_c}/{len(files)}，形态 {ok_t}/{len(files)}')


if __name__ == '__main__':
    main()
