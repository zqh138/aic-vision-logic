# AI 交接文档 —— VirtualNext 视觉逻辑算法应用赛

> 交接时间：2026-10-17 18:30 左右
> 交接对象：接手的下一个 AI（以及需要了解现状的人）
> 工作目录：`/Volumes/系统/VirtualNextPlatform/竞赛开发`
> 目标：在 2026-10-20 前完成可运行的视觉+控制闭环、真实平台录像与提交材料（用户给出的时间约束）

---

## 0. 先看这一段：最终状态（2026-10-17 晚，第二任 AI 收尾）

> 本文档 §1~§6 是第一任 AI 的研究记录（方法仍然有效，可照做）；
> **§7 当时的待办已全部关闭**，结论见下。

**已完成并实测**

- **视觉换了实现（v2）**：不再是规则法。相机图先按标定仿射**归一化回平台纹理坐标系**
  （scale=2.8636，残差 0.19 px），再用 6 层小 CNN 分 12 形态→4 类。训练数据来自
  `vnp_defects.py`——平台 `FailureImageGenerator` 的逐行 Python 移植，与真机同分布。
  权重 1 MB（`model/defect_cnn.npz`），**推理只用 numpy**，容器依赖不变。
- **验证全部通过**：真机相机图 73/73（v1 为 69/73）、平台落盘纹理 59/59、
  平台同源合成相机图 480/480、纹理域 12000/12000、最小置信度差 ≥0.95。
  复现：`python3 tools/eval_real.py`、`tools/eval_synth.py`。
- **分配/同步修复**：库位分配按轮维护（每轮 12 形态各一次 = 平台不放回抽取），
  已出现形态降权、满列按"最可疑者让位"止损；**同一件物料重复触发返回原库位**
  （幂等，不再"换下一个空位"——真机实测过那会连环错放 10→11→12→1..4）。
  控制侧"复位"和进程启动都会向视觉发 `Camera:Reset=True` 两侧同步清轮；
  放满 12 件后控制侧拒绝在满轮状态再启动。视觉侧只在"无存活连接"时的新连接清轮，
  重连/孤儿连接绝不清轮。
- **真机多轮 12/12**：VM 上连续跑过多轮完整 12 件，全部正确列、平台判绿
  （当时经控制程序界面"启动"按钮启动）；
  整轮约 80~106 s（速度档 5），远低于 180 s 限。本地假平台 e2e 52.6 s 12/12。
- **控制程序**（C# WPF）arm64+x64 均编译通过（0 error），已部署 `C:\VNP\control\`。
- **遗留风险已关闭**：`angle_obtuse` 误判（CNN 后 73/73）、满列连锁错放（止损+幂等）、
  TCP 粘包卡死（分帧+心跳+超时）、案例 2 旧结果复用（清 feedback）。

**仍待人工完成（非代码问题）**

1. 正式**授权/录像**：竞赛任务完成视频、选手参赛视频（见 §7.4/§10 的纪律：
   真机录、无剪切、不伪造）。
2. EPC1502 上构建容器镜像并 `podman save`（Containerfile 已就绪、Mac 上验证过）。
3. `提交清单.md` 的命名占位（学校/团队编号/队长）替换成真实信息后跑
   `package_submission.sh`。

**关键文件（新增）**：`vnp_defects.py`（平台生成器移植）、`train_cnn.py`（训练+导出）、
`model/defect_cnn.npz`（权重）、`tools/eval_real.py`、`tools/eval_synth.py`、
`tools/test_round.py`（库位决策场景）、`legacy/`（v1 规则法全套存档对照）。

---

## 1. 赛题与目标（为什么做这些）

- 四类缺陷：**孔洞 / 污渍 / 划痕 / 破损**。
- 12 个库位：4 列 × 3 行，列优先编号 `1,2,3 / 4,5,6 / 7,8,9 / 10,11,12`。
- **每一列对应一个缺陷类别**，放置正确平台自动判绿；错列/堆叠不得分。
- 流程：平台生成物料 → 相机拍照 → 视觉识别 → 回库位号 1..12 → 控制程序搬运放置。
- 评分关注：识别准确率、放置准确率、节拍（3 分钟内正确放 6–8 个得 10 分）、视频完整性、Docker 部署（EPC1502，15 分）等。

