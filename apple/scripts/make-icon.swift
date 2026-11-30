import AppKit
import Foundation

// Keep the monitor and pen motif used by the Android launcher icon.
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
let master = bitmap(1024)
let context = NSGraphicsContext(bitmapImageRep: master)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = context
context.imageInterpolation = .high
NSColor.clear.setFill()
NSRect(x: 0, y: 0, width: 1024, height: 1024).fill()
let tile = NSBezierPath(
    roundedRect: NSRect(x: 90, y: 90, width: 844, height: 844), xRadius: 190, yRadius: 190)
NSGraphicsContext.saveGraphicsState()
let shadow = NSShadow()
shadow.shadowColor = NSColor.black.withAlphaComponent(0.22)
shadow.shadowBlurRadius = 28
shadow.shadowOffset = NSSize(width: 0, height: -12)
shadow.set()
NSColor(srgbRed: 0, green: 0.4, blue: 0.8, alpha: 1).setFill()
tile.fill()
NSGraphicsContext.restoreGraphicsState()
NSGradient(
    starting: NSColor(srgbRed: 0.04, green: 0.52, blue: 1, alpha: 1),
    ending: NSColor(srgbRed: 0, green: 0.32, blue: 0.72, alpha: 1)
)!.draw(in: tile, angle: 270)

let teal = NSColor(srgbRed: 79 / 255, green: 209 / 255, blue: 197 / 255, alpha: 1)
teal.setFill()
let frame = NSBezierPath(
    roundedRect: NSRect(x: 252, y: 354, width: 520, height: 360), xRadius: 36, yRadius: 36)
frame.append(
    NSBezierPath(
        roundedRect: NSRect(x: 294, y: 396, width: 436, height: 276), xRadius: 8, yRadius: 8))
frame.windingRule = .evenOdd
frame.fill()
NSBezierPath(roundedRect: NSRect(x: 480, y: 274, width: 64, height: 80), xRadius: 4, yRadius: 4)
    .fill()
NSBezierPath(roundedRect: NSRect(x: 404, y: 234, width: 216, height: 40), xRadius: 12, yRadius: 12)
    .fill()
let pen = NSBezierPath()
pen.move(to: NSPoint(x: 546, y: 634))
for point in [
    NSPoint(x: 434, y: 480), NSPoint(x: 503, y: 480), NSPoint(x: 480, y: 414),
    NSPoint(x: 593, y: 558), NSPoint(x: 523, y: 558),
] {
    pen.line(to: point)
}
pen.close()
teal.withAlphaComponent(0.75).setFill()
pen.fill()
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
