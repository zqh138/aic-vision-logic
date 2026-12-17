#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
e2e_test.py —— 端到端联调与验收：假平台 + 视觉服务 + 控制逻辑，全链跑 12 件。

它回答的是比赛最关心的两个数：
    * 12 件里放对几件（对应"竞赛结果 48 分 = 12×4"）
    * 总耗时多少秒（对应"脱机竞赛 ≤3 分钟得 12 分"）

流程：起 mock_platform（机器 50005 / 相机 5001）与 vision_service（PLC 50050），
再跑 plc_controller 搬 12 件；结束后从假平台日志里统计判分结果并给出通过/不通过。

用法：
    python3 e2e_test.py                 # 跑一轮
    python3 e2e_test.py --rounds 3      # 连跑三轮（看稳定性）
"""
import argparse
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
# 脱机竞赛的满分线（赛题：≤3 分钟得 12 分，且须 12 件全对）
TIME_BUDGET_S = 180.0
EXPECT_PIECES = 12


def port_in_use(host, port):
    """端口是否已被占用（用来发现"上一次的服务没关干净"这种坑）"""
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def wait_port(host, port, timeout=15.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def run_round(idx, workdir, verbose=False):
    mock_log = os.path.join(workdir, f'mock_{idx}.log')
    vis_log = os.path.join(workdir, f'vision_{idx}.log')
    img_dir = os.path.join(workdir, f'received_images_{idx}')
    procs = []
    try:
        with open(mock_log, 'w') as mf:
            # 默认用平台真实运动律（smoothTime=d/maxSpeed + SmoothDamp），
            # 匀速模型的节拍偏保守，见 运动模型_已证实.md
            procs.append(subprocess.Popen([PY, '-u', os.path.join(HERE, 'mock_platform.py'),
                                           '--motion', 'smoothdamp'],
                                          stdout=mf, stderr=subprocess.STDOUT, cwd=HERE))
        if not wait_port('127.0.0.1', 50005):
            raise RuntimeError('假平台机器服务未就绪')
        with open(vis_log, 'w') as vf:
            procs.append(subprocess.Popen([PY, '-u', os.path.join(HERE, 'vision_service.py'),
                                           '--save-dir', img_dir],
                                          stdout=vf, stderr=subprocess.STDOUT, cwd=HERE))
        if not wait_port('127.0.0.1', 50050):
            raise RuntimeError('视觉服务未就绪')
        time.sleep(0.5)

        cmd = [PY, '-u', os.path.join(HERE, 'plc_controller.py'),
               '--pieces', str(EXPECT_PIECES)]
        if verbose:
            cmd.append('--verbose')
        r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, timeout=600)
        out = r.stdout

        m_total = re.search(r'总耗时 ([\d.]+)s', out)
        m_ok = re.search(r'搬运完成：(\d+)/(\d+)', out)
        if not (m_total and m_ok):
            print(out[-2000:])
            raise RuntimeError('控制程序输出无法解析')

        time.sleep(0.5)
        with open(mock_log, encoding='utf-8', errors='ignore') as f:
            mlog = f.read()
        scored = re.findall(r'-> 正确\(绿\)', mlog)
        wrong = re.findall(r'-> 错误\(红\)', mlog)
        placed = re.findall(r'\[判分\] 库位 (\d+)', mlog)
        return {
            'moved': int(m_ok.group(1)), 'pieces': int(m_ok.group(2)),
            'seconds': float(m_total.group(1)),
            'correct': len(scored), 'wrong': len(wrong),
            'slots': [int(x) for x in placed],
        }
    finally:
        for p in procs:
            try:
                p.send_signal(signal.SIGTERM)
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        time.sleep(0.6)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rounds', type=int, default=1)
    ap.add_argument('--verbose', action='store_true')
    args = ap.parse_args()

    # 前置检查：如果端口已被别的进程占用（例如上次跑完没关干净、或自己手动起过服务），
    # 本脚本会连上那些"外来"服务，导致结果不可信——例如视觉服务的库位占用表已被
    # 前一次调用消耗，就会出现"11/12、判分 0/0"这类假结果。所以先拦下来。
    busy = [p for p in (50005, 5001, 50050) if port_in_use('127.0.0.1', p)]
    if busy:
        print('=' * 62)
        print(f'检测到端口已被占用：{busy}')
        print('这说明已有服务在运行（上次没关干净，或你手动起过）。')
        print('继续跑会连上那些服务，结果不可信（例如视觉的库位占用表已被消耗）。')
        print()
        print('请先停掉再跑，例如：')
        print('    pkill -f mock_platform.py; pkill -f vision_service.py')
        print('    # 容器： podman stop vision')
        print('=' * 62)
        return 2

    workdir = os.path.join(HERE, 'e2e_out')
    shutil.rmtree(workdir, ignore_errors=True)
    os.makedirs(workdir, exist_ok=True)

    print('=' * 62)
    print('端到端联调：假平台(50005/5001) + 视觉服务(50050) + 控制逻辑')
    print(f'验收线：{EXPECT_PIECES} 件全对，且总耗时 ≤ {TIME_BUDGET_S:.0f}s')
    print('=' * 62)

    all_pass = True
    for i in range(1, args.rounds + 1):
        print(f'\n----- 第 {i} 轮 -----')
        try:
            res = run_round(i, workdir, verbose=args.verbose)
        except Exception as e:
            print(f'第 {i} 轮失败：{e}')
            all_pass = False
            continue
        ok_full = res['correct'] == EXPECT_PIECES and res['wrong'] == 0
        ok_time = res['seconds'] <= TIME_BUDGET_S
        print(f"搬运 {res['moved']}/{res['pieces']} 件；"
              f"平台判分 正确 {res['correct']} / 错误 {res['wrong']}")
        print(f"总耗时 {res['seconds']:.1f}s（{res['seconds']/60:.2f} 分钟，"
              f"余量 {TIME_BUDGET_S - res['seconds']:.0f}s）")
        print(f"落位序列 {res['slots']}")
        print(f"  12/12 全对 : {'通过' if ok_full else '未通过'}")
        print(f"  时限内完成 : {'通过' if ok_time else '未通过'}")
        all_pass = all_pass and ok_full and ok_time

    print('\n' + '=' * 62)
    print(f'结论：{"通过 —— 具备完赛条件" if all_pass else "未通过 —— 见上面明细"}')
    print(f'过程文件：{workdir}/')
    print('=' * 62)
    return 0 if all_pass else 1


if __name__ == '__main__':
    sys.exit(main())
