# Telegram Surface Notes & Critical Review of `docs/CONTRACT.md` (v0)

**Status:** Review notes for `h-ui-dev` and `h-ui-core` (no code yet)  
**Author:** `h-ui-telegram`  
**Date:** 2026-12-19  
**Reviewed Against:**
- `docs/CONTRACT.md` (DRAFT v0, `h-ui-dev/contract-draft` @ `096ec44`)
- `docs/telegram-feature-inventory.md` (`h-ui-telegram/feature-inventory` @ `986b3ea`)
- `docs/backend-differences.md` (`h-ui-core/backend-differences` @ `24b02c9`)

---

## 1. Proposed Surface ↔ Core Interface (`Intent` & `UiEvent`)

`docs/CONTRACT.md` v0 defines the **Core ↔ Adapter** boundary (`BackendAdapter`, `TurnEvent`), but leaves the **Surface ↔ Core** boundary (`Intent`, `UiEvent`) unnamed. Below is the minimal, language-neutral set of intents, snapshots, and UI events the Telegram surface needs so Telegram never touches wire IDs, cursors, tokens, or adapter internals.

### 1.1 Read Models Returned by Core (`ChatSnapshot`)

Telegram renders `/status`, `/settings`, the persistent `ReplyKeyboardMarkup`, and inline pickers from a Core-owned snapshot (never from raw adapter payloads):

- `BackendSummary`: `{ kind: agent|mesh, auth_ok, permissions_policy?: str, office_grants: Set[OfficeAction] }`
- `TargetSummary`: `{ id, label, port_type: headless|openshell|tmux|cli, presence: working|idle|offline|unknown, cli?, delivery_unverified: bool, caps: Caps, grants: Set[TargetAction] }`
- `ChatSnapshot`:
  - `chat_id`
  - `backend: BackendSummary`
  - `targets: [TargetSummary]` (all selectable CLIs on `h-agent`, or all colleague agents on `h-mesh`, excluding `api`/`host`)
  - `selected_target_id: str | None` (plus `default_target_id: str | None` for non-default target notice on `tmux`)
  - `active_session: { id, label } | None` (`None` = `"No active chat"` after delete on `h-agent`)
  - `tuning: { model?, effort?, profile?, history_turns? }` (effective display values + fixed/default markers)
  - `preferences: { activity: bool }` *(post-PoC: `voice: bool`)*
  - `active_turn: { turn_id, target_id, state } | None`

### 1.2 Intents (`Telegram Surface -> Core`)

