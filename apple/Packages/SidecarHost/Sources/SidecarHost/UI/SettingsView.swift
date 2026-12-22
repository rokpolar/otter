import AppKit
import SwiftUI

/// Everything that isn't changed every day, on one page.
struct SettingsView: View {
    struct Actions {
        var refreshPermission: () -> Void = {}
        var restart: () -> Void = {}
        var setLanguage: (AppLanguage) -> Void = { _ in }
        var setTransport: (TransportMode) -> Void = { _ in }
        var setSharing: (Bool) -> Void = { _ in }
        var setAutoPairUSB: (Bool) -> Void = { _ in }
        var setInterface: (String) -> Void = { _ in }
        var enableForUSBTablet: () -> Void = {}
    }

    @ObservedObject var state: AppState
    @ObservedObject var wifi: WifiService
    var actions: Actions
    @State private var pendingScale: DisplayScale?
    @State private var tabletToRemove: PairedTablet?
    @State private var interfaces: [(name: String, address: String)] = []
    @State private var copied = false

    var body: some View {
        ScrollView { content }
            .frame(width: 600, height: 680)
            .background(OtterTheme.ground)
            .tint(OtterTheme.river)
            .onAppear(perform: actions.refreshPermission)
    }

    /// Without the scroll view, for rendering the whole page at once.
    var content: some View {
        VStack(alignment: .leading, spacing: 20) {
            language
            connection
            tablets
            display
            help
        }
        .padding(.horizontal, 24)
        .padding(.vertical, 18)
        .confirmationDialog(
            L("Remove this tablet?"),
            isPresented: Binding(get: { tabletToRemove != nil }, set: { if !$0 { tabletToRemove = nil } }),
            presenting: tabletToRemove
        ) { tablet in
            Button(L("Remove"), role: .destructive) { wifi.revoke(tablet) }
        } message: { tablet in
            Text(String(format: L("To connect “%@” again, you need a new code."), tablet.label))
        }
    }

