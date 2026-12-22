import AppKit
import SidecarHost
import SwiftUI

final class OtterDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        SidecarController.shared.start()
    }

    /// The menu bar item keeps the connection reachable after the window is closed.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationWillTerminate(_ notification: Notification) {
        SidecarController.shared.stop()
    }
}

@main
struct OtterApp: App {
    @NSApplicationDelegateAdaptor(OtterDelegate.self) private var delegate

    var body: some Scene {
        Window("Otter", id: SidecarScreen.windowID) {
            SidecarScreen()
        }
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentSize)

        Settings { SidecarSettings() }
    }
}
