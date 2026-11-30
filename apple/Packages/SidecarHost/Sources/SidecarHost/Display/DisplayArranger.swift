import ColorSync
import CoreGraphics
import Foundation

struct LayoutDisplay: Identifiable, Equatable {
    let id: CGDirectDisplayID
    let uuid: String
    let bounds: CGRect
}

struct TabletPlacement: Codable, Equatable {
    var anchor: String?
    var edge: DisplayPosition
    // Offset from centered alignment, as a fraction of the anchor's parallel edge.
    var offset: Double = 0

    private static let key = "macTabletPlacement"
    static func load(from defaults: UserDefaults = .standard) -> Self {
        if let data = defaults.data(forKey: key),
           let saved = try? JSONDecoder().decode(Self.self, from: data), saved.offset.isFinite {
            return saved
        }
        let old = defaults.string(forKey: "displayPosition") ?? ""
        return Self(edge: DisplayPosition(rawValue: old) ?? .right)
    }

    func save(to defaults: UserDefaults = .standard) {
        if let data = try? JSONEncoder().encode(self) { defaults.set(data, forKey: Self.key) }
    }
}

struct TabletDock {
    let frame: CGRect
    let placement: TabletPlacement
}

enum DisplayArranger {
    static func displays() -> [LayoutDisplay] {
        var count: UInt32 = 0
        guard CGGetActiveDisplayList(0, nil, &count) == .success, count > 0 else { return [] }
        var ids = Array(repeating: CGDirectDisplayID(0), count: Int(count))
        guard CGGetActiveDisplayList(count, &ids, &count) == .success else { return [] }
        return ids.prefix(Int(count)).compactMap { id in
            let bounds = CGDisplayBounds(id)
            guard CGDisplayMirrorsDisplay(id) == kCGNullDirectDisplay,
                  bounds.width > 1, bounds.height > 1,
                  let uuid = CGDisplayCreateUUIDFromDisplayID(id)?.takeRetainedValue()
            else { return nil }
            return LayoutDisplay(id: id, uuid: CFUUIDCreateString(nil, uuid) as String, bounds: bounds)
        }
    }

    // Along each edge the nearest legal origin is either the desired coordinate,
    // the limit of that edge, or flush with another monitor.
    static func nearest(to origin: CGPoint, size: CGSize, hosts: [LayoutDisplay],
                        anchor: LayoutDisplay? = nil, edge: DisplayPosition? = nil) -> TabletDock? {
        guard size.width > 0, size.height > 0 else { return nil }
        var best: TabletDock?
        var distance = CGFloat.infinity
        for host in hosts where anchor == nil || host.id == anchor?.id {
            let b = host.bounds
            for side in DisplayPosition.allCases where edge == nil || side == edge {
                let vertical = side == .left || side == .right
                let start = vertical ? b.minY : b.minX
                let length = vertical ? b.height : b.width
                let span = vertical ? size.height : size.width
                let overlap = min(32, length, span)
                let along = vertical ? origin.y : origin.x
                var stops = [along]
                for other in hosts where other.id != host.id {
                    let r = other.bounds
                    stops += vertical ? [r.minY - span, r.maxY] : [r.minX - span, r.maxX]
                }
                for stop in stops {
                    let p = min(max(stop.rounded(), start - span + overlap), start + length - overlap)
                    let x = vertical ? (side == .left ? b.minX - size.width : b.maxX) : p
                    let y = vertical ? p : (side == .above ? b.minY - size.height : b.maxY)
                    let frame = CGRect(origin: CGPoint(x: x, y: y), size: size)
                    let d = hypot(x - origin.x, y - origin.y)
                    guard d < distance, hosts.allSatisfy({ frame.intersection($0.bounds).isEmpty })
                    else { continue }
                    distance = d
                    let offset = (p - start - (length - span) / 2) / length
                    best = TabletDock(frame: frame, placement: TabletPlacement(
                        anchor: host.uuid, edge: side, offset: offset))
                }
            }
        }
        return best
    }

    static func resolve(_ placement: TabletPlacement, size: CGSize, hosts: [LayoutDisplay],
                        mainID: CGDirectDisplayID) -> TabletDock? {
        guard let host = hosts.first(where: { $0.uuid == placement.anchor })
                ?? hosts.first(where: { $0.id == mainID }) ?? hosts.first else { return nil }
        let b = host.bounds
        let x = b.midX - size.width / 2 + placement.offset * b.width
        let y = b.midY - size.height / 2 + placement.offset * b.height
        let desired: CGPoint
        switch placement.edge {
        case .right: desired = CGPoint(x: b.maxX, y: y)
        case .left:  desired = CGPoint(x: b.minX - size.width, y: y)
        case .above: desired = CGPoint(x: x, y: b.minY - size.height)
        case .below: desired = CGPoint(x: x, y: b.maxY)
        }
        return nearest(to: desired, size: size, hosts: hosts, anchor: host, edge: placement.edge)
            ?? nearest(to: desired, size: size, hosts: hosts)
    }

    static func place(virtualID: CGDirectDisplayID, placement: TabletPlacement) -> Bool {
        let screens = displays()
        let main = CGMainDisplayID()
        guard virtualID != main, let tablet = screens.first(where: { $0.id == virtualID }),
              let dock = resolve(placement, size: tablet.bounds.size,
                                 hosts: screens.filter { $0.id != virtualID }, mainID: main)
        else { return false }
        if dock.frame.origin == tablet.bounds.origin { return true }
        var config: CGDisplayConfigRef?
        guard CGBeginDisplayConfiguration(&config) == .success, let config else { return false }
        let result = CGConfigureDisplayOrigin(config, virtualID, Int32(dock.frame.minX), Int32(dock.frame.minY))
        guard result == .success else {
            CGCancelDisplayConfiguration(config)
            return false
        }
        guard CGCompleteDisplayConfiguration(config, .forSession) == .success else { return false }
        return CGDisplayBounds(virtualID).origin == dock.frame.origin
    }
}
