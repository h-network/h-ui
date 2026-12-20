# h-ui Surface ↔ Core Contract (Drop-In Section for CONTRACT v1)

**Status:** Drop-in specification for `docs/CONTRACT.md` v1 (coordinated verbatim with `docs/CONTRACT-v1-sections.md`)  
**Author:** `h-ui-telegram`  
**Language-neutral:** Designed for Telegram first, then Web, Desktop, and Mobile surfaces.

---

## 1. Boundary & Core Invariants

```
Surface (Telegram, Web, Desktop, Mobile)
        │  Intents (Surface -> Core)
        │  ChatSnapshot / UiEvents (Core -> Surface)
        ▼
Core (sessions, turn controller, capability intersection, per-chat ownership)
        │  BackendAdapter (required) + OfficeAdapter (optional)
        ▼
Adapters (agent-v1 | mesh-v2)
```

1. **Zero wire leakage:** Surfaces never see wire IDs (`run_id`, `stream_id`, `conversation_id`, `threadId`), backend cursors, bearer tokens, or raw HTTP error bodies.
2. **Pre-I/O `turn_id`:** Core allocates an opaque local `turn_id` synchronously **before any adapter I/O** so surfaces can immediately show local progress, bind `Stop` controls, and cancel even while a request is still submitting or awaiting HTTP headers.
3. **Effective actions intersection:**
   ```
   effective_actions = backend/target/path support ∩ grants ∩ PoC-enabled actions
   ```
   A surface renders a command, button, or picker **only** when the corresponding action is in `effective_actions`. Unknown capability flags never imply an allowed action.
4. **Target and handle freezing:** Once a turn is admitted, its `target_id`, `session_id`, and chosen turn path are frozen for that `turn_id`; a later target/session switch never redirects `Stop`, progress events, or a late final reply.
5. **Single finalization:** Every admitted `turn_id` emits `TurnTerminal` **at most once** (and every non-busy `TurnStarted` ends in exactly one `TurnRejected` or `TurnTerminal`).

---

## 2. Read Models (`Core -> Surface`)

Surfaces render status screens, persistent keyboards, and pickers strictly from Core-owned snapshots.

```
BackendSummary {
  kind:               agent | mesh
  api_version:        str
  auth_ok:            bool
  session_scope:      backend | target        # backend: h-agent; target: h-mesh
  permissions_policy: str?                    # read-only display (e.g. h-agent unattended mode)
  has_office_adapter: bool
  office_grants:      Set[OfficeAction]       # empty when has_office_adapter == false
  effective_office_actions: Set[OfficeAction] # office support ∩ office_grants ∩ PoC-enabled
}

PathCaps {
  path_id:              str                   # opaque adapter path key (e.g. agui, envelope, job)
  supports_streaming:   bool                  # live assistant output (separate from granularity)
  text_granularity:     delta | message | both | none
  supports_activity:    bool                  # tool progress stream
  supports_cancel:      bool
  supports_reattach:    bool                  # in-session reader reconnect
  supports_feed_resume: bool                  # cursor-based feed catch-up
  status_lookup:        job | delivery | none # manual recovery mechanism on selected path
}

TargetCaps {
  paths:                   [PathCaps]
  selected_path:           PathCaps           # path Core will choose for interactive turns
  supports_history:        bool
  supports_named_sessions: bool               # full /sessions, /rename, /delete
  supports_new_session:    bool               # /new (and /forget)
  supports_attachments:    bool               # post-PoC (gated off in PoC effective_actions)
  tuning: {
    model:         { mode: fixed | allowed | unrestricted | none, fixed?: str, choices: [str] }
                                              # unrestricted: allowed=null (any valid model; choices are preferences)
    efforts:       [str]                      # empty when unsupported
    profiles:      [{ name: str, default_history_turns?: int }]
    profile_fixed: bool                       # true when pinned by operator config
    accounts:      [{ name: str, state: str }]
  }
  limits: {
    prompt_bytes:  int
    history_turns: { default: int, max: int }?
  }
}

TargetSummary {
  id:                  str                    # local reference (never a raw wire path)
  label:               str                    # display label
  port_type:           headless | openshell | tmux | cli
  presence:            working | idle | offline | unknown
  cli:                 claude | codex | agy | grok?
  delivery_unverified: bool                   # warning only; never an admission gate
  caps:                TargetCaps
  grants:              Set[TargetAction]
  effective_actions:   Set[TargetAction]      # target/path support ∩ grants ∩ PoC-enabled
}

SessionSummary {
  id:     str                                 # opaque local session reference
  label:  str                                 # private per-chat display name (e.g. "Chat 1")
  active: bool
}

ChatSnapshot {
  chat_id:            str                     # surface chat scope
  backend:            BackendSummary
  targets:            [TargetSummary]         # standalone CLIs or office colleague agents
  retirable_target_ids: Set[str]             # eligible colleagues excluding the current target
  selected_target_id: str?
  default_target_id:  str?                    # baseline target for implicit-routing detection
  active_session:     SessionSummary?         # None = "No active chat" (after delete on h-agent)
  tuning: {
    model:            str?                    # None = service/profile default
    effort:           str?
    profile:          str?
    history_turns:    int?                    # None = inherit profile/service default; 0 = Off
    effective_model:  str                     # resolved display string (fixed / selected / Default)
    effective_effort: str
    effective_memory: str                     # e.g. "Off", "1 turn", "3 turns"
  }
  preferences: {
    activity:         bool                    # default true; per-chat persistent
  }
  active_turn: {
    turn_id:          str
    target_id:        str
    state:            submitting | running | stopping
    cancellable:      bool
  }?
}
```

