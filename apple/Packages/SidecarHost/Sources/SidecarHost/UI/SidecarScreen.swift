import AppKit
import SwiftUI

/// The main window's content.
public struct SidecarScreen: View {
    @ObservedObject private var controller = SidecarController.shared
    @ObservedObject private var state = SidecarController.shared.appState
    @ObservedObject private var wifi = SidecarController.shared.wifi
    @State private var titleBar: CGFloat = 0
    @Environment(\.openWindow) private var openWindow
    @Environment(\.openSettings) private var openSettings

    public static let windowID = "main"

    public init() {}

    public var body: some View {
        MainView(
            state: state, wifi: wifi, isPreparingCode: controller.isPreparingCode, qr: wifi.invitationQR,
            status: controller.status,
            actions: MainView.Actions(
                refreshPermission: controller.refreshPermission,
                toggleSession: controller.toggleSession,
                restart: controller.restartSession,
                place: controller.changePlacement,
                createCode: controller.createCode,
                openSettings: { openSettings() })
        )
        // The water reaches the top of the window, behind the window buttons. A negative padding
        // also takes the title bar's height out of the window's, which ignoring the safe area doesn't.
        .padding(.top, -titleBar)
        .background(TitleBarReader(height: $titleBar))
        .onAppear {
            controller.showMainWindow = {
                NSApp.activate(ignoringOtherApps: true)
                openWindow(id: Self.windowID)
            }
            controller.showSettings = {
                NSApp.activate(ignoringOtherApps: true)
                openSettings()
            }
        }
    }
}

/// Measures the title bar of the window it is in.
private struct TitleBarReader: NSViewRepresentable {
    @Binding var height: CGFloat

    final class Probe: NSView {
        var report: (CGFloat) -> Void = { _ in }

        override func viewDidMoveToWindow() {
            guard let window else { return }
            let height = window.contentRect(forFrameRect: window.frame).height - window.contentLayoutRect.height
            DispatchQueue.main.async { self.report(height) }
        }
    }

    func makeNSView(context: Context) -> Probe {
        let probe = Probe()
        probe.report = { height = $0 }
        return probe
    }

    func updateNSView(_ view: Probe, context: Context) {}
}

/// The Settings window's content.
public struct SidecarSettings: View {
    private let controller = SidecarController.shared

    public init() {}

    public var body: some View {
        SettingsView(
            state: controller.appState, wifi: controller.wifi,
            actions: SettingsView.Actions(
                refreshPermission: controller.refreshPermission,
                restart: controller.restartSession,
                setLanguage: controller.changeLanguage,
                setTransport: controller.changeTransport,
                setSharing: controller.setWifiSharing,
                setAutoPairUSB: controller.setAutoPairUSB,
                setInterface: controller.setWifiInterface,
                enableForUSBTablet: controller.enableWifiForUSBTablet))
    }
}
