using System.IO;
using System.Windows;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Views;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        ModelChecks.Run();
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
        var desk = (DeskView)page.FindName("Desk");
        var tablet = (IValueProvider)UIElementAutomationPeer.CreatePeerForElement(desk.Children[^1])
            .GetPattern(PatternInterface.Value);
        ((RadioButton)page.FindName("ModeMirror")).IsChecked = true;
        if (tablet.Value != Strings.Get("Str.LiveMirror"))
            throw new InvalidOperationException("Mirror mode doesn't move the tablet onto the PC");
        tablet.SetValue("left");
        if (tablet.Value != Strings.Get("Str.LiveLeft") || ((RadioButton)page.FindName("ModeExtend")).IsChecked != true)
            throw new InvalidOperationException("Moving the tablet beside the PC doesn't extend the display");
        ((ButtonBase)page.FindName("SettingsButton")).RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
        var settings = window.OwnedWindows.OfType<SettingsWindow>().Single();
        settings.UpdateLayout();
        if (((ComboBox)settings.FindName("Resolution")).Items.Count != 5)
            throw new InvalidOperationException("Resolution choices differ from Mac");
        var languages = new[] { "en", "ko" }.Select(language =>
            Strings.Load(language).Keys.Cast<string>().OrderBy(key => key, StringComparer.Ordinal).ToArray()).ToArray();
        if (!languages[0].SequenceEqual(languages[1]))
            throw new InvalidOperationException("English and Korean strings define different keys");
        if (string.IsNullOrEmpty(((Button)page.FindName("Resume")).Content as string))
            throw new InvalidOperationException("Localized button text did not resolve");
        var diagnostics = page.DiagnosticsText();
        if (!diagnostics.StartsWith("Otter host diagnostics") || !diagnostics.Contains("\"mode\":\"extend\"")
            || !diagnostics.Contains("\"position\":\"left\""))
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
