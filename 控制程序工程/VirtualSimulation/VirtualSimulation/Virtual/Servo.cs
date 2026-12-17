namespace VirtualSimulation
{
    public class Servo
    {
        //input
        public string Name { get; set; }
        public float SpeedSetting { get; set; }
        public float PositionSetting { get; set; }
        public float Acceleration { get; set; }
        public bool Start { get; set; }

        //output
        public float SpeedFeedback { get; set; }
        public float PositionFeedback { get; set; }
        public bool Moving { get; set; }
        public bool Arrived { get; set; }

        public Servo()
        {

        }

        internal Servo(string name)
        {
            Name = name;
        }

        public Servo Clone()
        {
            return new Servo()
            {
                Name = Name,
                SpeedSetting = SpeedSetting,
                PositionSetting = PositionSetting,
                Acceleration = Acceleration,
                Start = Start,
                SpeedFeedback = SpeedFeedback,
                PositionFeedback = PositionFeedback,
                Moving = Moving,
                Arrived = Arrived
            };
        }
    }
}
