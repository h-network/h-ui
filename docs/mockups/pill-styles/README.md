# Pill Style Exploration — Shadows, Depth, Gloss & Material

PNG-first exploration sheet comparing **4 tactile, 100% native-renderable pill directions** across Dark and Light modes, from `120px` hero mascots down to `14px` toolbar/roster chips, a 12-pill Activity Bottle, Ticket Pills, and real macOS + iPhone crops.

- **Gallery (`~/shots/pills`):** `http://172.16.1.79:8081/design/pills/` (10 PNGs: Dark + Light side-by-side comparison + full specimen sheets for all 4 directions)
- **Zero production code touched** (`h-ui-design/pill-style-mockups`, docs + static HTML mockups only).

## 4 Directions Explored

| Direction | Material & Character | Strengths | Watch-outs |
|---|---|---|---|
| **A · Liquid Gel Capsule *(Recommended)*** | Cylindrical 4-stop vertical gradient, fitted 2-shell center seam (dark groove + bright lip), curved top specular gloss, bottom subsurface bounce, dual colored contact shadow | Highest immediate "wow" & tactile polish; reads as a jewel-like capsule in **both Dark and Light modes**; scales cleanly down to `14px` by simplifying to gradient + top glint + center seam. | Keep the outer colored shadow restrained (`0.28–0.34` opacity) on light surfaces so rows stay crisp. |
| **B · Frosted Glass & Vibrancy Rim** | Translucent acrylic shell (`ultraThinMaterial`) with floating radial CLI/state color pools, prismatic rim-light stroke, and diagonal glass sheen | Harmonizes effortlessly with macOS Sequoia / visionOS vibrancy sidebars and toolbars. | Slightly softer state contrast at `14px` on bright light backgrounds unless the colored rim stroke is boosted (`>= 1.8pt`). |
| **C · Matte Soft-Touch Ceramic** | Velvety satin gradient (no glossy glare), machined embossed center parting collar, subtle chamfered top bevel, grounded architectural shadow | Calmest hardware-inspired restraint; zero visual noise in dense Office rosters and ticket boards. | Less playful "wow" at `120px` hero size than Liquid Gel. |
| **D · H-Network Neon Core** | Midnight navy obsidian shell enclosing a bright dual-tone plasma filament, luminous rim, and ambient dual bloom | Maximum energy on dark H-Network screens and instant peripheral visibility for `working` / `failed` states. | Needs tighter bloom control in Light Mode so it does not look out of place on white Apple Light canvases. |

---

## Recommendation: Direction A (**Liquid Gel Capsule**) + Subtle Glass Rim on Toolbars

Pick **Direction A (Liquid Gel Capsule)** as the signature product pill across macOS, iPadOS, iOS, and Web:
- It delivers instant tactile delight ("real translucent gel capsule you want to pick up") without breaking Apple HIG restraint in Dark or Light mode.
- At **hero/bottle scale (`>= 32px`)**: render all 5 layers (4-stop cylindrical gradient, center seam groove + bright lip, curved upper specular gloss + hot glint ellipse, bottom subsurface bounce rim, dual dark + colored contact shadow).
- At **tiny chip scale (`12–24px`)**: automatically drop the glint ellipse & soft glow and keep 3 high-contrast cues (vertical gradient, crisp center seam, `1px` bright top rim) so it stays razor-sharp at `14px`.
- **Reduce Motion (`accessibilityReduceMotion` / `prefers-reduced-motion: reduce`):** keep the exact static 3D shading, specular gloss, and colored state ring — disable float, pulse, and bottle drop-in animations cleanly.

---

## Native Implementation Mapping

### SwiftUI (macOS / iPadOS / iOS — zero raster assets)
```swift
struct LiquidGelPill: View {
    let left: PillPalette   // CLI color (claude / codex / agy / grok)
    let right: PillPalette  // State color (idle / working / done / failed / stalled)
    let size: CGSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(spacing: 0) {
            LinearGradient(stops: [
                .init(color: left.top, location: 0.00),
                .init(color: left.mid, location: 0.46),
                .init(color: left.bot, location: 0.84),
                .init(color: left.bounce, location: 1.00)
            ], startPoint: .top, endPoint: .bottom)
            LinearGradient(stops: [
                .init(color: right.top, location: 0.00),
                .init(color: right.mid, location: 0.46),
                .init(color: right.bot, location: 0.84),
                .init(color: right.bounce, location: 1.00)
            ], startPoint: .top, endPoint: .bottom)
        }
        .overlay(alignment: .center) {
            // Fitted 2-shell center seam (dark groove + bright specular lip)
            HStack(spacing: 0) {
                Rectangle().fill(.black.opacity(0.32)).frame(width: 1.5)
                Rectangle().fill(.white.opacity(0.44)).frame(width: 1)
            }
        }
        .overlay(alignment: .top) {
            // Curved upper liquid specular gloss
            Capsule()
                .fill(LinearGradient(colors: [.white.opacity(0.68), .white.opacity(0.0)],
                                     startPoint: .top, endPoint: .bottom))
                .frame(height: size.height * 0.40)
                .padding(.horizontal, size.height * 0.14)
                .padding(.top, max(1.5, size.height * 0.07))
        }
        .clipShape(Capsule())
        .overlay(Capsule().strokeBorder(.white.opacity(0.34), lineWidth: 1))
        .shadow(color: right.mid.opacity(0.32), radius: size.height * 0.14, y: size.height * 0.09)
        .shadow(color: .black.opacity(0.36), radius: 2, y: 1.5)
        .frame(width: size.width, height: size.height)
    }
}
```

### CSS (Web UI — zero raster assets, strict CSP)
```css
.pill-gel {
  position: relative;
  border-radius: 9999px;
  overflow: hidden;
  border: 1px solid rgba(255, 255, 255, 0.34);
  background:
    linear-gradient(180deg, var(--cli-top) 0%, var(--cli-mid) 46%, var(--cli-bot) 84%, var(--cli-bounce) 100%) 0 0 / 50% 100% no-repeat,
    linear-gradient(180deg, var(--st-top) 0%, var(--st-mid) 46%, var(--st-bot) 84%, var(--st-bounce) 100%) 100% 0 / 50% 100% no-repeat;
  box-shadow:
    inset 0 -3px 5px rgba(255, 255, 255, 0.28),
    0 5px 12px color-mix(in srgb, var(--st-mid) 32%, transparent),
    0 2px 4px rgba(0, 0, 0, 0.36);
}
.pill-gel::before {
  content: "";
  position: absolute;
  inset: 7% 10% auto 10%;
  height: 40%;
  border-radius: 9999px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.68), rgba(255, 255, 255, 0));
  pointer-events: none;
}
.pill-gel::after {
  content: "";
  position: absolute;
  top: 0; bottom: 0; left: 50%;
  width: 2.5px;
  transform: translateX(-50%);
  background: linear-gradient(90deg, rgba(0, 0, 0, 0.34) 55%, rgba(255, 255, 255, 0.44) 55%);
  pointer-events: none;
}
```
