using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;

namespace Otter.Features.Sidecar;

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
        InitializeComponent();
        LoadSettings();
        _ready = true;
        UpdateMode();
        _host.Changed += value => Dispatcher.BeginInvoke(() => Apply(value));
        _changes.Tick += ApplyPendingSettings;
    }

    private static string Value(ComboBox box) => (string)((ComboBoxItem)box.SelectedItem).Tag;
    private SidecarOptions Options() => new(
        Value(Mode), Value(Position), Value(Resolution),
        int.Parse(Value(Fps)), int.Parse(Value(Bitrate)), InputEnabled.IsChecked == true);

    private async void ApplyPendingSettings(object? sender, EventArgs e)
    {
        _changes.Stop();
        if (_active)
            await _host.SendAsync("start", Options());
    }

    private void LoadSettings()
    {
        var options = _settings.Load();
        Select(Mode, options.Mode);
        Select(Position, options.Position);
        Select(Resolution, options.Resolution);
        Select(Fps, options.Fps.ToString());
        Select(Bitrate, options.Bitrate.ToString());
        InputEnabled.IsChecked = options.InputEnabled;
    }

    private static void Select(ComboBox box, string value)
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
        if (!_settings.Save(Options()))
            StatusDetail.Text = "설정을 저장할 수 없어요. 이번 연결에는 적용됩니다.";
        if (_active)
        {
            StatusTitle.Text = "화면 공유 준비 중";
            StatusDetail.Text = "화면 설정을 적용하고 있어요…";
            Preparation.Visibility = Visibility.Visible;
            _changes.Stop();
            _changes.Start();
        }
    }

    private void UpdateMode()
    {
        var extend = Value(Mode) == "extend";
        Arrangement.Visibility = extend ? Visibility.Visible : Visibility.Collapsed;
        ModeHint.Text = extend
            ? "태블릿을 두 번째 디스플레이로 사용합니다. Windows에는 가상 디스플레이 드라이버가 필요합니다."
            : "컴퓨터의 기본 화면을 태블릿에 표시합니다. 터치와 펜으로 조작할 수 있습니다.";
    }

    private async void ToggleSession(object sender, RoutedEventArgs e)
    {
        _changes.Stop();
        _active = !_active;
        ToggleButton.Content = _active ? "일시 정지" : "다시 시작";
        await _host.SendAsync(_active ? "start" : "pause", _active ? Options() : null);
    }

    private void Apply(HostEvent value)
    {
        if (_disposed)
            return;
        if (value.Active.HasValue)
            _active = value.Active.Value;
        StatusTitle.Text = value.Title;
        StatusDetail.Text = value.Detail;
        ToggleButton.Content = _active ? "일시 정지" : "다시 시작";
        Preparation.Visibility = value.State == "preparing" ? Visibility.Visible : Visibility.Collapsed;
        Statistics.Visibility = value.Width > 0 ? Visibility.Visible : Visibility.Collapsed;
        if (value.Width > 0)
            Statistics.Text = $"{value.Width} × {value.Height}  ·  {value.MeasuredFps} fps  ·  {value.Bitrate} Mbps";
    }

    private void OpenDisplays(object sender, RoutedEventArgs e) => Open("ms-settings:display");
    private void OpenGuide(object sender, RoutedEventArgs e) => Open(Path.Combine(AppContext.BaseDirectory, "SidecarRuntime", "SIDECAR-HOSTS.md"));
    private void Open(string target)
    {
        try
        {
            Process.Start(new ProcessStartInfo(target) { UseShellExecute = true });
        }
        catch (Exception error) when (error is IOException or System.ComponentModel.Win32Exception)
        {
            StatusDetail.Text = "설정을 열 수 없어요. " + error.Message;
        }
    }

    public async ValueTask DisposeAsync()
    {
        _disposed = true;
        _changes.Stop();
        await _host.DisposeAsync();
    }
}
