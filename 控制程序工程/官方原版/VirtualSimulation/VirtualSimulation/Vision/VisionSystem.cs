using System.Text.Json;

namespace VirtualSimulation
{
    public class VisionSystem : Resource
    {
        public bool CameraTrigger { get; set; }
        public int MaterialPlacementFeedback { get; set; }

        public VisionSystem()
        {
            CameraTrigger = false;
            MaterialPlacementFeedback = 0;
        }

        public override void ReceiveUpdate(string received)
        {
            //VisionSystem receivedVisionSystem = JsonSerializer.Deserialize<VisionSystem>(received);
            //MaterialPlacementFeedback = receivedVisionSystem.MaterialPlacementFeedback;
            string[] parts = received.Split(':');
            if (parts.Length > 1)
            {
                string[] keyValue = parts[1].Split('=');
                if (keyValue.Length > 1)
                {
                    MaterialPlacementFeedback = int.Parse(keyValue[1]);
                }
            }
            else
            {
                GlobalUtil.Logger.Error($"TCP客户端收到的数据格式无效");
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
