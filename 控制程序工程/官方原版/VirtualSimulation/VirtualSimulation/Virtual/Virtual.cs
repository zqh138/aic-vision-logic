namespace VirtualSimulation
{
    public class Virtual
    {
        private Thread RefreshThread;
        private bool isRefreshThreadStopped = true;
        public MachineTcpClient MachineTcpClient;
        public Machine Machine = new Machine();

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
        }

        private void Refresh()
        {
            MachineTcpClient = new MachineTcpClient(GlobalUtil.VirtualIP, GlobalUtil.VirtualPort);
            MachineTcpClient.ReceivedEvent += MachineUpdate;
            int i = 0;
            Machine lastMachine = Machine.Clone();
            while (!isRefreshThreadStopped)
            {
                if (i % 100 == 0)
                {
                    MachineTcpClient.Connect();
                }

                if (i % 10 == 0)
                {
                    if (!lastMachine.IsEqualTo(Machine))
                    {
                        MachineTcpClient.SendData(Machine.Serialize());
                        lastMachine = Machine.Clone();
                    }
                }

                if (i++ >= 10000) i = 1;
                Thread.Sleep(20);
            }
        }
    }
}
