namespace VirtualSimulation
{
    public class Vision
    {
        private Thread RefreshThread;
        private bool isRefreshThreadStopped = true;
        public VisionSystemTcpClient VisionSystemTcpClient;
        public VisionSystem VisionSystem = new VisionSystem();

        public void Init()
        {
            isRefreshThreadStopped = false;
            RefreshThread = new Thread(Refresh) { IsBackground = true };
            RefreshThread.Priority = ThreadPriority.Normal;
            RefreshThread.Start();
        }
        public void VisionSystemUpdate(string data)
        {
            VisionSystem.ReceiveUpdate(data);
        }

        private bool startupResetSent = false;

        private void Refresh()
        {
            VisionSystemTcpClient = new VisionSystemTcpClient(GlobalUtil.VisionIP, GlobalUtil.VisionPort);
            VisionSystemTcpClient.ReceivedEvent += VisionSystemUpdate;
            int i = 0;
            //VisionSystem lastVisionSystem = VisionSystem.Clone();
            while (!isRefreshThreadStopped)
            {
                if (i % 100 == 0)
                {
                    // 进程启动后第一次连上视觉服务时主动对表（Camera:Reset=True）：
                    // "控制程序新进程 = 新会话"由控制侧显式声明，而不是靠视觉侧猜
                    // 连接死活——这样中途断线重连不会误清轮次状态。
                    if (VisionSystemTcpClient.Connect() && !startupResetSent)
                    {
                        startupResetSent = true;
                        VisionSystem.ResetRequest = true;
                    }
                }

                if (i % 10 == 0)
                {
                    //if (!lastVisionSystem.IsEqualTo(VisionSystem))
                    //{
                    //    VisionSystemTcpClient.SendData(lastVisionSystem.Serialize());
                    //    lastVisionSystem = VisionSystem.Clone();
                    //}
                    if (VisionSystem.CameraTrigger)
                    {
                        VisionSystemTcpClient.SendData("Camera:Trigger=True");
                        VisionSystem.CameraTrigger = false;
                    }
                    if (VisionSystem.ResetRequest)
                    {
                        VisionSystemTcpClient.SendData("Camera:Reset=True");
                        VisionSystem.ResetRequest = false;
                    }
                }

                if (i++ >= 10000) i = 1;
                Thread.Sleep(20);
            }
        }
    }
}
