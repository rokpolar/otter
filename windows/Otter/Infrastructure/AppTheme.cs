using System.Windows;
using System.Windows.Media;
using Microsoft.Win32;

namespace Otter.Infrastructure;

internal static class AppTheme
{
    public static void Apply()
    {
        var resources = Application.Current.Resources;
        using var scaleKey = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Accessibility");
        var scale = scaleKey?.GetValue("TextScaleFactor") is int percent ? Math.Clamp(percent / 100.0, 1, 2.25) : 1;
        resources["BodyFontSize"] = 14 * scale;
        resources["TitleFontSize"] = 24 * scale;
        if (SystemParameters.HighContrast)
        {
            resources["BackgroundBrush"] = SystemColors.WindowBrush;
            resources["SurfaceBrush"] = SystemColors.WindowBrush;
            resources["SurfaceAltBrush"] = SystemColors.ControlBrush;
            resources["SidebarBrush"] = SystemColors.ControlBrush;
            resources["PrimaryTextBrush"] = SystemColors.WindowTextBrush;
            resources["SecondaryTextBrush"] = SystemColors.WindowTextBrush;
            resources["AccentBrush"] = SystemColors.HighlightBrush;
            resources["OnAccentBrush"] = SystemColors.HighlightTextBrush;
            resources["SelectedBrush"] = SystemColors.ControlBrush;
            resources["AccentBorderBrush"] = SystemColors.HighlightBrush;
            resources["DividerBrush"] = SystemColors.WindowTextBrush;
            resources["ErrorBrush"] = SystemColors.WindowTextBrush;
            return;
        }
        using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
        var dark = key?.GetValue("AppsUseLightTheme") is int value && value == 0;
        var colors = new Dictionary<string, string>
        {
            ["BackgroundBrush"] = dark ? "#0D1418" : "#F2F6F8",
            ["SurfaceBrush"] = dark ? "#141F26" : "#FFFFFF",
            ["SurfaceAltBrush"] = dark ? "#1B2A33" : "#EBF1F4",
            ["SidebarBrush"] = dark ? "#1B2A33" : "#EBF1F4",
            ["PrimaryTextBrush"] = dark ? "#EDF4F7" : "#0F1D24",
            ["SecondaryTextBrush"] = dark ? "#8FA5B2" : "#526570",
            ["AccentBrush"] = dark ? "#43BFD6" : "#0E748A",
            ["OnAccentBrush"] = dark ? "#04242C" : "#FFFFFF",
            ["SelectedBrush"] = dark ? "#10323B" : "#E3F4F8",
            ["AccentBorderBrush"] = dark ? "#1F5A6A" : "#B3DFE9",
            ["DividerBrush"] = dark ? "#263945" : "#D4E0E6",
            ["ErrorBrush"] = dark ? "#FF7B73" : "#C4312B",
        };
        foreach (var pair in colors)
            resources[pair.Key] = new SolidColorBrush((Color)ColorConverter.ConvertFromString(pair.Value));
    }
}
