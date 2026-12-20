using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media.Imaging;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;
using QRCoder;

namespace Otter.Sidecar.Views;

public partial class SidecarView
{
    private WifiStatus? _wifi;
    private bool _updatingInterface;
    private string? _copied;

    private static Visibility Visible(bool value) => value ? Visibility.Visible : Visibility.Collapsed;

    private async void SharingClicked(object sender, RoutedEventArgs e) =>
        await _host.WifiAsync("sharing", Sharing.IsChecked == true);

    private async void InterfaceChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_updatingInterface && Interface.SelectedIndex >= 0)
            await _host.WifiAsync("interface", Interface.SelectedIndex == 0 ? "" : Interface.SelectedItem);
    }

    private async void WifiClicked(object sender, RoutedEventArgs e)
    {
        var action = (string)((Button)sender).Tag;
        await _host.WifiAsync(action, action switch
        {
            "approve" or "decline" => _wifi?.Approval,
            "provision" => _wifi?.UsbToken,
            _ => null
        });
    }

    private void LowerClicked(object sender, RoutedEventArgs e)
    {
        SelectByTag(Fps, "30");
        SelectByTag(Bitrate, "4");
    }

    private void CopyCode(object sender, RoutedEventArgs e)
    {
        try
        {
            Clipboard.SetText(Code.Text);
            _copied = Code.Text;
        }
        catch (ExternalException error) { NetworkProblem.Text = Strings.Format("Str.OpenFailed", error.Message); }
    }

    private void ClearCode()
    {
        try
        {
            if (_copied != null && Clipboard.GetText() == _copied) Clipboard.Clear();
        }
        catch (ExternalException) { }
        _copied = null;
        PairPin.Text = "";
        Code.Clear();
        Qr.Source = null;
        InvitationPanel.Visibility = Visibility.Collapsed;
    }

    private void ShowWifi(WifiStatus status)
    {
        _wifi = status;
        Sharing.IsChecked = status.Enabled;
        WifiPanel.Visibility = Visible(status.Enabled);
        NetworkProblem.Text = status.Problem;
        _updatingInterface = true;
        Interface.ItemsSource = new[] { Strings.Get("Str.AutoNic") }.Concat(status.Interfaces).ToArray();
        Interface.SelectedIndex = status.Interface.Length == 0 ? 0 : Array.IndexOf(status.Interfaces, status.Interface) + 1;
        _updatingInterface = false;
        Invite.IsEnabled = status.Port > 0;
        Addresses.Text = string.Join("\n", status.Addresses.Select(a => $"{a}  ·  TCP {status.Port}"));
        Disconnect.Visibility = Visible(status.ActivePeer.Length > 0);
        Pending.Text = status.Pending;
        ApprovalPanel.Visibility = Visible(status.Approval.Length > 0);
        UsbTablet.Text = status.Usb;
        EnableTablet.Visibility = Visible(status.Usb.Length > 0);
        Trusted.Children.Clear();
        foreach (var peer in status.Peers)
        {
            var row = new DockPanel { Margin = new Thickness(0, 8, 0, 0) };
            var revoke = new Button { Content = Strings.Get("Str.ForgetPeer") };
            revoke.Click += async (_, _) => await _host.WifiAsync("revoke", peer.Id);
            DockPanel.SetDock(revoke, Dock.Right);
            row.Children.Add(revoke);
            row.Children.Add(new TextBlock { Text = peer.Label, TextWrapping = TextWrapping.Wrap });
            Trusted.Children.Add(row);
        }
        if (Code.Text == status.Invitation) return;
        ClearCode();
        if (status.Invitation.Length == 0) return;
        PairPin.Text = status.PinCode.Insert(3, " ");
        Code.Text = status.Invitation;
        using var generator = new QRCodeGenerator();
        using var qr = generator.CreateQrCode(Code.Text, QRCodeGenerator.ECCLevel.M);
        int size = qr.ModuleMatrix.Count;
        var pixels = new byte[size * size];
        for (int y = 0; y < size; y++)
            for (int x = 0; x < size; x++)
                pixels[y * size + x] = qr.ModuleMatrix[y][x] ? (byte)0 : (byte)255;
        Qr.Source = BitmapSource.Create(size, size, 96, 96, System.Windows.Media.PixelFormats.Gray8, null, pixels, size);
        InvitationPanel.Visibility = Visibility.Visible;
    }
}