---

## 3. Intents (`Surface -> Core`)

Every state-mutating intent accepts an optional `dedup_key: str?` (e.g. Telegram `update_id`). Core checkpoints `dedup_key` atomically per `chat_id` **before** adapter side effects; a replayed `dedup_key` is a silent no-op.

### 3.1 Lifecycle, Snapshot & Turns

| Intent | Parameters | Behaviour |
|---|---|---|
| `GetChatSnapshot` | `(chat_id)` | Returns current `ChatSnapshot`. |
| `SubmitPrompt` | `(chat_id, text, prompt_ref?, dedup_key?, target_override?)` | Checks dedup and busy state synchronously; snapshots intended target (CAS); mints opaque local `turn_id` **before any adapter I/O**; emits `TurnStarted` (or `TurnBusy`); executes `adapter.submit()` and event streaming off the caller's thread. `target_override` (leading `@agent`) routes one turn without mutating `selected_target_id`. |
| `CancelTurn` | `(chat_id, turn_id?)` | Non-blocking. Targets `turn_id` if given (ignoring mismatches so stale Stop buttons cannot cancel a newer turn), or the chat's active turn. Sets the pre-allocated cancel signal, emits `TurnStopping`, and invokes `adapter.cancel()` / stream abort off the caller's thread. |
| `CheckTurnStatus` | `(chat_id, turn_id)` | Manual recovery lookup for an `uncertain` or `reply_unavailable` turn when `can_check_status == true`. Uses the turn's **original frozen path** (`status_lookup`: `job` or `delivery`) inside the adapter without exposing wire IDs to the surface; returns a `TurnCheckResult` (status summary or recovered answer for that `turn_id`), **never** a second `TurnTerminal`. |
| `Shutdown` | `(timeout_s)` | Cancels active turns, stops background feed readers, and drains workers within `timeout_s`. |

### 3.2 Target Selection, Tuning & Preferences

