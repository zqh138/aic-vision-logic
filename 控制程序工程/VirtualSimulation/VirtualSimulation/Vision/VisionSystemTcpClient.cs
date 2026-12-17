namespace VirtualSimulation
{
    public class VisionSystemTcpClient : TcpClientBase
    {
        public delegate void ReceivedDelegate(string data);
        public event ReceivedDelegate ReceivedEvent;
        public VisionSystemTcpClient(string ip, string port) : base(ip, port)
        {
        }

        protected override void ParseData(string data)
        {
            ReceivedEvent?.Invoke(data);
        }
    }
}
