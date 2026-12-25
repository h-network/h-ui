# h-ui Baseline Design Target Catalogue

Single index of the current PNG target set for every h-ui surface (**Web**, **macOS**, **iPadOS**, **iOS**, and **Telegram**). Every approved PNG and its editable source lives inside `design/` in this repository using **relative paths only** (zero external host URLs, zero gallery-only dependencies). Follow [DESIGN-PROCESS.md](../DESIGN-PROCESS.md) for revisions and [DESIGN-TOKENS.md](../DESIGN-TOKENS.md) for colour, radius, typography, and Hybrid Pill tokens.

## Master Target Index

| Feature | Active Rev | Status | Surfaces Covered | Feature Spec & Sources | Notes |
| --- | --- | --- | --- | --- | --- |
| **Native Shell & Chrome** | `v1` | `approved` | Web (`1440`/`390`), macOS (`1440`), iPad (`1024`), iPhone (`390`) | [design/native-shell/README.md](../../design/native-shell/README.md) · [`v1/src/`](../../design/native-shell/v1/src/) | Translucent sidebar vibrancy, unified toolbar, open assistant prose, blue user bubbles, dark/light/OLED parity. |
| **Hybrid Pill System** | `v1` | `approved` | Family sheet, Web, macOS, Office, iPhone (`dark`/`light`) | [design/pills-hybrid/README.md](../../design/pills-hybrid/README.md) · [`v1/src/`](../../design/pills-hybrid/v1/src/) | `.gel` reserved for focal identity & live motion (`Working · N pills`, mascot, Activity Bottle); `.matte` for dense chips/badges/Usage Bottle Fill; `-8.5°` hero tilt on start page only. |
| **Compact Integrated Composer** | `v2` | `approved` | Web (`1440`/`390`), Office Web (`1440`), macOS (`1440`), iPad (`1024`), iPhone (`390`) | [design/composer/README.md](../../design/composer/README.md) · [`v2/src/`](../../design/composer/v2/src/) | Single `20 px` (`18 px` mobile) container, `92 px` desktop / `78 px` mobile idle, `28 px` Matte chips (`≥44 px` touch hit-area), `36 px`/`32 px` round Send/Stop, flush top Gel strip, zero hint line. **Supersedes** `composer-chips v1`. |
| **History Drawer & Tabs** | `v1` | `approved` | Web (`1440`/`390`), macOS (`1440`), iPad (`1024`), iPhone (`390`) | [design/history/README.md](../../design/history/README.md) | Right-hand inspector on desktop, sheet on mobile, `TODAY`/`YESTERDAY`/`EARLIER` date groups with relative times, open-as-tab & infinite scroll. |
| **Office Core Views** | `v1` | `approved` | Web (`1440`/`390`), macOS (`1440`), iPhone (`390`) | [design/office-views/README.md](../../design/office-views/README.md) · [`v1/src/`](../../design/office-views/v1/src/) | Office Overview, Direct Colleague Chat (API-driven `LEAD` badge), Conversations feed + Delivery Custody, structured Watchdog Alerts. |
| **Office Admin & Coops** | `v1` | `approved` | Web (`1440` Dark/Light) | [design/office-admin/README.md](../../design/office-admin/README.md) | Capability-gated Agents & Hire modal, Retire typed-name confirmation, Coops list + show-once secret dialog, non-admin read-only Settings state. |
| **Office Board Overview (`All` Tab + Summary)** | `v1` | `proposed` | Web (`1440`/`390`), macOS (`1440`), iPad (`1024`), iPhone (`390`) | [design/board-overview/README.md](../../design/board-overview/README.md) · [`v1/src/`](../../design/board-overview/v1/src/) | Merged `All` 4-lane Ticket Board tab with assignee pills/filters/search + Office Overview compact Tickets Summary (`Doing Now`, `Last 5 Done` outcomes). Pending operator sign-off. |
| **Web UI Alignment (`h-agent` ↔ Office Web)** | `v2.1` | `approved` | Web h-agent & Office Web (`1440`/`1024`/`390`, Dark + Light) | [design/web-alignment/README.md](../../design/web-alignment/README.md) · [`v2.1/src/`](../../design/web-alignment/v2.1/src/) · [ALIGNMENT-web.md](ALIGNMENT-web.md) | Unifies both web modes into one persistent `AppShell`, `UnifiedHeader` + Connection Switcher, translucent `SidebarFrame` (standalone `H` mark top-left + `H-NETWORK` footer; no `h-ui` text beside logo), Pill-only mascot + Activity Bottle (Round mascot option removed), `InspectorPanel`, shared `RichContent`, `ModalDialog`, `ToastStack`, and mode-aware `⌘K`. Derived from operator markup (`v2.1`, supersedes `v2`). |
| **Attachments (Web, Office, Native, Telegram)** | `v1` | `proposed` | Web (`1440`/`390`), Office Web (`1440`/`390`), macOS (`1440`), iPad (`1024`), iPhone (`390`), Telegram (`390`) | [design/attachments/README.md](../../design/attachments/README.md) · [`v1/src/`](../../design/attachments/v1/src/) | Active `+` menu (`Photos`/`Files`), drag-and-drop/paste overlay, staged chips inside `IntegratedComposer` (max 4, `10 MiB`, `15 min` expiry), 4 error toasts, `in`/`out` cards + `attachment_error`, History retained (last 4 jobs) vs evicted, Office Conversations file envelopes + Delivery Custody, Telegram message layouts. Pending operator sign-off. |
| **Telegram General Layouts** | — | `partial` | Telegram bot surface | [design/attachments/README.md](../../design/attachments/README.md) (attachments only) | Attachment message layouts exist in `design/attachments/v1/telegram-390-{dark,light}-attachments.png`. General non-attachment inline picker pagination remains text/test-specified only. |

