import AppKit
import CoreGraphics
import SwiftUI

struct MainView: View {
    @ObservedObject var state: AppState
    @State private var settingsOpenFailed = false
    @State private var requestedAccess = ScreenRecordingSettings.didRequestAccess
    var onPermissionRefresh: () -> Void
    @State private var pendingDisplayScale: DisplayScale?
    var onToggleSession: () -> Void
    var onTransportChange: (TransportMode) -> Void
    var onStreamSettingsChange: () -> Void
    var onPlacementChange: (TabletPlacement, CGDirectDisplayID) -> Bool

    var body: some View {
        Form {
            connectionSection
            displaySection
            qualitySection
            transportSection
            instructionsSection
        }
        .formStyle(.grouped)
        .navigationTitle("사이드카")
        .onAppear {
            onPermissionRefresh()
        }
        .onReceive(
            NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
        ) { _ in
            onPermissionRefresh()
        }
        .alert("화면 기록 설정을 열 수 없어요", isPresented: $settingsOpenFailed) {
            Button("확인", role: .cancel) {}
        } message: {
            Text("시스템 설정의 개인정보 보호 및 보안에서 화면 기록 항목을 열고 Otter를 허용해 주세요.")
        }
    }

    private var connectionSection: some View {
        Section {
            HStack(alignment: .top, spacing: 16) {
                if state.isSessionRunning && state.snapshot.state == .connected {
                    ProgressView().controlSize(.small)
                        .accessibilityLabel("화면 공유 준비 중")
                } else {
                    Image(systemName: statusIcon)
                        .font(.title).foregroundStyle(statusColor).accessibilityHidden(true)
                }
                VStack(alignment: .leading, spacing: 6) {
                    Text(state.isSessionRunning ? state.snapshot.statusTitle : "일시 정지됨").font(
                        .headline)
                    Text(state.isSessionRunning ? statusHint : "다시 시작하면 태블릿을 자동으로 찾습니다.")
                        .font(.callout).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer()
                Button(state.isSessionRunning ? "일시 정지" : "다시 시작", action: onToggleSession)
                    .buttonStyle(.borderedProminent)
            }
            .padding(.vertical, 8)
            VStack(alignment: .leading, spacing: 8) {
                Button(
                    state.screenRecordingAllowed || requestedAccess ? "화면 기록 권한 설정 열기" : "화면 기록 허용…",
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
                .help("시스템 설정의 화면 기록 권한 화면을 엽니다.")
                Text(
                    state.screenRecordingAllowed
                        ? "화면 기록이 허용되어 있어요."
                        : "macOS의 권한 요청 창이나 열린 설정에서 Otter를 허용하세요. macOS가 요청하면 앱을 다시 실행하세요."
                )
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            }
            if state.snapshot.state == .streaming {
                LabeledContent("해상도", value: state.snapshot.resolutionLabel)
                LabeledContent(
                    "프레임",
                    value:
                        "\(state.snapshot.measuredFps) fps · 설정 \(state.snapshot.fps) fps"
                )
                LabeledContent("목표 영상 비트레이트", value: "\(state.snapshot.bitrateMbps) Mbps")
                LabeledContent("영상 전송량", value: String(
                    format: "%.1f Mbps · %.2f MB/s", state.snapshot.transferMbps,
                    state.snapshot.transferMbps / 8))
                LabeledContent("연결 방식", value: state.transportMode.title)
                LabeledContent("USB 규격", value: state.snapshot.usbLink?.protocolName ?? "확인할 수 없음")
                LabeledContent("USB 협상 속도", value: state.snapshot.usbLink?.speed ?? "확인할 수 없음")
                Text("USB 협상 속도는 링크의 이론상 속도입니다. 영상 전송량은 최근 약 2초 동안 보낸 데이터로 계산합니다.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if !state.snapshot.detail.isEmpty {
                DisclosureGroup("연결 세부 정보") {
                    Text(state.snapshot.detail).font(.caption).foregroundStyle(.secondary)
                        .textSelection(.enabled)
                }
            }
        } header: {
            Text("연결 상태")
        }
    }

    private var displaySection: some View {
        Section {
            Picker(
                "화면 모드",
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
            Text("디스플레이")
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
                    Text("화면 배율")
                }
                .accessibilityValue(Text(verbatim: percentage))
                Text(verbatim: percentage)
                    .monospacedDigit()
                    .frame(minWidth: 44, alignment: .trailing)
                    .accessibilityHidden(true)
                Button("적용") {
                    state.setDisplayScale(scale)
                    pendingDisplayScale = nil
                    onStreamSettingsChange()
                }
                .accessibilityLabel("화면 배율 적용")
                .disabled(scale == state.displayScale)
            }
            Text("5% 단위로 조절할 수 있습니다. 적용하면 확장 화면을 다시 연결합니다.")
                .font(.callout).foregroundStyle(.secondary)
        }
    }

    private var qualitySection: some View {
        Section {
            Picker(
                "해상도",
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
                "프레임",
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
                "화질",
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
            Text("화면 품질")
        } footer: {
            Text("태블릿 설정을 따르거나 이 Mac에서 직접 선택하세요. 변경하면 연결을 다시 시작합니다.")
        }
    }

    private var transportSection: some View {
        Section {
            Picker(
                "USB 연결", selection: Binding(get: { state.transportMode }, set: onTransportChange)
            ) {
                ForEach(TransportMode.allCases) { Text($0.title).tag($0) }
            }
            Text(state.transportMode.subtitle).font(.callout).foregroundStyle(.secondary)
        } header: {
            Text("연결 방식")
        }
    }

    private var instructionsSection: some View {
        Section {
            DisclosureGroup("태블릿 연결 방법") {
                VStack(alignment: .leading, spacing: 12) {
                    Label("USB-C 케이블로 Mac과 Android 태블릿을 연결하세요.", systemImage: "1.circle")
                    Label("태블릿에서 Otter를 여세요.", systemImage: "2.circle")
                    Label("확장 모드에서 필기하려면 PDF 창을 태블릿으로 옮기고 PDF 앱의 펜 도구를 선택하세요.", systemImage: "3.circle")
                    Text("화면 공유에는 화면 기록 권한, 터치와 펜 입력에는 손쉬운 사용 권한이 필요합니다.")
                        .font(.callout).foregroundStyle(.secondary)
                }
                .padding(.vertical, 8)
            }
        }
    }

    private var statusHint: String {
        switch state.snapshot.state {
        case .waiting: return "태블릿을 연결하고 사이드카 화면을 열어 주세요."
        case .connected:
            return state.snapshot.detail.isEmpty ? "태블릿에 맞춰 화면을 준비하고 있어요." : state.snapshot.detail
        case .streaming: return "태블릿을 보조 화면으로 사용할 수 있어요."
        case .error:
            return state.snapshot.detail.isEmpty
                ? "연결 세부 정보를 확인한 뒤 다시 연결하세요." : state.snapshot.detail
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
