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
    /// The default: long side 1920 at the device's aspect ratio. Same rule as otter_sidecar/model.py.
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

    /// The device's size with its long side scaled to `target`, never upscaled; the short side
    /// even, 640...2400. Portrait stays portrait. 3200x2000 at full size holds macOS capture to
    /// about 41 fps (docs/BENCHMARKS.md section 8).
    static func fitLongSide(_ width: Int, _ height: Int, to target: Int) -> (Int, Int) {
        let long = max(width, height)
        guard long > target else { return (width, height) }
        let short = min(2400, max(640, Int((Double(min(width, height)) * Double(target) / Double(long)).rounded()))) & ~1
        return width >= height ? (target, short) : (short, target)
    }

    /// Encoder limits: long side 640...3840, short side 640...2400, in the device's orientation.
    /// A dimension below 640 takes the default for its side (1920 long, 1200 short).
    static func clampToEncoder(_ width: Int, _ height: Int) -> (Int, Int) {
        let portrait = height > width
        func clamp(_ value: Int, long: Bool) -> Int {
            value < 640 ? (long ? 1920 : 1200) : min(value, long ? 3840 : 2400)
        }
        return (clamp(width, long: !portrait), clamp(height, long: portrait))
    }

    func resolve(tabletWidth: Int, tabletHeight: Int, tabletFps: Int, tabletBitrate: Int) -> (
        width: Int, height: Int, fps: Int, bitrate: Int
    ) {
        let (width, height): (Int, Int)
        switch (resolution, resolution.size) {
        case (.fit1920, _):
            (width, height) = Self.fitLongSide(tabletWidth, tabletHeight, to: 1920)
        case (_, let fixed?):
            // Fixed choices are landscape; a device connected in portrait gets them turned.
            (width, height) = tabletHeight > tabletWidth ? (fixed.1, fixed.0) : fixed
        default:
            (width, height) = (tabletWidth, tabletHeight)
        }
        return (
            width,
            height,
            fps.value ?? tabletFps,
            bitrate.value ?? tabletBitrate
        )
    }
}
