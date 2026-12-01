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
    /// The default: 1920 wide at the tablet's aspect ratio. Same rule as otter_sidecar/model.py.
    case fit1920
    case followTablet
    case p1920
    case p1600
    case p1280

    var id: String { rawValue }

    var title: String {
        switch self {
        case .fit1920: return L("1920 wide (tablet ratio)")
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

    /// The tablet's size scaled to `target` wide, never upscaled; height even, 640...2400.
    /// 3200x2000 at full size holds macOS capture to about 41 fps (docs/BENCHMARKS.md section 8).
    static func fitWidth(_ width: Int, _ height: Int, to target: Int) -> (Int, Int) {
        guard width > target else { return (width, height) }
        let scaled = Int((Double(height) * Double(target) / Double(width)).rounded())
        return (target, min(2400, max(640, scaled)) & ~1)
    }

    func resolve(tabletWidth: Int, tabletHeight: Int, tabletFps: Int, tabletBitrate: Int) -> (
        width: Int, height: Int, fps: Int, bitrate: Int
    ) {
        let size =
            resolution == .fit1920
            ? Self.fitWidth(tabletWidth, tabletHeight, to: 1920) : resolution.size ?? (tabletWidth, tabletHeight)
        let (width, height) = size
        return (
            width,
            height,
            fps.value ?? tabletFps,
            bitrate.value ?? tabletBitrate
        )
    }
}
