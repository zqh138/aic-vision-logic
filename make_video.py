#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_video.py —— 录像工具包：演练视频 + 播报提词表。

赛题对视频有两条硬性要求，本工具各解决一个：

  1) "视频无剪切；过程中设备或软件自动运行，不允许人为干预；需清晰反映比赛结果"
     -> 本工具从**真实运行日志**逐件取图、逐件生成画面，不做任何剪辑拼接，
        每件的识别结果/库位/判分（绿红）都直接来自运行数据。

  2) "选手在比赛过程中须逐一播报物料检测是否正确，播报结果须与设备运行视频结果一致"
     -> 本工具从同一份运行数据生成**带时间戳的播报提词表**，播报内容与画面天然一致，
        杜绝"念错类别/说反结果"这类失分。

重要说明（请勿误用）：
    默认生成的视频是**演练视频**，用的是本地假平台，画面会打上
    "演练视频 · 非参赛提交件" 水印。它用于：验证流程、练习播报节奏、作为正式录像的模板。
    **正式提交件必须用官方"视觉逻辑算法应用仿真平台"或真实设备录制**，
    录制方法见 提交清单.md；录完后用本工具的 --cues-only 从平台运行日志生成提词表。

用法：
    # 演练：跑一遍假平台流程并出视频 + 提词表
    python3 make_video.py

    # 只出提词表（正式录像时用平台自己的日志）
    python3 make_video.py --cues-only --from-log mock.log vision.log

    # 调参：每件停留秒数、分辨率
    python3 make_video.py --hold 2.5 --size 1280x720