---

## Baseline Target Files (All Committed Locally in `design/`)

All PNGs below were copied from earlier session previews into `design/`, normalized to `1×` logical dimensions, and committed alongside their editable `src/` where available so this repository has zero external gallery dependencies.

### 1. Native Shell (`design/native-shell/v1/` — `approved`)
- [`web-1440-dark-idle.png`](../../design/native-shell/v1/web-1440-dark-idle.png) · [`web-1440-light-idle.png`](../../design/native-shell/v1/web-1440-light-idle.png) · [`web-390-dark-idle.png`](../../design/native-shell/v1/web-390-dark-idle.png)
- [`macos-1440-dark-main.png`](../../design/native-shell/v1/macos-1440-dark-main.png) · [`macos-1440-light-main.png`](../../design/native-shell/v1/macos-1440-light-main.png)
- [`ipad-1024-dark-main.png`](../../design/native-shell/v1/ipad-1024-dark-main.png) · [`iphone-390-dark-chat.png`](../../design/native-shell/v1/iphone-390-dark-chat.png) · [`iphone-390-light-chat.png`](../../design/native-shell/v1/iphone-390-light-chat.png)

### 2. Hybrid Pill System (`design/pills-hybrid/v1/` — `approved`)
- [`family-dark.png`](../../design/pills-hybrid/v1/family-dark.png) · [`family-light.png`](../../design/pills-hybrid/v1/family-light.png)
- [`web-1440-dark.png`](../../design/pills-hybrid/v1/web-1440-dark.png) · [`macos-1440-dark.png`](../../design/pills-hybrid/v1/macos-1440-dark.png) · [`office-1440-dark.png`](../../design/pills-hybrid/v1/office-1440-dark.png) · [`iphone-390-dark.png`](../../design/pills-hybrid/v1/iphone-390-dark.png)

### 3. Compact Integrated Composer (`design/composer/v2/` — `approved`)
- Web: [`web-1440-dark-idle.png`](../../design/composer/v2/web-1440-dark-idle.png) · [`web-1440-dark-working.png`](../../design/composer/v2/web-1440-dark-working.png) · [`web-1440-light-idle.png`](../../design/composer/v2/web-1440-light-idle.png) · [`web-390-dark-idle.png`](../../design/composer/v2/web-390-dark-idle.png) · [`office-1440-dark-working.png`](../../design/composer/v2/office-1440-dark-working.png)
- Native: [`macos-1440-dark-idle.png`](../../design/composer/v2/macos-1440-dark-idle.png) · [`macos-1440-dark-working.png`](../../design/composer/v2/macos-1440-dark-working.png) · [`macos-1440-light-idle.png`](../../design/composer/v2/macos-1440-light-idle.png) · [`ipad-1024-dark-idle.png`](../../design/composer/v2/ipad-1024-dark-idle.png) · [`iphone-390-dark-idle.png`](../../design/composer/v2/iphone-390-dark-idle.png) · [`iphone-390-light-working.png`](../../design/composer/v2/iphone-390-light-working.png)

