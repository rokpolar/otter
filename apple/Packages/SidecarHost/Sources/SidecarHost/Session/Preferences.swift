import Foundation

enum TransportMode: String, CaseIterable, Identifiable {
    case adb
    case aoa
    case wifi

    var id: String { rawValue }

    var title: String {
        switch self {
        case .adb: return L("USB cable (debugging)")
        case .aoa: return L("USB cable")
        case .wifi: return L("Wi-Fi")
        }
    }

    var isUSB: Bool { self != .wifi }

    /// Wi-Fi writes that make no progress for this long end the session (plan section 9);
    /// USB keeps blocking writes that `close()` ends.
    var writeProgressTimeout: TimeInterval? {
        self == .wifi ? 2 : nil
    }
}

enum ResolutionChoice: String, CaseIterable, Identifiable {
    /// The default: long side 1920 at the device's aspect ratio. Same rule as otter_sidecar/domain/model.py.
    case fit1920
    case fit2560
    case followTablet
    case p1920
    case p1600
    case p1280

    var id: String { rawValue }

    var title: String {
        switch self {
        case .fit1920: return L("1920 long side")
        case .fit2560: return L("2560 long side")
        case .followTablet: return L("Match the tablet")
        case .p1920: return "1920 × 1200"
        case .p1600: return "1600 × 1000"
        case .p1280: return "1280 × 800"
        }
    }

    var size: (Int, Int)? {
        switch self {
        case .fit1920, .fit2560, .followTablet: return nil
        case .p1920: return (1920, 1200)
        case .p1600: return (1600, 1000)
        case .p1280: return (1280, 800)
        }
    }

    /// The long side to scale down to at the tablet's ratio.
    var longSide: Int? {
        switch self {
        case .fit1920: return 1920
        case .fit2560: return 2560
        case .followTablet, .p1920, .p1600, .p1280: return nil
        }
    }

    /// Can be sharper than 1920, if the tablet asks for more.
    var isAbove1920: Bool { self == .fit2560 || self == .followTablet }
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
        case .followTablet: return L("Match the tablet")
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
    case mbps4
    case mbps8
    case mbps18
    case mbps30

    var id: String { rawValue }

    var title: String {
        switch self {
        case .followTablet: return L("Match the tablet")
        case .mbps4: return "4 Mbps"
        case .mbps8: return "8 Mbps"
        case .mbps18: return "18 Mbps"
        case .mbps30: return "30 Mbps"
        }
    }

    var value: Int? {
        switch self {
        case .followTablet: return nil
        case .mbps4: return 4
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

/// The size a tablet asked for in its HELLO.
struct TabletSize: Equatable {
    var width: Int
    var height: Int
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
    func resolve(tabletWidth: Int, tabletHeight: Int, tabletFps: Int, tabletBitrate: Int) -> VideoSettings {
        var width = Double(tabletWidth)
        var height = Double(tabletHeight)
        switch (resolution.longSide, resolution.size) {
        case (let longSide?, _):
            let scale = min(1, Double(longSide) / max(width, height, 1))
            (width, height) = (width * scale, height * scale)
        case (_, let fixed?):
            // Fixed choices are landscape; a device connected in portrait gets them turned.
            (width, height) = height > width ? (Double(fixed.1), Double(fixed.0)) : (Double(fixed.0), Double(fixed.1))
        default:
            break
        }
        let (fittedWidth, fittedHeight) = Self.fitToEncoder(width, height)
        return VideoSettings(
            width: fittedWidth,
            height: fittedHeight,
            fps: fps.value ?? tabletFps,
            bitrateMbps: bitrate.value ?? tabletBitrate
        )
    }

    /// Why the picture is smaller than one side asked for. The host only scales down, so a sharper
    /// picture needs both settings. Same rule as Options.resolution_note in otter_sidecar/domain/model.py.
    func resolutionNote(for tablet: TabletSize, overWifi: Bool) -> String? {
        let video = resolve(tabletWidth: tablet.width, tabletHeight: tablet.height, tabletFps: 0, tabletBitrate: 0)
        let asked = max(tablet.width, tablet.height)
        let size = "\(tablet.width)×\(tablet.height)"
        // Rounding to an even size is not a reduction, and followTablet only meets encoder limits.
        if resolution != .followTablet, max(video.width, video.height) < asked - 1 {
            return String(
                format: L("The tablet asked for %@. This setting reduces it to %@."),
                size, "\(video.width)×\(video.height)")
        }
        // Over USB a tablet asks for its own size by default, so there is nothing to raise.
        if overWifi, resolution.isAbove1920, asked <= 1920 {
            return String(
                format: L("The tablet asked for %@. For a sharper picture, raise the resolution on the tablet too."), size)
        }
        return nil
    }
}

/// Wi-Fi settings kept apart from the USB transport choice and the USB video preferences.
/// Settings from 1.2.0 have none of these keys, which means sharing off.
struct WifiSettings: Equatable {
    /// Listen for paired tablets, advertise this Mac on the local network, and allow USB-assisted
    /// pairing. Off until the user turns it on.
    var sharingEnabled = false
    /// Give a tablet that offers it over USB a Wi-Fi credential without asking, while sharing is
    /// on. Off by default; the per-tablet button works either way.
    var autoPairUSB = false
    /// The one interface to serve, by BSD name; empty serves every private/hotspot interface.
    var interface = ""

    /// Video defaults for Wi-Fi: long side 1920, 30 fps, 8 Mbps, the same as the tablet's.
    static let defaultVideo = StreamPreferences(resolution: .fit1920, fps: .fps30, bitrate: .mbps8)

    enum Keys {
        static let sharingEnabled = "wifiSharingEnabled"
        static let autoPairUSB = "wifiAutoPairUSB"
        /// Read by `LocalNetworkPolicy.current()` on any thread.
        static let interface = "wifiInterface"
        static let resolution = "macWifiResolution"
        static let fps = "macWifiFps"
        static let bitrate = "macWifiBitrate"
    }

    static func load(from defaults: UserDefaults) -> Self {
        Self(
            sharingEnabled: defaults.bool(forKey: Keys.sharingEnabled),
            autoPairUSB: defaults.bool(forKey: Keys.autoPairUSB),
            interface: defaults.string(forKey: Keys.interface) ?? "")
    }

    func save(to defaults: UserDefaults) {
        defaults.set(sharingEnabled, forKey: Keys.sharingEnabled)
        defaults.set(autoPairUSB, forKey: Keys.autoPairUSB)
        defaults.set(interface, forKey: Keys.interface)
    }

    /// The Wi-Fi video choices, stored separately from USB; missing keys use `defaultVideo`. 8 Mbps
    /// blurs text above 1920, so there an unset bitrate is the tablet's: it asks for more only when
    /// it asks for more pixels, and for less when its user lowers the quality.
    static func loadVideo(from defaults: UserDefaults) -> (ResolutionChoice, FpsChoice, BitrateChoice) {
        let resolution =
            ResolutionChoice(rawValue: defaults.string(forKey: Keys.resolution) ?? "") ?? defaultVideo.resolution
        return (
            resolution,
            FpsChoice(rawValue: defaults.string(forKey: Keys.fps) ?? "") ?? defaultVideo.fps,
            BitrateChoice(rawValue: defaults.string(forKey: Keys.bitrate) ?? "")
                ?? (resolution.isAbove1920 ? .followTablet : defaultVideo.bitrate)
        )
    }
}
