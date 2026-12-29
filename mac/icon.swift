import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

func icon(_ size: Int, _ name: String) {
  let c = CGContext(
    data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: 0,
    space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
  c.clear(CGRect(x: 0, y: 0, width: size, height: size))
  let k = CGFloat(size) / 1024
  c.scaleBy(x: k, y: k)
  c.translateBy(x: 0, y: 1024)
  c.scaleBy(x: 1, y: -1)
  c.setFillColor(red: 0.073, green: 0.084, blue: 0.094, alpha: 1)
  c.addPath(
    CGPath(
      roundedRect: CGRect(x: 78, y: 78, width: 868, height: 868), cornerWidth: 202,
      cornerHeight: 202, transform: nil))
  c.fillPath()
  c.setLineCap(.round)
  c.setLineJoin(.round)
  c.setLineWidth(58)
  c.setStrokeColor(red: 1, green: 1, blue: 1, alpha: 1)
  c.move(to: CGPoint(x: 348, y: 240))
  c.addLine(to: CGPoint(x: 205, y: 383))
  c.addLine(to: CGPoint(x: 348, y: 526))
  c.move(to: CGPoint(x: 211, y: 383))
  c.addLine(to: CGPoint(x: 579, y: 383))
  c.addCurve(
    to: CGPoint(x: 579, y: 759), control1: CGPoint(x: 829, y: 383),
    control2: CGPoint(x: 829, y: 759))
  c.addLine(to: CGPoint(x: 345, y: 759))
  c.strokePath()
  c.move(to: CGPoint(x: 259, y: 630))
  c.addLine(to: CGPoint(x: 572, y: 630))
  c.addCurve(
    to: CGPoint(x: 572, y: 509), control1: CGPoint(x: 659, y: 630),
    control2: CGPoint(x: 659, y: 509))
  c.addLine(to: CGPoint(x: 466, y: 509))
  c.strokePath()
  c.setStrokeColor(red: 0.40, green: 0.70, blue: 1, alpha: 1)
  c.move(to: CGPoint(x: 461, y: 259))
  c.addLine(to: CGPoint(x: 575, y: 259))
  c.addCurve(
    to: CGPoint(x: 818, y: 371), control1: CGPoint(x: 682, y: 259),
    control2: CGPoint(x: 768, y: 300))
  c.strokePath()
  let url = URL(fileURLWithPath: CommandLine.arguments[1]).appendingPathComponent(name)
  let target = CGImageDestinationCreateWithURL(
    url as CFURL, UTType.png.identifier as CFString, 1, nil)!
  CGImageDestinationAddImage(target, c.makeImage()!, nil)
  if !CGImageDestinationFinalize(target) { exit(1) }
}
for size in [16, 32, 128, 256, 512] {
  icon(size, "icon_\(size)x\(size).png")
  icon(size * 2, "icon_\(size)x\(size)@2x.png")
}
