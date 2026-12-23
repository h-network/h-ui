# Headless / tmux Port Swap (`swap`)

- **Status:** `proposed` (awaiting operator approval; no production code written yet)
- **Active revision:** `v1`
- **Contract reference:** `h-mesh` `develop` `d63b049` (`POST /agents/{agent}/port`, grant `agents_switch_port`, `GET /agents` + SSE `presence` `switching` object, `GET /deliveries/{stream_id}`)
- **Tokens:** [../../docs/DESIGN-TOKENS.md](../../docs/DESIGN-TOKENS.md)
- **Process:** [../../docs/DESIGN-PROCESS.md](../../docs/DESIGN-PROCESS.md)
- **Editable source:** [`v1/src/`](v1/src/)

## Target PNGs (`v1/`)

### Office Web
- [`web-1440-dark-roster-confirm-headless.png`](v1/web-1440-dark-roster-confirm-headless.png) — Roster row overflow menu (`Switch to headless…` visible only with `agents_switch_port` on `tmux`/`headless` colleagues; absent on `openshell`, `api`, `host`) + Confirm Dialog (`pane LEAD`, `tmux → headless`: what changes, `waits up to 60 s for the running turn`, office lead warning, live pane warning, optional `Model` / `Effort` pickers for headless target only).
- [`web-1440-light-confirm-tmux.png`](v1/web-1440-light-confirm-tmux.png) — Light theme parity for `coder` (`headless → tmux`) showing 60 s drain notice, agent detail `Switch to tmux` control, and **omitted** model/effort pickers.
- [`web-1440-dark-inflight-locked.png`](v1/web-1440-dark-inflight-locked.png) — In-flight state (`switching: {from, to, since, stream_id}`): animated Liquid Gel pill `Switching tmux → headless · 18s` on both the roster row and agent header, with `Send`, `Pause`, and `Retire` locked and flush top Gel progress strip on `IntegratedComposer`.
- [`web-1440-dark-outcomes-toasts.png`](v1/web-1440-dark-outcomes-toasts.png) — Success state (port pill flipped `tmux → headless` with `LEAD` preserved + `200` toast), aborted recovery cards for all three terminal failure reasons (`drain_timeout`, `invalid_state`, `host_error`, still on original port + `Retry`), and `409 swap_in_progress` conflict toast/card.
- [`web-1440-dark-nogrant-readonly.png`](v1/web-1440-dark-nogrant-readonly.png) — Paired-device / missing `agents_switch_port` grant: switch action absent from roster overflow menu and agent detail header, plus calm read-only `Port & Access` card in the inspector.
- [`web-390-dark-inflight-and-sheet.png`](v1/web-390-dark-inflight-and-sheet.png) — Mobile Office Web (`390×844`) in-flight header pill, locked `IntegratedComposer`, and compact transition/lock status card.

### Native (macOS, iPadOS, iOS)
- [`macos-1440-dark-confirm-headless.png`](v1/macos-1440-dark-confirm-headless.png) — macOS unified-toolbar window, translucent sidebar (`openshell`/`api`/`host` ineligible), and native `tmux → headless` confirmation sheet with lead/pane warnings and optional headless model/effort pickers.
- [`macos-1440-light-inflight.png`](v1/macos-1440-light-inflight.png) — macOS Light theme in-flight switching pill on roster row & toolbar header with locked `Send`, `Pause`, and `Retire`.
- [`ipad-1024-dark-outcomes.png`](v1/ipad-1024-dark-outcomes.png) — iPadOS (`1024×768`) split view with flipped `headless` pill, aborted recovery cards (`drain_timeout`, `invalid_state`, `host_error` + `Retry`), `409 swap_in_progress`, and `Delivery & Failure States` inspector.
- [`iphone-390-dark-confirm.png`](v1/iphone-390-dark-confirm.png) — iPhone (`390×844` OLED Dark) native bottom confirmation sheet with warnings, optional headless pickers, and `≥44 pt` controls.
- [`iphone-390-light-inflight.png`](v1/iphone-390-light-inflight.png) — iPhone (`390×844` Light) in-flight `tmux → headless · 18s` header pill, locked `IntegratedComposer`, and locked controls summary.

