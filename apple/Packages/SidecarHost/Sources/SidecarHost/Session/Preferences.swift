import Foundation

enum TransportMode: String, CaseIterable, Identifiable {
    case adb
    case aoa

    var id: String { rawValue }

    var title: String {
        switch self {
        case .adb: return L("ADB · USB debugging")
        case .aoa: return L("AOA · USB accessory")
        }
    }

    var subtitle: String {
        switch self {
        case .adb: return L("Turn on USB debugging in the tablet's developer options.")
        case .aoa: return L("Connects without USB debugging. The tablet app opens when you plug in the cable.")
        }
    }
}

enum ResolutionChoice: String, CaseIterable, Identifiable {
    /// The default: long side 1920 at the device's aspect ratio. Same rule as otter_sidecar/domain/model.py.
    case fit1920
    case followTablet
    case p1920
    case p1600
    case p1280

    var id: String { rawValue }

    var title: String {
        switch self {
        case .fit1920: return L("1920 long side (device ratio)")
        case .followTablet: return L("Follow tablet")
        case .p1920: return "1920 × 1200"
        case .p1600: return "1600 × 1000"
        case .p1280: return "1280 × 800"
        }
    }

    var size: (Int, Int)? {
        switch self {
        case .fit1920, .followTablet: return nil
        case .p1920: return (1920, 1200)
        case .p1600: return (1600, 1000)
        case .p1280: return (1280, 800)
        }
    }
}

struct DisplayScale: RawRepresentable, Equatable {
    static let range = 100...200
    static let step = 5
    static let standard = Self(rawValue: 100)!

    let rawValue: Int

    init?(rawValue: Int) {
        guard Self.range.contains(rawValue), rawValue.isMultiple(of: Self.step) else {
            return nil
        }
        self.rawValue = rawValue
    }

    func logicalDimension(for pixels: Int) -> Int {
        (pixels * 100 + rawValue / 2) / rawValue
    }
}

enum FpsChoice: String, CaseIterable, Identifiable {
    case followTablet
    case fps60
    case fps30

    var id: String { rawValue }

    var title: String {
        switch self {
        case .followTablet: return L("Follow tablet")
        case .fps60: return "60 fps"
        case .fps30: return "30 fps"
        }
    }

    var value: Int? {
        switch self {
        case .followTablet: return nil
        case .fps60: return 60
        case .fps30: return 30
        }
    }
}

enum BitrateChoice: String, CaseIterable, Identifiable {
    case followTablet
    case mbps8
    case mbps18
    case mbps30

    var id: String { rawValue }

    var title: String {
        switch self {
        case .followTablet: return L("Follow tablet")
        case .mbps8: return "8 Mbps"
        case .mbps18: return "18 Mbps"
        case .mbps30: return "30 Mbps"
        }
    }

    var value: Int? {
        switch self {
        case .followTablet: return nil
        case .mbps8: return 8
        case .mbps18: return 18
        case .mbps30: return 30
        }
    }
}

enum DisplayMode: String, CaseIterable, Identifiable {
    case extend
    case mirror

    var id: String { rawValue }

    var title: String {
        switch self {
        case .extend: return L("Extend")
        case .mirror: return L("Mirror")
        }
    }

    var subtitle: String {
        switch self {
        case .extend: return L("Uses the tablet as an extended display. Position changes apply right away.")
        case .mirror: return L("Shows the Mac screen on the tablet. You can control the Mac with touch and pen.")
        }
    }
}

enum DisplayPosition: String, Codable, CaseIterable, Identifiable {
    case left
    case right
    case above
    case below

    var id: String { rawValue }

    var title: String {
        switch self {
        case .left: return L("Left")
        case .right: return L("Right")
        case .above: return L("Above")
        case .below: return L("Below")
        }
    }
}

struct StreamPreferences {
    var resolution: ResolutionChoice
    var fps: FpsChoice
    var bitrate: BitrateChoice
    var mode: DisplayMode = .extend
    var displayScale: DisplayScale = .standard

    /// One line for the diagnostics report, in the raw values the settings store uses.
    var diagnosticsSummary: String {
        "mode=\(mode.rawValue) resolution=\(resolution.rawValue) fps=\(fps.rawValue) "
            + "bitrate=\(bitrate.rawValue) scale=\(displayScale.rawValue)%"
    }

    /// Scales both sides together, keeping the ratio and orientation, until the long side is
    /// at most 3840 and the short side 640...2400. Same rule as otter_sidecar/domain/model.py.
    static func fitToEncoder(_ width: Double, _ height: Double) -> (Int, Int) {
        func even(_ value: Double) -> Int { max(2, Int(value.rounded()) & ~1) }
        let long = max(width, height, 1)
        let short = max(min(width, height), 1)
        var scale = min(1, 3840 / long, 2400 / short)
        if short * scale < 640 { scale = 640 / short }
        let (l, s) = (min(3840, even(long * scale)), even(short * scale))
        return width >= height ? (l, s) : (s, l)
    }

    /// Orientation and ratio come from the device's own HELLO; the encoder limits are applied
    /// last. 3200x2000 at full size holds macOS capture to about 41 fps (docs/BENCHMARKS.md
    /// section 8), so the default scales the long side down to 1920, never up.
    func resolve(tabletWidth: Int, tabletHeight: Int, tabletFps: Int, tabletBitrate: Int) -> (
        width: Int, height: Int, fps: Int, bitrate: Int
    ) {
        var width = Double(tabletWidth)
        var height = Double(tabletHeight)
        switch (resolution, resolution.size) {
        case (.fit1920, _):
            let scale = min(1, 1920 / max(width, height, 1))
            (width, height) = (width * scale, height * scale)
        case (_, let fixed?):
            // Fixed choices are landscape; a device connected in portrait gets them turned.
            (width, height) = height > width ? (Double(fixed.1), Double(fixed.0)) : (Double(fixed.0), Double(fixed.1))
        default:
            break
        }
        let (fittedWidth, fittedHeight) = Self.fitToEncoder(width, height)
        return (
            fittedWidth,
            fittedHeight,
            fps.value ?? tabletFps,
            bitrate.value ?? tabletBitrate
        )
    }
}

/// Which link the host uses to reach the tablet. Absent or unknown stored values mean USB, so
/// settings from 1.2.0 and earlier keep working; Wi-Fi becomes selectable once pairing lands (W2).
enum ConnectionLink: String, CaseIterable, Identifiable {
    case usb
    case wifi

    var id: String { rawValue }
}

/// Link settings kept apart from the USB `TransportMode` and the video preferences.
struct ConnectionSettings: Equatable {
    var link: ConnectionLink = .usb
    /// Connect to the paired tablet over Wi-Fi without asking. Off unless the user opts in.
    var wifiAutoConnect = false

    /// Video defaults for Wi-Fi: long side 1920, 30 fps, 8 Mbps, the same as the tablet's.
    static let wifiVideo = StreamPreferences(resolution: .fit1920, fps: .fps30, bitrate: .mbps8)

    enum Keys {
        static let link = "connectionLink"
        static let wifiAutoConnect = "wifiAutoConnect"
    }

    static func load(from defaults: UserDefaults) -> Self {
        Self(
            link: ConnectionLink(rawValue: defaults.string(forKey: Keys.link) ?? "") ?? .usb,
            wifiAutoConnect: defaults.bool(forKey: Keys.wifiAutoConnect))
    }

    func save(to defaults: UserDefaults) {
        defaults.set(link.rawValue, forKey: Keys.link)
        defaults.set(wifiAutoConnect, forKey: Keys.wifiAutoConnect)
    }
}
