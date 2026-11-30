using System.Windows;
using System.Windows.Controls;
using MyApp.Features.Sidecar;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        var app = new MyApp.App();
        app.InitializeComponent();
        var page = new SidecarView();
        var window = new Window { Width = 900, Height = 700, Content = page };
        window.Show();
        window.UpdateLayout();
        var mode = (ComboBox)page.FindName("Mode");
        var arrangement = (StackPanel)page.FindName("Arrangement");
        mode.SelectedIndex = 1;
        if (arrangement.Visibility != Visibility.Collapsed)
            throw new InvalidOperationException("Mirror mode exposes arrangement");
        mode.SelectedIndex = 0;
        if (arrangement.Visibility != Visibility.Visible)
            throw new InvalidOperationException("Extend mode hides arrangement");
        if (((ComboBox)page.FindName("Resolution")).Items.Count != 4)
            throw new InvalidOperationException("Resolution choices differ from Mac");
        page.DisposeAsync().AsTask().GetAwaiter().GetResult();
        window.Close();
        Console.WriteLine("WPF Sidecar page resources, layout and mode switching passed.");
    }
}
