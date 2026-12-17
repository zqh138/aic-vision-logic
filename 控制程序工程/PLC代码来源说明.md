# PLC 控制代码：逐文件写法与来源

本目录三份代码：

| 目录 | 是什么 |
|---|---|
| `官方原版/VirtualSimulation/` | 竞赛下发的 `控制程序/VirtualPLC_SourceCode.zip` 原样解压（去掉 `.vs/` 缓存和包里自带的 `.git/`，`bin/obj` 不进仓库），源码一字未改，用来对照 |
| `VirtualSimulation/` | 在官方原版上改的控制程序，比赛用的就是它 |
| `IEC61131-3/PickAndPlace.st` | 同一套逻辑的 IEC 61131-3 ST 写法，给真 PLC 用 |

对照命令：`diff -r 官方原版/VirtualSimulation VirtualSimulation`（忽略 CRLF 用 `diff --strip-trailing-cr`）

## 来源标记

| 标记 | 含义 |
|---|---|
| **原版** | 官方样例里就有，没改 |
| **手册** | 依据官方《VirtualNext Smart开发平台使用说明.pdf》 |
| **查证** | 手册没写清的平台行为，查平台程序确认过；只用来决定写法，运行时不调用平台任何私有接口 |
| **实测** | 本地假平台或 Windows 11 ARM64 虚拟机上跑出来的现象 |
| **新增** | 我们自己写的 |

运行时控制程序只用两条官方 TCP 连接：平台 `50005`（Machine JSON）、视觉 `50050`（`Camera:Trigger/Result` 文本）。

---

## 1. 原样保留的文件（9 个）

| 文件 | 写法 | 来源 |
|---|---|---|
| `App.xaml` / `App.xaml.cs` / `AssemblyInfo.cs` | WPF 程序入口 | 原版 |
| `MainWindow.xaml` | 界面：连接灯、当前步序、6 个按钮、各变量显示框 | 原版 |
| `GlobalUtil.cs` | IP/端口常量（视觉 127.0.0.1:50050，平台 127.0.0.1:50005）、`VisionFeedbackError` 错误码 -1..-4 | 原版；错误码与手册 3.2.3 一致 |
| `Base/Resource.cs` | 抽象基类，只有 `ReceiveUpdate` | 原版 |
| `Virtual/Machine.cs` | 报文模型：三个 `Servo` + `DIO`；`ReceiveUpdate` 只拷"平台回的"字段；`MoveTo` 三轴同时下目标位并置 Start；`IsInPosition` 三轴 Arrived 且偏差 < 0.5；`Serialize` 用 System.Text.Json 整对象序列化 | 原版；字段名与手册 4.2.2 一致 |
| `Virtual/Servo.cs` | 单轴字段：SpeedSetting/PositionSetting/Start → SpeedFeedback/PositionFeedback/Moving/Arrived | 原版 |
| `Virtual/DigitalIO.cs` | SuctionEnable/SuctionDisable/MaterialFeed → SuctionEnabled/SuctionDisabled/MaterialInPosition/Start | 原版 |
| `Vision/VisionSystemTcpClient.cs` | 视觉 TCP 客户端，收到数据转给 `VisionSystem` | 原版 |
| `log4net.config` | 日志写到 `log\log.log` | 原版 |

## 2. 改过的文件

### 2.1 `Base/TcpClientBase.cs` —— TCP 客户端基类

| 段 | 写法 | 来源 |
|---|---|---|
| `Connect` / `Disconnect` / `ConnectCallback` / `SendData` | 异步连接，最多重试 30 次；连上后起 `HandleInput` 线程 | 原版 |
| `HandleInput` | 原版每次 `new byte[1000]`、读到就解析、解析抛异常就 `break` 退出接收线程。改为 64KB 缓冲；只有连接断开才退出；解析异常记日志后继续收；退出时置 `Connected=false` | 改（原版）。依据：实测平台两帧状态会粘在一起或被拆开，原版一次解析失败接收线程就退了 |
| 解码 | `AsciiArrayToString` 改 `Encoding.UTF8.GetString` | 改；平台发送端用 UTF-8（查证 `TCPServer2PLC.SendData`） |

