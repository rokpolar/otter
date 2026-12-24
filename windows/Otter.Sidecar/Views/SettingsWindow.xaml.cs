using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;
using Otter.Sidecar.Services;

namespace Otter.Sidecar.Views;

/// <summary>Everything that isn't changed every day, on one page.</summary>
public partial class SettingsWindow : Window
{
    private readonly HostSession _session;
    private bool _refreshing = true;
    private WifiStatus? _listed;
    private string _language = Strings.CurrentLanguage;

    public SettingsWindow(HostSession session)
    {
        _session = session;
        InitializeComponent();
        foreach (var (code, name) in Languages.All)
            LanguageComboBox.Items.Add(new ComboBoxItem { Tag = code, Content = name });
        Height = Math.Min(Height, SystemParameters.WorkArea.Height - 40);
        _session.Changed += Refresh;
        Closed += (_, _) => _session.Changed -= Refresh;
        // The network list is empty until sharing is on or someone asks.
        _session.Send("status");
        Refresh();
    }

    private void Refresh()
    {
        _refreshing = true;
        var options = _session.Options;
        Pick(Method, options.Transport?.Kind ?? "usb");
        Pick(Resolution, options.Resolution);
        ResolutionRow.Note = _session.ResolutionNote;
        Pick(Fps, options.Fps.ToString());
        Pick(Bitrate, options.Bitrate.ToString());
        InputEnabled.IsChecked = options.InputEnabled;
        Pick(LanguageComboBox, options.Language);
        MethodRow.Note = _session.OverWifi ? "" : Strings.Get("Str.TurnOnDebugging");

        var wifi = _session.Wifi;
        var sharing = wifi?.Enabled == true;
        Sharing.IsChecked = sharing;
        SharingRow.Note = wifi?.Problem ?? "";
        AddressRow.Visibility = sharing && wifi!.Port > 0 ? Visibility.Visible : Visibility.Collapsed;
        NetworkRow.Visibility = sharing ? Visibility.Visible : Visibility.Collapsed;
        Addresses.Text = sharing ? string.Join("\n", wifi!.Addresses) : "";
        AddressRow.ToolTip = sharing ? $"TCP {wifi!.Port}" : null;
        if (wifi != null)
        {
            string[] networks = [Strings.Get("Str.Automatic"), .. wifi.Interfaces];
            if (Network.ItemsSource is not string[] old || !old.SequenceEqual(networks))
                Network.ItemsSource = networks;
            Network.SelectedIndex = wifi.Interface.Length == 0 ? 0 : Array.IndexOf(networks, wifi.Interface);
        }
        if (_language != Strings.CurrentLanguage)
        {
            _language = Strings.CurrentLanguage;
            _listed = null;
            DiagnosticsRow.Note = "";
        }
        // Saved peers remain manageable with sharing off. Keep focus across identical status polls.
        if (wifi?.Usb != _listed?.Usb || wifi?.UsbToken != _listed?.UsbToken ||
            wifi?.ActivePeer != _listed?.ActivePeer || !(wifi?.Peers ?? []).SequenceEqual(_listed?.Peers ?? []) ||
            _listed == null)
            ShowTablets(_listed = wifi);
        _refreshing = false;
    }

    private void ShowTablets(WifiStatus? wifi)
    {
        Tablets.Children.Clear();
        if (wifi?.Usb.Length > 0)
        {
            var token = wifi.UsbToken;
            AddTablet(wifi.Usb, Strings.Get("Str.ByCable"), Strings.Get("Str.SaveForWifi"), Strings.Get("Str.SaveForWifi"),
                () => _session.Send("provision", token));
        }
        foreach (var peer in wifi?.Peers ?? [])
            AddTablet(peer.Label, peer.Id == wifi!.ActivePeer ? Strings.Get("Str.ConnectedNow") : "",
                Strings.Get("Str.Remove"), Strings.Format("Str.RemoveNamed", peer.Label), () => Remove(peer));
        TabletsGroup.Visibility = Tablets.Children.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private void AddTablet(string name, string note, string action, string description, Action clicked)
    {
        var button = new Button { Content = action };
        AutomationProperties.SetName(button, description);
        button.Click += (_, _) => clicked();
        Tablets.Children.Add(new SettingRow { Label = name, Note = note, HasLine = Tablets.Children.Count > 0, Content = button });
    }

    private void Remove(Tablet tablet)
    {
        if (MessageBox.Show(this, Strings.Format("Str.RemoveNote", tablet.Label), Strings.Get("Str.RemoveTitle"),
                MessageBoxButton.OKCancel, MessageBoxImage.None, MessageBoxResult.Cancel) == MessageBoxResult.OK)
            _session.Send("revoke", tablet.Id);
    }

    private static void Pick(ComboBox box, string tag) =>
        box.SelectedItem = box.Items.Cast<ComboBoxItem>().FirstOrDefault(item => (string)item.Tag == tag);

    private static string? Tagged(ComboBox box) => (box.SelectedItem as ComboBoxItem)?.Tag as string;

    private void MethodChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_refreshing && Tagged(Method) is { } method)
            _session.SetTransport(method);
    }

    private void SharingChanged(object sender, RoutedEventArgs e)
    {
        if (!_refreshing)
            _session.SetSharing(Sharing.IsChecked == true);
    }

    private void NetworkChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_refreshing && Network.SelectedIndex >= 0)
            _session.Send("interface", Network.SelectedIndex == 0 ? "" : Network.SelectedItem);
    }

    private void PictureChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_refreshing && Tagged(Resolution) is { } resolution &&
            int.TryParse(Tagged(Fps), out var fps) && int.TryParse(Tagged(Bitrate), out var bitrate))
            _session.Update(_session.Options with { Resolution = resolution, Fps = fps, Bitrate = bitrate });
    }

    private void InputChanged(object sender, RoutedEventArgs e)
    {
        if (!_refreshing)
            _session.Update(_session.Options with { InputEnabled = InputEnabled.IsChecked == true });
    }

    private void LanguageChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_refreshing && Tagged(LanguageComboBox) is { } language)
            _session.SetLanguage(language);
    }

    private void CopyReport(object sender, RoutedEventArgs e)
    {
        if (_session.CopyDiagnostics())
            CopyReportButton.SetResourceReference(ContentProperty, "Str.Copied");
    }

    private void OpenDisplays(object sender, RoutedEventArgs e) => OpenExternal("ms-settings:display");

    private void OpenGuide(object sender, RoutedEventArgs e) =>
        OpenExternal("https://github.com/rokpolar/otter/blob/main/docs/SIDECAR-HOSTS.md");

    private void OpenExternal(string target)
    {
        try
        {
            Process.Start(new ProcessStartInfo(target) { UseShellExecute = true });
        }
        catch (Exception error) when (error is IOException or System.ComponentModel.Win32Exception)
        {
            DiagnosticsRow.Note = Strings.Format("Str.OpenFailed", error.Message);
        }
    }
}