    private func group<Rows: View>(_ title: String, @ViewBuilder rows: () -> Rows) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(title).font(OtterTheme.heading).foregroundStyle(OtterTheme.ink)
                .accessibilityAddTraits(.isHeader)
                .padding(.bottom, 2)
            rows()
        }
    }

    // MARK: - Language

    /// First, so it is easy to find in a language the user can't read.
    private var language: some View {
        SettingRow(label: L("Language")) {
            menu(L("Language"), state.language, AppLanguage.allCases, \.title, actions.setLanguage)
        }
    }

    // MARK: - Connection

    private var connection: some View {
        group(L("Connection")) {
            SettingRow(
                label: L("Connection method"),
                note: state.transportMode == .adb ? L("Turn on USB debugging on the tablet.") : nil
            ) {
                menu(L("Connection method"), state.transportMode, [.aoa, .adb, .wifi], \.title, actions.setTransport)
            }
            OtterLine()
            SettingRow(label: L("Wi-Fi sharing"), note: wifi.problem, isProblem: true) {
                toggle(L("Wi-Fi sharing"), state.wifi.sharingEnabled, actions.setSharing)
            }
            if wifi.isSharing, wifi.port != 0 {
                OtterLine()
                addresses
                OtterLine()
                interface
            }
        }
    }

    private var addresses: some View {
        let rows = wifi.addresses
        return SettingRow(
            label: L("This Mac's address"),
            note: rows.isEmpty
                ? state.wifi.interface.isEmpty
                    ? L("This Mac has no local network address. Connect it to Wi-Fi or Ethernet, or turn on Internet Sharing.")
                    : L("The selected network interface isn't active. Choose Automatic or another interface.")
                : nil,
            isProblem: true
        ) {
            VStack(alignment: .trailing, spacing: 2) {
                ForEach(rows) { row in
                    Text(verbatim: row.shorthand.map { String(format: L("%@ or %@"), $0, row.full) } ?? row.full)
                }
            }
            .font(OtterTheme.body.monospacedDigit())
            .foregroundStyle(OtterTheme.ink)
            .textSelection(.enabled)
        }
        .help(L("Tablet can't find this Mac? Allow Otter in System Settings > Privacy & Security > Local Network, and let the firewall accept incoming connections for Otter. Then type the #number on the tablet."))
    }

    private var interface: some View {
        var options: [(value: String, title: String)] = [("", L("Automatic"))]
        options += interfaces.map { ($0.name, "\($0.name) (\($0.address))") }
        if !state.wifi.interface.isEmpty, !interfaces.contains(where: { $0.name == state.wifi.interface }) {
            options.append((state.wifi.interface, String(format: L("%@ (not active)"), state.wifi.interface)))
        }
        return SettingRow(label: L("Network")) {
            OtterMenu(
                label: L("Network"),
                options: options,
                selection: Binding(get: { state.wifi.interface }, set: actions.setInterface))
        }
        .help(L("On a Mac with several networks, choose the one the tablet uses. Automatic skips VPN and virtual machine networks."))
        .onAppear { interfaces = LocalNetworkPolicy.choices() }
        .onChange(of: wifi.port) { interfaces = LocalNetworkPolicy.choices() }
    }

    // MARK: - Tablets

    private var tablets: some View {
        group(L("Saved tablets")) {
            if let pairing = wifi.usbPairing {
                usbTablet(pairing)
                OtterLine()
            }
            ForEach(wifi.tablets) { tablet in
                SettingRow(label: tablet.label, note: note(for: tablet)) {
                    Button(L("Remove…")) { tabletToRemove = tablet }
                        .buttonStyle(OtterButtonStyle())
                        .accessibilityLabel(String(format: L("Remove %@"), tablet.label))
                }
                OtterLine()
            }
            SettingRow(label: L("Save tablets connected by cable")) {
                toggle(L("Save tablets connected by cable"), state.wifi.autoPairUSB, actions.setAutoPairUSB)
            }
            .help(L("While Wi-Fi sharing is on, a tablet connected by USB gets Wi-Fi access without a pairing code."))
        }
    }

    private func note(for tablet: PairedTablet) -> String {
        if let peer = wifi.activePeer, (try? WifiContract.decodeBase64url(tablet.id, size: 16)) == peer {
            return L("Connected now")
        }
        return tablet.lastConnectedAt.map {
            String(format: L("Last connected %@"), $0.formatted(.dateTime.month(.wide).day().locale(state.language.locale)))
        } ?? L("Not connected yet")
    }

    /// The tablet on the cable, which can be saved for Wi-Fi without a code.
    private func usbTablet(_ pairing: WifiService.USBPairing) -> some View {
        var note = L("Connected by cable")
        var failed = false
        if pairing.phase == .stored { note = L("Saved. It can connect over Wi-Fi now.") }
        if case .failed(let reason) = pairing.phase { (note, failed) = (reason, true) }
        return SettingRow(label: pairing.tabletLabel, note: note, isProblem: failed) {
            switch pairing.phase {
            case .offered, .failed:
                Button(L("Save for Wi-Fi"), action: actions.enableForUSBTablet)
                    .buttonStyle(OtterButtonStyle())
                    .help(L("Saves this Mac on the tablet so it can connect over Wi-Fi. Turns on Wi-Fi sharing."))
            case .waitingForSharing, .sending:
                ProgressView().controlSize(.small)
            case .stored:
                EmptyView()
            }
        }
    }

    // MARK: - Display

    private var display: some View {
        group(L("Display")) {
            scale
            OtterLine()
            SettingRow(label: L("Resolution"), note: state.resolutionNote) {
                menu(L("Resolution"), state.resolution, ResolutionChoice.allCases, \.title) {
                    state.setResolution($0)
                    actions.restart()
                }
            }
            OtterLine()
            SettingRow(label: L("Frame rate")) {
                menu(L("Frame rate"), state.fps, FpsChoice.allCases, \.title) {
                    state.setFps($0)
                    actions.restart()
                }
            }
            OtterLine()
            SettingRow(label: L("Bitrate")) {
                menu(L("Bitrate"), state.bitrate, BitrateChoice.allCases, \.title) {
                    state.setBitrate($0)
                    actions.restart()
                }
            }
        }
    }

    private var scale: some View {
        let scale = pendingScale ?? state.displayScale
        return SettingRow(label: L("Display scale")) {
            Slider(
                value: Binding(
                    get: { Double(scale.rawValue) },
                    set: { pendingScale = DisplayScale(rawValue: Int(($0 / 5).rounded()) * 5) }),
                in: Double(DisplayScale.range.lowerBound)...Double(DisplayScale.range.upperBound)
            ) { Text(L("Display scale")) }
                .labelsHidden()
                .frame(width: 180)
                .accessibilityValue(Text(verbatim: "\(scale.rawValue)%"))
            Text(verbatim: "\(scale.rawValue)%")
                .font(OtterTheme.body.monospacedDigit())
                .foregroundStyle(OtterTheme.ink)
                .frame(width: 44, alignment: .trailing)
                .accessibilityHidden(true)
            Button(L("Apply")) {
                state.setDisplayScale(scale)
                pendingScale = nil
                actions.restart()
            }
            .buttonStyle(OtterButtonStyle())
            .accessibilityLabel(L("Apply display scale"))
            .disabled(scale == state.displayScale)
        }
    }

    // MARK: - Permissions and help

    private var help: some View {
        group(L("Permissions and help")) {
            SettingRow(
                label: L("Screen recording"),
                note: state.screenRecordingAllowed ? L("Allowed") : L("Needed to send the screen.")
            ) {
                Button(L("Open settings")) {
                    if !state.screenRecordingAllowed, !state.askedForScreen {
                        _ = ScreenRecordingSettings.requestIfNeeded()
                        state.askedForScreen = true
                    } else {
                        _ = ScreenRecordingSettings.open()
                    }
                }
                .buttonStyle(OtterButtonStyle())
            }
            OtterLine()
            SettingRow(
                label: L("Accessibility"),
                note: state.inputAllowed ? L("Allowed") : L("Needed for touch and pen.")
            ) {
                if state.inputAllowed {
                    Button(L("Open settings")) { _ = InputPermission.open() }
                        .buttonStyle(OtterButtonStyle())
                } else {
                    Button(L("Allow")) {
                        InputPermission.request()
                        actions.refreshPermission()
                    }
                    .buttonStyle(OtterButtonStyle(kind: .primary))
                }
            }
            OtterLine()
            SettingRow(label: L("Diagnostics")) {
                Button(copied ? L("Copied") : L("Copy")) {
                    Diagnostics.copy(state: state, wifi: wifi)
                    copied = true
                }
                .buttonStyle(OtterButtonStyle())
                .help(L("Copies the app and macOS versions, settings, permissions and recent connection events to the clipboard. Nothing is sent."))
            }
        }
    }

    // MARK: - Controls

    private func toggle(_ label: String, _ isOn: Bool, _ set: @escaping (Bool) -> Void) -> some View {
        Toggle(label, isOn: Binding(get: { isOn }, set: set))
            .labelsHidden()
            .toggleStyle(.switch)
    }

    private func menu<Value: Hashable>(
        _ label: String, _ value: Value, _ all: [Value], _ title: KeyPath<Value, String>, _ set: @escaping (Value) -> Void
    ) -> some View {
        OtterMenu(
            label: label,
            options: all.map { ($0, $0[keyPath: title]) },
            selection: Binding(get: { value }, set: set))
    }
}
