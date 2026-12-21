# Greenfield `h-agent` Telegram UI Design (`h-ui`)

**Status:** Design draft for `h-ui-dev` & operator review (docs only; no code yet)  
**Target Backend:** `h-agent-dev/single-serve` @ `6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff` (`docs/serve.md`)  
**Codebase Base:** `origin/h-sync-lean` (`ff495ff`, keeping `telegram/{api,access,bubble}.py` and `telegram_fixed` invariants)  
**Selective Reference:** `archive/rich-standalone` (`b33161b` — cherry-pick source only, never restored wholesale; zero `h-mesh` / office code)  
**Author:** `h-ui-telegram` (coordinated with `h-ui-core` on the Intent / UiEvent boundary)

---

## 1. Goals & Scope Boundaries

Build one small, clean, capability-driven Telegram UI specifically for standalone **`h-agent`** over the expanded REST + SSE contract (`6507f4a`):

- **Zero office / `h-mesh` concepts:** No targets/agents roster, no `@agent` mentions, no `/overview`, `/board`, `/alerts`, `/hire`, `/retire`, `/lifecycle`, `/addticket`, `/broadcast`, no AG-UI, no `OfficeAdapter`.
- **Reuses proven lean primitives verbatim:** `h_ui/surfaces/telegram/api.py` (stdlib transport, split `429` retry policy, `abort_poll`, lossless 4,000 UTF-16 splitter, lone-surrogate sanitization, secret redaction), `access.py` (single-decision routing, fail-closed private-chat `AccessGate`), and `bubble.py` (`LiveBubble`, `👀` receipt, 12-step HTML Activity `M1` + separate plain answer `M2`, non-blocking `Stop`, bounded O(1) `_BoundedText`).
- **Strictly capability-driven:** Every control reflects `GET /api/v1/capabilities` on `6507f4a`. Unsupported or fixed controls are hidden or shown read-only; unavailable CLIs cannot be selected.
- **Scripted vendor tests only:** All automated tests run against `h-agent-dev`'s scripted vendor fixture on loopback + loopback Bot API (zero real inference, zero real Telegram traffic).
- **Read-only discovery in scope; privileged `--manage` controls deferred:** `/settings` displays `GET /accounts` and `GET /profiles` **read-only** when capabilities allow (`/profile` and `/account` switching are **omitted from pass 1**). Privileged `--manage` operations (`accounts` prepare/status, `probe`, `mcp`, `log`, and local-consent `host` jobs) are **deferred (operator decision)** — zero privileged controls in the initial build.
- **New module; `telegram_fixed` untouched:** The greenfield full client lives in a new module (`h_ui.surfaces.telegram`); `h_ui.surfaces.telegram_fixed` stays completely untouched as the verified, pinned launch target until `h-ui-dev` arranges a separate `CLIENT_MODULE` handoff with `h-agent-dev` after pass against `6507f4a`.
- **Explicitly out of scope:** Local Piper voice (post-PoC), attachments (post-PoC; `6507f4a` accepts UTF-8 text prompts only), group chats (private positive chat IDs only), and Mini App Dashboard.

---

## 2. Commands & Persistent Reply Keyboard

### 2.1 Persistent Reply Keyboard (`ReplyKeyboardMarkup`)

Rendered with `resize_keyboard: true, is_persistent: true`, attached on `/start`, `/menu`, `/help`, and whenever a displayed control value changes (`CLI`, `Model`, `Effort`, `Memory`, `Activity`, `Sessions`, `New chat`, `Delete`). Rows with zero visible buttons are omitted cleanly:

| Row | Buttons | Gating Rule (`GET /api/v1/capabilities`) |
|---|---|---|
| **1 — CLI** | `🤖 Claude` · `⚙️ Codex` · `💫 Agy` · `🚀 Grok` (active marked with `●`) | Render **only** providers with `installed == true` and `available == true`. Omit row if `<= 1` usable provider (still shown in `/status` and `/cli`). |
| **2 — Tuning** | `🎛 Model · <val>` · `⚡ Effort · <val>` | `Model`: always shown when `model.fixed` is set (**read-only** `🎛 Model · <fixed>`, tapping shows fixed-model notice, no picker), or when `model.allowed` is `null` (unrestricted) or non-empty list; hidden only if `model.allowed == []`.<br>`Effort`: shown when active provider's `efforts` list is non-empty (`efforts[]` starts with `""` = CLI default). |
| **3 — Memory & Usage** | `🧠 Memory · <val>` · `📊 Usage` | `Memory`: shown when `limits.history.turns.max > 0` (`default: 3`, `max: 64`). Displays `Default`, `Off`, or `<N>t`.<br>`Usage`: always shown (client-aggregated from terminal event `usage` counters). |
| **4 — Sessions** | `📂 Sessions` · `✨ New chat` | Always shown (backed by `conversation_id` + `/api/v1/sessions*` + owner-bound private session index). |
| **5 — Controls** | `🛠 Activity · On\|Off` · `⚙️ Settings` · `❓ Help` · `🙈 Hide menu` | Always shown. `🙈 Hide menu` sends `ReplyKeyboardRemove`; `/menu` or `/start` restores the keyboard. |

