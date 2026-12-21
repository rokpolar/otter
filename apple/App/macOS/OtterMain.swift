import AppKit
import SidecarHost
import SwiftUI

final class OtterDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ notification: Notification) {
        SidecarController.shared.stop()
    }
}

@main
struct OtterApp: App {
    @NSApplicationDelegateAdaptor(OtterDelegate.self) private var delegate

    var body: some Scene {
        Window("Otter", id: "main") {
            SidecarScreen()
                .frame(minWidth: 540, minHeight: 540)
        }
        .defaultSize(width: 720, height: 780)
    }
}