### 2.2 `Virtual/MachineTcpClient.cs` —— 平台连接（50005）

| 段 | 写法 | 来源 |
|---|---|---|
| 类结构、`ReceivedEvent` | | 原版 |
| `ParseData` | 原版收到多少就整段交给 JSON 反序列化。改为拼进 `pending` 缓冲，数花括号（跳过字符串里的括号）切出完整 JSON 对象逐个交出；半帧留着等下一次；缓冲超过 1MB 清空 | 改。依据：TCP 是字节流没有消息边界（实测粘包/半包） |

### 2.3 `Virtual/Virtual.cs` —— 平台通信线程

| 段 | 写法 | 来源 |
|---|---|---|
| `Init`、20ms 循环、每 2s 检查重连 | | 原版 |
| 指令发送 | 原版只在指令变化时发。改为变化就发，**另外每 1s 重发当前指令** | 改。依据（查证 `TCPServer2PLC.refresh`）：平台不主动推状态，只在收到一条指令且三轴到位后回一帧；原版丢一帧回包控制程序就永远等不到到位。重发无副作用：目标不变不动作、吸盘只认变化、上料有 `canGen` 保护 |
| `RunHandshake` | 本侧"运行中"握手位，每次发送前写进 `Machine.DIO.Start` | 新增。依据（查证 `Machine.ReceiveUpdate` 平台侧）：平台用指令里的 Start 覆盖自己的 Start，并据此锁住手动示教；原版让回包覆盖本侧 Start，一轮结束后清不掉 |
| `MachineUpdate` + `PlatformStartEdge` | 回包里 Start 从 false 变 true 时置位 | 新增。依据（查证 `Controller.MachineStart`）：平台画面"开始"按钮置 Start 并主动发一帧，这是平台唯一主动发来的事件 |

### 2.4 `Vision/Vision.cs` —— 视觉通信线程（50050）

| 段 | 写法 | 来源 |
|---|---|---|
| 20ms 循环、重连、`CameraTrigger` → 发 `Camera:Trigger=True` 后自清 | | 原版；命令格式见手册 3.2.3 |
| 启动对表 | 进程启动后第一次连上视觉时置 `ResetRequest` | 新增 |
| `ResetRequest` → 发 `Camera:Reset=True` | 让视觉服务清掉本轮库位表 | 新增。这条命令只在我们自己的控制程序和视觉服务之间用，平台看不到；Trigger/Result 主协议不变 |

### 2.5 `Vision/VisionSystem.cs`

| 段 | 写法 | 来源 |
|---|---|---|
| `CameraTrigger` / `MaterialPlacementFeedback` / `Serialize` / `Clone` | | 原版 |
| `ResetRequest` 属性 | | 新增 |
| `ReceiveUpdate` | 原版按 `:` `=` 切分后 `int.Parse`，两条结果粘在一起就抛异常。改为正则取最后一个 `Result=(-?\d+)` | 改（实测粘包） |

### 2.6 `VirtualSimulation.csproj`

加一段让 `log4net.config` 复制到输出目录。原版没复制，日志全丢。

### 2.7 `MainWindow.xaml.cs` —— 主控逻辑

**沿用原版的部分**：字段（`iStep`、各点位数组）、`Init` 里的点位数值（等待位 `[0,240,48]`、抓取上方 `[266,240,48]`、抓取位 `[266,283,48]`、12 个库位坐标）、后台刷新线程结构、`RefreshTcpConnection`、`RefreshData` 的变量显示、`BoolButton_Click` 的 6 个按钮分派、`Reset` 里对机器的清零、`RunCycle` 的 `switch(iStep)` 步序框架和每步的动作含义。

**改的部分**：

