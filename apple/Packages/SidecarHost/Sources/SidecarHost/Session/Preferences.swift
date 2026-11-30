import Foundation

enum TransportMode: String, CaseIterable, Identifiable {
    case adb
    case aoa

    var id: String { rawValue }

    var title: String {
        switch self {
        case .adb: return "ADB · USB 디버깅"
        case .aoa: return "AOA · USB 액세서리"
        }
    }

    var subtitle: String {
        switch self {
        case .adb: return "태블릿의 개발자 옵션에서 USB 디버깅을 켜 주세요."
        case .aoa: return "USB 디버깅 없이 연결합니다. 케이블을 연결하면 태블릿 앱이 열립니다."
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
        case .followTablet: return "태블릿 설정 따르기"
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
        case .followTablet: return "태블릿 설정 따르기"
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
        case .followTablet: return "태블릿 설정 따르기"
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
        case .extend: return "화면 확장"
        case .mirror: return "화면 미러링"
        }
    }

    var subtitle: String {
        switch self {
        case .extend: return "태블릿을 확장 디스플레이로 사용합니다. 배치를 바꾸면 바로 적용됩니다."
        case .mirror: return "Mac 화면을 태블릿에 표시합니다. 터치와 펜으로 Mac을 조작할 수 있습니다."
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
        case .left: return "왼쪽"
        case .right: return "오른쪽"
        case .above: return "위쪽"
        case .below: return "아래쪽"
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
