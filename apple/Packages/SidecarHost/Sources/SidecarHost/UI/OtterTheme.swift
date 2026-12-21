import AppKit
import SwiftUI

/// Adaptive Otter Studio palette anchored on the brand teal (#1A8299).
enum OtterTheme {
    static let canvas = adaptive(light: 0xF2F6F8, dark: 0x0D1418)
    static let surface = adaptive(light: 0xFFFFFF, dark: 0x141F26)
    static let surfaceAlt = adaptive(light: 0xEBF1F4, dark: 0x1B2A33)
    static let border = adaptive(light: 0xD4E0E6, dark: 0x263945)

    static let accent = adaptive(light: 0x0E748A, dark: 0x43BFD6)
    static let accentLogo = Color(red: 0x1A / 255.0, green: 0x82 / 255.0, blue: 0x99 / 255.0)
    static let onAccent = adaptive(light: 0xFFFFFF, dark: 0x04242C)
    static let accentSoft = adaptive(light: 0xE3F4F8, dark: 0x10323B)
    static let accentBorder = adaptive(light: 0xB3DFE9, dark: 0x1F5A6A)

    static let textPrimary = adaptive(light: 0x0F1D24, dark: 0xEDF4F7)
    static let textSecondary = adaptive(light: 0x526570, dark: 0x8FA5B2)

    static let statusWaiting = adaptive(light: 0x607580, dark: 0x8FA5B2)
    static let statusConnecting = adaptive(light: 0xB4690E, dark: 0xF5B74F)
    static let statusStreaming = adaptive(light: 0x12805C, dark: 0x3DD69C)
    static let statusError = adaptive(light: 0xC4312B, dark: 0xFF7B73)

    private static func adaptive(light: UInt32, dark: UInt32) -> Color {
        Color(
            nsColor: NSColor(name: nil) { appearance in
                let isDark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
                let hex = isDark ? dark : light
                return NSColor(
                    srgbRed: CGFloat((hex >> 16) & 0xFF) / 255.0,
                    green: CGFloat((hex >> 8) & 0xFF) / 255.0,
                    blue: CGFloat(hex & 0xFF) / 255.0,
                    alpha: 1.0
                )
            }
        )
    }
}

/// Studio card container replacing macOS System Settings Form sections.
struct OtterCard<Content: View>: View {
    var title: String?
    var icon: String?
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            if let title {
                HStack(spacing: 8) {
                    if let icon {
                        Image(systemName: icon)
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(OtterTheme.accent)
                            .accessibilityHidden(true)
                    }
                    Text(title)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(OtterTheme.textPrimary)
                }
            }
            content()
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(OtterTheme.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .strokeBorder(OtterTheme.border, lineWidth: 1)
        )
    }
}

/// Compact monospaced telemetry tile for live stream metrics.
struct OtterStatTile: View {
    let label: String
    let value: String

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.caption)
                .foregroundStyle(OtterTheme.textSecondary)
                .lineLimit(1)
            Text(value)
                .font(.callout.weight(.semibold).monospacedDigit())
                .foregroundStyle(OtterTheme.textPrimary)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(OtterTheme.surfaceAlt, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .strokeBorder(OtterTheme.border.opacity(0.7), lineWidth: 1)
        )
    }
}

/// Brand emblem in the header using Otter's silhouette teal.
struct OtterBrandMark: View {
    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .fill(
                    LinearGradient(
                        colors: [OtterTheme.accentLogo, OtterTheme.accent],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )
            Image(systemName: "display.2")
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(.white)
        }
        .frame(width: 34, height: 34)
        .accessibilityHidden(true)
    }
}

struct OtterPrimaryButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.callout.weight(.semibold))
            .foregroundStyle(OtterTheme.onAccent)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .background(
                OtterTheme.accent.opacity(configuration.isPressed ? 0.8 : 1.0),
                in: RoundedRectangle(cornerRadius: 10, style: .continuous)
            )
            .opacity(isEnabled ? 1.0 : 0.45)
    }
}

struct OtterSecondaryButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.callout.weight(.medium))
            .foregroundStyle(OtterTheme.textPrimary)
            .padding(.horizontal, 12)
            .padding(.vertical, 7)
            .background(
                (configuration.isPressed ? OtterTheme.accentSoft : OtterTheme.surfaceAlt),
                in: RoundedRectangle(cornerRadius: 9, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .strokeBorder(OtterTheme.border, lineWidth: 1)
            )
            .opacity(isEnabled ? 1.0 : 0.45)
    }
}