### 4. History Drawer & Tabs (`design/history/v1/` — `approved`)
- [`web-1440-dark-drawer.png`](../../design/history/v1/web-1440-dark-drawer.png) · [`web-1440-light-drawer.png`](../../design/history/v1/web-1440-light-drawer.png) · [`web-390-dark-drawer.png`](../../design/history/v1/web-390-dark-drawer.png)
- [`macos-1440-dark-history.png`](../../design/history/v1/macos-1440-dark-history.png) · [`ipad-1024-light-history.png`](../../design/history/v1/ipad-1024-light-history.png) · [`iphone-390-dark-sheet.png`](../../design/history/v1/iphone-390-dark-sheet.png)

### 5. Office Core Views (`design/office-views/v1/` — `approved`)
- [`web-1440-dark-overview.png`](../../design/office-views/v1/web-1440-dark-overview.png) · [`web-1440-dark-chat.png`](../../design/office-views/v1/web-1440-dark-chat.png) · [`web-1440-dark-conversations.png`](../../design/office-views/v1/web-1440-dark-conversations.png) · [`web-1440-dark-alerts.png`](../../design/office-views/v1/web-1440-dark-alerts.png)
- [`web-390-dark-office.png`](../../design/office-views/v1/web-390-dark-office.png) · [`web-390-dark-chat.png`](../../design/office-views/v1/web-390-dark-chat.png) · [`macos-1440-dark-home.png`](../../design/office-views/v1/macos-1440-dark-home.png) · [`iphone-390-dark-home.png`](../../design/office-views/v1/iphone-390-dark-home.png)

### 6. Office Admin & Coops (`design/office-admin/v1/` — `approved`)
- [`web-1440-dark-agents.png`](../../design/office-admin/v1/web-1440-dark-agents.png) · [`web-1440-dark-hire-modal.png`](../../design/office-admin/v1/web-1440-dark-hire-modal.png) · [`web-1440-dark-coops-showonce.png`](../../design/office-admin/v1/web-1440-dark-coops-showonce.png) · [`web-1440-light-nonadmin.png`](../../design/office-admin/v1/web-1440-light-nonadmin.png)

### 7. Office Board Overview (`design/board-overview/v1/` — `proposed`)
- Web: [`web-1440-dark-board-all.png`](../../design/board-overview/v1/web-1440-dark-board-all.png) · [`web-1440-light-board-all.png`](../../design/board-overview/v1/web-1440-light-board-all.png) · [`web-1440-dark-overview.png`](../../design/board-overview/v1/web-1440-dark-overview.png) · [`web-390-dark-board-all.png`](../../design/board-overview/v1/web-390-dark-board-all.png) · [`web-390-dark-overview.png`](../../design/board-overview/v1/web-390-dark-overview.png)
- Native: [`macos-1440-dark-board-all.png`](../../design/board-overview/v1/macos-1440-dark-board-all.png) · [`ipad-1024-dark-overview.png`](../../design/board-overview/v1/ipad-1024-dark-overview.png) · [`iphone-390-dark-board-all.png`](../../design/board-overview/v1/iphone-390-dark-board-all.png) · [`iphone-390-light-overview.png`](../../design/board-overview/v1/iphone-390-light-overview.png)

