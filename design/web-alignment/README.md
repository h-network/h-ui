# Web UI Alignment (`web-alignment`) — `h-agent` Web ↔ `h-mesh` Office Web

- **Status:** `approved` (operator-approved aligned target set; `v2.1` active)
- **Active revision:** `v2.1` (supersedes `v2`; **derived from operator markup: remove `h-ui` next to the logo; remove round mascot option**)
- **Audit & Shared-Component Plan:** [../../docs/design/ALIGNMENT-web.md](../../docs/design/ALIGNMENT-web.md)
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md) · **Process:** [../../docs/DESIGN-PROCESS.md](../../docs/DESIGN-PROCESS.md)
- **Editable source:** [`v2.1/src/`](v2.1/src/) (previous revision preserved at [`v2/`](v2/))

## Brand Lockup Rule (`v2.1`)

- **Never place `"h-ui"` text next to the `H-NETWORK` pill wordmark or compact `H` mark** (start/empty page hero, sidebar top chrome, office header/sidebar, mobile header, loading/expired screens, sheets, and dialog headers).
- Keep the `H-NETWORK` wordmark and `H` mark unchanged with their fixed brand tokens (`--hnet-logo-ink`, `--hnet-dock-border`).
- Keep the small mode pill (`Agent` / `Office`) **only as a pill** where the UI needs to communicate mode, never as product text beside the logo.
- **Document title:** Use `H-Network` (`Working · N pills — H-Network` while active in agent mode; `(N) <office> — H-Network` or `<office> — H-Network` in office mode), dropping `· h-ui`.
- **Single Mascot Rule (`v2.1`):** The two-tone **Pill** (5 states, 4 CLI colours, faces, `-8.5°` start-page hero tilt, and Activity Bottle) is the sole product mascot. No `Mascot: Pill | Round` switcher, no Round mascot SVG/CSS, and no Round-mode Activity Ledger / tool-card alternate path appear anywhere in Session Controls, Quick Controls, mobile sheets, or `⌘K`.

## Target PNGs (`v2.1/` — Active Approved Targets)

### Aligned Desktop Shells (`1440×900`, Dark + Light)
- [`agent-1440-dark-aligned-chat.png`](v2.1/agent-1440-dark-aligned-chat.png) — `h-agent` mode: standalone `H` mark top-left, `H-NETWORK` footer wordmark, shared `UnifiedHeader` + Connection Switcher, `RichContent`, `IntegratedComposer`, `InspectorPanel`.
- [`office-1440-dark-aligned-chat.png`](v2.1/office-1440-dark-aligned-chat.png) — `h-mesh` office mode: identical `AppShell`, standalone `H` mark top-left + `Office` mode pill inside Connection card/switcher, `H-NETWORK` footer wordmark, shared `RichContent` + Gel `ActivityBottle`.
- [`agent-1440-light-aligned.png`](v2.1/agent-1440-light-aligned.png) — Light theme parity for `h-agent` landing state with clean standalone `H-NETWORK` pill wordmark (no `· h-ui`) and `-8.5°` tilted hero pill.
- [`office-1440-light-aligned.png`](v2.1/office-1440-light-aligned.png) — Light theme parity for Office colleague chat (`alice Lead`) with shared date-grouped searchable `HistoryList`.

### Connection Switching, Working Gel, Dialogs/Toasts & Palette
- [`connection-switch-1440-dark.png`](v2.1/connection-switch-1440-dark.png) — Header Connection Switcher (`Agent` / `Office` mode pills; zero `h-ui` text next to logo).
- [`agent-1440-dark-working-gel.png`](v2.1/agent-1440-dark-working-gel.png) — `h-agent` working state with Liquid Gel `Working · 3 pills` header chip, flush top Gel composer strip, `Stop`, and `ToastStack`.
- [`office-1440-dark-working-gel.png`](v2.1/office-1440-dark-working-gel.png) — Office working state with identical Gel grammar + `Colleague Actions` popover.
- [`office-1440-dark-dialogs-toasts.png`](v2.1/office-1440-dark-dialogs-toasts.png) — Shared `ModalDialog`, persistent top `Banner` (uncertain/error only), and ephemeral `ToastStack`.
- [`palette-1440-dark-unified.png`](v2.1/palette-1440-dark-unified.png) — Unified `⌘K` `CommandPalette` with mode-aware placeholder and top `"Connections"` group.

### Compact Desktop (`1024×768`) & Mobile (`390×844`)
- [`aligned-1024-dark-compact.png`](v2.1/aligned-1024-dark-compact.png) — `1024×768` compact layout (`232 px` translucent sidebar with standalone `H` mark, auto-collapsed inspector, unified `52 px` toolbar).
- [`agent-390-dark-mobile-aligned.png`](v2.1/agent-390-dark-mobile-aligned.png) · [`office-390-dark-mobile-aligned.png`](v2.1/office-390-dark-mobile-aligned.png) — Mobile parity across both modes without `h-ui` lockup text.

## Code Fold-In Checklist (Queued for Alignment Phase 2)

To avoid stacking branches ahead of Phase 1 merge, these exact `v2.1` changes (**ticket `9667a5cb` + ticket `54bf043f`**) fold directly into **Phase 2 (`h-ui-design/web-align-p2`)** once Phase 1 lands on `develop`:

