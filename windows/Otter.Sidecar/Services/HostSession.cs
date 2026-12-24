using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Threading;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;

namespace Otter.Sidecar.Services;

/// <summary>The settings and the connection that the main window and the settings window share.</summary>
public sealed class HostSession : IAsyncDisposable
{
    private readonly Dispatcher _dispatcher = Dispatcher.CurrentDispatcher;
    private readonly IHostBridge _host;
    private readonly SidecarSettingsStore _store;
    private readonly ConnectionMemory _memory = new();
    private readonly DispatcherTimer _debounce;
    private readonly DispatcherTimer _restartLimit;
    private readonly DispatcherTimer _relaunch;
    private readonly DispatcherTimer _expiry;
    private HostEvent _latest = new("preparing", Starting: true);
    private HostEvent? _video;
    private bool _codeWanted;
    private bool _switchingTransport;
    private long? _generation;
    private long? _retiredGeneration;
    private Task<bool>? _sharingRequested;
    private bool _returnToUsb;
    private int? _peersBeforeApproval;
    private int? _fpsBeforeReduction;
    private bool _disposed;
    private string? _copiedCode;
    private string _network = "";

    public HostSession() : this(new HostBridge(), new SidecarSettingsStore()) => Strings.Use(Options.Language);

    internal HostSession(IHostBridge host, SidecarSettingsStore store)
    {
        _host = host;
        _store = store;
        Options = _store.Load();
        _expiry = Timer(120000, CancelCode);
        _debounce = Timer(350, () => { _memory.Restart(); _ = StartHostAsync(); });
        _restartLimit = Timer(8000, () => { _memory.RestartTookTooLong(); Changed?.Invoke(); });
        // Waits a moment: arrow keys in the language list choose every language they pass.
        _relaunch = Timer(350, RelaunchHost);
        _host.Changed += value => _dispatcher.BeginInvoke(() => Apply(value));
    }

    public event Action? Changed;

    public SidecarOptions Options { get; private set; }
    public WifiStatus? Wifi { get; private set; }
    public bool Active { get; private set; } = true;
    public bool SaveFailed { get; private set; }
    public bool OverWifi => Options.Transport?.Kind == "wifi";
    public int Priority => HostStatus.Priority(Options.Bitrate, _video?.Bitrate ?? 0);
    /// <summary>Why the picture on the tablet is smaller than one side asked for, while it is live.</summary>
    public string ResolutionNote => _video?.ResolutionNote ?? "";
    public bool PreparingCode => _codeWanted;

    public HostStatus Status => Describe(Strings.Get);

    internal HostStatus Describe(Func<string, string> text) =>
        HostStatus.From(_latest, Active, Wifi, _memory, Options, _video, text);

    public void Start()
    {
        _debounce.Stop();
        Active = true;
        _memory.Reset();
        _latest = new HostEvent("preparing", Starting: true);
        _ = StartHostAsync();
        Changed?.Invoke();
    }

    public void Retry()
    {
        var rebind = OverWifi && Wifi is { NeedsRetry: true };
        if (rebind)
        {
            _sharingRequested = null;
            _codeWanted = _returnToUsb;
        }
        Start();
        if (rebind)
            Send("status");
    }

    public void Pause()
    {
        _debounce.Stop();
        _switchingTransport = false;
        _codeWanted = false;
        Active = false;
        _ = _host.PauseAsync();
    }

    /// <summary>Saves the settings and, while connected, reconnects with them.</summary>
    public void Update(SidecarOptions options)
    {
        if (_disposed || options == Options)
            return;
        if (options.Fps != Options.Fps || options.Bitrate != Options.Bitrate)
            _fpsBeforeReduction = null;
        if ((options.Transport?.Kind ?? "usb") != (Options.Transport?.Kind ?? "usb"))
        {
            _switchingTransport = true;
            _memory.Reset();
            _video = null;
            _latest = new HostEvent("preparing", Starting: true);
        }
        Options = options;
        SaveFailed = !_store.Save(options);
        if (Active)
        {
            _memory.Restart();
            _restartLimit.Stop();
            _restartLimit.Start();
            _debounce.Stop();
            _debounce.Start();
        }
        Changed?.Invoke();
    }

    /// <summary>Switches the app's text at once and restarts the Python host, which reads its language when it starts.</summary>
    public void SetLanguage(string language)
    {
        if (_disposed || language == Options.Language)
            return;
        Options = Options with { Language = language };
        SaveFailed = !_store.Save(Options);
        var before = Strings.CurrentLanguage;
        Strings.Use(language);
        if (Strings.CurrentLanguage != before)
        {
            _relaunch.Stop();
            _relaunch.Start();
        }
        Changed?.Invoke();
    }

