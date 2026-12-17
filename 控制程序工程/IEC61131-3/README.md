# IEC 61131-3 版控制程序（PickAndPlace.st）

`VirtualSimulation`（C# WPF）控制逻辑的 IEC 61131-3 结构化文本版，
面向真 PLC 部署（PLCnext / TwinCAT / Codesys）。状态机、库位表、
轮次管理、超时策略与 C# 版等价；通信底层收敛为**一个 socket 接口块**。

## 结构（383 行）

| 段 | 内容 |
|---|---|
| `T_*` STRUCT | 报文映像：`T_Machine`（:50005）、`T_Vision`（:50050）、`T_Axis`/`T_DIO`/`T_Position` |
| `FB_StepWait` | 等待计时（TON 反相输入：条件未到计时、到即复位） |
| `FB_TcpClient` | **唯一适配点**：原始字节流收发引脚，内部按运行时填 socket |
| `F_Block/F_Num/F_Bool` | JSON 字段抽取小函数 |
| `FB_MachineLink` | :50005：指令序列化 + 变化即发/1s 心跳重发 + 花括号分帧解析，VAR_IN_OUT 直写 `M` 反馈段 |
| `FB_VisionLink` | :50050：`Trigger`/`ResetRequest` 上升沿发令，`Result=` 行解析 |
| `FB_MoveToSlot` | 抬 Z→XY 联动→降 Z（iPhase 0/1/2） |
| `F_Move`/`F_Arrived` | 三轴下发 / 到位判定（Arrived 且偏差<0.5） |
| `PRG_PickAndPlace` | 主程序：保活 → 启停/复位 → `CASE iStep` 0..8 |

## 与 C# 版的对应

- `WaitUntil` → `FB_StepWait`；`RunCycle` while → `CASE iStep`（逐 case 同名注释）
- `slotUsed`/`placedCount`/满轮拒启/复位两侧同步 → 同名变量同语义
- `TcpClientBase`+`MachineTcpClient`+`Virtual.Refresh` → `FB_TcpClient`+`FB_MachineLink`
- `VisionSystem`+`Vision.Refresh` → `T_Vision`+`FB_VisionLink`

## 移植

1. 只需实现 `FB_TcpClient`（PLCnext ComSockets / TwinCAT TF6310 / Codesys SysSock），
   引脚语义已写进块头注释；其余代码不改。
2. `PRG_PickAndPlace` 挂 20ms 周期任务（对齐原刷新节拍）。
3. 点位/超时/速度档在 `VAR_GLOBAL CONSTANT` 段集中可改。
4. 视觉侧无需改动，`Camera:Trigger/Result/Reset` 协议原样对接。
