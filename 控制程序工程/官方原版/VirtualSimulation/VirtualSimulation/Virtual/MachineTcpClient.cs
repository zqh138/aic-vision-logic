namespace VirtualSimulation
{
    public class MachineTcpClient : TcpClientBase
    {
        public delegate void ReceivedDelegate(string data);
        public event ReceivedDelegate ReceivedEvent;

        public MachineTcpClient(string ip, string port) : base(ip, port)
        {
        }

        protected override void ParseData(string data)
        {
            ReceivedEvent?.Invoke(data);
        }
    }
}
