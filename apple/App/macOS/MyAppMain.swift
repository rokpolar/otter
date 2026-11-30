import AppKit
import SidecarHost
import SwiftUI

final class MyAppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ notification: Notification) {
        SidecarController.shared.stop()
    }
}

@main
struct OtterApp: App {
    @NSApplicationDelegateAdaptor(MyAppDelegate.self) private var delegate

    var body: some Scene {
        Window("Otter", id: "main") {
            SidecarScreen()
                .frame(minWidth: 480, minHeight: 420)
        }
        .defaultSize(width: 680, height: 740)
    }
}
