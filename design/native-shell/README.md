# Native Shell & Chrome (`native-shell`)

- **Status:** `approved`
- **Active revision:** `v1`
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md)
- **Editable source:** [`v1/src/`](v1/src/)

## Target PNGs (`v1/`)
- Web: [`web-1440-dark-idle.png`](v1/web-1440-dark-idle.png), [`web-1440-light-idle.png`](v1/web-1440-light-idle.png), [`web-390-dark-idle.png`](v1/web-390-dark-idle.png)
- macOS: [`macos-1440-dark-main.png`](v1/macos-1440-dark-main.png), [`macos-1440-light-main.png`](v1/macos-1440-light-main.png)
- iPadOS / iOS: [`ipad-1024-dark-main.png`](v1/ipad-1024-dark-main.png), [`iphone-390-dark-chat.png`](v1/iphone-390-dark-chat.png), [`iphone-390-light-chat.png`](v1/iphone-390-light-chat.png)

## Component Mapping
- Translucent sidebar rail (`--bg-rail`, `274 px` / `260 pt`) → Web `ContextPanel`, SwiftUI `NavigationSplitView` sidebar (`.ultraThinMaterial`).
- Unified toolbar (`52 px/pt`) → Web `.mac-unified-toolbar`, SwiftUI `.toolbar`.
- Transcript measure (`max-width: 840 px/pt`, `0 px` edge alignment with composer) → Web `.chat-measure`, SwiftUI `ScrollView` content column.
- Official `H-NETWORK` brand mark (`--hnet-logo-ink`, never `--accent`) → Web `BrandMarks`, SwiftUI brand header/footer.

## Revision Log
- `v1` (approved): Initial cross-platform native shell baseline across Web, macOS, iPadOS, and iOS.
