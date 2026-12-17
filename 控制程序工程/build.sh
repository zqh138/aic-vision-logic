#!/usr/bin/env bash
# build.sh —— 编译控制程序工程（VirtualSimulation, C# / .NET 8 WPF）
#
# 在 Windows 上（推荐，比赛现场用）：
#     dotnet build VirtualSimulation/VirtualSimulation.csproj -c Release
#     或直接用 Visual Studio 2022 打开 VirtualSimulation.sln 生成
#
# 在 macOS/Linux 上做"编译校验"（无法运行 WPF，但能验证源码可编译）：
#     ./build.sh
#     依赖 .NET 8 SDK：curl -sSL https://dot.net/v1/dotnet-install.sh | bash -s -- --channel 8.0
#
# 注意：macOS 会在外置/共享卷上生成 AppleDouble 旁路文件（._*），
# MSBuild 会把它们当成源码读入并报 MC3000 / CS2015。本脚本会先清理。
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE/VirtualSimulation"

# 1) 清理 macOS 旁路文件（Windows 上不存在，可忽略）
find "$HERE" -name '._*' -delete 2>/dev/null || true
find "$HERE" -name '.DS_Store' -delete 2>/dev/null || true

# 2) 定位 dotnet
if command -v dotnet >/dev/null 2>&1; then
  DOTNET=dotnet
elif [ -x "$HOME/.dotnet/dotnet" ]; then
  DOTNET="$HOME/.dotnet/dotnet"
else
  echo "未找到 dotnet SDK。安装：curl -sSL https://dot.net/v1/dotnet-install.sh | bash -s -- --channel 8.0" >&2
  exit 1
fi

export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1

# 3) 编译。非 Windows 平台需要 EnableWindowsTargeting 才能构建 net8.0-windows/WPF
EXTRA=""
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) EXTRA="" ;;                      # Windows：原生构建
  *)                     EXTRA="-p:EnableWindowsTargeting=true" ;;
esac

echo "== 编译控制程序工程（${DOTNET}）=="
"$DOTNET" build VirtualSimulation/VirtualSimulation.csproj -c Release $EXTRA -v minimal

echo
echo "== 编译产物 =="
ls -1 VirtualSimulation/bin/Release/net8.0-windows/ 2>/dev/null | grep -v '^\._' || true
echo
echo "提示：Windows 上会同时产出 VirtualSimulation.exe，可直接双击运行；"
echo "      macOS/Linux 上只能做编译校验（WPF 无法在非 Windows 运行）。"