**Parsing invariants (preserved from `telegram-feature-inventory.md`):**
- `parse_command(text)` uses anchored `r"/(\w+)(?:@\w+)?(?:\s|$)"` (`re.ASCII`) so prompts starting with Unix paths (e.g. `/var/log/messages`, `/tmp/foo.py`) are sent as prompts, never rejected as unknown commands.
- Sticky button taps match both current labels (`🎛 Model · Default`) and stale labels from an older keyboard message (`startswith(label + " · ")` or exact `label` / `label + " ●"`), so tapping a stale button never spends an inference turn.

### 2.2 Slash Commands (`setMyCommands`, `all_private_chats`)

Registered on startup filtered to active capabilities:

| Command | Action | Capability Gate |
|---|---|---|
| `/start` | Welcome + active provider/session summary + attach persistent keyboard | Always |
| `/menu` | Re-attach persistent reply keyboard | Always |
| `/cli [name]` | Open usable-CLI picker (or switch directly to `name` if usable); lists unavailable CLIs with safe reasons | Always (read-only notice if only 1 usable CLI) |
| `/model [name]` | Open model picker, set typed `name` (when `allowed` is `null`), reset with `default`, or show read-only fixed-model notice | Always unless `model.allowed == []` |
| `/effort [level]` | Open effort picker (`Service default` -> omit, `CLI default` -> `""`, plus provider's nonempty levels) or set directly | Active provider has non-empty `efforts[]` |
| `/memory [turns\|off\|default]` | Open memory depth picker (`Service default`, `Off (0)`, presets up to `limits.history.turns.max`) | `limits.history.turns.max > 0` |
| `/recall [on\|off]` | Legacy compatibility toggle: any positive/inherited depth -> `0` (`Off`); toggling back -> `None` (inherits service default, does not restore old integer; `Off` still saves exchanges) | `limits.history.turns.max > 0` |
| `/usage` | Show last run's raw numeric vendor counters (`Last run (partial)` if `usage_is_incomplete`) + per-CLI session sums of `*tokens` counters since startup | Always (client-aggregated) |
| `/sessions` | Open paginated private session picker (resume, view history, rename hint, fork, delete, or start fresh) | Always |
| `/new` | Open explicit confirmation (`✨ Start fresh` / `Cancel`) to create a new conversation | Always |
| `/rename <Name>` | Open explicit confirmation (`✏️ Rename to '<Name>'` / `Cancel`) to update the active conversation's Unicode display label (1–48 printable unique chars) in the owner-bound index | Active session exists |
| `/fork` | Fork the active committed conversation via `POST /api/v1/sessions/{id}/fork` into a new indexed entry | Active session has committed history |
| `/delete` | Open explicit confirmation (`🗑 Delete <label>` / `Cancel`) -> `DELETE /api/v1/sessions/{id}` | Active session exists |
| `/history` | View paginated saved exchanges for the active conversation (`GET /api/v1/sessions/{id}/history`) | Active session exists |
| `/activity [on\|off]` | Toggle or set persisted per-chat rolling Activity timeline (`On` / `Off`) | Always |
| `/status` | Concise current state: active CLI + `Idle`/`Working`, active session label, Model, Effort, Memory, Activity, unavailable CLI summary | Always |
| `/settings` | Full read-only view of tuning (`Model`, `Effort`, `Memory`), discovered `Profiles` & `Accounts` (read-only from `GET /profiles` & `GET /accounts` when capabilities allow; no switching in pass 1), host settings from `capabilities.settings` (`skip_permissions`, `mcp_injection`, `capture`, `idle_compaction`, `claude_tools`, `local_endpoint`, `startup_profile`), history budget/age defaults, and management groups summary | Always |
| `/cancel` | Non-blocking cancel of active run (or `"No active run."`) | Always |
| `/help` | Concise capability-accurate command help + attach persistent keyboard | Always |

---

## 3. Inline Pickers, Confirmations & Session Workflows

### 3.1 Inline Picker Invariants (All Menus)

- **Compact opaque `callback_data`:** `<nonce>:<index>` (`<= 64` UTF-8 bytes; 12-char `secrets.token_urlsafe(9)` nonce + integer index). No raw session IDs, model names, or cursors ever appear in `callback_data`.
- **Single-use, owner-, session-, & revision-bound:** Each menu entry is bound to `(chat_id, message_id, active_session_id, snapshot.revision, nonce)`. Opening a new menu or advancing `snapshot.revision` expires stale pending menus; tapping an action consumes it atomically (double-tap -> `"Expired."`, zero duplicate side effects); wrong message or wrong sender -> rejected silently/safely. All mutating intents carry a `dedup_key`.
- **Pagination:** `PAGE_SIZE = 7` items per page with `‹ Back` / `More ›` and `Cancel` (editing the menu in place).

### 3.2 Picker Details

1. **CLI Picker (`/cli`):**
   - Lists only `installed && available` providers, marking the active CLI with `●`.
   - Appends a read-only footer for unavailable providers using safe human-readable reasons mapped from `6507f4a`'s `reason` codes:
     - `not_installed` -> `not installed`
     - `local_endpoint_incomplete` -> `local endpoint missing model`
     - `local_endpoint_unsupported` -> `local inference unsupported`
     - `local_endpoint_token` -> `local endpoint requires token-free provider`
   - **CLI switch semantics (confirmed keep):** Keeps the active conversation (`conversation_id`) and **all** history overrides (`history_turns`, `history_budget_bytes`, `history_age`), and resets CLI-specific overrides (`model`, `effort`, `account`, and incompatible `profile`, e.g. switching to `agy` when a `local` profile is selected).
2. **Model Picker (`/model`):**
   - `model.fixed` present -> **no picker**; replies `"Model is fixed by the backend: <fixed>."` and omits `model` on `POST /api/v1/runs` (sending another model would trigger `409 model_fixed`).
   - `model.allowed == []` -> replies `"Model selection is disabled by the backend."`
   - `model.allowed` is a non-empty list -> paginated picker with `Service default` (`None`) + allowed models.
   - `model.allowed is None` (unrestricted — `6507f4a` default when non-local) -> picker with `Service default` (`None`) + any `model.preferences` suggestions, plus footer hint `"Or send /model <name> to use any valid model."` (and `/model default` resets to `None`).
3. **Effort Picker (`/effort`):**
   - Built strictly from `providers[cli].efforts` (which starts with `""` on `6507f4a`):
     - `Service default` -> omits `effort` on `POST /api/v1/runs` (`None`, inherits host `AGENT_EFFORT`/profile).
     - `CLI default` -> sends `{"effort": ""}` (explicitly asks the CLI to use its native default, per `docs/serve.md`).
     - Each non-empty entry in `efforts` (e.g. Claude: `low`, `medium`, `high`, `xhigh`, `max`; Codex: `minimal..xhigh`; Grok/agy: `low..high`).
   - Marks the active choice with `●` (distinguishing `None` vs `""`).
4. **Memory Picker (`/memory`):**
   - Built from `limits.history.turns` (`default: 3`, `max: 64`): `Service default (<default> turns)` -> `None`, `Off (0 — still saves)` -> `0`, plus clean presets (`1`, `3`, `5`, `10`, `20`, `40`, `64`, filtered to `<= max`), plus direct `/memory <N>` validation (`0 <= N <= max`).
5. **Profiles & Accounts (read-only in `/settings`; switching omitted from pass 1):**
   - Backed by read-only `GET /api/v1/profiles`, `GET /api/v1/accounts`, and `providers[cli].profiles/accounts` (no `--manage accounts` prepare/status).
   - Displayed read-only inside `/settings` when capabilities allow; `/profile` and `/account` switching pickers are omitted from pass 1 (per `h-ui-dev`).

### 3.3 Session Management (`/sessions`, `/new`, `/rename`, `/fork`, `/delete`)

- **Owner-bound private session index (security invariant — approved by `h-ui-dev`):** `h-ui` maintains its own per-owner session index (`conversation_id` -> `label`, `committed: bool`, `uncertain: bool`, `missing: bool`, monotonic `last_chat_number`, `active_session_id`) in its `0600` atomic state file. On first prompt with an empty index, `h-ui` allocates a **fresh local `Chat 1` with a random `hui-<nonce>` ID** and **never auto-imports `capabilities.session`** (the host CLI's startup transcript, which any bearer can read) or raw scope-wide `GET /api/v1/sessions` (preventing cross-client or cross-chat disclosure).
- **`/sessions` picker:** Lists this chat's sessions (newest-active first, `●` on active, marking any flagged-missing committed session, paginated at 7), plus compact action buttons at the bottom: `✨ Start fresh`, `📜 History`, `🧬 Fork` (when active session is committed), and `🗑 Delete` (when active session exists).
- **`/new` (explicit confirmation):** Opens inline confirm (`✨ Start fresh` / `Cancel`) bound to `(owner, session_id, revision)`. On confirm: allocates a fresh opaque `hui-<nonce>` with monotonic label `Chat N` (`committed=False`) and makes it active. Does **not** call the backend until the first prompt commits (per `docs/serve.md`, first successful commit creates the transcript).
- **`/rename <Name>` (explicit confirmation, local Unicode label only):** Validates 1–48 printable non-empty unique chars (spaces/Unicode allowed), then opens inline confirmation bound to `(chat_id, message_id, active_session.id, snapshot.revision, nonce)`: `"Rename '<old>' to '<Name>'?"` with `[✏️ Confirm rename, Cancel]`. On confirm, dispatches `RenameSession(chat_id, session_id, label, dedup_key, confirmed=True, expected_revision=...)` which updates **only** the owner-private Unicode display label in the session index, preserving the opaque `hui-<nonce>` `conversation_id`. Works identically on both uncommitted and committed chats. (See §3.5 for `POST /sessions/{id}/rename`.)
- **`/fork`:** Calls `POST /api/v1/sessions/{active_id}/fork` with `{"conversation_id": "hui-<nonce>"}`. On `200`, records the forked session (`<label> (fork)` or `Chat N`, `committed=True`) in the owner's index and switches to it. On `404` (no committed exchanges yet), informs the user `"Nothing to fork yet — send a message first."` On `409 session_exists` or error, preserves current state safely.
- **`/delete` (explicit confirmation, failure-safe):**
  - Never one-tap. Opens inline confirmation bound to `(chat_id, message_id, active_session.id, snapshot.revision, nonce)`: `"Delete '<label>'? This removes its saved history."` with `[🗑 Confirm delete, Cancel]`.
  - Dispatches `DeleteSession(chat_id, session_id, dedup_key, confirmed=True, expected_revision=...)`:
    - **Proven uncommitted empty draft (`committed == False` and `uncertain == False`):** deleted locally (or after `DELETE` returns `404`) -> removed from index, `active_session = None` (`No active chat`).
    - **Known committed (`committed == True`) or uncertain (`uncertain == True`) session:** calls `DELETE /api/v1/sessions/{id}`:
      - `200` (`forgotten`): removes from owner index and sets `active_session = None` (`No active chat` — does **not** silently jump back to an older chat; the next prompt creates a fresh `Chat N` unless the user resumes one via `/sessions`).
      - **`404` for a known committed or uncertain session:** **preserves** the session in the owner's index, marks it `missing=True`, and warns the user that the server transcript is missing (e.g. removed or moved externally) instead of silently dropping it.
      - Any other failure (`409` busy, `500`, `503`, network error, or stale `session_id`/`revision`): **preserves** the session in the index and replies with a safe error.

### 3.4 History View (`/history`)

Backed by `GET /api/v1/sessions/{id}/history?limit=5&before=<cursor>` (`6507f4a`):

- Displays the newest page of saved exchanges for the active conversation (`limit=5` per page so the message stays readable well inside 4,000 UTF-16 units; `docs/serve.md` returns exchanges oldest-first within each page).
- Format (plain text, no risky HTML over arbitrary user/assistant text):
  - Header: `📜 History · <label> (page <k>)`
  - Each exchange: timestamp (`YYYY-MM-DD HH:MM UTC`), clamped prompt preview (`You: …`, ~220 chars), clamped response preview (`Assistant: …`, ~450 chars), cleanly truncated with `…` so total page length never exceeds 4,000 UTF-16 units.
- Inline pagination: when `has_more` is true and `next_cursor` is non-empty, attach `[‹ Older, Close]` using an opaque `<nonce>:<index>` callback bound locally to `next_cursor` (edits in place on tap; `Close` clears markup).
- Edge cases:
  - `active_session is None` -> `"No active chat. Use /sessions to pick one or send a message."`
  - `404` (uncommitted session) or empty `exchanges` -> `"No saved exchanges yet in this chat."`
  - `503 history_unavailable` -> `"History is currently unavailable."`
  - `400 invalid_cursor` -> `"History cursor expired. Run /history again."`

### 3.5 Open: `POST /sessions/{id}/rename` Coverage

`h-ui-dev` approved label-only `/rename` for the initial build and is taking the server-side rename alternative to the operator:

- **Current approved design:** `/rename <Name>` updates only the owner-private Unicode display label while keeping the opaque `hui-<nonce>` `conversation_id` unchanged (works before first commit, allows spaces/Unicode, zero server-side key churn).
- **Alternative (calling `POST /api/v1/sessions/{id}/rename` to move a committed transcript to a fresh `conversation_id` key):** Carrying server-side transcript key moves adds material complexity for no Telegram UX gain:
  1. **Atomic index remap:** `h-ui` must atomically remap `old_id -> new_id` across active selection, pending menus, and persisted state.
  2. **Uncertain move reconciliation:** If the HTTP response to `POST /sessions/{id}/rename` is lost, neither old nor new key is confirmed without probing both and reconciling state.
  3. **Stale handles:** Any cached `run_id` / `CheckRunStatus` / pending confirmation referencing the old `conversation_id` becomes stale.
  4. **Other clients:** Moving a transcript key on disk breaks any external CLI or companion client referencing the previous `conversation_id` (`docs/serve.md`: *"Coordinate renames with other clients"*).

---

## 4. Turn Lifecycle, Live Rendering, Stop & Error/Uncertain Handling

### 4.1 Turn Lifecycle & Confirmed Keeps (Unchanged from Inventory & Tier 1)

1. **Access & dedup:** `AccessGate` admits only the configured positive private chat (`sender.id == chat.id`, `sender.is_bot` false; unauthorized/group/bot updates dropped silently with zero API calls). `edited_message` is declined silently. For prompts (and `/activity` toggles), `update_id` is claimed and persisted atomically (`0600` under `$XDG_STATE_HOME/h-ui/`) **before** `POST /api/v1/runs`.
2. **Thinking bubble before submit:** Send `typing` + `⏳ <provider> · thinking…` with inline `⏹ Stop` button (`stop:<nonce>`) **before** `POST /api/v1/runs` (preserves HA-Prev order so early Stop aborts pre-launch without `👀`). Refresh `typing` every `4.5 s` off the polling thread.
3. **`👀` Receipt:** Immediately on `TurnAccepted` (HTTP `202` with `run_id`), call `LiveBubble.react_received(prompt_message_id)` off-thread (`retry=False`), **even when Activity is Off**. Never react on commands, buttons, duplicates, busy, rejected, uncertain, or unauthorized messages. Reaction errors never resubmit or disrupt streaming.
4. **Live streaming & Activity:**
   - **No tools or Activity Off:** Single plain-text bubble with bounded O(1) `_BoundedText` tail preview (`edit_interval=1.0 s`), replaced losslessly on completion (split at 4,000 UTF-16 code units on `\n\n` / `\n` / space).
   - **Tools + Activity On:** `M1` renders rolling 12-step HTML-escaped Activity (`🛠 <b>Activity</b> (<code>provider</code>)` — tool **names and states only**, parallel tools matched strictly by `call_id`, ignoring `tool.completed.outcome` and never showing arguments/output); `M2` streams and delivers the plain-text answer separately below.
   - `assistant.delta` appends to the active segment; `assistant.message` replaces the active segment (avoiding duplication on Codex message-only streaming or `delta+message` providers).
5. **Non-blocking `⏹ Stop` & `/cancel`:**
   - Handled immediately on the polling thread (`secrets.compare_digest` + `bubble.owns_message(mid)`): freezes live edits (`bubble.mark_stopping()`), clears inline Stop off-thread, aborts pre-send socket (`SHUT_RDWR`) or posts `POST /api/v1/runs/{id}/cancel` (empty body) asynchronously.
   - `409 finished` on cancel is normal completion winning the race -> continue reading `GET /api/v1/runs/{id}` for the authoritative terminal event.
   - On `run.cancelled`: strip Stop and preserve any streamed partial output with `\n\n⏹ Stopped.` (never recorded as a successful exchange or committed to usage if absent).
6. **Rate-limit & delivery safety:** Split `429` policy (`retry=False` on live edits/reactions/typing with ticker backoff; bounded single `retry_after <= 60 s` retry on final `sendMessage`/`editMessageText`; zero retry on ambiguous network error); swallow `message is not modified`; edit-`400` falls back to one `sendMessage` on finish.

### 4.2 Complete HTTP & Terminal Error / Status Matrix (`6507f4a`)

| Condition | Receipt (`👀`) | Auto-Retry | User-Facing UI Behaviour |
|---|---|---|---|
| **Local busy or `409 busy` on `POST /runs`** | No | No | `"Still working. Use Stop or /cancel before starting another run."` (inline Stop cleared). |
| **`503` on `POST /runs`** (8 s startup timeout, runner unavailable, or stopping) | **No** | **No** | **UNCERTAIN:** `"Run outcome unknown. Check history or workspace before repeating the request."` No one-tap retry button, no `🔍 Check status` (no confirmed `run_id`). |
| **Lost `POST /runs` response** (network drop/timeout) | **No** | **No** | **UNCERTAIN:** same outcome-unknown notice; no `🔍 Check status` (no `run_id`). |
| **`403` (`management_disabled`, `url_not_allowed`, etc.)** | No | No | Startup: safe stderr `"capability disabled"` + **exit `2`**. Runtime (submit/GET/SSE): `"Capability disabled by the backend service."` (stops SSE immediately, zero retry loop). |
| **`401` (`unauthorized`)** | No | No | Startup: safe stderr `"backend authentication failed"` + **exit `2`** (zero secrets). Runtime: `"Backend authentication failed."` (stops SSE immediately, zero retry loop, zero secrets). |
| **`413` (prompt > 64 KiB or JSON > 128 KiB)** | No | No | `"Message is too large for the backend limit (64 KiB)."` |
| **`409` selector conflict (`model_fixed`, `provider_unavailable`, `account_missing`, `account_conflict`)** | No | No | Safe message naming the conflict (`"Model is fixed by the backend…"`, `"Provider is unavailable…"`, etc.) + refresh capabilities snapshot. |
| **`400` / `422` (`invalid_prompt`, `invalid_effort`, `invalid_profile`, etc.)** | No | No | `"Request rejected · <code>"` (safe allowlisted code only). |
| **`410` replay expired on `/events`** | Already sent | Poll `GET` | Automatically polls `GET /api/v1/runs/{id}` until terminal outcome (with bounded consecutive transport-error limit so a dead server exits `uncertain`). |
| **`404` on `/events` or `GET /runs/{id}`** (evicted or server restarted), or **SSE drop + poll timeout** with known `run_id` | Already sent | No | **UNCERTAIN:** outcome-unknown notice + optional single-use **`🔍 Check status`** inline button (calls `GET /api/v1/runs/{id}` once on tap, updating status or showing recovered answer without emitting a duplicate terminal). |
| **`409 finished` on `POST /runs/{id}/cancel`** | Already sent | No | Treat as finished race; follow through to `GET /api/v1/runs/{id}` for authoritative terminal result. |
| **Terminal `run.failed` with `storage_failed`** | Already sent | No | `6507f4a` never sends `response` on `run.failed`: render `"Run failed · storage_failed: <safe message>\n\nCould not save this exchange."` (`has_output=False`, no invented text). Defensively preserve `response` prefixed with `"Could not save this exchange.\n\n"` only if a terminal ever carries one. |
| **Terminal `run.failed` (other error)** | Already sent | No | Discard live draft; render `"Run failed · <code>: <safe message>"` (no raw stack traces/stderr). |
| **Terminal `run.completed` with blank/whitespace text** | Already sent | No | `"Completed without text."` |

---

## 5. `6507f4a` API Support Matrix: Supported vs. Capability-Gated vs. Client-Owned vs. Not Covered

| Feature | API Support (`6507f4a`) | Gating / Ownership |
|---|---|---|
| Prompts (`POST /runs`), SSE streaming (`/events?after=N`), status lookup (`GET /runs/ID`), cancel (`POST /runs/ID/cancel`) | **Supported (always on)** | Core turn loop; `503` uncertain, `409` busy/finished, `410` -> `GET`, `404` uncertain. |
| Multi-provider switching (`provider`), `installed` / `available` / `reason`, `streaming` mode | **Supported & capability-gated** | Driven by `capabilities.providers`; only `installed && available` selectable. |
| Per-turn `model` (`fixed`, `allowed`, `preferences`) | **Supported & capability-gated** | Fixed = read-only; `allowed=[]` = hidden; `allowed=null` = suggestions + `/model <name>`. |
| Per-turn `effort` (`efforts[]` starting with `""`) | **Supported & capability-gated** | Driven by `capabilities.providers[cli].efforts`; `None` omits, `""` = CLI default. |
| Per-turn `history_turns` (`0..64`) + `/recall` toggle | **Supported & capability-gated** | Bounded by `capabilities.limits.history.turns` (`default: 3`, `max: 64`). |
| `profile` & `account` discovery (`providers[].profiles/accounts`, `GET /profiles`, `GET /accounts`) | **Supported & capability-gated (read-only in pass 1)** | Read-only display in `/settings` when capabilities allow (confirmed by `h-ui-dev`); `/profile` and `/account` switching omitted from pass 1. |
| Host settings display (`skip_permissions`, `mcp_injection`, `capture`, `idle_compaction`, `claude_tools`, `local_endpoint`, `startup_profile`) | **Supported (always on)** | Read-only display in `/settings` from `capabilities.settings`. |
| Multi-session `conversation_id`, `DELETE /sessions/ID`, `POST /sessions/ID/fork`, `GET /sessions/ID/history?limit=&before=` | **Supported (always on)** | Wired to `/sessions`, `/new`, `/delete`, `/fork`, `/history` (`POST /sessions/ID/rename` deferred — see §3.5). |
| Terminal `usage` & `usage_is_incomplete` | **Supported (per-run field)** | **Client-owned aggregation** for cumulative per-CLI `/usage` session totals. |
| Owner-bound private session index & friendly display labels (`/rename <Name>`, `Chat N`) | **Not in server contract** | **Client-owned** in `0600` state file (fresh `Chat 1` with random `hui-<nonce>`; never auto-imports `capabilities.session` or lists scope-wide `GET /sessions`). |
| Per-chat authorization (`AccessGate`), persisted `update_id` dedup, `/activity` toggle, keyboard hide/show | **Not in server contract** | **Client-owned** (`docs/serve.md`: no per-chat auth, no submission dedup, no client prefs). |
| Per-turn `history_budget_bytes` & `history_age` | **Supported by API** | Defaults & active values shown in `/settings` (`SetHistoryBudget` / `SetHistoryAge` supported in controller); kept off main keyboard to stay compact. |
| Management groups (`--manage`: `accounts` prepare/status, `probe`, `mcp`, `log`, local-consent `host` jobs) | **Capability-gated (`403` when disabled)** | **Deferred, operator decision** (confirmed by `h-ui-dev`): zero privileged controls in the initial build (read-only group summary in `/settings` only). |
| Host-only ops (`account.login`, `tui`, `native.fork`, `native.resume`, `install`, `serve` flags, raw vendor flags) | **Not covered by HTTP API** | Local host terminal only (per `capabilities.management.host_only`). |
| Concurrent runs across chats / queuing | **Not covered (1 job/server)** | Server runs one job at a time; second request gets `409 busy`. |
| Voice (Piper Bryce), attachments, group chats, off-loopback TLS, office/`h-mesh` | **Not covered / out of scope** | Loopback HTTP text-only standalone `h-agent` client. |

---

## 6. Surface <-> Controller Boundary (Aligned with `h-ui-core`)

Aligned verbatim with `docs/DESIGN-greenfield.md` (single `h-agent` adapter + thin controller/state + Telegram surface, zero office/mesh abstractions):

- **Snapshots (`ChatSnapshot`):**
  - `chat_id: str`, `revision: int`, `startup_session: str`, `default_provider: str`
  - `providers: tuple[ProviderInfo, ...]` (`name`, `installed`, `available`, `reason`, `streaming`, `efforts: tuple[str, ...]` starting with `""`, `model_fixed`, `model_allowed`, `model_preferences`, `accounts`, `profiles`)
  - `settings: HostSettings` (`skip_permissions`, `mcp_injection`, `capture`, `idle_compaction`, `claude_tools`, `local_endpoint`, `startup_profile`)
  - `history_limits: HistoryLimits` (`turns_default`, `turns_max`, `budget_bytes_default`, `budget_bytes_max`, `age_seconds_default`, `age_seconds_max`)
  - `selected_provider: str | None`, `active_session: SessionRef | None` (`id`, `label`, `committed`, `missing`), `sessions_count: int`
  - `tuning`: `model: str | None`, `effort: str | None` (`""` = CLI default, `None` = omit), `history_turns: int | None` (`0` = recall off, `None` = inherit), `history_budget_bytes: int | None`, `history_age: str | None`, `account: str | None`, `profile: str | None`
  - `activity_enabled: bool`, `active_turn_id: str | None`, `effective_actions: frozenset[str]`
- **Intents (synchronous on per-chat FIFO worker except `CancelTurn` which runs immediately on polling thread; all mutations carry `dedup_key` and confirmed menu actions bind `(owner, session_id, revision)`):**
  - `GetSnapshot(chat_id)` -> `ChatSnapshot`
  - `SubmitPrompt(chat_id, text, dedup_key)` -> `turn_id | None` (`prompt_ref` stays strictly on the Telegram surface keyed by `turn_id`, never on wire or in core)
  - `CancelTurn(chat_id, turn_id)` -> `bool`, `CheckRunStatus(chat_id, turn_id)` -> `StatusCheckResult` (never emits a second `TurnTerminal`)
  - `SelectProvider(chat_id, provider, dedup_key)` -> `ChatSnapshot` (retains all history overrides; clears CLI-specific tuning)
  - `SetModel`, `SetEffort`, `SetMemory(chat_id, history_turns, dedup_key)`, `SetHistoryBudget(chat_id, history_budget_bytes, dedup_key)` *(optional advanced)*, `SetHistoryAge(chat_id, history_age, dedup_key)` *(optional advanced)*, `SetActivity` -> `ChatSnapshot` *(no `/profile` or `/account` switching in pass 1; `/settings` displays discovered profiles/accounts read-only)*
  - `ListSessions(chat_id)` -> `tuple[SessionRef, ...]`, `NewSession(chat_id, dedup_key)` -> `ChatSnapshot`, `SelectSession(chat_id, session_id, dedup_key)` -> `ChatSnapshot`, `RenameSession(chat_id, session_id, label, dedup_key, *, confirmed=False, expected_revision=None)` -> `ChatSnapshot`, `ForkSession(chat_id, session_id, dedup_key)` -> `ChatSnapshot`, `DeleteSession(chat_id, session_id, dedup_key, *, confirmed=False, expected_revision=None)` -> `ChatSnapshot`
  - `GetHistory(chat_id, session_id, *, limit=5, before=None)` -> `HistoryPage`
  - `GetUsage(chat_id)` -> `UsageSnapshot`, `Shutdown(timeout_s=3.0)`
- **UiEvents (emitted non-blockingly into per-chat FIFO event worker):**
  - `TurnStarted(chat_id, turn_id, provider, cancellable)`, `TurnAccepted(chat_id, turn_id, run_id)`, `TurnBusy(chat_id, turn_id)`, `TurnRejected(chat_id, turn_id, reason_code, message)`, `TurnStopping(chat_id, turn_id)`, `TurnProgress(chat_id, turn_id, kind, call_id, name, state, outcome=None)` (`outcome` optional on tool completion, ignored in Telegram Activity rendering), `TurnTextDelta(chat_id, turn_id, segment_id, delta)`, `TurnTextReplace(chat_id, turn_id, segment_id, text)`, `TurnTerminal(chat_id, turn_id, outcome, final_text, error_code, error_message, storage_failed, can_check_status)`, `StateChanged(chat_id, snapshot)`.
- **Worker isolation:** Polling thread handles only `AccessGate`, `edited_message` decline, and immediate `CancelTurn` / `bubble.mark_stopping()`. All other commands and events run on per-chat FIFO workers so slow Telegram HTTP never stalls Stop or SSE reads.

---

## 7. Selective Cherry-Pick vs. Rewrite Plan (`archive/rich-standalone` -> Lean Greenfield)

| Piece | Source | Plan | Reason |
|---|---|---|---|
| `telegram/{api,access,bubble}.py` | Already on `h-sync-lean` | **Keep as-is** | Already lean, zero office/core deps, fully tested (`28` tests). |
| Keyboard builder, picker helper, `/usage` & `/status` formatters | `archive/rich-standalone:telegram/keyboard.py` | **Rewrite simpler (~250 LOC)** | Strip all `h-mesh`/office labels, callbacks, board/alert/overview formatters; keep `CLI_LABELS`, `PAGE_SIZE=7`, `build_keyboard`, `build_commands`, `build_picker`, `parse_command`, `format_status`, `format_usage`, `memory_choices`, plus add `format_history` and `6507f4a` `reason` labels. |
| Surface controller wiring | `archive/rich-standalone:telegram/surface.py` (1,968 LOC) | **Rewrite simpler (~450 LOC)** | Remove ~1,400 LOC of office wizards, `@agent` routing, alerts, hire/retire/broadcast/lifecycle; keep clean per-chat command/event FIFO workers, single-use picker/confirm state, turn rendering, `/history`, `/fork`, `🔍 Check status`. |
| `telegram_fixed` (`h-sync-lean`) | `h-sync-lean` | **Keep completely untouched** | Verified, pinned launch target for `h-agent serve --client telegram` in `6507f4a`. Greenfield full client lives in a new module (`h_ui.surfaces.telegram`); switching `CLIENT_MODULE` is a separate later handoff arranged by `h-ui-dev` with `h-agent-dev`. |

---

## 8. Settled Decisions & Remaining Open Items

### Settled by `h-ui-dev` (Aligned with `docs/DESIGN-greenfield.md`)
1. **New module (`h_ui.surfaces.telegram`); `telegram_fixed` untouched:** The full greenfield client gets its own module; `h_ui.surfaces.telegram_fixed` stays untouched until a separate `CLIENT_MODULE` handoff after passing against `6507f4a`.
2. **Fresh local `Chat 1` (`hui-<nonce>`), never auto-import `capabilities.session`:** Owner-boundary isolation stands; Telegram never automatically imports or exposes the host startup transcript.
3. **Pass 1 omits `/profile` and `/account` switching:** `/settings` displays discovered profiles and accounts read-only from `GET /profiles` and `GET /accounts` when capabilities allow.
4. **Label-only `/rename` (confirmed):** Updates only the owner-private Unicode label, preserving `conversation_id`.

### Remaining Open Operator Decisions
1. **`POST /sessions/{id}/rename` coverage (§3.5):** Whether server-side transcript key move is ever wanted given atomic remap, uncertain-move reconciliation, stale-handle, and cross-client costs.
2. **Privileged `--manage` groups:** Confirmed deferred (`accounts` prepare/status, `probe`, `mcp`, `log`, local-consent `host` jobs) pending operator decision; zero privileged controls in the initial build.
