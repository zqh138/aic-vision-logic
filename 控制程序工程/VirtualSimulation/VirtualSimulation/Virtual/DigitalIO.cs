namespace VirtualSimulation
{
    public class DigitalIO
    {
        //input
        public bool SuctionEnable { get; set; }
        public bool SuctionDisable { get; set; }
        public bool MaterialFeed { get; set; }
        //output
        public bool SuctionEnabled { get; set; }
        public bool SuctionDisabled { get; set; }
        public bool MaterialInPosition { get; set; }
        public bool Start { get; set; }

        public DigitalIO Clone()
        {
            return new DigitalIO()
            {
                SuctionEnable = SuctionEnable,
                SuctionDisable = SuctionDisable,
                MaterialFeed = MaterialFeed,
                SuctionEnabled = SuctionEnabled,
                SuctionDisabled = SuctionDisabled,
                MaterialInPosition = MaterialInPosition,
                Start = Start
            };
        }
    }
}
