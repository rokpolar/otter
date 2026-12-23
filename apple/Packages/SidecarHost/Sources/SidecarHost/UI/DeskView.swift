import SwiftUI

/// The picture that is the app: this Mac's screens and the tablet. Drag the tablet beside a screen
/// to extend, onto it to mirror. Arrow keys and M do the same.
struct DeskView: View {
    let displays: [LayoutDisplay]
    let name: (LayoutDisplay) -> String
    let placement: TabletPlacement
    let step: HostStatus.Step
    let mode: DisplayMode
    let link: TransportMode?
    /// Redraws the picture's words when the language changes.
    let language: AppLanguage
    let onDrop: (DeskLayout.Drop) -> Void

    @State private var drag: CGSize = .zero
    @FocusState private var focused: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var distance: DeskLayout.Distance {
        switch step {
        case .live: return .docked
        case .paused: return .paused
        case .connecting: return .connecting
        case .lost: return .lost
        case .permission, .waiting, .pairing, .asking, .failed: return .apart
        }
    }

    /// The tablet isn't there yet, or not any more.
    private var isOutline: Bool {
        switch step {
        case .permission, .waiting, .pairing, .lost, .failed: return true
        case .asking, .connecting, .live, .paused: return false
        }
    }

    private var isLost: Bool { if case .lost = step { return true } else { return false } }
    private var isAsking: Bool { if case .asking = step { return true } else { return false } }
    private var isMirroring: Bool { mode == .mirror && !isOutline && !isAsking }

    private struct Pose: Equatable {
        let placement: TabletPlacement
        let distance: DeskLayout.Distance
        let mode: DisplayMode
    }

    var body: some View {
        ZStack {
            OtterTheme.water
            wave.fill(OtterTheme.waterDeep)
            if !displays.isEmpty {
                let layout = DeskLayout(
                    displays: displays, mainID: CGMainDisplayID(), placement: placement, mode: mode, distance: distance)
                ZStack {
                    ForEach(layout.hosts) { host in
                        computer(host, in: layout)
                            .position(x: host.frame.midX, y: host.frame.midY)
                    }
                    if isAsking || (step == .connecting && mode == .extend) { rope(layout) }
                    if isLost { cut(layout) }
                    tablet(layout)
                        .position(x: layout.tablet.midX, y: layout.tablet.midY)
                        .offset(drag)
                }
                .animation(
                    reduceMotion ? nil : .timingCurve(0.2, 0.8, 0.25, 1, duration: 0.42),
                    value: Pose(placement: placement, distance: distance, mode: mode))
            }
        }
        .frame(width: DeskLayout.stage.width, height: DeskLayout.stage.height)
        .clipped()
    }

    // MARK: - Computer

    private func computer(_ host: DeskLayout.Host, in layout: DeskLayout) -> some View {
        let isDark = step == .permission
        let shape = RoundedRectangle(cornerRadius: OtterTheme.radiusScreen)
        let ink = isDark ? OtterTheme.foam : OtterTheme.onFoam
        let hidesStand = layout.hosts.count > 1 || (placement.edge == .below && mode == .extend)
        return ZStack {
            shape.fill(isDark ? OtterTheme.waterDeep : OtterTheme.foam)
            if isDark {
                shape.strokeBorder(OtterTheme.foam, lineWidth: 2)
            } else {
                VStack {
                    Rectangle().frame(height: host.frame.height * 0.095)
                    Spacer()
                    RoundedRectangle(cornerRadius: 4)
                        .frame(width: host.frame.width * 0.41, height: host.frame.height * 0.095)
                        .padding(.bottom, host.frame.height * 0.06)
                }
                .foregroundStyle(ink.opacity(0.2))
                .clipShape(shape)
            }
            Text(name(host.display))
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(ink)
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .padding(.horizontal, 6)
        }
        .frame(width: host.frame.width, height: host.frame.height)
        .overlay(alignment: .top) {
            Stand().fill(OtterTheme.foam)
                .frame(width: 92, height: 32)
                .scaleEffect(layout.zoom, anchor: .top)
                .offset(y: host.frame.height - 1)
                .opacity(hidesStand ? 0 : 1)
        }
        .accessibilityHidden(true)
    }

    private struct Stand: Shape {
        func path(in rect: CGRect) -> Path {
            Path { path in
                path.move(to: CGPoint(x: rect.midX - 17, y: rect.minY))
                path.addLine(to: CGPoint(x: rect.midX + 17, y: rect.minY))
                path.addLine(to: CGPoint(x: rect.midX + 22, y: rect.maxY - 8))
                path.addLine(to: CGPoint(x: rect.midX - 22, y: rect.maxY - 8))
                path.closeSubpath()
                path.addRoundedRect(
                    in: CGRect(x: rect.minX, y: rect.maxY - 8, width: rect.width, height: 8),
                    cornerSize: CGSize(width: 4, height: 4))
            }
        }
    }

    // MARK: - Tablet

