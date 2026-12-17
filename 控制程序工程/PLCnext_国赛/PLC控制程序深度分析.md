# PLCnext 控制程序深度分析与国赛适配报告

> 分析对象：原始工程 `J24001 -QX-VC1000-V6.0.pcwex` 与国赛适配工程 `J24001 -QX-VC1000-V6.0_国赛适配.pcwex`

---

## 1. 工程与硬件架构概览

| 项目 | 配置值 | 来源节点 |
| :--- | :--- | :--- |
| 开发环境 | PLCnext Engineer `9.0.373.0` (`ProductVersion: 2026.0`) | `_properties/Additional.xml` |
| 控制器平台 | `VPLCNEXT CONTROL 1000 (ARM64) Rev. >= 00/2025.6.0` | `c04c1e6f-132d-4bd4-b2da-5ee0a90f03dd.ds` |
| 站点名称 / IP / DNS | `epc-1502-lan1-1` / `192.168.3.99` / `vc` | `c04c1e6f-132d-4bd4-b2da-5ee0a90f03dd.ds` |
| 伺服驱动器 (PROFINET) | 3× Estun `ED3LPN` (`Standard Telegram 111, PZD-12/12`) | 硬件配置树 |
| 远程 I/O (PROFINET) | Phoenix `IL PN BK-PAC`（`1× IB_IL_24_DO_8_HD-ECO`、`2× IB_IL_24_DI_8_HD-ECO`） | 硬件配置树 |
| OPC UA / HMI REST (原工程) | `GdsPortsToProvide = None`，`hmirest = False`，`IsOpc = False` | `.ds` & `DataList.dl` |

### 任务调度 (`EsmConfiguration.esmc`)

控制器运行在单核任务域 `ESM1`（基准周期 `500 us`）下，挂载两个周期任务：

| 任务名 | 周期 | 优先级 | 绑定 POU 实例 | 职责说明 |
| :--- | :--- | :--- | :--- | :--- |
| `TASK1` | `20 ms` | `0` | `AXIS_Control1`、`MainChain1`、`P_Alarm1` | 3 轴伺服运动控制、主状态机流转、故障/报警汇集 |
| `TASK2` | `150 ms` | `0` | `imageClassify` | 视觉指令触发、检测结果解码与货架库位仲裁 |

---

## 2. 运动控制与物理坐标系分析

### 2.1 轴定义与单位换算

三轴驱动器均通过 `IFB_Sims_Tele111_PN_V2023_01`（西门子 Telegram 111 PZD-12/12 PROFINET 驱动接口，MDI 定位模式）接入：

- **位置换算**（`AXIS_Control/Code1.st`）：
  `Distance[Num] := TO_REAL(stStateAxis[Num].diActualPosition) * 10.0 / 1000.0;`
  即 `1 LU = 0.01 mm`（`100 LU = 1 mm`）。
- **定位速度**（`SERVO_Move_Absolute.pou`）：
  默认 `E_Velocity = 20000 LU/s`（等价 `200 mm/s`），默认速度百分比 `E_VelocityPer = 100`。
- **驱动握手与超时保护**：
  `IFB_Sims_Tele111_PN_V2023_01` 内置 `bStartPending` 与 `5 s` 控制权请求超时 `TON_CtrlReqTimeout`。

### 2.2 货架物理坐标矩阵 (`GlobalVariables.var` -> `ServoPos`)

原工程 `ServoPos : arrAxisPos` 定义了取料位 `[0]` 与 12 个立库货架位 `[1..12]` 的三轴目标位置（单位 `LU`）：

- **取料基准位 `[0]`**：`X = -21000`, `Y = 2500`（外部伸出位）, `Z = -18200`
- **待机/回中参考位**：`X = ServoPos[1][4] = -2000`, `Z = ServoPos[3][2] = -6500`
- **货架坐标系布局（4 列 × 3 层，列主序，X 列间距 `6600 LU = 66 mm`，Y 入库统一为 `-11420`）**：

