# Web UI for one h-agent session

Design for review against h-ui develop `3eeabb7`. The first build is embedded only.

## 1. Launch and ownership

## 2. Connections and security boundaries

## 3. Browser authentication and request policy

## 4. Gateway actions

## 5. Streaming, recovery and delivery

## 6. Screens and interaction

The Web UI is a zero-build, static HTML/CSS/vanilla-JS surface served by the single stdlib gateway listener. It runs under a strict Content Security Policy (`default-src 'self'; script-src 'self'; style-src 'self'`, no inline scripts or styles, no external CDNs) and renders all untrusted text via DOM `textContent` — never `innerHTML` or raw HTML passthrough. It mirrors the single-agent, single-session scope and error/uncertain guarantees of `h_ui.surfaces.telegram`: **usage on the Web UI; session and host management on the CLI**.

### 6.1 Layout and header controls

- **Single focused workspace:** One full-height chat column with a compact sticky header, scrollable turn timeline, and bottom composer. There is **no session sidebar** and no New / Rename / Fork / Delete session controls.
- **Connection badge (future-ready boundary):** Driven by the gateway's connection list (`{id, kind, label, ...}`). In embedded mode (`len == 1`), the header shows a read-only badge (`h-agent · <startup_session>`) with no switcher chrome. When the future standalone profile returns `len > 1`, the same slot becomes a connection switcher without restructuring the workspace.
- **Capability-driven header controls** (driven by `ChatSnapshot.effective_actions`; hidden when unsupported; disabled while a turn is active, except Activity):
  - **CLI selector:** Lists only `installed && available` providers with the active CLI marked. Unavailable providers appear read-only with their safe reason (`not installed`, `disabled`, `no account`, etc.). Switching CLI keeps `startup_session` and all history/recall overrides, clears CLI-specific `model` and `effort`, and appends an inline notice (*"Switched CLI to `<cli>` — session `<session>` kept; recalled text can reach this provider"*).
  - **Model control:** When `provider.model_fixed` is set, displays a read-only pill (`Model: <fixed>`) with no picker or input. When editable with a finite `model_allowed` list, renders a selector (`Service default` + allowed models). When `model_allowed` is `null` (unrestricted), renders `Service default`, `model_preferences` suggestions, and a bounded text input for custom model names. Hidden when neither editable nor fixed.
  - **Effort selector:** Hidden when `provider.efforts` is empty. Offers `Service default` (omit), `CLI default` (`""` when advertised), and each advertised level.
  - **Memory & Recall control:** Hidden when `history_limits.turns_max == 0`. Dropdown offering `Service default (<default> turns)`, `Off (0 — still saves)`, and capability-bounded presets (`1, 3, 5, 10, 20, 40, 64` capped at `turns_max`), paired with a quick **Recall** toggle (`0` vs `None` / service default; turning Recall back on restores service default rather than a prior number).
  - **Activity toggle (`On` / `Off`):** Persisted locally via `SetActivity` and toggleable even during an active turn (controls local Activity card visibility without interrupting the run).
  - **Utility drawers:** Compact header buttons for **Usage**, **Settings** (read-only), **History** (optional, read-only), and **Help**, each opening a slide-over drawer/modal so the chat remains unobstructed.

### 6.2 Chat, streaming and formatted code blocks

The browser consumes only the gateway's semantic turn events (`TurnStarted`, `TurnAccepted`, `TurnBusy`, `TurnRejected`, `TurnStopping`, `TurnProgress`, `TurnTextDelta`, `TurnTextReplace`, `TurnTerminal`, `StateChanged`) keyed by opaque local `turn_id` — never raw backend SSE frames or backend `run_id`s.

