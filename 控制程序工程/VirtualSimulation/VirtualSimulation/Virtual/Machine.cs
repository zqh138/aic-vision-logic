using System.Text.Json;

namespace VirtualSimulation
{
    public class Machine : Resource
    {
        public Servo ServoX { get; set; }
        public Servo ServoY { get; set; }
        public Servo ServoZ { get; set; }
        public DigitalIO DIO { get; set; }

        public Machine()
        {
            ServoX = new Servo("X");
            ServoY = new Servo("Y");
            ServoZ = new Servo("Z");
            DIO = new DigitalIO();
        }

        public override void ReceiveUpdate(string received)
        {
            Machine receivedMachine = JsonSerializer.Deserialize<Machine>(received);
            DIO.SuctionEnabled = receivedMachine.DIO.SuctionEnabled;
            DIO.SuctionDisabled = receivedMachine.DIO.SuctionDisabled;
            DIO.MaterialInPosition = receivedMachine.DIO.MaterialInPosition;
            DIO.Start = receivedMachine.DIO.Start;
            ServoX.SpeedFeedback = receivedMachine.ServoX.SpeedFeedback;
            ServoX.PositionFeedback = receivedMachine.ServoX.PositionFeedback;
            ServoX.Moving = receivedMachine.ServoX.Moving;
            ServoX.Arrived = receivedMachine.ServoX.Arrived;
            ServoY.SpeedFeedback = receivedMachine.ServoY.SpeedFeedback;
            ServoY.PositionFeedback = receivedMachine.ServoY.PositionFeedback;
            ServoY.Moving = receivedMachine.ServoY.Moving;
            ServoY.Arrived = receivedMachine.ServoY.Arrived;
            ServoZ.SpeedFeedback = receivedMachine.ServoZ.SpeedFeedback;
            ServoZ.PositionFeedback = receivedMachine.ServoZ.PositionFeedback;
            ServoZ.Moving = receivedMachine.ServoZ.Moving;
            ServoZ.Arrived = receivedMachine.ServoZ.Arrived;
        }

        public void MoveTo(float[] position)
        {
            ServoX.PositionSetting = position[0];
            ServoY.PositionSetting = position[1];
            ServoZ.PositionSetting = position[2];
            ServoX.Start = true;
            ServoY.Start = true;
            ServoZ.Start = true;
        }

        public bool IsInPosition(float[] targetPosition)
        {
            if (ServoX.Arrived && ServoY.Arrived && ServoZ.Arrived
                && Math.Abs(ServoX.PositionFeedback - targetPosition[0]) < 0.5
                && Math.Abs(ServoY.PositionFeedback - targetPosition[1]) < 0.5
                && Math.Abs(ServoZ.PositionFeedback - targetPosition[2]) < 0.5)
            {
                return true;
            }
            else
            {
                return false;
            }
        }

        public string Serialize()
        {
            string json = JsonSerializer.Serialize(this);
            return json;
        }

        public bool IsEqualTo(Machine other)
        {
            return this.Serialize() == other.Serialize();
        }

        public Machine Clone()
        {
            return new Machine
            {
                ServoX = ServoX.Clone(),
                ServoY = ServoY.Clone(),
                ServoZ = ServoZ.Clone(),
                DIO = DIO.Clone()
            };
        }
    }
}
