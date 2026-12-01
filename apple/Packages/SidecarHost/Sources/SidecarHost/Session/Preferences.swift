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
    case followTablet
    case p1920
    case p1600
    case p1280

    var id: String { rawValue }

    var title: String {
        switch self {
        case .followTablet: return L("Follow tablet")
        case .p1920: return "1920 × 1200"
        case .p1600: return "1600 × 1000"
        case .p1280: return "1280 × 800"
        }
    }

    var size: (Int, Int)? {
        switch self {
        case .followTablet: return nil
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

    func resolve(tabletWidth: Int, tabletHeight: Int, tabletFps: Int, tabletBitrate: Int) -> (
        width: Int, height: Int, fps: Int, bitrate: Int
    ) {
        let size = resolution.size
        let width = size?.0 ?? tabletWidth
        let height = size?.1 ?? tabletHeight
        return (
            width,
            height,
            fps.value ?? tabletFps,
            bitrate.value ?? tabletBitrate
        )
    }
}
