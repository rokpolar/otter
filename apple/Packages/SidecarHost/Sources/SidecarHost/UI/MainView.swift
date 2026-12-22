import AppKit
import SwiftUI

/// The main window: the desk, one sentence, one button, and the two choices people change often.
struct MainView: View {
    struct Actions {
        var refreshPermission: () -> Void = {}
        var toggleSession: () -> Void = {}
        var restart: () -> Void = {}
        var place: (TabletPlacement, CGDirectDisplayID) -> Bool = { _, _ in true }
        var createCode: () -> Void = {}
        var openSettings: () -> Void = {}
    }

    @ObservedObject var state: AppState
    @ObservedObject var wifi: WifiService
    var isPreparingCode = false
    /// The open code as a picture.
    var qr: CGImage?
    var status: HostStatus
    var actions: Actions
    @State private var copied = false
    @State private var placementFailed = false

    var body: some View {
        VStack(spacing: 0) {
            stage
            words
            controls
        }
        .frame(width: DeskLayout.stage.width)
        .background(OtterTheme.ground)
        .tint(OtterTheme.river)
        .onAppear(perform: actions.refreshPermission)
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            actions.refreshPermission()
        }
        .onChange(of: status.step) {
            copied = false
            placementFailed = false
        }
    }

    // MARK: - Picture

    private var stage: some View {
        ZStack(alignment: .topTrailing) {
            if case .pairing(let invitation) = status.step {
                pairing(invitation)
            } else {
                DeskView(
                    displays: state.displays, name: state.name, placement: state.placement,
                    step: status.step, mode: status.mode, link: state.snapshot.link,
                    language: state.language, onDrop: drop)
            }
            Button(action: actions.openSettings) {
                Label(L("Settings"), systemImage: "slider.horizontal.3")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(OtterTheme.onWater)
                    .padding(.horizontal, 10)
                    .frame(height: 32)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .padding(8)
        }
        .frame(width: DeskLayout.stage.width, height: DeskLayout.stage.height)
        .background(OtterTheme.water)
    }

    private func pairing(_ invitation: InvitationBook.Open) -> some View {
        HStack(spacing: 40) {
            VStack(alignment: .leading, spacing: 4) {
                Text(verbatim: invitation.formattedCode)
                    .font(OtterTheme.code)
                    .fixedSize()
                    .privacySensitive()
                    .accessibilityLabel(Text(verbatim: invitation.code.map(String.init).joined(separator: " ")))
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    Text(String(format: L("%@ left"), Self.remaining(
                        invitation.expires, at: context.date, locale: state.language.locale)))
                        .font(OtterTheme.small)
                }
            }
            if let qr {
                Image(decorative: qr, scale: 1)
                    .interpolation(.none)
                    .resizable()
                    .frame(width: 168, height: 168)
                    .padding(8)
                    .background(.white, in: RoundedRectangle(cornerRadius: OtterTheme.radiusControl))
                    .accessibilityElement()
                    .accessibilityLabel(L("Pairing QR code"))
            }
        }
        .foregroundStyle(OtterTheme.onWater)
        .padding(.top, 28)
        .frame(width: DeskLayout.stage.width, height: DeskLayout.stage.height)
    }

    static func remaining(_ end: Date, at now: Date, locale: Locale) -> String {
        let formatter = DateComponentsFormatter()
        var calendar = Calendar.current
        calendar.locale = locale
        formatter.calendar = calendar
        formatter.allowedUnits = [.minute, .second]
        formatter.unitsStyle = .short
        return formatter.string(from: max(0, end.timeIntervalSince(now).rounded(.up))) ?? ""
    }

    // MARK: - Sentence and buttons

    private var words: some View {
        HStack(alignment: .top, spacing: 24) {
            VStack(alignment: .leading, spacing: 10) {
                Text(status.title)
                    .font(OtterTheme.status)
                    .foregroundStyle(OtterTheme.ink)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if let hint = placementFailed
                    ? L("Couldn't apply the position. Check the current layout and try again.") : status.hint {
                    Text(hint)
                        .font(OtterTheme.body)
                        .foregroundStyle(OtterTheme.inkMuted)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
                if status.facts != nil {
                    FactsLine(state: state, measurements: state.measurements, language: state.language)
                }
            }
            Spacer(minLength: 0)
            HStack(spacing: 8) { buttons }
        }
        .padding(.horizontal, 24)
        .padding(.vertical, 20)
        .frame(minHeight: 104, alignment: .top)
    }

    @ViewBuilder
    private var buttons: some View {
        switch status.step {
        case .permission:
            Button(L("Open settings")) { requestScreenRecording() }
                .buttonStyle(OtterButtonStyle(kind: .primary))
        case .waiting:
            Button(L("Create code"), action: actions.createCode)
                .buttonStyle(OtterButtonStyle(kind: .primary))
                .disabled(isPreparingCode)
        case .pairing:
            Button(copied ? L("Copied") : L("Copy")) {
                wifi.copyInvitation()
                copied = true
            }
            .buttonStyle(OtterButtonStyle())
            Button(L("Cancel")) { wifi.cancelInvitation() }
                .buttonStyle(OtterButtonStyle())
                .keyboardShortcut(.cancelAction)
        case .asking:
            Button(L("Decline")) { wifi.decide(approve: false) }
                .buttonStyle(OtterButtonStyle())
            Button(L("Allow")) { wifi.decide(approve: true) }
                .buttonStyle(OtterButtonStyle(kind: .primary))
        case .connecting:
            Button(L("Cancel"), action: actions.toggleSession)
                .buttonStyle(OtterButtonStyle())
        case .live:
            if status.isCongested {
                Button(L("Lower quality")) {
                    state.setBitrateInUse(.mbps4)
                    actions.restart()
                }
                .buttonStyle(OtterButtonStyle(kind: .primary))
            } else if status.needsInputPermission {
                Button(L("Allow")) {
                    InputPermission.request()
                    actions.refreshPermission()
                }
                .buttonStyle(OtterButtonStyle(kind: .primary))
            }
            Button(L("Pause"), action: actions.toggleSession)
                .buttonStyle(OtterButtonStyle())
        case .paused:
            Button(L("Resume"), action: actions.toggleSession)
                .buttonStyle(OtterButtonStyle(kind: .primary))
        case .lost:
            diagnosticsButton
        case .failed:
            diagnosticsButton
            Button(L("Try again"), action: actions.toggleSession)
                .buttonStyle(OtterButtonStyle(kind: .primary))
        }
    }

    private var diagnosticsButton: some View {
        Button(copied ? L("Copied") : L("Copy Diagnostics")) {
            Diagnostics.copy(state: state, wifi: wifi)
            copied = true
        }
        .buttonStyle(OtterButtonStyle())
    }

    private func requestScreenRecording() {
        if state.askedForScreen {
            _ = ScreenRecordingSettings.open()
        } else {
            _ = ScreenRecordingSettings.requestIfNeeded()
            state.askedForScreen = true
            actions.refreshPermission()
        }
    }

    // MARK: - Choices

    private var controls: some View {
        VStack(spacing: 0) {
            OtterLine()
            SettingRow(label: L("Display")) {
                OtterChoice(
                    label: L("Display"),
                    options: DisplayMode.allCases.map { ($0, $0.title) },
                    selection: Binding(get: { state.displayMode }, set: setMode))
            }
            OtterLine()
            ViewThatFits(in: .horizontal) {
                priority(isCompact: false)
                priority(isCompact: true)
            }
        }
        .padding(.horizontal, 24)
        .padding(.bottom, 12)
    }

    private func priority(isCompact: Bool) -> some View {
        SettingRow(label: L("Priority")) {
            OtterChoice(
                label: L("Priority"),
                options: StreamPriority.allCases.map { ($0, $0.title) },
                selection: Binding(
                    get: { state.priority },
                    set: {
                        state.setBitrateInUse($0.bitrate)
                        actions.restart()
                    }),
                isCompact: isCompact)
        }
    }

    private func setMode(_ mode: DisplayMode) {
        guard mode != state.displayMode else { return }
        state.setDisplayMode(mode)
        actions.restart()
    }

    private func drop(_ drop: DeskLayout.Drop) {
        placementFailed = false
        switch drop {
        case .mirror:
            setMode(.mirror)
        case .extend(let wanted):
            // The place the arranger can really give, next to the other displays.
            let scale = state.displayScale
            let size = state.resolution.size ?? (1920, 1200)
            let place = DisplayArranger.resolve(
                wanted,
                size: CGSize(
                    width: scale.logicalDimension(for: size.0), height: scale.logicalDimension(for: size.1)),
                hosts: state.displays, mainID: CGMainDisplayID())?.placement ?? wanted
            placementFailed = !actions.place(place, state.snapshot.displayID)
            setMode(.extend)
        }
    }
}

/// The link, the picture and its measured rate. Redrawn by itself when a new rate arrives.
private struct FactsLine: View {
    let state: AppState
    @ObservedObject var measurements: StreamMeasurements
    /// Redraws the link's name when the language changes.
    let language: AppLanguage

    var body: some View {
        HStack(spacing: 16) {
            ForEach(Array(HostStatus.factItems(state.snapshot).enumerated()), id: \.offset) { _, item in
                Text(item)
                    .font(OtterTheme.fact)
                    .foregroundStyle(OtterTheme.inkMuted)
            }
        }
    }
}
