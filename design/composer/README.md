# Compact Integrated Composer (`composer`)

- **Status:** `approved`
- **Active revision:** `v2` (supersedes separate-row `composer-chips v1`)
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md)
- **Editable source:** [`v2/src/`](v2/src/)

## Target PNGs (`v2/`)
- Web (h-agent & Office): [`web-1440-dark-idle.png`](v2/web-1440-dark-idle.png), [`web-1440-dark-working.png`](v2/web-1440-dark-working.png), [`web-1440-light-idle.png`](v2/web-1440-light-idle.png), [`web-390-dark-idle.png`](v2/web-390-dark-idle.png), [`office-1440-dark-working.png`](v2/office-1440-dark-working.png)
- Native: [`macos-1440-dark-idle.png`](v2/macos-1440-dark-idle.png), [`macos-1440-dark-working.png`](v2/macos-1440-dark-working.png), [`macos-1440-light-idle.png`](v2/macos-1440-light-idle.png), [`ipad-1024-dark-idle.png`](v2/ipad-1024-dark-idle.png), [`iphone-390-dark-idle.png`](v2/iphone-390-dark-idle.png), [`iphone-390-light-working.png`](v2/iphone-390-light-working.png)

## Component Mapping
- Single container (`20 px` desktop / `18 px` mobile radius, `92 px` desktop / `78 px` mobile idle height, `0 px` left/right alignment with `840 px` transcript measure) → Web shared `IntegratedComposer.tsx` + `composer.css`, SwiftUI `IntegratedComposerView`.
- Auto-growing prompt (1 line idle → ~7 lines max → internal scroll), slim internal bottom toolbar (`28 px` visual Matte chips with `≥44 px` transparent touch hit-areas: `+`, `CLI`/`Effort` or Office context/Tickets on left; icon-only `History` + `36 px`/`32 px` round `Send/Stop` on right), flush top Liquid Gel progress strip while working, no separate chip row and no keyboard-hint footer line.

## Revision Log
- `v2` (approved): Replaced separate chip-row composer (`v1`, superseded) with unified single-container integrated composer across Web, Office Web, macOS, iPadOS, and iOS.
