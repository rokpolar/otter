using System.IO;
using System.Windows;
using Otter.Infrastructure;
using Otter.Sidecar.Localization;

namespace Otter;

public partial class App : Application
{
    private readonly DesktopInstance _instance = new();

    protected override async void OnStartup(StartupEventArgs e)
    {
        if (e.Args is ["--wifi-vault", var action])
        {
            Shutdown(Otter.Sidecar.Services.WifiVault.Run(action));
            return;
        }
        base.OnStartup(e);
        if (!_instance.Acquire())
        {
            try { await DesktopInstance.SendAsync("open"); }
            catch (Exception error) when (error is IOException or OperationCanceledException or UnauthorizedAccessException)
            {
                MessageBox.Show(Strings.Get("Str.CannotOpenRunningWindow"), "Otter");
            }
            Shutdown();
            return;
        }
        AppTheme.Apply();
        var window = new MainWindow();
        _instance.Listen(_ => Dispatcher.BeginInvoke(new Action(() =>
        {
            if (window.WindowState == WindowState.Minimized) window.WindowState = WindowState.Normal;
            window.Activate();
        })));
        window.Show();
    }

    protected override void OnExit(ExitEventArgs e)
    {
        _instance.Dispose();
        base.OnExit(e);
    }
}
