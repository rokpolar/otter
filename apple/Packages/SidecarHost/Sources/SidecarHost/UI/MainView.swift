import AppKit
import CoreGraphics
import SwiftUI

struct MainView: View {
    @ObservedObject var state: AppState
    @ObservedObject var wifi: WifiService
    @State private var settingsOpenFailed = false
    @State private var requestedAccess = ScreenRecordingSettings.didRequestAccess
    var onPermissionRefresh: () -> Void
    @State private var pendingDisplayScale: DisplayScale?
    @State private var diagnosticsCopied = false
    var onToggleSession: () -> Void
    var onTransportChange: (TransportMode) -> Void
    var onStreamSettingsChange: () -> Void
    var onPlacementChange: (TabletPlacement, CGDirectDisplayID) -> Bool
    var wifiActions: WifiSection.Actions

    var body: some View {
        Form {
            connectionSection
            displaySection
            qualitySection
            transportSection
            WifiSection(wifi: wifi, settings: state.wifi, actions: wifiActions)
            instructionsSection
        }
        .formStyle(.grouped)
        .navigationTitle(L("Sidecar"))
        .onAppear {
            onPermissionRefresh()
        }
        .onReceive(
            NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
        ) { _ in
            onPermissionRefresh()
        }
        .alert(L("Couldn't open Screen Recording settings"), isPresented: $settingsOpenFailed) {
            Button(L("OK"), role: .cancel) {}
        } message: {
            Text(L("In System Settings, open Privacy & Security > Screen Recording and allow Otter."))
        }
    }

    private var diagnosticsText: String {
        let info = Bundle.main.infoDictionary ?? [:]
        let version = "\(info["CFBundleShortVersionString"] ?? "dev") (\(info["CFBundleVersion"] ?? "-"))"
        let link = state.snapshot.usbLink.map { "\($0.protocolName) \($0.speed)" } ?? "unknown"
        var facts: [(String, String)] = [
            ("App", version),
            ("macOS", ProcessInfo.processInfo.operatingSystemVersionString),
            ("Connection", state.transportMode.rawValue),
            ("Settings", state.preferences.diagnosticsSummary),
            ("Screen recording", state.screenRecordingAllowed ? "allowed" : "not allowed"),
            ("Input events", CGPreflightPostEventAccess() ? "allowed" : "not allowed"),
            ("USB link", link),
        ]
        // States and counts only: no pins, peer IDs, secrets, addresses or invitation text.
        facts.append(("Wi-Fi sharing", wifi.isSharing ? "on, port \(wifi.port)" : "off"))
        facts.append(("Wi-Fi paired tablets", "\(wifi.tablets.count)"))
        facts.append(("Wi-Fi local addresses", "\(wifi.addresses.count)"))
        facts.append(("Wi-Fi interface", state.wifi.interface.isEmpty ? "automatic" : "selected"))
        facts.append(("Wi-Fi USB auto-pair", state.wifi.autoPairUSB ? "on" : "off"))
        return DiagnosticsReport.build(facts: facts, events: DiagnosticsLog.shared.recent())
    }

