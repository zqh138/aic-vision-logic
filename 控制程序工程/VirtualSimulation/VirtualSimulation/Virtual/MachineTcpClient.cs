﻿using System.Text;

namespace VirtualSimulation
{
    public class MachineTcpClient : TcpClientBase
    {
        public delegate void ReceivedDelegate(string data);
        public event ReceivedDelegate ReceivedEvent;

        /// <summary>未凑齐的半帧（TCP 字节流没有消息边界，需要自己分帧）</summary>
        private readonly StringBuilder pending = new StringBuilder();

        public MachineTcpClient(string ip, string port) : base(ip, port)
        {
        }

        /// <summary>
        /// 按花括号配平切出完整的 JSON 对象逐个交给上层：
        /// 平台两帧状态粘包时拆开，一帧被拆成两次读时先缓存、凑齐再解析。
        /// </summary>
        protected override void ParseData(string data)
        {
            pending.Append(data);
            string s = pending.ToString();
            int depth = 0, start = -1, consumed = 0;
            bool inString = false;
            for (int i = 0; i < s.Length; i++)
            {
                char c = s[i];
                if (inString)
                {
                    if (c == '\\') i++;
                    else if (c == '"') inString = false;
                    continue;
                }
                if (c == '"') inString = true;
                else if (c == '{')
                {
                    if (depth++ == 0) start = i;
                }
                else if (c == '}' && depth > 0 && --depth == 0)
                {
                    string frame = s.Substring(start, i - start + 1);
                    consumed = i + 1;
                    try
                    {
                        ReceivedEvent?.Invoke(frame);
                    }
                    catch (Exception e)
                    {
                        GlobalUtil.Logger.Error($"机器状态帧解析失败（已跳过）：{e.Message}");
                    }
                }
            }
            pending.Remove(0, depth == 0 ? s.Length : Math.Max(consumed, start));
            if (pending.Length > 1 << 20) pending.Clear();      // 防御：异常数据不无限累积
        }
    }
}
