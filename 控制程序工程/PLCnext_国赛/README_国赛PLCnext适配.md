# 国赛 PLCnext 控制程序适配说明（基于 `J24001 -QX-VC1000-V6.0.pcwex`）

## 1. 基础工程与目标控制器

- 基础工程：`J24001 -QX-VC1000-V6.0.pcwex`（PLCnext Engineer 2026.0 / `9.0.373.0`）
- 目标控制器：`VPLCNEXT CONTROL 1000 (ARM64)`（`epc-1502-lan1-1`，IP `192.168.3.99`）
- 生成工程：[J24001 -QX-VC1000-V6.0_国赛适配.pcwex](file:///Users/zhengran/Documents/01-比赛/plc比赛/vnp-vision-logic-main/控制程序工程/PLCnext_国赛/J24001%20-QX-VC1000-V6.0_国赛适配.pcwex)
- 完整明文 ST / VAR 源码备份在同级 `src/` 目录，可随时对照或在 PLCnext Engineer 中粘贴查看。

> 保留项：`AXIS_Control`（Estun ED3LPN PROFINET 111 报文轴控、轴间防干涉软限位、寻零 `ZERO.st`、CSV 示教表读写）、`GRDS` 初始化序列、`P_Alarm` 及所有 eHMI 页面绑定均**原封保留**。

---

## 2. 针对国赛的关键改动（对照《国赛大赛情况说明 20261116.pdf》）

### 2.1 `MainChain.pou/CHAIN.st`（一步到位对接国赛“一一对应放置”）
1. **步 1（信号复位）**：每次启动/重拍前显式清零 `Camera.Data := 0`、`Camera.Prog := 0`、`Camera.Done := FALSE`，防止读到上一件残留值。
2. **步 3 / 步 7（拍照与重试保护）**：同步拉高 `Rsc_xExecute` 与 `Camera.Start`；`8s` 超时重拍增加 `nCamRetry` 计数上限（默认 `3` 次），超时后进入 `FaultCode := 41`（步 40 报警），避免无限重拍死循环。
3. **步 8（库位分配，支持两种国赛工作模式）**：
   - **模式 A：`xDirectSlotMode = TRUE`（默认，推荐）**
     - 由视觉服务（`plcnext_bridge.py` + `national_slot_map.json`）识别单缺陷或 2/3/4 种组合缺陷后，直接查赛题 12 库位表并把目标库位号 `1..12` 写入 `Camera.Data`（同时把 4-bit 缺陷组合掩码 `1..15` 写入 `Camera.Prog` 供 eHMI 显示）。
     - PLC 校验 `1 <= Pos <= 12` 且 `MatState[Pos] = 0` 后直接搬运放置；若该位已占则防重放保护（`FaultCode := 45`）。
   - **模式 B：`xDirectSlotMode = FALSE`（PLC 侧查表）**
     - 视觉只向 `Camera.Data` 写入 4-bit 缺陷组合掩码 `1..15`，由 PLC 在 `SlotDefectMap[1..12]` 中按赛题表查找匹配的空库位并搬运。

### 2.2 `MainChain.pou/MAIN.st`（仓库清零与视觉清轮同步）
- 当操作员点击 HMI 一键清空（`ClearStore`）或长按复位 2.5s（`TON1.Q`）清空 `MatState[1..12]` 时，同步置位 `Camera.Reset := TRUE` 并由 `TON_CamReset` 维持 `0.6s` 脉冲，通知 `plcnext_bridge.py` 清空视觉侧本轮占用表。

### 2.3 `imageClassify.pou/Code.st`（国赛多标签缺陷 eHMI 标签解码）
- 替换掉原有的 `"red triangle"`..`"blue circle"` 颜色形状旧表；
- 支持 4-bit 掩码 `1..15`（优先读取 `Camera.Prog`，若未单独写 `Prog` 则读 `xClsIndex`）并实时输出国赛中文标签到 `chnlabel`：
  - `1=缺失`、`2=破损`、`4=划痕`、`8=脏污`
  - 组合如 `3=缺失+破损`、`6=破损+划痕`、`12=划痕+脏污`、`15=缺失+破损+划痕+脏污`、`100=识别失败`。

### 2.4 `GlobalVariables.var` 与 `DataList.dl`（OPC UA 变量可见性）
- 已将 `Rsc_xExecute`、`Camera`、`FULL`、`tSTEP` 标记为 `OPC`（`IsOpc=True`）。
- 在 PLCnext Engineer 打开工程后，建议确认 **Controller → OPC UA → GDS Ports to provide** 设为 `Marked`（或 `All`），即可通过 `plcnext_bridge.py --backend opcua`（或 `--backend rest` 配合 eHMI REST）直连读写。

---

## 3. 现场上机操作清单

1. 用 **PLCnext Engineer 2026.0** 打开 `J24001 -QX-VC1000-V6.0_国赛适配.pcwex`，按比赛当天发放的赛题库位表修改 [national_slot_map.json](file:///Users/zhengran/Documents/01-比赛/plc比赛/vnp-vision-logic-main/national_slot_map.json)（若走模式 B 则在 Watch Window / `CHAIN.st` 修改 `SlotDefectMap[1..12]`）。
2. Rebuild 并 Write & Start Project 到 `VPLCNEXT CONTROL 1000`（`192.168.3.99`）。
3. 启动视觉桥接器：
   ```bash
   python3 plcnext_bridge.py --backend opcua --plc-ip 192.168.3.99 --slot-map national_slot_map.json
   ```
   （若走 PLCnext eHMI REST 接口则将 `--backend opcua` 改为 `--backend rest`）。
