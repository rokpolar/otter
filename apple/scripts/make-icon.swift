import AppKit
import Foundation

// Draws the otter from docs/logo.svg on a white macOS icon tile.
// Usage: swift make-icon.swift Otter.iconset && iconutil -c icns Otter.iconset -o ../Resources/Otter.icns
guard CommandLine.arguments.count == 2 else {
    fputs("Usage: swift make-icon.swift <output.iconset>\n", stderr)
    exit(1)
}
let directory = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)

func bitmap(_ pixels: Int) -> NSBitmapImageRep {
    NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
        isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0
    )!
}

// The same path as docs/logo.svg, in its 1024-unit SVG coordinates (y grows downward).
let otterPath = """
    M 150 688 C 220 670 295 635 350 580 C 410 470 470 425 540 425 C 620 425 680 455 720 470 \
    C 760 440 820 430 860 460 C 895 485 915 525 905 550 C 895 580 860 595 820 600 \
    C 790 620 765 640 745 655 L 752 712 Q 754 735 730 735 L 702 735 Q 686 733 690 715 L 688 668 \
    C 640 648 580 628 520 632 C 470 636 432 656 412 680 L 408 728 Q 406 745 388 745 L 358 745 \
    Q 342 743 346 728 L 352 694 C 290 708 220 722 160 720 C 128 719 126 698 150 688 Z
    """
// Centre of the otter's bounding box and the scale that fits it inside the tile.
let otterCentre = NSPoint(x: 518, y: 585)
let otterScale: CGFloat = 0.9

func place(_ x: CGFloat, _ y: CGFloat) -> NSPoint {
    NSPoint(x: 512 + (x - otterCentre.x) * otterScale, y: 512 - (y - otterCentre.y) * otterScale)
}

// Parses the absolute M, L, C, Q and Z commands the logo uses.
func bezier(_ svg: String) -> NSBezierPath {
    let path = NSBezierPath()
    var tokens = svg.split(whereSeparator: { $0 == " " || $0 == "\n" })[...]
    var current = NSPoint.zero
    func number() -> CGFloat { CGFloat(Double(tokens.popFirst()!)!) }
    while let command = tokens.popFirst() {
        switch command {
        case "M":
            current = NSPoint(x: number(), y: number())
            path.move(to: place(current.x, current.y))
        case "L":
            current = NSPoint(x: number(), y: number())
            path.line(to: place(current.x, current.y))
        case "C":
            let c1 = place(number(), number()), c2 = place(number(), number())
            current = NSPoint(x: number(), y: number())
            path.curve(to: place(current.x, current.y), controlPoint1: c1, controlPoint2: c2)
        case "Q":
            let control = NSPoint(x: number(), y: number())
            let end = NSPoint(x: number(), y: number())
            let c1 = NSPoint(
                x: current.x + 2 / 3 * (control.x - current.x),
                y: current.y + 2 / 3 * (control.y - current.y))
            let c2 = NSPoint(
                x: end.x + 2 / 3 * (control.x - end.x), y: end.y + 2 / 3 * (control.y - end.y))
            path.curve(
                to: place(end.x, end.y), controlPoint1: place(c1.x, c1.y),
                controlPoint2: place(c2.x, c2.y))
            current = end
        case "Z":
            path.close()
        default:
            fatalError("Unsupported path command \(command)")
        }
    }
    return path
}

func circle(_ x: CGFloat, _ y: CGFloat, _ radius: CGFloat) -> NSBezierPath {
    let centre = place(x, y), r = radius * otterScale
    return NSBezierPath(ovalIn: NSRect(x: centre.x - r, y: centre.y - r, width: r * 2, height: r * 2))
}

let master = bitmap(1024)
let context = NSGraphicsContext(bitmapImageRep: master)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = context
context.imageInterpolation = .high
NSColor.clear.setFill()
NSRect(x: 0, y: 0, width: 1024, height: 1024).fill()
let tile = NSBezierPath(
    roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 185, yRadius: 185)
NSGraphicsContext.saveGraphicsState()
let shadow = NSShadow()
shadow.shadowColor = NSColor.black.withAlphaComponent(0.25)
shadow.shadowBlurRadius = 24
shadow.shadowOffset = NSSize(width: 0, height: -10)
shadow.set()
NSColor.white.setFill()
tile.fill()
NSGraphicsContext.restoreGraphicsState()

let teal = NSColor(srgbRed: 26 / 255, green: 130 / 255, blue: 153 / 255, alpha: 1)
teal.setFill()
bezier(otterPath).fill()
circle(792, 452, 20).fill()
NSColor.white.setFill()
circle(845, 505, 11).fill()
NSGraphicsContext.restoreGraphicsState()

let image = NSImage(size: NSSize(width: 1024, height: 1024))
image.addRepresentation(master)
for points in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = points * scale
        let rep = bitmap(pixels)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        NSGraphicsContext.current?.imageInterpolation = .high
        image.draw(
            in: NSRect(x: 0, y: 0, width: pixels, height: pixels), from: .zero, operation: .copy,
            fraction: 1)
        NSGraphicsContext.restoreGraphicsState()
        let suffix = scale == 2 ? "@2x" : ""
        let url = directory.appendingPathComponent("icon_\(points)x\(points)\(suffix).png")
        guard let data = rep.representation(using: .png, properties: [:]) else {
            fatalError("Could not encode icon")
        }
        try data.write(to: url, options: .atomic)
    }
}
print(directory.path)
