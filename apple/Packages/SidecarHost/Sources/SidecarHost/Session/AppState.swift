import ApplicationServices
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
    var wifiCongested = false

    var resolutionLabel: String {
        if width > 0 && height > 0 { return "\(width)×\(height)" }
        return "—"
    }

    var statusTitle: String {
        switch state {
        case .waiting: return L("Waiting for tablet")
        case .connected: return L("Preparing screen sharing")
        case .streaming: return L("Sharing screen")
        case .error: return L("Check the connection")
        }
    }
}

final class AppState: ObservableObject {
    @Published var snapshot = SessionSnapshot()
    @Published var screenRecordingAllowed = CGPreflightScreenCaptureAccess()
    /// Accessibility permission: turns tablet touches and pen strokes into Mac input.
    @Published var inputAllowed = AXIsProcessTrusted()
    @Published var isSessionRunning = true
    @Published var transportMode: TransportMode
    @Published var resolution: ResolutionChoice
    @Published var displayScale: DisplayScale
    @Published var fps: FpsChoice
    @Published var bitrate: BitrateChoice
    @Published private(set) var placement = TabletPlacement.load()
    @Published var displayMode: DisplayMode
    @Published private(set) var wifi: WifiSettings

    /// Settings saved before the bundle identifier changed from com.rokpolar.myapp. Copied once
    /// when the new domain has none of them, so the old app's preferences are not lost.
    static let legacyDefaultsDomain = "com.rokpolar.myapp"

    static func migrateLegacyDefaults(
        to defaults: UserDefaults = .standard,
        legacy: [String: Any]? = UserDefaults.standard.persistentDomain(forName: legacyDefaultsDomain)
    ) {
        guard let legacy else { return }
        let keys = legacy.keys.filter { !$0.hasPrefix("NS") && !$0.hasPrefix("Apple") }
        guard !keys.isEmpty, keys.allSatisfy({ defaults.object(forKey: $0) == nil }) else { return }
        for key in keys { defaults.set(legacy[key], forKey: key) }
    }

    init() {
        Self.migrateLegacyDefaults()
        let defaults = UserDefaults.standard
        let env = ProcessInfo.processInfo.environment
        let envTransport = env["OTTER_TRANSPORT"] ?? env["SUBMONITOR_TRANSPORT"]
        let mode: TransportMode
        if let envTransport, let chosen = TransportMode(rawValue: envTransport.lowercased()) {
            mode = chosen
        } else if let stored = defaults.string(forKey: Keys.transport),
            let chosen = TransportMode(rawValue: stored)
        {
            mode = chosen
        } else {
            mode = .adb
        }
        transportMode = mode
        displayScale =
            DisplayScale(rawValue: defaults.integer(forKey: Keys.displayScale)) ?? .standard
        (resolution, fps, bitrate) = Self.loadVideo(for: mode, from: defaults)
        displayMode =
            DisplayMode(rawValue: defaults.string(forKey: Keys.displayMode) ?? "") ?? .extend
        placement = TabletPlacement.load()
        wifi = WifiSettings.load(from: defaults)
    }

    /// USB and Wi-Fi keep separate video choices (plan section 9); the pickers edit the
    /// current connection method's.
    static func loadVideo(for mode: TransportMode, from defaults: UserDefaults) -> (
        ResolutionChoice, FpsChoice, BitrateChoice
    ) {
        if mode == .wifi { return WifiSettings.loadVideo(from: defaults) }
        return (
            ResolutionChoice(rawValue: defaults.string(forKey: Keys.resolution) ?? "") ?? .fit1920,
            FpsChoice(rawValue: defaults.string(forKey: Keys.fps) ?? "") ?? .followTablet,
            BitrateChoice(rawValue: defaults.string(forKey: Keys.bitrate) ?? "") ?? .followTablet
        )
    }

    private var videoKeys: (resolution: String, fps: String, bitrate: String) {
        transportMode == .wifi
            ? (WifiSettings.Keys.resolution, WifiSettings.Keys.fps, WifiSettings.Keys.bitrate)
            : (Keys.resolution, Keys.fps, Keys.bitrate)
    }

    var preferences: StreamPreferences {
        StreamPreferences(
            resolution: resolution, fps: fps, bitrate: bitrate,
            mode: displayMode, displayScale: displayScale)
    }

    /// The saved video choices of `mode`, for a session that connects over a link other than the
    /// selected one.
    func preferences(for mode: TransportMode) -> StreamPreferences {
        let (resolution, fps, bitrate) = Self.loadVideo(for: mode, from: .standard)
        return StreamPreferences(
            resolution: resolution, fps: fps, bitrate: bitrate, mode: displayMode, displayScale: displayScale)
    }

    func apply(_ snapshot: SessionSnapshot) {
        // Streaming snapshots repeat every second with new stats; log only what changes.
        if snapshot.state != self.snapshot.state || snapshot.detail != self.snapshot.detail {
            DiagnosticsLog.shared.add("\(snapshot.state): \(snapshot.statusTitle) | \(snapshot.detail)")
        }
        self.snapshot = snapshot
    }

    func setTransport(_ mode: TransportMode) {
        transportMode = mode
        UserDefaults.standard.set(mode.rawValue, forKey: Keys.transport)
        (resolution, fps, bitrate) = Self.loadVideo(for: mode, from: .standard)
    }

    func setResolution(_ value: ResolutionChoice) {
        resolution = value
        UserDefaults.standard.set(value.rawValue, forKey: videoKeys.resolution)
    }

    func setDisplayScale(_ value: DisplayScale) {
        displayScale = value
        UserDefaults.standard.set(value.rawValue, forKey: Keys.displayScale)
    }

    func setFps(_ value: FpsChoice) {
        fps = value
        UserDefaults.standard.set(value.rawValue, forKey: videoKeys.fps)
    }

    func setBitrate(_ value: BitrateChoice) {
        bitrate = value
        UserDefaults.standard.set(value.rawValue, forKey: videoKeys.bitrate)
    }

    func setPlacement(_ value: TabletPlacement) {
        value.save()
        placement = value
    }

    func setWifi(_ value: WifiSettings) {
        wifi = value
        value.save(to: .standard)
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
