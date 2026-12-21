import AppKit
import SwiftUI

struct ArrangementPicker: View {
    let tabletID: CGDirectDisplayID
    let placement: TabletPlacement
    let previewSize: CGSize
    let onPlace: (TabletPlacement, CGDirectDisplayID) -> Bool

    @State private var screens: [LayoutDisplay] = []
    @State private var names: [CGDirectDisplayID: String] = [:]
    @State private var translation = CGSize.zero
    @State private var failed = false

    private var hosts: [LayoutDisplay] { screens.filter { $0.id != tabletID } }
    private var tabletFrame: CGRect? {
        if tabletID != 0 { return screens.first { $0.id == tabletID }?.bounds }
        return DisplayArranger.resolve(placement, size: previewSize, hosts: hosts,
                                      mainID: CGMainDisplayID())?.frame
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(L("Arrangement")).font(.headline)
                Spacer()
                if let frame = tabletFrame {
                    Menu(L("Choose position")) {
                        ForEach(hosts) { host in
                            Menu(name(host)) {
                                ForEach(DisplayPosition.allCases) { side in
                                    let dock = DisplayArranger.resolve(
                                        TabletPlacement(anchor: host.uuid, edge: side),
                                        size: frame.size, hosts: hosts, mainID: CGMainDisplayID())
                                    Button(side.title) {
                                        if let dock { commit(dock) }
                                    }
                                    .disabled(dock?.placement.anchor != host.uuid || dock?.placement.edge != side)
                                }
                            }
                        }
                    }
                    .fixedSize()
                }
            }
            if let frame = tabletFrame {
                diagram(tablet: frame)
                Text(tabletID == 0
                     ? L("Drag the tablet to set its position. It applies when you connect.")
                     : L("Drag the tablet to an edge of the monitor you want."))
                    .font(.callout).foregroundStyle(.secondary)
            } else {
                Text(L("Checking the display layout.")).foregroundStyle(.secondary)
            }
            if failed {
                Text(L("Couldn't apply the position. Check the current layout and try again."))
                    .font(.callout).foregroundStyle(.red)
            }
        }
        .onAppear { refresh() }
        .onChange(of: tabletID) { _, _ in refresh() }
        .onReceive(NotificationCenter.default.publisher(
            for: NSApplication.didChangeScreenParametersNotification)) { _ in refresh() }
    }

    private func name(_ host: LayoutDisplay) -> String {
        names[host.id] ?? String(format: L("Display %@"), "\(host.id)")
    }

    private func refresh() {
        screens = DisplayArranger.displays()
        names = Dictionary(uniqueKeysWithValues: NSScreen.screens.compactMap { screen in
            guard let id = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber
            else { return nil }
            return (id.uint32Value, screen.localizedName)
        })
        translation = .zero
    }

    private func commit(_ dock: TabletDock) {
        failed = !onPlace(dock.placement, tabletID)
        refresh()
    }

    private func diagram(tablet: CGRect) -> some View {
        GeometryReader { proxy in
            let bounds = hosts.reduce(tablet) { $0.union($1.bounds) }
            let scale = max(0.001, min((proxy.size.width - 24) / bounds.width,
                                      (proxy.size.height - 24) / bounds.height) * 0.86)
            let center = CGPoint(x: proxy.size.width / 2, y: proxy.size.height / 2)
            let dragged = tablet.offsetBy(dx: translation.width / scale, dy: translation.height / scale)
            let snap = DisplayArranger.nearest(to: dragged.origin, size: tablet.size, hosts: hosts)

            ZStack {
                ForEach(hosts) { host in
                    tile(name(host), bounds: host.bounds, scale: scale, tablet: false)
                        .position(x: center.x + (host.bounds.midX - bounds.midX) * scale,
                                  y: center.y + (host.bounds.midY - bounds.midY) * scale)
                        .help(name(host))
                }
                if translation != .zero, let target = snap?.frame {
                    RoundedRectangle(cornerRadius: 4)
                        .strokeBorder(Color.accentColor, style: StrokeStyle(lineWidth: 2, dash: [4, 3]))
                        .frame(width: target.width * scale, height: target.height * scale)
                        .position(x: center.x + (target.midX - bounds.midX) * scale,
                                  y: center.y + (target.midY - bounds.midY) * scale)
                        .allowsHitTesting(false).accessibilityHidden(true)
                }
                tile(L("Tablet"), bounds: tablet, scale: scale, tablet: true)
                    .gesture(DragGesture(minimumDistance: 2, coordinateSpace: .named("screenArrangement"))
                        .onChanged { translation = $0.translation }
                        .onEnded { value in
                            let drop = tablet.offsetBy(dx: value.translation.width / scale,
                                                       dy: value.translation.height / scale)
                            translation = .zero
                            if let dock = DisplayArranger.nearest(to: drop.origin, size: tablet.size,
                                                                  hosts: hosts) { commit(dock) }
                        })
                    .position(x: center.x + (dragged.midX - bounds.midX) * scale,
                              y: center.y + (dragged.midY - bounds.midY) * scale)
            }
            .frame(width: proxy.size.width, height: proxy.size.height)
            .coordinateSpace(name: "screenArrangement")
        }
        .frame(height: 196)
        .background(OtterTheme.surfaceAlt, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(OtterTheme.border, lineWidth: 1)
        )
        .clipped()
    }

    private func tile(_ title: String, bounds: CGRect, scale: CGFloat, tablet: Bool) -> some View {
        Text(title)
            .font(.caption.weight(.semibold)).lineLimit(1).minimumScaleFactor(0.65)
            .foregroundStyle(tablet ? OtterTheme.accent : OtterTheme.textPrimary)
            .padding(4)
            .frame(width: max(1, bounds.width * scale), height: max(1, bounds.height * scale))
            .background(
                tablet ? OtterTheme.accentSoft : OtterTheme.surface,
                in: RoundedRectangle(cornerRadius: 6, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .strokeBorder(tablet ? OtterTheme.accent : OtterTheme.border, lineWidth: tablet ? 2 : 1)
            )
            .contentShape(Rectangle())
    }
}