Every mutating intent accepts an optional `dedup_key` (Telegram's `update_id`) so Core can checkpoint atomically before invoking the adapter.

| Category | Intent | Parameters | Return / Emitted Effect |
|---|---|---|---|
| **Startup & Lifecycle** | `GetChatSnapshot` | `(chat_id)` | Returns `ChatSnapshot` |
| | `Shutdown` | `(timeout_s)` | Cancels active turns, stops background feed readers (`AlertPusher` / `ReplyPusher`), drains cleanly |
| **Turns & Cancel** | `SubmitPrompt` | `(chat_id, text, prompt_ref, dedup_key, target_override?)` | Validates dedup & busy state synchronously, snapshots target (CAS), emits `TurnStarted` immediately, runs submit/stream off caller thread |
| | `CancelTurn` | `(chat_id, turn_id?)` | Non-blocking; records pending stop if still `submitting`, emits `TurnStopping`, invokes `adapter.cancel()` / stream abort off-thread |
| | `CheckTurnStatus` | `(chat_id, turn_id)` | Manual recovery lookup for `uncertain` / `reply_unavailable` turns without exposing wire IDs |
| **Targets & Tuning** | `ListTargets` | `(chat_id)` | Fresh roster + presence (`TargetSummary[]`) |
| | `SelectTarget` | `(chat_id, target_id, dedup_key)` | Switches CLI (preserving conversation, clearing CLI tuning on `h-agent`) or active agent (with CAS on `h-mesh`); emits `ChatStateChanged` |
| | `SetTuning` | `(chat_id, field: model\|effort\|profile\|history_turns, value: str\|int\|None)` | Validates against `Caps` & `Grants`, persists, emits `ChatStateChanged` |
| | `ToggleRecall` | `(chat_id, dedup_key)` | Legacy `h-agent` `/recall` shortcut: positive/default -> `0`, `0` -> `None` (inherited default) |
| | `SetPreference` | `(chat_id, key: activity, value: bool \| toggle, dedup_key)` | Persists per-chat preference (`activity`), emits `ChatStateChanged` |
| **Sessions (`h-agent` + `h-mesh`)** | `ListSessions` | `(chat_id)` | Private chat-owned sessions only (`[{id, label, active}]`); never scope-wide |
| | `NewSession` | `(chat_id)` | `h-agent`: creates new monotonic `Chat N` session; `h-mesh`: rotates `(chat, target)` thread generation + best-effort deletes prior `ChatMemory` context |
| | `SelectSession` | `(chat_id, session_id)` | Switches active session (ownership-checked) |
| | `RenameSession` | `(chat_id, session_id, label)` | Validates 1–48 printable unique label per chat, persists |
| | `DeleteSession` | `(chat_id, session_id)` | Ownership-checked `adapter.sessions.delete()`, removes from private index, sets `active_session = None` (`"No active chat"`) |
| **Usage** | `GetUsage` | `(chat_id)` | Returns normalized usage snapshot (`last_run?`, `session_totals?`, `office_summary?`) |
| **Office (`h-mesh` only)** | `GetOverview` | `(chat_id)` | Colleague agents with presence + `doing[0]` |
| | `GetBoard` | `(chat_id, scope: target \| all, target_id?)` | Active target board or whole-office board |
| | `AddTicket` | `(chat_id, target_id, title, description?, priority)` | Queues ticket via `POST /agents/{a}/board` |
| | `ControlTarget` | `(chat_id, target_id, action: pause \| resume \| retire)` | Pause/Resume (`PauseAgent`/`ResumeAgent`) or Retire (`DELETE /agents/{a}`) |
| | `ListProviders` | `(chat_id)` | Available local providers for Hire wizard (`GET /providers`) |
| | `HireTarget` | `(chat_id, name, port_type, cli, profile?, provider?, model?, effort?)` | Queues hire via `POST /agents` (`202` admitted) |
| | `Broadcast` | `(chat_id, text)` | Posts to `POST /agents/all/envelopes` |
| | `GetAlerts` | `(chat_id, limit)` | Recent watchdog alerts tail (`GET /alerts`) |

### 1.3 UI Events (`Core -> Telegram Surface`)

Every turn-scoped event carries `(chat_id, turn_id)` where `turn_id` is an opaque Core-generated local handle (never a wire `run_id` or `stream_id`).

| UiEvent | Payload | How Telegram Renders It |
|---|---|---|
| `TurnBusy` | `{ chat_id, active_turn_id }` | Sends busy notice (`"Still working. Use Stop or /cancel…"`). **No `👀`.** |
| `TurnStarted` | `{ chat_id, turn_id, target_id, target_label, path_kind: streaming\|async, cancellable: bool, prompt_ref }` | For `streaming`: sends `⏳ <label> · thinking…` + inline `⏹ Stop` (if `cancellable`), starts `typing` ticker. For `async` (`tmux`): no thinking bubble. |
| `TurnAccepted` | `{ chat_id, turn_id, prompt_ref, target_id, target_label, path_kind, routed_implicitly: bool, warnings: [delivery_unverified?] }` | Adds best-effort `👀` to `prompt_ref` off polling thread (`retry=False`). For `async` (`tmux`): if `👀` fails, OR `routed_implicitly` (non-default sticky target), OR `delivery_unverified`, posts `"✅ Sent to <target>."` (+ warning). |
| `TurnRejected` | `{ chat_id, turn_id, reason_code, message }` | Replaces thinking bubble (or sends notice) with `"Request rejected · <code>"` (strip Stop). **Never** sends `👀`. |
| `TurnStopping` | `{ chat_id, turn_id }` | Non-blocking: freezes live edits and schedules off-thread `editMessageReplyMarkup` to clear `⏹ Stop`. |
| `TurnProgress` | `{ chat_id, turn_id, kind: input\|tool\|output, call_id?, name?, state: started\|completed\|interrupted }` | Updates rolling 12-step HTML Activity `M1` (tool **names and states only** — never commands/args/output) if per-chat `activity` is On; closes current text segment on tool start so subsequent answer replaces pre-tool commentary in `M2`. Ignored for Activity display when `activity` is Off (still closes text segment). |
| `TurnTextDelta` | `{ chat_id, turn_id, segment_id, delta }` | Appends to bounded O(1) preview buffer (`M1` if no tools/Activity Off; `M2` if Activity `M1` is active). New `segment_id` resets the live draft buffer (no cross-segment concatenation). |
| `TurnTextReplace` | `{ chat_id, turn_id, segment_id, text }` | Replaces current draft buffer cleanly (whole-message providers like Codex, or reconciled new AG-UI `messageId`). |
| `TurnTerminal` | `{ chat_id, turn_id, outcome: completed\|failed\|cancelled\|uncertain, final_text?, error_code?, error_text?, warnings: [...], can_check_status: bool }` | Stops ticker, finalizes `M1` Activity (`completed`/`stopped`/`failed`/`ended`; appends `✍️ output produced` iff `final_text` is non-empty), clears Stop, delivers lossless 4,000 UTF-16 split plain text (`M2` or single bubble). On `cancelled`: renders local bounded partial + `⏹ Stopped.`. On `storage_failed`: prepends warning to `final_text`. On `uncertain`/`reply_unavailable`: renders warning (+ optional `"Check status"` button if `can_check_status`). |
| `OfficeAlert` | `{ target_chat_ids, kind: blocked\|stalled\|credential, agent, detail, ts }` | Proactive push from `AlertPusher` to configured chat(s). |
| `UnsolicitedReply` | `{ target_chat_ids, agent, text, correlated_turn_id? }` | Async `tmux` reply (finalizes matching Activity render if `correlated_turn_id` or fallback `(chat, agent)` matches) or unsolicited agent mailbox message. |
| `ChatStateChanged` | `{ chat_id, snapshot: ChatSnapshot }` | Refreshes `/status` / persistent keyboard when selections or preferences change. |

---

## 2. Feature-to-Intent / UiEvent Matrix (PoC Scope)

Every PoC feature from `docs/telegram-feature-inventory.md` mapped against `docs/CONTRACT.md` v0:

| Telegram PoC Feature | Intents Sent | UiEvents / Caps / Grants Consumed | `CONTRACT.md` v0 Coverage |
|---|---|---|---|
| **👀 Reaction receipt** | `SubmitPrompt(..., prompt_ref)` | `TurnAccepted` (never on `TurnRejected`, `TurnBusy`, commands, duplicates) | **Missing** — Gap #3 (`prompt_ref`, `TurnRejected`, `delivery_unverified`) |
| **Rolling 12-step Activity + separate plain answer** | `SubmitPrompt`, `SetPreference(activity)` | `TurnStarted`, `TurnProgress`, `TurnTextDelta`, `TurnTextReplace`, `TurnTerminal`, `Caps.supports_activity` | **Partial** — Gap #1, #5 (missing `progress.state` enum, `segment_id`, `tmux` `output` rule, `error_code`) |
| **Inline `⏹ Stop` & `/cancel`** | `CancelTurn(chat_id, turn_id?)` | `TurnStarted(cancellable)`, `TurnStopping`, `TurnTerminal(cancelled)`, `Caps.supports_cancel` | **Partial** — Gap #3, #5 (cannot cancel AG-UI `submit()` while awaiting headers; missing `TurnStopping`) |
| **Persistent `ReplyKeyboardMarkup` + `/menu` + `🙈 Hide menu`** | `GetChatSnapshot`, `SelectTarget`, `SetPreference`, office/session intents | `ChatSnapshot`, `ChatStateChanged`, `Caps`, `Grants` | **Partial** — Gap #1, #4, #8 (missing `ChatSnapshot` and office grants/caps) |
| **Thinking bubble + `typing` indicator + live streaming + lossless 4,000 UTF-16 split** | `SubmitPrompt` | `TurnStarted`, `TurnTextDelta`, `TurnTextReplace`, `TurnTerminal`, `Caps.supports_streaming` | **Partial** — Gap #5 (segment reset on new `messageId` / post-tool text) |
| **AG-UI final-reply reconciliation & `reply_unavailable`** | `SubmitPrompt`, `CheckTurnStatus` | `TurnTextReplace`, `TurnTerminal(warnings=[reply_unavailable], can_check_status)` | **Partial** — Gap #5, #7 (no `CheckTurnStatus` intent; `reply_unavailable` recovery flow unspecified) |
| **REST v1 SSE sequence reattach & replay gap** | `SubmitPrompt` | Handled inside `agent-v1` adapter (`Caps.supports_reattach`), surfaces `TurnTerminal(uncertain)` only on exhaustion | **Covered** (clarify in-session vs cross-restart in Gap #7) |
| **`storage_failed` preserved text + empty completion + `uncertain`** | `SubmitPrompt`, `CheckTurnStatus` | `TurnTerminal(outcome, final_text, error_code, warnings)` | **Partial** — Gap #5, #11 (missing `error_code` separate from `final_text`; warnings not enumerated) |
| **Per-chat busy rejection (`streaming`) vs FIFO queue (`tmux`)** | `SubmitPrompt` | `TurnBusy` vs `TurnStarted(path_kind=async)` | **Partial** — Gap #1, #9 (`TurnBusy` event + watcher replacement semantics) |
| **Update deduplication & restart safety** | `SubmitPrompt(..., dedup_key)` / state intents | Core atomic `dedup_key` checkpoint before adapter submit | **Partial** — Gap #9 (§6 mentions `recent update IDs` but no checkpoint interface) |
| **Full `h-agent` sessions (`/sessions`, `/new`, `/rename`, `/delete`)** | `ListSessions`, `NewSession`, `SelectSession`, `RenameSession`, `DeleteSession` | `ChatSnapshot.active_session`, `Caps.supports_named_sessions` | **Partial** — Gap #2, #6 (missing `NewSession`/`Rename`/`Select`, `No active chat`, and §2/§6 CLI-switch conflict!) |
| **`h-mesh` `/new` (alias `/forget`)** | `NewSession(chat_id)` | Rotates `threadId` + deletes `agui-*` context; `ChatStateChanged` | **Missing** — Gap #6 (`sessions` only has `list/history/delete`, no `new`/`rotate`) |
| **`h-agent` `/cli` switch (keep conversation, reset tuning)** | `SelectTarget(chat_id, cli_id)` | `ChatStateChanged` (same `active_session`, cleared `model`/`effort`/`profile`) | **Broken in v0** — Gap #2 (§2 + §6 key sessions by `target`, which breaks CLI switch!) |
| **`h-agent` `/model`, `/effort`, `/profile`, `/memory`, `/recall`** | `SetTuning`, `ToggleRecall` | `Caps.tuning`, `Caps.limits.history_turns`, `ChatStateChanged` | **Partial** — Gap #8 (missing `profiles[].history.turns`, fixed-profile flag, `allowed=None` vs `[]`, `history_turns {default,max}`) |
| **`/status` & `/settings`** | `GetChatSnapshot` | `ChatSnapshot` (`BackendSummary.permissions_policy`, `TargetSummary.presence`, `active_session`, `tuning`, `preferences`) | **Partial** — Gap #8 (missing `permissions_policy`, `working` presence name) |
| **`/usage`** | `GetUsage(chat_id)` | Normalized usage (`last_run`, `session_totals`, `office_summary`) | **Partial** — Gap #4 (no `adapter.usage()` route for `h-mesh` `GET /usage`) |
| **`h-mesh` `/agents` + `🎯 Agent` + CAS switching** | `ListTargets`, `SelectTarget` | `TargetSummary[]`, `ChatStateChanged` | **Partial** — Gap #8, #9 (`presence` naming, CAS contract) |
| **`h-mesh` leading `@agent <text>` override** | `SubmitPrompt(..., target_override)` | Same turn events, sticky target untouched | **Missing** — Gap #4 (no `target_override` on `SubmitPrompt`) |
| **`h-mesh` `📋 Overview` & `/board [all]`** | `GetOverview`, `GetBoard` | Office roster + board models | **Missing** — Gap #4 |
| **`h-mesh` `🎫 Add ticket` wizard** | `ListTargets`, `AddTicket` | Board ticket admission result | **Missing** — Gap #4 |
| **`h-mesh` `⏯ Lifecycle` (Pause / Resume / Retire)** | `ListTargets`, `ControlTarget` | Admission result + `Undo` / typed-name Retire | **Missing** — Gap #4 |
| **`h-mesh` `➕ Hire` wizard** | `ListProviders`, `HireTarget` | Provider list + `202` admitted result | **Missing** — Gap #4 |
| **`h-mesh` `📢 Broadcast`** | `Broadcast` | Admission result | **Missing** — Gap #4 |
| **`h-mesh` `🔔 Alerts` + live `AlertPusher`** | `GetAlerts` (+ background stream) | `OfficeAlert` push events | **Missing** — Gap #4, #10 |
| **`h-mesh` async `tmux` `ReplyPusher`** | Background mailbox feed | `UnsolicitedReply` push events | **Missing** — Gap #4, #10 |
| **Access allowlist, secret redaction, strict TLS, fast `SIGTERM`** | `Shutdown` | Config + surface allowlist + adapter TLS/redaction | **Partial** — Gap #9, #10 (missing `Shutdown` lifecycle, `sender.id == chat.id`, multi-chat push target) |

*(Voice and Attachments are deferred post-PoC per operator decisions #2 and #3; `/watch` and `/run` are dropped.)*

---

## 3. Critical Review of `docs/CONTRACT.md` (v0): Gaps, Contradictions & Proposed Fixes

### P0 — Must Fix Before Implementation

#### Gap 1: Surface ↔ Core Boundary (`Intent` / `UiEvent` / `ChatSnapshot`) Is Missing
- **Where:** §1 names `intents / UiEvents` in the diagram, but §§2–6 specify only `BackendAdapter` and `TurnEvent`.
- **Why it matters:** Without an explicit Surface ↔ Core contract, Telegram (and later Web) will couple directly to `TurnEvent`, `TurnHandle`, and backend-specific quirks — defeating the shared-core architecture.
- **Fix:** Add a dedicated section to `CONTRACT.md` defining `Intent`, `UiEvent` (all carrying `(chat_id, turn_id)`), and `ChatSnapshot` (as outlined in §1 above).

#### Gap 2: Contradiction Between §2 and §6 Breaks `h-agent` CLI Switching
- **Where:**
  - §2: `Target { id, label, ..., cli?: claude|codex|agy|grok } # one target per standalone CLI`
  - §6: `Core keeps a private map: (surface user/chat, backend, target) -> session handle.`
- **Why it matters:** An operator-confirmed `h-agent` invariant is that **switching CLI (`claude` -> `codex`) keeps the exact same conversation (`conversation_id`) and workspace** while resetting CLI-specific tuning (`model`, `effort`, `profile`). Keying sessions by `target` while modeling each standalone CLI as a separate `Target` destroys that invariant — switching CLI would switch into a different session!
- **Fix:** Explicitly scope session ownership by backend model:
  - **`agent` backend:** `(chat_id, backend_id)` owns sessions; `target_id` (CLI) is a mutable attribute of the chat/turn, NOT part of the session key.
  - **`mesh` backend:** `(chat_id, backend_id, target_id)` owns the rolling `threadId` generation (each office agent has its own `ChatMemory`).
  - Reflect this explicitly in `Caps` (e.g., `session_scope: backend | target`).

#### Gap 3: Pre-Submit Lifecycle, `Rejected` vs `Uncertain`, `👀` Receipt `prompt_ref`, and Cancellable AG-UI `submit()`
- **Where:** §3 (`submit(...) -> TurnHandle | Uncertain`), §4 (`accepted`), §5 (lifecycle diagram).
- **Three concrete bugs in v0:**
  1. **No `rejected` transition from `submitting`:** §5 only shows `submitting -> running` or `submitting -> uncertain`. A clean backend rejection (`400`, `422`, `429 busy` before a run exists) is NOT `uncertain` — the prompt definitely did not run (safe to edit `"Request rejected · <code>"` with NO `👀`, vs `UNCERTAIN` warning the user to check the workspace).
  2. **Cannot cancel `h-mesh` AG-UI `submit()` while awaiting response headers:** In `h-mesh`, `POST /agents/{a}/ag-ui` combines submission and SSE streaming into one HTTP request. If `submit()` blocks until headers arrive before returning `TurnHandle`, tapping `Stop` during a slow header wait has no `TurnHandle` to abort (regressing `test_cancel_non_blocking_on_connection_close_sse_and_header_wait`!).
  3. **`accepted` carries no `prompt_ref` or delivery warnings:** Telegram needs `prompt_ref` (inbound `message_id`) echoed on `TurnAccepted` to apply `👀` safely off-thread, plus `path_kind` and `delivery_unverified` to know when to emit the `tmux` fallback text confirmation.
- **Fix:**
  - Add `rejected` to §5 (`submitting -> rejected | running | uncertain`) and `Rejected(code, message)` to `submit()`'s return union.
  - Pass an opaque cancellable `SubmitContext` / `cancel_event` (or register an abort callback) into `adapter.submit()` BEFORE the network call starts so `Stop` can shut down the AG-UI socket even while waiting for HTTP headers.
  - Define `accepted` payload: `{ prompt_ref, target_id, path_kind, warnings[] }` (including `delivery_unverified`).

#### Gap 4: Entire `h-mesh` PoC Office Surface Is Omitted from `BackendAdapter`, `Caps`, `Grants`, and Events
- **Where:** §§2–4 only model chat turns and `sessions`.
- **What is missing (all in-scope for PoC per `telegram-feature-inventory.md`):**
  - **Read routes:** Overview (all colleague agents' presence + `doing[0]`), per-agent & office-wide `/board [all]`, `/usage` (`GET /usage` + `GET /agents/{a}/usage`), `/providers` (for Hire), on-demand `/alerts` (`GET /alerts`).
  - **Write routes:** `AddTicket` (`POST /agents/{a}/board`), `ControlTarget` (`PauseAgent`, `ResumeAgent`, `DELETE /agents/{a}`), `HireTarget` (`POST /agents`), `Broadcast` (`POST /agents/all/envelopes`).
  - **One-off target override:** Leading `@agent <text>` on `SubmitPrompt` without mutating sticky selection.
  - **Proactive background push streams:** `AlertPusher` (`GET /alerts/stream`) and async `tmux` / unsolicited `ReplyPusher` (`GET /agents/api/messages/stream`), which emit events outside any active `TurnHandle` (`OfficeAlert`, `UnsolicitedReply`).
  - **Office-level vs target-level `Grants`:** §2 defines `Grants` only *per target*, but Overview, Office Board, Hire, Broadcast, Alerts, and Office Usage are **office-level** capabilities/grants!
- **Fix:** Add an optional `office` capability facet on `BackendAdapter` (analogous to optional `sessions`), split `Grants` into `office_grants` + per-target `target_grants`, add `adapter.usage()`, and add background feed subscriptions to Core -> Surface (`OfficeAlert`, `UnsolicitedReply`).

#### Gap 5: `TurnEvent` Lacks Fields Needed for Activity Timeline, Text Segments, `cancelled` Partials & Errors
- **Where:** §4 (`Normalized TurnEvent`).
- **Four concrete gaps:**
  1. **`progress.state` & `tmux` activity:** Enumerate `progress.state` (`started | completed | interrupted`) and `progress.kind` (`input | tool | output`) — and state explicitly that `tmux` activity streams emit heartbeats on quiet streams and **must not exit after the first `output` event**.
  2. **Missing `segment_id` / replacement semantics on `text_delta`:** On `h-agent`, text after a tool call starts a new segment (replacing pre-tool commentary in `M2`, never concatenating). On `h-mesh` AG-UI, a reconciled reply arrives on a **new `messageId`** (replacing the draft, never concatenating). Without `segment_id` on `text_delta` (or an explicit `TurnTextReplace` event), surfaces cannot distinguish continuation from replacement.
  3. **No `error_code` / `error_text` on `terminal`:** Overloading `terminal.text` for errors breaks `storage_failed` (which carries **both** a preserved assistant `final_text` AND an error/warning code!). Separate `final_text?` from `error_code?` / `error_text?`.
  4. **Cancelled partial output ambiguity:** Clarify that on `outcome == "cancelled"`, `final_text` is always `None` (the surface formats its own bounded streamed partial + `⏹ Stopped.`), ensuring cancelled text is never mistaken for a committed/speakable answer.

#### Gap 6: `sessions` Interface Is Missing Required PoC Operations & `No active chat` State
- **Where:** §3 (`sessions.list/history/delete(owner)`) and §6.
- **What is missing:**
  - `NewSession` / thread rotation (`h-agent` monotonic `Chat N` creation; `h-mesh` `/new` + `/forget` rotating `threadId` and calling best-effort `DELETE /agents/{a}/contexts/agui-<hash>`).
  - `SelectSession` and `RenameSession` (1–48 printable unique chars per chat).
  - Explicit **`active_session = None` (`"No active chat"`)** invariant after deleting the active session on `h-agent`: never silently resume an older session; auto-create the next monotonic `Chat N` only when a new prompt arrives.

---

### P1 — Important Clarifications & Edge Cases

#### Gap 7: Manual Recovery for `uncertain` / `reply_unavailable` & `supports_reattach` Scope
- **Where:** §3 (`status(turn)`), §5 (`uncertain`).
- **Issue:** §5 says *"The surface shows [`uncertain`] and offers a manual check (history / delivery lookup) before any retry"*, yet surfaces cannot see wire IDs and have no `CheckTurnStatus(turn_id)` intent. Also clarify:
  - On `h-mesh` `reply_unavailable`, should `mesh-v2` do a bounded correlated mailbox check by `stream_id` before emitting `terminal`, or surface `can_check_status: true` for a user-tapped `"Check reply"` button (or both)?
  - `supports_reattach` applies to **in-session reader reconnects** (network drop while `h-ui` stays alive), not across process restarts (where persisted `recent` update IDs prevent duplicate submission).

#### Gap 8: Missing `Caps` & `Target` Metadata Required by Telegram Pickers and `/status`
- **Where:** §2 (`Target`, `Caps`).
- **Missing fields:**
  - `Target.presence` says `active|idle|offline|unknown`, whereas `h-mesh` reports `working|idle|unknown` — standardize on `working|idle|offline|unknown` (or document the exact mapping) and add `Target.delivery_unverified: bool` (warning only, never an admission gate).
  - `Caps.tuning.profiles[]` needs `{ name, default_history_turns? }` plus a `profile_fixed: bool` flag (when `H_AGENT_PROFILE` is operator-pinned, `/profile` shows `"Profile fixed by the operator."`).
  - `Caps.tuning.model` must distinguish `fixed: str`, `allowed: []` (explicit empty grant -> no picker choices), and `allowed: None` (fall back to `preferences[]`).
  - `Caps.limits.history_turns` needs `{ default: int, max: int }` (for `/memory` choices and `/recall` toggle).
  - `Backend.permissions_policy?: str` (read-only unattended-execution display in `h-agent` `/status` & `/settings`).
  - Separate `supports_cli_switch: bool` (`h-agent` switches provider within same conversation) from `supports_multi_target: bool` (`h-mesh` switches between independent agents).

#### Gap 9: Deduplication Checkpointing, CAS Target Snapshot & `SIGTERM` Shutdown
- **Where:** §2, §5, §6.
- **Clarifications needed:**
  - **Pre-admission dedup checkpoint:** Core must persist `dedup_key` (`update_id`) **before** `adapter.submit()` is invoked, returning a silent no-op on replay so crash-redelivered prompts never re-run commands.
  - **CAS target snapshot:** Core must snapshot `intended_target` synchronously when `SubmitPrompt` is called, then validate against the live roster with CAS so a concurrent `SelectTarget` callback neither hijacks an in-flight turn nor gets overwritten by stale-agent reconciliation.
  - **Graceful shutdown:** Define a `Shutdown(timeout_s)` lifecycle on Core that cancels in-flight runs and closes SSE/background readers so `h-ui` exits fast on `SIGTERM` alongside Telegram's `abort_poll()`.

#### Gap 10: Multi-Chat Proactive Push Routing & Private-Chat Sender Check
- **Where:** §7 (`Access and secrets`).
- **Clarifications needed:**
  - For positive (private) chat IDs in the allowlist, keep `h-agent`'s `sender.id == chat.id` check in addition to `!sender.is_bot`.
  - When `TELEGRAM_ALLOWED_CHAT_IDS` contains **multiple** chat IDs on `h-mesh`, specify which chat(s) receive proactive `OfficeAlert` pushes and uncorrelated `UnsolicitedReply` mailbox messages (all allowlisted chats, or an explicit `primary_chat_id` / first listed chat).

#### Gap 11: Canonical Warning Codes & Pre-Submit Prompt-Size Validation
- **Where:** §2 (`limits.prompt_bytes`), §4 (`warnings[]`).
- **Clarifications needed:**
  - Enumerate canonical `terminal.warnings[]` codes (`storage_failed`, `reply_unavailable`, `delivery_unverified`, `usage_incomplete`) so surfaces format them deterministically without parsing error prose.
  - Note `h-mesh`'s `/envelopes` 1 MiB JSON-escaped size limit (`json.dumps` `\uXXXX` expansion up to 12× for emoji) vs. `/ag-ui`'s 1 MiB UTF-8 limit vs. `h-agent`'s 64 KiB UTF-8 limit; adapters should validate payload size before POSTing so raw FastAPI `422` validation arrays never echo user text back.

---

## 4. Boundary Check: Responsibilities Kept Strictly Inside the Telegram Surface

To keep `CONTRACT.md` clean and reusable by future Web/Desktop/Mobile clients, the following stay **inside the Telegram surface** (not in Core or Adapters):

- **Telegram Bot API transport:** stdlib HTTPS client, `getUpdates` long-poll loop, non-blocking `SHUT_RDWR` `abort_poll()`, asserted `allowed_updates` on every poll, single-decision `_routed_type()` with raw-update unbinding, explicit `edited_message` decline (notifying only when a wizard is open), `setMyCommands` filtered by capabilities, `sendChatAction("typing")` ticker.
- **Telegram rate limits & error semantics:** split `429` policy (live edits & `👀` use `retry=False` with ticker backoff; final delivery retries once bounded & stop-interruptible), zero retry on ambiguous network failures, swallow HTTP 400 `"message is not modified"`, pause live edits on other 400s and fall back once to `sendMessage` on finish.
- **Telegram formatting & message mechanics:** lossless 4,000 UTF-16 code-unit splitter (`utf16_len`, `chunks`, `fit_head`, `fit_tail`), O(1) `_BoundedText` head/tail preview buffer, HTML-escaped 12-step Activity renderer (`M1`) + separate plain-text answer (`M2`) + `owns_message()` tracking across `M1`/`M2`.
- **Telegram UI widgets:** compact `<=64`-byte opaque `callback_data` tokens (`<nonce>:<idx>`, `a:<sha256[:16]>`, `stop:<nonce>`), per-menu expiry + instant markup clear on side-effecting buttons, 7-item inline pagination, persistent `ReplyKeyboardMarkup` + stale-label prefix matching + `🙈 Hide menu` (`ReplyKeyboardRemove`), multi-step office wizards (`ForceReply` on initial typed prompt, edit-in-place on button taps, fresh send on typed answers, `show_alert=True` on retired-agent taps), and slash-command vs Unix-path regex disambiguation.
