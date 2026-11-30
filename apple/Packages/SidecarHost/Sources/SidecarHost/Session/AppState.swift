import Combine
import CoreGraphics
import Foundation

enum ConnectionState {
    case waiting
    case connected
    case streaming
    case error
}

struct SessionSnapshot {
    var state: ConnectionState = .waiting
    var detail: String = ""
    var width: Int = 0
    var height: Int = 0
    var fps: Int = 0
    var bitrateMbps: Int = 0
    var measuredFps: Int = 0
    var transferMbps: Double = 0
    var usbLink: USBLinkInfo?
    var framesDropped: Int = 0
    var displayID: UInt32 = 0

    var resolutionLabel: String {
        if width > 0 && height > 0 { return "\(width)×\(height)" }
        return "—"
    }

    var statusTitle: String {
        switch state {
        case .waiting: return "태블릿 연결 대기 중"
        case .connected: return "화면 공유 준비 중"
        case .streaming: return "화면 공유 중"
        case .error: return "연결을 확인하세요"
        }
    }

    var statusHint: String {
        if !detail.isEmpty { return detail }
        switch state {
        case .waiting: return "Connect a USB-C cable and open SubMonitor on Android"
        case .connected: return "Negotiating stream…"
        case .streaming: return "Drag windows onto the SubMonitor display"
        case .error: return "Check the cable and USB debugging"
        }
    }
}

final class AppState: ObservableObject {
    @Published var snapshot = SessionSnapshot()
    @Published var screenRecordingAllowed = CGPreflightScreenCaptureAccess()
    @Published var isSessionRunning = true
    @Published var transportMode: TransportMode
    @Published var resolution: ResolutionChoice
    @Published var displayScale: DisplayScale
    @Published var fps: FpsChoice
    @Published var bitrate: BitrateChoice
    @Published private(set) var placement = TabletPlacement.load()
    @Published var displayMode: DisplayMode

    init() {
        let defaults = UserDefaults.standard
        let env = ProcessInfo.processInfo.environment["SUBMONITOR_TRANSPORT"]
        if let env, let mode = TransportMode(rawValue: env.lowercased()) {
            transportMode = mode
        } else if let stored = defaults.string(forKey: Keys.transport),
            let mode = TransportMode(rawValue: stored)
        {
            transportMode = mode
        } else {
            transportMode = .adb
        }
        resolution =
            ResolutionChoice(rawValue: defaults.string(forKey: Keys.resolution) ?? "")
            ?? .followTablet
        displayScale =
            DisplayScale(rawValue: defaults.integer(forKey: Keys.displayScale)) ?? .standard
        fps = FpsChoice(rawValue: defaults.string(forKey: Keys.fps) ?? "") ?? .followTablet
        bitrate =
            BitrateChoice(rawValue: defaults.string(forKey: Keys.bitrate) ?? "") ?? .followTablet
        displayMode =
            DisplayMode(rawValue: defaults.string(forKey: Keys.displayMode) ?? "") ?? .extend
    }

    var preferences: StreamPreferences {
        StreamPreferences(
            resolution: resolution, fps: fps, bitrate: bitrate,
            mode: displayMode, displayScale: displayScale)
    }

    func apply(_ snapshot: SessionSnapshot) {
        self.snapshot = snapshot
    }

    func setTransport(_ mode: TransportMode) {
        transportMode = mode
        UserDefaults.standard.set(mode.rawValue, forKey: Keys.transport)
    }

    func setResolution(_ value: ResolutionChoice) {
        resolution = value
        UserDefaults.standard.set(value.rawValue, forKey: Keys.resolution)
    }

    func setDisplayScale(_ value: DisplayScale) {
        displayScale = value
        UserDefaults.standard.set(value.rawValue, forKey: Keys.displayScale)
    }

    func setFps(_ value: FpsChoice) {
        fps = value
        UserDefaults.standard.set(value.rawValue, forKey: Keys.fps)
    }

    func setBitrate(_ value: BitrateChoice) {
        bitrate = value
        UserDefaults.standard.set(value.rawValue, forKey: Keys.bitrate)
    }

    func setPlacement(_ value: TabletPlacement) {
        value.save()
        placement = value
    }

    func setDisplayMode(_ value: DisplayMode) {
        displayMode = value
        UserDefaults.standard.set(value.rawValue, forKey: Keys.displayMode)
    }

    private enum Keys {
        static let transport = "transportMode"
        static let resolution = "macResolution"
        static let displayScale = "macExtendedDisplayScale"
        static let fps = "macFps"
        static let bitrate = "macBitrate"
        static let displayMode = "displayMode"
    }
}