| 段 | 原版 | 现在 | 来源 |
|---|---|---|---|
| 构造函数 | 没加载 log4net 配置 | 显式加载 `log4net.config` | 改 |
| `MaxSpeed=5` | 启动时速度设 2 | 设 5 | 手册 2.2.3（速度 1–5）；查证速度档直接给到 `MoverX/Y/Z.setpara`，档 5 = 500mm/s |
| `Refresh` 周期 | 2000ms | 200ms，按"开始"后响应更快 | 改 |
| `RefreshData` | `CameraTrigger.Text` 连写两行，第二行写死 "0" | 显示真实值 | 改 |
| `UiTick` | 原版 `RunCycle` 运行时一直占着刷新线程，界面数值和步序不更新 | 运行中每 250ms 刷一次界面 | 新增；手册 4.2.3 要求"当前步序实时显示" |
| `Start()` | 每次检查 `DIO.Start` 电平，为真就 `isRunning=true` | 只认平台"开始"上升沿；一轮已满时自动 `ClearRound()` 当新一轮 | 改。依据见 §3 |
| `BeginRun` / `ClearRound` | 无 | 启动、清轮两段公共逻辑 | 新增 |
| `Reset()` | 只清机器输出 | 另外清 `slotUsed`/`placedCount`/`iStep` 并通知视觉清轮 | 改 |
| `WaitUntil` | 无，原版条件不满足就一直空转 | 带超时的等待，超时回第 0 步 | 新增 |
| `MoveToSlot` | 原版逐轴串行：X 到位再 Y 再 Z | 先在安全高度 XY 一起走，最后降 Z | 改 |
| `slotUsed[12]` / `placedCount` | 无；原版用局部变量 `i` 计数，停止再启动会归零多跑一轮 | 放成功才记占用；累计 12 件停 | 新增；手册 2.2.2"每个库位有且只有一个正确物料，不应再堆叠" |
| `RunCycle` 入口 | | 已放满 12 件时拒绝界面"启动"，要先复位 | 新增 |
| case 0 回等待位 | 逐轴回位 | `MoveTo(waitingPosition)` + 8s 超时，到位后上料 | 改 |
| case 1 物料到位 | 无超时 | 6s 超时，超时关上料回第 0 步 | 改 |
| case 2 触发拍照 | 只置 Trigger | 先把结果清 0 再置 Trigger | 改。不清的话下一步立刻拿到上一件的结果 |
| case 3 等视觉 | 原版这里直接去抓取位，结果检查放在 case 7 | 20s 超时；错误码 -1..-4 跳过本件；库位已占用跳过本件 | 改；错误码见手册 3.2.3 |
| case 4–7 | 抓取上方 → 抓取位 → 吸 → 抬起 | 同样四步，各加超时 | 原版步序 + 超时 |
| case 8 放置 | 原版判"放完"用的是 `SuctionEnabled` 为真，条件写反了 | 走库位 → 先确认吸盘上有料 → 释放 → 等 `SuctionEnabled` 为假 → 记占用 | 改 |

## 3. 两个控制台上每个按键怎么工作

### 3.1 平台画面（VirtualNext）——比赛时只用这里

| 按键 | 平台内部做什么（查证） | 控制程序能否知道 | 我们怎么处理 |
|---|---|---|---|
| 导入视觉算法 | 弹文件框，`Process.Start` 启动所选程序 | — | 选 `启动视觉服务.bat` |
| 导入控制逻辑 | 同上 | — | 选 `VirtualSimulation.exe` |
| **开始** | `Controller.MachineStart`：置 `DIO.Start=true`，主动发一帧 | **能**，唯一主动事件 | 收包检测上升沿 → 启动；一轮已满就先清轮再启动 |
| **重置** | 清掉所有物料、三轴回原位、生成器重置、判分重置 | **不能**，平台不发任何报文 | 下一次"开始"时判断"一轮已满"自动清轮。运行中按重置无法感知，所以要求不要在运行中按（见 §4） |
| 返回原点 / 位置·速度示教 / +- 点动 | 直接驱动三轴；`PLConruning`（= Start）为真时被锁 | 否 | 运行中 `RunHandshake=true`，平台自动锁住这些按钮 |
| 生成物料 | 调生成器生成一件（台上已有就不生成） | 只能从 `MaterialInPosition` 看到 | 运行中不要用 |
| 抓取 / 放置 | 直接吸附/释放 | 只能从 `SuctionEnabled` 看到 | 运行中不要用；放置前校验吸盘上有料，丢了料不记占用 |
| 拍照 | 不经请求直接往视觉连接推一张图 | 否（推给视觉） | 视觉服务每次取图前先清掉主动推来的数据 |
| 退出 | 关平台 | 连接断开，控制程序自动重连 | — |

