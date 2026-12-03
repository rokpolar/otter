using System.IO;
using System.Windows;
using System.Windows.Controls;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Views;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        // Mode switches save settings at once; they must land in a scratch folder, never in the
        // developer's real %APPDATA%/Otter/sidecar.json.
        var realSettings = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "Otter", "sidecar.json");
        var realBefore = File.Exists(realSettings) ? File.ReadAllText(realSettings) : null;
        var scratch = Directory.CreateTempSubdirectory("otter-smoke-").FullName;
        Environment.SetEnvironmentVariable("OTTER_CONFIG_DIR", scratch);

        var app = new Otter.App();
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
        if (((ComboBox)page.FindName("Resolution")).Items.Count != 5)
            throw new InvalidOperationException("Resolution choices differ from Mac");
        var languages = new[] { "en", "ko" }.Select(language =>
            Strings.Load(language).Keys.Cast<string>().OrderBy(key => key, StringComparer.Ordinal).ToArray()).ToArray();
        if (!languages[0].SequenceEqual(languages[1]))
            throw new InvalidOperationException("English and Korean strings define different keys");
        if (string.IsNullOrEmpty(((Button)page.FindName("ToggleButton")).Content as string))
            throw new InvalidOperationException("Localized button text did not resolve");
        var diagnostics = page.DiagnosticsText();
        if (!diagnostics.StartsWith("Otter host diagnostics") || !diagnostics.Contains("\"mode\":\"extend\""))
            throw new InvalidOperationException("Diagnostics report misses its header or settings");
        if (string.IsNullOrEmpty(((Button)page.FindName("CopyDiagnosticsButton")).Content as string))
            throw new InvalidOperationException("Diagnostics button text did not resolve");
        page.DisposeAsync().AsTask().GetAwaiter().GetResult();
        window.Close();
        if (!File.Exists(Path.Combine(scratch, "sidecar.json")))
            throw new InvalidOperationException("Mode changes were not saved to OTTER_CONFIG_DIR");
        var realAfter = File.Exists(realSettings) ? File.ReadAllText(realSettings) : null;
        if (realAfter != realBefore)
            throw new InvalidOperationException("The smoke test changed the real Otter settings");
        Directory.Delete(scratch, true);
        Console.WriteLine("WPF Sidecar page resources, strings, layout and mode switching passed.");
    }
}
