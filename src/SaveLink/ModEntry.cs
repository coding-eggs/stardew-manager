using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using HarmonyLib;
using StardewModdingAPI;
using StardewValley.Menus;

namespace FarmMods.SaveLink;

internal sealed record Binding(string slot, string profile, Dictionary<string,string> packages, string? steamAccount = null);

internal sealed class SaveIndex
{
    private readonly string links;
    private readonly string marker;
    private readonly string? account;
    internal string LeasePath => Path.Combine(Path.GetDirectoryName(links)!, "savelink.running");
    private readonly string profile;
    private readonly Dictionary<string,string> packages;
    private readonly HashSet<string> existing = new(StringComparer.OrdinalIgnoreCase);

    internal SaveIndex(string modPath, string saves)
    {
        // <profiles root>/<name>/releases/<revision>/Mods/FarmMods.SaveLink
        var mod = new DirectoryInfo(modPath);
        var rev = mod.Parent!.Parent!;
        var owner = rev.Parent!.Parent!;
        if (mod.Parent.Name != "Mods" || rev.Parent.Name != "releases" || owner.Parent == null)
            throw new InvalidOperationException("Save Link must be installed by FarmMods.");
        profile = owner.Name;
        marker = Path.Combine(saves,"steam_autocloud.vdf");
        account = ReadAccount();
        links = Path.Combine(ResolveHome(owner.Parent), "save-links");
        using var config = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(rev.FullName, "profile.json")));
        packages = config.RootElement.GetProperty("packages").Deserialize<Dictionary<string,string>>()!;
        if (Directory.Exists(saves))
            foreach (string dir in Directory.EnumerateDirectories(saves))
            {
                string name = Path.GetFileName(dir);
                if (new[]{"","_old","_STARDEWVALLEYSAVETMP"}.Any(s => File.Exists(Path.Combine(dir, name+s))))
                    existing.Add(name);
            }
    }

    private static string ResolveHome(DirectoryInfo root)
    {
        var home = Environment.GetEnvironmentVariable("FARMMODS_HOME");
        var profiles = Environment.GetEnvironmentVariable("FARMMODS_PROFILES");
        // Older launchers only support <home>/profiles. Never guess for a partial or stale pair.
        if (home == null && profiles == null && root.Name == "profiles" && root.Parent != null)
            return root.Parent.FullName;

        var comparison = OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
        if (home == null || profiles == null || !Path.IsPathFullyQualified(home) || !Path.IsPathFullyQualified(profiles)
            || !string.Equals(Path.TrimEndingDirectorySeparator(Path.GetFullPath(profiles)), root.FullName, comparison)
            || !Directory.Exists(home))
            throw new InvalidOperationException("Profile 目录与启动配置不一致，请通过 FarmMods 重新启动游戏。");
        return Path.GetFullPath(home);
    }

    private string? ReadAccount()
    {
        try
        {
            if ((File.GetAttributes(marker) & FileAttributes.ReparsePoint) != 0 || new FileInfo(marker).Length > 65536)
                return null;
            var matches = Regex.Matches(File.ReadAllText(marker), @"""accountid""\s*""([1-9][0-9]{0,9})""", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
            if (matches.Count != 1 || !uint.TryParse(matches[0].Groups[1].Value, out _)) return null;
            return matches[0].Groups[1].Value;
        }
        catch (FileNotFoundException) { return ""; }
        catch (DirectoryNotFoundException) { return ""; }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }

    private string Key(string slot)
    {
        var identity = string.IsNullOrEmpty(account) ? slot : $"steam:{account}:{slot}";
        return Path.Combine(links, Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(identity))).ToLowerInvariant()+".json");
    }

    private Binding? Read(string slot)
    {
        string path = Key(slot);
        if (!File.Exists(path)) return null;
        var b = JsonSerializer.Deserialize<Binding>(File.ReadAllBytes(path));
        if (b?.slot != slot || b.packages == null || (b.steamAccount ?? "") != account)
            throw new InvalidDataException("Invalid save binding");
        return b;
    }

    internal bool Visible(string slot) => account != null && ReadAccount() == account && Read(slot)?.profile == profile;

    internal void Saved(string folder)
    {
        if (account == null || ReadAccount() != account) return;
        string slot = Path.GetFileName(folder);
        if (!File.Exists(Path.Combine(folder, slot))) return;
        var old = Read(slot);
        if (old == null ? existing.Contains(slot) : old.profile != profile) return;
        Directory.CreateDirectory(links);
        string path = Key(slot);
        string tmp = path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try
        {
            File.WriteAllBytes(tmp, JsonSerializer.SerializeToUtf8Bytes(new Binding(slot,profile,packages,account)));
            File.Move(tmp,path,true);
        }
        finally { File.Delete(tmp); }
    }
}

public sealed class ModEntry : Mod
{
    private static SaveIndex? index;
    private static IMonitor logger = null!;
    private static FileStream? lease;

    public override void Entry(IModHelper helper)
    {
        logger = Monitor;
        var harmony = new Harmony("FarmMods.SaveLink");
        var find = AccessTools.Method(typeof(LoadGameMenu), "FindSaveGames", new[]{typeof(string)});
        try
        {
            harmony.Patch(find, transpiler: new HarmonyMethod(typeof(ModEntry), nameof(FilterEnumeration)));
            var saves = new SaveIndex(helper.DirectoryPath, Constants.SavesPath);
            lease = File.Open(saves.LeasePath, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
            index = saves;
            helper.Events.GameLoop.Saved += (_, _) => {
                if (!Context.IsMainPlayer || Constants.CurrentSavePath is not string folder) return;
                try { index.Saved(folder); }
                catch (Exception ex) { Monitor.Log($"无法记录存档归属，请在 FarmMods 中检查。{ex}", LogLevel.Error); }
            };
            Monitor.Log("已启用 FarmMods 存档过滤。未分配的旧档请在管理器中绑定。",LogLevel.Info);
        }
        catch (Exception ex)
        {
            Monitor.Log($"存档联动启动失败，请退出游戏并检查 FarmMods。{ex}", LogLevel.Error);
            if (find != null)
                harmony.Patch(find, prefix: new HarmonyMethod(typeof(ModEntry), nameof(BlockList)));
        }
    }

    private static bool BlockList(ref List<StardewValley.Farmer> __result)
    {
        __result = new();
        return false;
    }

    // Filter before deserialization, sorting and search (which can insert null placeholders).
    private static IEnumerable<CodeInstruction> FilterEnumeration(IEnumerable<CodeInstruction> instructions)
    {
        var enumerate = AccessTools.Method(typeof(Directory), nameof(Directory.EnumerateDirectories), new[]{typeof(string)});
        int count = 0;
        foreach (var op in instructions)
        {
            if (op.Calls(enumerate))
            {
                op.operand = AccessTools.Method(typeof(ModEntry), nameof(VisibleDirectories));
                count++;
            }
            yield return op;
        }
        if (count != 1) throw new InvalidOperationException("Unsupported LoadGameMenu.FindSaveGames.");
    }

    private static IEnumerable<string> VisibleDirectories(string root)
    {
        foreach (string dir in Directory.EnumerateDirectories(root))
        {
            bool visible = false;
            try { visible = index?.Visible(Path.GetFileName(dir)) == true; }
            catch (Exception ex) { logger.Log($"无法读取存档归属，已隐藏。{ex.Message}",LogLevel.Error); }
            if (visible) yield return dir;
        }
    }
}