### 3.2 控制程序窗口（PLCsimulator）——调试用，比赛时不点

| 按键 | 原版 | 现在 |
|---|---|---|
| 启动 | `isRunning=true`，速度 2 | `BeginRun`：速度 5，置运行握手；一轮已满时拒绝，要先复位 |
| 停止 | `isRunning=false`；但原版 `Start()` 下一周期看到 `DIO.Start` 仍为真又会把它启动起来，平台启动时停止按钮实际无效 | `isRunning=false`，撤运行握手；再按平台"开始"从当前进度继续 |
| 复位 | 停止状态下清机器输出 | 另外清库位表、计数，通知视觉清轮 |
| 上料 | `MaterialFeed=true` | 原版 |
| 使能吸盘 | `SuctionEnable=true` | 原版 |
| 去使能吸盘 | `SuctionEnable=false`（没有用 `SuctionDisable` 字段） | 原版 |

## 4. 不点控制程序窗口时的完整运行方式

```
1. 打开 VirtualNext Smart 平台（Virtual Next Platform.exe）。
2. 平台画面点"导入视觉算法"，选 启动视觉服务.bat。视觉服务连上平台相机（5001）并监听控制程序（50050）。
3. 点"导入控制逻辑"，选 VirtualSimulation.exe（ARM64 电脑选 win-arm64 版，x64 选 win-x64 版）。控制程序自动连平台（50005）和视觉（50050），窗口上两个连接灯变绿。
4. 点平台"开始"。控制程序全自动跑完 12 件，期间不碰任何窗口。
5. 下一轮：平台"重置"（清货架、三轴回原点）→ 再点"开始"。控制程序收到"开始"时发现上一轮已满，会自动清本侧库位表并通知视觉清轮。
注意：
- 运行中不要用平台的手动示教、"生成物料"、"抓取/放置"。"拍照"按了不影响（视觉服务丢弃主动推送的图）。
- 运行中不要按"重置"。要中途重来：关掉控制程序窗口 → 平台"重置" → 重新"导入控制逻辑" → "开始"（新进程启动时自动通知视觉清轮）。
```

一次"开始"之后的信号时序：

```
平台 开始 ──► Start=true 帧 ──► Virtual.MachineUpdate 检出上升沿
                                   │
MainWindow.Start() ◄───────────────┘  （≤200ms）
  ├─ 一轮已满？是 → ClearRound()：清 slotUsed/placedCount，发 Camera:Reset=True
  └─ BeginRun()：速度 5，RunHandshake=true（平台锁手动示教）
RunCycle：0 回等待位/上料 → 1 等到位 → 2 Camera:Trigger=True → 3 等 Camera:Result
          → 4–7 抓取 → 8 放到库位 → 回 0 …… 第 12 件放完
本轮完成：RunHandshake=false（平台解锁手动示教），等下一次"开始"
```

## 5. IEC 61131-3 版对应关系

| ST | C# |
|---|---|
| `T_Machine` / `T_Axis` / `T_DIO` | `Machine` / `Servo` / `DigitalIO`（原版模型） |
| `FB_TcpClient` | `TcpClientBase`；IEC 标准没有 socket，按目标 PLC 的库实现（PLCnext ComSockets 等） |
| `FB_MachineLink` | `MachineTcpClient` 分帧 + `Virtual.Refresh` 1s 重发 + 运行握手 / 开始上升沿 |
| `FB_VisionLink` | `Vision.Refresh` + `VisionSystem.ReceiveUpdate` |
| `FB_StepWait` | `WaitUntil` |
| `FB_MoveToSlot` | `MoveToSlot` |
| `PRG_PickAndPlace` | `Start` / `Reset` / `RunCycle` |
