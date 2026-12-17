using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace VirtualSimulation
{
    /// <summary>
    /// Interaction logic for MainWindow.xaml
    /// </summary>
    public partial class MainWindow : Window
    {
        #region Fields

        private Thread refreshThread;
        private bool isRefreshThreadStopped = true;

        private Virtual Virtual;
        private Vision Vision;

        private int iStep;
        private string iStepText;
        private float[] currentPosition;
        private float[] waitingPosition;
        private float[] gripPositionAbove;
        private float[] gripPosition;
        private float[][] placementPositions;

        private bool isRunning = false;
        private bool startSignal = false;
        private bool stopSignal = false;
        private bool resetSignal = false;

        // ---- 赛题适配新增（详见文件末尾"改造说明"）----

        /// <summary>放置高度（Z），与 placementPositions 中的 Z 一致</summary>
        private const float SlotZ = 184f;

        /// <summary>
        /// 速度档上限（平台允许 1-5）。已从平台程序集证实：SpeedSetting 经
        /// TCPServer2PLC.Deal -> MoverX/Y/Z.setpara(maxSpeed) 直接驱动运动速度，
        /// 且 1 世界单位 = 100mm，故档位 1-5 对应 100/200/300/400/500 mm/s。
        /// 样例程序用 2（=200mm/s），改用 5（=500mm/s）即为 2.5 倍提速。
        /// 详见 运动模型_已证实.md。
        /// </summary>
        private const int MaxSpeed = 5;

        /// <summary>到位判定容差（mm），与 Machine.IsInPosition 内部一致</summary>
        private const float PosEps = 0.5f;

        /// <summary>
        /// 库位占用表：赛题规定"每个库位有且只有一个正确物料，已放对后再堆叠不得分"，
        /// 因此必须记录已放置过的库位，绝不允许对同一库位二次放置。
        /// 索引 0..11 对应库位 1..12。
        /// </summary>
        private readonly bool[] slotUsed = new bool[12];

        /// <summary>本轮已成功放置的件数（满 12 件即停，复位清零）</summary>
        private int placedCount = 0;

        /// <summary>"本轮已完成"提示只记一次日志</summary>
        private bool roundDoneNotified = false;
        #endregion

        public MainWindow()
        {
            // 样例从未加载 log4net.config，GlobalUtil.Logger 的所有日志都被丢弃。
            // 这里显式加载；日志写到 exe 同目录 log\log.log（相对路径按程序目录解析）。
            log4net.Config.XmlConfigurator.Configure(
                log4net.LogManager.GetRepository(System.Reflection.Assembly.GetEntryAssembly()!),
                new System.IO.FileInfo(System.IO.Path.Combine(AppContext.BaseDirectory, "log4net.config")));
            GlobalUtil.Logger.Info("控制程序启动");

            InitializeComponent();

            Init();
        }

        private void Init()
        {
            Virtual = new Virtual();
            Vision = new Vision();
            Virtual.Init();
            Vision.Init();

            currentPosition = [0, 240, 48];
            waitingPosition = [0, 240, 48];
            gripPositionAbove = [266, 240, 48];
            gripPosition = [266, 283, 48];

            placementPositions =
            [
                [19, 30, 184],
                [19, 150, 184],
                [19, 270, 184],
                [84, 30, 184],
                [84, 150, 184],
                [84, 270, 184],
                [149, 30, 184],
                [149, 150, 184],
                [149, 270, 184],
                [214, 30, 184],
                [214, 150, 184],
                [214, 270, 184],
                [214, 270, 48]
            ];

            iStep = 0;
            iStepText = "";

            isRefreshThreadStopped = false;
            refreshThread = new Thread(Refresh) { IsBackground = true };
            refreshThread.Priority = ThreadPriority.Normal;
            refreshThread.Start();
        }

        private void Refresh()
        {
            while (!isRefreshThreadStopped)
            {
                RefreshTcpConnection();

                RefreshData();

                RunCycle();

                Thread.Sleep(200);
            }
        }

        private void RefreshTcpConnection()
        {
            if (Virtual.MachineTcpClient != null)
            {
                Dispatcher.Invoke(() => VirtualConnection.Fill = Virtual.MachineTcpClient.Connected ? Brushes.Green : Brushes.Red);
            }
            if (Vision.VisionSystemTcpClient != null)
            {
                Dispatcher.Invoke(() => VisionConnection.Fill = Vision.VisionSystemTcpClient.Connected ? Brushes.Green : Brushes.Red);
            }
        }

        private void RefreshData()
        {
            // 原样例程序这里连着写了两行：先把真实值写进去，紧接着又用 "0" 覆盖掉，
            // 结果界面上永远显示 0，调试时看不到触发状态。改为显示真实值。
            Dispatcher.Invoke(() => CameraTrigger.Text = Vision.VisionSystem.CameraTrigger ? "1" : "0");

            Dispatcher.Invoke(() => XSpeedSetting.Text = Virtual.Machine.ServoX.SpeedSetting.ToString());
            Dispatcher.Invoke(() => YSpeedSetting.Text = Virtual.Machine.ServoY.SpeedSetting.ToString());
            Dispatcher.Invoke(() => ZSpeedSetting.Text = Virtual.Machine.ServoZ.SpeedSetting.ToString());
            Dispatcher.Invoke(() => XPositionSetting.Text = Virtual.Machine.ServoX.PositionSetting.ToString());
            Dispatcher.Invoke(() => YPositionSetting.Text = Virtual.Machine.ServoY.PositionSetting.ToString());
            Dispatcher.Invoke(() => ZPositionSetting.Text = Virtual.Machine.ServoZ.PositionSetting.ToString());
            Dispatcher.Invoke(() => MaterialInPosition.Fill = Virtual.Machine.DIO.MaterialInPosition ? Brushes.Green : Brushes.Red);
            Dispatcher.Invoke(() => XArrived.Fill = Virtual.Machine.ServoX.Arrived ? Brushes.Green : Brushes.Red);
            Dispatcher.Invoke(() => YArrived.Fill = Virtual.Machine.ServoY.Arrived ? Brushes.Green : Brushes.Red);
            Dispatcher.Invoke(() => ZArrived.Fill = Virtual.Machine.ServoZ.Arrived ? Brushes.Green : Brushes.Red);
            Dispatcher.Invoke(() => XSpeedFeedback.Text = Virtual.Machine.ServoX.SpeedFeedback.ToString());
            Dispatcher.Invoke(() => YSpeedFeedback.Text = Virtual.Machine.ServoY.SpeedFeedback.ToString());
            Dispatcher.Invoke(() => ZSpeedFeedback.Text = Virtual.Machine.ServoZ.SpeedFeedback.ToString());
            Dispatcher.Invoke(() => XPositionFeedback.Text = Virtual.Machine.ServoX.PositionFeedback.ToString());
            Dispatcher.Invoke(() => YPositionFeedback.Text = Virtual.Machine.ServoY.PositionFeedback.ToString());
            Dispatcher.Invoke(() => ZPositionFeedback.Text = Virtual.Machine.ServoZ.PositionFeedback.ToString());
        }

        private void BoolButton_Click(object sender, RoutedEventArgs e)
        {
            var button = (Button)sender;
            var tag = button.Tag.ToString();
            switch (tag)
            {
                case "Start":
                    // 满轮仍由 RunCycle 入口守卫拒绝，界面启动必须先复位
                    BeginRun("界面启动");
                    break;
                case "Stop":
                    isRunning = false;
                    Virtual.RunHandshake = false;
                    Virtual.PlatformStartEdge = false;
                    break;
                case "Reset":
                    if (!isRunning)
                    {
                        Reset();
                    }
                    break;
                case "MaterialFeed":
                    Virtual.Machine.DIO.MaterialFeed = true;
                    break;
                case "SuctionEnable":
                    Virtual.Machine.DIO.SuctionEnable = true;
                    break;
                case "SuctionDisable":
                    Virtual.Machine.DIO.SuctionEnable = false;
                    break;
            }
        }

        /// <summary>
        /// 平台"开始"按钮是电平信号（DIO.Start 为 true 期间平台锁手动示教），
        /// 这里只认 Virtual.MachineUpdate 捕获到的上升沿，按一下只启动一次。
        /// </summary>
        private void Start()
        {
            if (!Virtual.PlatformStartEdge) return;
            Virtual.PlatformStartEdge = false;
            if (isRunning) return;
            if (placedCount >= slotUsed.Length)   // 平台"重置"不通知控制程序，重置后再按"开始"就当新一轮
            {
                ClearRound();
                GlobalUtil.Logger.Info("平台开始：上一轮已放满，按新一轮处理");
            }
            BeginRun("平台开始");
        }

        private void BeginRun(string from)
        {
            isRunning = true;
            Virtual.RunHandshake = true;
            // 速度取上限档位（样例程序设的是 2）。已从平台程序集证实该通路有效：
            // SpeedSetting -> MoverX/Y/Z.setpara(maxSpeed)，档 2=200mm/s、档 5=500mm/s。
            Virtual.Machine.ServoX.SpeedSetting = MaxSpeed;
            Virtual.Machine.ServoY.SpeedSetting = MaxSpeed;
            Virtual.Machine.ServoZ.SpeedSetting = MaxSpeed;
            GlobalUtil.Logger.Info($"{from}，速度档 {MaxSpeed}");
        }

        /// <summary>
        /// 平台"重置"会清空货架但不会通知控制程序，占用表必须同步清空，
        /// 否则下一轮会误判"库位已占用"而跳过物料。同时经 ResetRequest
        /// 通知视觉服务同步清轮（视觉侧也维护占用表/指纹历史）。
        /// </summary>
        private void ClearRound()
        {
            for (int k = 0; k < slotUsed.Length; k++) slotUsed[k] = false;
            placedCount = 0;
            roundDoneNotified = false;
            iStep = 0;
            Vision.VisionSystem.ResetRequest = true;
            GlobalUtil.Logger.Info("已清轮：库位占用表已清空");
        }

        private void Reset()
        {
            Vision.VisionSystem.CameraTrigger = false;
            Vision.VisionSystem.MaterialPlacementFeedback = 0;
            ClearRound();

            Virtual.Machine.DIO.MaterialFeed = false;
            Virtual.Machine.DIO.SuctionEnable = false;
            Virtual.Machine.DIO.SuctionDisable = true;
            Virtual.Machine.ServoX.Start = false;
            Virtual.Machine.ServoX.SpeedSetting = 0;
            Virtual.Machine.ServoX.PositionSetting = waitingPosition[0];
            Virtual.Machine.ServoY.Start = false;
            Virtual.Machine.ServoY.SpeedSetting = 0;
            Virtual.Machine.ServoY.PositionSetting = waitingPosition[1];
            Virtual.Machine.ServoZ.Start = false;
            Virtual.Machine.ServoZ.SpeedSetting = 0;
            Virtual.Machine.ServoZ.PositionSetting = waitingPosition[2];

            GlobalUtil.Logger.Info("已复位");
        }

        /// <summary>运行中界面刷新节流（250ms），长等待里也能看到连接灯/步序实时更新</summary>
        private readonly System.Diagnostics.Stopwatch uiTimer = System.Diagnostics.Stopwatch.StartNew();
        private void UiTick()
        {
            if (uiTimer.ElapsedMilliseconds < 250) return;
            uiTimer.Restart();
            RefreshTcpConnection();
            RefreshData();
            Dispatcher.Invoke(() => currentStep.Text = iStepText);
        }

        /// <summary>
        /// 带超时的状态等待。样例程序是 while 死等，一旦条件不成立（例如视觉程序未返回）
        /// 就会永久卡在某个步序，整线停摆。
        /// </summary>
        private bool WaitUntil(Func<bool> cond, int timeoutMs, string what)
        {
            var sw = System.Diagnostics.Stopwatch.StartNew();
            while (sw.ElapsedMilliseconds < timeoutMs)
            {
                if (!isRunning) return false;
                if (cond()) return true;
                UiTick();
                Thread.Sleep(50);
            }
            GlobalUtil.Logger.Error($"超时等待：{what}（{timeoutMs}ms）");
            iStepText = $"{iStep}. 超时：{what}";
            return false;
        }

        /// <summary>X/Y 平面联动先行、最后单独降 Z —— 比样例的逐轴串行快得多</summary>
        private bool MoveToSlot(float[] target, int timeoutMs)
        {
            float[] above = [target[0], target[1], gripPositionAbove[2]];
            Virtual.Machine.MoveTo(above);
            if (!WaitUntil(() => Virtual.Machine.IsInPosition(above), timeoutMs, "到库位上方")) return false;
            Virtual.Machine.MoveTo(target);
            return WaitUntil(() => Virtual.Machine.IsInPosition(target), timeoutMs, "下降到库位");
        }

        /// <summary>
        /// 主循环（改造版）。相较样例程序的三处关键修改见文件末尾"改造说明"。
        /// 库位分配由视觉侧完成（视觉返回 1..12 库位号），控制侧只负责按号搬运 + 防重复放置。
        /// </summary>
        private void RunCycle()
        {
            Start();
            // 一轮 12 件放完后，货架已满、slotUsed 全为 true。此时若再被启动（平台"开始"按钮
            // 仍为按下状态、或误点了"启动"），样例会无限循环"上料 -> 视觉 -> 库位已占用 -> 跳过"。
            // 必须先"复位"（并重置平台场景）才能开始下一轮。
            if (isRunning && placedCount >= slotUsed.Length)
            {
                isRunning = false;
                Virtual.RunHandshake = false;
                Virtual.PlatformStartEdge = false;
                if (!roundDoneNotified)
                {
                    GlobalUtil.Logger.Info("本轮 12 件已放完：请先复位（并重置平台）再开始下一轮");
                    Dispatcher.Invoke(() => currentStep.Text = "本轮 12 件已完成，复位后再启动");
                    roundDoneNotified = true;
                }
                return;
            }
            while (isRunning)
            {
                int visionResult = 0;
                while (isRunning)
                {
                    UiTick();
                    Thread.Sleep(50);
                    switch (iStep)
                    {
                        case 0: // 回等待位
                            // 用累计放置数而不是本次循环的局部计数 i：中途"停止"再"启动"时 i 会归零，
                            // 样例会因此多跑一整轮。
                            if (placedCount >= slotUsed.Length)
                            {
                                isRunning = false;
                                Virtual.RunHandshake = false;
                                Virtual.PlatformStartEdge = false;
                                GlobalUtil.Logger.Info($"本轮完成：共放置 {placedCount} 件");
                            }
                            iStepText = $"{iStep}. 回等待位";
                            Virtual.Machine.MoveTo(waitingPosition);
                            if (WaitUntil(() => Virtual.Machine.IsInPosition(waitingPosition), 8000, "回等待位")
                                && isRunning)
                            {
                                Virtual.Machine.DIO.MaterialFeed = true;
                                iStep = iStep + 1;
                            }
                            break;

                        case 1: // 产品到位（带超时，超时则回等待位重来，不卡死）
                            iStepText = $"{iStep}. 等待产品到位";
                            if (WaitUntil(() => Virtual.Machine.DIO.MaterialInPosition, 6000, "产品到位"))
                            {
                                Virtual.Machine.DIO.MaterialFeed = false;
                                iStep = iStep + 1;
                            }
                            else
                            {
                                Virtual.Machine.DIO.MaterialFeed = false;
                                iStep = 0;
                            }
                            break;

                        case 2: // 触发相机处理
                            // 必须先清掉上一件的结果：否则 case 3 的等待条件 !=0 立刻成立，
                            // 会拿着上一件的库位号继续走，同一件反复触发并把视觉库位快速耗尽。
                            Vision.VisionSystem.MaterialPlacementFeedback = 0;
                            Vision.VisionSystem.CameraTrigger = true;
                            visionResult = 0;
                            iStepText = $"{iStep}. 触发相机处理";
                            iStep = iStep + 1;
                            break;

                        case 3: // 等待视觉结果（带超时 + 错误码处理 + 防重复放置）
                            iStepText = $"{iStep}. 等待视觉结果";
                            if (WaitUntil(() => Vision.VisionSystem.MaterialPlacementFeedback != 0, 20000, "视觉结果"))
                            {
                                visionResult = Vision.VisionSystem.MaterialPlacementFeedback;
                                GlobalUtil.Logger.Info($"视觉返回 {visionResult}");

                                // 错误码为负：记录原因并放弃本件（回等待位），绝不用非法值去搬运
                                if (visionResult < 1 || visionResult > 12)
                                {
                                    string err = visionResult switch
                                    {
                                        -1 => "图像不完整/识别不确定",
                                        -2 => "取图超时",
                                        -3 => "通信错误",
                                        -4 => "连接被拒绝",
                                        _ => $"未知错误码 {visionResult}"
                                    };
                                    GlobalUtil.Logger.Error($"视觉返回错误码 {visionResult}（{err}），本件跳过");
                                    iStepText = $"{iStep}. 视觉错误：{err}";
                                    Dispatcher.Invoke(() => MaterialPlacementFeedback.Text = err);
                                    iStep = 0;
                                    break;
                                }

                                // 防重复放置：该库位已用过则跳过本件（保护已得分的库位不被堆叠）
                                if (slotUsed[visionResult - 1])
                                {
                                    GlobalUtil.Logger.Error(
                                        $"库位 {visionResult} 已占用，拒绝重复放置，本件跳过");
                                    iStepText = $"{iStep}. 库位 {visionResult} 已占用，跳过";
                                    iStep = 0;
                                    break;
                                }

                                Dispatcher.Invoke(() =>
                                    MaterialPlacementFeedback.Text = visionResult.ToString());
                                iStep = iStep + 1;
                            }
                            else
                            {
                                iStep = 0;
                            }
                            break;

                        case 4: // 去抓取位上方
                            iStepText = $"{iStep}. 去抓取位上方";
                            Virtual.Machine.MoveTo(gripPositionAbove);
                            if (WaitUntil(() => Virtual.Machine.IsInPosition(gripPositionAbove), 8000, "到抓取位上方"))
                                iStep = iStep + 1;
                            break;

                        case 5: // 去抓取位
                            iStepText = $"{iStep}. 去抓取位";
                            Virtual.Machine.MoveTo(gripPosition);
                            if (WaitUntil(() => Virtual.Machine.IsInPosition(gripPosition), 6000, "到抓取位"))
                                iStep = iStep + 1;
                            break;

                        case 6: // 抓取
                            Virtual.Machine.DIO.SuctionEnable = true;
                            iStepText = $"{iStep}. 抓取产品";
                            if (WaitUntil(() => Virtual.Machine.DIO.SuctionEnabled, 5000, "吸盘吸住"))
                                iStep = iStep + 1;
                            break;

                        case 7: // 回抓取位上方
                            iStepText = $"{iStep}. 回抓取位上方";
                            Virtual.Machine.MoveTo(gripPositionAbove);
                            if (WaitUntil(() => Virtual.Machine.IsInPosition(gripPositionAbove), 6000, "抬起"))
                                iStep = iStep + 1;
                            break;

                        case 8: // 去目标库位并放置
                            {
                                int slot = visionResult;
                                iStepText = $"{iStep}. 去 {slot} 号库位放置产品";
                                if (MoveToSlot(placementPositions[slot - 1], 10000))
                                {
                                    if (!Virtual.Machine.DIO.SuctionEnabled)
                                    {
                                        GlobalUtil.Logger.Info("到库位时吸盘上没有物料（中途被平台重置/放置），不记占用");
                                        iStep = 0;
                                        break;
                                    }
                                    // 释放 -> 平台判分（物料变绿/红）
                                    Virtual.Machine.DIO.SuctionEnable = false;
                                    if (WaitUntil(() => !Virtual.Machine.DIO.SuctionEnabled, 4000, "吸盘释放"))
                                    {
                                        slotUsed[slot - 1] = true;   // 标记占用，防止二次放置
                                        placedCount++;
                                        GlobalUtil.Logger.Info($"第 {placedCount} 件已放入 {slot} 号库位");
                                        iStepText = $"{iStep}. 已放入 {slot} 号库位（第 {placedCount} 件）";
                                        Thread.Sleep(200);
                                        iStep = 0;
                                    }
                                }
                                else
                                {
                                    iStep = 0;   // 移动超时：回等待位重来
                                }
                            }
                            break;

                        default:
                            iStep = 0;
                            break;
                    }
                }

                Dispatcher.Invoke(() => currentStep.Text = iStepText);
                GlobalUtil.Logger.Info(iStepText);
            }
        }
    }

// ============================================================================
// 改造说明（相对平台样例程序，答辩可直接引用）
//
// 1) 库位占用表 slotUsed
//    问题：样例程序把视觉返回值直接当坐标用，若视觉重复给出同一库位（或一轮内重复触发），
//          会把第二件堆到已放对的物料上 —— 赛题明确"堆叠不得分"，白丢 4 分且占用库位。
//    修法：视觉侧维护"类别 -> 列内下一个空位"的分配表（见 vision_service.py）；
//          控制侧再用 slotUsed 校验一次，形成双重防护。放置成功才标记；
//          平台"重置"时在 Reset() 里同步清空，避免下一轮误判"已占用"。
//
// 2) 所有等待都带超时（WaitUntil）
//    问题：样例 case 3 等待视觉反馈没有超时，视觉不返回时永久卡在该步序；
//          case 8 的完成判据写成了 SuctionEnabled（释放后应为 false），语义反了。
//    修法：统一 WaitUntil(cond, timeoutMs, 描述)，超时记日志并回等待位重来；
//          视觉错误码(-1..-4)单独处理并给出中文原因，绝不用非法值去搬运。
//
// 3) 运动策略 MoveToSlot：先抬到安全高度 -> XY 平面联动 -> 最后降 Z
//    问题：样例逐轴串行（先 X 再 Y 再 Z），每轴都要等到位，节拍被拉长。
//    修法：三轴同时下发目标位置，由平台按各自速度并行运动。
//
// 4) 轮次同步（VM 实测事故修复）
//    问题：放满 12 件后若再次启动（平台"开始"仍按下/误点启动），样例会无限循环
//          "上料->视觉->库位已占用->跳过"；且控制侧复位只清本侧 slotUsed，
//          视觉侧的占用表仍是旧的，两侧错位后同一件被连环错放。
//    修法：a) placedCount 满 12 即停，RunCycle 入口处拒绝在满轮状态再启动，
//          必须先"复位"；b) "复位"经 VisionSystem.ResetRequest 向视觉服务发
//          Camera:Reset=True，两侧状态同时清零。
//
// 5) 速度取上限档位 MaxSpeed=5
//    样例在 Start() 里设的是 2。已从平台程序集证实该通路有效：
//    SpeedSetting -> TCPServer2PLC.Deal -> MoverX/Y/Z.setpara(maxSpeed)，
//    且 1 世界单位=100mm，故档 2=200mm/s、档 5=500mm/s，即 2.5 倍提速空间。
//    （平台运动律是 smoothTime=距离/速度 + Vector3.SmoothDamp，非匀速；
//      据此模型整链 12 件约 41s，赛题限时 180s。）
//
// 6) 界面显示修复
//    RefreshData() 里原先把 CameraTrigger.Text 连续赋值两次，第二行用 "0" 覆盖了真实值。
//
// 7) 全自动运行（官方手册流程，只点平台画面按钮）
//    启动握手改边沿触发：平台"开始"经回包 DIO.Start 上升沿 -> PlatformStartEdge -> Start()，
//    本侧运行状态经 RunHandshake 每帧带给平台，不再被回包覆盖；平台"重置"不通知本侧，
//    故满轮后再按"开始"自动清轮开新一轮；case 8 释放前校验吸盘上确有物料；
//    运行中经 UiTick 实时刷新界面，不再等到一轮结束才更新。
//
// 实测（对应 Python 参考实现 plc_controller.py 在假平台上的整链验证）：
//    12 件全部放对；按平台真实运动律建模约 41 s，按匀速简化模型约 66 s，
//    两者都在赛题 180 s 限时内（详见 运动模型_已证实.md）。
//
// 库位 ↔ 缺陷类别映射（已从平台程序集证实，见 列类别映射_已证实.md）：
//    第 1 列(库位 1,2,3)   = 孔洞   第 2 列(库位 4,5,6)   = 污渍
//    第 3 列(库位 7,8,9)   = 划痕   第 4 列(库位 10,11,12)= 破损
//    该映射由视觉侧使用（SLOT_MAP），控制侧只接收库位号，无需感知类别。
// ============================================================================
}
