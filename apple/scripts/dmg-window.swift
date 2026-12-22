import AppKit
import Foundation

// Gives the mounted Otter DMG its install window: Otter floats on the left, a rope leads to Applications.
// Usage: swift dmg-window.swift <mounted volume> <Otter.icns>
//        swift dmg-window.swift --preview <output.png>
//
// The layout is written straight into the volume's .DS_Store. Scripting Finder would need the Automation
// permission and a logged-in desktop, which a build machine may not have.

let window = NSSize(width: 640, height: 400)
let titleBar: CGFloat = 28
let iconSize: CGFloat = 128
let app = NSPoint(x: 170, y: 172)
let applications = NSPoint(x: 470, y: 172)

// MARK: - Picture

func color(_ hex: UInt32) -> NSColor {
    NSColor(
        srgbRed: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255,
        blue: CGFloat(hex & 0xFF) / 255, alpha: 1)
}
// foam, onFoam and water are OtterTheme's day colors. The icon names lie on `shallow`. Finder picks their color, and
// macOS 15 writes them in black even in dark mode; `shallow` has a contrast of 4.5 with both black and white.
let foam = color(0xCDE6E2), onFoam = color(0x0F3236), shallow = color(0x1E7F94), water = color(0x0E4F55)

/// The same wave as the app's desk, from `y` down to the bottom edge.
func wave(at y: CGFloat, height: CGFloat, from start: CGFloat) -> NSBezierPath {
    let path = NSBezierPath()
    path.move(to: NSPoint(x: start, y: y))
    var x = start
    var isDown = true
    while x < window.width {
        let bend = y + (isDown ? height : -height) * 2 / 3
        path.curve(
            to: NSPoint(x: x + 76, y: y), controlPoint1: NSPoint(x: x + 76 / 3, y: bend),
            controlPoint2: NSPoint(x: x + 76 * 2 / 3, y: bend))
        x += 76
        isDown.toggle()
    }
    path.line(to: NSPoint(x: x, y: window.height))
    path.line(to: NSPoint(x: start, y: window.height))
    path.close()
    return path
}

func picture(scale: Int) -> NSBitmapImageRep {
    let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: Int(window.width) * scale, pixelsHigh: Int(window.height) * scale,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0
    )!.retagging(with: .sRGB)!
    rep.size = window
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    // Finder measures from the top left, so the picture does too.
    let flip = NSAffineTransform()
    flip.translateX(by: 0, yBy: window.height)
    flip.scaleX(by: 1, yBy: -1)
    flip.concat()

    foam.setFill()
    NSRect(origin: .zero, size: window).fill()
    shallow.setFill()
    wave(at: 222, height: 13, from: -10).fill()
    water.setFill()
    wave(at: 318, height: 13, from: -48).fill()

    let rope = NSBezierPath()
    rope.lineWidth = 4
    rope.lineCapStyle = .round
    rope.lineJoinStyle = .round
    // Seven dashes, the last one ending in the arrow's tip.
    let end = applications.x - iconSize / 2 - 21
    rope.move(to: NSPoint(x: end - 129, y: app.y - 12))
    rope.line(to: NSPoint(x: end, y: app.y - 12))
    rope.setLineDash([9, 11], count: 2, phase: 0)
    onFoam.setStroke()
    rope.stroke()
    let head = NSBezierPath()
    head.lineWidth = 4
    head.lineCapStyle = .round
    head.lineJoinStyle = .round
    head.move(to: NSPoint(x: end - 14, y: app.y - 26))
    head.line(to: NSPoint(x: end, y: app.y - 12))
    head.line(to: NSPoint(x: end - 14, y: app.y + 2))
    head.stroke()
    NSGraphicsContext.restoreGraphicsState()
    return rep
}

// MARK: - .DS_Store

extension Data {
    mutating func put(_ value: UInt16) { Swift.withUnsafeBytes(of: value.bigEndian) { append(contentsOf: $0) } }
    mutating func put(_ value: UInt32) { Swift.withUnsafeBytes(of: value.bigEndian) { append(contentsOf: $0) } }
    mutating func put(_ value: UInt64) { Swift.withUnsafeBytes(of: value.bigEndian) { append(contentsOf: $0) } }
    mutating func put(_ value: String) { append(contentsOf: value.utf8) }
    mutating func putUTF16(_ value: String) { value.utf16.forEach { put($0) } }
    mutating func pad(to size: Int) {
        precondition(count <= size, "\(count) bytes do not fit in \(size)")
        append(Data(count: size - count))
    }
}