**类型与列的真实映射（已从平台程序集 `examCheck` 证实）**

| 列（collider tag） | 接受的物料 type | 视觉类别 |
|---|---|---|
| 1 | 1,2,3 | 孔洞 |
| 2 | 4,5,6 | 污渍 |
| 3 | 7,8,9 | 划痕 |
| 4 | 10,11,12 | 破损 |

平台缺陷生成顺序（`FailureImageGenerator`，类型 1..12）：

```
hollow_triangle, hollow_ellipse, hollow_square,
solid_triangle, solid_ellipse, solid_square,
curve_s, curve_l, curve_hook,
angle_obtuse, angle_right, angle_acute
```

> 这张顺序表是**真实标签的来源**：每次生成物料，平台会把纹理落盘为
> `Virtual Next Platform_Data/FailureImages/defect_<类型名>_<时间戳>_512x512.png`。
> 相机图与纹理按时间/顺序配对，就能得到真实的“带标签真机数据”。这是本项目最重要的调试抓手。

---

## 2. 系统架构与协议（调之前先看）

三个进程，全部本机 TCP：

```
控制程序 (C# WPF)
  ├─ 客户端 → 平台机器服务   127.0.0.1:50005   （JSON，PascalCase）
  └─ 客户端 → 视觉服务       127.0.0.1:50050   （Camera:Trigger=True）
平台 (Unity)
  ├─ 机器服务 0.0.0.0:50005
  └─ 相机服务 0.0.0.0:5001
视觉服务 (Python)
  ├─ 服务端 0.0.0.0:50050   （收 PLC 触发，回 Camera:Result=值）
  └─ 客户端 → 平台相机 127.0.0.1:5001（发 Camera:Start=True，收 4 字节大端长度+图片）
```

- **平台 PLC 服务是单客户端**：新连接会把旧连接顶掉。控制程序运行时**不要**再用别的客户端连 50005 做调试，控制程序的 `TcpClientBase` 有 stale socket 问题，被顶掉后可能一直写死连接、卡在等待反馈。要调平台就先停控制。
- 位置单位：`PositionSetting` 是 **0.01 world unit = 1 mm**。X 0–300，Y 0–300（平台内部是负方向），Z 实际 **0–200**。
- 运动律：`smoothTime = |target-cur| / maxSpeed`，再用 `Vector3.SmoothDamp`（临界阻尼），**不是匀速**。`SpeedSetting` 1–5 = 100–500 mm/s。
- 关键坐标（已验证）：
  - 等待位 `[0, 240, 48]`
  - 抓取位 `[266, 283, 48]`，抓取上方 `[266, 240, 48]`
  - 12 库位：X = 19/84/149/214，Y = 30/150/270，Z = 184
- 吸盘 `SuctionEnable` 是**边沿触发**；上料 `MaterialFeed` 是**电平触发**（为 true 时每收一条报文都会生成，必须发完复位）。
- 判分：`examCheck.OnTriggerEnter`，按物料 tag 与库位 collider tag 匹配，自动变绿/红；堆叠/错列不得分。

---

## 3. 环境与访问（敏感，交接后请改密码）

### 3.1 Mac

- 工程根：`/Volumes/系统/VirtualNextPlatform`
- 竞赛开发：`/Volumes/系统/VirtualNextPlatform/竞赛开发`
- 官方安装包/文档：根目录 `VirtualNextPlatform V1.0.3 Setup.exe`、`VirtualNext Smart开发平台使用说明.pdf`
- 平台解包/反编译临时目录（可能已失效）：`/tmp/vnp/decomp`、`/tmp/vnp/extracted`（Assembly-CSharp 反编译）

### 3.2 Windows VM

