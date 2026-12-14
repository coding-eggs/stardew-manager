using System;

namespace StardewModdingAPI
{
    public abstract class Mod
    {
        public IMonitor Monitor => throw new NotSupportedException();
        public abstract void Entry(IModHelper helper);
    }

    public interface IModHelper
    {
        string DirectoryPath { get; }
        Events.IModEvents Events { get; }
    }

    public interface IMonitor
    {
        void Log(string message, LogLevel level);
    }

    // Enum constants are inlined into the consuming DLL.
    public enum LogLevel { Info = 2, Error = 4 }

    public static class Constants
    {
        public static string SavesPath => throw new NotSupportedException();
        public static string? CurrentSavePath => throw new NotSupportedException();
    }

    public static class Context
    {
        public static bool IsMainPlayer => throw new NotSupportedException();
    }
}

namespace StardewModdingAPI.Events
{
    public interface IModEvents
    {
        IGameLoopEvents GameLoop { get; }
    }

    public interface IGameLoopEvents
    {
        event EventHandler<SavedEventArgs> Saved;
    }

    public class SavedEventArgs : EventArgs { }
}
