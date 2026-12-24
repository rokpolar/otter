using System.Text.Json.Serialization;

namespace Otter.Sidecar.Models;

public sealed record SidecarOptions(
    [property: JsonPropertyName("mode")] string Mode = "extend",
    [property: JsonPropertyName("position")] string Position = "right",
    [property: JsonPropertyName("resolution")] string Resolution = "fit1920",
    [property: JsonPropertyName("fps")] int Fps = 0,
    [property: JsonPropertyName("bitrate")] int Bitrate = 0,
    [property: JsonPropertyName("input_enabled")] bool InputEnabled = true,
    [property: JsonPropertyName("transport")] TransportOptions? Transport = null,
    // A code from Languages.All, or empty for the system default.
    [property: JsonPropertyName("language")] string Language = "");

public sealed record TransportOptions([property: JsonPropertyName("kind")] string Kind = "usb");
public sealed record Tablet(string Id, string Label);
public sealed record WifiStatus(bool Enabled, string Interface, string[] Interfaces, string[] Addresses,
    int Port, string Problem, Tablet[] Peers, string Pending, string Approval, string Invitation,
    [property: JsonPropertyName("pin_code")] string PinCode, string ActivePeer, string Usb, string UsbToken,
    long Expires = 0, bool? Pairable = null)
{
    private readonly bool? _pairable = Pairable;
    [JsonPropertyName("pairable")]
    public bool? Pairable { get => _pairable ?? Port > 0; init => _pairable = value; }

    // UDP discovery can fail while the TCP listener still accepts QR and PIN pairing.
    [JsonIgnore] public bool NeedsRetry => Port <= 0 || Pairable == false;
}

public sealed record HostEvent(
    [property: JsonPropertyName("state")] string State = "paused",
    [property: JsonPropertyName("title")] string Title = "",
    [property: JsonPropertyName("detail")] string Detail = "",
    [property: JsonPropertyName("sequence")] long Sequence = 0,
    [property: JsonPropertyName("active")] bool? Active = null,
    [property: JsonPropertyName("width")] int Width = 0,
    [property: JsonPropertyName("height")] int Height = 0,
    [property: JsonPropertyName("fps")] int Fps = 0,
    [property: JsonPropertyName("bitrate")] int Bitrate = 0,
    [property: JsonPropertyName("measuredFps")] int MeasuredFps = 0,
    [property: JsonPropertyName("elapsed")] double Elapsed = 0,
    [property: JsonPropertyName("wifi")] WifiStatus? Wifi = null,
    [property: JsonPropertyName("starting")] bool Starting = false,
    [property: JsonPropertyName("congested")] bool Congested = false,
    [property: JsonPropertyName("resolutionNote")] string ResolutionNote = "",
    [property: JsonPropertyName("rtt")] double? Rtt = null,
    [property: JsonPropertyName("report")] System.Text.Json.JsonElement? Report = null,
    [property: JsonPropertyName("generation")] long? Generation = null)
{
    /// <summary>The Python host is gone, and Wi-Fi sharing with it. Set by the app, never by the host.</summary>
    [JsonIgnore] public bool ProcessEnded { get; init; }
}
