import SwiftUI

/// Which finish a pill has. Both use the same hues and the same light from above.
enum PillMaterial {
    /// Liquid gel: identity and live motion (mascot, Activity Bottle, working chip). Keep under about 15 on screen.
    case gel
    /// Soft-touch ceramic: dense lists (badges, meters, dots). Gradients only, no blur, so scrolling stays smooth.
    case matte
}

/// One colour with its light and shadow variants, as the pill spec defines them.
struct PillTokens {
    let top: UInt32
    let mid: UInt32
    let bottom: UInt32
    let bounce: UInt32
}

extension UInt32 {
    var color: Color {
        Color(red: Double((self >> 16) & 0xff) / 255, green: Double((self >> 8) & 0xff) / 255, blue: Double(self & 0xff) / 255)
    }
}

extension Brand {
    static func tokens(_ name: String?) -> PillTokens {
        switch (name ?? "").lowercased() {
        case "claude": return PillTokens(top: 0xf5a587, mid: 0xd97757, bottom: 0x9f4328, bounce: 0xffb89e)
        case "codex": return PillTokens(top: 0xc9b5ff, mid: 0x9670ff, bottom: 0x5d39c7, bounce: 0xd7c7ff)
        case "agy", "antigravity", "gemini": return PillTokens(top: 0x8be0ff, mid: 0x38bdf8, bottom: 0x0b74b8, bounce: 0xb3ecff)
        case "grok": return PillTokens(top: 0x7bf0c4, mid: 0x2ec990, bottom: 0x117a55, bounce: 0xa8fae0)
        default: return PillTokens(top: 0xc7c7cc, mid: 0x8e8e93, bottom: 0x48484a, bounce: 0xe5e5ea)
        }
    }
}

