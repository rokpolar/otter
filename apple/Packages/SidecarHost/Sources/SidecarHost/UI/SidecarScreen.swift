import SwiftUI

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
