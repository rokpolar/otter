import Foundation
import XCTest
@testable import SidecarHost

/// User-facing text is looked up with L("English text") in apple/Resources/<lang>.lproj.
final class LocalizationTests: XCTestCase {
    private static let packageRoot = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    private static let resources = packageRoot.appendingPathComponent("../../Resources").standardizedFileURL
    private static let languages = ["en", "ko", "ja", "zh-Hans", "zh-Hant", "es", "fr", "de", "pt-BR", "ru"]

    private func table(_ language: String, _ name: String) throws -> [String: String] {
        let url = Self.resources.appendingPathComponent("\(language).lproj/\(name).strings")
        let data = try Data(contentsOf: url)
        return try XCTUnwrap(
            PropertyListSerialization.propertyList(from: data, format: nil) as? [String: String], url.path)
    }

    private func sources() throws -> [(name: String, text: String)] {
        let directory = Self.packageRoot.appendingPathComponent("Sources/SidecarHost")
        let files = try XCTUnwrap(FileManager.default.enumerator(at: directory, includingPropertiesForKeys: nil))
        return try files.compactMap { $0 as? URL }.filter { $0.pathExtension == "swift" }.map {
            ($0.lastPathComponent, try String(contentsOf: $0, encoding: .utf8))
        }
    }

    private func specifiers(_ text: String) -> [String] {
        let pattern = try! NSRegularExpression(pattern: "%(?:\\d+\\$)?[@dfsu]|%ll[du]")
        return pattern.matches(in: text, range: NSRange(text.startIndex..., in: text)).map {
            String(text[Range($0.range, in: text)!])
        }
    }

    /// The value of a Swift string literal, so it compares with a parsed .strings key.
    private func unescaped(_ literal: String) -> String {
        var result = ""
        var characters = literal.makeIterator()
        while let character = characters.next() {
            guard character == "\\", let escape = characters.next() else {
                result.append(character)
                continue
            }
            switch escape {
            case "n": result.append("\n")
            case "t": result.append("\t")
            case "\"", "\\": result.append(escape)
            default: XCTFail("unsupported escape \\\(escape) in L(\"\(literal)\")")
            }
        }
        return result
    }

    private func translation(_ language: String) throws -> LocalizationTable {
        LocalizationTable(try XCTUnwrap(AppLanguage(rawValue: language)), resources: Self.resources)
    }