"""
import argparse
import glob
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable

FONT_CANDIDATES = [
    '/System/Library/Fonts/Hiragino Sans GB.ttc',
    '/System/Library/Fonts/Supplemental/Songti.ttc',
    '/System/Library/Fonts/STHeiti Medium.ttc',
    'C:/Windows/Fonts/msyh.ttc',            # Windows 微软雅黑（现场用）
    'C:/Windows/Fonts/simhei.ttf',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
]
CLASSES = ['孔洞', '污渍', '划痕', '破损']
CLASS_COLOR = {'孔洞': (66, 133, 244), '污渍': (219, 68, 55),
               '划痕': (244, 180, 0), '破损': (15, 157, 88)}
BG = (18, 22, 28)
PANEL = (30, 36, 44)
FG = (235, 238, 242)
DIM = (150, 158, 168)


def font(size):
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


# ----------------------------------------------------------------- 运行流程
def wait_port(host, port, timeout=20.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def run_pipeline(workdir, pieces=12):
    """跑一遍假平台流程，返回 (每件记录, 每件相机图路径)"""
    mock_log = os.path.join(workdir, 'mock.log')
    vis_log = os.path.join(workdir, 'vision.log')
    ctl_log = os.path.join(workdir, 'controller.log')
    img_dir = os.path.join(workdir, 'received_images')
    procs = []
    try:
        with open(mock_log, 'w') as mf:
            procs.append(subprocess.Popen([PY, '-u', os.path.join(HERE, 'mock_platform.py')],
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
        with open(ctl_log, 'w') as cf:
            subprocess.run([PY, '-u', os.path.join(HERE, 'plc_controller.py'),
                            '--pieces', str(pieces)], stdout=cf, stderr=subprocess.STDOUT,
                           cwd=HERE, timeout=600)
    finally:
        for p in procs:
            try:
                p.send_signal(signal.SIGTERM); p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        time.sleep(0.6)
    return parse_logs([mock_log, vis_log, ctl_log], img_dir)


def parse_logs(log_paths, img_dir=None, slot_map=None):
    """从运行日志还原每件记录：识别类别、库位、判分结果、耗时

    两种日志都能解析：
      * 假平台日志（含"[判分] 库位 N（第C列，应为 X）放入 Y -> 正确(绿)"）—— 直接读判分；
      * **正式平台的视觉服务日志**（只有"识别=X ... -> N号库位"）—— 用已证实的
        列↔类别映射反推：库位 N 属于第 (N-1)//3+1 列，与识别类别的应有列比较即可判断对错。
        这样现场无需额外记录，提词表就能与视频一致。
    """
    slot_map = slot_map or CLASSES
    text = ''
    for p in log_paths:
        if os.path.exists(p):
            with open(p, encoding='utf-8', errors='ignore') as f:
                text += f.read()

    # 视觉侧：识别=类别 ... 下一个空位 -> N号库位
    recs = []
    for m in re.finditer(r'识别=(\S+?)\s+.*?-> (\d+)号库位', text):
        recs.append({'cls': m.group(1), 'slot': int(m.group(2))})
    # 平台判分：[判分] 库位 N（第C列，应为 X）放入 Y -> 正确(绿)/错误(红)
    judged = []
    for m in re.finditer(r'\[判分\] 库位 (\d+)（第(\d)列，应为 (\S+?)）放入 (\S+?) -> (正确\(绿\)|错误\(红\))',
                         text):
        judged.append({'slot': int(m.group(1)), 'col': int(m.group(2)),
                       'expect': m.group(3), 'actual': m.group(4),
                       'ok': m.group(5).startswith('正确')})
    # 控制侧耗时
    times = [float(x) for x in re.findall(r'放置完成 库位\d+ 耗时 ([\d.]+)s', text)]

    imgs = []
    if img_dir and os.path.isdir(img_dir):
        imgs = sorted(f for f in glob.glob(os.path.join(img_dir, '*.png'))
                      if not os.path.basename(f).startswith('._'))

    if judged:
        out = []
        for i, j in enumerate(judged):
            out.append({
                'idx': i + 1, 'slot': j['slot'], 'col': j['col'], 'expect': j['expect'],
                'cls': j['actual'], 'ok': j['ok'],
                'seconds': times[i] if i < len(times) else None,
                'img': imgs[i] if i < len(imgs) else None,
            })
        return out

    # 回退：只有视觉服务日志（正式平台场景）——按列↔类别映射反推对错
    out = []
    for i, r in enumerate(recs):
        cls, slot = r['cls'], r['slot']
        col = (slot - 1) // 3 + 1
        try:
            expect_col = slot_map.index(cls) + 1
        except ValueError:
            expect_col = None
        out.append({
            'idx': i + 1, 'slot': slot, 'col': col,
            'expect': slot_map[col - 1] if col <= len(slot_map) else '?',
            'cls': cls,
            'ok': (expect_col == col) if expect_col else False,
            'seconds': times[i] if i < len(times) else None,
            'img': imgs[i] if i < len(imgs) else None,
        })
    return out


def cue_sheet(records, title='视觉逻辑算法应用赛 · 播报提词表'):
    """生成带时间戳的播报提词表；播报内容与画面同源，保证一致"""
    lines = [f'# {title}', '',
             '> 播报口径：每件一条，念出"第几件 / 识别为什么 / 放进几号库位 / 显示绿还是红 / 正确还是错误"。',
             '> 本表由运行数据自动生成，与视频画面同源，因此播报结果必然与视频一致。', '']
    t = 0.0
    for r in records:
        tag = '正确' if r['ok'] else '错误'
        color = '绿色' if r['ok'] else '红色'
        lines.append(f"[{int(t//60):02d}:{t%60:04.1f}] 第 {r['idx']} 件，识别为{r['cls']}，"
                     f"放入 {r['slot']} 号库位，显示{color}，{tag}。")
        t += r.get('seconds') or 5.0
    ok_n = sum(1 for r in records if r['ok'])
    lines += ['', f"[{int(t//60):02d}:{t%60:04.1f}] "
                  f"12 件全部完成，正确 {ok_n} 件，错误 {len(records)-ok_n} 件，用时约 {t:.0f} 秒。"]
    return '\n'.join(lines) + '\n'


# ----------------------------------------------------------------- 画面渲染
def render_frame(rec, placed, size, watermark, elapsed, total):
    """渲染一帧：左=相机图，右=货架状态图，下=播报字幕"""
    W, H = size
    img = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(img)
    f_title = font(int(H * 0.033))
    f_norm = font(int(H * 0.026))
    f_small = font(int(H * 0.020))
    f_cap = font(int(H * 0.030))

    # 顶栏
    d.rectangle([0, 0, W, int(H * 0.085)], fill=PANEL)
    d.text((int(W * 0.02), int(H * 0.018)), '视觉逻辑算法应用仿真平台 · 物料分拣',
           font=f_title, fill=FG)
    d.text((int(W * 0.72), int(H * 0.024)), f'{rec["idx"] if rec else 0}/{total} 件',
           font=f_norm, fill=FG)

    # 左：相机图
    left_w = int(W * 0.46)
    img_y = int(H * 0.13)
    if rec and rec.get('img') and os.path.exists(rec['img']):
        cam = Image.open(rec['img']).convert('RGB')
        cam.thumbnail((left_w - int(W * 0.04), int(H * 0.52)))
        img.paste(cam, (int(W * 0.02), img_y))
    d.text((int(W * 0.02), int(H * 0.10)), '相机拍摄', font=f_small, fill=DIM)

    # 左：识别结果
    y = int(H * 0.70)
    if rec:
        d.text((int(W * 0.02), y), '识别结果', font=f_small, fill=DIM)
        y += int(H * 0.035)
        d.text((int(W * 0.02), y), f"{rec['cls']}", font=f_title,
               fill=CLASS_COLOR.get(rec['cls'], FG))
        d.text((int(W * 0.20), y + int(H * 0.006)), f"→  {rec['slot']} 号库位",
               font=f_norm, fill=FG)
        y += int(H * 0.055)
        verdict = '正确（绿）' if rec['ok'] else '错误（红）'
        d.text((int(W * 0.02), y), f"平台判分：{verdict}", font=f_norm,
               fill=(15, 200, 120) if rec['ok'] else (230, 70, 70))

    # 右：货架状态图（4 列 x 3 行，列自上而下编号）
    rx0 = int(W * 0.52)
    ry0 = int(H * 0.15)
    cell_w = int(W * 0.095)
    cell_h = int(H * 0.115)
    gap = int(H * 0.016)
    d.text((rx0, int(H * 0.10)), '仓储货架（12 库位，4 列 × 3 行）', font=f_small, fill=DIM)
    for col in range(4):
        for row in range(3):
            slot = col * 3 + row + 1
            x = rx0 + col * (cell_w + gap)
            y = ry0 + row * (cell_h + gap)
            state = placed.get(slot)
            fill = PANEL
            outline = (70, 78, 88)
            if state:
                fill = CLASS_COLOR.get(state['cls'], PANEL)
                outline = (15, 200, 120) if state['ok'] else (230, 70, 70)
            d.rectangle([x, y, x + cell_w, y + cell_h], fill=fill, outline=outline, width=3)
            d.text((x + 6, y + 4), str(slot), font=f_small,
                   fill=FG if state else DIM)
            if state:
                d.text((x + 6, y + cell_h - int(H * 0.038)), state['cls'],
                       font=f_small, fill=(255, 255, 255))

    # 进度与计时
    d.text((rx0, ry0 + 3 * (cell_h + gap) + int(H * 0.01)),
           f'已放置 {len(placed)}/{total}   已用时 {elapsed:.1f}s', font=f_norm, fill=FG)

    # 底部字幕（播报文本）
    cap_y = int(H * 0.885)
    d.rectangle([0, cap_y - int(H * 0.012), W, H], fill=PANEL)
    if rec:
        tag = '正确' if rec['ok'] else '错误'
        color = '绿色' if rec['ok'] else '红色'
        cap = (f"第 {rec['idx']} 件，识别为{rec['cls']}，放入 {rec['slot']} 号库位，"
               f"显示{color}，{tag}。")
    else:
        cap = '系统启动，等待物料……'
    d.text((int(W * 0.02), cap_y), cap, font=f_cap, fill=FG)

    # 水印：斜向半透明平铺，既无法被误当提交件，又不遮挡关键内容（缺陷图/判分/库位）
    if watermark:
        layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        wm = font(int(H * 0.052))
        # 稀疏平铺：够显眼但不遮内容；从画面中段开始，顶栏标题保持干净
        step_x, step_y = int(W * 0.72), int(H * 0.34)
        for gy in range(0, 3):
            for gx in range(-1, 3):
                x = gx * step_x + (step_x // 2 if gy % 2 else 0)
                y = int(H * 0.30) + gy * step_y
                ld.text((x, y), watermark, font=wm, fill=(255, 70, 70, 52))
        img = Image.alpha_composite(img.convert('RGBA'), layer).convert('RGB')
    return img


def build_video(records, out_mp4, size, hold, watermark, fps=25):
    frames_dir = os.path.join(os.path.dirname(out_mp4), 'frames')
    shutil.rmtree(frames_dir, ignore_errors=True)
    os.makedirs(frames_dir, exist_ok=True)

    placed = {}
    seq = []
    elapsed = 0.0
    total = len(records)

    # 片头
    for _ in range(int(fps * 2)):
        seq.append(render_frame(None, {}, size, watermark, 0.0, total))
    # 逐件：每件一帧，持续 hold 秒
    for r in records:
        placed[r['slot']] = {'cls': r['cls'], 'ok': r['ok']}
        elapsed += r.get('seconds') or 5.0
        fr = render_frame(r, dict(placed), size, watermark, elapsed, total)
        seq.extend([fr] * int(fps * hold))
    # 片尾
    for _ in range(int(fps * 3)):
        seq.append(render_frame(records[-1] if records else None, dict(placed), size,
                                watermark, elapsed, total))

    for i, fr in enumerate(seq):
        fr.save(os.path.join(frames_dir, f'f{i:05d}.png'))

    cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-framerate', str(fps),
           '-i', os.path.join(frames_dir, 'f%05d.png'),
           '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '20', out_mp4]
    subprocess.run(cmd, check=True)
    shutil.rmtree(frames_dir, ignore_errors=True)
    return out_mp4


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--hold', type=float, default=2.2, help='每件停留秒数')
    ap.add_argument('--size', default='1280x720')
    ap.add_argument('--out', default='提交材料')
    ap.add_argument('--cues-only', action='store_true', help='只生成播报提词表')
    ap.add_argument('--from-log', nargs='+', default=None,
                    help='从已有日志生成提词表（正式录像时用平台日志）')
    ap.add_argument('--images', default=None, help='配合 --from-log：相机图目录')
    args = ap.parse_args()

    W, H = (int(x) for x in args.size.lower().split('x'))
    outdir = os.path.join(HERE, args.out)
    os.makedirs(outdir, exist_ok=True)

    if args.cues_only or args.from_log:
        logs = args.from_log or []
        if not logs:
            raise SystemExit('--cues-only 需要配合 --from-log 指定日志文件')
        recs = parse_logs(logs, args.images)
        if not recs:
            raise SystemExit('未能从日志解析出判分记录，请检查日志内容')
        cues = os.path.join(outdir, '播报提词表.md')
        with open(cues, 'w', encoding='utf-8') as f:
            f.write(cue_sheet(recs))
        print(f'已生成播报提词表（{len(recs)} 件）-> {cues}')
        return

    print('=' * 62)
    print('录像工具包：跑一遍完整流程，逐件取图并生成演练视频 + 播报提词表')
    print('=' * 62)
    workdir = os.path.join(HERE, 'video_out')
    shutil.rmtree(workdir, ignore_errors=True)
    os.makedirs(workdir, exist_ok=True)

    print('\n[1/3] 运行流程（假平台 + 视觉服务 + 控制逻辑，12 件）...')
    recs = run_pipeline(workdir)
    if not recs:
        raise SystemExit('未取得运行记录')
    ok = sum(1 for r in recs if r['ok'])
    print(f'      完成 {len(recs)} 件，正确 {ok}，错误 {len(recs)-ok}')

    print('\n[2/3] 生成播报提词表...')
    cues = os.path.join(outdir, '播报提词表.md')
    with open(cues, 'w', encoding='utf-8') as f:
        f.write(cue_sheet(recs))
    print(f'      -> {cues}')

    print('\n[3/3] 渲染演练视频...')
    mp4 = os.path.join(outdir, '演练视频_非提交件.mp4')
    build_video(recs, mp4, (W, H), args.hold, '演练视频 · 非参赛提交件')
    dur = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                          '-of', 'csv=p=0', mp4], capture_output=True, text=True).stdout.strip()
    print(f'      -> {mp4}（时长 {float(dur):.1f}s）')
    print('\n注意：这是演练视频（画面已打水印），用于验证流程与练习播报节奏。')
    print('      正式提交件必须用官方平台或真实设备录制，见 提交清单.md。')


if __name__ == '__main__':
    main()
