using System.Diagnostics;
using System.IO;
using System.Windows.Threading;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Otter.Sidecar.Models;
using Otter.Sidecar.Services;
using Otter.Sidecar.Views;

namespace Otter.Sidecar.Tests;

[TestClass]
public sealed class SessionTests
{
    private sealed class FakeHost : IHostBridge
    {
        public event Action<HostEvent>? Changed { add { } remove { } }
        public DiagnosticsLog Log { get; } = new();
        public List<string> Commands { get; } = [];
        public bool Available = true;

        public Task<bool> StartAsync(SidecarOptions options) => WifiAsync("start");
        public Task<bool> PauseAsync() => WifiAsync("pause");
        public Task StopAsync() => Task.CompletedTask;
        public ValueTask DisposeAsync() => ValueTask.CompletedTask;

        public Task<bool> WifiAsync(string action, object? value = null)
        {
            Commands.Add(action);
            return Task.FromResult(Available);
        }
    }

    private readonly FakeHost _host = new();
    private readonly DirectoryInfo _folder = Directory.CreateTempSubdirectory();
    private HostSession _session = null!;
    private static readonly WifiStatus Ready = new(true, "", [], [], 1234, "", [], "", "", "", "", "", "", "");

    [TestInitialize]
    public void Setup() => _session = new HostSession(_host, new SidecarSettingsStore(_folder.FullName));

    [TestCleanup]
    public async Task Cleanup()
    {
        await _session.DisposeAsync();
        _folder.Delete(true);
    }

    [TestMethod]
    public void CancelOnlyRestoresTemporaryWifi()
    {
        _session.CreateCode();
        Assert.IsTrue(_session.OverWifi);
        _session.CancelCode();
        Assert.IsFalse(_session.OverWifi);
        _session.SetTransport("wifi");
        _session.CreateCode();
        _session.CancelCode();
        Assert.IsTrue(_session.OverWifi);
    }

    [DataTestMethod]
    [DataRow("expired", false)]
    [DataRow("approved", true)]
    [DataRow("connected", true)]
    [DataRow("explicit", true)]
    public void InvitationEnds(string reason, bool expectWifi)
    {
        _session.CreateCode();
        _session.Apply(new(Wifi: Ready));
        Assert.AreEqual("invite", _host.Commands.Last());
        _session.Apply(new(Wifi: Ready with { Invitation = "code", Expires = DateTimeOffset.UtcNow.ToUnixTimeSeconds() + 120 }));
        switch (reason)
        {
            case "approved":
                _session.Apply(new(Wifi: Ready with { Approval = "id" }));
                _session.Decide(true);
                _session.Apply(new(Wifi: Ready with { Peers = [new("id", "Tablet")] }));
                break;
            case "connected": _session.Apply(new(Wifi: Ready with { ActivePeer = "id" })); break;
            case "explicit": _session.SetTransport("wifi"); break;
        }
        _session.Apply(new(Wifi: Ready));
        Assert.AreEqual(expectWifi, _session.OverWifi);
    }

    [TestMethod]
    public void DeclineRestoresUsbImmediately()
    {
        _session.CreateCode();
        _session.Apply(new(Wifi: Ready with { Approval = "id" }));
        _session.Decide(false);
        Assert.AreEqual("decline", _host.Commands.Last());
        Assert.IsFalse(_session.OverWifi);
        Assert.AreEqual(Step.Waiting, _session.Describe(key => key).Step);
    }

    [DataTestMethod]
    [DataRow("problem")]
    [DataRow("expired")]
    [DataRow("send")]
    public void ApprovalFailureRestoresUsb(string reason)
    {
        _session.CreateCode();
        var pending = Ready with { Invitation = "code", Approval = "id" };
        _session.Apply(new(Wifi: pending));
        _host.Available = reason != "send";
        _session.Decide(true);
        if (_host.Available)
        {
            _session.Apply(new(Wifi: pending));
            Assert.IsTrue(_session.OverWifi);
            _session.Apply(new(Wifi: reason == "problem" ? Ready with { Problem = "save failed" } : Ready));
        }
        Assert.IsFalse(_session.OverWifi);
    }

