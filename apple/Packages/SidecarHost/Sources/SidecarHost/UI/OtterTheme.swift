import AppKit
import SwiftUI

/// Otter's colors. They say whose screen it is, not how the connection is doing: `foam` is the
/// computer, `kelp` is the tablet. The connection state is told by distance and by the sentence.
enum OtterTheme {
    static let ground = adaptive(day: 0xFFFFFF, night: 0x0D1615)
    static let surface = adaptive(day: 0xEFF3F1, night: 0x1A2726)
    static let ink = adaptive(day: 0x10201F, night: 0xEAF2F0)
    static let inkMuted = adaptive(day: 0x4E605C, night: 0x9FB3AF)
    static let line = adaptive(day: 0xD5DDDA, night: 0x2B3B39)
    static let lineStrong = adaptive(day: 0x748580, night: 0x738985)

    static let water = adaptive(day: 0x0E4F55, night: 0x0F444A)
    static let waterDeep = adaptive(day: 0x0A4147, night: 0x0B373C)
    static let onWater = adaptive(day: 0xF3FAF8, night: 0xF3FAF8)
    static let foam = adaptive(day: 0xCDE6E2, night: 0xBCDAD6)
    static let onFoam = adaptive(day: 0x0F3236, night: 0x0F3236)
    static let kelp = adaptive(day: 0xEBCB45, night: 0xE3C23C)
    static let onKelp = adaptive(day: 0x1E1B06, night: 0x1E1B06)

    static let river = adaptive(day: 0x0E6670, night: 0x62C5CD)
    static let onRiver = adaptive(day: 0xFFFFFF, night: 0x05282B)
    static let urchin = adaptive(day: 0xAD3325, night: 0xFF9683)
    static let urchinOnWater = adaptive(day: 0xFFA695, night: 0xFFA695)

    static let status = Font.system(size: 26, weight: .semibold)
    static let code = Font.system(size: 64, weight: .semibold).monospacedDigit()
    static let heading = Font.system(size: 17, weight: .semibold)
    static let body = Font.system(size: 15)
    static let button = Font.system(size: 15, weight: .semibold)
    static let fact = Font.system(size: 16, weight: .semibold).monospacedDigit()
    static let small = Font.system(size: 13).monospacedDigit()

    static let radiusScreen: CGFloat = 6
    static let radiusControl: CGFloat = 9

    private static func adaptive(day: UInt32, night: UInt32) -> Color {
        Color(
            nsColor: NSColor(name: nil) { appearance in
                let hex = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? night : day
                return NSColor(
                    srgbRed: CGFloat((hex >> 16) & 0xFF) / 255,
                    green: CGFloat((hex >> 8) & 0xFF) / 255,
                    blue: CGFloat(hex & 0xFF) / 255,
                    alpha: 1)
            }
        )
    }
}

struct OtterButtonStyle: ButtonStyle {
    enum Kind { case primary, secondary, remove }

    var kind: Kind = .secondary
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: OtterTheme.radiusControl)
        configuration.label
            .font(OtterTheme.button)
            .foregroundStyle(kind == .primary ? OtterTheme.onRiver : kind == .remove ? OtterTheme.urchin : OtterTheme.ink)
            .lineLimit(1)
            .fixedSize()
            .padding(.horizontal, 16)
            .frame(minHeight: 36)
            .background(kind == .primary ? OtterTheme.river : configuration.isPressed ? OtterTheme.surface : .clear, in: shape)
            .overlay(shape.fill(.black.opacity(kind == .primary && configuration.isPressed ? 0.14 : 0)))
            .overlay(
                shape.strokeBorder(
                    kind == .primary ? .clear : kind == .remove ? OtterTheme.urchin : OtterTheme.lineStrong))
            .contentShape(shape)
            .opacity(isEnabled ? 1 : 0.45)
    }
}

/// Picks one of two or three options. For more, use a menu.
struct OtterChoice<Value: Hashable>: View {
    let label: String
    let options: [(value: Value, title: String)]
    @Binding var selection: Value
    /// For a row that long translations would overflow.
    var isCompact = false

    var body: some View {
        HStack(spacing: 0) {
            ForEach(options, id: \.value) { option in
                let chosen = option.value == selection
                Button {
                    if !chosen { selection = option.value }
                } label: {
                    Text(option.title)
                        .font(.system(size: isCompact ? 13 : 14, weight: .semibold))
                        .foregroundStyle(chosen ? OtterTheme.ink : OtterTheme.inkMuted)
                        .padding(.horizontal, isCompact ? 8 : 16)
                        .frame(minHeight: 32)
                        .background(
                            chosen ? OtterTheme.ground : .clear,
                            in: RoundedRectangle(cornerRadius: OtterTheme.radiusScreen))
                        .overlay(
                            RoundedRectangle(cornerRadius: OtterTheme.radiusScreen)
                                .strokeBorder(chosen ? OtterTheme.lineStrong : .clear))
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(3)
        .background(OtterTheme.surface, in: RoundedRectangle(cornerRadius: OtterTheme.radiusControl))
        .fixedSize()
        .accessibilityRepresentation {
            Picker(label, selection: $selection) {
                ForEach(options, id: \.value) { Text($0.title).tag($0.value) }
            }
            .pickerStyle(.radioGroup)
        }
    }
}

/// Dropdown menu styled to match Otter's buttons and segmented controls instead of stock NSPopUpButton chrome.
struct OtterMenu<Value: Hashable>: View {
    let label: String
    let options: [(value: Value, title: String)]
    @Binding var selection: Value

    private var currentTitle: String {
        options.first(where: { $0.value == selection })?.title ?? ""
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: OtterTheme.radiusControl)
        Menu {
            Picker(label, selection: $selection) {
                ForEach(options, id: \.value) { option in
                    Text(verbatim: option.title).tag(option.value)
                }
            }
            .pickerStyle(.inline)
            .labelsHidden()
        } label: {
            HStack(spacing: 10) {
                Text(verbatim: currentTitle)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(OtterTheme.ink)
                    .lineLimit(1)
                Image(systemName: "chevron.up.chevron.down")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(OtterTheme.inkMuted)
            }
            .padding(.horizontal, 12)
            .frame(minHeight: 34)
            .background(OtterTheme.surface, in: shape)
            .overlay(shape.strokeBorder(OtterTheme.lineStrong))
            .contentShape(shape)
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .accessibilityLabel(label)
        .accessibilityValue(currentTitle)
    }
}

/// One setting: its name, an optional line that says a state or what to do, and its control.
struct SettingRow<Control: View>: View {
    let label: String
    var note: String?
    var isProblem = false
    @ViewBuilder var control: () -> Control

    var body: some View {
        HStack(spacing: 16) {
            VStack(alignment: .leading, spacing: 0) {
                Text(label).font(OtterTheme.body).foregroundStyle(OtterTheme.ink)
                if let note {
                    Text(note).font(OtterTheme.small)
                        .foregroundStyle(isProblem ? OtterTheme.urchin : OtterTheme.inkMuted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
            HStack(spacing: 12) { control() }
        }
        .padding(.vertical, 7)
        .frame(minHeight: 46)
    }
}

struct OtterLine: View {
    var body: some View { Rectangle().fill(OtterTheme.line).frame(height: 1) }
}
