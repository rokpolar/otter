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
            onWifiSharingChange: { SidecarController.shared.setWifiSharing($0) }
        )
        .onAppear { SidecarController.shared.start() }
    }
}