| Intent | Parameters | Behaviour |
|---|---|---|
| `ListTargets` | `(chat_id)` | Refreshes roster/presence via adapter, reconciles stale `selected_target_id` with CAS (auto-selecting sole available target when unset), returns `[TargetSummary]`. |
| `SelectTarget` | `(chat_id, target_id, dedup_key?)` | Validates `target_id` against current roster/grants. When `session_scope == "backend"` (`h-agent`), **preserves `active_session` and `history_turns`** while clearing CLI-specific `model`, `effort`, and non-fixed `profile`. When `session_scope == "target"` (`h-mesh`), switches active office agent (CAS). Emits `ChatStateChanged`. |
| `SetModel` | `(chat_id, model: str \| None, dedup_key?)` | Requires `model`. Fixed models are display-only. Validate allowed names or unrestricted syntax. `None` clears the override. Emits `ChatStateChanged`. |
| `SetEffort` | `(chat_id, effort: str, dedup_key?)` | Requires `effort` and an advertised effort string, including the explicit native default `""` when available. Emits `ChatStateChanged`. |
| `SetMemory` | `(chat_id, history_turns: int \| None, dedup_key?)` | Requires `memory`. Accepts zero through `limits.history_turns.max` or `None` for inheritance. Emits `ChatStateChanged`. |
| `ToggleRecall` | `(chat_id, dedup_key?)` | Compatibility shortcut for `h-agent` `/recall`: changes any positive `history_turns` or inherited default (`None`) to `0` (`Off`), and toggles `0` back to `None` (inheriting profile/service default, not restoring the prior integer). `0` still saves successful exchanges. Emits `ChatStateChanged`. |
| `SetPreference` | `(chat_id, key: activity, value: bool \| "toggle", dedup_key?)` | Persists per-chat preference (`activity`), independent of text streaming and receipts. Emits `ChatStateChanged`. |

### 3.3 Sessions & Usage

| Intent | Parameters | Behaviour |
|---|---|---|
| `ListSessions` | `(chat_id)` | Gated on `supports_named_sessions`. Returns only private chat-owned `[SessionSummary]` (newest first); **never** populates from a backend scope-wide session list. |
| `NewSession` | `(chat_id, dedup_key?)` | Gated on `supports_new_session`. Rejected with `TurnBusy` if a streaming turn is active. On `session_scope == "backend"` (`h-agent`), creates a fresh session with the next monotonic `Chat N` label (preserving old session in index, keeping CLI/tuning/memory). On `session_scope == "target"` (`h-mesh`), rotates `(chat_id, target_id)` thread generation and calls best-effort `DELETE` on the prior context. Emits `ChatStateChanged`. |
| `SelectSession` | `(chat_id, session_id, dedup_key?)` | Gated on `supports_named_sessions`. Ownership-checked; switches `active_session`. Emits `ChatStateChanged`. |
| `RenameSession` | `(chat_id, session_id, label, dedup_key?)` | Gated on `supports_named_sessions`. Validates 1–48 printable chars, unique within this chat; rejects when `active_session` is `None`. Emits `ChatStateChanged`. |
| `DeleteSession` | `(chat_id, session_id, dedup_key?, *, confirmed=False)` | Requires `delete_session`, explicit confirmation and the owner’s active ID. Calls `adapter.delete_session()` outside the core lock. Failure preserves local state. Success clears usage and recovery handles, removes the private entry and sets **`active_session = None`**. Monotonic `last_chat_number` is preserved. Emits `ChatStateChanged`. |
| `GetUsage` | `(chat_id)` | Returns `UsageSnapshot(last_run, session_totals, office_summary)`. Standalone target action `usage` supplies `RunUsage(label, incomplete, counters)` and per-target token totals. Office action `usage` supplies `OfficeUsage(total_usd, by_target)` with `TargetUsage(label, usd, runs, counters, incomplete)` entries. |

### 3.4 Optional `OfficeAdapter` Intents (Separate from `BackendAdapter`)

Office actions are gated by `effective_office_actions` (`OfficeAdapter` support ∩ `office_grants` ∩ PoC-enabled actions). Surfaces hide all office controls when `has_office_adapter == false`.

