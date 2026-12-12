import ApplicationServices
import CoreGraphics
import Foundation

/// Coordinates session generations, permission refreshes, and status bar updates on macOS.
public final class SidecarController: ObservableObject {
    public static let shared = SidecarController()

    let appState = AppState()
    let wifi = WifiService()
    private let statusBar = StatusBarController()
    private var session: StreamSession?
    private var started = false
    private var sessionGeneration = 0

    private init() {
        wifi.onListenerChange = { [weak self] in self?.listenerChanged() }
        wifi.onSharingFailed = { [weak self] in
            guard let self else { return }
            var settings = self.appState.wifi
            settings.sharingEnabled = false
            self.appState.setWifi(settings)
        }
    }

    public func start() {
        guard !started else { return }
        started = true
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
            applyStatus(
                SessionSnapshot(state: .waiting, detail: L("Resume to find your tablet automatically.")))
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

    /// Serves only `name`, or every private interface when empty. Discovery follows within
    /// seconds; tablets already connected keep their session.
    func setWifiInterface(_ name: String) {
        var settings = appState.wifi
        settings.interface = name
        appState.setWifi(settings)
        wifi.refresh()
    }

    /// The user's **Enable Wi-Fi for this tablet** click: turns sharing on if needed (an explicit
    /// action, so the saved switch follows), then provisions once the listener is up.
    func enableWifiForUSBTablet() {
        if !appState.wifi.sharingEnabled { setWifiSharing(true) }
        wifi.requestUSBProvision()
    }

    /// The listener runs whenever sharing is on, in every connection method: in a USB mode it
    /// serves USB-provisioned tablets after the cable is unplugged (`RacingTransport`).
    private func syncWifiSharing() {
        wifi.setSharing(started && appState.wifi.sharingEnabled)
    }

    /// Wi-Fi mode swaps between waiting and listening. A USB mode restarts only a session that
    /// is still waiting, so an active USB session is never cut by turning sharing on.
    private func listenerChanged() {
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
            applyStatus(SessionSnapshot(state: .connected, detail: L("Applying display settings…")))
        }
        session?.stop()
        if appState.isSessionRunning {
            tick()
        }
    }

    func refreshPermission() {
        appState.inputAllowed = AXIsProcessTrusted()
        let allowed = CGPreflightScreenCaptureAccess()
        if allowed != appState.screenRecordingAllowed {
            appState.screenRecordingAllowed = allowed
            if !allowed { session?.stop() }
        }
        tick()
    }

    private func tick() {
        guard started, appState.isSessionRunning, session == nil else { return }
        guard appState.screenRecordingAllowed else {
            applyStatus(SessionSnapshot(state: .error, detail: CaptureError.permissionRequired.localizedDescription))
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
                    self.applyStatus(snapshot)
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

    private func applyStatus(_ snapshot: SessionSnapshot) {
        appState.apply(snapshot)
        statusBar.update(with: snapshot)
    }
}