- **Prompt submission & receipt:** The composer generates an opaque per-submit `dedup_key` and disables repeat submission of the same draft so double-clicks or key bounce cannot launch duplicate runs. On `TurnStarted`, an assistant card appears immediately with `"<provider> · thinking…"` and active **Stop**. On `TurnAccepted`, the user's prompt bubble receives a single subtle receipt indicator (`👀` / `Accepted`). Rejected, busy, or pre-dispatch-cancelled prompts never show the receipt.
- **Streaming & segment replacement:** `TurnTextDelta` appends to the active `segment_id`; `TurnTextReplace` replaces the buffer for that `segment_id` cleanly (never concatenating reconciled text). DOM updates coalesce via `requestAnimationFrame` to prevent jitter on rapid token bursts. Auto-scroll pins to the bottom while the user is at the bottom and pauses if the user scrolls up, showing a `"Jump to latest"` pill.
- **Formatted code blocks (safe text-only DOM builder):** A small vanilla-JS renderer parses a strict Markdown subset (fenced ` ```lang ` code blocks, inline `` `code` ``, bold/italic, lists, and blockquotes) into DOM nodes using `textContent` exclusively — zero raw HTML, zero `innerHTML`. Each fenced block renders in `<pre><code>` with a language badge and a one-click **Copy** button (gracefully omitted if clipboard access is unavailable). Unclosed fences in flight render cleanly as an open code block and re-render deterministically on `TurnTerminal`. Any linkified URLs allow only `http://` and `https://` with `target="_blank" rel="noopener noreferrer"`.

### 6.3 Rolling Activity with expandable steps

- Rendered as a collapsible `<details>` card at the top of the assistant turn (separate from the answer body) when `activity_enabled` is `On` and `TurnProgress` events arrive.
- **Names and states only:** Each step displays only its tool/phase name and state (`✓ Input received`, `⏳ Read`, `✓ Bash`, `⏳ Writing reply…`), matching parallel tool calls by `call_id`. Tool arguments, shell commands, tool outputs, and `TurnProgress.outcome` are never shown.
- **Expandable disclosure:** Stays expanded during active tool execution (rolling 12-step window with an `"… +N earlier steps"` counter if a turn exceeds 12 steps) and collapses automatically on `TurnTerminal` into a compact summary header (`Activity (claude) · completed · 4 steps ▸`) that the user can expand or collapse on demand.
- When **Activity** is `Off`, no Activity card is created; the thinking state transitions directly into the streamed answer (the `👀` admission receipt still appears on `TurnAccepted`).

### 6.4 Stop and cancellation

- While a turn is active, the composer's primary button switches from **Send** to a danger-styled **Stop** button (also duplicated on the active assistant card for pointer convenience).
- Clicking **Stop** immediately transitions the control to disabled `"Stopping…"` (idempotent on double-clicks) and dispatches the gateway cancel action for the active `turn_id` without blocking UI interaction.
- **Pre-dispatch stop** (before `TurnAccepted`): terminates as `cancelled` with `"⏹ Stopped."` and no `👀` receipt.
- **In-flight stop** (after `TurnAccepted`): preserves any partial streamed text followed by `"⏹ Stopped."`. If cancellation races completion (`409 finished`), the final completed answer is rendered instead.

### 6.5 Usage, read-only Settings and optional History

- **Usage drawer:** Calls the gateway usage action (`GetUsage`). Displays the **last run** (provider, optional model, duration, `history_turns_included` + `truncated` badge when set, raw numeric `counters` verbatim, and an explicit `(partial)` warning badge if `usage_is_incomplete` is true — never fabricated USD costs) and **session totals since web start** grouped by provider. Shows `"No usage recorded since this client started."` before any completed run.
- **Read-only Settings drawer:** Renders `ChatSnapshot` state without any write controls: `startup_session`, active CLI, current Model/Effort/Memory/Activity overrides, advertised `history_limits` (turns, budget bytes, age default/max), `capabilities.settings` host flags (`skip_permissions`, `mcp_injection`, `capture`, `idle_compaction`, `claude_tools`, `local_endpoint`, `startup_profile`, `management_groups`), and discovered read-only `profiles` and `accounts` when advertised. Footer notes: *"Read-only. Manage sessions, accounts, profiles, and host settings on the CLI."*
- **Optional History drawer (read-only):** Reads saved exchanges for `startup_session` using `limit=5` and an opaque `before` cursor. Each entry renders prompt, response (via the same safe code-block renderer), and timestamp. When `has_more` is `true`, a **`Load older`** button requests the next page with `next_cursor`. Empty/404 history shows `"No saved exchanges yet in <session>."`; an expired cursor shows a safe notice and offers a clean reload from page 1.

### 6.6 Error, busy, uncertain and lifecycle states

- **Own active turn busy (`TurnBusy`, local):** Inline notice `"Still working. Use Stop before starting another run."` Keeps **Stop** active, adds no `👀` receipt, and retains the user's draft text in the composer.
- **External busy (`TurnBusy` from backend `409 busy` when the Web UI has no active turn):** Distinct inline notice `"The agent is busy with a run started from another client. Wait for it to finish, or stop it in the client that started it."` Clears the thinking state and **Stop** button, adds no `👀` receipt, never auto-retries, and does not suggest stopping locally.
- **Uncertain with known turn (`TurnTerminal` `outcome="uncertain"`, `can_check_status=true`, e.g. `404` or lost stream after `202`):** Displays `"Run outcome unknown. Check history or workspace before repeating the request."` with a **single-use `Check status` button** bound to that opaque `turn_id`. Clicking disables the button and renders the `StatusCheckResult` (still running, recovered answer, cancelled, failed, or still uncertain) as a status update — never creating a second terminal turn.
- **Uncertain admission (`503` startup timeout or lost `POST` before `202`, `can_check_status=false`):** Displays the same `"Run outcome unknown…"` notice with **no `👀` receipt, no `Check status` button, no auto-retry, and no one-tap Retry button** — the user must re-send deliberately after checking history or workspace.
- **`storage_failed`:** Shows safe failure + `"Could not save this exchange."` persistence warning; displays `final_text` only when explicitly present on the terminal event, never inventing text or promoting unconfirmed draft text.
- **Rejections (`401` / `403` / `413` / validation `TurnRejected`):** Safe fixed-text inline error banner (auth failure, capability disabled, prompt/body limit exceeded, invalid selector value); no `👀`, no token or raw backend details.
- **Startup recovery (`controller.recovery`):** If the gateway reports an interrupted pending turn at page load, renders a top banner with a single-use **`Check status`** button when `can_check_status` is true, or an `"outcome unknown before restart — check History or workspace"` notice otherwise.
- **Launch, session expiry & offline states:**
  - *Launch:* Shows a brief `"Connecting…"` screen while exchanging the one-time launch token for the session cookie, and immediately strips the token from the address bar via `history.replaceState` so it never remains in browser history.
  - *Session expired (`401` from gateway):* Closes the SSE stream, disables mutating actions, keeps existing chat content readable/copyable, and shows a persistent banner: *"Session expired. Re-open the Web UI from `h-agent` for a fresh launch link."*
  - *Offline / SSE disconnected:* Displays a non-blocking `"Reconnecting…"` pill in the header, disables **Send** (never silently buffering or replaying prompts across disconnects), and re-fetches `ChatSnapshot` upon reconnection to resync active state.

### 6.7 Keyboard, mobile and accessibility

- **Keyboard behavior:** On desktop (`pointer: fine`), `Enter` submits and `Shift+Enter` inserts a newline; on touch devices, `Enter` inserts a newline and the explicit **Send** button submits. `Esc` closes any open drawer/modal first, or invokes **Stop** when no drawer is open and a turn is active. Standard `Tab` / `Shift+Tab` navigation works across header controls, Activity `<details>`, code **Copy** buttons, and drawers, with focus trapped inside open modals and restored to the trigger on close.
- **Mobile & narrow viewports (`< 768px`):** Header controls collapse into a single compact row (`<CLI> · <session>`, a `Controls` sheet for CLI/Model/Effort/Memory/Activity, and an overflow button for Usage/Settings/History), preserving vertical space for streaming output. Uses `100dvh` and `env(safe-area-inset-bottom)` so virtual keyboards never cover the composer or **Stop** button.
- **Accessibility & theming:** Semantic HTML landmarks (`<header>`, `<main>`, `<footer>`, `<details>`), `aria-live="polite"` on turn status and error banners (announcing state transitions rather than every streamed token), `aria-label` on icon-only controls, automatic light/dark palette via `prefers-color-scheme`, and animations disabled under `prefers-reduced-motion`.

## 7. Offline verification

## 8. Request to h-agent-dev
