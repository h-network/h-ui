import SwiftUI

/// H-Network identity on system materials: the CLI colours, the two-tone pill
/// mascot, the Activity Bottle step cap and the recall meter. Everything else
/// is system colour, system fonts and system controls.
enum Brand {
    static let claude = Color(red: 0.851, green: 0.467, blue: 0.341)
    static let codex = Color(red: 0.616, green: 0.482, blue: 1.0)
    static let agy = Color(red: 0.220, green: 0.741, blue: 0.973)
    static let grok = Color(red: 0.204, green: 0.827, blue: 0.600)

    static func cli(_ name: String?) -> Color {
        switch (name ?? "").lowercased() {
        case "claude": return claude
        case "codex": return codex
        case "agy", "antigravity", "gemini": return agy
        case "grok": return grok
        default: return .gray
        }
    }

    static func displayName(_ name: String) -> String {
        switch name.lowercased() {
        case "agy": return "AGY"
        default: return name.prefix(1).uppercased() + name.dropFirst()
        }
    }
}

/// What the right half of the pill says.
enum PillState {
    case idle, working, error

    var color: Color {
        switch self {
        case .idle: return Color(red: 0.19, green: 0.82, blue: 0.35)
        case .working: return Color(red: 0.04, green: 0.52, blue: 1.0)
        case .error: return Color(red: 1.0, green: 0.27, blue: 0.23)
        }
    }

    var top: Color {
        switch self {
        case .idle: return Color(red: 0.27, green: 0.87, blue: 0.42)
        case .working: return Color(red: 0.25, green: 0.63, blue: 1.0)
        case .error: return Color(red: 1.0, green: 0.41, blue: 0.38)
        }
    }
}

/// Left half: the CLI colour. Right half: live state. Optional face.
struct PillMascot: View {
    var cli: String?
    var state: PillState = .idle
    var face = true

    var body: some View {
        Canvas { context, size in
            let rect = CGRect(origin: .zero, size: size).insetBy(dx: 0.5, dy: 0.5)
            let radius = rect.height / 2
            let whole = Path(roundedRect: rect, cornerRadius: radius)
            let left = Brand.cli(cli)

            context.fill(whole, with: .linearGradient(
                Gradient(colors: [state.top, state.color]), startPoint: CGPoint(x: 0, y: rect.minY), endPoint: CGPoint(x: 0, y: rect.maxY)))

            var half = Path()
            let mid = rect.midX
            half.move(to: CGPoint(x: mid, y: rect.minY))
            half.addLine(to: CGPoint(x: rect.minX + radius, y: rect.minY))
            half.addArc(center: CGPoint(x: rect.minX + radius, y: rect.midY), radius: radius,
                        startAngle: .degrees(-90), endAngle: .degrees(90), clockwise: true)
            half.addLine(to: CGPoint(x: mid, y: rect.maxY))
            half.closeSubpath()
            context.fill(half, with: .linearGradient(
                Gradient(colors: [left.opacity(0.92), left]), startPoint: CGPoint(x: 0, y: rect.minY), endPoint: CGPoint(x: 0, y: rect.maxY)))

            let gloss = Path(roundedRect: CGRect(x: rect.minX + rect.width * 0.08, y: rect.minY + rect.height * 0.1,
                                                 width: rect.width * 0.84, height: rect.height * 0.32), cornerRadius: rect.height * 0.16)
            context.fill(gloss, with: .linearGradient(
                Gradient(colors: [.white.opacity(0.42), .white.opacity(0.02)]),
                startPoint: CGPoint(x: 0, y: gloss.boundingRect.minY), endPoint: CGPoint(x: 0, y: gloss.boundingRect.maxY)))

            if face && size.height >= 16 {
                let eye = rect.height * 0.075
                let y = rect.midY + rect.height * 0.04
                context.fill(Path(ellipseIn: CGRect(x: rect.width * 0.36 - eye, y: y - eye, width: eye * 2, height: eye * 2)),
                             with: .color(Color(red: 0.1, green: 0.07, blue: 0.06)))
                context.fill(Path(ellipseIn: CGRect(x: rect.width * 0.63 - eye, y: y - eye, width: eye * 2, height: eye * 2)),
                             with: .color(Color(red: 0.03, green: 0.1, blue: 0.2)))
                var smile = Path()
                smile.move(to: CGPoint(x: rect.midX - rect.width * 0.045, y: y + rect.height * 0.14))
                smile.addQuadCurve(to: CGPoint(x: rect.midX + rect.width * 0.045, y: y + rect.height * 0.14),
                                   control: CGPoint(x: rect.midX, y: y + rect.height * 0.27))
                context.stroke(smile, with: .color(.black.opacity(0.55)), style: StrokeStyle(lineWidth: max(1, rect.height * 0.055), lineCap: .round))
            }
        }
        .aspectRatio(60.0 / 34.0, contentMode: .fit)
        .accessibilityHidden(true)
    }
}

/// Tiny two-tone capsule used as a step marker in the Activity Bottle.
struct PillCap: View {
    var cli: String?
    var state: PillState

    var body: some View {
        Capsule()
            .fill(LinearGradient(stops: [.init(color: Brand.cli(cli), location: 0.5), .init(color: state.color, location: 0.5)],
                                 startPoint: .leading, endPoint: .trailing))
            .frame(width: 12, height: 6)
    }
}

/// 16-segment capsule meter, filled with the CLI/state gradient.
struct PillMeter: View {
    var filled: Int
    var cli: String?
    var segments = 16

    var body: some View {
        HStack(spacing: 3) {
            ForEach(0..<segments, id: \.self) { index in
                Capsule()
                    .fill(index < filled
                          ? AnyShapeStyle(LinearGradient(stops: [.init(color: Brand.cli(cli), location: 0.45), .init(color: PillState.working.color, location: 0.55)],
                                                         startPoint: .leading, endPoint: .trailing))
                          : AnyShapeStyle(.quaternary))
                    .frame(height: 7)
            }
        }
        .accessibilityElement()
        .accessibilityLabel("Recall depth")
        .accessibilityValue("\(filled) of \(segments)")
    }
}

/// Small tag next to a title, like the session name.
struct TagCapsule: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.caption2)
            .foregroundStyle(.secondary)
            .padding(.horizontal, 6)
            .padding(.vertical, 1)
            .background(.quaternary.opacity(0.7), in: Capsule())
    }
}

/// Dock icon tile: the mascot on the H-Network navy.
struct IconTile: View {
    var size: CGFloat = 44

    var body: some View {
        RoundedRectangle(cornerRadius: size * 0.225, style: .continuous)
            .fill(LinearGradient(colors: [Color(red: 0.075, green: 0.149, blue: 0.259), Color(red: 0.027, green: 0.063, blue: 0.122)],
                                 startPoint: .top, endPoint: .bottom))
            .overlay(PillMascot(cli: "claude", state: .idle, face: true).padding(size * 0.14))
            .frame(width: size, height: size)
    }
}

extension View {
    /// Rounded grouped surface used for sidebar sections.
    func groupSurface() -> some View {
        frame(maxWidth: .infinity, alignment: .leading)
            .padding(10)
            .background(Platform.surface, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(.quaternary, lineWidth: 0.5))
    }
}
