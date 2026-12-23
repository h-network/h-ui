# Hybrid Pill System (`pills-hybrid`)

- **Status:** `approved`
- **Active revision:** `v1`
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md)
- **Editable source:** [`v1/src/`](v1/src/)

## Target PNGs (`v1/`)
- Family sheet: [`family-dark.png`](v1/family-dark.png), [`family-light.png`](v1/family-light.png)
- Surfaces: [`web-1440-dark.png`](v1/web-1440-dark.png), [`macos-1440-dark.png`](v1/macos-1440-dark.png), [`office-1440-dark.png`](v1/office-1440-dark.png), [`iphone-390-dark.png`](v1/iphone-390-dark.png)

## Component Mapping
- **Liquid Gel (`.gel`):** focal identity and live motion only — Pill mascot (horizontal in sidebar/toolbar, `-8.5°` leaning hero on start page), `Working · N pills` header chip, Activity Bottle vial, and attached composer progress strip.
- **Matte Soft-Touch Ceramic (`.matte`):** dense status and controls — composer chips, grouped tool triggers (`N pills >`), status/ticket/outcome pills, and `Usage Bottle Fill` segments. Never apply backdrop blur inside scrolling rows.

## Revision Log
- `v1` (approved): Established `.gel` + `.matte` material split and per-CLI counterpoint colours (`claude`, `codex`, `agy`, `grok`).