### 8. Web UI Alignment (`design/web-alignment/v2.1/` — `approved`)
- Audit & Plan: [`docs/design/ALIGNMENT-web.md`](ALIGNMENT-web.md)
- Desktop (`1440`): [`agent-1440-dark-aligned-chat.png`](../../design/web-alignment/v2.1/agent-1440-dark-aligned-chat.png) · [`office-1440-dark-aligned-chat.png`](../../design/web-alignment/v2.1/office-1440-dark-aligned-chat.png) · [`agent-1440-light-aligned.png`](../../design/web-alignment/v2.1/agent-1440-light-aligned.png) · [`office-1440-light-aligned.png`](../../design/web-alignment/v2.1/office-1440-light-aligned.png) · [`connection-switch-1440-dark.png`](../../design/web-alignment/v2.1/connection-switch-1440-dark.png) · [`agent-1440-dark-working-gel.png`](../../design/web-alignment/v2.1/agent-1440-dark-working-gel.png) · [`office-1440-dark-working-gel.png`](../../design/web-alignment/v2.1/office-1440-dark-working-gel.png) · [`office-1440-dark-dialogs-toasts.png`](../../design/web-alignment/v2.1/office-1440-dark-dialogs-toasts.png) · [`palette-1440-dark-unified.png`](../../design/web-alignment/v2.1/palette-1440-dark-unified.png)
- Compact & Mobile: [`aligned-1024-dark-compact.png`](../../design/web-alignment/v2.1/aligned-1024-dark-compact.png) · [`agent-390-dark-mobile-aligned.png`](../../design/web-alignment/v2.1/agent-390-dark-mobile-aligned.png) · [`office-390-dark-mobile-aligned.png`](../../design/web-alignment/v2.1/office-390-dark-mobile-aligned.png)
### 9. Attachments (`design/attachments/v1/` — `proposed`)
- Web (h-agent): [`web-1440-dark-composer-menu-staged.png`](../../design/attachments/v1/web-1440-dark-composer-menu-staged.png) · [`web-1440-light-composer-staged.png`](../../design/attachments/v1/web-1440-light-composer-staged.png) · [`web-1440-dark-dropzone-errors.png`](../../design/attachments/v1/web-1440-dark-dropzone-errors.png) · [`web-1440-dark-history-evicted.png`](../../design/attachments/v1/web-1440-dark-history-evicted.png) · [`web-390-dark-staged.png`](../../design/attachments/v1/web-390-dark-staged.png)
- Office Web: [`office-1440-dark-chat-staged.png`](../../design/attachments/v1/office-1440-dark-chat-staged.png) · [`office-1440-light-chat-staged.png`](../../design/attachments/v1/office-1440-light-chat-staged.png) · [`office-1440-dark-conversations-files.png`](../../design/attachments/v1/office-1440-dark-conversations-files.png) · [`office-390-dark-chat-staged.png`](../../design/attachments/v1/office-390-dark-chat-staged.png)
- Native: [`macos-1440-dark-attachments.png`](../../design/attachments/v1/macos-1440-dark-attachments.png) · [`macos-1440-light-attachments.png`](../../design/attachments/v1/macos-1440-light-attachments.png) · [`ipad-1024-dark-attachments.png`](../../design/attachments/v1/ipad-1024-dark-attachments.png) · [`iphone-390-dark-attachments.png`](../../design/attachments/v1/iphone-390-dark-attachments.png) · [`iphone-390-light-attachments.png`](../../design/attachments/v1/iphone-390-light-attachments.png)
- Telegram: [`telegram-390-dark-attachments.png`](../../design/attachments/v1/telegram-390-dark-attachments.png) · [`telegram-390-light-attachments.png`](../../design/attachments/v1/telegram-390-light-attachments.png)

---

## Superseded Target Sets (Do Not Build Against)

| Superseded Set | Replaced By | Reason |
| --- | --- | --- |
| `composer-chips v1` (separate chip row beneath capsule + keyboard hint line) | [`design/composer/v2/`](../../design/composer/v2/) | Replaced by the compact single-container integrated composer (`92 px` desktop / `78 px` mobile). |
| Early navy/charcoal three-pane web mockups & round pebble default mascot | [`design/native-shell/v1/`](../../design/native-shell/v1/) + [`design/pills-hybrid/v1/`](../../design/pills-hybrid/v1/) | Replaced by native-idiom shell and Hybrid Liquid Gel / Matte pill mascot. |
| Per-agent-only Ticket Board without `All` overview | [`design/board-overview/v1/`](../../design/board-overview/v1/) | Replaced once `board-overview/v1` receives operator approval. |

---

## Open Questions for Operator Decision

1. **Repository home for `design/`:** Keep `design/` inside `h-ui` tagged with `design-YYYY-MM-DD` (consumed by the native app repo via submodule/subtree) or create a dedicated standalone `h-design` repo from day one so both repos move independently off current hosting?
2. **`board-overview/v1` sign-off:** Promote `design/board-overview/v1/` from `proposed` to `approved`, or send annotated markup for `v2`?
3. **Telegram draw models:** Keep Telegram as a text/inline-keyboard spec, or add a lightweight `design/telegram/v1/` PNG set for activity/answer/picker layouts?
4. **Source backfill:** `history/v1` and `office-admin/v1` PNGs were captured directly from the live web app (their editable sources are the live UI components in `web-ui/src/`). Should we also backfill standalone static `src/` HTML files for those two, or leave them captured-from-app until a `v2` revision is needed?
