using System.Text.Json.Serialization;

namespace MyApp.Features.Sidecar;

public sealed record SidecarOptions(
    [property: JsonPropertyName("mode")] string Mode = "extend",
    [property: JsonPropertyName("position")] string Position = "right",
    [property: JsonPropertyName("resolution")] string Resolution = "followTablet",
    [property: JsonPropertyName("fps")] int Fps = 0,
    [property: JsonPropertyName("bitrate")] int Bitrate = 0,
    [property: JsonPropertyName("input_enabled")] bool InputEnabled = true);

public sealed record HostEvent(
    [property: JsonPropertyName("state")] string State = "paused",
    [property: JsonPropertyName("title")] string Title = "일시 정지됨",
    [property: JsonPropertyName("detail")] string Detail = "",
    [property: JsonPropertyName("sequence")] long Sequence = 0,
    [property: JsonPropertyName("active")] bool? Active = null,
    [property: JsonPropertyName("width")] int Width = 0,
    [property: JsonPropertyName("height")] int Height = 0,
    [property: JsonPropertyName("fps")] int Fps = 0,
    [property: JsonPropertyName("bitrate")] int Bitrate = 0,
    [property: JsonPropertyName("measuredFps")] int MeasuredFps = 0,
    [property: JsonPropertyName("elapsed")] double Elapsed = 0);
