import AppKit
import ApplicationServices
import Combine
import CoreGraphics
import Foundation
import Network

/// Coordinates session generations, permission refreshes, and status bar updates on macOS.
public final class SidecarController: ObservableObject {
    public static let shared = SidecarController()

    let appState = AppState()
    let wifi = WifiService()
    private lazy var statusBar = StatusBarController(controller: self)
    private var session: StreamSession?
    private var started = false
    private var sessionGeneration = 0

    private var recovery = WifiRecovery()
    private let paths = NWPathMonitor()
    private var observers = Set<AnyCancellable>()
    /// The user asked for a pairing code and Wi-Fi isn't listening yet.
    @Published private(set) var isPreparingCode = false
    /// Open the app's windows; the main window sets these, and the menu bar uses them. Until it has
    /// appeared once, opening the app again makes SwiftUI show it.
    var showMainWindow: () -> Void = { NSWorkspace.shared.open(Bundle.main.bundleURL) }
    var showSettings: () -> Void = { NSWorkspace.shared.open(Bundle.main.bundleURL) }

    private init() {
        let center = NSWorkspace.shared.notificationCenter
        center.publisher(for: NSWorkspace.willSleepNotification).sink { [weak self] _ in
            guard let self else { return }
            self.recovery.sleep()
            self.sessionGeneration += 1
            self.session?.stop()
            self.wifi.setSharing(false)
        }.store(in: &observers)
        center.publisher(for: NSWorkspace.didWakeNotification).sink { [weak self] _ in
            guard let self else { return }
            self.recovery.wake()
            self.syncWifiSharing()
            self.tick()
        }.store(in: &observers)
        paths.pathUpdateHandler = { [weak self] _ in
            DispatchQueue.main.async { self?.checkInterfaces() }
        }
        paths.start(queue: DispatchQueue(label: "com.rokpolar.otter.paths"))
        // DHCP renewals on the same path need not change NWPath.
        Timer.publish(every: 3, on: .main, in: .common).autoconnect().sink { [weak self] _ in
            self?.checkInterfaces()
        }.store(in: &observers)
        wifi.onListenerChange = { [weak self] in self?.listenerChanged() }
        wifi.onSharingFailed = { [weak self] in
            guard let self else { return }
            var settings = self.appState.wifi
            settings.sharingEnabled = false
            self.appState.setWifi(settings)
            self.isPreparingCode = false
        }
        NotificationCenter.default.publisher(for: NSApplication.didChangeScreenParametersNotification)
            .sink { [weak self] _ in self?.appState.refreshDisplays() }.store(in: &observers)
        // A tablet waiting for an answer needs the window, even if it was closed.
        wifi.$invitation.map { $0?.pending != nil }.removeDuplicates().filter { $0 }
            .sink { [weak self] _ in self?.showMainWindow() }.store(in: &observers)
    }

    var status: HostStatus { appState.status(invitation: wifi.invitation, wifiProblem: wifi.problem) }

    /// Follows a change of the served interfaces. A session whose own address and
    /// interface are still served goes on, and only discovery is renewed; otherwise the listener
    /// restarts.
    private func checkInterfaces() {
        // Asked even while sharing is off, so the snapshot stays current.
        let action = recovery.interfaceAction(
            LocalNetworkPolicy.current().interfaces, activeLocal: wifi.activeSessionLocalEndpoint)
        guard wifi.isSharing else { return }
        switch action {
        case .none: return
        case .refreshDiscovery: wifi.refreshDiscovery()
        case .restartListener:
            wifi.setSharing(false)
            syncWifiSharing()
        }
    }

    public func start() {
        guard !started else { return }
        started = true
        appState.refreshDisplays()
        statusBar.install()
        syncWifiSharing()
        refreshPermission()
    }

    public func stop() {
        started = false
        sessionGeneration += 1
        session?.stop()
        wifi.setSharing(false)
    }