| Intent | Parameters | Contract Phase | Backend Operation (`mesh-v2`) |
|---|---|---|---|
| `GetOverview` | `(chat_id)` | **PoC** | Roster of colleague agents (`headless`, `openshell`, `tmux`; excluding `api`/`host`) with live `presence` (`working \| idle \| offline \| unknown`) and `doing[0]` summary. |
| `GetBoard` | `(chat_id, scope: target \| all, target_id?)` | Office reads | Returns a tuple of `BoardEntry` from `GET /agents/{a}/board` or `GET /board`. |
| `AddTicket` | `(chat_id, target_id, title, description?, priority="normal", dedup_key?, *, confirmed=False)` | Confirmed writes | Requires `board_write`, a confirmation key and `confirmed=True`. Queues via `POST /agents/{a}/board`. |
| `ControlTarget` | `(chat_id, target_id, action, dedup_key?, *, confirmed=False)` | Confirmed writes | Requires `agents_admin`, a confirmation key and `confirmed=True`. Only `pause` and `resume` via `POST /agents/host/envelopes`. |
| `ListProviders` | `(chat_id)` | Office reads | Requires both `agents_admin` and `providers`. Returns a tuple of `ProviderSummary(name, models, clis, port_types)`. |
| `HireAgent` | `(chat_id, name, cli, port_type="headless", provider?, model?, dedup_key?, *, confirmed=False)` | Confirmed writes | Requires both grants, a listed provider and compatible model, a single-use key and explicit confirmation. `POST /agents` returns admission. |
| `RetireAgent` | `(chat_id, target_id, confirm_name, dedup_key?, *, confirmed=False)` | Confirmed writes | Requires `agents_admin`, an eligible local target, its exact typed name, a single-use key and separate confirmation. `DELETE /agents/{agent}` returns admission. |
| `Broadcast` | `(chat_id, text, dedup_key?, *, confirmed=False)` | Confirmed writes | Requires `broadcast`, a stable confirmation key and `confirmed=True`. Queues one office-wide Message through `POST /agents/all/envelopes`. |
| `GetAlerts` | `(chat_id, limit)` | Office reads | Tail slice of `GET /alerts` (`blocked`, `stalled`, `credential`). |

*(PoC office scope summary: target roster / `GetOverview`, agent select via `ListTargets`/`SelectTarget`, streaming turn via `SubmitPrompt`, `CancelTurn` / Stop, and `NewSession` / `/new`. The office read extension adds one-off routing, boards, alerts and usage.)*

---

## 4. UI Events (`Core -> Surface`)

### 4.1 Turn-Scoped Events

Every turn event carries `{ chat_id, turn_id }`, where `turn_id` is Core's opaque local identifier minted before adapter I/O.

```
TurnBusy {
  chat_id:        str
  active_turn_id: str
}

TurnStarted {
  chat_id:        str
  turn_id:        str                         # minted before any adapter I/O
  target_id:      str
  target_label:   str
  selected_path:  PathCaps
  cancellable:    bool                        # equals selected_path.supports_cancel
  prompt_ref:     str?                        # echoed surface prompt ID (e.g. Telegram message_id)
}

TurnAccepted {
  chat_id:           str
  turn_id:           str
  prompt_ref:        str?                     # surface reacts 👀 on this prompt_ref (best-effort)
  target_id:         str
  target_label:      str
  selected_path:     PathCaps
  routed_implicitly: bool                     # true when sticky target != default_target_id
  warnings:          [WarningCode]            # e.g. ["delivery_unverified"]
}

TurnRejected {
  chat_id:        str
  turn_id:        str
  reason_code:    str                         # e.g. "busy", "invalid_request", "target_unavailable"
  message:        str                         # redacted, user-safe
}

TurnStopping {
  chat_id:        str
  turn_id:        str
}

TurnProgress {
  chat_id:        str
  turn_id:        str
  kind:           input | tool | output
  call_id:        str?                        # match parallel tools strictly by call_id
  name:           str?                        # tool name ONLY — never commands, args, or output
  state:          started | completed | interrupted?
}

TurnTextDelta {
  chat_id:        str
  turn_id:        str
  segment_id:     str                         # new segment_id replaces prior draft (never concatenates)
  delta:          str
}

TurnTextReplace {
  chat_id:        str
  turn_id:        str
  segment_id:     str                         # whole-message draft or reconciled final replacement
  text:           str
}

TurnTerminal {
  chat_id:          str
  turn_id:          str
  outcome:          completed | failed | cancelled | uncertain
  final_text:       str?                      # authoritative answer; ALWAYS None on cancelled;
                                              # populated on completed and on storage_failed with text
  error_code:       str?                      # separate from final_text (redacted machine code)
  error_text:       str?                      # redacted user-safe diagnostic
  warnings:         [WarningCode]             # canonical codes (see below)
  usage:            { str: num }?             # optional raw numeric counters
  can_check_status: bool                      # true when CheckTurnStatus(chat_id, turn_id) is available
}

TurnCheckResult {                             # returned directly by CheckTurnStatus (never a second TurnTerminal)
  chat_id:          str
  turn_id:          str
  state:            running | completed | failed | cancelled | uncertain
  recovered_text:   str?                      # recovered authoritative answer, if found
  summary:          str                       # redacted user-safe status summary
  warnings:         [WarningCode]
}
```