### Telegram Admin
- [`telegram-390-dark-confirm-inflight.png`](v1/telegram-390-dark-confirm-inflight.png) · [`telegram-390-light-confirm-inflight.png`](v1/telegram-390-light-confirm-inflight.png) — `/port pane` confirmation message (what changes, 60 s drain, office lead warning, live pane warning) + inline keyboard (`Model` / `Effort` pickers for headless target only, `✓ Confirm tmux → headless`, `Cancel`) + in-flight status message (`18s`, `Send`/`Pause`/`Retire` locked) + success flip message (`LEAD preserved`).
- [`telegram-390-dark-errors-nogrant.png`](v1/telegram-390-dark-errors-nogrant.png) — Aborted swap message (`drain_timeout`, plus `invalid_state` / `host_error` handling, still on original port) + inline `↻ Retry tmux → headless` button, `409 swap_in_progress` message, and `/port sandbox` ineligible / missing `agents_switch_port` grant omission.

## Component Mapping & Contract Rules

| State / Control | Behavior & Contract Alignment | Surfaces |
| --- | --- | --- |
| **Grant & Eligibility Gate** | Action (`Switch to headless` / `Switch to tmux`) is rendered **only** when the caller holds operator grant `agents_switch_port` **and** the target is a `tmux` or `headless` colleague. **Never** shown for `openshell`, `api`, `host`, or paired-device / non-operator tokens. | Office Web roster overflow + agent header · macOS/iPadOS/iOS · Telegram admin inline menus |
| **Confirm Dialog / Sheet** | Shows target port transition (`tmux → headless` or `headless → tmux`), what changes, `"Waits up to 60 s for the running turn to finish"`, amber **office lead warning** (`"This is the office lead — stays lead after swap"`) when `lead: true`, amber **live pane warning** (`"tmux → headless drops unsent keystrokes and pending permission prompts in the live pane"`) only when leaving `tmux`, and optional `Model` / `Effort` pickers **only when targeting `headless`** (omitted for `headless → tmux`). | Web modal · macOS sheet · iPhone bottom sheet · Telegram confirmation bubble + inline keyboard |
| **In-Flight Transition (`202` + SSE `presence`)** | Driven by `POST /agents/{agent}/port` (`202 {agent, from_port_type, port_type, stream_id}`) and live `switching: {from, to, since, stream_id}` frames. Displays Liquid Gel pill `Switching <from> → <to> · <elapsed>s` on both the roster row and agent detail header; locks `Send` (composer input + top Gel progress strip), `Pause`, and `Retire` until terminal presence/delivery resolves. | All surfaces |
| **Success** | Port Matte pill flips to the new type (`tmux` ↔ `headless`), `LEAD` badge stays intact, controls unlock, and a success toast confirms completion. | All surfaces |
| **Aborted (`GET /deliveries/{stream_id}`)** | Handles all three terminal failure reasons — `drain_timeout` (turn did not finish within ~60 s), `invalid_state` (colleague state changed before swap), and `host_error` (host failed to launch replacement port) — confirming the colleague is **still on its original port** and offering a single-click `Retry` action. | Web / iPad / iPhone banners · Telegram error bubble + inline `Retry` |
| **Conflict (`409 swap_in_progress`)** | Non-destructive warning toast / bubble telling the operator another port swap is already running for that colleague; does not replay automatically. | All surfaces |
| **Accessibility & Touch Targets** | All confirmation buttons, selects, inline keyboard rows, and Retry actions use `≥44 × 44 px/pt` hit-areas on touch viewports; live `switching` elapsed updates and terminal outcome toasts announce via `aria-live="polite"` (or `assertive` on abort); `Escape` closes the confirm dialog and returns focus to the trigger. | Web & Native |

## Revision Log

- `v1` (`proposed`): Initial cross-platform draw models (14 PNGs + editable `src/`) for `headless ↔ tmux` port swap across Office Web, macOS, iPadOS, iPhone, and Telegram Admin (Dark and Light). Pending operator review and sign-off.
