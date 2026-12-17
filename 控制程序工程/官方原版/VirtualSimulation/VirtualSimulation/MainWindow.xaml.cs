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
        #endregion

        public MainWindow()
        {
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

                Thread.Sleep(2000);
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
            Dispatcher.Invoke(() => CameraTrigger.Text = Vision.VisionSystem.CameraTrigger.ToString());
            Dispatcher.Invoke(() => CameraTrigger.Text = "0");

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
                    isRunning = true;
                    Virtual.Machine.ServoX.SpeedSetting = 2;
                    Virtual.Machine.ServoY.SpeedSetting = 2;
                    Virtual.Machine.ServoZ.SpeedSetting = 2;
                    break;
                case "Stop":
                    isRunning = false;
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

        private void Start()
        {
            if (Virtual.Machine.DIO.Start)
            {
                isRunning = Virtual.Machine.DIO.Start;
                Virtual.Machine.ServoX.SpeedSetting = 2;
                Virtual.Machine.ServoY.SpeedSetting = 2;
                Virtual.Machine.ServoZ.SpeedSetting = 2;
            }
        }
        private void Reset()
        {
            Vision.VisionSystem.CameraTrigger = false;
            Vision.VisionSystem.MaterialPlacementFeedback = 0;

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
        }

        private void RunCycle()
        {
            Start();
            while (isRunning)
            {
                int i = 0;
                int Vision_result = 0;
                while (isRunning)
                {
                    Thread.Sleep(100);
                    switch (iStep)
                    {
                        case 0:// 回等待位
                            if (i > 11)
                            {
                                isRunning = false;
                                Virtual.Machine.DIO.Start = isRunning;
                            }
                            iStepText = $"{iStep}. 回等待位";
                            currentPosition = [Virtual.Machine.ServoX.PositionFeedback, Virtual.Machine.ServoY.PositionFeedback, Virtual.Machine.ServoZ.PositionFeedback];
                            currentPosition[2] = waitingPosition[2];
                            Virtual.Machine.MoveTo(currentPosition);
                            if (Virtual.Machine.IsInPosition(currentPosition))
                            {
                                currentPosition[1] = waitingPosition[1];
                                Virtual.Machine.MoveTo(currentPosition);
                                if (Virtual.Machine.IsInPosition(currentPosition))
                                {
                                    currentPosition[0] = waitingPosition[0];
                                    Virtual.Machine.MoveTo(currentPosition);
                                    if (Virtual.Machine.IsInPosition(currentPosition) && isRunning)
                                    {
                                        Virtual.Machine.DIO.MaterialFeed = true;
                                        iStep = iStep + 1;
                                    }
                                }
                            }

                            break;

                        case 1://产品到位
                            if (Virtual.Machine.DIO.MaterialFeed && Virtual.Machine.DIO.MaterialInPosition)
                            {
                                Virtual.Machine.DIO.MaterialFeed = false;
                                iStepText = $"{iStep}. 产品到位";
                                iStep = iStep + 1;
                            }
                            break;

                        case 2://触发相机处理
                            Vision.VisionSystem.CameraTrigger = true;
                            iStepText = $"{iStep}. 触发相机处理";
                            //Thread.Sleep(1000);
                            iStep = iStep + 1;
                            break;

                        case 3:// 去抓取位上方

                            if (Vision.VisionSystem.MaterialPlacementFeedback != Vision_result)
                            {
                                Vision_result = Vision.VisionSystem.MaterialPlacementFeedback;
                                Virtual.Machine.MoveTo(gripPositionAbove);
                                iStepText = $"{iStep}. 去抓取位上方";
                            }
                            if (Virtual.Machine.IsInPosition(gripPositionAbove))
                                {
                                    iStep = iStep + 1;
                                }
                            
                            break;

                        case 4:// 去抓取位
                            Virtual.Machine.MoveTo(gripPosition);
                            iStepText = $"{iStep}. 去抓取位";
                            if (Virtual.Machine.IsInPosition(gripPosition))
                            {
                                iStep = iStep + 1;
                            }
                            break;

                        case 5:// 抓取
                            Virtual.Machine.DIO.SuctionEnable = true;
                            iStepText = $"{iStep}. 抓取产品";
                            if (Virtual.Machine.DIO.SuctionEnabled)
                            {
                                iStep = iStep + 1;
                            }
                            break;

                        case 6:// 回抓取位上方
                            Virtual.Machine.MoveTo(gripPositionAbove);
                            iStepText = $"{iStep}. 回抓取位上方";
                            if (Virtual.Machine.IsInPosition(gripPositionAbove))
                            {
                                iStep = iStep + 1;
                            }
                            break;

                        case 7:// 去产品放置位
                            if (Vision.VisionSystem.MaterialPlacementFeedback >= 1 && Vision.VisionSystem.MaterialPlacementFeedback <= 12)
                            {
                                iStepText = $"{iStep}. 去{Vision.VisionSystem.MaterialPlacementFeedback}位置放置产品";
                                float[] targetPosition = placementPositions[Vision.VisionSystem.MaterialPlacementFeedback - 1];
                                currentPosition = [Virtual.Machine.ServoX.PositionFeedback, Virtual.Machine.ServoY.PositionFeedback, Virtual.Machine.ServoZ.PositionFeedback];
                                currentPosition[0] = targetPosition[0];
                                Virtual.Machine.MoveTo(currentPosition);
                                if (Virtual.Machine.IsInPosition(currentPosition))
                                {
                                    currentPosition[1] = targetPosition[1];
                                    Virtual.Machine.MoveTo(currentPosition);
                                    if (Virtual.Machine.IsInPosition(currentPosition))
                                    {
                                        currentPosition[2] = targetPosition[2];
                                        Virtual.Machine.MoveTo(currentPosition);
                                        if (Virtual.Machine.IsInPosition(currentPosition))
                                        {
                                            iStep = iStep + 1;
                                        }
                                    }
                                }
                                Dispatcher.Invoke(() => MaterialPlacementFeedback.Text = Vision.VisionSystem.MaterialPlacementFeedback.ToString());
                            }
                            else if (Vision.VisionSystem.MaterialPlacementFeedback == 0)
                            {
                                break;
                            }
                            else
                            {
                                string error = "";
                                switch ((VisionFeedbackError)Vision.VisionSystem.MaterialPlacementFeedback)
                                {
                                    case VisionFeedbackError.ERROR_INCOMPLETE_IMAGE:
                                        error = "error incomplete image";
                                        break;
                                    case VisionFeedbackError.ERROR_CONNECTION_TIMEOUT:
                                        error = "error connection timeout";
                                        break;
                                    case VisionFeedbackError.ERROR_COMMUNICATION_ERROR:
                                        error = "error communication error";
                                        break;
                                    case VisionFeedbackError.ERROR_CONNECTION_REFUSED:
                                        error = "error connection refused";
                                        break;
                                    default:
                                        break;
                                }
                                Dispatcher.Invoke(() => MaterialPlacementFeedback.Text = error);
                                iStepText = $"{iStep}. 去{Vision.VisionSystem.MaterialPlacementFeedback}位置放置产品时报错{error}";
                            }
                            break;

                        case 8:// 放置
                            Virtual.Machine.DIO.SuctionEnable = false;
                            iStepText = $"{iStep}. 放置产品";
                            if (Virtual.Machine.DIO.SuctionEnabled)
                            {
                                Thread.Sleep(500);
                                iStep = 0;
                                i++;
                            }
                            break;

                        default:
                            break;
                    }
                }
           

                Dispatcher.Invoke(() => currentStep.Text = iStepText);
                GlobalUtil.Logger.Info(iStepText);
            }
        }
    }
}