**Canonical `WarningCode` values:** `storage_failed`, `reply_unavailable`, `delivery_unverified`, `usage_incomplete`.

### 4.2 Background, Office Push & State Events

```
ChatStateChanged {
  chat_id:  str
  snapshot: ChatSnapshot
}

OfficeAlert {                                 # one event per designated owner
  chat_id:             str
  target_label:        str?
  recipient_chat_ids: [str]                   # explicitly configured office recipient(s) only
  kind:               blocked | stalled | credential
  target_id:          str?
  detail:             str                     # redacted
  ts:                 str
}

UnsolicitedReply {                            # Post-PoC (ReplyPusher / async tmux)
  recipient_chat_ids: [str]                   # explicitly configured office recipient(s) only
  target_id:          str
  text:               str
  correlated_turn_id: str?                    # set ONLY when wire provenance proves match
}
```

---

## 5. Normative Lifecycle & Rendering Invariants

1. **Receipt invariant (`TurnAccepted`):**
   - Core emits `TurnAccepted` **exactly once** per turn, strictly when `adapter.submit()` returns `Accepted(handle)`.
   - `TurnAccepted` is **never** emitted for commands, buttons, duplicates, unauthorized chats, local `TurnBusy`, backend `Rejected(code="busy", ...)` / `TurnRejected`, pre-dispatch aborts, or lost POST responses (`Uncertain`).
   - Surfaces perform the `👀` receipt on `prompt_ref` asynchronously off the polling/UI thread with no retry; a failed reaction never resubmits or aborts the turn.
   - For non-streaming async targets (`selected_path.supports_streaming == false`, e.g. `tmux`), if the reaction fails, OR `routed_implicitly == true`, OR `delivery_unverified` is in `warnings`, the surface displays a plain-text confirmation naming `target_label`.
2. **Pre-dispatch abort & header-wait cancellation:**
   - If `CancelTurn` arrives before `adapter.submit()` is invoked, Core does **not** call `adapter.submit()`, emits no `TurnAccepted`, and emits `TurnTerminal(outcome="cancelled", final_text=None)`.
   - `adapter.submit()` receives a pre-allocated `cancel_signal` / abort hook so `CancelTurn` aborts an in-flight AG-UI `POST` non-blockingly even while awaiting HTTP response headers.
   - If `CancelTurn` races an accepted submission, Core cancels that same handle and still decides the final `TurnTerminal` strictly from the server's terminal outcome (never from an optimistic `202`).
3. **Lost POST response (`uncertain`):**
   - A lost response during `submit` (ambiguous network error/timeout) yields `Uncertain` -> `TurnTerminal(outcome="uncertain", can_check_status=...)` with **no** `TurnAccepted` and **never** auto-resubmits.
