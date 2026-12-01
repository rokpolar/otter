using System.Globalization;
using System.Windows;

namespace Otter.Features.Sidecar;

/// <summary>User-facing text. XAML uses {DynamicResource Str.*}; code uses Get and Format.</summary>
public static class Strings
{
    private static readonly string[] Supported = { "en", "ko" };

    /// <summary>Two-letter UI language, also passed to the Python host as OTTER_LANG.</summary>
    public static string Language { get; } = Pick(CultureInfo.CurrentUICulture);

    public static ResourceDictionary Dictionary { get; } = Load(Language);

    public static string Pick(CultureInfo culture) =>
        Array.IndexOf(Supported, culture.TwoLetterISOLanguageName) >= 0 ? culture.TwoLetterISOLanguageName : "en";

    public static ResourceDictionary Load(string language) => new()
    {
        Source = new Uri($"pack://application:,,,/Otter.Features.Sidecar;component/Strings/Strings.{language}.xaml"),
    };

    public static string Get(string key) => (string)Dictionary[key];

    public static string Format(string key, params object[] values) =>
        string.Format(CultureInfo.CurrentCulture, Get(key), values);
}