    /// <summary>Wi-Fi as the connection method needs this PC to accept Wi-Fi connections.</summary>
    public void SetTransport(string kind)
    {
        _returnToUsb = false;
        _peersBeforeApproval = null;
        if (kind == "wifi")
            _ = EnsureSharingAsync();
        Update(Options with { Transport = new TransportOptions(kind) });
    }

    public void SetSharing(bool on)
    {
        if (on)
        {
            _ = EnsureSharingAsync();
            return;
        }
        _sharingRequested = null;
        _codeWanted = false;
        _expiry.Stop();
        SetTransport("usb");
        _ = _host.WifiAsync("sharing", false);
    }

    /// <summary>A code is for connecting over Wi-Fi, so it also makes Wi-Fi the connection method.</summary>
    public void CreateCode()
    {
        // The host suppresses duplicate status events. Rebind a failed listener, then request
        // a fresh status so even an unchanged error releases the button.
        var retry = Wifi is { NeedsRetry: true };
        if (retry)
            _sharingRequested = null;
        _codeWanted = true;
        var returnToUsb = _returnToUsb || !OverWifi;
        SetTransport("wifi");
        _returnToUsb = returnToUsb;
        if (retry)
            Send("status");
        if (!Active)
            Start();
        InviteWhenReady();
        Changed?.Invoke();
    }

    public void CancelCode()
    {
        _expiry.Stop();
        _codeWanted = false;
        ForgetCopiedCode();
        Send("cancel");
        if (_returnToUsb)
            SetTransport("usb");
        else
            Changed?.Invoke();
    }

    public void Decide(bool allow)
    {
        _expiry.Stop();
        if (allow && _returnToUsb && Wifi is { } wifi)
        {
            _peersBeforeApproval = wifi.Peers.Length;
            _ = ApproveAsync(wifi);
            return;
        }
        Send(allow ? "approve" : "decline", Wifi?.Approval);
        if (_returnToUsb)
            SetTransport("usb");
    }

    private async Task ApproveAsync(WifiStatus wifi)
    {
        if (!await _host.WifiAsync("approve", wifi.Approval) && !_disposed &&
            _peersBeforeApproval != null && Wifi?.Approval == wifi.Approval)
            SetTransport("usb");
    }

    public void LowerQuality()
    {
        var fps = _fpsBeforeReduction ?? Options.Fps;
        Update(Options with { Bitrate = 4, Fps = 30 });
        _fpsBeforeReduction = fps;
    }

    public void Prioritize(int bitrate) =>
        Update(Options with { Bitrate = bitrate, Fps = _fpsBeforeReduction ?? Options.Fps });

    public void Send(string action, object? value = null) => _ = _host.WifiAsync(action, value);

    public string DiagnosticsText() => DiagnosticsReport.Build(Options, _host.Log.Lines());

    /// <summary>False when another app is holding the clipboard.</summary>
    public bool CopyDiagnostics() => TryCopy(DiagnosticsText());

    public bool CopyCode()
    {
        if (Wifi is not { Invitation.Length: > 0 } wifi || !TryCopy(wifi.Invitation, sensitive: true))
            return false;
        _copiedCode = wifi.Invitation;
        return true;
    }

    public async ValueTask DisposeAsync()
    {
        ForgetCopiedCode();
        _disposed = true;
        _expiry.Stop();
        _debounce.Stop();
        _restartLimit.Stop();
        _relaunch.Stop();
        await _host.DisposeAsync().ConfigureAwait(false);
    }

    /// <summary>Gives the new process what the old one kept in memory: the network, sharing, an open code and
    /// the connection. The host runs commands in the order they are sent, so nothing here waits.</summary>
    private void RelaunchHost()
    {
        var sharing = _sharingRequested != null;
        _expiry.Stop();
        _codeWanted |= Wifi?.Invitation.Length > 0;
        ForgetCopiedCode();
        Wifi = null;
        _generation = _retiredGeneration = null;
        _sharingRequested = null;
        _ = _host.StopAsync();
        Send("interface", _network);
        if (sharing)
            _ = EnsureSharingAsync();
        if (Active)
        {
            _debounce.Stop();
            _memory.Restart();
            _restartLimit.Stop();
            _restartLimit.Start();
            _latest = new HostEvent("preparing", Starting: true);
            _video = null;
            _ = StartHostAsync();
        }
        Changed?.Invoke();
    }