4. **Progress & text segment discipline:**
   - `TurnProgress` carries tool **names and states only** (no commands, arguments, or output).
   - A `TurnProgress(kind="tool", state="started")` closes any active text segment so subsequent assistant text arrives with a new `segment_id` and replaces pre-tool commentary in the live answer bubble rather than concatenating.
   - On `h-mesh` AG-UI, continuation chunks share a `segment_id`, while a reconciled/corrected reply on a new `messageId` arrives with a new `segment_id` (`TurnTextReplace` / `TurnTextDelta`) — surfaces render only the latest `segment_id`, never concatenating across `segment_id`s.
   - On `h-mesh` `tmux` activity streams, `TurnProgress(kind="output")` does **not** end the watcher; quiet streams carry keepalive heartbeats so watcher deadlines still fire.
5. **Terminal outcome rules:**
   - `completed`: render `final_text` (or `"Completed without text."` if empty/whitespace); finalize Activity timeline as `completed` (including output step iff `final_text` is non-empty).
   - `cancelled`: `final_text` is always `None`; surface renders its own bounded streamed partial + `⏹ Stopped.` footer (never committed to memory or spoken by post-PoC voice).
   - `failed`: if `storage_failed` is in `warnings` and `final_text` is non-empty, preserve `final_text` with a `"Could not save this exchange."` warning; otherwise replace any live draft with the redacted `error_code` / `error_text`.
   - `uncertain` or `reply_unavailable`: replace any live draft with a clear warning; if `can_check_status == true`, offer a manual status/reply check (`CheckTurnStatus`) rather than blind retry.
6. **Uncorrelated `tmux` replies:**
   - An uncorrelated `tmux` reply (`correlated_turn_id == None`) **must never finalize a particular turn** (preventing cross-turn corruption) and **can only be delivered to explicitly configured office recipient chat(s)**.
7. **Session scope & ownership:**
   - `h-agent` (`session_scope == "backend"`): `SelectTarget` (CLI switch) keeps `active_session` and `history_turns`, clearing CLI-specific tuning. `DeleteSession` sets `active_session = None` (`"No active chat"`); the next `SubmitPrompt` auto-creates the next monotonic `Chat N` session.
   - `h-mesh` (`session_scope == "target"`): PoC supports `NewSession` (`/new`, `/forget`) per `(chat_id, target_id)` only.
   - Ownership is enforced on every list, read, continue, rename, and delete; Core never exposes another chat's or scope-wide session list.

---

## 6. Surface-Only Responsibilities (Kept Out of Core)

The following remain strictly inside the Telegram surface (not in Core or Adapters):
- Bot API HTTPS transport, `getUpdates` long-polling with asserted `allowed_updates`, non-blocking `SHUT_RDWR` `abort_poll()`, single-decision update routing + raw-update unbinding, `edited_message` decline, `setMyCommands` (filtered by `effective_actions`), and `sendChatAction("typing")` refresh ticker.
- Split `429` retry policy (live preview edits & `👀` use `retry=False` with ticker backoff; final delivery retries once bounded and stop-interruptible), zero retry on ambiguous network failures, swallowing HTTP 400 `"message is not modified"`, and pausing broken live edits with single `sendMessage` fallback on finish.
- Lossless 4,000 UTF-16 code-unit message splitting, O(1) bounded head/tail preview buffering, HTML-escaped 12-step Activity rendering (`M1`) + separate plain-text answer (`M2`) + `owns_message()` tracking across `M1`/`M2`.
- Compact `<=64`-byte opaque `callback_data` tokens, inline pagination, persistent `ReplyKeyboardMarkup` + stale-label prefix matching + `🙈 Hide menu` (`ReplyKeyboardRemove`), multi-step wizard UX (`ForceReply`, edit-on-tap vs fresh-send-on-type, stale-target alerts), slash-command vs Unix-path disambiguation, and fail-closed Telegram chat allowlist + bot-sender rejection (`sender.id == chat.id` on private chats).
