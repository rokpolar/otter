using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;
using Otter.Sidecar.Services;

namespace Otter.Sidecar.Views;

public partial class SidecarView : UserControl, IAsyncDisposable
{
    private readonly HostBridge _host = new();
    private readonly DispatcherTimer _changes = new() { Interval = TimeSpan.FromMilliseconds(350) };
    private readonly SidecarSettingsStore _settings = new();
    private bool _ready;
    private bool _active;
    private bool _disposed;

    public SidecarView()
    {
        Resources.MergedDictionaries.Add(Strings.Dictionary);
        InitializeComponent();
        LoadSettings();
        _ready = true;
        UpdateMode();
        _host.Changed += value => Dispatcher.BeginInvoke(() => Apply(value));
        _changes.Tick += ApplyPendingSettings;
    }

    private static string SelectedTag(ComboBox box) => (string)((ComboBoxItem)box.SelectedItem).Tag;

    private SidecarOptions CurrentOptions() => new(
        SelectedTag(Mode),
        SelectedTag(Position),
        SelectedTag(Resolution),
        int.Parse(SelectedTag(Fps)),
        int.Parse(SelectedTag(Bitrate)),
        InputEnabled.IsChecked == true,
        new TransportOptions(UseWifi.IsChecked == true ? "wifi" : "usb"));

    private async void ApplyPendingSettings(object? sender, EventArgs e)
    {
        _changes.Stop();
        if (_active)
            await _host.StartAsync(CurrentOptions());
    }

    private void LoadSettings()
    {
        var options = _settings.Load();
        SelectByTag(Mode, options.Mode);
        SelectByTag(Position, options.Position);
        SelectByTag(Resolution, options.Resolution);
        SelectByTag(Fps, options.Fps.ToString());
        SelectByTag(Bitrate, options.Bitrate.ToString());
        InputEnabled.IsChecked = options.InputEnabled;
        UseWifi.IsChecked = options.Transport?.Kind == "wifi";
    }

    private static void SelectByTag(ComboBox box, string value)
    {
        foreach (ComboBoxItem item in box.Items)
            if ((string)item.Tag == value)
            {
                box.SelectedItem = item;
                return;
            }
    }

    private void SettingsChanged(object sender, RoutedEventArgs e)
    {
        if (!_ready || _disposed)
            return;
        UpdateMode();
        if (!_settings.Save(CurrentOptions()))
            StatusDetail.Text = Strings.Get("Str.SaveFailed");
        if (_active)
        {
            StatusTitle.Text = Strings.Get("Str.Preparing");
            StatusDetail.Text = Strings.Get("Str.Applying");
            Preparation.Visibility = Visibility.Visible;
            _changes.Stop();
            _changes.Start();
        }
    }

    private void UpdateMode()
    {
        var extend = SelectedTag(Mode) == "extend";
        Arrangement.Visibility = extend ? Visibility.Visible : Visibility.Collapsed;
        ModeHint.Text = extend
            ? Strings.Get("Str.ExtendHint")
            : Strings.Get("Str.MirrorHint");
    }

    private async void ToggleSession(object sender, RoutedEventArgs e)
    {
        _changes.Stop();
        _active = !_active;
        ToggleButton.Content = Strings.Get(_active ? "Str.Pause" : "Str.Resume");
        if (_active)
            await _host.StartAsync(CurrentOptions());
        else
            await _host.PauseAsync();
    }

    private void Apply(HostEvent value)
    {
        if (_disposed)
            return;
        if (value.Wifi is { } wifi) { ShowWifi(wifi); return; }
        if (value.State == "error" && (value.Detail == Strings.Get("Str.HostExited") ||
            value.Detail == Strings.Get("Str.HostClosed")))
        {
            ClearCode();
            _wifi = null;
            Sharing.IsChecked = false;
            WifiPanel.Visibility = Visibility.Collapsed;
        }
        LowerQuality.Visibility = Visible(value.Congested && value.Bitrate > 4);
        if (value.Active.HasValue)
            _active = value.Active.Value;
        StatusTitle.Text = value.Title;
        StatusDetail.Text = value.Detail;
        ToggleButton.Content = Strings.Get(_active ? "Str.Pause" : "Str.Resume");
        Preparation.Visibility = value.State == "preparing" ? Visibility.Visible : Visibility.Collapsed;
        Statistics.Visibility = value.Width > 0 ? Visibility.Visible : Visibility.Collapsed;
        if (value.Width > 0)
            Statistics.Text = $"{value.Width} × {value.Height}  ·  {value.MeasuredFps} fps  ·  {value.Bitrate} Mbps";
    }

    public string DiagnosticsText() => DiagnosticsReport.Build(CurrentOptions(), _host.Log.Lines());

    private void CopyDiagnostics(object sender, RoutedEventArgs e)
    {
        try
        {
            Clipboard.SetText(DiagnosticsText());
            CopyDiagnosticsButton.Content = Strings.Get("Str.DiagnosticsCopied");
        }
        catch (System.Runtime.InteropServices.ExternalException error)
        {
            StatusDetail.Text = Strings.Format("Str.OpenFailed", error.Message);
        }
    }

    private void OpenDisplays(object sender, RoutedEventArgs e) => OpenExternal("ms-settings:display");

    private void OpenGuide(object sender, RoutedEventArgs e) =>
        OpenExternal(Path.Combine(AppContext.BaseDirectory, "SidecarRuntime", "SIDECAR-HOSTS.md"));

    private void OpenExternal(string target)
    {
        try
        {
            Process.Start(new ProcessStartInfo(target) { UseShellExecute = true });
        }
        catch (Exception error) when (error is IOException or System.ComponentModel.Win32Exception)
        {
            StatusDetail.Text = Strings.Format("Str.OpenFailed", error.Message);
        }
    }

    public async ValueTask DisposeAsync()
    {
        ClearCode();
        _disposed = true;
        _changes.Stop();
        await _host.DisposeAsync();
    }
}