| 项 | 值 |
|---|---|
| 主机 | `10.211.55.3`（Parallels 共享网络） |
| 用户 | `zhengran` |
| 密码 | `12345678`（**敏感；交接后建议改强密码，或配公钥后关密码登录**） |
| 系统 | Windows 11 **专业版 ARM64**（`DESKTOP-C1NK1TI`） |
| .NET | Desktop Runtime **8.0.32（arm64）**；**没有 x64 运行时** |
| Python | `C:\Users\zhengran\AppData\Local\Programs\Python\Python311\python.exe`（x64，走模拟） |
| 平台 | `C:\Program Files\VirtualNextPlatform\`（V1.0.3，已激活） |
| 控制 | `C:\VNP\control\`（arm64 版） |
| 视觉 | `C:\VNP\vision\`（`vision_service.py`、`classifier.py`、`model\`、`received_images\`、`vision.log`） |
| 纹理/模板 | `C:\VNP\templates\`、`C:\VNP\angles\` |
| 另一份平台 | `Y:\needpj\Virtual Next Platform.exe`（映射盘上的副本，别用它；用 `C:\Program Files` 的安装版） |

**SSH**

```bash
ssh zhengran@10.211.55.3
```

- 大量并发/快速重连时 sshd 会短暂拒绝（`Permission denied`）。等 15 s，或用 ControlMaster 复用一个连接：

```bash
sshpass -p '12345678' ssh -M -S /tmp/vnp.sock -o ControlPersist=900 -N -f zhengran@10.211.55.3
ssh -S /tmp/vnp.sock zhengran@10.211.55.3 'whoami'
scp -o ControlPath=/tmp/vnp.sock ...
```

**官方运行步骤（正式跑法，只点平台画面按钮，控制程序窗口不碰）**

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

**日志/状态**

- 平台实时日志：`C:\Users\zhengran\AppData\LocalLow\Phoenix Contact\Virtual Next Platform\Player.log`（Unity，UTF-8）
- 视觉日志：`C:\VNP\vision\vision.log`（GBK/UTF-8 混写；`Get-Content -Encoding Default` 或记事本打开）
- 平台缺陷纹理（真实标签）：`C:\Program Files\VirtualNextPlatform\Virtual Next Platform_Data\FailureImages\`
- 视觉抓图：`C:\VNP\vision\received_images\`

---

## 4. 研究方法（这部分最重要，别丢）

### 4.1 逆向：从安装包到协议

1. **安装包解包**：Inno Setup 6.4.2；magic `zlb` + 原始 LZMA2 solid chunk + CRC 分帧的 LZMA1 头；文件记录 87 字节。最终解出 `Virtual Next Platform_Data/Managed/Assembly-CSharp.dll`。
2. **反编译**：Unity Mono 后端，`ilspycmd -p Assembly-CSharp.dll` 可直接出 C#；关键类：
   - `TCPServer2PLC` / `TCPServer2Vision` / `TCPServer2Cam`（端口、单客户端、JSON）
   - `MoverX/Y/Z`（`Move`、`setpara(maxSpeed)`、`smoothTime`、SmoothDamp、量程）
   - `Machine` / `Servo` / `DigitalIO`（报文结构、缺字段归零、NRE）
   - `examCheck`（列↔type 判分）
   - `FailureImageGenerator`（12 种形状、落盘文件名）
   - `model_generator`（上料、`canGen`、类型池 1..12 不重复）
3. **场景**：`port`/`ipaddress` 是 `[SerializeField]`，场景值覆盖代码默认。所以手册/代码里的 50002 不等于运行时端口——**先实测 scan**。运行时是 50005 / 5001。
4. **实验**：用 TCP 客户端直接发 JSON/PING，验证端口、字段、到位回包、超限夹紧。

### 4.2 离线仿真：不要只靠真机试错

- `defect_render.py`：**生成数据集和假平台共用同一个渲染器**。早期两边各画各的，离线指标虚高，后来统一。
- `gen_dataset.py` / `evaluate.py`：合成数据集、混淆矩阵、每类 P/R/F1、每形态准确率、失败样本图。
- `mock_platform.py`：按平台真实运动律（SmoothDamp）模拟 50005/5001/50050，支持 `--motion smoothdamp|linear`、`--feed-sequence`、`--balanced`、`--random-feed`。
- `e2e_test.py`：假平台 + 视觉 + 控制参考实现，12 件全链路；有端口占用守卫（exit 2）。
- 这些离线结果用于快速迭代算法；**最终必须用真机纹理/相机图验证**。

### 4.3 真机闭环：把平台自己的纹理当标签

这是本项目的核心方法：

1. 平台每次生成物料都会把缺陷纹理写盘，文件名含**真实类型**。
2. 视觉服务把每次触发的相机图存在 `received_images`。
3. 按时间/生成顺序配对：一个物料的流程是“生成纹理 → 相机触发（约 10 s 后）→ 视觉结果”。相机图时间附近**最近的一张纹理**就是它的真值。
4. 有了“相机图 + 真实类型”，就可以：
   - 统计真实准确率/混淆矩阵；
   - 看某一种类型到底错在哪（特征值）；
   - 做**定点补测**（见 4.4/4.5）。
5. 平台日志（Player.log）同时给出 `已生成物料种类：N`（注意 N 是**第几个**，不是类型）、`吸附物体`、`释放物体成功`、`检测到物体` 等，用于确认动作链。

### 4.4 定点补测：不要反复整轮盲跑

1. 发现问题集中在某类型（例：`angle_obtuse`），先把该类型的**所有纹理**从 `FailureImages` 拷出来。
2. 把纹理合成为“白盘 + 黑标记”的相机替身（脚本 `tools/angle_composite_test.py`），单独跑分类器，看形状本身是否可判。
3. 如果纹理上能判、相机上不能判，问题在**相机退化**（抗锯齿/细描边/透视/阈值），不是形状本身。
4. 用平台纹理做**模板库**（`真实纹理/`，59 张），对真实相机图做归一化模板匹配（`tools/template_iou_test.py`）。这一步对 `angle_obtuse` 的相机变体是有效的（10/10）。
5. 只在定点样本上验证通过后，再回归合成集和整轮。

### 4.5 相机图的 mark 提取与模板匹配（已验证可行）

- 相机图：Otsu 找最大的亮轮廓=白盘；用最小外接圆取盘内区域；盘内 `gray<100` 的像素=缺陷墨迹；去掉面积 <30 的噪点。
- 模板纹理：`gray<128` 即黑像素。
- 两者都裁外接框、等比缩放到 64×64（四周留 4 px）、各膨胀 3×3 后算 IoU。
- 结果：10 个带标签相机样本 **10/10**；正确模板分 0.83–1.00，次优 ≤0.78，区分度很大。
- 集成建议：只在**大图真实相机**（例如原图 max side >1500）时启用模板判据；最佳分 ≥0.45 且比次优高 ≥0.1 时采用模板类别，否则回落到规则分类器。不要把模板匹配强加到合成集上（合成图形与平台纹理不完全同分布）。

### 4.6 调试纪律/踩过的坑

- **合成 ≠ 真机**：平台 `hollow_*` 是**带缺口**的空心轮廓（不是闭合环）；细描边会被黑帽/骨架处理得很“尖”。规则阈值必须用真机纹理校准。
- **一个错点会连锁**：目标列满了以后 `OVERFLOW=anywhere` 会占别的列，后面正确的件只能退让，实际判绿远低于分类准确率。
- **单客户端**：平台 50005 只保留一个客户端。控制运行时再连一个客户端查状态会把控制顶掉，控制可能卡死；调试前先停控制。
- **版本纪律**：VM 和 Mac 的 `classifier.py` 会不一致；部署前比对文件大小/哈希。VM 18:17 版 22,626 B，Mac 最新 23,623 B。
- **SSH 限流**：连续快速 ssh/scp 会短暂 `Permission denied`；等 15 s 或复用一个连接。
- **PowerShell 编码**：无 BOM 的 UTF-8 .ps1 会被 PS 5.1 当 GBK；脚本里的中文用 Unicode 转义或写 BOM。
- **映射盘副本**：`Y:` 上那份平台是映射盘里的副本；用 `C:\Program Files` 的安装版。
- **截图**：远程抓屏不可靠，别拿白图当证据。

---

## 5. 已完成的工作与证据

### 5.1 授权/平台

- 授权逻辑已逆向（UserKey=SHA256(设备ID)，License 按日期生成并校验、`timestamp.txt` 防回拨等）。**但没有、也不应该生成/伪造激活码**：这是 Phoenix Contact 的商业授权，且机器绑定。VM 上的平台是用户自己激活/已激活的。
- 平台 V1.0.3 已安装、已激活、可运行；真实端口 50005/5001；`0.0.0.0` 监听。
- 待办：赛题负责人授权/录像许可。联系人：`zhaoxinyi@phoenixcontact.com.cn`；QQ 群 `925652844`（来自之前的核验记录；以用户实际沟通为准）。

### 5.2 运动模型

- 已证实：`SpeedSetting → setpara(maxSpeed)`；`smoothTime=|Δ|/maxSpeed`；`SmoothDamp`；1 world unit=100 mm；档 1–5=100–500 mm/s；Z 实际上限 200。
- 修正过一版错误模型（曾误以为档 2=40%、整体 66 s；实际档 5=500 mm/s，按真实运动律整链约 41 s）。
- 详见 `运动模型_已证实.md`。

### 5.3 视觉

- 规则分类器：圆盘 ROI（Otsu+最小外接圆）、黑帽（亮面暗小结构）、连通域特征（面积/周长/填充率/凸度/孔洞率/笔画宽/弯折残差/骨架转角/曲率半径/跨度比/闭环度/端距比/大弯数/骨架两段弯曲度）。
- 关键规则（当前 Mac 最新版）：
  - 先判边缘缺口 → 破损；
  - 孔洞：拓扑孔洞率 >0.25，或 `enc_ratio>2 且细`，或“带缺口空心”：`hole_ratio>0.05 且 width<4 且 span>30`，或 `end_ratio<0.25 且 width<8 且 big_corners>=3`；
  - 实心块 → 污渍；
  - 极尖角（`bend_radius<1.0 且 skel_turn>120`）→ 破损（优先于多折判据）；
  - 多折划痕：`big_corners>=2 且 bend_ratio>30 且 skel_bend>1.2` → 划痕；
  - 单尖角（曲率半径/转角/细长）→ 破损；否则划痕。
- 性能：`_rescale_to_ref` 把圆盘半径归一到 **225 px**（合成数据基准），再把黑帽裁到圆盘外接框内。真机 4096×3000：**176 s → 2.2 s（VM）/ 0.33 s（Mac）**。
- 合成集：std 650 张 **99.54%**；hard 650 张 **99.69%**（规则再改前的数字；最新规则在 std 上仍 99.54%）。
- 真机：14 张 angle 纹理（白盘合成）**14/14**；10 个带标签相机样本：规则法约 **9/10**（`angle_obtuse` 的相机变体仍错），模板 IoU **10/10**。
- 最后一轮 12 件：**分类 11/12**，实际判绿约 **8/12**（见 §6 连锁）。

### 5.4 控制程序

- 源码：`控制程序工程/VirtualSimulation/`（C# WPF，net8.0-windows）。
- 已完成修改（相对样例）：
  1. `slotUsed[12]` 占用表，防止重复放置；平台重置时同步清空。
  2. 所有等待改 `WaitUntil(cond, timeout, what)`，超时回等待位，不永久卡死。
  3. `MoveToSlot`：先到安全高度/Z，再 XY 联动，最后下降；速度档 5。
  4. `case 3` 处理视觉错误码 -1..-4；非法值不搬运。
  5. `case 8` 释放判据从 `SuctionEnabled`（错）改成 `!SuctionEnabled`。
  6. **`case 2` 清 `MaterialPlacementFeedback=0`**：否则 `case 3` 的 `!=0` 立刻成立，会拿上一件旧结果继续走，同一件反复触发、快速耗尽库位。这是真机发现的关键 bug。
  7. UI `RefreshData` 里 CameraTrigger 连续赋值两次的问题。
- 编译：
  ```bash
  # x64（普通比赛机）
  dotnet build VirtualSimulation.csproj -c Release -r win-x64 --self-contained false -p:EnableWindowsTargeting=true
  # arm64（当前 Parallels VM 必须）
  dotnet build VirtualSimulation.csproj -c Release -r win-arm64 --self-contained false -p:EnableWindowsTargeting=true
  ```
  构建前清掉 macOS 的 `._*`（否则 CSC 报 CS2015 二进制文件）。
- VM 上 arm64 exe 必须和同目录的 dll/deps/runtimeconfig/Newtonsoft/log4net 一起拷贝，不能只拷 exe。
- 控制窗口标题 `PLCsimulator`；正式运行只点平台画面按钮（见 §3.2 官方运行步骤）。

### 5.5 视觉服务/容器

- `vision_service.py`：无界面、50050 服务端、5001 相机客户端、`SlotTable` 按类别分列、`Camera:Reset=True` 清表、`--offline-dir/--once` 离线自测、环境变量配置（PLC/CAM/SLOT_MAP/TIMEOUT/SAVE_DIR/OVERFLOW）。
- `Containerfile`：`python:3.12-slim` + `opencv-python-headless`，`--format docker` 保留 HEALTHCHECK；EPC1502 脱机用 `podman save/load`。
- 提交/交付脚本：`package_submission.sh`（严格按赛题二级目录）、`preflight.py`（零副作用预检）、`record_screen.sh`（macOS 录屏，自动找 Capture screen）、`make_video.py`（cue sheet/演练视频，演练视频**不能**当参赛提交件）。

### 5.6 最后一轮 12 件（18:17，旧分类器）

12 件全部放置（`placed=12`），视觉分类 11/12。唯一错点：

- `angle_obtuse`（18:18:39 纹理）→ 视觉判 **划痕** → 返回 9 号位（划痕列）；
- 划痕列已满（7,8,9），后续真的 `curve_hook` 退让到 **3**（孔洞列）；
- 孔洞列满，真的 `hollow_ellipse` 退让到 **6**（污渍列）；
- 污渍列满，真的 `solid_ellipse` 退让到 **11**（破损列）；
- 最后 `angle_right` → 12（正确）。

结果约 **8/12 判绿**。这个连锁说明：**分类准确率之外，overflow 策略必须改**。

---

## 6. 当前分类器版本与数据（接手先核对）

| 位置 | 大小 | 内容 |
|---|---|---|
| Mac `竞赛开发/classifier.py` | 23,623 B | 最新：`skel_bend`、`extreme_turn=120`、模板匹配**未集成** |
| VM `C:\VNP\vision\classifier.py` | 22,626 B | 18:17 旧版（无 `skel_bend`/`extreme_turn=120`），正在被视觉服务加载 |

- 最新 Mac 版的合成集 std：**99.54%**；angle 纹理白盘：**14/14**；相机 10 样本：**9/10**（h0007 obtuse 仍错）。
- 模板 IoU：**10/10**（含 h0007）；但样本里有些模板就是该件自己的纹理，**留出泛化未验证**。
- 失败样本特征（供接手调）：
  - h0007（相机 obtuse，错）：`w=2.7, bend=3.1, span=20.8, turn=28°, R=7.75, bc=0, end=0.87, skel_bend=20.04`。描边被磨平，规则法看不到“角”。
  - 同纹理白盘合成（对）：`w=4.6, bend=2.2, span=12.3, turn=40°, R=3.33, bc=0`。
- 合成集残余失败（3 张）：`curve_s_019`（边缘凹陷 45.8 px 误报破损）、`angle_obtuse_020/029`（判划痕，弯折比 2.64–2.87）。

---

## 7. 当时的待办 → 关闭记录（v2 已解决）

### 7.1 模板匹配留出泛化 → 已被 v2 取代

模板匹配（10/10 开卷）没有继续走。v2 用平台生成器逐行移植 + 相机几何归一化 +
CNN 同分布训练，留出/真机验证全部通过（73/73 真机、59/59 纹理、480/480 同源合成）。
模板匹配代码保留在 `legacy/tools/` 供对照。

### 7.2 overflow / 拒放策略 → 已实施"best 止损 + 幂等重答"

- 默认 `OVERFLOW=best`：目标列满时找该列里最不像该类的那件，把本件放进"它真正
  的类别列"（那列最终会空一格），一个错点止损在 1~2 件（不再连锁 4 件）。
- 同一件物料重复触发：墨迹指纹与本轮全部历史比对，**原样返回它当初分到的库位**
  ——不新占库位、不换列。真机事故（10→11→12→1..4 连环错放）由"换下一个空位"
  策略引起，已废除此策略，回归测试在 `tools/test_round.py` 场景 4/7。
- 轮次同步：控制侧"复位"与进程启动都会向视觉发 `Camera:Reset=True`；视觉只在
  无存活连接时的新连接清轮；控制侧放满 12 件后拒绝在满轮状态再启动（先复位）。

### 7.3 部署 + 干净 12 件（已完成）

正式跑法见 §3.2「官方运行步骤」：全部经平台画面按钮完成，控制程序窗口不碰。

- 平台"重置"会清空货架但不通知控制程序；控制侧在满轮后再收到平台"开始"时自动清轮
  （清 `slotUsed`、向视觉发 `Camera:Reset=True`），界面"复位"按钮同样同步清轮。
- 速度：任一启动入口（平台"开始"或界面"启动"）都会把三轴速度档置 5（500mm/s）。
- 观察判分：Player.log 的 `释放物体成功` 计数、FailureImages 新纹理、vision.log 的 Result。

### 7.4 录像/提交/授权

- 授权：等 Phoenix Contact / 赛题负责人；**不要伪造激活码**。
- 竞赛任务视频：必须用统一平台/真机录制、无剪切、无人工干预、结果清晰；用 `preflight.py` 预检 → `record_screen.sh 240` → `make_video.py --cues-only` 出 cue sheet；**不能用演练视频/假平台画面**。
- 选手视频：选手手持身份证检录、全程不离席、逐一播报对错（与设备结果一致）。
- 提交包：`package_submission.sh 学校 团队编号 队长`，按赛题二级目录；源码 zip、视频、答辩 PPT、视觉识别图集、提交内容说明。
- EPC1502 Docker：`podman build --format docker -t vision-service:1.0 -f Containerfile .`；现场脱机 `podman save/load`；运行 `--network host` 或 `CAM_HOST=host.containers.internal`。

---

## 8. 关键文件清单

| 文件/目录 | 作用 |
|---|---|
| `classifier.py` | **v2 分类器**：归一化 + numpy CNN（`analyze()` 接口不变） |
| `vnp_defects.py` | 平台 `FailureImageGenerator` 的 Python 移植（同分布数据源） |
| `train_cnn.py` / `model/defect_cnn.npz` | 训练脚本 / 导出权重（1 MB） |
| `vision_service.py` | 50050 视觉服务 + 轮次化库位分配 + 幂等重答 |
| `tools/eval_real.py` / `eval_synth.py` / `test_round.py` / `score_round.py` | 真机/合成回归、库位决策场景、逐件判分核对 |
| `legacy/` | v1 规则法全套存档（`classifier_rules.py`、渲染器、评估、旧服务） |
| `mock_platform.py` / `e2e_test.py` | 假平台（平台同源出图+不放回上料）/12 件全链路 |
| `preflight.py` / `record_screen.sh` / `make_video.py` | 录像工具链 |
| `package_submission.sh` | 提交包目录 |
| `控制程序工程/` | C# WPF 源码（x64/arm64） |
| `真实纹理/` | 59 张平台缺陷纹理（真值） |
| `真实样本/` | 73 张带标签真实相机图 |
| `列类别映射_已证实.md` | 列↔类型证据链 |
| `运动模型_已证实.md` | 运动律/速度/节拍 |
| `视觉评估结论.md` / `提交清单.md` / `现场单页检查表.md` | 评估/提交/现场 |

---

## 9. 常用命令速查

```bash
# SSH
ssh zhengran@10.211.55.3

