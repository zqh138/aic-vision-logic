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
                    VisionSystemTcpClient.Connect();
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
                }

                if (i++ >= 10000) i = 1;
                Thread.Sleep(20);
            }
        }
    }
}
