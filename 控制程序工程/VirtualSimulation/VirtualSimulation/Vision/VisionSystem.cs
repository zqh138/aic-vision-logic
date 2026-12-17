using System.Text.Json;

namespace VirtualSimulation
{
    public class VisionSystem : Resource
    {
        public bool CameraTrigger { get; set; }
        public int MaterialPlacementFeedback { get; set; }

        /// <summary>
        /// 控制侧"复位"时置位，Vision.Refresh 据此向视觉服务发 Camera:Reset=True。
        /// 视觉侧维护库位占用/物料指纹历史，只清控制侧 slotUsed 会让两侧状态错位：
        /// 视觉以为某列已满，实际货架已空（VM 实测事故的成因之一）。
        /// </summary>
        public bool ResetRequest { get; set; }

        public VisionSystem()
        {
            CameraTrigger = false;
            MaterialPlacementFeedback = 0;
            ResetRequest = false;
        }

        public override void ReceiveUpdate(string received)
        {
            //VisionSystem receivedVisionSystem = JsonSerializer.Deserialize<VisionSystem>(received);
            //MaterialPlacementFeedback = receivedVisionSystem.MaterialPlacementFeedback;
            // 样例按 ':' '=' 切分后 int.Parse，两条结果粘包（"Camera:Result=4Camera:Result=5"）
            // 就会抛异常并拖垮接收线程。改为正则取最后一个 Result=数字。
            var matches = System.Text.RegularExpressions.Regex.Matches(received, @"Result=(-?\d+)");
            if (matches.Count > 0)
            {
                MaterialPlacementFeedback = int.Parse(matches[matches.Count - 1].Groups[1].Value);
            }
            else
            {
                GlobalUtil.Logger.Error($"TCP客户端收到的数据格式无效：{received}");
            }
        }

        public string Serialize()
        {
            string json = JsonSerializer.Serialize(this);
            return json;
        }

        public bool IsEqualTo(VisionSystem other)
        {
            return Serialize() == other.Serialize();
        }

        public VisionSystem Clone()
        {
            return (VisionSystem)MemberwiseClone();
        }
    }
}
