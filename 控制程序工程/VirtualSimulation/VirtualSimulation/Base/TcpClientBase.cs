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

        /// <summary>
        /// 接收循环。样例程序在这里"读 1000 字节 -> 直接解析 -> 任何异常就 break"：
        /// TCP 是字节流，平台的两帧状态粘在一起（或一帧被拆开）时解析必然抛异常，
        /// 接收线程随即退出，之后控制程序再也收不到到位/吸盘反馈，整线永久卡死。
        /// 现在只有真正的连接错误才退出；解析错误记日志后继续收下一帧。
        /// </summary>
        private void HandleInput()
        {
            byte[] array = new byte[65536];
            while (true)
            {
                int num;
                try
                {
                    num = networkStream.Read(array, 0, array.Length);
                }
                catch (Exception e)
                {
                    GlobalUtil.Logger.Error($"Tcp客户端读取数据时出错：{e.Message}");
                    break;
                }
                if (num <= 0)
                {
                    GlobalUtil.Logger.Error("Tcp服务端关闭了连接");
                    break;
                }
                try
                {
                    ParseData(Encoding.UTF8.GetString(array, 0, num));
                }
                catch (Exception e)
                {
                    GlobalUtil.Logger.Error($"Tcp客户端解析数据出错（已跳过该帧）：{e.Message}");
                }
            }
            Connected = false;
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
