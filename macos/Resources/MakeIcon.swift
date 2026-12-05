import AppKit

let size = NSSize(width: 1024, height: 1024)
let image = NSImage(size: size, flipped: false) { _ in
    let body = NSBezierPath(roundedRect: NSRect(x: 76, y: 76, width: 872, height: 872), xRadius: 205, yRadius: 205)
    let top = NSColor(srgbRed: 0.21, green: 0.45, blue: 0.69, alpha: 1)
    let bottom = NSColor(srgbRed: 0.07, green: 0.19, blue: 0.34, alpha: 1)
    NSGradient(starting: bottom, ending: top)!.draw(in: body, angle: 90)
    for (index, height) in [214.0, 330, 470].enumerated() {
        let bar = NSRect(x: 260 + CGFloat(index) * 182, y: 278, width: 140, height: height)
        NSColor.white.withAlphaComponent(0.7 + Double(index) * 0.15).setFill()
        NSBezierPath(roundedRect: bar, xRadius: 44, yRadius: 44).fill()
    }
    return true
}
let bitmap = NSBitmapImageRep(data: image.tiffRepresentation!)!
try bitmap.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