    private func tablet(_ layout: DeskLayout) -> some View {
        let shape = RoundedRectangle(cornerRadius: OtterTheme.radiusScreen)
        let ink = isOutline ? OtterTheme.kelp : isMirroring ? OtterTheme.onFoam : OtterTheme.onKelp
        let writes = !isOutline && !isAsking
        return ZStack {
            shape.fill(isOutline ? OtterTheme.water : isMirroring ? OtterTheme.foam : OtterTheme.kelp)
                .opacity(step == .paused ? 0.5 : 1)
            if isOutline {
                shape.strokeBorder(OtterTheme.kelp, style: StrokeStyle(lineWidth: 2, dash: [5, 5]))
            } else if isMirroring {
                shape.stroke(OtterTheme.water, lineWidth: 2)
            }
            Text(L("Tablet"))
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(ink)
                .lineLimit(1)
                .minimumScaleFactor(0.6)
                .padding(.horizontal, 4)
            if writes {
                Pen().stroke(ink, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                    .frame(width: 61, height: 14)
                    .scaleEffect(layout.tablet.width / 132)
                    .offset(y: layout.tablet.height * 0.2)
            }
        }
        .frame(width: layout.tablet.width, height: layout.tablet.height)
        .overlay(
            RoundedRectangle(cornerRadius: 11)
                .strokeBorder(focused ? OtterTheme.onWater : .clear, lineWidth: 2)
                .padding(-6))
        .contentShape(Rectangle())
        .focusable(step != .connecting)
        .focused($focused)
        .focusEffectDisabled()
        // A new window focuses its first control; arrow keys mustn't move the tablet until asked.
        .onAppear { DispatchQueue.main.async { focused = false } }
        .onKeyPress(keys: [.leftArrow, .rightArrow, .upArrow, .downArrow]) { press in
            move(to: press.key == .leftArrow ? .left : press.key == .rightArrow ? .right
                : press.key == .upArrow ? .above : .below, layout)
            return .handled
        }
        // U+3161 is what the M key types with the Korean layout.
        .onKeyPress(characters: CharacterSet(charactersIn: "mM\u{3161}")) { _ in
            toggleMirror()
            return .handled
        }
        .gesture(
            // Not local: the tablet moves with the pointer, and would measure from itself.
            DragGesture(minimumDistance: 3, coordinateSpace: .global)
                .onChanged { drag = $0.translation }
                .onEnded { value in
                    let point = CGPoint(
                        x: layout.tablet.midX + value.translation.width,
                        y: layout.tablet.midY + value.translation.height)
                    withAnimation(reduceMotion ? nil : .timingCurve(0.2, 0.8, 0.25, 1, duration: 0.42)) {
                        drag = .zero
                        onDrop(layout.drop(at: point))
                    }
                },
            isEnabled: step != .connecting)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(L("Tablet"))
        .accessibilityValue(
            mode == .mirror
                ? L("Mirror") : HostStatus.sideTitle(placement.edge, of: name(layout.anchor.display)))
        .accessibilityActions {
            ForEach(DisplayPosition.allCases) { side in
                Button(side.title) { move(to: side, layout) }
            }
            Button(mode == .mirror ? L("Extend") : L("Mirror")) { toggleMirror() }
        }
    }

    private func move(to side: DisplayPosition, _ layout: DeskLayout) {
        guard step != .connecting else { return }
        onDrop(.extend(TabletPlacement(anchor: layout.anchor.display.uuid, edge: side)))
    }

    private func toggleMirror() {
        guard step != .connecting else { return }
        onDrop(mode == .mirror ? .extend(placement) : .mirror)
    }

    private struct Pen: Shape {
        func path(in rect: CGRect) -> Path {
            Path { path in
                path.move(to: CGPoint(x: rect.minX, y: rect.midY + 3))
                var x = rect.minX
                for (width, height) in [(13.0, -6.0), (12, 5), (10, -4), (12, 4), (14, -3)] {
                    path.addQuadCurve(
                        to: CGPoint(x: x + width, y: rect.midY),
                        control: CGPoint(x: x + width / 2, y: rect.midY + height * 1.6))
                    x += width
                }
            }
        }
    }

    // MARK: - Connection

    /// Dots over Wi-Fi, dashes over a cable. It flows while the screen is on its way.
    private func rope(_ layout: DeskLayout) -> some View {
        let isWifi = isAsking || link == .wifi
        let dash: [CGFloat] = isWifi ? [0.1, 9] : [7, 8]
        let period = dash.reduce(0, +)
        return TimelineView(.animation(paused: reduceMotion || step != .connecting)) { context in
            Path { path in
                path.move(to: layout.rope.from)
                path.addLine(to: layout.rope.to)
            }
            .stroke(
                OtterTheme.onWater,
                style: StrokeStyle(
                    lineWidth: isWifi ? 5 : 3, lineCap: .round, dash: dash,
                    dashPhase: step == .connecting
                        ? -period * context.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 0.7) / 0.7
                        : 0))
        }
        .accessibilityHidden(true)
    }

    private func cut(_ layout: DeskLayout) -> some View {
        Path { path in
            let x = (layout.rope.from.x + layout.rope.to.x) / 2
            let y = (layout.rope.from.y + layout.rope.to.y) / 2
            path.move(to: CGPoint(x: x - 8, y: y - 8))
            path.addLine(to: CGPoint(x: x + 8, y: y + 8))
            path.move(to: CGPoint(x: x + 8, y: y - 8))
            path.addLine(to: CGPoint(x: x - 8, y: y + 8))
        }
        .stroke(OtterTheme.urchinOnWater, style: StrokeStyle(lineWidth: 4, lineCap: .round))
        .accessibilityHidden(true)
    }

    private var wave: Path {
        Path { path in
            path.move(to: CGPoint(x: -10, y: 236))
            for index in 0..<9 {
                let x = -10 + CGFloat(index) * 76
                path.addQuadCurve(
                    to: CGPoint(x: x + 76, y: 236),
                    control: CGPoint(x: x + 38, y: index.isMultiple(of: 2) ? 249 : 223))
            }
            path.addLine(to: CGPoint(x: 674, y: 300))
            path.addLine(to: CGPoint(x: -10, y: 300))
            path.closeSubpath()
        }
    }
}
