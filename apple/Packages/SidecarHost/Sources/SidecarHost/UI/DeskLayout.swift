import CoreGraphics

/// Where the screens sit in the drawing. Distance says how connected the tablet is, side says how
/// the displays are arranged, and overlap says mirroring. Points are in a 600 x 290 stage.
struct DeskLayout {
    enum Distance: CGFloat {
        case docked = 0
        case paused = 18
        case connecting = 34
        case lost = 58
        case apart = 64
    }

    struct Host: Identifiable {
        let display: LayoutDisplay
        let frame: CGRect
        var id: CGDirectDisplayID { display.id }
    }

    enum Drop: Equatable {
        case mirror
        case extend(TabletPlacement)
    }

    static let stage = CGSize(width: 600, height: 290)
    private static let single = CGSize(width: 216, height: 136)
    private static let gap: CGFloat = 6

    let hosts: [Host]
    /// The tablet's frame, and where the line to it starts and ends.
    let tablet: CGRect
    let rope: (from: CGPoint, to: CGPoint)
    let anchorIndex: Int
    /// Stage points for one drawing unit; the drawing shrinks when it doesn't fit.
    let zoom: CGFloat
    private let unit: CGFloat

    var anchor: Host { hosts[anchorIndex] }

    /// `displays` must not be empty. A single display is drawn at a fixed size; several keep their
    /// real positions.
    init(displays: [LayoutDisplay], mainID: CGDirectDisplayID, placement: TabletPlacement,
         mode: DisplayMode, distance: Distance) {
        let union = displays.dropFirst().reduce(displays[0].bounds) { $0.union($1.bounds) }
        var frames: [CGRect]
        if displays.count == 1 {
            frames = [CGRect(x: -Self.single.width / 2, y: -Self.single.height / 2,
                             width: Self.single.width, height: Self.single.height)]
        } else {
            let scale = min(340 / union.width, 150 / union.height)
            frames = displays.map {
                CGRect(x: ($0.bounds.minX - union.midX) * scale, y: ($0.bounds.minY - union.midY) * scale,
                       width: $0.bounds.width * scale, height: $0.bounds.height * scale)
            }
        }
        let index = displays.firstIndex { $0.uuid == placement.anchor }
            ?? displays.firstIndex { $0.id == mainID } ?? 0
        let host = frames[index]
        let unit = host.width / Self.single.width
        let size = CGSize(width: 132 * unit, height: 84 * unit)

        let (dx, dy) = Self.direction(placement.edge)
        let drift = distance.rawValue * (dy == 0 ? 1 : 0.28)
        var center: CGPoint
        if mode == .mirror, distance == .docked || distance == .paused || distance == .connecting {
            let away = distance.rawValue * 0.5
            center = CGPoint(x: host.midX + 104 * unit + away, y: host.midY + 44 * unit + away * 0.3)
        } else {
            center = CGPoint(
                x: host.midX + dx * (host.width / 2 + Self.gap + size.width / 2 + drift),
                y: host.midY + dy * (host.height / 2 + Self.gap + size.height / 2 + drift))
            if dy == 0 {
                center.y += 22 * unit + CGFloat(placement.offset) * host.height
            } else {
                center.x += CGFloat(placement.offset) * host.width
            }
        }
        var tablet = CGRect(x: center.x - size.width / 2, y: center.y - size.height / 2,
                            width: size.width, height: size.height)
        var from = CGPoint(
            x: dx == 0 ? center.x : host.midX + dx * (host.width / 2 + 8),
            y: dy == 0 ? center.y : host.midY + dy * (host.height / 2 + 6))
        var to = CGPoint(
            x: dx == 0 ? center.x : center.x - dx * (size.width / 2 + 8),
            y: dy == 0 ? center.y : center.y - dy * (size.height / 2 + 6))

        // Center everything, a little above the middle to leave room for the stand and the wave.
        let all = frames.reduce(tablet) { $0.union($1) }
        let zoom = min(1, (Self.stage.width - 48) / all.width, 246 / all.height)
        func place(_ point: CGPoint) -> CGPoint {
            CGPoint(x: Self.stage.width / 2 + (point.x - all.midX) * zoom,
                    y: Self.stage.height / 2 - 9 + (point.y - all.midY) * zoom)
        }
        func place(_ rect: CGRect) -> CGRect {
            CGRect(origin: place(rect.origin), size: CGSize(width: rect.width * zoom, height: rect.height * zoom))
        }
        tablet = place(tablet)
        from = place(from)
        to = place(to)
        frames = frames.map(place)

        hosts = zip(displays, frames).map { Host(display: $0, frame: $1) }
        self.tablet = tablet
        rope = (from, to)
        anchorIndex = index
        self.zoom = zoom
        self.unit = unit
    }

    /// What dropping the tablet with its center at `point` means.
    func drop(at point: CGPoint) -> Drop {
        for host in hosts
        where abs(point.x - host.frame.midX) < host.frame.width * 0.42
            && abs(point.y - host.frame.midY) < host.frame.height * 0.42 {
            return .mirror
        }
        let host = hosts.min { Self.gap(from: point, to: $0.frame) < Self.gap(from: point, to: $1.frame) }!
        let x = (point.x - host.frame.midX) / (host.frame.width + tablet.width)
        let y = (point.y - host.frame.midY) / (host.frame.height + tablet.height)
        let edge: DisplayPosition = abs(x) > abs(y) ? (x > 0 ? .right : .left) : (y > 0 ? .below : .above)
        var offset = edge == .left || edge == .right
            ? (point.y - host.frame.midY - 22 * unit * zoom) / host.frame.height
            : (point.x - host.frame.midX) / host.frame.width
        // Near the middle, line the centers up.
        if abs(offset) < 0.15 { offset = 0 }
        return .extend(TabletPlacement(anchor: host.display.uuid, edge: edge, offset: Double(offset)))
    }

    private static func gap(from point: CGPoint, to rect: CGRect) -> CGFloat {
        hypot(max(rect.minX - point.x, 0, point.x - rect.maxX), max(rect.minY - point.y, 0, point.y - rect.maxY))
    }

    private static func direction(_ edge: DisplayPosition) -> (CGFloat, CGFloat) {
        switch edge {
        case .right: return (1, 0)
        case .left: return (-1, 0)
        case .above: return (0, -1)
        case .below: return (0, 1)
        }
    }
}
