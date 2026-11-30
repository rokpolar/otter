using System.IO;
using System.Text.Json;

namespace MyApp.Features.Sidecar;

internal sealed class SidecarSettingsStore
{
    private readonly string _path = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "MyApp", "sidecar.json");

    internal SidecarOptions Load()
    {
        try
        {
            if (File.Exists(_path))
                return JsonSerializer.Deserialize<SidecarOptions>(File.ReadAllText(_path)) ?? new();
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
