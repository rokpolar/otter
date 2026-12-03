import Foundation

/// Looks up user-facing text in the app bundle's Localizable.strings (apple/Resources/<lang>.lproj).
/// The English text is the key, so a missing translation, or a run without the app bundle such as
/// `swift test`, shows English.
func L(_ key: String) -> String {
    Bundle.main.localizedString(forKey: key, value: nil, table: nil)
}
