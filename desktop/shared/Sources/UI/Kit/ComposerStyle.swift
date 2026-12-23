import SwiftUI
/// Surface tokens shared by every client: one value per role, with a dark and a light variant.
enum Tokens {
    private struct RGBA {
        let r, g, b, a: Double
        init(_ hex: UInt32, _ alpha: Double = 1) {
            r = Double((hex >> 16) & 0xff) / 255; g = Double((hex >> 8) & 0xff) / 255; b = Double(hex & 0xff) / 255; a = alpha
        }
        init(white: Double, _ alpha: Double) { r = white; g = white; b = white; a = alpha }
    }

    private static func dynamic(dark: RGBA, light: RGBA) -> Color {
        Platform.dynamicColor(dark: (dark.r, dark.g, dark.b, dark.a), light: (light.r, light.g, light.b, light.a))
    }

    /// The composer card: elevated in dark, white in light.
    static let composerSurface = dynamic(dark: RGBA(0x262629), light: RGBA(0xFFFFFF))
    /// Matte chips and round buttons.
    static let controlBg = dynamic(dark: RGBA(0x2C2C30), light: RGBA(0xF2F3F6))
    static let controlHover = dynamic(dark: RGBA(0x35353A), light: RGBA(0xE5E7EC))
    static let borderStrong = dynamic(dark: RGBA(white: 1, 0.15), light: RGBA(white: 0, 0.15))
    static let textSecondary = dynamic(dark: RGBA(0xEBEBF5, 0.76), light: RGBA(0x3C3C43, 0.78))
    static let textDim = dynamic(dark: RGBA(0xEBEBF5, 0.38), light: RGBA(0x3C3C43, 0.42))
    static let accent = dynamic(dark: RGBA(0x0A84FF), light: RGBA(0x007AFF))
    static let danger = dynamic(dark: RGBA(0xFF453A), light: RGBA(0xFF3B30))
}

/// The one reading measure: the transcript and the composer share it, so their edges line up.
enum Measure {
    static let width: CGFloat = 840
    static func inset(phone: Bool) -> CGFloat { phone ? 14 : 24 }
}

extension View {
    /// Centres the view in a column of `Measure.width` with the surface's horizontal inset.
    func readingMeasure(phone: Bool) -> some View {
        padding(.horizontal, Measure.inset(phone: phone))
            .frame(maxWidth: Measure.width + 2 * Measure.inset(phone: phone))
            .frame(maxWidth: .infinity)
    }
}

/// A 28 pt matte capsule or circle with a hit area of at least 44 pt that does not add layout height.
struct MatteChip<Content: View>: View {
    var circle = false
    var tinted = false
    var dashed = false
    @ViewBuilder var content: Content
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let shape = Capsule()
        content
            .font(.system(size: 12, weight: .semibold))
            .lineLimit(1)
            .foregroundStyle(tinted ? Tokens.accent : Tokens.textSecondary)
            .padding(.horizontal, circle ? 0 : 11)
            .frame(width: circle ? 28 : nil, height: 28)
            .background(tinted ? AnyShapeStyle(Tokens.accent.opacity(0.16)) : AnyShapeStyle(Tokens.controlBg), in: shape)
            .overlay(shape.fill(LinearGradient(colors: scheme == .dark ? [.white.opacity(0.10), .black.opacity(0.06)] : [.white.opacity(0.80), .black.opacity(0.03)],
                                               startPoint: .top, endPoint: .bottom)).allowsHitTesting(false))
            .overlay(shape.strokeBorder(tinted ? Tokens.accent.opacity(0.5) : Tokens.borderStrong,
                                        style: StrokeStyle(lineWidth: 0.8, dash: dashed ? [3, 3] : [])))
            .contentShape(Rectangle().inset(by: -8))
    }
}