    func testEveryKeyIsTranslatedAndEveryTranslationIsUsed() throws {
        let call = try NSRegularExpression(pattern: #"\bL\("((?:[^"\\]|\\.)*)"\)"#)
        var used = Set<String>()
        for source in try sources() {
            for match in call.matches(in: source.text, range: NSRange(source.text.startIndex..., in: source.text)) {
                used.insert(unescaped(String(source.text[Range(match.range(at: 1), in: source.text)!])))
            }
        }
        XCTAssertFalse(used.isEmpty)
        for language in Self.languages where language != "en" {
            let catalog = try table(language, "Localizable")
            XCTAssertEqual(used.subtracting(catalog.keys).sorted(), [], "missing in \(language)")
            XCTAssertEqual(Set(catalog.keys).subtracting(used).sorted(), [], "unused in \(language)")
            for (key, value) in catalog {
                XCTAssertEqual(specifiers(key), specifiers(value), "\(language): \(key)")
            }
        }
    }

    func testNoKoreanTextInSources() throws {
        for source in try sources() {
            for (number, line) in source.text.split(separator: "\n", omittingEmptySubsequences: false).enumerated()
            where line.unicodeScalars.contains(where: { (0xAC00...0xD7A3).contains($0.value) }) {
                XCTFail("\(source.name):\(number + 1): \(line)")
            }
        }
    }

    func testEveryLanguageHasTablesAndThePermissionText() throws {
        for language in Self.languages {
            _ = try table(language, "Localizable")
            let permissions = try table(language, "InfoPlist")
            XCTAssertNotNil(permissions["NSScreenCaptureUsageDescription"], language)
            XCTAssertNotNil(permissions["NSLocalNetworkUsageDescription"], language)
        }
    }

    func testThePickerOffersEveryLanguageAndTheSystemDefault() {
        XCTAssertEqual(AppLanguage.allCases.map(\.rawValue), [""] + Self.languages)
        XCTAssertEqual(Set(AppLanguage.allCases.map(\.title)).count, AppLanguage.allCases.count)
    }

    func testLanguageIdentifiersFindTheirTranslation() {
        let expected = [
            "en": "en", "en-US": "en", "en_GB": "en", "ko": "ko", "ko-KR": "ko", "ja": "ja", "ja-JP": "ja",
            "zh": "zh-Hans", "zh-Hans": "zh-Hans", "zh-Hans-CN": "zh-Hans", "zh-Hans-HK": "zh-Hans",
            "zh-CN": "zh-Hans", "zh-SG": "zh-Hans", "zh_CN": "zh-Hans",
            "zh-Hant": "zh-Hant", "zh-Hant-TW": "zh-Hant", "zh-Hant-CN": "zh-Hant",
            "zh-TW": "zh-Hant", "zh-HK": "zh-Hant", "zh-MO": "zh-Hant",
            "es": "es", "es-419": "es", "fr": "fr", "fr-CA": "fr", "de": "de", "de-AT": "de",
            "pt": "pt-BR", "pt-BR": "pt-BR", "pt-PT": "pt-BR", "ru": "ru", "ru-RU": "ru",
        ]
        for (identifier, language) in expected {
            XCTAssertEqual(AppLanguage(identifier: identifier)?.rawValue, language, identifier)
        }
        XCTAssertNil(AppLanguage(identifier: "it-IT"))
        XCTAssertNil(AppLanguage(identifier: ""))
    }

    func testSystemDefaultIsTheFirstPreferredTranslation() {
        XCTAssertEqual(AppLanguage.system.resolved(preferred: ["it-IT", "zh-TW", "ko-KR"]), .traditionalChinese)
        XCTAssertEqual(AppLanguage.system.resolved(preferred: ["it-IT"]), .english)
        XCTAssertEqual(AppLanguage.system.resolved(preferred: []), .english)
        XCTAssertEqual(AppLanguage.german.resolved(preferred: ["ko-KR"]), .german)
    }

    func testLookupInEveryLanguage() throws {
        let previous = Localization.current
        defer { Localization.use(previous) }
        let keys = ["Language", "System default", "Couldn't find an Android tablet.\nCheck that USB debugging is allowed."]
        for language in Self.languages {
            let catalog = try table(language, "Localizable")
            Localization.use(try translation(language))
            for key in keys {
                XCTAssertEqual(L(key), language == "en" ? key : catalog[key], "\(language): \(key)")
            }
            XCTAssertEqual(L("not a key"), "not a key")
        }
    }

    func testKeptTextFollowsALanguageChange() throws {
        let key = "The tablet didn't answer. Try again."
        let format = "Couldn't start Wi-Fi sharing: %@"
        for old in Self.languages {
            for new in Self.languages {
                let (from, to) = (try translation(old), try translation(new))
                XCTAssertEqual(to.retranslate(from(key), from: from), to(key), "\(old) to \(new)")
                XCTAssertEqual(
                    to.retranslate(String(format: from(format), "50% busy"), from: from),
                    String(format: to(format), "50% busy"), "\(old) to \(new)")
                XCTAssertEqual(to.retranslate("unrelated", from: from), "unrelated")
                XCTAssertEqual(to.retranslate("", from: from), "")
            }
        }
    }

    func testAppStateRemembersTheLanguageAndTranslatesAKeptProblem() throws {
        let defaults = UserDefaults.standard
        let (saved, previous) = (defaults.object(forKey: "language"), Localization.current)
        defer {
            defaults.set(saved, forKey: "language")
            Localization.use(previous)
        }
        defaults.removeObject(forKey: "language")
        let state = AppState()
        XCTAssertEqual(state.language, .system)
        Localization.use(try translation("en"))
        let key = "Video stopped. Reconnecting."
        state.apply(SessionSnapshot(state: .error, detail: key))

        let german = try translation("de")
        _ = state.setLanguage(.german, translation: german)

        XCTAssertEqual(state.language, .german)
        XCTAssertEqual(state.snapshot.detail, german(key))
        XCTAssertEqual(state.memory.problem, german(key))
        XCTAssertEqual(L("Language"), german("Language"))
        XCTAssertEqual(AppState().language, .german)
    }
}
