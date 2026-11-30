using System.ComponentModel;
using System.Windows;

namespace MyApp;

public partial class MainWindow : Window
{
    private bool _closing;
    private bool _stopped;

    public MainWindow() => InitializeComponent();

    protected override async void OnClosing(CancelEventArgs e)
    {
        base.OnClosing(e);
        if (e.Cancel || _stopped) return;
        e.Cancel = true;
        if (_closing) return;
        _closing = true;
        IsEnabled = false;
        try { await Sidecar.DisposeAsync(); }
        finally
        {
            _stopped = true;
            _ = Dispatcher.BeginInvoke(new Action(Close));
        }
    }
}
