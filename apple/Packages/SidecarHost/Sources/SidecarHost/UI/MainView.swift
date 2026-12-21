import AppKit
import CoreGraphics
import SwiftUI

struct MainView: View {
    private enum WorkspaceTab: String, CaseIterable, Identifiable {
        case display
        case wifi
        case connection

        var id: String { rawValue }

        var title: String {
            switch self {
            case .display: return L("Display")
            case .wifi: return L("Wi-Fi")
            case .connection: return L("Connection method")
            }
        }

        var icon: String {
            switch self {
            case .display: return "rectangle.on.rectangle"
            case .wifi: return "wifi"
            case .connection: return "cable.connector"
            }
        }
    }

    @ObservedObject var state: AppState
    @ObservedObject var wifi: WifiService
    @State private var activeTab: WorkspaceTab = .display
    @State private var settingsOpenFailed = false
    @State private var requestedAccess = ScreenRecordingSettings.didRequestAccess
    @State private var pendingDisplayScale: DisplayScale?
    @State private var diagnosticsCopied = false
    var onPermissionRefresh: () -> Void
    var onToggleSession: () -> Void
    var onTransportChange: (TransportMode) -> Void
    var onStreamSettingsChange: () -> Void
    var onPlacementChange: (TabletPlacement, CGDirectDisplayID) -> Bool
    var wifiActions: WifiSection.Actions

