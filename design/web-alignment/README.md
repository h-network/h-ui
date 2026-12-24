# Web UI Alignment (`web-alignment`) — `h-agent` Web ↔ `h-mesh` Office Web

- **Status:** `proposed` (awaiting operator approval; no production code written yet)
- **Active revision:** `v2` (unifies both web modes into one persistent `AppShell`)
- **Audit & Shared-Component Plan:** [../../docs/design/ALIGNMENT-web.md](../../docs/design/ALIGNMENT-web.md)
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md) · **Process:** [../../docs/DESIGN-PROCESS.md](../../docs/DESIGN-PROCESS.md)
- **Editable source:** [`v2/src/`](v2/src/)

## Target PNGs (`v2/`)

### Aligned Desktop Shells (`1440×900`, Dark + Light)
- [`agent-1440-dark-aligned-chat.png`](v2/agent-1440-dark-aligned-chat.png) — `h-agent` mode: shared `UnifiedHeader` + Connection Switcher pill, translucent `SidebarFrame` (Identity Card, Activity Bottle, Usage Bottle Fill, Session Controls, `H-NETWORK` + `⌘K` + Theme footer), `RichContent` (table, Mermaid SVG, unified diff), `IntegratedComposer`, and `InspectorPanel` (`History`).
- [`office-1440-dark-aligned-chat.png`](v2/office-1440-dark-aligned-chat.png) — `h-mesh` office mode: **exact same `AppShell`, header, sidebar chrome & footer, `RichContent` (with Mermaid SVG + diff + Copy), and `InspectorPanel` (`Agent | History | Tickets`)** with the shared Liquid Gel `ActivityBottle` and grouped `Colleague Actions` popover replacing the loose header `Pause` button.
- [`agent-1440-light-aligned.png`](v2/agent-1440-light-aligned.png) — Light theme parity for `h-agent` landing state (`H-NETWORK · h-ui` lockup, `-8.5°` tilted hero pill, metadata pills, 2×2 suggestions).
- [`office-1440-light-aligned.png`](v2/office-1440-light-aligned.png) — Light theme parity for Office colleague chat (`alice Lead`) with the shared date-grouped searchable `HistoryList` inside the `History` inspector tab.

### Connection Switching, Working Gel, Dialogs/Toasts & Palette
- [`connection-switch-1440-dark.png`](v2/connection-switch-1440-dark.png) — **"One app, mode follows the connection"**: header Connection Switcher dropdown switching between `h-agent · research` (`Agent`) and `h-mesh · demo/private` (`Office`) inside the same persistent shell.
- [`agent-1440-dark-working-gel.png`](v2/agent-1440-dark-working-gel.png) — `h-agent` working state: Liquid Gel `Working · 3 pills` header chip, flush top Gel composer strip, active Activity Bottle, `Stop` button, and ephemeral bottom-right `ToastStack`.
- [`office-1440-dark-working-gel.png`](v2/office-1440-dark-working-gel.png) — Office working state: identical Gel working grammar + `Colleague Actions` popover (`Pause colleague…`, `Switch to tmux…`, `Open Ticket Board`).
- [`office-1440-dark-dialogs-toasts.png`](v2/office-1440-dark-dialogs-toasts.png) — Shared feedback grammar: `ModalDialog` (`Pause "eve"?`), persistent top `Banner` (uncertain/error only), and ephemeral `ToastStack` (transient action confirmations).
- [`palette-1440-dark-unified.png`](v2/palette-1440-dark-unified.png) — Shared `⌘K` `CommandPalette` with mode-aware placeholder (`"Search connections, colleagues, views, commands…"`) and top `"Connections"` switching group.

### Compact Desktop (`1024×768`) & Mobile (`390×844`)
- [`aligned-1024-dark-compact.png`](v2/aligned-1024-dark-compact.png) — `1024×768` compact layout (`232 px` translucent sidebar, auto-collapsed inspector, unified `52 px` toolbar, centered composer).
- [`agent-390-dark-mobile-aligned.png`](v2/agent-390-dark-mobile-aligned.png) · [`office-390-dark-mobile-aligned.png`](v2/office-390-dark-mobile-aligned.png) — Mobile parity across both modes (`52 px` unified mobile header, shared `RichContent`, compact `IntegratedComposer` + Gel strip, `≥44 px` touch targets).

## Shared vs Mode-Specific Boundaries

- **Shared (`web-ui/src/shared/`):** `AppShell`, `UnifiedHeader`, `ConnectionSwitcher`, `SidebarFrame` (top chrome, identity card slot, footer with `H-NETWORK` + `⌘K` + Theme), `InspectorPanel` + `HistoryList`, `RichContent` + `ExpandedBlockModal`, `ActivityBottle`, `IntegratedComposer`, `Pill` (`.gel`/`.matte`), `ModalDialog`, `ToastStack`, and `CommandPalette`.
- **Mode-specific:**
  - `h-agent`: Activity Bottle + Usage Bottle Fill + Session Controls in left sidebar, `Quick Controls` header popover, composer `CLI`/`Effort` chips, starter suggestion grid, `History` stage tabs.
  - `h-mesh` Office: Office nav (`Overview`, `Conversations`, `Ticket Board`, `Alerts`), Colleagues roster, capability-gated `Admin` (`Agents & Hire`, `Coops`), `Colleague Actions` header popover, composer `port`/`Tickets` chips, `Agent | History | Tickets` inspector tabs.

## Revision Log

- `v2` (`proposed`): Initial aligned web shell target set (12 PNGs + editable `src/`) accompanying the `develop @ a286568` audit and shared-component implementation plan in [../../docs/design/ALIGNMENT-web.md](../../docs/design/ALIGNMENT-web.md). Pending operator sign-off before any production code changes.
