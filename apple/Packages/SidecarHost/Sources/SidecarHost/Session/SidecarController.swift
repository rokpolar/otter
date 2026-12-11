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
        wifi.onListenerChange = { [weak self] in self?.restartSession() }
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

    /// Turns Wi-Fi sharing on or off and remembers the choice. Takes effect only in Wi-Fi mode.
    func setWifiSharing(_ on: Bool) {
        var settings = appState.wifi
        settings.sharingEnabled = on
        appState.setWifi(settings)
        syncWifiSharing()
    }

    /// The listener runs only while the Wi-Fi mode is selected and sharing is on.
    private func syncWifiSharing() {
        wifi.setSharing(started && appState.transportMode == .wifi && appState.wifi.sharingEnabled)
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
            makeTransport: { [mode = appState.transportMode, listener = wifi.listener] in
                mode.makeTransport(wifi: listener)
            }
        )
        session = newSession
        newSession.start()
    }

    private func applyStatus(_ snapshot: SessionSnapshot) {
        appState.apply(snapshot)
        statusBar.update(with: snapshot)
    }
}
