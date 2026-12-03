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
        resources["TitleFontSize"] = 28 * scale;
        if (SystemParameters.HighContrast)
        {
            resources["BackgroundBrush"] = SystemColors.WindowBrush;
            resources["SurfaceBrush"] = SystemColors.WindowBrush;
            resources["SidebarBrush"] = SystemColors.ControlBrush;
            resources["PrimaryTextBrush"] = SystemColors.WindowTextBrush;
            resources["SecondaryTextBrush"] = SystemColors.WindowTextBrush;
            resources["AccentBrush"] = SystemColors.HighlightBrush;
            resources["OnAccentBrush"] = SystemColors.HighlightTextBrush;
            resources["SelectedBrush"] = SystemColors.ControlBrush;
            resources["DividerBrush"] = SystemColors.WindowTextBrush;
            resources["ErrorBrush"] = SystemColors.WindowTextBrush;
            return;
        }
        using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
        var dark = key?.GetValue("AppsUseLightTheme") is int value && value == 0;
        var colors = new Dictionary<string, string>
        {
            ["BackgroundBrush"] = dark ? "#161618" : "#F5F5F7",
            ["SurfaceBrush"] = dark ? "#222225" : "#FFFFFF",
            ["SidebarBrush"] = dark ? "#1C1C1F" : "#EEEEF2",
            ["PrimaryTextBrush"] = dark ? "#F5F5F7" : "#1D1D1F",
            ["SecondaryTextBrush"] = dark ? "#BBBCC5" : "#5F636C",
            ["AccentBrush"] = dark ? "#9CCAFF" : "#0066CC",
            ["OnAccentBrush"] = dark ? "#00315E" : "#FFFFFF",
            ["SelectedBrush"] = dark ? "#153D66" : "#DCEBFF",
            ["DividerBrush"] = dark ? "#45454C" : "#D8D8DE",
            ["ErrorBrush"] = dark ? "#FFB4AB" : "#B42318",
        };
        foreach (var pair in colors)
            resources[pair.Key] = new SolidColorBrush((Color)ColorConverter.ConvertFromString(pair.Value));
    }
}
