#!/usr/bin/env bash
# package_national.sh —— 一键生成国赛交付封装包（含视觉推理服务、PLCnext 桥接、适配版 .pcwex、源码压缩包与可选容器 tar）
#
# 用法：
#   ./package_national.sh                  # 生成 交付物/国赛交付包/（代码+PLC工程+运行脚本+源码zip）
#   ./package_national.sh --build-image    # 同时尝试用 podman/docker 构建并导出容器镜像 .tar
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/交付物/国赛交付包"
BUILD_IMG="${1:-}"

echo "== 生成国赛交付封装包 =="
rm -rf "$OUT"
mkdir -p "$OUT/01_国赛视觉运行包/model" \
         "$OUT/02_PLCnext控制程序/src" \
         "$OUT/03_文档与映射配置"

# 0. 先重生成一遍适配版 .pcwex 确保与最新源码一致
python3 "$HERE/控制程序工程/PLCnext_国赛/adapt_pcwex.py"

# 1. 精简国赛视觉运行包（仅含推理与桥接所需文件，可直接拷到 EPC1502 或比赛机）
cp "$HERE/national_defects.py" \
   "$HERE/national_classifier.py" \
   "$HERE/national_vision_service.py" \
   "$HERE/plcnext_bridge.py" \
   "$HERE/national_slot_map.json" \
   "$HERE/requirements-vision.txt" \
   "$HERE/Containerfile.national" \
   "$HERE/启动国赛视觉服务.bat" \
   "$HERE/启动国赛PLCnext桥接.sh" \
   "$OUT/01_国赛视觉运行包/"
cp "$HERE/model/national_defect_cnn.npz" "$OUT/01_国赛视觉运行包/model/"
chmod +x "$OUT/01_国赛视觉运行包/启动国赛PLCnext桥接.sh"

# 2. PLCnext 控制程序工程（基于 J24001 -QX-VC1000-V6.0.pcwex 适配）
cp "$HERE/控制程序工程/PLCnext_国赛/J24001 -QX-VC1000-V6.0_国赛适配.pcwex" "$OUT/02_PLCnext控制程序/"
cp "$HERE/控制程序工程/PLCnext_国赛/README_国赛PLCnext适配.md" "$OUT/02_PLCnext控制程序/"
cp "$HERE/控制程序工程/PLCnext_国赛/PLC控制程序深度分析.md" "$OUT/02_PLCnext控制程序/" 2>/dev/null || true
cp -r "$HERE/控制程序工程/PLCnext_国赛/src/." "$OUT/02_PLCnext控制程序/src/"

# 3. 赛题配置与说明文档
cp "$HERE/national_slot_map.json" "$OUT/03_文档与映射配置/"
cp "$HERE/视觉评估结论.md" "$HERE/列类别映射_已证实.md" "$HERE/运动模型_已证实.md" "$OUT/03_文档与映射配置/"

# 4. 生成 UTF-8 源码总包（避免 macOS zip 中文路径乱码）
HERE="$HERE" OUT="$OUT" python3 - <<'PYEOF'
import os, zipfile

ROOT = os.environ['HERE']
OUT_ZIP = os.path.join(os.environ['OUT'], '国赛源码全集.zip')
ITEMS = [
    'national_defects.py', 'national_classifier.py', 'train_national_cnn.py',
    'national_vision_service.py', 'plcnext_bridge.py', 'national_slot_map.json',
    'mock_platform_national.py', 'e2e_national_test.py',
    'model/national_defect_cnn.npz',
    'Containerfile.national', 'requirements-vision.txt',
    '启动国赛视觉服务.bat', '启动国赛PLCnext桥接.sh', 'package_national.sh',
    'tools/eval_national.py',
    'vision_service.py', 'classifier.py', 'vnp_defects.py', 'model/defect_cnn.npz',
    'plc_controller.py', 'e2e_test.py', 'mock_platform.py', 'preflight.py',
    '控制程序工程/PLCnext_国赛',
    '控制程序工程/VirtualSimulation',
    'README.md',
]
SKIP_DIRS = {'bin', 'obj', '.vs', '__pycache__', '.git', 'e2e_out'}

n = 0
with zipfile.ZipFile(OUT_ZIP, 'w', zipfile.ZIP_DEFLATED) as zf:
    for item in ITEMS:
        p = os.path.join(ROOT, item)
        if os.path.isfile(p):
            zf.write(p, item); n += 1
        elif os.path.isdir(p):
            for dp, dns, fns in os.walk(p):
                dns.sort()
                for fn in sorted(fns):
                    if fn.startswith('._') or fn == '.DS_Store':
                        continue
                    full = os.path.join(dp, fn)
                    rel = os.path.relpath(full, ROOT).replace(os.sep, '/')
                    if not any(part in SKIP_DIRS for part in rel.split('/')):
                        zf.write(full, rel); n += 1
print(f'已生成 {OUT_ZIP}（共 {n} 个文件）')
PYEOF

# 5. 可选构建容器镜像 tar（若宿主机装有 podman 或 docker）
if [ "$BUILD_IMG" = "--build-image" ]; then
  if command -v podman >/dev/null 2>&1 && podman info >/dev/null 2>&1; then
    podman build --format docker -t national-vision:1.0 -f "$HERE/Containerfile.national" "$HERE"
    podman save -o "$OUT/national-vision-1.0.tar" national-vision:1.0
  elif command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    docker build -t national-vision:1.0 -f "$HERE/Containerfile.national" "$HERE"
    docker save -o "$OUT/national-vision-1.0.tar" national-vision:1.0
  else
    echo "[提示] podman/docker 守护进程未启动或未安装，已跳过镜像导出；在 EPC1502 或已启动容器引擎的机器上可直接用 01_国赛视觉运行包/Containerfile.national 构建。"
  fi
fi

find "$OUT" -name '._*' -delete 2>/dev/null || true
echo
echo "== 国赛封装完成 =="
find "$OUT" -maxdepth 3 | sed "s|$HERE/||" | sort
