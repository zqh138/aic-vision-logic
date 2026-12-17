namespace VirtualSimulation
{
    public class Virtual
    {
        private Thread RefreshThread;
        private bool isRefreshThreadStopped = true;
        public MachineTcpClient MachineTcpClient;
        public Machine Machine = new Machine();

        /// 本侧"运行中"握手位：每帧指令都带给平台（平台据此锁手动示教）；平台回包里的 Start 不覆盖它
        public volatile bool RunHandshake;
        /// 平台画面"开始"按钮：回包 Start 由 false 变 true 时置位，主程序取走后清零
        public volatile bool PlatformStartEdge;
        private bool lastRxStart;

        public void Init()
        {
            isRefreshThreadStopped = false;
            RefreshThread = new Thread(Refresh) { IsBackground = true };
            RefreshThread.Priority = ThreadPriority.Normal;
            RefreshThread.Start();
        }
        public void MachineUpdate(string data)
        {
            Machine.ReceiveUpdate(data);
            bool rx = Machine.DIO.Start;
            if (rx && !lastRxStart) PlatformStartEdge = true;
            lastRxStart = rx;
        }

        private void Refresh()
        {
            MachineTcpClient = new MachineTcpClient(GlobalUtil.VirtualIP, GlobalUtil.VirtualPort);
            MachineTcpClient.ReceivedEvent += MachineUpdate;
            int i = 0;
            Machine lastMachine = Machine.Clone();
            var sinceSend = System.Diagnostics.Stopwatch.StartNew();
            while (!isRefreshThreadStopped)
            {
                if (i % 100 == 0)
                {
                    MachineTcpClient.Connect();
                }

                if (i % 10 == 0)
                {
                    // 平台只在"收到一条指令且运动到位"后回一帧状态（TCPServer2PLC.refresh），
                    // 不会主动推送。样例只在指令变化时才发，一旦某帧回包丢失/解析失败，
                    // 控制侧永远等不到到位信号。这里每 1s 重发一次当前指令作为心跳，向平台重新索要状态。
                    // 重发是幂等的：Move() 目标不变时不动作，吸盘只响应边沿，上料受 canGen 保护。
                    Machine.DIO.Start = RunHandshake;
                    if (!lastMachine.IsEqualTo(Machine) ||
                        (MachineTcpClient.Connected && sinceSend.ElapsedMilliseconds >= 1000))
                    {
                        MachineTcpClient.SendData(Machine.Serialize());
                        lastMachine = Machine.Clone();
                        sinceSend.Restart();
                    }
                }

                if (i++ >= 10000) i = 1;
                Thread.Sleep(20);
            }
        }
    }
}
