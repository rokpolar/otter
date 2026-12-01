using System.IO;
using System.Text.Json;

namespace Otter.Features.Sidecar;

internal sealed class SidecarSettingsStore
{
    private static readonly string AppData =
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
    private readonly string _path = Path.Combine(AppData, "Otter", "sidecar.json");
    // Settings saved before the app was renamed from MyApp; read once, then saved under Otter.
    private readonly string _legacyPath = Path.Combine(AppData, "MyApp", "sidecar.json");

    internal SidecarOptions Load()
    {
        try
        {
            var path = File.Exists(_path) ? _path : _legacyPath;
            if (File.Exists(path))
                return JsonSerializer.Deserialize<SidecarOptions>(File.ReadAllText(path)) ?? new();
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