    [DataTestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public void DiscoveryWarningAllowsManualPairingAndApproval(bool warningBeforeRequest)
    {
        var warning = Ready with { Pairable = true, Problem = "discovery failed" };
        Assert.IsFalse(warning.NeedsRetry);
        if (warningBeforeRequest)
            _session.Apply(new(Wifi: warning));
        _session.CreateCode();
        if (!warningBeforeRequest)
            _session.Apply(new(Wifi: warning));
        CollectionAssert.AreEqual(new[] { "sharing", "invite" }, _host.Commands);
        Assert.AreEqual(Step.Waiting, _session.Describe(key => key).Step);
        Assert.AreEqual(warning.Problem, _session.Describe(key => key).Hint);

        var code = warning with { Invitation = "code", PinCode = "123456" };
        _session.Apply(new(Wifi: code));
        Assert.AreEqual(Step.Pairing, _session.Describe(key => key).Step);
        Assert.AreEqual(warning.Problem, _session.Describe(key => key).Hint);
        var pending = code with { Approval = "id" };
        _session.Apply(new(Wifi: pending));
        Assert.AreEqual(Step.Asking, _session.Describe(key => key).Step);
        StringAssert.Contains(_session.Describe(key => key).Hint, warning.Problem);
        _session.Decide(true);
        _session.Apply(new(Wifi: pending));
        Assert.IsTrue(_session.OverWifi);
        Assert.AreEqual(Step.Asking, _session.Describe(key => key).Step);
        _session.Apply(new(Wifi: warning with { Peers = [new("id", "Tablet")] }));
        Assert.IsTrue(_session.OverWifi);
    }

    [DataTestMethod]
    [DataRow(1234, false)]
    [DataRow(0, true)]
    public void RetryRebindsBeforeInviting(int port, bool pairable)
    {
        _session.CreateCode();
        var unavailable = Ready with { Port = port, Pairable = pairable };
        Assert.IsTrue(unavailable.NeedsRetry);
        _session.Apply(new(Wifi: unavailable));
        Assert.IsFalse(_session.PreparingCode);
        Assert.AreEqual(Step.Failed, _session.Describe(key => key).Step);
        _session.Retry();
        CollectionAssert.AreEqual(new[] { "sharing", "sharing", "start", "status" }, _host.Commands);
        _session.Apply(new(Wifi: Ready));
        Assert.AreEqual("invite", _host.Commands.Last());
    }

    [TestMethod]
    public void PairableDefaultsToPortForLegacyHost()
    {
        var wire = new System.Text.Json.JsonSerializerOptions { PropertyNameCaseInsensitive = true };
        WifiStatus Read(string json) => System.Text.Json.JsonSerializer.Deserialize<WifiStatus>(json, wire)!;
        Assert.AreEqual(true, Read("""{"port":1234}""").Pairable);
        Assert.AreEqual(false, Read("""{"port":0}""").Pairable);
        Assert.AreEqual(false, Read("""{"port":1234,"pairable":false}""").Pairable);
    }

    [TestMethod]
    public void NewProcessCanRestartGenerationCounter()
    {
        _session.Apply(new("streaming", Generation: 7));
        _session.SetTransport("wifi");
        _session.Apply(new("error", Active: false) { ProcessEnded = true });
        Assert.IsFalse(_session.Active);
        _session.Retry();
        _session.Apply(new("streaming", Generation: 1));
        Assert.AreEqual(Step.Live, _session.Describe(key => key).Step);
    }

    [TestMethod]
    public void OldErrorCannotStopTransportSwitch()
    {
        var old = System.Text.Json.JsonSerializer.Deserialize<HostEvent>(
            """{"state":"error","generation":7,"active":false,"detail":"USB"}""")!;
        Assert.AreEqual(7L, old.Generation);
        _session.Apply(new("streaming", Generation: 7));
        _session.SetTransport("wifi");
        _session.Apply(old);
        _session.Apply(old with { Generation = null });
        Assert.IsTrue(_session.Active);
        Assert.AreEqual(Step.Waiting, _session.Describe(key => key).Step);
        var frame = new DispatcherFrame();
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(25) };
        var elapsed = Stopwatch.StartNew();
        timer.Tick += (_, _) => frame.Continue = !_host.Commands.Contains("start") && elapsed.Elapsed.TotalSeconds < 2;
        timer.Start();
        try { Dispatcher.PushFrame(frame); }
        finally { timer.Stop(); }
        CollectionAssert.Contains(_host.Commands, "start");
        _session.Apply(old);
        Assert.IsTrue(_session.Active);
        _session.Apply(new("waiting", Generation: 8));
        _session.Apply(old);
        Assert.IsTrue(_session.Active);
        _session.Apply(old with { Generation = 8 });
        Assert.IsFalse(_session.Active);
    }

    [TestMethod]
    public void LocalDeadlineCancelsWithoutAnotherHostEvent()
    {
        _session.CreateCode();
        _session.Apply(new(Wifi: Ready with { Invitation = "code", Expires = DateTimeOffset.UtcNow.ToUnixTimeSeconds() - 1 }));
        var frame = new DispatcherFrame();
        var limit = new DispatcherTimer { Interval = TimeSpan.FromSeconds(2) };
        limit.Tick += (_, _) => frame.Continue = false;
        _session.Changed += () => { if (!_session.OverWifi) frame.Continue = false; };
        limit.Start();
        try { Dispatcher.PushFrame(frame); }
        finally { limit.Stop(); }
        Assert.IsFalse(_session.OverWifi);
        Assert.AreEqual("cancel", _host.Commands.Last());
    }

