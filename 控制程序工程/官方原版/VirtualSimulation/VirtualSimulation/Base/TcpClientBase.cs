using System.Net.Sockets;
using System.Text;

namespace VirtualSimulation
{
    public class TcpClientBase
    {
        public bool Connected = false;
        private TcpClient client;
        private NetworkStream networkStream;
        private Thread handleInputThread;
        private string ip;
        private int port;

        public TcpClientBase()
        {

        }

        public TcpClientBase(string ip, string port)
        {
            this.ip = ip;
            this.port = int.Parse(port);
        }

        public bool Connect()
        {
            int count = 0;
            while ((client == null || !client.Connected) && count < 30)
            {
                count++;
                client = new TcpClient();
                if (string.IsNullOrEmpty(ip))
                {
                    GlobalUtil.Logger.Error($"TCP服务端IP无效：{ip}");
                }
                if (port < 1 || port > 65535)
                {
                    GlobalUtil.Logger.Error($"TCP服务端端口无效：{port}");
                }
                try
                {
                    client.BeginConnect(ip, port, new AsyncCallback(ConnectCallback), client);
                }
                catch (Exception)
                {
                    Disconnect();
                }
                Thread.Sleep(1000);
            }
            if (client == null || !client.Connected)
            {
                Connected = false;
            }
            else
            {
                Connected = true;
            }
            return Connected;
        }

        public void Disconnect()
        {
            if (client != null)
            {
                if (networkStream != null)
                {
                    networkStream.Close();
                }
                networkStream = null;
                try
                {
                    client.Close();
                }
                catch (Exception e)
                {
                    GlobalUtil.Logger.Error($"Tcp客户端关闭时出错：{e.Message}");
                }
                client = null;
            }
        }

        private void ConnectCallback(IAsyncResult result)
        {
            if (client != null && client.Connected)
            {
                networkStream = client.GetStream();
                handleInputThread = new Thread(new ThreadStart(HandleInput))
                {
                    Name = "HandleInput"
                };
                handleInputThread.Start();
            }
        }

        private void HandleInput()
        {
            while (true)
            {
                byte[] array = new byte[1000];
                int num;
                try
                {
                    num = networkStream.Read(array, 0, array.Length);
                    byte[] newArray = array.Skip(0).Take(num).ToArray();
                    ParseData(GlobalUtil.AsciiArrayToString(newArray));
                }
                catch (Exception e)
                {
                    GlobalUtil.Logger.Error($"Tcp客户端读取数据时出错：{e.Message}");
                    break;
                }
                if (num <= 0)
                {
                    break;
                }
            }
        }

        protected virtual void ParseData(string data)
        {
            // 可以在子类中重写此方法来实现不同的解析逻辑
        }
        public void SendData(string data)
        {
            if (client != null && client.Connected && networkStream != null)
            {
                try
                {
                    byte[] byteData = Encoding.UTF8.GetBytes(data);
                    networkStream.Write(byteData, 0, byteData.Length);
                }
                catch (Exception e)
                {
                    GlobalUtil.Logger.Error($"Tcp客户端发送数据时出错: {e.Message}");
                }
            }
            else
            {
                GlobalUtil.Logger.Error("Tcp客户端未连接，无法发送数据。");
            }
        }
    }
}