### A. Remove `"h-ui"` beside H-NETWORK / H logo (`9667a5cb`)
- `web-ui/src/App.tsx`: Empty/start-page lockup (drop `·` and `<span class="empty-brand-prod">h-ui</span>`, `aria-label="H-Network"`); `document.title` → `"H-Network"` / `"${workingChipLabel()} — H-Network"`.
- `web-ui/src/components/ContextPanel.tsx`: Sidebar top brand (keep `<HNetworkDockGlyph />`, drop `<span class="sidebar-app-name">h-ui</span>`).
- `web-ui/src/office/OfficeApp.tsx`: Sidebar top brand (keep `<HNetworkPillLogo />` + `office` mode pill, drop `·` and `<span class="off-brand-prod">h-ui</span>`); expired/loading screens (keep `<HNetworkPillLogo />` + small `office` pill, drop `h-ui office`); `document.title` → `"H-Network"` / `"${prefix}${s.office} — H-Network"`.
- `web-ui/index.html`: `<title>H-Network</title>` (verified: zero tests in `tests/` assert `"h-ui"` in `<title>`).

### B. Remove Round mascot option (`54bf043f`)
- `web-ui/src/lib/types.ts`: Remove `MascotStyle` union (`"pill" | "round"`).
- `web-ui/src/lib/activity.ts`: Simplify `formatStepCount(count)` to always format `pill` / `pills`.
- `web-ui/src/components/AgentAvatar.tsx`: Delete `RoundMascotSvg`, `style` prop, and round fallback; keep Pill mascot (all 5 states, 4 CLI variants, faces, `heroTilt`) and `SplitPillMascot`.
- `web-ui/src/components/ActivityTimeline.tsx`: Remove `mascotStyle` prop and round tool-card path; keep Pill Activity Bottle / falling-settled-failed step list as the sole activity presentation.
- `web-ui/src/components/ContextPanel.tsx`: Remove `mascotStyle` / `onMascotChange` props, remove `Mascot: Pill | Round` segmented control from Session Controls (sidebar & mobile sheet), remove Round Activity Ledger & Round Usage fallbacks, and drop `"mascot"` from the `⌘K` Help text.
- `web-ui/src/App.tsx`: Remove `mascotStyle` signal, `data-mascot`, Quick Controls `Mascot: Pill | Round` segmented control, and both `Mascot` entries in `CommandPalette`; keep Pill + `SplitPillMascot` + Activity Bottle only.
- `web-ui/src/office/*.tsx`: Drop redundant `style="pill"` prop on `<AgentAvatar>`.
- `web-ui/src/styles/workspace.css`: Remove `.mascot-style-round*`, `.is-style-round`, and swappable/round-mode comments; preserve Pill styles, `-8.5°` hero tilt, and Activity Bottle styles.
- `docs/WEB.md` & `tests/test_web_ui_assets.py`: Confirm zero `'round'` mascot literals or `'swappable mascot'` wording; rebuild committed static bundle + before/after screenshots.

## Native App & Telegram Audit (For App Repo Later)

Checked all native specs under `design/` and `docs/` plus `h_ui/surfaces/telegram/` & `h_ui/surfaces/telegram_office/`:
- **Telegram (`h_ui/surfaces/telegram/`, `h_ui/surfaces/telegram_office/`):** Zero Round mascot or mascot-choice options exist (no Telegram code changes needed).
- **Native app mockups & specs (`design/native-shell/`, `design/pills-hybrid/`, `design/composer/`, `design/board-overview/`):** Zero `Mascot: Pill | Round` controls or Round mascot variants exist — all native specs already use the two-tone Pill as the sole mascot.
- **Native brand lockups (`"h-ui"` beside logo):**

| File | Current Text | Action for Native Repo / Future Revision |
| --- | --- | --- |
| `design/native-shell/v1/src/ipad.html` (line 43) | `<span class="ipad-nav-title">h-ui</span>` in iPad sidebar nav header | Remove `"h-ui"` text; show standalone `H` / `H-NETWORK` mark or active connection name. |
| `design/native-shell/v1/src/mac.html` (line 51) & `design/pills-hybrid/v1/src/mac.html` (line 28) / `office.html` (line 41) | macOS system menu bar app name `h-ui` | System menu bar title (not adjacent to `H-NETWORK` logo); change only if the macOS app bundle `CFBundleDisplayName` changes. Sidebar footer `H-NETWORK` watermark already has no `"h-ui"` text. |
| `design/board-overview/v1/src/index.html` & `design/composer/v2/src/index.html` | Standalone `H-NETWORK` | Already clean (no `"h-ui"` text next to logo). |
| `design/office-views/v1/src/desktop.html` (line 64) & `coexistence.html` (line 17) | `H-NETWORK · h-ui` / `h-ui web` | Superseded by `design/web-alignment/v2.1/`. |
| `design/attachments/v1/src/index.html` (on `attachments-mockups` branch) | `<span class="brand-tag">h-ui</span>` next to `H-NETWORK` | Remove `"h-ui"` tag (or keep only mode pill `agent`/`office`) when reconciling `attachments v2`. |
| `docs/DESIGN-TOKENS.md` | `--hnet-logo-muted` role mentioned `(· h-ui)` | Updated in this revision to forbid `"h-ui"` beside the logo. |

## Revision Log

- `v2.1` (`approved`): **Derived from operator markup: remove `h-ui` next to the logo; remove round mascot option.** Removed all `"h-ui"` lockup text beside the `H-NETWORK` / `H` mark across all 12 target PNGs and `v2.1/src/`, confirmed Pill + Activity Bottle as the sole mascot/activity presentation (zero `Mascot: Pill | Round` controls), standardized document title to `H-Network`, and documented the Phase 2 web code fold-in checklist + native/Telegram audit.
- `v2` (`superseded by v2.1`): Initial aligned web shell target set (12 PNGs + `v2/src/`).
