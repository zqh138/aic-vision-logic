# 视觉逻辑算法应用赛 · 竞赛开发工具包

一套**不依赖平台授权**就能把"视觉识别 + 运动控制"打磨到完赛状态的工具链，
并给出可直接提交的比赛材料。全部结论都有脚本与日志支撑，可现场复现。

## 完赛支持总览（对照评分表）

| 评分项 | 分值 | 本仓库对应产物 | 实测/状态 |
|---|---|---|---|
| 竞赛结果·准确性 | 48 | `vision_service.py`（识别+库位分配）+ `控制程序工程/`（**完整可编译的 C# 工程**） | **真机连续多轮 12/12** |
| 竞赛结果·速度 | 12 | 同上（XY 联动、速度档 5、拍照与移动重叠） | **真机整轮约 80~106 s**（限 180 s） |
| 容器脱机运行 | 15 | `Containerfile` + `requirements-vision.txt` + `model/defect_cnn.npz` | 镜像内 12/12 跑通（依赖仅 OpenCV+numpy） |
| 源代码 | 20 | 全部 `.py` / `.cs`，含设计说明与调参注释 | 已备 |
| 视频 | 20 | `record_screen.sh`（录屏）+ `make_video.py`（播报提词表/演练视频） | 工具已备并实测，**待用官方平台录制** |
| 答辩 | 20 | `答辩材料/视觉逻辑算法应用赛_答辩.pptx`（`make_ppt.py` 可重生成） | 已备（10 页） |
| 视觉成像调节 | 5 | `tune_camera.py` 量化清晰度/曝光/视野/缺陷对比度并给出调节方向 | 工具已备，现场标定 |

一键验收：`python3 e2e_test.py`

## 文件

### 联调与验收
| 文件 | 用途 |
|---|---|
| `mock_platform.py` | 本地"假平台"：模拟平台两个服务端（机器 50005 / 相机 5001），上料用平台同源生成器、12 形态不放回各一次，含吸盘取放与按库位判分 |
| `selftest.py` | 用与 C# 控制程序相同的握手过程验证假平台可用 |
| `e2e_test.py` | **端到端验收**：假平台+视觉服务+控制逻辑跑 12 件，输出全对率与耗时并判定通过/不通过 |
| `vision_service.py` | **比赛交付形态**：无界面视觉识别服务（PLC 服务端 50050 + 相机客户端 5001），含库位占用表与溢出策略 |
| `plc_controller.py` | 运动控制逻辑参考实现（可跑），也是 C# 版 `RunCycle()` 的改写依据 |

### 视觉算法与评估
| 文件 | 用途 |
|---|---|
| `vnp_defects.py` | **平台 `FailureImageGenerator` 的 Python 移植**——与真机同分布的缺陷生成器（12 形态几何逐行对应） |
| `classifier.py` | **v2 分类器**：相机图归一化回纹理坐标系 + 6 层 numpy CNN（12 形态→4 类）；`analyze()` 返回类别/形态概率/置信度 |
| `train_cnn.py` | 训练 + 导出 `model/defect_cnn.npz`（BN 折叠、1 MB、纯 numpy 推理） |
| `model/defect_cnn.npz` | 模型权重（容器内随镜像分发） |
| `tools/eval_real.py` | 真机回归：73 张相机图 + 59 张平台纹理（平台落盘文件作真值） |
| `tools/eval_synth.py` | 同源合成回归：相机图端到端 / 纹理域大样本 / 半分辨率 |
| `tools/test_round.py` | 库位决策场景测试（含"同一件重复触发"的真机事故回归） |
| `tools/score_round.py` | 用平台 FailureImages + 视觉日志逐件核对真机判分 |
| `legacy/` | v1 规则法全套存档（分类器/渲染器/评估脚本/旧服务），对照用 |
| `视觉评估结论.md` | v2 评估结果、算法设计、与 v1 的对比（可直接用于答辩） |
| `tune_camera.py` | 成像质量检查器（清晰度/曝光/视野/缺陷对比度 + 调节建议），支撑"视觉部分调节"5 分 |
| `preflight.py` | **开录前自检**：只读不动机器，逐段验证三条链路 + 识别质量 + 库位映射，并给出失败原因 |
| `现场单页检查表.md` | **现场照着走的单页清单**：自检 → 摆画面 → 录像 → 提词表 → 选手视频 → 打包，附故障排查表 |
| `record_screen.sh` | 屏幕录制助手（Windows/macOS/Linux 通用 ffmpeg 封装），录"竞赛任务完成视频" |
| `make_video.py` | 播报提词表生成器 + 演练视频生成器；提词表与运行数据同源，保证"播报与视频一致" |

