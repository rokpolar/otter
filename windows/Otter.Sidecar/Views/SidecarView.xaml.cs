using System.Windows;
using System.Windows.Automation.Peers;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;
using Otter.Sidecar.Services;
using QRCoder;

namespace Otter.Sidecar.Views;

/// <summary>The main window: the desk, one sentence, one button, and the two choices people change often.</summary>
public partial class SidecarView : UserControl, IAsyncDisposable
{
    private readonly HostSession _session = new();
    private readonly DispatcherTimer _clock = new() { Interval = TimeSpan.FromSeconds(1) };
    private SettingsWindow? _settings;
    private Step? _shown;
    private string _code = "";
    private bool _refreshing;

    public SidecarView()
    {
        Resources.MergedDictionaries.Add(Strings.Dictionary);
        InitializeComponent();
        Desk.Arranged += (mode, side) => _session.Update(_session.Options with { Mode = mode, Position = side });
        _clock.Tick += (_, _) => ShowTimeLeft();
        _session.Changed += Refresh;
        Refresh();
        Loaded += StartOnce;
    }

    public string DiagnosticsText() => _session.DiagnosticsText();

    public async ValueTask DisposeAsync()
    {
        _clock.Stop();
        _settings?.Close();
        await _session.DisposeAsync().ConfigureAwait(false);
    }

    private void StartOnce(object sender, RoutedEventArgs e)
    {
        Loaded -= StartOnce;
        _session.Start();
    }

    private void Refresh()
    {
        var status = _session.Status;
        var options = _session.Options;
        var changed = _shown != status.Step;
        _shown = status.Step;

        Desk.Show(status.Step, options.Mode, options.Position, _session.OverWifi);
        ShowCode(status.Step == Step.Pairing ? _session.Wifi : null);
        Say(StatusTitle, status.Title);
        Say(StatusDetail, _session.SaveFailed ? Strings.Get("Str.SaveFailed") : status.Hint);
        Say(Facts, status.Facts);

        void Only(Button button, params Step[] steps) =>
            button.Visibility = steps.Contains(status.Step) ? Visibility.Visible : Visibility.Collapsed;
        Only(CreateCode, Step.Waiting);
        CreateCode.IsEnabled = !_session.PreparingCode;
        Only(CopyCode, Step.Pairing);
        Only(CancelCode, Step.Pairing);
        Only(Decline, Step.Asking);
        Only(Allow, Step.Asking);
        Only(CancelConnecting, Step.Connecting);
        Only(Pause, Step.Live);
        LowerQuality.Visibility = status.Congested ? Visibility.Visible : Visibility.Collapsed;
        Only(Resume, Step.Paused);
        Only(CopyDiagnosticsButton, Step.Lost, Step.Failed);
        Only(Retry, Step.Failed);
        if (changed)
        {
            CopyCode.SetResourceReference(ContentProperty, "Str.Copy");
            CopyDiagnosticsButton.SetResourceReference(ContentProperty, "Str.CopyDiagnostics");
        }
        // A tablet waiting for an answer needs the window.
        if (changed && status.Step == Step.Asking && Window.GetWindow(this) is { } window)
        {
            if (window.WindowState == WindowState.Minimized)
                window.WindowState = WindowState.Normal;
            window.Activate();
        }

        _refreshing = true;
        (options.Mode == "mirror" ? ModeMirror : ModeExtend).IsChecked = true;
        (_session.Priority switch { 8 => PriorityPen, 30 => PrioritySharp, _ => PriorityBalance }).IsChecked = true;
        _refreshing = false;
    }

    /// <summary>Changes a line only when it differs, so a screen reader hears each sentence once.</summary>
    private static void Say(TextBlock line, string text)
    {
        line.Visibility = text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        if (line.Text == text)
            return;
        line.Text = text;
        if (AutomationPeer.ListenerExists(AutomationEvents.LiveRegionChanged))
            UIElementAutomationPeer.CreatePeerForElement(line)?.RaiseAutomationEvent(AutomationEvents.LiveRegionChanged);
    }

    private void ShowCode(WifiStatus? wifi)
    {
        PairingPanel.Visibility = wifi != null ? Visibility.Visible : Visibility.Collapsed;
        Desk.Visibility = wifi != null ? Visibility.Collapsed : Visibility.Visible;
        _clock.IsEnabled = wifi != null;
        var code = wifi?.Invitation ?? "";
        if (code == _code)
            return;
        _code = code;
        PairPin.Text = wifi?.PinCode.Insert(3, " ") ?? "";
        Qr.Source = wifi != null ? Picture(code) : null;
        ShowTimeLeft();
    }

    private void ShowTimeLeft()
    {
        var left = Math.Max(0, (_session.Wifi?.Expires ?? 0) - DateTimeOffset.UtcNow.ToUnixTimeSeconds());
        TimeLeft.Text = left >= 60
            ? Strings.Format("Str.MinutesLeft", left / 60, left % 60) : Strings.Format("Str.SecondsLeft", left);
    }

    private static BitmapSource Picture(string text)
    {
        using var generator = new QRCodeGenerator();
        using var qr = generator.CreateQrCode(text, QRCodeGenerator.ECCLevel.M);
        int size = qr.ModuleMatrix.Count;
        var pixels = new byte[size * size];
        for (int y = 0; y < size; y++)
            for (int x = 0; x < size; x++)
                pixels[y * size + x] = qr.ModuleMatrix[y][x] ? (byte)0 : (byte)255;
        return BitmapSource.Create(size, size, 96, 96, PixelFormats.Gray8, null, pixels, size);
    }

    private void CreateCodeClicked(object sender, RoutedEventArgs e) => _session.CreateCode();
    private void CancelCodeClicked(object sender, RoutedEventArgs e) => _session.CancelCode();
    private void AllowClicked(object sender, RoutedEventArgs e) => _session.Decide(true);
    private void DeclineClicked(object sender, RoutedEventArgs e) => _session.Decide(false);
    private void PauseClicked(object sender, RoutedEventArgs e) => _session.Pause();
    private void ResumeClicked(object sender, RoutedEventArgs e) => _session.Start();

    private void LowerQualityClicked(object sender, RoutedEventArgs e) =>
        _session.Update(_session.Options with { Bitrate = 4, Fps = 30 });

    private void CopyCodeClicked(object sender, RoutedEventArgs e)
    {
        if (_session.CopyCode())
            CopyCode.SetResourceReference(ContentProperty, "Str.Copied");
    }

    private void CopyDiagnosticsClicked(object sender, RoutedEventArgs e)
    {
        if (_session.CopyDiagnostics())
            CopyDiagnosticsButton.SetResourceReference(ContentProperty, "Str.Copied");
    }

    private void ModeChosen(object sender, RoutedEventArgs e)
    {
        if (!_refreshing)
            _session.Update(_session.Options with { Mode = (string)((RadioButton)sender).Tag });
    }

    private void PriorityChosen(object sender, RoutedEventArgs e)
    {
        if (!_refreshing)
            _session.Update(_session.Options with { Bitrate = int.Parse((string)((RadioButton)sender).Tag) });
    }

    private void OpenSettings(object sender, RoutedEventArgs e)
    {
        if (_settings == null)
        {
            _settings = new SettingsWindow(_session) { Owner = Window.GetWindow(this) };
            _settings.Closed += (_, _) => _settings = null;
            _settings.Show();
        }
        _settings.Activate();
    }
}