| 槽位 | X (`LU`) | Y (`LU`) | Z (`LU`) | 行列位置 |
| :---: | :---: | :---: | :---: | :--- |
| 1 | `4600` | `-11420` | `5600` | 第 1 列（左）/ 顶层 |
| 2 | `4600` | `-11420` | `-6500` | 第 1 列（左）/ 中层 |
| 3 | `4600` | `-11420` | `-18500` | 第 1 列（左）/ 底层 |
| 4 | `-2000` | `-11420` | `5600` | 第 2 列 / 顶层 |
| 5 | `-2000` | `-11420` | `-6500` | 第 2 列 / 中层 |
| 6 | `-2000` | `-11420` | `-18500` | 第 2 列 / 底层 |
| 7 | `-8600` | `-11420` | `5600` | 第 3 列 / 顶层 |
| 8 | `-8600` | `-11420` | `-6500` | 第 3 列 / 中层 |
| 9 | `-8600` | `-11420` | `-18500` | 第 3 列 / 底层 |
| 10 | `-15200` | `-11420` | `5600` | 第 4 列（右）/ 顶层 |
| 11 | `-15200` | `-11420` | `-6500` | 第 4 列（右）/ 中层 |
| 12 | `-15200` | `-11420` | `-18500` | 第 4 列（右）/ 底层 |

---

## 3. 主控与视觉握手状态机 (`MainChain` & `imageClassify`)

### 3.1 `MainChain` 核心流程 (`CHAIN.st`)

1. **视觉触发与防抖 (`Step 1` -> `Step 7`)**：
   `Step 1` 置位 `Camera.Trigger`，经 `Photo_Delay`（`1.2 s`）在 `Step 2` 等待 `E_Detection`（有物信号）；收到 `Camera.Done` 后读取 `Camera.Data` 并进入 `Step 8`；若 `T1`（`8 s`）超时未果则置 `Camera.Reset` 并回退重试。
2. **库位仲裁 (`Step 8`)**：
   根据 `Camera.Data`（原工程为 `1..4` 四大类形状/颜色编码）在固定列区间（`1..3` / `4..6` / `7..9` / `10..12`）中检索 `MatState[k] = FALSE` 的空位，计算 `StorePos`；若目标位全满则置 `FULL := TRUE`。
3. **取料与入库运动 (`Step 11..12`、`Step 20..21`)**：
   先联动 X/Z 到取料位（`Step 11..12`）配合 Y 轴抓放，再联动 X/Z 到目标槽位 `StorePos`（`Step 20..21`）完成入库，并在 `Step 100` 完成单循环后跳回 `Step 1`。

### 3.2 `imageClassify` 视觉解码 (`imageClassify.pou/Code.st`)

在 `TASK2`（`150 ms`）中监听 `Camera.Trigger` 与 `Rsc_xExecute`：当上位机/视觉节点完成推理并通过接口变量回写结果字符串并置位 `Rsc_xExecute` 后，将识别类别映射为 `Camera.Data`（整型编码）并置位 `Camera.Done := TRUE`。

---

## 4. 原工程识别出的关键缺陷与架构差异

对照《国赛大赛情况说明 20261116.pdf》及真实产线运行机制，原工程存在 **6 处关键问题与适配缺口**：

1. **分类体系不兼容（原 9 类单标签 vs 国赛 4 缺陷多标签组合）**
   `imageClassify.pou/Code.st` 仅支持省赛 `"red triangle"` .. `"blue circle"` 共 9 类单标签字符串（`Camera.Data = 1..9`）；国赛要求识别 **缺失 / 破损 / 划痕 / 脏污** 4 种缺陷及其任意 1~4 种并发组合（4 位掩码 `1..15`，15 种有效组合），且按赛题指定槽位映射。
2. **硬编码 4 列选位无法支持“12 槽位一一对应放置” (`CHAIN.st` Step 8)**
   原 `Step 8` 仅按 `1..4` 分 4 组每组 3 槽位搜索；国赛要求 12 个缺陷类型/组合与 12 个货架槽位严格 **一一对应放置**（槽位 1..12 可按赛题配置文件自由重映射）。
3. **运动指令发射竞态风险 (`CHAIN.st` Step 11 & Step 20 vs `SERVO_Move_Absolute.pou`)**
   `SERVO_Move_Absolute` 内部在 `stStatus.xAxisMoving OR NOT stStatus.xReady` 时会直接拒绝指令（置 `Done := FALSE; xMoveRejected := TRUE; RETURN`）。而原 `CHAIN.st` 在 `Step 11` 和 `Step 20` 仅单周期调用一次 `SERVO_Move_AbsX` 与 `SERVO_Move_AbsZ` 后即无条件执行 `EA_Chain.Step := EA_Chain.Step + 1`，随后的 `Step 12` / `Step 21` 仅轮询 `SERVO_INPOS(...) AND SERVO_Move_AbsX.Done` 而不再调用 FB。一旦任一轴刚结束上一步仍处于瞬态忙/未就绪状态，指令会被静默拒绝，导致 `Step 12/21` 卡死直到 `60 s` 超时报错（`FaultCode := 40`）。
