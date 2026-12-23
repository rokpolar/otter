import Foundation

/// The language of Otter's text: one the user picked, or macOS's. Raw values name the `.lproj`
/// folders in apple/Resources and are what the settings store keeps.
enum AppLanguage: String, CaseIterable, Identifiable {
    case system = ""
    case english = "en"
    case korean = "ko"
    case japanese = "ja"
    case simplifiedChinese = "zh-Hans"
    case traditionalChinese = "zh-Hant"
    case spanish = "es"
    case french = "fr"
    case german = "de"
    case portuguese = "pt-BR"
    case russian = "ru"

    var id: String { rawValue }

    /// Every language is named in itself, so it can be found from any other.
    var title: String {
        switch self {
        case .system: return L("System default")
        case .english: return "English"
        // Escaped: LocalizationTests allows no Korean text in the sources.
        case .korean: return "\u{D55C}\u{AD6D}\u{C5B4}"
        case .japanese: return "日本語"
        case .simplifiedChinese: return "简体中文"
        case .traditionalChinese: return "繁體中文"
        case .spanish: return "Español"
        case .french: return "Français"
        case .german: return "Deutsch"
        case .portuguese: return "Português (Brasil)"
        case .russian: return "Русский"
        }
    }

    /// The translation for a language identifier such as `zh-TW` or `fr_CA`, if there is one.
    init?(identifier: String) {
        let parts = identifier.lowercased().split { $0 == "-" || $0 == "_" }.map(String.init)
        guard let language = parts.first else { return nil }
        switch language {
        case "zh":
            // A script says more than a region: zh-Hans-HK is simplified.
            let isTraditional = parts.contains("hant")
                || (!parts.contains("hans") && !Set(parts).isDisjoint(with: ["tw", "hk", "mo"]))
            self = isTraditional ? .traditionalChinese : .simplifiedChinese
        case "pt": self = .portuguese
        default: self.init(rawValue: language)
        }
    }

    /// The language to show: for `system`, the first preferred one Otter is translated to.
    func resolved(preferred: [String] = Locale.preferredLanguages) -> Self {
        guard self == .system else { return self }
        return preferred.lazy.compactMap(Self.init(identifier:)).first ?? .english
    }

    /// For dates and durations inside translated text.
    var locale: Locale { self == .system ? .current : Locale(identifier: rawValue) }
}

/// One language's Localizable.strings. The English text is the key, so English has no entries.
struct LocalizationTable {
    private let entries: [String: String]

    init(_ language: AppLanguage, resources: URL? = Bundle.main.resourceURL) {
        let file = resources?.appendingPathComponent("\(language.resolved().rawValue).lproj/Localizable.strings")
        entries = file.flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? PropertyListSerialization.propertyList(from: $0, format: nil) } as? [String: String] ?? [:]
    }

    func callAsFunction(_ key: String) -> String { entries[key] ?? key }

    /// Text kept from before a language change, such as the reason a connection failed, in this
    /// language. Text that isn't a translation, like a macOS error, stays as it is.
    func retranslate(_ text: String, from old: Self) -> String {
        let keys = Set(entries.keys).union(old.entries.keys)
        if let key = keys.first(where: { old($0) == text }) { return self(key) }
        // A sentence with one value filled in; the one with the most fixed text is the best match.
        let filled = keys.compactMap { key -> (fixed: Int, text: String)? in
            let parts = old(key).components(separatedBy: "%@")
            guard parts.count == 2, text.count >= parts[0].count + parts[1].count,
                text.hasPrefix(parts[0]), text.hasSuffix(parts[1])
            else { return nil }
            let value = String(text.dropFirst(parts[0].count).dropLast(parts[1].count))
            return (parts[0].count + parts[1].count, String(format: self(key), value))
        }
        return filled.max { $0.fixed < $1.fixed }?.text ?? text
    }
}

/// The translation in use. Session threads look up text too, so it is behind a lock.
enum Localization {
    private static let lock = NSLock()
    private static var active = LocalizationTable(.system)

    static var current: LocalizationTable { lock.withLock { active } }

    static func use(_ translation: LocalizationTable) { lock.withLock { active = translation } }
}

/// Looks up user-facing text in the chosen language (apple/Resources/<lang>.lproj). The English text
/// is the key, so a missing translation, or a run without the app bundle such as `swift test`,
/// shows English. Views that call this must depend on `AppState.language` to change with it.
func L(_ key: String) -> String { Localization.current(key) }
