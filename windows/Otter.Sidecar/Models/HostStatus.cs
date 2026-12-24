namespace Otter.Sidecar.Models;

public enum Step { Waiting, Pairing, Asking, Connecting, Live, Paused, Lost, Failed }

/// <summary>What the session has been through, beyond its latest event. The host retries by itself, so
/// a dropped tablet reads as "waiting" a moment later; without this the window would forget the loss.</summary>
public sealed class ConnectionMemory
{
    private bool _live;
    private bool _tabletAnswered;

    /// <summary>A streaming tablet dropped and hasn't come back.</summary>
    public bool Lost { get; private set; }
    /// <summary>Why the last attempt failed, until one gets through.</summary>
    public string Problem { get; private set; } = "";
    /// <summary>Touch stopped while the picture goes on.</summary>
    public string InputProblem { get; private set; } = "";
    /// <summary>A settings change is restarting a live session.</summary>
    public bool Restarting { get; private set; }

    public void Observe(HostEvent value)
    {
        switch (value.State)
        {
            case "streaming":
                var input = value.Width == 0 ? value.Detail : InputProblem;
                Reset();
                (_live, _tabletAnswered, InputProblem) = (true, true, input);
                break;
            case "preparing" when !value.Starting:
                (Lost, Problem, _tabletAnswered) = (false, "", true);
                break;
            case "waiting" or "error":
                Lost |= _live && !Restarting;
                _live = _tabletAnswered = false;
                if (value.State == "error")
                    (Problem, Restarting) = (value.Detail, false);
                break;
            case "paused":
                Reset();
                break;
        }
    }

    public void Restart()
    {
        var restarting = Restarting || _live || _tabletAnswered;
        Reset();
        Restarting = restarting;
    }

    public void RestartTookTooLong() => Restarting = false;

    public void Reset()
    {
        (Lost, Problem, InputProblem, Restarting) = (false, "", "", false);
        (_live, _tabletAnswered) = (false, false);
    }
}

/// <summary>The step the main window shows, and the sentence that says it.</summary>
public sealed record HostStatus(Step Step, string Title, string Hint = "", string Facts = "", bool Congested = false)
{
    public static HostStatus From(HostEvent value, bool active, WifiStatus? wifi, ConnectionMemory memory,
        SidecarOptions options, HostEvent? video, Func<string, string> text)
    {
        var overWifi = options.Transport?.Kind == "wifi";
        var wifiProblem = overWifi && wifi?.Problem.Length > 0 ? wifi.Problem : "";
        if (overWifi && wifi?.Approval.Length > 0 && !wifi.NeedsRetry)
        {
            var askingHint = text("Str.AskingHint");
            if (wifiProblem.Length > 0)
                askingHint += Environment.NewLine + wifiProblem;
            return new(Step.Asking, string.Format(text("Str.Asking"), wifi.Pending), askingHint);
        }
        if (!active)
            return value.State == "error"
                ? new(Step.Failed, text("Str.CheckConnection"), wifiProblem.Length > 0 ? wifiProblem : value.Detail)
                : new(Step.Paused, text("Str.Paused"));
        if (value.State == "streaming")
        {
            var facts = text(overWifi ? "Str.Wifi" : "Str.UsbCable");
            if (video != null)
                facts += $", {video.Width}×{video.Height}, {video.MeasuredFps} fps";
            if (value.Congested && value.Bitrate > 4)
                return new(Step.Live, text("Str.WifiSlow"), "", facts, true);
            return new(Step.Live, text(options.Mode == "mirror" ? "Str.LiveMirror" : SideTitle(options.Position)),
                memory.InputProblem, facts);
        }
        if (overWifi && wifi is { NeedsRetry: true })
            return new(Step.Failed, text("Str.CheckConnection"),
                wifiProblem.Length > 0 ? wifiProblem : text("Str.CheckWifi"));
        if (memory.Restarting && value.State != "error" || value.State == "preparing" && !value.Starting)
            return new(Step.Connecting, text("Str.Connecting"));
        if (overWifi && wifi?.Invitation.Length > 0)
            return new(Step.Pairing, text("Str.Pairing"), wifiProblem);
        if (memory.Lost)
            return new(Step.Lost, text("Str.Lost"), wifiProblem.Length > 0 ? wifiProblem
                : text(overWifi ? "Str.CheckWifi" : "Str.CheckCable"));
        var hint = wifiProblem.Length > 0 ? wifiProblem
            : memory.Problem.Length > 0 ? memory.Problem
            : value.State == "waiting" ? value.Detail
            : text(overWifi ? "Str.WaitingWifiHint" : "Str.WaitingHint");
        return new(Step.Waiting, text("Str.Waiting"), hint);
    }

    public static string SideTitle(string side) => side switch
    {
        "left" => "Str.LiveLeft",
        "above" => "Str.LiveAbove",
        "below" => "Str.LiveBelow",
        _ => "Str.LiveRight",
    };

    /// <summary>Zero for reduced quality, otherwise the nearest priority (8, 18 or 30 Mbps). "Match the tablet" is what
    /// the tablet asked for once it is connected, and 18 Mbps, the tablet app's default, before that.</summary>
    public static int Priority(int chosen, int streaming) =>
        (chosen > 0 ? chosen : streaming > 0 ? streaming : 18) switch { 4 => 0, < 13 => 8, < 24 => 18, _ => 30 };
}