    func toggleSession() {
        if appState.isSessionRunning {
            appState.isSessionRunning = false
            sessionGeneration += 1
            session?.stop()
            appState.apply(SessionSnapshot())
            appState.forgetConnection()
        } else {
            appState.isSessionRunning = true
            tick()
        }
    }

    func changeTransport(_ mode: TransportMode) {
        guard mode != appState.transportMode else { return }
        appState.setTransport(mode)
        syncWifiSharing()
        restartSession()
    }

    func changeLanguage(_ language: AppLanguage) {
        guard language != appState.language else { return }
        wifi.retranslate(appState.setLanguage(language))
    }

    /// Turns Wi-Fi sharing on or off and remembers the choice.
    func setWifiSharing(_ on: Bool) {
        var settings = appState.wifi
        settings.sharingEnabled = on
        appState.setWifi(settings)
        syncWifiSharing()
    }

    func setAutoPairUSB(_ on: Bool) {
        var settings = appState.wifi
        settings.autoPairUSB = on
        appState.setWifi(settings)
        if on, settings.sharingEnabled, let pairing = wifi.usbPairing, pairing.phase == .offered, !pairing.alreadyPaired {
            wifi.requestUSBProvision()
        }
    }

    /// Saves the interface choice and applies it at once (see `checkInterfaces`).
    func setWifiInterface(_ name: String) {
        var settings = appState.wifi
        settings.interface = name
        appState.setWifi(settings)
        checkInterfaces()
        wifi.refresh()
    }

    /// The user's **Enable Wi-Fi for this tablet** click: turns sharing on if needed (an explicit
    /// action, so the saved switch follows), then provisions once the listener is up.
    func enableWifiForUSBTablet() {
        if !appState.wifi.sharingEnabled { setWifiSharing(true) }
        wifi.requestUSBProvision()
    }

    /// Opens a pairing code, turning Wi-Fi sharing on first if needed (an explicit action, so the
    /// saved switch follows).
    func createCode() {
        guard wifi.currentListener == nil else {
            wifi.createInvitation()
            return
        }
        isPreparingCode = true
        setWifiSharing(true)
    }

    /// The listener runs whenever sharing is on, in every connection method: in a USB mode it
    /// serves USB-provisioned tablets after the cable is unplugged (`RacingTransport`).
    private func syncWifiSharing() {
        wifi.setSharing(started && !recovery.sleeping && appState.wifi.sharingEnabled)
    }

    /// Wi-Fi mode swaps between waiting and listening. A USB mode restarts only a session that
    /// is still waiting, so an active USB session is never cut by turning sharing on.
    private func listenerChanged() {
        if isPreparingCode, wifi.currentListener != nil {
            isPreparingCode = false
            wifi.createInvitation()
        }
        if appState.transportMode == .wifi || appState.snapshot.state == .waiting || appState.snapshot.state == .error {
            restartSession()
        }
    }

    func changePlacement(_ placement: TabletPlacement, displayID: CGDirectDisplayID) -> Bool {
        if displayID != 0 {
            guard session?.applyPlacement(placement, expectedID: displayID) == true else { return false }
        }
        appState.setPlacement(placement)
        return true
    }

    func restartSession() {
        sessionGeneration += 1
        if appState.isSessionRunning {
            appState.willRestart()
            appState.apply(
                appState.memory.isRestarting
                    ? SessionSnapshot(
                        state: .connected, detail: L("Applying display settings…"), link: appState.snapshot.link)
                    : SessionSnapshot())
        }
        session?.stop()
        if appState.isSessionRunning {
            tick()
        }
    }

    func refreshPermission() {
        let inputWasAllowed = appState.inputAllowed
        appState.inputAllowed = AXIsProcessTrusted()
        // A session tells the tablet once, when it starts, whether it takes touch and pen.
        if appState.inputAllowed, !inputWasAllowed, appState.snapshot.state == .streaming { restartSession() }
        let allowed = CGPreflightScreenCaptureAccess()
        if allowed != appState.screenRecordingAllowed {
            appState.screenRecordingAllowed = allowed
            if !allowed { session?.stop() }
        }
        if appState.inputAllowed { PermissionRecord.standard?.confirm(.accessibility) }
        if allowed { PermissionRecord.standard?.confirm(.screenRecording) }
        tick()
    }

