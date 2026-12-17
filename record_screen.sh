#!/usr/bin/env bash
# record_screen.sh —— 屏幕录制助手：为"竞赛任务完成视频"录制整屏画面。
#
# 赛题要求：视频无剪切、过程中软件自动运行、不允许人为干预、需清晰反映比赛结果。
# 所以录制要点是：**一次录完不中断**，录制期间不要切窗口、不要操作鼠标键盘。
#
# 用法：
#     ./record_screen.sh                 # 默认录 240 秒（比 3 分钟上限留足余量）
#     ./record_screen.sh 300 出片.mp4     # 指定秒数与文件名
#
# 录制前请先把画面准备好（顺序很重要，避免录进准备过程）：
#     1) 启动官方平台，导入并运行视觉算法与控制逻辑，确认连接正常
#     2) 启动视觉服务（容器：podman start vision）确认 PLC 已连接
#     3) 把平台窗口摆到正前方、最大化，确认能看清货架颜色变化
#     4) 物料按赛题顺序摆到待分拣区，选手就位
#     5) 再执行本脚本开始录制 —— 录完立即按 q 结束
set -euo pipefail

DURATION="${1:-240}"
OUT="${2:-竞赛任务完成视频.mp4}"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "未找到 ffmpeg。安装：Windows: winget install Gyan.FFmpeg ｜ macOS: brew install ffmpeg" >&2
  exit 1
fi

echo "== 屏幕录制 =="
echo "  输出：$OUT"
echo "  时长：${DURATION}s（到时自动停止，也可按 q 提前结束）"
echo "  提示：开始后请勿切换窗口或操作键鼠；录完用 ffprobe 检查时长。"
echo

case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*)
    # Windows：gdigrab 抓整屏。若有多屏，用 -i desktop 抓主屏，或用 -offset_x/-offset_y 指定区域
    ffmpeg -y -f gdigrab -framerate 25 -i desktop -t "$DURATION" \
           -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p "$OUT"
    ;;
  Darwin)
    # macOS：avfoundation。屏幕不是固定设备号，自动探测 "Capture screen N"。
    # 首次运行需在"系统设置 → 隐私与安全性 → 屏幕录制"里给终端授权，否则会报
    # "Input/output error"（此时设备列表里能看到屏幕设备但打不开）。
    DEV_LIST="$(ffmpeg -f avfoundation -list_devices true -i "" 2>&1 || true)"
    SCREEN_IDX="$(printf '%s\n' "$DEV_LIST" | grep -o '\[[0-9]*\] Capture screen [0-9]*' | head -1 | sed 's/\[\([0-9]*\)\].*/\1/')"
    if [ -z "${SCREEN_IDX:-}" ]; then
      echo "未能自动探测到屏幕设备。可用设备列表如下，请手动指定：" >&2
      printf '%s\n' "$DEV_LIST" | sed -n '/AVFoundation video devices/,/audio devices/p' >&2
      echo "然后执行： ffmpeg -f avfoundation -i \"<屏幕号>:none\" ..." >&2
      exit 1
    fi
    echo "  探测到屏幕设备号：${SCREEN_IDX}（若无画面请检查屏幕录制权限）"
    ffmpeg -y -f avfoundation -framerate 25 -i "${SCREEN_IDX}:none" -t "$DURATION" \
           -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p "$OUT"
    ;;
  Linux)
    # Linux：x11grab，:0.0 是显示号
    ffmpeg -y -f x11grab -framerate 25 -video_size 1920x1080 -i :0.0 -t "$DURATION" \
           -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p "$OUT"
    ;;
  *)
    echo "未知平台，请手动执行 ffmpeg 录制。" >&2
    exit 1
    ;;
esac

echo
echo "== 录制完成，检查一下 =="
ffprobe -v error -show_entries format=duration,size:stream=width,height,r_frame_rate \
        -of default=nw=1 "$OUT" || true
echo
echo "下一步（保证播报与视频一致）："
echo "  python3 make_video.py --cues-only --from-log <视觉服务日志> \\"
echo "      --images received_images"
echo "  生成的 播报提词表.md 与视频同源，照着念即可。"
