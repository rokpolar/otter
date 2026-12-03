import AppKit

/// Owns the macOS menu-bar status item reflecting the current [SessionSnapshot].
final class StatusBarController {
    private var statusItem: NSStatusItem?
    private var statusMenuItem: NSMenuItem?
    private var currentSymbol: String?

    func install() {
        guard statusItem == nil else { return }
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        statusItem = item
        setSymbol("display")

        let menu = NSMenu()
        let status = NSMenuItem(title: L("Waiting for tablet"), action: nil, keyEquivalent: "")
        status.isEnabled = false
        statusMenuItem = status
        menu.addItem(status)
        item.menu = menu
    }

    func update(with snapshot: SessionSnapshot) {
        let symbol: String
        switch snapshot.state {
        case .waiting, .connected: symbol = "display"
        case .streaming: symbol = "display.2"
        case .error: symbol = "display.trianglebadge.exclamationmark"
        }
        setSymbol(symbol)
        statusMenuItem?.title =
            snapshot.detail.isEmpty
            ? snapshot.statusTitle : "\(snapshot.statusTitle) — \(snapshot.detail)"
    }

    private func setSymbol(_ symbol: String) {
        guard currentSymbol != symbol, let button = statusItem?.button else { return }
        currentSymbol = symbol
        let image = NSImage(systemSymbolName: symbol, accessibilityDescription: "Sidecar")
        image?.isTemplate = true
        button.image = image
    }
}
