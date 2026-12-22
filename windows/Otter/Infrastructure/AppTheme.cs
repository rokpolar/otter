using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;
using Microsoft.Win32;

namespace Otter.Infrastructure;

internal static class AppTheme
{
    private const int UseDarkTitleBar = 20;

    public static void Apply()
    {
        var resources = Application.Current.Resources;
        using var scaleKey = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Accessibility");
        var scale = scaleKey?.GetValue("TextScaleFactor") is int percent ? Math.Clamp(percent / 100.0, 1, 2.25) : 1;
        // The main window is about 620 x 570 at normal text size and has to stay on the screen.
        scale = Math.Clamp(Math.Min(SystemParameters.WorkArea.Width / 620, SystemParameters.WorkArea.Height / 570), 1, scale);
        resources["TextScale"] = new ScaleTransform(scale, scale);
        if (SystemParameters.HighContrast)
        {
            foreach (var key in new[] { "GroundBrush", "SurfaceBrush", "WaterBrush", "WaterDeepBrush", "OnFoamBrush" })
                resources[key] = SystemColors.WindowBrush;
            foreach (var key in new[] { "InkBrush", "InkMutedBrush", "LineBrush", "LineStrongBrush", "OnWaterBrush", "FoamBrush", "UrchinBrush", "UrchinOnWaterBrush", "FocusBrush" })
                resources[key] = SystemColors.WindowTextBrush;
            foreach (var key in new[] { "KelpBrush", "RiverBrush" })
                resources[key] = SystemColors.HighlightBrush;
            foreach (var key in new[] { "OnKelpBrush", "OnRiverBrush" })
                resources[key] = SystemColors.HighlightTextBrush;
            return;
        }
        using var themeKey = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
        if (themeKey?.GetValue("AppsUseLightTheme") is not int light || light != 0)
            return;
        var night = new Dictionary<string, string>
        {
            ["GroundBrush"] = "#0D1615",
            ["SurfaceBrush"] = "#1A2726",
            ["InkBrush"] = "#EAF2F0",
            ["InkMutedBrush"] = "#9FB3AF",
            ["LineBrush"] = "#2B3B39",
            ["LineStrongBrush"] = "#738985",
            ["WaterBrush"] = "#0F444A",
            ["WaterDeepBrush"] = "#0B373C",
            ["FoamBrush"] = "#BCDAD6",
            ["KelpBrush"] = "#E3C23C",
            ["RiverBrush"] = "#62C5CD",
            ["OnRiverBrush"] = "#05282B",
            ["UrchinBrush"] = "#FF9683",
            ["FocusBrush"] = "#EBCB45",
        };
        foreach (var pair in night)
            resources[pair.Key] = new SolidColorBrush((Color)ColorConverter.ConvertFromString(pair.Value));
        EventManager.RegisterClassHandler(typeof(Window), FrameworkElement.LoadedEvent, new RoutedEventHandler((window, _) =>
        {
            int on = 1;
            DwmSetWindowAttribute(new WindowInteropHelper((Window)window).Handle, UseDarkTitleBar, ref on, sizeof(int));
        }));
    }

    // Returns an error code on Windows versions without dark title bars, which is fine to ignore.
    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(nint window, int attribute, ref int value, int size);
}
