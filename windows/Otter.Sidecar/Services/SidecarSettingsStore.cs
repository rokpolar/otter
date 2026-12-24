using System.IO;
using System.Text.Json;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;

namespace Otter.Sidecar.Services;

internal sealed class SidecarSettingsStore(string? directory = null)
{
    private static readonly string AppData =
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
    // OTTER_CONFIG_DIR keeps tests away from the user's real settings.
    private static readonly string? ConfigOverride =
        Environment.GetEnvironmentVariable("OTTER_CONFIG_DIR") is { Length: > 0 } directory ? directory : null;

    private readonly string _path = Path.Combine(directory ?? ConfigOverride ?? Path.Combine(AppData, "Otter"), "sidecar.json");
    // Settings saved before the app was renamed from MyApp; read once, then saved under Otter.
    private readonly string _legacyPath = Path.Combine(directory ?? ConfigOverride ?? Path.Combine(AppData, "MyApp"), "sidecar.json");

    internal SidecarOptions Load()
    {
        try
        {
            var path = File.Exists(_path) ? _path : _legacyPath;
            if (!File.Exists(path))
                return new();
            try
            {
                using var document = JsonDocument.Parse(File.ReadAllText(path));
                return Validate(document.RootElement);
            }
            catch (JsonException)
            {
                File.Move(path, path + ".bad", true);
            }
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
        return new();
    }

    private static SidecarOptions Validate(JsonElement root)
    {
        if (root.ValueKind != JsonValueKind.Object)
            throw new JsonException();
        JsonElement Field(string key) => root.TryGetProperty(key, out var field) ? field : default;
        string? Text(string key) => Field(key) is { ValueKind: JsonValueKind.String } field ? field.GetString() : null;
        int Number(string key) => Field(key) is { ValueKind: JsonValueKind.Number } field && field.TryGetInt32(out var n) ? n : 0;

        var defaults = new SidecarOptions();
        var language = Text("language");
        var transport = Field("transport");
        return defaults with
        {
            Mode = Text("mode") is "mirror" ? "mirror" : defaults.Mode,
            Position = Text("position") is ("left" or "above" or "below" or "right") and var side ? side : defaults.Position,
            Resolution = Text("resolution") is ("fit1920" or "fit2560" or "followTablet" or "1920x1200" or "1600x1000" or "1280x800") and var size ? size : defaults.Resolution,
            Fps = Number("fps") is (30 or 60) and var fps ? fps : defaults.Fps,
            Bitrate = Number("bitrate") is (4 or 8 or 18 or 30) and var rate ? rate : defaults.Bitrate,
            InputEnabled = Field("input_enabled").ValueKind != JsonValueKind.False,
            Transport = transport.ValueKind == JsonValueKind.Object && transport.TryGetProperty("kind", out var kind)
                && kind.ValueKind == JsonValueKind.String && kind.GetString() is ("usb" or "wifi") and var method
                ? new TransportOptions(method) : defaults.Transport,
            Language = Languages.All.FirstOrDefault(item => item.Code == language).Code ?? defaults.Language,
        };
    }

    internal bool Save(SidecarOptions options)
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
            var temporary = _path + ".tmp";
            using (var file = new FileStream(temporary, FileMode.Create, FileAccess.Write, FileShare.None))
            {
                JsonSerializer.Serialize(file, options);
                file.Flush(true);
            }
            File.Move(temporary, _path, true);
            return true;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            return false;
        }
    }
}
