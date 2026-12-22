using Otter.Sidecar.Models;

/// <summary>What the window says and draws at each step. No WPF, so it also runs elsewhere.</summary>
internal static class ModelChecks
{
    private static readonly SidecarOptions Usb = new(Transport: new TransportOptions("usb"));
    private static readonly SidecarOptions Wifi = new(Transport: new TransportOptions("wifi"));
    private static readonly HostEvent Live = new("streaming", Width: 1920, Height: 1200, MeasuredFps: 60, Bitrate: 18);

    internal static void Run()
    {
        Steps();
        LostTablet();
        Restart();
        Layout();
        ResolutionNote();
    }

    /// <summary>The Python host writes the note; an event without one leaves the line hidden.</summary>
    private static void ResolutionNote()
    {
        static HostEvent Read(string json) => System.Text.Json.JsonSerializer.Deserialize<HostEvent>(json)!;
        Equal(Read("""{"state":"streaming","width":1920,"resolutionNote":"reduced"}""").ResolutionNote, "reduced");
        Equal(Read("""{"state":"streaming","width":1920}""").ResolutionNote, "");
        Equal(new SidecarOptions().Resolution, "fit1920");
    }

    private static HostStatus Status(HostEvent value, ConnectionMemory memory, SidecarOptions? options = null,
        WifiStatus? wifi = null, bool active = true) =>
        HostStatus.From(value, active, wifi, memory, options ?? Usb, value.Width > 0 ? value : null, key => key);

    private static WifiStatus Sharing(string approval = "", string invitation = "", string problem = "") =>
        new(true, "", [], [], 27184, problem, [], "Tab", approval, invitation, "123456", "", "", "");

    private static void Steps()
    {
        var memory = new ConnectionMemory();
        var starting = new HostEvent("preparing", Starting: true);
        Equal(Status(starting, memory), new(Step.Waiting, "Str.Waiting", "Str.WaitingHint"));
        Equal(Status(starting, memory, Wifi).Hint, "Str.WaitingWifiHint");
        Equal(Status(new("waiting", Detail: "unlock"), memory).Hint, "unlock");
        Equal(Status(starting, memory, Wifi, Sharing(problem: "no network")).Hint, "no network");
        Equal(Status(starting, memory, Wifi, Sharing(invitation: "code")).Step, Step.Pairing);
        Equal(Status(starting, memory, Wifi, Sharing(approval: "id")).Step, Step.Asking);
        Equal(Status(new("preparing"), memory).Step, Step.Connecting);
        Equal(Status(Live, memory), new(Step.Live, "Str.LiveRight", "", "Str.UsbCable, 1920×1200, 60 fps"));
        Equal(Status(Live, memory, Usb with { Mode = "mirror" }).Title, "Str.LiveMirror");
        Equal(Status(Live with { Congested = true }, memory, Wifi), new(Step.Live, "Str.WifiSlow", "", "Str.Wifi, 1920×1200, 60 fps", true));
        Equal(Status(Live with { Congested = true, Bitrate = 4 }, memory, Wifi).Congested, false);
        Equal(Status(new("paused"), memory, active: false).Step, Step.Paused);
        Equal(Status(new("error", Detail: "adb"), memory, active: false), new(Step.Failed, "Str.CheckConnection", "adb"));
        Equal((HostStatus.Priority(0, 0), HostStatus.Priority(0, 30), HostStatus.Priority(4, 30)), (18, 30, 8));
    }

    private static void LostTablet()
    {
        var memory = new ConnectionMemory();
        memory.Observe(Live);
        memory.Observe(new("streaming", Detail: "touch stopped"));
        Equal(Status(Live, memory).Hint, "touch stopped");
        memory.Observe(new("error", Detail: "closed"));
        memory.Observe(new("waiting"));
        Equal(Status(new("waiting"), memory), new(Step.Lost, "Str.Lost", "Str.CheckCable"));
        Equal(Status(new("waiting"), memory, Wifi).Hint, "Str.CheckWifi");
        memory.Observe(new("preparing"));
        memory.Observe(Live);
        memory.Observe(new("paused"));
        Equal(Status(new("waiting"), memory).Step, Step.Waiting);

        memory.Observe(new("error", Detail: "no encoder"));
        Equal(Status(new("waiting"), memory).Hint, "no encoder");
    }

    private static void Restart()
    {
        var memory = new ConnectionMemory();
        memory.Restart();
        Equal(Status(new("waiting"), memory).Step, Step.Waiting);
        memory.Observe(Live);
        memory.Restart();
        memory.Restart();
        memory.Observe(new("preparing", Starting: true));
        memory.Observe(new("waiting"));
        Equal(Status(new("waiting"), memory).Step, Step.Connecting);
        memory.RestartTookTooLong();
        Equal(Status(new("waiting"), memory).Step, Step.Waiting);
    }

    private static void Layout()
    {
        foreach (var step in Enum.GetValues<Step>())
            foreach (var side in new[] { "left", "right", "above", "below" })
            {
                var layout = DeskLayout.Place(step, "extend", side);
                Equal(layout.Drop(layout.Tablet), side);
                Inside(layout.Tablet, DeskLayout.TabletWidth, DeskLayout.TabletHeight);
                Inside(layout.Computer, DeskLayout.ComputerWidth, DeskLayout.ComputerHeight);
                Inside(DeskLayout.Place(step, "mirror", side).Tablet, DeskLayout.TabletWidth, DeskLayout.TabletHeight);
                Equal(layout.Drop(layout.Computer), null);
            }
        double Away(Step step) => DeskLayout.Place(step, "extend", "right") is var l ? l.Tablet.X - l.Computer.X : 0;
        if (!(Away(Step.Live) < Away(Step.Paused) && Away(Step.Paused) < Away(Step.Connecting) && Away(Step.Connecting) < Away(Step.Lost)))
            throw new InvalidOperationException("Distance doesn't follow the connection");
        Equal(DeskLayout.Place(Step.Live, "extend", "below").Stand, false);
    }

    private static void Inside(Spot center, double width, double height)
    {
        if (center.X < width / 2 || center.X > DeskLayout.Width - width / 2 || center.Y < height / 2 || center.Y > DeskLayout.Height - height / 2)
            throw new InvalidOperationException($"{center} is outside the picture");
    }

    private static void Equal<T>(T actual, T expected)
    {
        if (!Equals(actual, expected))
            throw new InvalidOperationException($"Expected {expected}, got {actual}");
    }
}