# 运行方式：平台画面依次点"导入视觉算法"（选 启动视觉服务.bat）/
# "导入控制逻辑"（选 VirtualSimulation.exe）/"开始"，详见 §3.2 官方运行步骤

# 端口检查
ssh ... 'Get-NetTCPConnection -State Listen | ? { $_.LocalPort -in 5001,50005,50050 }'

# 回归与验收（v2）
cd /Volumes/系统/VirtualNextPlatform/竞赛开发
python3 tools/eval_real.py       # 真机相机图回归（应 73/73）
python3 tools/eval_synth.py      # 同源合成·相机图端到端（应 100%）
python3 tools/test_round.py      # 库位决策场景（含重复触发回归）
python3 e2e_test.py              # 假平台全链 12 件（应 12/12 + 时限内）
```

---

## 10. 安全与合规（必须遵守）

- **不要生成/伪造激活码**：授权是 Phoenix Contact 的商业许可、机器绑定；只使用用户从官方获得的授权。授权逻辑的逆向仅用于理解/排障。
- **不要伪造参赛视频**：竞赛任务视频必须来自真实平台/真机、无剪切、无人工干预；不能用假平台/演练视频冒充。选手视频必须真人出镜。
- SSH 密码是弱口令且连接开在本机；交接后请改强密码，或配公钥并关闭密码登录；不要把 22 端口暴露到公网（用 Tailscale/VPN）。
- 平台 PLC 服务无认证；若改成 `0.0.0.0`，同网段任何人都能驱动设备。调试环境可以，生产/公网不行。
- 视觉的 `SLOT_MAP`/类别映射是赛题核心逻辑；不要把它当作“猜”；以 `examCheck` 和平台纹理为准。

---

## 11. 交接检查清单（接手后 10 分钟内做）

- [ ] 读本文件 §0；再读 `视觉评估结论.md`（v2 算法与数字）、`列类别映射_已证实.md`。
- [ ] 跑 `python3 tools/eval_real.py` 与 `python3 e2e_test.py`，确认真机回归与全链通过。
- [ ] SSH 连上 VM，确认 50005/5001/50050 监听，确认 `C:\VNP\vision\` 是本仓库最新版。
- [ ] 需要改识别时：改 `vnp_defects.py`/`train_cnn.py` → 重训导出 npz → 部署
      `classifier.py + model/` → `tools/eval_real.py` 回归 → 跑一轮。
- [ ] 授权/录像/提交（§7.4、§10）。

---

## 附：最终状态快照（2026-10-17 晚）

- 视觉 v2 已部署 VM：`C:\VNP\vision\`（classifier.py + vnp_defects.py +
  vision_service.py + model/defect_cnn.npz，模型版本 20261017_191533）。
- 控制 arm64 已部署 `C:\VNP\control\`（含 ResetRequest 同步清轮、满轮拒绝重启）。
- 真机连续多轮 12/12（最近两轮日志：曲线/角/孔洞/实心全对，整轮约 80~106 s，
  当时经控制程序界面"启动"按钮启动）。
- 视觉服务部署在 VM `C:\VNP\vision\`；正式运行按 §3.2 官方运行步骤由平台"导入视觉算法"拉起。
- 授权：VM 平台已激活（用户侧）；正式授权/录像许可仍待赛题负责人。
- 遗留已知行为：控制与视觉 TCP 断线重连时视觉保留轮次状态（不清轮）；
  若需完全重来，按控制侧"复位"或重启控制进程（两者都会发 Camera:Reset）。