    private func tick() {
        guard started, !recovery.sleeping, appState.isSessionRunning, session == nil else { return }
        guard appState.screenRecordingAllowed else {
            appState.apply(SessionSnapshot(state: .error, detail: CaptureError.permissionRequired.localizedDescription))
            return
        }
        sessionGeneration += 1
        let generation = sessionGeneration
        let newSession = StreamSession(
            transportMode: appState.transportMode,
            preferences: appState.preferences,
            onStateChange: { [weak self] snapshot in
                DispatchQueue.main.async {
                    guard let self, self.sessionGeneration == generation,
                        self.appState.isSessionRunning
                    else { return }
                    self.appState.apply(snapshot)
                }
            },
            onStopped: { [weak self] requiresUserAction in
                DispatchQueue.main.async {
                    guard let self else { return }
                    self.session = nil
                    if self.sessionGeneration == generation && requiresUserAction {
                        self.appState.screenRecordingAllowed = CGPreflightScreenCaptureAccess()
                        if self.appState.screenRecordingAllowed {
                            self.appState.isSessionRunning = false
                        }
                    }
                    self.tick()
                }
            },
            makeTransport: { [mode = appState.transportMode, wifi] in
                mode.makeTransport(wifi: wifi.currentListener)
            },
            wifiPreferences: appState.preferences(for: .wifi),
            usbPairing: usbPairingHooks(generation: generation)
        )
        session = newSession
        newSession.start()
    }

    /// Session-thread callbacks for USB-assisted pairing, delivered on the main thread while the
    /// session is current. Auto-pair provisions only while sharing is on and the tablet's name
    /// isn't paired yet; otherwise the offer waits for the user's click.
    private func usbPairingHooks(generation: Int) -> USBPairingHooks {
        USBPairingHooks(
            onOffer: { [weak self] body, send in
                DispatchQueue.main.async {
                    guard let self, self.sessionGeneration == generation,
                        let label = self.wifi.usbOffered(body: body, send: send)
                    else { return }
                    let settings = self.appState.wifi
                    if settings.autoPairUSB, settings.sharingEnabled,
                        !self.wifi.tablets.contains(where: { $0.label == label })
                    {
                        self.wifi.requestUSBProvision()
                    }
                }
            },
            onResult: { [weak self] body in
                DispatchQueue.main.async {
                    guard let self, self.sessionGeneration == generation else { return }
                    self.wifi.usbResult(body)
                }
            },
            onEnded: { [weak self] in
                DispatchQueue.main.async { self?.wifi.usbEnded() }
            })
    }
}

/// Main-thread state. Repeated path notifications and changes during sleep must not start listeners.
struct WifiRecovery {
    enum InterfaceAction: Equatable { case none, refreshDiscovery, restartListener }

    private(set) var sleeping = false
    private var interfaces: [LocalInterface]

    init(interfaces: [LocalInterface] = LocalNetworkPolicy.current().interfaces) {
        self.interfaces = interfaces
    }

    mutating func sleep() { sleeping = true }
    mutating func wake() {
        interfaces = LocalNetworkPolicy.current().interfaces
        sleeping = false
    }

    /// What a new list of served interfaces calls for. `activeLocal` is this Mac's end of
    /// the active session's connection, nil without a session.
    mutating func interfaceAction(_ next: [LocalInterface], activeLocal: ActiveLocalEndpoint?) -> InterfaceAction {
        guard !sleeping, interfaces != next else { return .none }
        let previous = interfaces
        interfaces = next
        return activeLocal?.isServed(by: next, previous: previous) == true ? .refreshDiscovery : .restartListener
    }

    mutating func changed(_ next: [LocalInterface]) -> Bool {
        interfaceAction(next, activeLocal: nil) != .none
    }
}