    private async Task StartHostAsync()
    {
        if (OverWifi && !await EnsureSharingAsync())
            return;
        if (Active && !_disposed)
        {
            if (_switchingTransport)
                _retiredGeneration = _generation;
            _switchingTransport = false;
            await _host.StartAsync(Options);
        }
    }

    /// <summary>Once per host process: asking again would close the open code and the connection.</summary>
    private async Task<bool> EnsureSharingAsync()
    {
        var request = _sharingRequested ??= _host.WifiAsync("sharing", true);
        var success = await request;
        if (!ReferenceEquals(request, _sharingRequested))
            return false;
        if (!success)
        {
            _sharingRequested = null;
            _codeWanted = false;
            Changed?.Invoke();
        }
        return success;
    }

    internal void Apply(HostEvent value)
    {
        if (_disposed)
            return;
        if (value.Wifi is { } wifi)
        {
            if (_copiedCode != null && wifi.Invitation != _copiedCode)
                ForgetCopiedCode();
            var previous = Wifi;
            Wifi = wifi;
            if (wifi.ActivePeer.Length > 0 || (_peersBeforeApproval is int count && wifi.Peers.Length > count))
            {
                _returnToUsb = false;
                _peersBeforeApproval = null;
                _expiry.Stop();
            }
            else if (_peersBeforeApproval != null)
            {
                // A discovery warning can persist throughout approval. A failed save clears the offer.
                if (wifi.NeedsRetry || (wifi.Invitation.Length == 0 && wifi.Approval.Length == 0))
                    SetTransport("usb");
            }
            else if (wifi.Invitation.Length > 0 &&
                (wifi.Invitation != previous?.Invitation || wifi.Expires != previous.Expires))
            {
                _expiry.Stop();
                var seconds = wifi.Expires > 0 ? wifi.Expires - DateTimeOffset.UtcNow.ToUnixTimeSeconds() : 120;
                _expiry.Interval = TimeSpan.FromSeconds(Math.Clamp(seconds, 0, 120));
                _expiry.Start();
            }
            else if (wifi.Invitation.Length == 0 && wifi.Approval.Length == 0 && _expiry.IsEnabled)
            {
                // The host can report expiry before our dispatcher timer fires.
                _expiry.Stop();
                if (_returnToUsb)
                    SetTransport("usb");
            }
            _network = wifi.Interface;
            InviteWhenReady();
            if (wifi.NeedsRetry)
                _codeWanted = false;
        }
        else
        {
            // The old session owns events through the debounce and can drain after start.
            if (!value.ProcessEnded)
            {
                if (value.Generation is long generation)
                {
                    if (generation < _generation || generation <= _retiredGeneration)
                        return;
                    _generation = generation;
                }
                if (_switchingTransport && value.State is "streaming" or "waiting" or "preparing" or "error")
                    return;
            }
            if (value.ProcessEnded)
            {
                _generation = _retiredGeneration = null;
                if (_peersBeforeApproval != null)
                    SetTransport("usb");
                _debounce.Stop();
                ForgetCopiedCode();
                Wifi = null;
                _sharingRequested = null;
                _expiry.Stop();
            }
            Active = value.Active ?? Active;
            _memory.Observe(value);
            _latest = value;
            if (value.Width > 0)
                _video = value;
            else if (value.State != "streaming")
                _video = null;
            if (!Active)
                _codeWanted = false;
        }
        Changed?.Invoke();
    }

    private void InviteWhenReady()
    {
        if (!_codeWanted || Wifi is not { NeedsRetry: false })
            return;
        _codeWanted = false;
        Send("invite");
    }

    private static bool TryCopy(string text, bool sensitive = false)
    {
        try
        {
            var data = new DataObject();
            data.SetText(text);
            if (sensitive)
            {
                data.SetData("CanIncludeInClipboardHistory", new System.IO.MemoryStream(new byte[4]));
                data.SetData("ExcludeClipboardContentFromMonitorProcessing", new System.IO.MemoryStream(new byte[4]));
            }
            Clipboard.SetDataObject(data, true);
            return true;
        }
        catch (ExternalException) { return false; }
    }

    private void ForgetCopiedCode()
    {
        try
        {
            if (_copiedCode != null && Clipboard.GetText() == _copiedCode)
                Clipboard.Clear();
        }
        catch (ExternalException) { }
        _copiedCode = null;
    }

    private static DispatcherTimer Timer(int milliseconds, Action action)
    {
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(milliseconds) };
        timer.Tick += (_, _) => { timer.Stop(); action(); };
        return timer;
    }
}