/// The H-Network pill: CLI colour on the left, state on the right, a seam between, and (for the
/// mascot) a face that follows the state. Drawn in the 120 × 70 box the design spec uses.
struct HUIPill: View {
    var material: PillMaterial = .gel
    var cli: String?
    var state: PillState = .idle
    var face = true
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Canvas { context, size in
            draw(context, scale: size.width / 120, width: size.width)
        }
        .aspectRatio(120.0 / 70.0, contentMode: .fit)
        .accessibilityHidden(true)
    }

    private func gradient(_ t: PillTokens, gel: Bool) -> Gradient {
        gel
            ? Gradient(stops: [.init(color: t.top.color, location: 0), .init(color: t.mid.color, location: 0.46),
                               .init(color: t.bottom.color, location: 0.84), .init(color: t.bounce.color, location: 1)])
            : Gradient(stops: [.init(color: t.top.color, location: 0), .init(color: t.mid.color, location: 0.28),
                               .init(color: t.bottom.color, location: 1)])
    }

    private func line(_ x: CGFloat) -> Path { Path { $0.move(to: CGPoint(x: x, y: 8)); $0.addLine(to: CGPoint(x: x, y: 60)) } }

    private func draw(_ context: GraphicsContext, scale: CGFloat, width: CGFloat) {
        let tiny = width <= 34
        let gel = material == .gel
        let left = Brand.tokens(cli)
        let right = state.tokens
        let capsule = Path(roundedRect: CGRect(x: 6, y: 8, width: 108, height: 52), cornerRadius: 26)
        let from = CGPoint(x: 0, y: 8), to = CGPoint(x: 0, y: 60)

        var layer = context
        layer.scaleBy(x: scale, y: scale)
        if state == .stalled && !tiny {
            layer.translateBy(x: 60, y: 35)
            layer.rotate(by: .degrees(-5))
            layer.translateBy(x: -60, y: -35)
        }

        func body(_ c: GraphicsContext) {
            let c = c
            c.drawLayer { inner in
                var inner = inner
                inner.clip(to: capsule)
                inner.fill(Path(CGRect(x: 6, y: 8, width: 54, height: 52)), with: .linearGradient(gradient(left, gel: gel), startPoint: from, endPoint: to))
                inner.fill(Path(CGRect(x: 60, y: 8, width: 54, height: 52)), with: .linearGradient(gradient(right, gel: gel), startPoint: from, endPoint: to))
                if gel {
                    inner.stroke(line(59.4), with: .color(.black.opacity(0.34)), lineWidth: 2)
                    inner.stroke(line(61.2), with: .color(.white.opacity(0.44)), lineWidth: 1.3)
                    inner.fill(Path(roundedRect: CGRect(x: 13, y: 11, width: 94, height: 21), cornerRadius: 10.5),
                               with: .linearGradient(Gradient(stops: [.init(color: .white.opacity(0.72), location: 0), .init(color: .white.opacity(0.16), location: 0.56),
                                                                      .init(color: .white.opacity(0), location: 1)]),
                                                     startPoint: CGPoint(x: 0, y: 11), endPoint: CGPoint(x: 0, y: 32)))
                    if !tiny { inner.fill(Path(ellipseIn: CGRect(x: 20, y: 14, width: 26, height: 7)), with: .color(.white.opacity(0.5))) }
                    inner.fill(Path(roundedRect: CGRect(x: 16, y: 51, width: 88, height: 6), cornerRadius: 3),
                               with: .linearGradient(Gradient(colors: [.white.opacity(0), .white.opacity(0.4)]),
                                                     startPoint: CGPoint(x: 0, y: 51), endPoint: CGPoint(x: 0, y: 57)))
                } else {
                    inner.fill(Path(CGRect(x: 6, y: 8, width: 108, height: 5)), with: .color(.white.opacity(0.22)))
                    inner.fill(Path(CGRect(x: 6, y: 55, width: 108, height: 5)), with: .color(.black.opacity(0.22)))
                    inner.fill(Path(CGRect(x: 57.4, y: 8, width: 5.2, height: 52)), with: .color(.black.opacity(0.20)))
                    inner.stroke(line(57.4), with: .color(.white.opacity(0.26)), lineWidth: 1)
                    inner.stroke(line(60), with: .color(.black.opacity(0.42)), lineWidth: 1.6)
                    inner.stroke(line(62.6), with: .color(.white.opacity(0.34)), lineWidth: 1.2)
                }
            }
            let rim = Path(roundedRect: CGRect(x: 6.6, y: 8.6, width: 106.8, height: 50.8), cornerRadius: 25.4)
            c.stroke(rim, with: .color(gel ? .white.opacity(0.38) : .black.opacity(0.22)), lineWidth: tiny ? 2.4 : 1.2)
        }

        if gel && !tiny {
            // Coloured halo and a tight contact shadow, as in the spec. Gel pills are few, so the filter is affordable.
            layer.drawLayer { shadowed in
                var shadowed = shadowed
                shadowed.addFilter(.shadow(color: .black.opacity(scheme == .dark ? 0.42 : 0.20), radius: 1.8, x: 0, y: 1.8))
                shadowed.addFilter(.shadow(color: right.mid.color.opacity(scheme == .dark ? 0.30 : 0.25), radius: 4, x: 0, y: 4.5))
                body(shadowed)
            }
        } else {
            body(layer)
        }

        if face && !tiny { drawFace(layer) }
    }

    private func drawFace(_ context: GraphicsContext) {
        let c = context
        let ink = Color(red: 0.075, green: 0.086, blue: 0.118)
        func stroke(_ path: Path, _ width: CGFloat) { c.stroke(path, with: .color(ink), style: StrokeStyle(lineWidth: width, lineCap: .round, lineJoin: .round)) }
        func arc(_ from: CGPoint, _ control: CGPoint, _ to: CGPoint) -> Path { Path { $0.move(to: from); $0.addQuadCurve(to: to, control: control) } }
        func eye(_ x: CGFloat) {
            c.fill(Path(ellipseIn: CGRect(x: x - 4, y: 28, width: 8, height: 8)), with: .color(ink))
            c.fill(Path(ellipseIn: CGRect(x: x - 2.2, y: 28.9, width: 2.6, height: 2.6)), with: .color(.white.opacity(0.9)))
        }
        switch state {
        case .done:
            stroke(arc(CGPoint(x: 36, y: 33), CGPoint(x: 42, y: 26), CGPoint(x: 48, y: 33)), 3.2)
            stroke(arc(CGPoint(x: 72, y: 33), CGPoint(x: 78, y: 26), CGPoint(x: 84, y: 33)), 3.2)
            stroke(arc(CGPoint(x: 52, y: 40), CGPoint(x: 60, y: 48), CGPoint(x: 68, y: 40)), 2.8)
        case .error:
            for x in [CGFloat(41.5), 78.5] {
                stroke(Path { $0.move(to: CGPoint(x: x - 4.5, y: 28)); $0.addLine(to: CGPoint(x: x + 4.5, y: 37)) }, 2.9)
                stroke(Path { $0.move(to: CGPoint(x: x + 4.5, y: 28)); $0.addLine(to: CGPoint(x: x - 4.5, y: 37)) }, 2.9)
            }
            stroke(arc(CGPoint(x: 53, y: 45), CGPoint(x: 60, y: 39), CGPoint(x: 67, y: 45)), 2.6)
        case .stalled:
            stroke(Path { $0.move(to: CGPoint(x: 36, y: 31)); $0.addLine(to: CGPoint(x: 47, y: 31)) }, 3)
            stroke(Path { $0.move(to: CGPoint(x: 73, y: 31)); $0.addLine(to: CGPoint(x: 84, y: 31)) }, 3)
            c.fill(Path(ellipseIn: CGRect(x: 57.4, y: 39.4, width: 5.2, height: 5.2)), with: .color(ink))
            let badge = CGRect(x: 87.5, y: -1.5, width: 19, height: 19)
            c.fill(Path(ellipseIn: badge), with: .color(Color(red: 1, green: 0.62, blue: 0.04)))
            c.stroke(Path(ellipseIn: badge), with: .color(.white), lineWidth: 1.4)
            c.draw(Text("?").font(.system(size: 12, weight: .heavy)).foregroundStyle(Color(red: 0.09, green: 0.07, blue: 0.04)), at: CGPoint(x: 97, y: 8.4))
        default:
            eye(42); eye(78)
            stroke(arc(CGPoint(x: 53.5, y: 40.5), CGPoint(x: 60, y: 46), CGPoint(x: 66.5, y: 40.5)), 2.6)
        }
    }
}