    var body: some View {
        VStack(spacing: 0) {
            topHeaderBar
            Divider().overlay(OtterTheme.border)
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    heroStatusCard
                    tabSwitcher
                    switch activeTab {
                    case .display:
                        displayWorkspace
                    case .wifi:
                        WifiSection(wifi: wifi, settings: state.wifi, actions: wifiActions)
                    case .connection:
                        connectionWorkspace
                    }
                }
                .padding(20)
                .frame(maxWidth: 760)
                .frame(maxWidth: .infinity)
            }
        }
        .background(OtterTheme.canvas)
        .tint(OtterTheme.accent)
        .navigationTitle(L("Sidecar"))
        .onAppear { onPermissionRefresh() }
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

    // MARK: - Studio Header

    private var topHeaderBar: some View {
        HStack(spacing: 12) {
            OtterBrandMark()
            VStack(alignment: .leading, spacing: 1) {
                HStack(spacing: 8) {
                    Text(verbatim: "Otter")
                        .font(.title3.weight(.bold))
                        .foregroundStyle(OtterTheme.textPrimary)
                    Text(L("Sidecar"))
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(OtterTheme.accent)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 2)
                        .background(OtterTheme.accentSoft, in: Capsule())
                        .overlay(Capsule().strokeBorder(OtterTheme.accentBorder, lineWidth: 1))
                }
                Text(state.transportMode.title)
                    .font(.caption)
                    .foregroundStyle(OtterTheme.textSecondary)
            }
            Spacer()
            Button {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(diagnosticsText, forType: .string)
                diagnosticsCopied = true
            } label: {
                Label(diagnosticsCopied ? L("Copied") : L("Copy Diagnostics"), systemImage: "doc.on.clipboard")
            }
            .buttonStyle(OtterSecondaryButtonStyle())
            .help(L("Copies the app and macOS versions, settings, permissions and recent connection events to the clipboard. Nothing is sent."))

            Button(action: onToggleSession) {
                Label(
                    state.isSessionRunning ? L("Pause") : L("Resume"),
                    systemImage: state.isSessionRunning ? "pause.fill" : "play.fill"
                )
            }
            .buttonStyle(OtterPrimaryButtonStyle())
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 14)
        .background(OtterTheme.surface)
    }

    // MARK: - Hero Status Card

    private var heroStatusCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .center, spacing: 14) {
                ZStack {
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(statusColor.opacity(0.14))
                        .overlay(
                            RoundedRectangle(cornerRadius: 12, style: .continuous)
                                .strokeBorder(statusColor.opacity(0.32), lineWidth: 1)
                        )
                    if state.isSessionRunning && state.snapshot.state == .connected {
                        ProgressView()
                            .controlSize(.small)
                            .accessibilityLabel(L("Preparing screen sharing"))
                    } else {
                        Image(systemName: statusIcon)
                            .font(.title2.weight(.semibold))
                            .foregroundStyle(statusColor)
                            .accessibilityHidden(true)
                    }
                }
                .frame(width: 48, height: 48)

                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 8) {
                        Circle()
                            .fill(statusColor)
                            .frame(width: 8, height: 8)
                            .accessibilityHidden(true)
                        Text(state.isSessionRunning ? state.snapshot.statusTitle : L("Paused"))
                            .font(.headline)
                            .foregroundStyle(OtterTheme.textPrimary)
                    }
                    Text(state.isSessionRunning ? statusHint : L("Resume to find your tablet automatically."))
                        .font(.callout)
                        .foregroundStyle(OtterTheme.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer()
            }

            if !state.screenRecordingAllowed || !state.inputAllowed {
                permissionAlertStrip
            }

            if state.snapshot.state == .streaming, let video = state.snapshot.video {
                if state.snapshot.wifiCongested && video.bitrateMbps > 4 {
                    HStack(spacing: 10) {
                        Image(systemName: "wifi.exclamationmark")
                            .foregroundStyle(OtterTheme.statusConnecting)
                        Button(L("Wi-Fi is congested. Restart at 4 Mbps")) {
                            if state.transportMode == .wifi {
                                state.setBitrate(.mbps4)
                            } else {
                                UserDefaults.standard.set(
                                    BitrateChoice.mbps4.rawValue, forKey: WifiSettings.Keys.bitrate)
                            }
                            onStreamSettingsChange()
                        }
                        .buttonStyle(OtterSecondaryButtonStyle())
                    }
                }

                LazyVGrid(
                    columns: [
                        GridItem(.flexible(), spacing: 10),
                        GridItem(.flexible(), spacing: 10),
                        GridItem(.flexible(), spacing: 10),
                        GridItem(.flexible(), spacing: 10),
                    ],
                    spacing: 10
                ) {
                    OtterStatTile(label: L("Resolution"), value: video.resolutionLabel)
                    OtterStatTile(
                        label: L("Frame rate"),
                        value: String(
                            format: L("%@ fps · target %@ fps"),
                            "\(state.snapshot.measuredFps)", "\(video.fps)")
                    )
                    OtterStatTile(label: L("Target bitrate"), value: "\(video.bitrateMbps) Mbps")
                    OtterStatTile(
                        label: L("Video throughput"),
                        value: String(
                            format: "%.1f Mbps · %.2f MB/s",
                            state.snapshot.transferMbps, state.snapshot.transferMbps / 8)
                    )
                }
            }

            if !state.snapshot.detail.isEmpty {
                DisclosureGroup(L("Connection details")) {
                    Text(state.snapshot.detail)
                        .font(.caption.monospaced())
                        .foregroundStyle(OtterTheme.textSecondary)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.top, 4)
                }
                .font(.caption.weight(.medium))
                .foregroundStyle(OtterTheme.textSecondary)
            }
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(OtterTheme.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .strokeBorder(
                    state.isSessionRunning && state.snapshot.state == .streaming
                        ? OtterTheme.statusStreaming.opacity(0.45)
                        : OtterTheme.border,
                    lineWidth: 1
                )
        )
    }

    private var permissionAlertStrip: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !state.screenRecordingAllowed {
                HStack(alignment: .center, spacing: 10) {
                    Image(systemName: "exclamationmark.shield.fill")
                        .foregroundStyle(OtterTheme.statusError)
                    Text(
                        L("Allow Otter in the macOS prompt or in the settings that opened. Reopen the app if macOS asks.")
                    )
                    .font(.caption)
                    .foregroundStyle(OtterTheme.textPrimary)
                    .fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button(
                        requestedAccess ? L("Open Screen Recording settings") : L("Allow Screen Recording…")
                    ) {
                        if requestedAccess {
                            settingsOpenFailed = !ScreenRecordingSettings.open()
                        } else {
                            _ = ScreenRecordingSettings.requestIfNeeded()
                            requestedAccess = true
                            onPermissionRefresh()
                        }
                    }
                    .buttonStyle(OtterSecondaryButtonStyle())
                }
            }
            if !state.inputAllowed {
                HStack(alignment: .center, spacing: 10) {
                    Image(systemName: "hand.tap.fill")
                        .foregroundStyle(OtterTheme.statusConnecting)
                    Text(
                        L("To control the Mac from the tablet, allow Otter under Accessibility. The screen is shared without it. Takes effect on the next connection.")
                    )
                    .font(.caption)
                    .foregroundStyle(OtterTheme.textPrimary)
                    .fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button(L("Allow Touch and Pen Input…")) {
                        InputPermission.request()
                        onPermissionRefresh()
                    }
                    .buttonStyle(OtterSecondaryButtonStyle())
                }
            }
        }
        .padding(12)
        .background(OtterTheme.surfaceAlt, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(OtterTheme.border, lineWidth: 1)
        )
    }

    // MARK: - Segmented Workspace Tabs

    private var tabSwitcher: some View {
        HStack(spacing: 6) {
            ForEach(WorkspaceTab.allCases) { tab in
                let selected = activeTab == tab
                Button {
                    activeTab = tab
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: tab.icon)
                            .font(.subheadline.weight(.semibold))
                        Text(tab.title)
                            .font(.subheadline.weight(.semibold))
                        if tab == .wifi && wifi.isSharing {
                            Circle()
                                .fill(OtterTheme.statusStreaming)
                                .frame(width: 6, height: 6)
                        }
                    }
                    .foregroundStyle(selected ? OtterTheme.accent : OtterTheme.textSecondary)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 9)
                    .background(
                        selected ? OtterTheme.surface : Color.clear,
                        in: RoundedRectangle(cornerRadius: 10, style: .continuous)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .strokeBorder(selected ? OtterTheme.accentBorder : Color.clear, lineWidth: 1)
                    )
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(4)
        .background(OtterTheme.surfaceAlt, in: RoundedRectangle(cornerRadius: 13, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .strokeBorder(OtterTheme.border, lineWidth: 1)
        )
    }

    // MARK: - Display Workspace

    private var displayWorkspace: some View {
        VStack(alignment: .leading, spacing: 16) {
            OtterCard(title: L("Screen mode"), icon: "rectangle.split.2x1") {
                HStack(spacing: 12) {
                    ForEach(DisplayMode.allCases) { mode in
                        let selected = state.displayMode == mode
                        Button {
                            guard !selected else { return }
                            state.setDisplayMode(mode)
                            onStreamSettingsChange()
                        } label: {
                            VStack(alignment: .leading, spacing: 6) {
                                HStack {
                                    Image(systemName: mode == .extend ? "rectangle.badge.plus" : "rectangle.on.rectangle")
                                        .font(.title3)
                                        .foregroundStyle(selected ? OtterTheme.accent : OtterTheme.textSecondary)
                                    Spacer()
                                    if selected {
                                        Image(systemName: "checkmark.circle.fill")
                                            .foregroundStyle(OtterTheme.accent)
                                    }
                                }
                                Text(mode.title)
                                    .font(.headline)
                                    .foregroundStyle(OtterTheme.textPrimary)
                                Text(mode.subtitle)
                                    .font(.caption)
                                    .foregroundStyle(OtterTheme.textSecondary)
                                    .multilineTextAlignment(.leading)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            .padding(14)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(
                                selected ? OtterTheme.accentSoft : OtterTheme.surfaceAlt,
                                in: RoundedRectangle(cornerRadius: 12, style: .continuous)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 12, style: .continuous)
                                    .strokeBorder(selected ? OtterTheme.accent : OtterTheme.border, lineWidth: selected ? 1.5 : 1)
                            )
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }

                if state.displayMode == .extend {
                    Divider().overlay(OtterTheme.border)
                    ArrangementPicker(
                        tabletID: state.snapshot.displayID,
                        placement: state.placement,
                        previewSize: CGSize(
                            width: state.displayScale.logicalDimension(for: state.resolution.size?.0 ?? 1920),
                            height: state.displayScale.logicalDimension(for: state.resolution.size?.1 ?? 1200)
                        ),
                        onPlace: onPlacementChange
                    )
                    .disabled(state.snapshot.state == .connected)

                    Divider().overlay(OtterTheme.border)
                    displayScaleControls
                }
            }

            OtterCard(title: L("Quality"), icon: "slider.horizontal.3") {
                VStack(spacing: 12) {
                    settingRow(label: L("Resolution")) {
                        Picker(
                            L("Resolution"),
                            selection: Binding(
                                get: { state.resolution },
                                set: {
                                    state.setResolution($0)
                                    onStreamSettingsChange()
                                }
                            )
                        ) {
                            ForEach(ResolutionChoice.allCases) { Text($0.title).tag($0) }
                        }
                        .labelsHidden()
                        .frame(maxWidth: 260)
                    }
                    Divider().overlay(OtterTheme.border.opacity(0.6))
                    settingRow(label: L("Frame rate")) {
                        Picker(
                            L("Frame rate"),
                            selection: Binding(
                                get: { state.fps },
                                set: {
                                    state.setFps($0)
                                    onStreamSettingsChange()
                                }
                            )
                        ) {
                            ForEach(FpsChoice.allCases) { Text($0.title).tag($0) }
                        }
                        .labelsHidden()
                        .frame(maxWidth: 260)
                    }
                    Divider().overlay(OtterTheme.border.opacity(0.6))
                    settingRow(label: L("Bitrate")) {
                        Picker(
                            L("Bitrate"),
                            selection: Binding(
                                get: { state.bitrate },
                                set: {
                                    state.setBitrate($0)
                                    onStreamSettingsChange()
                                }
                            )
                        ) {
                            ForEach(BitrateChoice.allCases) { Text($0.title).tag($0) }
                        }
                        .labelsHidden()
                        .frame(maxWidth: 260)
                    }
                }
                Text(L("Follow the tablet's settings or choose here. Changes restart the connection."))
                    .font(.caption)
                    .foregroundStyle(OtterTheme.textSecondary)
            }
        }
    }

    private func settingRow<Control: View>(label: String, @ViewBuilder control: () -> Control) -> some View {
        HStack {
            Text(label)
                .font(.callout.weight(.medium))
                .foregroundStyle(OtterTheme.textPrimary)
            Spacer()
            control()
        }
    }

    private var displayScaleControls: some View {
        let scale = pendingDisplayScale ?? state.displayScale
        let percentage = "\(scale.rawValue)%"
        let range = DisplayScale.range
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 12) {
                Text(L("Display scale"))
                    .font(.callout.weight(.medium))
                    .foregroundStyle(OtterTheme.textPrimary)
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
                    .font(.callout.weight(.semibold).monospacedDigit())
                    .foregroundStyle(OtterTheme.accent)
                    .frame(minWidth: 46, alignment: .trailing)
                    .accessibilityHidden(true)
                Button(L("Apply")) {
                    state.setDisplayScale(scale)
                    pendingDisplayScale = nil
                    onStreamSettingsChange()
                }
                .buttonStyle(OtterSecondaryButtonStyle())
                .accessibilityLabel(L("Apply display scale"))
                .disabled(scale == state.displayScale)
            }
            Text(L("Adjust in 5% steps. Applying reconnects the extended display."))
                .font(.caption)
                .foregroundStyle(OtterTheme.textSecondary)
        }
    }

    // MARK: - Connection Workspace

    private var connectionWorkspace: some View {
        VStack(alignment: .leading, spacing: 16) {
            OtterCard(title: L("Connection method"), icon: "cable.connector.horizontal") {
                VStack(spacing: 10) {
                    ForEach(TransportMode.allCases) { mode in
                        let selected = state.transportMode == mode
                        Button {
                            guard !selected else { return }
                            onTransportChange(mode)
                        } label: {
                            HStack(alignment: .top, spacing: 12) {
                                Image(systemName: mode == .wifi ? "wifi" : (mode == .aoa ? "bolt.horizontal" : "cable.connector"))
                                    .font(.title3)
                                    .foregroundStyle(selected ? OtterTheme.accent : OtterTheme.textSecondary)
                                    .frame(width: 24)
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(mode.title)
                                        .font(.callout.weight(.semibold))
                                        .foregroundStyle(OtterTheme.textPrimary)
                                    Text(mode.subtitle)
                                        .font(.caption)
                                        .foregroundStyle(OtterTheme.textSecondary)
                                        .multilineTextAlignment(.leading)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                                Spacer()
                                Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                                    .foregroundStyle(selected ? OtterTheme.accent : OtterTheme.border)
                            }
                            .padding(12)
                            .background(
                                selected ? OtterTheme.accentSoft : OtterTheme.surfaceAlt,
                                in: RoundedRectangle(cornerRadius: 11, style: .continuous)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 11, style: .continuous)
                                    .strokeBorder(selected ? OtterTheme.accent : OtterTheme.border, lineWidth: selected ? 1.5 : 1)
                            )
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }

                if state.transportMode.isUSB {
                    Divider().overlay(OtterTheme.border)
                    HStack(spacing: 10) {
                        OtterStatTile(
                            label: L("USB standard"),
                            value: state.snapshot.usbLink?.protocolName ?? L("Unknown")
                        )
                        OtterStatTile(
                            label: L("USB link speed"),
                            value: state.snapshot.usbLink?.speed ?? L("Unknown")
                        )
                    }
                    Text(L("USB link speed is the link's theoretical speed. Video throughput is measured over roughly the last 2 seconds."))
                        .font(.caption)
                        .foregroundStyle(OtterTheme.textSecondary)
                }
            }

            OtterCard(title: L("Connection"), icon: "checkmark.shield") {
                VStack(alignment: .leading, spacing: 12) {
                    HStack(spacing: 10) {
                        Image(systemName: state.screenRecordingAllowed ? "checkmark.circle.fill" : "exclamationmark.circle.fill")
                            .foregroundStyle(state.screenRecordingAllowed ? OtterTheme.statusStreaming : OtterTheme.statusError)
                        Text(
                            state.screenRecordingAllowed
                                ? L("Screen recording is allowed.")
                                : L("Allow Otter in the macOS prompt or in the settings that opened. Reopen the app if macOS asks.")
                        )
                        .font(.callout)
                        .foregroundStyle(OtterTheme.textPrimary)
                        .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        Button(
                            state.screenRecordingAllowed || requestedAccess
                                ? L("Open Screen Recording settings")
                                : L("Allow Screen Recording…")
                        ) {
                            if state.screenRecordingAllowed || requestedAccess {
                                settingsOpenFailed = !ScreenRecordingSettings.open()
                            } else {
                                _ = ScreenRecordingSettings.requestIfNeeded()
                                requestedAccess = true
                                onPermissionRefresh()
                            }
                        }
                        .buttonStyle(OtterSecondaryButtonStyle())
                        .help(L("Opens the Screen Recording page in System Settings."))
                    }

                    Divider().overlay(OtterTheme.border.opacity(0.6))

                    HStack(spacing: 10) {
                        Image(systemName: state.inputAllowed ? "checkmark.circle.fill" : "hand.tap")
                            .foregroundStyle(state.inputAllowed ? OtterTheme.statusStreaming : OtterTheme.statusConnecting)
                        Text(
                            state.inputAllowed
                                ? L("Touch and pen input is allowed.")
                                : L("To control the Mac from the tablet, allow Otter under Accessibility. The screen is shared without it. Takes effect on the next connection.")
                        )
                        .font(.callout)
                        .foregroundStyle(OtterTheme.textPrimary)
                        .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        if !state.inputAllowed {
                            Button(L("Allow Touch and Pen Input…")) {
                                InputPermission.request()
                                onPermissionRefresh()
                            }
                            .buttonStyle(OtterSecondaryButtonStyle())
                        }
                    }
                }
            }

            OtterCard(title: L("How to connect a tablet"), icon: "questionmark.circle") {
                VStack(alignment: .leading, spacing: 10) {
                    guideStep("1", L("Connect the Mac and the Android tablet with a USB-C cable."))
                    guideStep("2", L("Open Otter on the tablet."))
                    guideStep("3", L("To write in Extend mode, move the PDF window to the tablet and pick the PDF app's pen tool."))
                    Text(L("Screen sharing needs Screen Recording permission. Touch and pen input need Accessibility permission."))
                        .font(.caption)
                        .foregroundStyle(OtterTheme.textSecondary)
                        .padding(.top, 4)
                }
            }
        }
    }

    private func guideStep(_ number: String, _ text: String) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Text(verbatim: number)
                .font(.caption.weight(.bold).monospacedDigit())
                .foregroundStyle(OtterTheme.accent)
                .frame(width: 22, height: 22)
                .background(OtterTheme.accentSoft, in: Circle())
                .overlay(Circle().strokeBorder(OtterTheme.accentBorder, lineWidth: 1))
            Text(text)
                .font(.callout)
                .foregroundStyle(OtterTheme.textPrimary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    // MARK: - Diagnostics & Status Helpers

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
        facts.append(("Wi-Fi sharing", wifi.isSharing ? "on, port \(wifi.port)" : "off"))
        facts.append(("Wi-Fi paired tablets", "\(wifi.tablets.count)"))
        facts.append(("Wi-Fi local addresses", "\(wifi.addresses.count)"))
        facts.append(("Wi-Fi interface", state.wifi.interface.isEmpty ? "automatic" : "selected"))
        facts.append(("Wi-Fi USB auto-pair", state.wifi.autoPairUSB ? "on" : "off"))
        return DiagnosticsReport.build(facts: facts, events: DiagnosticsLog.shared.recent())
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
        guard state.isSessionRunning else { return OtterTheme.statusWaiting }
        switch state.snapshot.state {
        case .waiting: return OtterTheme.accent
        case .connected: return OtterTheme.statusConnecting
        case .streaming: return OtterTheme.statusStreaming
        case .error: return OtterTheme.statusError
        }
    }
}