struct Record {
    var file: String
    var code: String
    var type: String
    var value: Data

    static func blob(_ file: String, _ code: String, _ bytes: Data) -> Record {
        var value = Data()
        value.put(UInt32(bytes.count))
        value.append(bytes)
        return Record(file: file, code: code, type: "blob", value: value)
    }

    static func position(_ file: String, _ point: NSPoint) -> Record {
        var bytes = Data()
        bytes.put(UInt32(point.x))
        bytes.put(UInt32(point.y))
        bytes.put(UInt32(0xFFFF_FFFF))
        bytes.put(UInt32(0xFFFF_0000))
        return blob(file, "Iloc", bytes)
    }
}

/// A .DS_Store is a B-tree inside a buddy allocator. These few records fit in one leaf, so the blocks have fixed
/// places: 32 the tree's header, 2048 the block table, 4096 the leaf. Every offset counts from byte 4 of the file.
func store(_ records: [Record]) -> Data {
    var leaf = Data()
    leaf.put(UInt32(0))
    leaf.put(UInt32(records.count))
    let sorted = records.sorted { ($0.file.lowercased(), $0.code) < ($1.file.lowercased(), $1.code) }
    for record in sorted {
        leaf.put(UInt32(record.file.utf16.count))
        leaf.putUTF16(record.file)
        leaf.put(record.code)
        leaf.put(record.type)
        leaf.append(record.value)
    }
    leaf.pad(to: 4096)

    var tree = Data()
    // Leaf's block number, levels above it, records, nodes, page size.
    [2, 0, UInt32(records.count), 1, 4096].forEach { tree.put($0) }
    tree.pad(to: 32)

    var table = Data()
    table.put(UInt32(3))
    table.put(UInt32(0))
    // Each address is an offset with the block's size, as a power of two, in its low five bits.
    [2048 | 11, 32 | 5, 4096 | 12].forEach { table.put(UInt32($0)) }
    table.append(Data(count: (256 - 3) * 4))
    table.put(UInt32(1))
    table.append(4)
    table.put("DSDB")
    table.put(UInt32(1))
    // The free blocks of each size, after the three above and the file's own header.
    for power in 0..<32 {
        let isFree = (6...10).contains(power) || (13...30).contains(power)
        table.put(UInt32(isFree ? 1 : 0))
        if isFree { table.put(UInt32(1) << UInt32(power)) }
    }
    let tableSize = UInt32(table.count)
    table.pad(to: 2048)

    var file = Data()
    file.put(UInt32(1))
    file.put("Bud1")
    file.put(UInt32(2048))
    file.put(tableSize)
    file.put(UInt32(2048))
    [0x100C, 0x87, 0x200B, 0].forEach { file.put(UInt32($0)) }
    file.pad(to: 4 + 32)
    file.append(tree)
    file.pad(to: 4 + 2048)
    file.append(table)
    file.append(leaf)
    return file
}

