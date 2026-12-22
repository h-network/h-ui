// Renders AppIcon.iconset: the two-tone pill mascot on the H-Network navy tile.
// usage: make_icon <unused> <output.iconset>
import AppKit

let arguments = CommandLine.arguments
let ios = arguments.contains("--ios")
guard arguments.count >= 3 else {
    FileHandle.standardError.write(Data("usage: make_icon <unused> <output.iconset>\n".utf8))
    exit(1)
}
let output = URL(fileURLWithPath: arguments[2])
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)

func render(pixels: Int, fullBleed: Bool = false) -> Data {
    let size = CGFloat(pixels)
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8,
                                  samplesPerPixel: fullBleed ? 3 : 4, hasAlpha: !fullBleed, isPlanar: false,
                                  colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    let inset = fullBleed ? 0 : size * 0.08
    let tile = NSRect(x: inset, y: inset, width: size - 2 * inset, height: size - 2 * inset)
    let path = fullBleed ? NSBezierPath(rect: tile) : NSBezierPath(roundedRect: tile, xRadius: tile.width * 0.225, yRadius: tile.width * 0.225)
    NSGradient(starting: NSColor(red: 0.07, green: 0.12, blue: 0.24, alpha: 1),
               ending: NSColor(red: 0.04, green: 0.055, blue: 0.10, alpha: 1))!.draw(in: path, angle: -90)
    // Two-tone pill mascot: Claude orange left, ready green right, with the face.
    let pillWidth = tile.width * (fullBleed ? 0.62 : 0.70)
    let pillHeight = pillWidth * 30 / 56
    let pill = NSRect(x: tile.midX - pillWidth / 2, y: tile.midY - pillHeight / 2, width: pillWidth, height: pillHeight)
    let radius = pillHeight / 2
    let whole = NSBezierPath(roundedRect: pill, xRadius: radius, yRadius: radius)
    NSGradient(starting: NSColor(red: 0.27, green: 0.87, blue: 0.42, alpha: 1), ending: NSColor(red: 0.14, green: 0.70, blue: 0.29, alpha: 1))!.draw(in: whole, angle: -90)
    let left = NSBezierPath()
    left.move(to: NSPoint(x: pill.midX, y: pill.minY))
    left.line(to: NSPoint(x: pill.minX + radius, y: pill.minY))
    left.appendArc(withCenter: NSPoint(x: pill.minX + radius, y: pill.midY), radius: radius, startAngle: 270, endAngle: 90, clockwise: true)
    left.line(to: NSPoint(x: pill.midX, y: pill.maxY))
    left.close()
    NSGradient(starting: NSColor(red: 0.92, green: 0.55, blue: 0.42, alpha: 1), ending: NSColor(red: 0.79, green: 0.40, blue: 0.26, alpha: 1))!.draw(in: left, angle: -90)
    NSGradient(colors: [NSColor.white.withAlphaComponent(0.42), NSColor.white.withAlphaComponent(0.02)])!
        .draw(in: NSBezierPath(roundedRect: NSRect(x: pill.minX + pillWidth * 0.08, y: pill.midY, width: pillWidth * 0.84, height: pillHeight * 0.4),
                               xRadius: pillHeight * 0.2, yRadius: pillHeight * 0.2), angle: -90)
    let eye = pillHeight * 0.075
    NSColor(red: 0.1, green: 0.07, blue: 0.06, alpha: 1).setFill()
    NSBezierPath(ovalIn: NSRect(x: pill.minX + pillWidth * 0.36 - eye, y: pill.midY + pillHeight * 0.02 - eye, width: eye * 2, height: eye * 2)).fill()
    NSColor(red: 0.03, green: 0.1, blue: 0.2, alpha: 1).setFill()
    NSBezierPath(ovalIn: NSRect(x: pill.minX + pillWidth * 0.63 - eye, y: pill.midY + pillHeight * 0.02 - eye, width: eye * 2, height: eye * 2)).fill()
    let smile = NSBezierPath()
    smile.move(to: NSPoint(x: pill.midX - pillWidth * 0.045, y: pill.midY - pillHeight * 0.14))
    smile.curve(to: NSPoint(x: pill.midX + pillWidth * 0.045, y: pill.midY - pillHeight * 0.14),
                controlPoint1: NSPoint(x: pill.midX - pillWidth * 0.02, y: pill.midY - pillHeight * 0.24),
                controlPoint2: NSPoint(x: pill.midX + pillWidth * 0.02, y: pill.midY - pillHeight * 0.24))
    smile.lineWidth = max(1, pillHeight * 0.055)
    smile.lineCapStyle = .round
    NSColor.black.withAlphaComponent(0.55).setStroke()
    smile.stroke()
    NSGraphicsContext.restoreGraphicsState()
    return bitmap.representation(using: .png, properties: [:])!
}

if ios {
    // iOS wants one 1024 square, opaque; the system rounds the corners.
    try render(pixels: 1024, fullBleed: true).write(to: output.appendingPathComponent("icon-1024.png"))
    exit(0)
}

for base in [16, 32, 128, 256, 512] {
    try render(pixels: base).write(to: output.appendingPathComponent("icon_\(base)x\(base).png"))
    try render(pixels: base * 2).write(to: output.appendingPathComponent("icon_\(base)x\(base)@2x.png"))
}
