import SwiftUI

public struct SidecarScreen: View {
    public init() {}

    public var body: some View {
        SidecarScreenBody()
    }
}

private struct SidecarScreenBody: View {
    @ObservedObject private var state = SidecarController.shared.appState
    @ObservedObject private var wifi = SidecarController.shared.wifi

    var body: some View {
        MainView(
            state: state,
            wifi: wifi,
            onPermissionRefresh: { SidecarController.shared.refreshPermission() },
            onToggleSession: { SidecarController.shared.toggleSession() },
            onTransportChange: { SidecarController.shared.changeTransport($0) },
            onStreamSettingsChange: { SidecarController.shared.restartSession() },
            onPlacementChange: SidecarController.shared.changePlacement,
            wifiActions: WifiSection.Actions(
                setSharing: { SidecarController.shared.setWifiSharing($0) },
                setAutoPairUSB: { SidecarController.shared.setAutoPairUSB($0) },
                setInterface: { SidecarController.shared.setWifiInterface($0) },
                enableForUSBTablet: { SidecarController.shared.enableWifiForUSBTablet() })
        )
        .onAppear { SidecarController.shared.start() }
    }
}
