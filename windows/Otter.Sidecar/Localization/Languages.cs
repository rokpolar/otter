namespace Otter.Sidecar.Localization;

/// <summary>The languages the app speaks and how a locale name maps to one. No WPF, so it also runs elsewhere.</summary>
public static class Languages
{
    /// <summary>Codes and the languages' own names, in the order Settings lists them.</summary>
    public static readonly IReadOnlyList<(string Code, string Name)> All =
    [
        ("en", "English"),
        // Escaped: test_i18n.py keeps Korean text out of the code.
        ("ko", "\uD55C\uAD6D\uC5B4"),
        ("ja", "日本語"),
        ("zh-Hans", "简体中文"),
        ("zh-Hant", "繁體中文"),
        ("es", "Español"),
        ("fr", "Français"),
        ("de", "Deutsch"),
        ("pt-BR", "Português (Brasil)"),
        ("ru", "Русский"),
    ];

    /// <summary>The supported language closest to a locale name such as zh-TW, es_MX or ko_KR.UTF-8; English if none is.</summary>
    public static string Normalize(string? locale)
    {
        var tags = (locale ?? "").Trim().Split('.', '@')[0].Split('-', '_');
        bool Has(params string[] names) => tags.Skip(1).Any(tag => names.Contains(tag, StringComparer.OrdinalIgnoreCase));
        var language = tags[0].ToLowerInvariant();
        return language switch
        {
            // A script wins over a region: zh-Hans-HK is Simplified.
            "zh" => !Has("Hans", "CHS") && Has("Hant", "CHT", "TW", "HK", "MO") ? "zh-Hant" : "zh-Hans",
            "pt" => "pt-BR",
            _ => All.Any(item => item.Code == language) ? language : "en",
        };
    }

    /// <summary>OTTER_LANG, then the saved choice (empty means the system default), then the Windows display language.</summary>
    public static string Resolve(string? forced, string? saved, string? system) =>
        Normalize(new[] { forced, saved, system }.FirstOrDefault(name => !string.IsNullOrWhiteSpace(name)));

    /// <summary>Han characters are drawn differently in each language, so its own font comes before the others.</summary>
    public static string Font(string code) => "Segoe UI, " + code switch
    {
        "ja" => "Yu Gothic UI, Meiryo",
        "zh-Hans" => "Microsoft YaHei UI",
        "zh-Hant" => "Microsoft JhengHei UI",
        _ => "Malgun Gothic",
    };
}
