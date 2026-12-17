using log4net;

namespace VirtualSimulation
{
    public static class GlobalUtil
    {
        public static ILog Logger = LogManager.GetLogger(System.Reflection.MethodBase.GetCurrentMethod().DeclaringType);
        public static string VisionIP = "127.0.0.1";
        //public static string VisionIP = "127.0.0.1";
        public static string VisionPort = "50050";
        public static string VirtualIP = "127.0.0.1";
        //public static string VirtualIP = "127.0.0.1";
        public static string VirtualPort = "50005";

        public static string AsciiArrayToString(byte[] array)
        {
            char[] characters = new char[array.Length];
            for (int i = 0; i < array.Length; i++)
            {
                characters[i] = (char)array[i];
            }

            return new string(characters);
        }
    }

    public enum VisionFeedbackError
    {
        ERROR_INCOMPLETE_IMAGE = -1,
        ERROR_CONNECTION_TIMEOUT = -2,
        ERROR_COMMUNICATION_ERROR = -3,
        ERROR_CONNECTION_REFUSED = -4
    }
}
