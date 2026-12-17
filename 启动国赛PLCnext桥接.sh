#!/usr/bin/env bash
# 启动国赛 PLCnext 视觉桥接器（默认走 eHMI REST，可选 opcua / mock）
# 用法：./启动国赛PLCnext桥接.sh [rest|opcua|mock] [PLC_IP]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKEND="${1:-rest}"
PLC_IP="${2:-192.168.3.99}"
cd "$HERE"
exec python3 -u plcnext_bridge.py --backend "$BACKEND" --plc-ip "$PLC_IP" --slot-map "$HERE/national_slot_map.json"