### 交付与部署
| 文件 | 用途 |
|---|---|
| `Containerfile` / `Dockerfile` | Podman/Docker 通用镜像（python:3.12-slim + headless OpenCV） |
| `requirements-vision.txt` | 容器依赖（仅 opencv-python-headless + numpy） |
| `控制程序工程/` | **完整可编译的 C# 控制工程**（已把改造合并进 `MainWindow.xaml.cs`，非片段） |
| `控制程序工程/build.sh` | 一键编译（自动清理 macOS 旁路文件、自动启用 Windows 交叉构建） |
| `列类别映射_已证实.md` | 列↔缺陷类别映射的证据链（从平台程序集逆向证实，非假设） |
| `运动模型_已证实.md` | 速度通路/单位/运动律的证据链（SmoothDamp，含对早期估计的修正） |
| `make_ppt.py` | 生成答辩 PPT（`答辩材料/视觉逻辑算法应用赛_答辩.pptx`） |
| `提交清单.md` | 提交物对照表、命名规范、录像脚本、赛前检查表、待确认项 |
| `README.md` | 本文件 |

## 快速开始

```bash
# 1) 端到端验收（不需要平台授权）
python3 e2e_test.py                 # 期望：12/12 全对 + 时限内完成 = 通过

# 2) 视觉回归（真机为主、合成为辅）
python3 tools/eval_real.py          # 真机相机图 73 张 + 平台纹理 59 张
python3 tools/eval_synth.py         # 同源合成·相机图/纹理域/半分辨率
python3 tools/test_round.py         # 库位决策场景（重复触发/满列/清轮）

# 3) 单张图看归一化与 12 形态概率（调参用）
python3 classifier.py 某张图.png --verbose

# 4) 现场成像检查（先拍一张对焦良好的图作基准，之后都按相对比例判断）
python3 tune_camera.py received_images/ --reference received_images/基准图.png

# 5) 手动联调（三个终端）
python3 mock_platform.py                    # 假平台
python3 vision_service.py                   # 视觉服务
python3 plc_controller.py --verbose         # 控制逻辑

# 6) 编译 C# 控制工程（Windows 上产出 exe；macOS/Linux 做编译校验）
cd 控制程序工程 && ./build.sh

# 8) 录像（正式提交件）—— 先自检，按下面"正式运行"步骤把系统跑起来，再开录
python3 preflight.py                # 必须"可以开录"，否则先解决
./record_screen.sh 240 竞赛任务完成视频.mp4
python3 make_video.py --cues-only --from-log received_images/../vision.log --images received_images

# 9) 构建容器（--format docker 可保留 HEALTHCHECK）
podman build --format docker -t vision-service:1.0 -f Containerfile .
podman run --rm -v "$HOME/imgs:/imgs:Z" vision-service:1.0 --offline-dir /imgs --once
```

## 正式运行（官方平台）

只用平台画面按钮，控制程序窗口（PLCsimulator）一个按钮都不用点：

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

录"竞赛任务完成视频"就是这套流程：录屏开始后点一次平台"开始"即可。

## 端口与协议（与平台手册一致）

| 服务 | 端口 | 说明 |
|---|---|---|
| 平台相机 | 5001 | 收 `Camera:Start=True`，回 4 字节大端长度 + 图像 |
| 平台机器 | 50005 | 收发 `Machine` 对象 JSON（三轴 + IO） |
| 视觉识别服务 | 50050 | 收 `Camera:Trigger=True`，回 `Camera:Result={1..12}` |
| 错误码 | — | -1 图像不完整 / -2 超时 / -3 通信错误 / -4 连接拒绝 |

三个程序的默认端口正好对上：先起 `mock_platform.py`，再起 `vision_service.py` 与
控制程序，无需改配置即可互通。

## 关键结论

- **视觉（v2）**：先把相机图归一化回平台纹理坐标系（标定仿射，残差 0.19 px），
  再用与真机同分布数据训练的 6 层 numpy CNN 分类。真机相机图 **73/73**、平台纹理
  **59/59**、同源合成 **480/480**、纹理域 **12000/12000**；单张 Mac 约 12 ms、
  VM（x64 模拟）约 0.2~0.4 s；最小置信度差 ≥0.95。详见 `视觉评估结论.md`。
- **整链（真机）**：连续多轮 **12/12 全对**，整轮约 **80~106 s**（速度档 5，限 180 s）。
  假平台 e2e 52.6 s。运动模型按平台真实算法（`smoothTime=距离/速度` +
  `Vector3.SmoothDamp`）逐步积分；速度通路与单位均已从平台程序集证实。
- **鲁棒**：同一件物料重复触发返回原库位（幂等，不吃库位）；满列止损（错点影响 ≤2 件）；
  控制/视觉经 `Camera:Reset` 显式同步清轮；断线重连保留轮次状态；视觉/相机连接
  自动重连重试；所有等待带超时。

## 尚需人工完成 / 现场确认

1. **录两段视频**（竞赛任务完成视频、选手参赛视频）——见 `提交清单.md` 的录像脚本。
2. ~~确认四列与四类缺陷的对应关系~~ —— **已从平台程序集证实**为 `孔洞,污渍,划痕,破损`，
   证据链见 `列类别映射_已证实.md`；仅当真机四列物理排列不同才需改 `SLOT_MAP`。
3. ~~确认真机"缺角"形态~~ —— 平台生成器里没有边缘缺角，`破损` 就是角形折线
   （angle_obtuse/right/acute），`examCheck` 判分已证实。真机若有新形态，用
   `tools/eval_real.py` 重标再微调。
4. **平台授权**：走赛题负责人渠道申请（本工具链开发全程不需要授权，仅最终联调与录像需要）。