    private var connectionSection: some View {
        Section {
            HStack(alignment: .top, spacing: 16) {
                if state.isSessionRunning && state.snapshot.state == .connected {
                    ProgressView().controlSize(.small)
                        .accessibilityLabel(L("Preparing screen sharing"))
                } else {
                    Image(systemName: statusIcon)
                        .font(.title).foregroundStyle(statusColor).accessibilityHidden(true)
                }
                VStack(alignment: .leading, spacing: 6) {
                    Text(state.isSessionRunning ? state.snapshot.statusTitle : L("Paused")).font(
                        .headline)
                    Text(state.isSessionRunning ? statusHint : L("Resume to find your tablet automatically."))
                        .font(.callout).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer()
                Button(state.isSessionRunning ? L("Pause") : L("Resume"), action: onToggleSession)
                    .buttonStyle(.borderedProminent)
            }
            .padding(.vertical, 8)
            VStack(alignment: .leading, spacing: 8) {
                Button(
                    state.screenRecordingAllowed || requestedAccess ? L("Open Screen Recording settings") : L("Allow Screen Recording…"),
                    systemImage: "gearshape"
                ) {
                    if state.screenRecordingAllowed || requestedAccess {
                        settingsOpenFailed = !ScreenRecordingSettings.open()
                    } else {
                        _ = ScreenRecordingSettings.requestIfNeeded()
                        requestedAccess = true
                        onPermissionRefresh()
                    }
                }
                .buttonStyle(.bordered)
                .help(L("Opens the Screen Recording page in System Settings."))
                Button(diagnosticsCopied ? L("Copied") : L("Copy Diagnostics"), systemImage: "doc.on.clipboard") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(diagnosticsText, forType: .string)
                    diagnosticsCopied = true
                }
                .buttonStyle(.bordered)
                .help(L("Copies the app and macOS versions, settings, permissions and recent connection events to the clipboard. Nothing is sent."))
                Text(
                    state.screenRecordingAllowed
                        ? L("Screen recording is allowed.")
                        : L("Allow Otter in the macOS prompt or in the settings that opened. Reopen the app if macOS asks.")
                )
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            }
            VStack(alignment: .leading, spacing: 8) {
                if !state.inputAllowed {
                    Button(L("Allow Touch and Pen Input…"), systemImage: "hand.tap") {
                        InputPermission.request()
                        onPermissionRefresh()
                    }
                    .buttonStyle(.bordered)
                }
                Text(
                    state.inputAllowed
                        ? L("Touch and pen input is allowed.")
                        : L("To control the Mac from the tablet, allow Otter under Accessibility. The screen is shared without it. Takes effect on the next connection.")
                )
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            }
            if state.snapshot.state == .streaming {
                if state.snapshot.wifiCongested && state.snapshot.bitrateMbps > 4 {
                    Button(L("Wi-Fi is congested. Restart at 4 Mbps")) {
                        // Wi-Fi can also win a race while USB is selected.
                        if state.transportMode == .wifi {
                            state.setBitrate(.mbps4)
                        } else {
                            UserDefaults.standard.set(BitrateChoice.mbps4.rawValue, forKey: WifiSettings.Keys.bitrate)
                        }
                        onStreamSettingsChange()
                    }
                }
                LabeledContent(L("Resolution"), value: state.snapshot.resolutionLabel)
                LabeledContent(
                    L("Frame rate"),
                    value:
                        String(format: L("%@ fps · target %@ fps"), "\(state.snapshot.measuredFps)", "\(state.snapshot.fps)")
                )
                LabeledContent(L("Target bitrate"), value: "\(state.snapshot.bitrateMbps) Mbps")
                LabeledContent(L("Video throughput"), value: String(
                    format: "%.1f Mbps · %.2f MB/s", state.snapshot.transferMbps,
                    state.snapshot.transferMbps / 8))
                LabeledContent(L("Connection method"), value: state.transportMode.title)
                if state.transportMode.isUSB {
                    LabeledContent(L("USB standard"), value: state.snapshot.usbLink?.protocolName ?? L("Unknown"))
                    LabeledContent(L("USB link speed"), value: state.snapshot.usbLink?.speed ?? L("Unknown"))
                    Text(L("USB link speed is the link's theoretical speed. Video throughput is measured over roughly the last 2 seconds."))
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if !state.snapshot.detail.isEmpty {
                DisclosureGroup(L("Connection details")) {
                    Text(state.snapshot.detail).font(.caption).foregroundStyle(.secondary)
                        .textSelection(.enabled)
                }
            }
        } header: {
            Text(L("Connection"))
        }
    }

    private var displaySection: some View {
        Section {
            Picker(
                L("Screen mode"),
                selection: Binding(
                    get: { state.displayMode },
                    set: {
                        state.setDisplayMode($0)
                        onStreamSettingsChange()
                    }
                )
            ) {
                ForEach(DisplayMode.allCases) { Text($0.title).tag($0) }
            }
            .pickerStyle(.segmented)
            Text(state.displayMode.subtitle).font(.callout).foregroundStyle(.secondary)
            if state.displayMode == .extend {
                displayScaleControls
                ArrangementPicker(
                    tabletID: state.snapshot.displayID, placement: state.placement,
                    previewSize: CGSize(
                        width: state.displayScale.logicalDimension(for: state.resolution.size?.0 ?? 1920),
                        height: state.displayScale.logicalDimension(for: state.resolution.size?.1 ?? 1200)),
                    onPlace: onPlacementChange
                )
                .disabled(state.snapshot.state == .connected)
            }
        } header: {
            Text(L("Display"))
        }
    }

    private var displayScaleControls: some View {
        let scale = pendingDisplayScale ?? state.displayScale
        let percentage = "\(scale.rawValue)%"
        let range = DisplayScale.range
        return VStack(alignment: .leading, spacing: 8) {
            HStack {
                Slider(
                    value: Binding(
                        get: { Double((pendingDisplayScale ?? state.displayScale).rawValue) },
                        set: { pendingDisplayScale = DisplayScale(rawValue: Int($0.rounded())) }
                    ),
                    in: Double(range.lowerBound)...Double(range.upperBound),
                    step: Double(DisplayScale.step)
                ) {
                    Text(L("Display scale"))
                }
                .accessibilityValue(Text(verbatim: percentage))
                Text(verbatim: percentage)
                    .monospacedDigit()
                    .frame(minWidth: 44, alignment: .trailing)
                    .accessibilityHidden(true)
                Button(L("Apply")) {
                    state.setDisplayScale(scale)
                    pendingDisplayScale = nil
                    onStreamSettingsChange()
                }
                .accessibilityLabel(L("Apply display scale"))
                .disabled(scale == state.displayScale)
            }
            Text(L("Adjust in 5% steps. Applying reconnects the extended display."))
                .font(.callout).foregroundStyle(.secondary)
        }
    }

    private var qualitySection: some View {
        Section {
            Picker(
                L("Resolution"),
                selection: Binding(
                    get: { state.resolution },
                    set: {
                        state.setResolution($0)
                        onStreamSettingsChange()
                    })
            ) {
                ForEach(ResolutionChoice.allCases) { Text($0.title).tag($0) }
            }
            Picker(
                L("Frame rate"),
                selection: Binding(
                    get: { state.fps },
                    set: {
                        state.setFps($0)
                        onStreamSettingsChange()
                    })
            ) {
                ForEach(FpsChoice.allCases) { Text($0.title).tag($0) }
            }
            Picker(
                L("Bitrate"),
                selection: Binding(
                    get: { state.bitrate },
                    set: {
                        state.setBitrate($0)
                        onStreamSettingsChange()
                    })
            ) {
                ForEach(BitrateChoice.allCases) { Text($0.title).tag($0) }
            }
        } header: {
            Text(L("Quality"))
        } footer: {
            Text(L("Follow the tablet's settings or choose here. Changes restart the connection."))
        }
    }

    private var transportSection: some View {
        Section {
            Picker(
                L("Connection method"), selection: Binding(get: { state.transportMode }, set: onTransportChange)
            ) {
                ForEach(TransportMode.allCases) { Text($0.title).tag($0) }
            }
            Text(state.transportMode.subtitle).font(.callout).foregroundStyle(.secondary)
        } header: {
            Text(L("Connection method"))
        }
    }

    private var instructionsSection: some View {
        Section {
            DisclosureGroup(L("How to connect a tablet")) {
                VStack(alignment: .leading, spacing: 12) {
                    Label(L("Connect the Mac and the Android tablet with a USB-C cable."), systemImage: "1.circle")
                    Label(L("Open Otter on the tablet."), systemImage: "2.circle")
                    Label(L("To write in Extend mode, move the PDF window to the tablet and pick the PDF app's pen tool."), systemImage: "3.circle")
                    Text(L("Screen sharing needs Screen Recording permission. Touch and pen input need Accessibility permission."))
                        .font(.callout).foregroundStyle(.secondary)
                }
                .padding(.vertical, 8)
            }
        }
    }

    private var statusHint: String {
        switch state.snapshot.state {
        case .waiting: return L("Connect the tablet and open the sidecar screen.")
        case .connected:
            return state.snapshot.detail.isEmpty ? L("Preparing the screen for the tablet.") : state.snapshot.detail
        case .streaming: return L("You can use the tablet as a second screen.")
        case .error:
            return state.snapshot.detail.isEmpty
                ? L("Check the connection details, then reconnect.") : state.snapshot.detail
        }
    }

    private var statusIcon: String {
        guard state.isSessionRunning else { return "pause.circle" }
        switch state.snapshot.state {
        case .waiting: return "display"
        case .connected: return "cable.connector"
        case .streaming: return "display.2"
        case .error: return "exclamationmark.triangle"
        }
    }

    private var statusColor: Color {
        switch state.snapshot.state {
        case .waiting, .connected: return .accentColor
        case .streaming: return .green
        case .error: return .red
        }
    }
}
