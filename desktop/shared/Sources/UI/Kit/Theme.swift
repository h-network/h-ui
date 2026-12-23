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
    case idle, working, done, stalled, error, unknown

    var tokens: PillTokens {
        switch self {
        case .idle: return PillTokens(top: 0x79f298, mid: 0x30d158, bottom: 0x158034, bounce: 0xa5ffbe)
        case .working: return PillTokens(top: 0x7ac6ff, mid: 0x0a84ff, bottom: 0x004db3, bounce: 0xa8d8ff)
        case .done: return PillTokens(top: 0x72f5bc, mid: 0x22c55e, bottom: 0x0f7a38, bounce: 0xb3ffd9)
        case .stalled: return PillTokens(top: 0xffd073, mid: 0xff9f0a, bottom: 0xad5d00, bounce: 0xffe2a6)
        case .error: return PillTokens(top: 0xff8c85, mid: 0xff453a, bottom: 0xa61b14, bounce: 0xffb8b3)
        case .unknown: return PillTokens(top: 0xc7c7cc, mid: 0x8e8e93, bottom: 0x48484a, bounce: 0xe5e5ea)
        }
    }

    var color: Color { tokens.mid.color }
    var top: Color { tokens.top.color }
}

/// The mascot: left half the CLI colour, right half the live state, glossy. See `HUIPill`.
struct PillMascot: View {
    var cli: String?
    var state: PillState = .idle
    var face = true

    var body: some View {
        HUIPill(material: .gel, cli: cli, state: state, face: face)
    }
}

/// Small gel capsule marking a step in the Activity Bottle.
struct PillCap: View {
    var cli: String?
    var state: PillState

    var body: some View {
        HUIPill(material: .gel, cli: cli, state: state, face: false).frame(width: 22)
    }
}

/// 16-segment recall meter in the matte look: flat satin segments, no blur.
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
                    .overlay(Capsule().strokeBorder(LinearGradient(colors: [.white.opacity(index < filled ? 0.35 : 0.12), .clear],
                                                                   startPoint: .top, endPoint: .center), lineWidth: 1))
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
