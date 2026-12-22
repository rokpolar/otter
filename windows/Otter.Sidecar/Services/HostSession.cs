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
    private readonly HostBridge _host = new();
    private readonly SidecarSettingsStore _store = new();
    private readonly ConnectionMemory _memory = new();
    private readonly DispatcherTimer _debounce;
    private readonly DispatcherTimer _restartLimit;
    private readonly DispatcherTimer _relaunch;
    private HostEvent _latest = new("preparing", Starting: true);
    private HostEvent? _video;
    private bool _codeWanted;
    private bool _sharingRequested;
    private bool _disposed;
    private string? _copiedCode;
    private string _network = "";

    public HostSession()
    {
        Options = _store.Load();
        Strings.Use(Options.Language);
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

    public HostStatus Status =>
        HostStatus.From(_latest, Active, Wifi, _memory, Options, _video, Strings.Get);

    public void Start()
    {
        Active = true;
        _memory.Reset();
        _latest = new HostEvent("preparing", Starting: true);
        _ = StartHostAsync();
        Changed?.Invoke();
    }

    public void Pause()
    {
        _debounce.Stop();
        _codeWanted = false;
        Active = false;
        _ = _host.PauseAsync();
    }

    /// <summary>Saves the settings and, while connected, reconnects with them.</summary>
    public void Update(SidecarOptions options)
    {
        if (_disposed || options == Options)
            return;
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
        _sharingRequested = _codeWanted = false;
        SetTransport("usb");
        _ = _host.WifiAsync("sharing", false);
    }

    /// <summary>A code is for connecting over Wi-Fi, so it also makes Wi-Fi the connection method.</summary>
    public void CreateCode()
    {
        _codeWanted = true;
        SetTransport("wifi");
        if (!Active)
            Start();
        InviteWhenReady();
        Changed?.Invoke();
    }

    public void CancelCode() => Send("cancel");

    public void Decide(bool allow) => Send(allow ? "approve" : "decline", Wifi?.Approval);

    public void Send(string action, object? value = null) => _ = _host.WifiAsync(action, value);

    public string DiagnosticsText() => DiagnosticsReport.Build(Options, _host.Log.Lines());

    /// <summary>False when another app is holding the clipboard.</summary>
    public bool CopyDiagnostics() => TryCopy(DiagnosticsText());

    public bool CopyCode()
    {
        if (Wifi is not { Invitation.Length: > 0 } wifi || !TryCopy(wifi.Invitation))
            return false;
        _copiedCode = wifi.Invitation;
        return true;
    }

    public async ValueTask DisposeAsync()
    {
        ForgetCopiedCode();
        _disposed = true;
        _debounce.Stop();
        _restartLimit.Stop();
        _relaunch.Stop();
        await _host.DisposeAsync().ConfigureAwait(false);
    }

    /// <summary>Gives the new process what the old one kept in memory: the network, sharing, an open code and
    /// the connection. The host runs commands in the order they are sent, so nothing here waits.</summary>
    private void RelaunchHost()
    {
        var sharing = _sharingRequested;
        _codeWanted |= Wifi?.Invitation.Length > 0;
        ForgetCopiedCode();
        Wifi = null;
        _sharingRequested = false;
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
        if (OverWifi)
            await EnsureSharingAsync();
        if (Active)
            await _host.StartAsync(Options);
    }

    /// <summary>Once per host process: asking again would close the open code and the connection.</summary>
    private Task EnsureSharingAsync()
    {
        if (_sharingRequested)
            return Task.CompletedTask;
        _sharingRequested = true;
        return _host.WifiAsync("sharing", true);
    }

    private void Apply(HostEvent value)
    {
        if (_disposed)
            return;
        if (value.Wifi is { } wifi)
        {
            if (_copiedCode != null && wifi.Invitation != _copiedCode)
                ForgetCopiedCode();
            Wifi = wifi;
            _network = wifi.Interface;
            InviteWhenReady();
        }
        else
        {
            if (value.ProcessEnded)
            {
                ForgetCopiedCode();
                Wifi = null;
                _sharingRequested = false;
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
        if (!_codeWanted || Wifi is not { Port: > 0 })
            return;
        _codeWanted = false;
        Send("invite");
    }

    private static bool TryCopy(string text)
    {
        try
        {
            Clipboard.SetText(text);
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
