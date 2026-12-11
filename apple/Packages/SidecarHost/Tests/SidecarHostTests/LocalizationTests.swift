import Foundation
import XCTest

/// User-facing text is looked up with L("English text") in apple/Resources/<lang>.lproj.
final class LocalizationTests: XCTestCase {
    private static let packageRoot = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    private static let resources = packageRoot.appendingPathComponent("../../Resources").standardizedFileURL
    private static let languages = ["en", "ko"]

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

    func testEveryKeyIsTranslatedAndEveryTranslationIsUsed() throws {
        let call = try NSRegularExpression(pattern: #"\bL\("((?:[^"\\]|\\.)*)"\)"#)
        var used = Set<String>()
        for source in try sources() {
            for match in call.matches(in: source.text, range: NSRange(source.text.startIndex..., in: source.text)) {
                used.insert(String(source.text[Range(match.range(at: 1), in: source.text)!]))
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
}
