import AppKit
import SwiftUI

/// Session loop extracted from the standalone SubMonitor app delegate.
/// The macOS shell starts this from the sidecar feature; other platforms do not link it.
public final class SidecarController: ObservableObject {
    public static let shared = SidecarController()

    let appState = AppState()
    private var session: StreamSession?
    private var statusItem: NSStatusItem?
    private var statusMenuItem: NSMenuItem?
    private var statusSymbol: String?
    private var started = false
    private var sessionGeneration = 0

    private init() {}

    public func start() {
        guard !started else { return }
        started = true
        setupStatusItem()
        refreshPermission()
    }

    public func stop() {
        started = false
        sessionGeneration += 1
        session?.stop()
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
        restartSession()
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
        // tick waits until the old worker has finished cleanup before reconnecting.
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
            transportMode: appState.transportMode.rawValue,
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
            }
        )
        session = newSession
        newSession.start()
    }

    private func applyStatus(_ snapshot: SessionSnapshot) {
        appState.apply(snapshot)
        let symbol: String
        switch snapshot.state {
        case .waiting, .connected: symbol = "display"
        case .streaming: symbol = "display.2"
        case .error: symbol = "display.trianglebadge.exclamationmark"
        }
        if statusSymbol != symbol, let button = statusItem?.button {
            statusSymbol = symbol
            let image = NSImage(systemSymbolName: symbol, accessibilityDescription: "Sidecar")
            image?.isTemplate = true
            button.image = image
        }
        statusMenuItem?.title =
            snapshot.detail.isEmpty
            ? snapshot.statusTitle : "\(snapshot.statusTitle) — \(snapshot.detail)"
    }

    private func setupStatusItem() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let button = statusItem?.button {
            let image = NSImage(systemSymbolName: "display", accessibilityDescription: "Sidecar")
            image?.isTemplate = true
            button.image = image
        }
        let menu = NSMenu()
        let status = NSMenuItem(title: L("Waiting for tablet"), action: nil, keyEquivalent: "")
        status.isEnabled = false
        statusMenuItem = status
        menu.addItem(status)
        statusItem?.menu = menu
    }
}

public struct SidecarScreen: View {
    public init() {}

    public var body: some View {
        SidecarScreenBody()
    }
}

private struct SidecarScreenBody: View {
    @ObservedObject private var state = SidecarController.shared.appState

    var body: some View {
        MainView(
            state: state,
            onPermissionRefresh: { SidecarController.shared.refreshPermission() },
            onToggleSession: { SidecarController.shared.toggleSession() },
            onTransportChange: { SidecarController.shared.changeTransport($0) },
            onStreamSettingsChange: { SidecarController.shared.restartSession() },
            onPlacementChange: SidecarController.shared.changePlacement
        )
        .onAppear { SidecarController.shared.start() }
    }
}
