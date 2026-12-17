#!/usr/bin/env bash
# package_submission.sh —— 按赛题命名规则生成提交目录树（省赛线上）
#
# 赛题"作品提交要求"的命名规则（原文照抄）：
#   一级目录命名：学校名称_团队编号_队长姓名
#   二级目录命名：
#     a.团队编号_源代码
#     b.团队编号_竞赛任务完成视频
#     c.团队编号_选手参赛视频
#     d.答辩 ppt
#   文件格式要求：源代码 zip/rar/7z ｜ 竞赛视频 mp4 ｜ 视觉识别图集 jpg/png ｜ 答辩 ppt pptx
#
# 说明：二级目录里只列了 a~d 四项，但 (4)(5) 明确要求同时提交"视觉识别图集"，
#       故本脚本额外建一个 视觉识别图集/ 目录（规则未列但必交，不能漏）。
#
# 用法：
#     ./package_submission.sh 清华大学 2026T001 张三
#     ./package_submission.sh 清华大学 2026T001 张三 --no-video   # 视频还没录时先出其余部分
set -euo pipefail

if [ $# -lt 3 ]; then
  echo "用法: $0 <学校名称> <团队编号> <队长姓名> [--no-video]" >&2
  exit 1
fi

SCHOOL="$1"; TEAM="$2"; LEADER="$3"; NO_VIDEO="${4:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$HERE/提交包/${SCHOOL}_${TEAM}_${LEADER}"

echo "== 生成提交目录树 =="
echo "  一级目录：${SCHOOL}_${TEAM}_${LEADER}"
rm -rf "$ROOT"
mkdir -p "$ROOT/${TEAM}_源代码" \
         "$ROOT/${TEAM}_竞赛任务完成视频" \
         "$ROOT/${TEAM}_选手参赛视频" \
         "$ROOT/答辩 ppt" \
         "$ROOT/视觉识别图集"

# ---- a. 源代码（打成 zip，排除数据集/报告/编译中间产物）----
# 用 Python 写 zip：系统 zip 对非 ASCII 路径名（控制程序工程/）不打 UTF-8 标志，
# Windows 资源管理器解压会出乱码目录；zipfile 会自动置 UTF-8 标志位。
echo "  [a] ${TEAM}_源代码/"
clean() { find "$HERE" -name '._*' -delete 2>/dev/null || true; }
clean
TEAM="$TEAM" ROOT="$ROOT" HERE="$HERE" python3 - <<'PYEOF'
import os, zipfile

ROOT = os.environ['HERE']
OUT = os.path.join(os.environ['ROOT'], os.environ['TEAM'] + '_源代码',
                  os.environ['TEAM'] + '_源代码.zip')
TOP = ['vision_service.py', 'classifier.py', 'vnp_defects.py', 'model/defect_cnn.npz',
       '启动视觉服务.bat',
       'train_cnn.py', 'plc_controller.py', 'e2e_test.py', 'make_ppt.py', 'make_video.py',
       'mock_platform.py', 'selftest.py', 'preflight.py', 'tune_camera.py',
       'tools', 'legacy', 'Containerfile', 'Dockerfile', 'requirements-vision.txt',
       'record_screen.sh', '控制程序工程',
       '列类别映射_已证实.md', '运动模型_已证实.md', '视觉评估结论.md', '提交清单.md',
       '现场单页检查表.md', 'README.md']
SKIP_DIRS = {'bin', 'obj', '.vs', '__pycache__', 'e2e_out', 'video_out', '.git'}

def skip(rel):
    parts = rel.replace(os.sep, '/').split('/')
    if any(p.startswith('._') or p == '.DS_Store' for p in parts):
        return True
    return any(p in SKIP_DIRS or p.startswith('dataset') or p.startswith('report')
               for p in parts)

os.makedirs(os.path.dirname(OUT), exist_ok=True)
n = 0
with zipfile.ZipFile(OUT, 'w', zipfile.ZIP_DEFLATED) as zf:
    for item in TOP:
        p = os.path.join(ROOT, item)
        if os.path.isfile(p):
            zf.write(p, item); n += 1
        elif os.path.isdir(p):
            for dp, dns, fns in os.walk(p):
                dns.sort()
                for fn in sorted(fns):
                    full = os.path.join(dp, fn)
                    rel = os.path.relpath(full, ROOT).replace(os.sep, '/')
                    if not skip(rel):
                        zf.write(full, rel); n += 1
        else:
            print(f'    [警告] 清单项不存在，已跳过: {item}')
print(f'    源代码 zip 共 {n} 个文件')
PYEOF

# ---- b/c. 视频（录好后放进对应目录；未录时提示）----
for kind in 竞赛任务完成视频 选手参赛视频; do
  dst="$ROOT/${TEAM}_${kind}"
  if [ -f "$HERE/提交材料/${kind}.mp4" ]; then
    cp "$HERE/提交材料/${kind}.mp4" "$dst/"
    echo "  [b/c] ${TEAM}_${kind}/ <- 提交材料/${kind}.mp4"
  else
    echo "  [b/c] ${TEAM}_${kind}/  ← 待放入 ${kind}.mp4"
    if [ "$kind" = "竞赛任务完成视频" ] && [ "$NO_VIDEO" != "--no-video" ]; then
      echo "        （还没录？先跑 python3 preflight.py 自检，再 ./record_screen.sh 240 ...）"
    fi
  fi
done
# 演练视频绝不进提交包，明确排除
if [ -f "$HERE/提交材料/演练视频_非提交件.mp4" ]; then
  echo "  [注意] 提交材料/演练视频_非提交件.mp4 是演练件，已按设计【不】放入提交包"
fi

# ---- d. 答辩 ppt ----
echo "  [d] 答辩 ppt/"
if [ -f "$HERE/答辩材料/视觉逻辑算法应用赛_答辩.pptx" ]; then
  cp "$HERE/答辩材料/视觉逻辑算法应用赛_答辩.pptx" "$ROOT/答辩 ppt/"
else
  echo "      未找到 pptx，请先运行 python3 make_ppt.py"
fi

# ---- 视觉识别图集（jpg/png）----
echo "  [图集] 视觉识别图集/"
if [ -d "$HERE/received_images" ]; then
  n=$(find "$HERE/received_images" -name '*.png' -o -name '*.jpg' 2>/dev/null | grep -cv '/\._' || true)
  if [ "${n:-0}" -gt 0 ]; then
    find "$HERE/received_images" \( -name '*.png' -o -name '*.jpg' \) ! -name '._*' \
      -exec cp {} "$ROOT/视觉识别图集/" \;
    echo "      已复制 $n 张"; else
    echo "      received_images/ 还没有图片（跑一次视觉服务即可自动存档）"
  fi
else
  echo "      received_images/ 不存在（视觉服务运行时自动创建并存档）"
fi

# ---- 顶层留一份"给组委会的说明"清单 ----
cat > "$ROOT/提交内容说明.txt" <<EOF
${SCHOOL} · ${TEAM} · ${LEADER}
视觉逻辑算法应用赛（省赛线上）提交内容

一级目录：${SCHOOL}_${TEAM}_${LEADER}
二级目录：
  a. ${TEAM}_源代码/              —— 源代码（zip）
  b. ${TEAM}_竞赛任务完成视频/     —— mp4，无剪切、全自动运行
  c. ${TEAM}_选手参赛视频/         —— mp4，手持身份证检录、逐一播报
  d. 答辩 ppt/                     —— pptx
另外：视觉识别图集/                —— 赛题(4)(5)要求提交（命名规则未单列），png

上传方式：百度网盘，链接有效期设为永久、不设提取码。
注：本包【不含】演练视频（演练视频画面带"非参赛提交件"水印，非提交材料）。
EOF

# exFAT/网络卷上 cp/unzip 会留下 ._ AppleDouble 旁路文件，删掉再展示
find "$ROOT" -name '._*' -delete 2>/dev/null || true

echo
echo "== 完成，目录树如下 =="
find "$ROOT" -maxdepth 2 | sed "s|$HERE/||" | sort
echo
echo "下一步："
echo "  1) 用百度网盘上传目录：${SCHOOL}_${TEAM}_${LEADER}"
echo "  2) 链接有效期设为【永久】、【不设提取码】"
echo "  3) 总决赛另需邮件提交：源码 + docker 容器镜像 + 技术实施方案文档 → 1023196461@qq.com"
