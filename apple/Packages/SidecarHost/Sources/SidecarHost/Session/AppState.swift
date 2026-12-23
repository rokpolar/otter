import AppKit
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

struct SessionSnapshot: Equatable {
    var state: ConnectionState = .waiting
    var detail: String = ""
    var video: VideoSettings?
    var measuredFps: Int = 0
    var transferMbps: Double = 0
    var usbLink: USBLinkInfo?
    var framesDropped: Int = 0
    var displayID: UInt32 = 0
    var wifiCongested = false
    /// The link the session is on: the selected one, or Wi-Fi when a paired tablet got there first.
    var link: TransportMode?
    /// What the connected tablet asked for, before this Mac's resolution setting.
    var tabletSize: TabletSize?
    /// Human-readable name of the connected tablet (e.g. "Lenovo Yoga Tab").
    var tabletName: String? = nil

    /// The snapshot without the measurements that change every two seconds while streaming.
    var withoutMeasurements: Self {
        var copy = self
        copy.measuredFps = 0
        copy.transferMbps = 0
        copy.framesDropped = 0
        if state == .streaming { copy.detail = "" }
        return copy
    }
}

/// Announces new stream measurements, so only the line that shows them is redrawn.
final class StreamMeasurements: ObservableObject {}

final class AppState: ObservableObject {
    /// Announced when anything but the measurements changes; `measurements` announces those.
    private(set) var snapshot = SessionSnapshot()
    let measurements = StreamMeasurements()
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
    @Published private(set) var memory = ConnectionMemory()
    @Published private(set) var language: AppLanguage
    @Published var askedForScreen = false
    /// This Mac's displays, without the one Otter creates for the tablet.
    @Published private(set) var displays: [LayoutDisplay] = []
    private var displayNames: [CGDirectDisplayID: String] = [:]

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
        language = AppLanguage(rawValue: defaults.string(forKey: Keys.language) ?? "") ?? .system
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
        Localization.use(LocalizationTable(language))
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
            DiagnosticsLog.shared.add("\(snapshot.state): \(snapshot.detail)")
        }
        let wasLost = memory.lostLink != nil
        var memory = memory
        memory.observe(from: self.snapshot, to: snapshot)
        if memory != self.memory { self.memory = memory }
        let displayChanged = snapshot.displayID != self.snapshot.displayID
        if snapshot.withoutMeasurements != self.snapshot.withoutMeasurements {
            objectWillChange.send()
        } else if snapshot.measuredFps != self.snapshot.measuredFps {
            measurements.objectWillChange.send()
        }
        self.snapshot = snapshot
        if displayChanged { refreshDisplays() }
        if !wasLost, memory.lostLink != nil {
            // A tablet put away on purpose looks the same; go back to waiting after a while.
            after(30) { $0.memory.forgetLost() }
        }
    }

    /// A settings change is about to restart the session.
    func willRestart() {
        memory.restart(from: snapshot.state)
        if memory.isRestarting { after(8) { $0.memory.restartTookTooLong() } }
    }

    func forgetConnection() { memory.reset() }

    /// Runs `change` unless the memory has changed by then.
    private func after(_ seconds: TimeInterval, _ change: @escaping (AppState) -> Void) {
        let expected = memory
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { [weak self] in
            guard let self, self.memory == expected else { return }
            change(self)
        }
    }

    // MARK: - Displays

    func refreshDisplays() {
        displays = DisplayArranger.displays().filter { $0.id != snapshot.displayID && !VirtualDisplay.isOurs($0.id) }
        displayNames = Dictionary(uniqueKeysWithValues: NSScreen.screens.compactMap { screen in
            guard let id = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber
            else { return nil }
            return (id.uint32Value, screen.localizedName)
        })
    }

    /// "Mac" while there is only one display to tell apart.
    func name(of display: LayoutDisplay) -> String {
        displays.count > 1 ? displayNames[display.id] ?? String(format: L("Display %@"), "\(display.id)") : "Mac"
    }

    private var neighbor: String {
        let main = CGMainDisplayID()
        let display = displays.first { $0.uuid == placement.anchor }
            ?? displays.first { $0.id == main } ?? displays.first
        return display.map(name) ?? "Mac"
    }

    func status(invitation: InvitationBook.Open?, wifiProblem: String?) -> HostStatus {
        HostStatus(HostStatus.Input(
            snapshot: snapshot, memory: memory, isRunning: isSessionRunning,
            screenAllowed: screenRecordingAllowed, askedForScreen: askedForScreen, inputAllowed: inputAllowed,
            invitation: invitation, wifiProblem: wifiProblem,
            mode: displayMode, side: placement.edge, neighbor: neighbor))
    }

    func setTransport(_ mode: TransportMode) {
        transportMode = mode
        UserDefaults.standard.set(mode.rawValue, forKey: Keys.transport)
        (resolution, fps, bitrate) = Self.loadVideo(for: mode, from: .standard)
    }

    func setResolution(_ value: ResolutionChoice) {
        resolution = value
        UserDefaults.standard.set(value.rawValue, forKey: videoKeys.resolution)
        // Over Wi-Fi a bitrate nobody chose depends on the resolution.
        bitrate = Self.loadVideo(for: transportMode, from: .standard).2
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

    /// USB and Wi-Fi keep separate choices, and a Wi-Fi tablet can connect in a USB mode. The main
    /// window changes the choice of the link in use.
    private var linkInUse: TransportMode { snapshot.link ?? transportMode }

    var priority: StreamPriority {
        StreamPriority(
            linkInUse.isUSB == transportMode.isUSB ? bitrate : preferences(for: linkInUse).bitrate,
            streaming: snapshot.video?.bitrateMbps)
    }

    func setBitrateInUse(_ value: BitrateChoice) {
        if linkInUse.isUSB == transportMode.isUSB { return setBitrate(value) }
        objectWillChange.send()
        UserDefaults.standard.set(
            value.rawValue, forKey: linkInUse == .wifi ? WifiSettings.Keys.bitrate : Keys.bitrate)
    }

    /// Why the picture on the tablet is smaller than one side asked for. Only for the link whose
    /// choices Settings shows.
    var resolutionNote: String? {
        guard snapshot.state == .streaming, let tablet = snapshot.tabletSize,
            linkInUse.isUSB == transportMode.isUSB
        else { return nil }
        return preferences.resolutionNote(for: tablet, overWifi: linkInUse == .wifi)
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

    /// Changes the language of everything on screen. Returns how to translate text that was looked
    /// up before the change and kept.
    func setLanguage(_ value: AppLanguage, translation: LocalizationTable? = nil) -> (String) -> String {
        let (old, new) = (Localization.current, translation ?? LocalizationTable(value))
        let retranslate = { new.retranslate($0, from: old) }
        Localization.use(new)
        language = value
        UserDefaults.standard.set(value.rawValue, forKey: Keys.language)
        snapshot.detail = retranslate(snapshot.detail)
        if memory.problem != nil {
            memory.translateProblem(retranslate)
            // The timer that forgets a lost connection waits for an unchanged memory.
            if memory.lostLink != nil { after(30) { $0.memory.forgetLost() } }
        }
        return retranslate
    }

    private enum Keys {
        static let language = "language"
        static let transport = "transportMode"
        static let resolution = "macResolution"
        static let displayScale = "macExtendedDisplayScale"
        static let fps = "macFps"
        static let bitrate = "macBitrate"
        static let displayMode = "displayMode"
    }
}
