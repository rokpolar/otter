import AppKit
import Combine

/// The menu bar item. It stays when the window is closed, says the same sentence as the main
/// window, and builds its menu each time it opens.
final class StatusBarController: NSObject, NSMenuDelegate {
    private unowned let controller: SidecarController
    private var statusItem: NSStatusItem?
    private var currentSymbol: String?
    private var observers = Set<AnyCancellable>()

    init(controller: SidecarController) {
        self.controller = controller
    }

    func install() {
        guard statusItem == nil else { return }
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        statusItem = item
        let menu = NSMenu()
        menu.delegate = self
        menu.autoenablesItems = false
        item.menu = menu
        // Sent before the change, so read the status on the next turn of the main queue.
        controller.appState.objectWillChange.merge(with: controller.wifi.objectWillChange)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.updateSymbol() }.store(in: &observers)
        updateSymbol()
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        Self.fill(menu, status: controller.status, mode: controller.appState.displayMode, target: self)
    }

    static func fill(_ menu: NSMenu, status: HostStatus, mode: DisplayMode, target: StatusBarController?) {
        menu.removeAllItems()
        let head = NSMenuItem(title: status.title, action: nil, keyEquivalent: "")
        let text = NSMutableAttributedString(
            string: status.title,
            attributes: [.font: NSFont.systemFont(ofSize: 14, weight: .semibold), .foregroundColor: NSColor.labelColor])
        if let facts = status.facts {
            text.append(NSAttributedString(
                string: "\n" + facts,
                attributes: [.font: NSFont.systemFont(ofSize: 12), .foregroundColor: NSColor.secondaryLabelColor]))
        }
        head.attributedTitle = text
        head.isEnabled = false
        menu.addItem(head)
        menu.addItem(.separator())

        func add(_ title: String, _ action: Selector, _ key: String = "") {
            let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
            item.target = target
            menu.addItem(item)
        }
        switch status.step {
        case .permission, .asking, .failed:
            break
        case .waiting, .pairing, .connecting, .live, .lost:
            add(mode == .mirror ? L("Switch to Extend") : L("Switch to Mirror"), #selector(switchMode))
            add(L("Pause"), #selector(toggleSession))
        case .paused:
            add(L("Resume"), #selector(toggleSession))
        }
        if menu.items.last?.isSeparatorItem == false { menu.addItem(.separator()) }
        add(L("Open Otter"), #selector(openMain))
        add(L("Settings…"), #selector(openSettings))
        menu.addItem(.separator())
        add(L("Quit Otter"), #selector(quit), "q")
    }

    @objc private func switchMode() {
        controller.appState.setDisplayMode(controller.appState.displayMode == .mirror ? .extend : .mirror)
        controller.restartSession()
    }

    @objc private func toggleSession() { controller.toggleSession() }
    @objc private func openMain() { controller.showMainWindow() }
    @objc private func openSettings() { controller.showSettings() }
    @objc private func quit() { NSApp.terminate(nil) }

    private func updateSymbol() {
        let status = controller.status
        let symbol: String
        switch status.step {
        case .live: symbol = "display.2"
        case .permission, .asking, .failed, .lost: symbol = "display.trianglebadge.exclamationmark"
        case .waiting, .pairing, .connecting, .paused: symbol = "display"
        }
        guard let button = statusItem?.button else { return }
        button.toolTip = status.title
        guard currentSymbol != symbol else { return }
        currentSymbol = symbol
        let image = NSImage(systemSymbolName: symbol, accessibilityDescription: "Otter")
        image?.isTemplate = true
        button.image = image
    }
}
