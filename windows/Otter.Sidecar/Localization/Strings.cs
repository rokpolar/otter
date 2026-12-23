using System.Globalization;
using System.Windows;
using System.Windows.Media;
using Otter.Sidecar.Services;

namespace Otter.Sidecar.Localization;

/// <summary>User-facing text. XAML uses {DynamicResource Str.*}; code uses Get and Format.
/// The active dictionary is merged into the application's resources, so XAML follows a switch by itself.</summary>
public static class Strings
{
    // Read once: a callback from another thread may carry a different culture.
    private static readonly string SystemLanguage = CultureInfo.CurrentUICulture.Name;

    // The first use can be a message before any window opens, so the saved choice is read here.
    static Strings() => Use(new SidecarSettingsStore().Load().Language);

    /// <summary>One of Languages.All, also passed to the Python host as OTTER_LANG.</summary>
    public static string CurrentLanguage { get; private set; } = "";

    public static ResourceDictionary Dictionary { get; private set; } = new();

    /// <summary>Switches the text to the saved choice; empty means the system default. Call it on the UI thread.</summary>
    public static void Use(string saved)
    {
        var language = Languages.Resolve(Environment.GetEnvironmentVariable("OTTER_LANG"), saved, SystemLanguage);
        if (language == CurrentLanguage)
            return;
        var old = Dictionary;
        (Dictionary, CurrentLanguage) = (Load(language), language);
        var resources = Application.Current.Resources;
        resources["UiFont"] = new FontFamily(Languages.Font(language));
        var index = resources.MergedDictionaries.IndexOf(old);
        if (index < 0)
            resources.MergedDictionaries.Add(Dictionary);
        else
            resources.MergedDictionaries[index] = Dictionary;
    }

    public static ResourceDictionary Load(string language) => new()
    {
        Source = new Uri($"pack://application:,,,/Otter.Sidecar;component/Strings/Strings.{language}.xaml"),
    };

    public static string Get(string key) => (string)Dictionary[key];

    public static string Format(string key, params object[] values) =>
        string.Format(CultureInfo.CurrentCulture, Get(key), values);
}