    [TestMethod]
    public void RetryAndToggleAfterLaunchFailure()
    {
        _host.Available = false;
        _session.SetTransport("wifi");
        _host.Available = true;
        _session.Start();
        _session.SetSharing(true);
        _session.SetSharing(false);
        _session.SetSharing(true);
        CollectionAssert.AreEqual(new[] { "sharing", "sharing", "start", "sharing", "sharing" }, _host.Commands);
    }

    [TestMethod]
    public void ProcessExitRequiresFreshSharing()
    {
        _session.SetTransport("wifi");
        _session.Apply(new("error", Active: false) { ProcessEnded = true });
        _session.Start();
        CollectionAssert.AreEqual(new[] { "sharing", "sharing", "start" }, _host.Commands);
    }

    [TestMethod]
    public void WifiProblemReleasesButtonAndOverridesOldError()
    {
        _session.CreateCode();
        Assert.IsTrue(_session.PreparingCode);
        _session.Apply(new("error", Detail: "old"));
        _session.Apply(new(Wifi: Ready with { Port = 0, Problem = "no network" }));
        Assert.IsFalse(_session.PreparingCode);
        Assert.AreEqual("no network", _session.Describe(key => key).Hint);
        Assert.IsFalse(_host.Commands.Contains("invite"));
        _session.CreateCode();
        CollectionAssert.AreEqual(new[] { "sharing", "sharing", "status" }, _host.Commands);
        _session.Apply(new(Wifi: Ready));
        Assert.AreEqual("invite", _host.Commands.Last());
        Assert.IsFalse(_session.PreparingCode);
    }

    [TestMethod]
    public void ChangingMethodForgetsLiveConnection()
    {
        _session.Apply(new("streaming", Width: 1920, Bitrate: 30));
        _session.SetTransport("wifi");
        _session.Apply(new("streaming", Width: 1920, Bitrate: 30));
        Assert.AreEqual(Step.Waiting, _session.Describe(key => key).Step);
        Assert.AreEqual(18, _session.Priority);
    }

    [TestMethod]
    public void PriorityKeepsManualFrameRate()
    {
        _session.Update(new(Bitrate: 4, Fps: 30));
        Assert.AreEqual(0, _session.Priority);
        _session.Prioritize(8);
        Assert.AreEqual(30, _session.Options.Fps);
        _session.Update(new(Bitrate: 8, Fps: 30));
        _session.Prioritize(18);
        Assert.AreEqual(30, _session.Options.Fps);
    }

    [DataTestMethod]
    [DataRow(0)]
    [DataRow(60)]
    public void PriorityRestoresFrameRateOnlyAfterLowerQuality(int fps)
    {
        _session.Update(new(Bitrate: 18, Fps: fps));
        _session.LowerQuality();
        Assert.AreEqual(30, _session.Options.Fps);
        Assert.AreEqual(4, _session.Options.Bitrate);
        _session.Prioritize(8);
        Assert.AreEqual(fps, _session.Options.Fps);
        _session.LowerQuality();
        _session.Update(_session.Options with { Bitrate = 18 });
        _session.Prioritize(8);
        Assert.AreEqual(30, _session.Options.Fps);
    }

    [TestMethod]
    public async Task DetachedReaderFailureDoesNotReportHostClosed()
    {
        await using var bridge = new HostBridge();
        using var detached = new Process();
        var events = new List<HostEvent>();
        bridge.Changed += events.Add;
        await bridge.ReadEventsAsync(detached);
        Assert.AreEqual(0, events.Count);
        Assert.AreEqual(TimeSpan.FromSeconds(20), bridge.StopTimeout);
        HostBridge.Kill(detached);
    }

    [DataTestMethod]
    [DataRow(1.0)]
    [DataRow(1.25)]
    [DataRow(2.0)]
    public void QrPixelsAlignWithModules(double scale)
    {
        var code = "otter-pair:" + new string('a', 550);
        using var encoder = new QRCoder.QRCodeGenerator();
        using var qr = encoder.CreateQrCode(code, QRCoder.QRCodeGenerator.ECCLevel.L);
        var image = SidecarView.Picture(code, scale);
        Assert.IsTrue(image.PixelWidth >= 200 * scale);
        Assert.AreEqual(0, image.PixelWidth % qr.ModuleMatrix.Count);
        Assert.IsTrue(image.PixelWidth / qr.ModuleMatrix.Count >= 2);
    }
}