4. **满库与循环控制缺口 (`Step 2`、`Step 100`、`MAIN.st`)**
   - `Step 2` 即使在 `FULL = TRUE` 时仍会响应 `E_Detection`；
   - `Step 100` 结束后无条件跳回 `Step 1`，缺少对 `FULL` 的拦截；
   - `Step 7` 超时后无限次跳转 `Step 1` 重试，无重试上限/告警；
   - `MAIN.st` 中 `ClearStore`/`TON1.Q` 仅清空 `MatState`，未同步复位 `Camera.Reset` 与清零 `Camera.Data`，且 `Step 1` 启动拍照前未清零旧 `Camera.Data`/`Camera.Prog`/`Camera.Done`，存在跨周期脏读风险（叠加 `TASK1` `20 ms` 与 `TASK2` `150 ms` 的异步差，更需清零保护）。
5. **安全互锁默认关闭且 `xReleaseAxisEnable` 阈值自锁 (`AXIS_Control/Code1.st`)**
   `xSafetyEnable`、`xSoftLimitEnable`、`xReleaseAxisEnable` 默认均为 `FALSE`。若直接打开 `xReleaseAxisEnable`，其逻辑 `ReleaseAxis[3].All := stStateAxis[2].diActualPosition >= 6300` 会因取料 Y 位 `2500` 与货架 Y 位 `-11420` 均小于 `6300` 而反向锁死 X/Z 轴。实际启用前须按物理零点重新标定安全阈值。
6. **外部视觉通信端口未开放 (`c04c1e6f-...ds` & `DataList.dl`)**
   原工程 OPC UA GDS 导出策略为 `GdsPortsToProvide.None`，`hmirest = False`，所有变量 `IsOpc = False`，外部 Python 视觉/OPC UA 客户端无法直接读写 `Camera`、`Rsc_xExecute` 等关键交互变量。

---

## 5. 国赛适配改造清单 (`adapt_pcwex.py` 已实施)

通过自动化改造脚本 `控制程序工程/PLCnext_国赛/adapt_pcwex.py` 对 `J24001 -QX-VC1000-V6.0.pcwex` 生成 `J24001 -QX-VC1000-V6.0_国赛适配.pcwex`，核心改动如下：

1. **重写 `imageClassify.pou/Code.st`**：
   全面支持国赛 4 位缺陷掩码编码 `1..15`、缺陷组合中文/英文标识（`缺失/破损/划痕/脏污` 及 `mask_XX`）与直传整数码解析，将结果写入 `Camera.Data` 并同步 `Camera.Prog`/`Camera.Done`。
2. **改造 `MainChain.pou/CHAIN.st` 槽位与防错状态机**：
   - `Step 1`：清零旧的 `Camera.Data`、`Camera.Prog` 与 `Camera.Done`，消除 `TASK1(20ms)`/`TASK2(150ms)` 异步残影；
   - `Step 2`：增加 `IF FULL THEN` 检查（并保持 `Step 100` 满库保护），防止满库状态下继续触发取料；
   - `Step 8`：支持 **1..12 号槽位一一对应放置**（槽位 `1..12` 直接按映射码定位并检查 `MatState[StorePos]` 占用状态，兼容组合缺陷多槽位映射）；
   - `Step 11` & `Step 20`：改为 `IF SERVO_Move_AbsX.Done AND SERVO_Move_AbsZ.Done THEN` 才推进状态步，彻底消除 `SERVO_Move_Absolute` 瞬态拒绝导致的 `60 s` 卡死竞态。
3. **开放 OPC UA GDS 变量访问权限**：
   在 `DataList.dl` 与 `Variables.var` 中为 `Rsc_xExecute`、`Camera`、`FULL`、`tSTEP`、`MatState`（如配置映射需要）开启 `{ OPC }` / `IsOpc = True` 标记。

> **现场导入提示**：在 PLCnext Engineer 中打开 `J24001 -QX-VC1000-V6.0_国赛适配.pcwex` 后，请于控制器节点 `OPC UA -> Visibility of variables` 确认选择 `Marked`（或 `All`），重新编译并下装至目标控制器（实机或仿真 `192.168.3.99`）。若需开启 `xReleaseAxisEnable`，务必先将 `AXIS_Control/Code1.st` 中 `6300` 校准为当前 Y 轴安全退回位置阈值。
