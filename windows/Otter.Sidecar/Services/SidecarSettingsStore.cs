using System.IO;
using System.Text.Json;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;

namespace Otter.Sidecar.Services;

internal sealed class SidecarSettingsStore
{
    private static readonly string AppData =
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
    // OTTER_CONFIG_DIR keeps tests away from the user's real settings.
    private static readonly string? ConfigOverride =
        Environment.GetEnvironmentVariable("OTTER_CONFIG_DIR") is { Length: > 0 } directory ? directory : null;

    private readonly string _path = Path.Combine(ConfigOverride ?? Path.Combine(AppData, "Otter"), "sidecar.json");
    // Settings saved before the app was renamed from MyApp; read once, then saved under Otter.
    private readonly string _legacyPath = ConfigOverride is null
        ? Path.Combine(AppData, "MyApp", "sidecar.json")
        : Path.Combine(ConfigOverride, "sidecar.json");

    internal SidecarOptions Load()
    {
        try
        {
            var path = File.Exists(_path) ? _path : _legacyPath;
            if (File.Exists(path))
            {
                var options = JsonSerializer.Deserialize<SidecarOptions>(File.ReadAllText(path)) ?? new();
                return options with { Language = string.IsNullOrWhiteSpace(options.Language) ? "" : Languages.Normalize(options.Language) };
            }
        }
        catch (Exception error) when (error is IOException or JsonException or UnauthorizedAccessException) { }
        return new();
    }

    internal bool Save(SidecarOptions options)
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
            var temporary = _path + ".tmp";
            File.WriteAllText(temporary, JsonSerializer.Serialize(options));
            File.Move(temporary, _path, true);
            return true;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            return false;
        }
    }
}