/// An alias record (version 2), the form in which Finder keeps an icon view's background picture.
func alias(to file: URL, in volume: URL) throws -> Data {
    func attributes(_ url: URL) throws -> (id: UInt32, created: Date) {
        let values = try FileManager.default.attributesOfItem(atPath: url.path)
        return ((values[.systemFileNumber] as! NSNumber).uint32Value, values[.creationDate] as! Date)
    }
    func seconds(_ date: Date) -> Double { date.timeIntervalSince1970 + 2_082_844_800 }  // since 1904
    func pascal(_ text: String, _ size: Int) -> Data {
        var data = Data([UInt8(text.utf8.count)])
        data.put(text)
        data.pad(to: size)
        return data
    }
    let name = volume.lastPathComponent
    let folder = file.deletingLastPathComponent()
    let root = try attributes(volume), parent = try attributes(folder), target = try attributes(file)

    var body = Data()
    body.put(UInt16(0))  // a file
    body.append(pascal(name, 28))
    body.put(UInt32(seconds(root.created)))
    body.put("H+")
    body.put(UInt16(5))  // ejectable
    body.put(parent.id)
    body.append(pascal(file.lastPathComponent, 64))
    body.put(target.id)
    body.put(UInt32(seconds(target.created)))
    body.append(Data(count: 8))  // creator and type
    body.put(UInt32(0xFFFF_FFFF))  // no relative levels
    body.append(Data(count: 16))

    func tag(_ number: UInt16, _ value: Data) {
        body.put(number)
        body.put(UInt16(value.count))
        body.append(value)
        if value.count % 2 == 1 { body.append(0) }
    }
    func counted(_ text: String) -> Data {
        var data = Data()
        data.put(UInt16(text.utf16.count))
        data.putUTF16(text)
        return data
    }
    func fine(_ date: Date) -> Data {
        var data = Data()
        data.put(UInt64(seconds(date) * 65536))
        return data
    }
    var parentID = Data()
    parentID.put(parent.id)
    let path = "\(folder.lastPathComponent)/\(file.lastPathComponent)"
    tag(0, Data(folder.lastPathComponent.utf8))
    tag(1, parentID)
    tag(2, Data("\(name):\(path.replacingOccurrences(of: "/", with: ":"))".utf8))
    tag(14, counted(file.lastPathComponent))
    tag(15, counted(name))
    tag(16, fine(root.created))
    tag(17, fine(target.created))
    tag(18, Data("/\(path)".utf8))
    tag(19, Data(volume.path.utf8))
    tag(0xFFFF, Data())

    var record = Data(count: 4)
    record.put(UInt16(body.count + 8))
    record.put(UInt16(2))
    record.append(body)
    return record
}

// MARK: - Run

let arguments = CommandLine.arguments
if arguments.count == 3, arguments[1] == "--preview" {
    try picture(scale: 2).representation(using: .png, properties: [:])!
        .write(to: URL(fileURLWithPath: arguments[2]))
    exit(0)
}
guard arguments.count == 3 else {
    fputs("Usage: swift dmg-window.swift <mounted volume> <Otter.icns> | --preview <output.png>\n", stderr)
    exit(1)
}
let volume = URL(fileURLWithPath: arguments[1], isDirectory: true)
// Only decoration, so the build goes on without it.
let icon = NSImage(contentsOf: URL(fileURLWithPath: arguments[2]))
if icon == nil || !NSWorkspace.shared.setIcon(icon, forFile: volume.path) {
    fputs("warning: could not set the volume icon\n", stderr)
}

let folder = volume.appendingPathComponent(".background", isDirectory: true)
try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
let background = folder.appendingPathComponent("background.tiff")
// One file with the normal and the Retina picture.
try NSBitmapImageRep.representationOfImageReps(in: [picture(scale: 1), picture(scale: 2)], using: .tiff, properties: [:])!
    .write(to: background)

func plist(_ values: [String: Any]) throws -> Data {
    try PropertyListSerialization.data(fromPropertyList: values, format: .binary, options: 0)
}
let bounds = NSRect(x: 240, y: 180, width: window.width, height: window.height + titleBar)
let view = try plist([
    "viewOptionsVersion": 1, "arrangeBy": "none", "iconSize": Double(iconSize), "textSize": 13.0,
    "labelOnBottom": true, "showIconPreview": false, "showItemInfo": false,
    "gridSpacing": 100.0, "gridOffsetX": 0.0, "gridOffsetY": 0.0,
    "scrollPositionX": 0.0, "scrollPositionY": 0.0,
    "backgroundType": 2, "backgroundImageAlias": try alias(to: background, in: volume),
    "backgroundColorRed": 1.0, "backgroundColorGreen": 1.0, "backgroundColorBlue": 1.0,
])
let frame = try plist([
    "WindowBounds": NSStringFromRect(bounds), "ShowSidebar": false, "ContainerShowSidebar": false,
    "ShowToolbar": false, "ShowTabView": false, "ShowStatusBar": false, "ShowPathbar": false,
    "PreviewPaneVisibility": false,
])
var version = Data()
version.put(UInt32(1))
try store([
    .blob(".", "bwsp", frame),
    .blob(".", "icvp", view),
    .blob(".", "pBBk", try background.bookmarkData()),
    Record(file: ".", code: "vSrn", type: "long", value: version),
    .position("Otter.app", app),
    .position("Applications", applications),
]).write(to: volume.appendingPathComponent(".DS_Store"))
