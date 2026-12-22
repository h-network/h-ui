# Pill Hybrid System (Liquid Gel + Matte Soft-Touch) — PNG-First Spec

Visual system and before/after mockup suite for the operator-approved **Hybrid Pill Direction**: **Liquid Gel (A)** for identity and live motion moments paired with **Matte Soft-Touch (C)** for dense small status pills.

- **Branch:** `h-ui-design/pill-hybrid-mockups` (docs + static mockups only; zero production code)
- **Gallery (`~/shots/pills-hybrid`):** `http://172.16.1.79:8081/design/pills-hybrid/` (18 PNGs: Dark + Light zoomed Family Sheet + Before/After pairs for macOS Main, macOS Office Conversations + Board, iPhone Chat + Status Sheet, and Web UI Desktop + 390 Mobile)

## 1. Material Assignment Rule

| Material | Where It Applies | Why |
|---|---|---|
| **`.gel` — Liquid Gel Capsule** *(focal, ≤ 15 pills on screen)* | Two-tone Mascot (all 5 states, hero + tiny), `'Working · N pills'` toolbar chip, Activity Bottle pills (12-step window), Dock icon & Menu-Bar status pill, H-Network logo pill rim, Composer progress strip | Draws the eye to live identity and motion without turning dense lists into shiny noise. |
| **`.matte` — Soft-Touch Ceramic** *(dense, high-count lists)* | Office agent roster presence pills, Ticket pills (`todo` / `doing` / `hold` / `done`), History & delivery badges (`In chat`, `delivered`, `delivering`, `unresolved`), Usage / recall depth segments, CLI picker dots, Table status chips, Watchdog alert severity pills | Instant legibility at `11–14px`, calm scannability across 20–64 items, zero scroll-jank blur passes. |

## 2. How Gel and Matte Feel Like One Family

Both variants share **one unified token set** (`HUIPillStyle`):
1. **Identical Core Hues:** Exact same `mid` hex color per CLI (`claude #d97757`, `codex #9670ff`, `agy #38bdf8`, `grok #2ec990`) and state (`working #0a84ff`, `idle/done #30d158`, `stalled/hold #ff9f0a`, `failed #ff453a`). Gel and Matte differ *only* in specular gloss and subsurface bounce.
2. **Single 12 o'Clock Light Source:** Both light from top-center (`0°`) and cast shadows straight down (`+Y`).
3. **Shared Proportions & Seam Axis:** `1.72:1` capsule aspect ratio and identical vertical center-split seam (`dark groove + bright lip` on Gel; `machined embossed collar` on Matte).
4. **Matched Elevation Hierarchy:** Gel floats ~2pt above the surface (tight dark contact shadow + soft colored subsurface halo), while Matte sits grounded (`1px` top chamfer bevel + tight `1.5px` neutral contact shadow).

## 3. Clashes Found & How We Resolved Them

1. **Gel Activity Bottle directly above Matte Recall Depth Meter (narrow sidebar):** Unconstrained Gel bloom made the sidebar feel visually split into two materials. **Resolution:** Damp the outer colored halo on bottle pills inside the glass chamber (`opacity: 0.18` vs `0.30` on hero) and give the Matte recall segments the identical CLI→accent hue gradient + `1px` top chamfer so the eye reads crystal vial over matte gauge.
2. **Matte Office Roster next to Gel Direct Chat:** Rendering 5 glossy Gel pills in the Office sidebar competed with the active conversation. **Resolution:** All roster colleagues use calm Matte presence pills; only the active header, MenuBarExtra pill, and active agent's bottle upgrade to Gel.
3. **Tiny 14px Chip Contrast:** Full multi-layer gloss and wide shadows muddy small `14px` capsules. **Resolution:** Below `24px` width, `.gel` automatically drops the hot glint ellipse and outer blur shadow, keeping only the 4-stop vertical gradient, `1px` bright rim, and crisp center seam.

## 4. Shared SwiftUI & CSS Implementation Notes

### SwiftUI (One `HUIPill` component with `.gel` / `.matte` variant)
```swift
enum PillMaterial { case gel, matte }

struct PillTokens {
    let top, mid, bottom, bounce: Color // shared across .gel and .matte
}
```
- **`.gel`:** 4-stop `LinearGradient` (`top → mid → bottom → bounce`) + center seam `HStack` + curved top `Capsule` white specular overlay (omitted glint ellipse when `width < 24`) + `strokeBorder(.white.opacity(0.36))` + dual `.shadow()` (colored halo + tight black occlusion).
- **`.matte`:** 3-stop satin `LinearGradient` (`top → mid → bottom`) + embossed center seam band + `1pt` top white / bottom dark inner edge + **zero blur filters** (optional `1pt` tight `.shadow(color: .black.opacity(0.18), radius: 1, y: 1)` only on hero scale).
- **Reduce Motion:** Keep static 3D shading and specular rim unchanged; disable float, pulse, and bottle drop animations when `accessibilityReduceMotion` / `prefers-reduced-motion: reduce` is active.

### CSS (Shared Custom Properties)
- One `.hui-pill` base with `.hui-pill--gel` and `.hui-pill--matte` modifier classes sharing `--cli-{top,mid,bot,bounce}` and `--st-{top,mid,bot,bounce}` tokens from `tokens.css`. Strict CSP safe (zero inline styles, zero raster images).

### Legibility & Performance Guardrails
- **Scrolling lists (`List` / `LazyVStack` / `#chat` / `#history-drawer`):** Never use SVG `<filter>` / CSS `filter: drop-shadow()` or `backdrop-filter` per row inside repeating lists. `.matte` uses pure gradients + `box-shadow: inset` (single GPU pass, 60/120fps).
- **Many Gel pills at once (Activity Bottle = max 12):** Cap rendered Gel bottle pills strictly to the 12-step rolling window, use `drawingGroup()` on the bottle container in SwiftUI if animating drops, and keep `.shadow()` radius tight (`<= 4pt`) on 22px bottle capsules.
