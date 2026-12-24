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
        base.OnStartup(e);
        // A closing instance keeps the mutex until the host has restored the display.
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(25));
        while (!_instance.Acquire())
        {
            if (deadline.IsCancellationRequested)
            {
                MessageBox.Show(Strings.Get("Str.CannotOpenRunningWindow"), "Otter");
                Shutdown();
                return;
            }
            try
            {
                if (await DesktopInstance.RequestOpenAsync())
                {
                    Shutdown();
                    return;
                }
            }
            catch (Exception error) when (error is IOException or OperationCanceledException or UnauthorizedAccessException) { }
            await Task.Delay(150);
        }
        AppTheme.Apply();
        var window = new MainWindow();
        _instance.Listen(() => Dispatcher.InvokeAsync(() =>
        {
            if (!window.IsEnabled || !window.IsVisible)
                return false;
            if (window.WindowState == WindowState.Minimized)
                window.WindowState = WindowState.Normal;
            window.Activate();
            return true;
        }).Task);
        window.Show();
    }

    protected override void OnExit(ExitEventArgs e)
    {
        _instance.Dispose();
        base.OnExit(e);
    }
}
