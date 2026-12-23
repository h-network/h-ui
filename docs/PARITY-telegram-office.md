# `h-mesh` Telegram Office Client Parity Assessment

**Scope:** Evaluates whether `h-ui` office v2 (`h_ui.surfaces.telegram_office` + `h_ui.office` on `origin/h-ui-core/office-v2` @ `adaf690`) can replace both legacy `h-mesh` Telegram clients (`h-mesh` `develop` @ `5034098`):
- **Legacy tmux client (`L-Tmux`):** `clients/telegram/bot.py` (`legacy_tmux_bot.py`, 4,049 lines) — tmux-era bot using REST envelopes, `ReplyPusher`, `AlertPusher`, WebSocket `:8081` `/session` pane tail, and cloud TTS.
- **Legacy headless client (`L-Head`):** `clients/telegram_headless/*` (`bot.py`, `streaming.py`, `mesh_api.py`, `tg_api.py`) — headless/openshell-only bot using AG-UI 1.0 SSE streaming and REST v2 attachments/boards/usage.
- **Launcher & pairing glue:** `services/telegram_hui.py` and `services/telegram_pairing.py`.

---

## Executive Verdict

**Can `h_ui.surfaces.telegram_office` (`adaf690`) replace both legacy clients, tmux included?**

**Yes for core daily operation (including tmux chat, activity, presence, alerts, usage, boards, tickets, lifecycle, hire, retire, broadcast, dead letters, local voice replies, and headless/openshell live turns), with four concrete cutover items to resolve first:**

1. **Launcher / env mismatches in `services/telegram_hui.py` (must fix before cutover):**
   - `telegram_hui.py` does not pass `TELEGRAM_VOICE_HELPER` / `TELEGRAM_VOICE_DIR` through its allowlist (blocking local voice replies under `TELEGRAM_MODE=hui`).
   - `NO_ALERT_PUSH=1` is silently ignored because `telegram_hui.py` encodes it by omitting `TELEGRAM_ALERT_CHAT_IDS`, while `telegram_office` ignores `TELEGRAM_ALERT_CHAT_IDS` and always pushes alerts to the paired chat.
   - `telegram_hui.py` allows comma-separated multi-chat `TELEGRAM_ALLOWED_CHAT_IDS` and `https://` loopback `TELEGRAM_API_BASE`, whereas `telegram_office` exits `2` on more than one chat ID or non-`http://` loopback `TELEGRAM_API_BASE`.
2. **Attachments (inbound photo/document and outbound `send-file` -> `sendDocument`):** Supported by `L-Tmux` (both directions) and `L-Head` (inbound), currently stubbed/ignored in `telegram_office`. All required REST v2 endpoints already exist; closing this is purely `h-ui` work.
3. **Sending to a `paused` tmux agent:** `telegram_office` refuses prompts to paused agents locally (`controller._authorize`), whereas `L-Tmux` allowed queueing into ingress while paused. Confirm whether strict refusal is desired or whether paused tmux sends should queue with a notice.
4. **Intentionally dropped tmux-only terminal powers (`/watch` WS pane tail and `/run` raw `Command` injection):** Neither is possible over REST v2 by design. Operators relying on live terminal tailing or raw CLI slash commands (`/clear`, `/compact`) must use tmux directly (or `h-mesh` must add dedicated, non-raw REST endpoints).

Everything else in `L-Tmux` and `L-Head` is either already covered or strictly improved in `telegram_office` (single-use confirmations, typed-name retirement, idempotency keys, lost-`202` recovery, 410 snapshot resync, restart-persistent deduplication, per-chat isolation, no `--insecure`, no cloud TTS, and unified tmux + headless + openshell support in one bot).

---

## 1. Feature Parity Matrix

Status key for **`New` (`telegram_office` @ `adaf690`)**:
- **covered** — equivalent or stronger behaviour implemented and verified offline.
- **partial** — core capability works, with a documented gap or behavioural difference.
- **missing** — present in legacy client(s), not yet implemented in `telegram_office`.
- **intentionally dropped** — removed deliberately for security, architecture, or scope policy.

### 1.1 Commands & Persistent Keyboard

| Legacy Feature | Source | Legacy Behaviour | New Status | `telegram_office` (`adaf690`) Equivalent & Notes |
| --- | --- | --- | --- | --- |
| `/start`, `/help` | `L-Head` | Shows active agent and command list (no keyboard). | **covered** | `/start`, `/help`, `❓ Help` — grant-filtered command list + persistent keyboard. |
| `/menu` & persistent keyboard | `L-Tmux` | 6-row sticky `ReplyKeyboardMarkup`: Overview, Add ticket, Lifecycle, Watch, Alerts, Hire, `🎯 Message: <agent>`, Broadcast, Voice toggle, Hide menu, optional `📊 Dashboard`. | **covered** | `/menu` + up to 6-row grant-filtered persistent keyboard (`🎯 Agent`, `📋 Overview`, `🎫 Add ticket`, `⏯ Lifecycle`, `➕ Hire`, `🔔 Alerts`, `📢 Broadcast`, `✨ New chat`, `📊 Usage`, `🛠 Activity · On\|Off`, `❓ Help`, `🙈 Hide menu`). Drops Watch and Dashboard; adds Usage, New chat, Activity, Help. |
| `🙈 Hide menu` | `L-Tmux` | Sends `ReplyKeyboardRemove`; `/menu` restores. | **covered** | `🙈 Hide menu` sends `{"remove_keyboard": True}`; `/menu` restores. |
| `🎯 Message: <agent>` / `/agents` | `L-Tmux`, `L-Head` | `L-Tmux`: 3-column inline picker of tmux agents only. `L-Head`: inline picker of headless/openshell agents only, auto-selects when 1 enrolled. | **covered** | `/agents [name]` & `🎯 Agent: <name>` — unified paginated (`PAGE_SIZE=7`) `<= 64 B` opaque callback picker covering `tmux`, `headless`, and `openshell`, with presence, `paused`, `unverified` markers; auto-selects sole sendable colleague on first pairing. |
| Leading `@agent <text>` override | `L-Tmux` | Anchored to message start; sends one-off prompt to tmux agent without changing sticky target; inline `@word` is plain text. | **covered** | `parse_mention()` + `controller.send(..., agent=target_override)` — anchored start-only, works for tmux and live agents, preserves sticky target. |
| `/status` | `L-Tmux`, `L-Head` | `L-Tmux`: selected agent presence, `since`, `doing[0]`, ingress depth. `L-Head`: presence of all headless/openshell agents + active chat run. | **covered** | `/status` — office name, selected target badge, safe config (`cli`, `provider`, `model`, `effort`, `accounts`), queue depths (`ingress`, `egress`, `dead`), `stalled`/`delivery_unverified` warnings, Activity, active turn + Stop availability. (`doing[0]` is on `/overview`.) |
| `📋 Overview` / `/overview` | `L-Tmux` | Lists all tmux agents with presence icon, state, and `doing[0]` title. | **covered** | `/overview` & `📋 Overview` — lists all colleague agents (`tmux` + live) with presence, `paused`/`unverified`, safe CLI/model/effort summary, and `doing[0]` title when `board_read` is granted. |
| `/board [all]` | `L-Head` | Active agent's board or whole office (`doing`, `todo` up to 10, `hold`, `done` count). | **covered** | `/board [all\|agent]` — same columns, also displays non-null ticket priority and short ID. |
| `🎫 Add ticket` / `/ticket` | `L-Tmux` | Inline agent picker → typed title → typed description (`-` skips with `""`) → Low/Normal/High buttons → `POST /agents/{a}/envelopes` (`AddTicket`), no confirm step. | **covered** | `/ticket [agent]` (`/addticket`) & `🎫 Add ticket` — picker → title → nonblank description (`-` copies title, matching REST v2 `POST /agents/{a}/board`) → Skip/low/normal/high or single-line free-text priority → **single-use confirmation** bound to revision; client-generated 32-hex ID + readback verification; never auto-replays on lost `202`. |
| `⏯ Lifecycle` — Pause / Resume | `L-Tmux` | Agent picker → Pause/Resume buttons → immediate `PauseAgent`/`ResumeAgent` (no confirm), clears markup on tap, offers immediate `↩ Undo` and `📋 Copy name`. | **covered** | `/lifecycle` & `⏯ Lifecycle` — picker → action menu → **single-use confirmation** → `PauseAgent`/`ResumeAgent` with `Idempotency-Key` + `paused` readback verification; `↩ Undo` opens a fresh confirmation (safer than direct undo). Minor delta: no `📋 Copy name` button. |
| `⏯ Lifecycle` — Retire | `L-Tmux` | Agent picker → Retire → exact typed name → immediate `StopAgent` envelope (no second button confirm). | **covered** | `/lifecycle` → `🗑 Retire` (shown only for `snapshot.retirable`, excluding infrastructure, selected, and in-flight targets) → exact case-sensitive raw typed name (no whitespace stripping) → **separate single-use Confirm button** → `DELETE /agents/{agent}` + disappearance readback. |
| `➕ Hire` / `/hire` | `L-Tmux` | Name → free-text `profile` → free-text `provider` → immediate `StartAgent` (`port_type="tmux"`, `cli="claude"`), no confirm; shows `📋 Copy name`. | **partial** | `/hire` & `➕ Hire` — validated name → CLI picker (`claude`/`codex`/`agy`/`grok`) → port picker (`headless`/`openshell`/`tmux`) → discovered provider from `GET /providers` (never free-text URL/token) → optional model/effort (`headless`/`openshell` only) → **single-use confirmation** → `POST /agents`. **Gap:** omits `profile` (no REST discovery exists for host profiles; REST v2 `POST /agents` also has no `account` field) and omits `📋 Copy name` button. |
| `📢 Broadcast` / `/broadcast` | `L-Tmux` | Prompts for text → immediate `POST /agents/all/envelopes` (no audience warning, no confirm). | **covered** | `/broadcast [text]` & `📢 Broadcast` — shows exact message + explicit warning that every registered participant including `host` receives a copy (`host` dead-letters plain messages; delivery may be `partial`; cannot restrict to reviewed roster) → **single-use confirmation** + `Idempotency-Key`. |
| `🔔 Alerts` / `/alerts` | `L-Tmux` | On-demand tail of last 10 alerts (`GET /alerts?limit=1000` sliced) + live `AlertPusher` (`GET /alerts/stream`) for `blocked`, `stalled`, `credential`. | **partial** | `/alerts` & `🔔 Alerts` + live push from `/events/stream` wake-up → paged `GET /alerts` with stable `alert_id` / cursor dedup. **Gap:** `L-Tmux` rendered structured durations/tickets (`unconsumed 5m`, `doing 12m`, `account/cli/status`), whereas `telegram_office` renders compact `kind · agent · ts` only (detail fields omitted). Also ignores `NO_ALERT_PUSH=1`. |
| `/usage` | `L-Head` | `GET /usage` total USD + per-agent USD and `headless_runs`. | **covered** | `/usage` & `📊 Usage` — shows total USD, per-agent cost + input/output token counts + cache counters + run counts, and renders `cost unknown` instead of `$0.0000` for unpriced local models or missing prices. |
| `/new` & `/forget` | `L-Head` | Increments local thread generation + best-effort `DELETE /agents/{agent}/contexts/{prior_context}`; refuses while run active. | **partial** | `/new`, `/forget`, `✨ New chat` — single-use confirmed local `payload.context` rotation on eligible `headless`/`openshell` targets (`can_new=True`, hidden on `tmux`); `/forget` explicitly warns previous server memory is not deleted. **Difference:** does not call `DELETE /agents/{agent}/contexts/{context}` (intentionally deferred so server history is never destroyed without separate consent). |
| `/cancel` & inline `⏹ Stop` | `L-Head` | Cancels active AG-UI run via socket shutdown + async `POST /agents/{agent}/runs/{stream_id}/cancel`; `/cancel` also aborts pending flows in `L-Tmux`. | **covered** | On live (`headless`/`openshell`) turns: non-blocking fast-lane `⏹ Stop` (message-ID verified via `owns_message`) + `/cancel` call `POST /agents/{agent}/runs/{stream_id}/cancel` with server `stream_id`. On `tmux`: `/cancel` dismisses local wait only (no false remote Stop). Also cancels any open wizard/menu. |
| `👁 Watch`, `/watch`, `/unwatch` | `L-Tmux` | Connects WebSocket `:8081` `/session`, sends `{"subscribe":[agent],"mode":"read-only","refresh":true}`, crops ANSI + bottom chrome + spinners, edits message every 2 s up to 600 s or until agent goes idle, inline `⏹ Stop watching`. | **intentionally dropped** | Returns clear dropped notice with zero backend calls. WebSocket `:8081` is outside REST v2; Activity covers tool steps while a turn wait is open. |
| `/run <agent> <cmd>` | `L-Tmux` | Sends raw `Command` envelope pasted directly into tmux pane with trailing newline (unrestricted by default, optional `RUN_ALLOWED_COMMANDS` exact allowlist). | **intentionally dropped** | Returns clear dropped notice. Raw terminal command injection violates the REST v2 client security boundary. |
| `📊 Dashboard` (`MINI_APP_URL`) | `L-Tmux` | Sticky `web_app` button + `setChatMenuButton` when `MINI_APP_URL` set. | **missing** | Deferred until the Web UI supports office mode cleanly. |
| `/delivery`, `/dead`, `/history`, `/accounts` | *(new in v2)* | Not present in either legacy client. | **covered** | Added in `telegram_office`: custody inspection (`/delivery`), dead-letter metadata including `host` (`/dead`), pairing-scoped live context history (`/history`), read-only host & agent account names (`/accounts`). |

### 1.2 Media, Voice & Attachments

| Legacy Feature | Source | Legacy Behaviour | New Status | `telegram_office` (`adaf690`) Equivalent & Notes |
| --- | --- | --- | --- | --- |
| Inbound photos (`message.photo`) | `L-Tmux`, `L-Head` | Downloads largest `PhotoSize`, checks 20 MiB Telegram cap + 10 MiB decoded cap, validates basename/MIME, sends `Attachment` envelope (supports `@agent` in caption in `L-Tmux`; correlates reply in `L-Head`). | **missing** | Replies with `NON_TEXT_STUB` (`Attachments and non-text messages are not supported yet...`). REST v2 `Attachment` envelope already exists. |
| Inbound documents (`message.document`) | `L-Tmux`, `L-Head` | Same pipeline preserving original filename/MIME (up to 10 MiB decoded). | **missing** | Replies with `NON_TEXT_STUB`. |
| Outbound attachments (`office send-file` -> `sendDocument`) | `L-Tmux` | `ReplyPusher._push_attachment` validates closed `Attachment` schema, strict base64, 10 MiB cap, basename/MIME, uploads via `sendDocument` with `"from <agent>: <caption>"`. | **missing** | `controller._mail` ignores `kind != "Message"`, so agent-sent `Attachment` envelopes in the `api` mailbox are silently skipped (never delivered or reported). |
| Inbound voice / audio / video / sticker | `L-Tmux`, `L-Head` | Silently dropped (no text). | **covered** | Replies clearly with `NON_TEXT_STUB` (no silent confusion). |
| Outbound spoken voice replies (`/voice`, `/tts`) | `L-Tmux` | Cloud TTS synthesis (`TELEGRAM_VOICE=1`, `TTS_VOICE`, sticky toggle button, speaks every reply from `ReplyPusher`, sends `record_voice` chat action, MP3 `sendVoice`). | **covered** (improved, with launcher gap) | Optional **local** credential-isolated Python helper (`TELEGRAM_VOICE_HELPER` + `TELEGRAM_VOICE_DIR`, OGG/Opus `sendVoice`, 40 s timeout, 50 MiB cap, `/voice [on\|off]`, text always delivered first, speaks only the first verified reply finishing an open prompt). Cloud TTS intentionally dropped. **Launcher gap:** `telegram_hui.py` does not pass the two voice env vars yet. |

### 1.3 Messaging, Streaming, Notifications & Activity

| Legacy Feature | Source | Legacy Behaviour | New Status | `telegram_office` (`adaf690`) Equivalent & Notes |
| --- | --- | --- | --- | --- |
| `👀` prompt receipt reaction | `L-Tmux` | `setMessageReaction("👀")` after `202`; falls back to `"✅ Sent to <agent>."` if reaction fails, if sticky target differs from default, or if `delivery_unverified`. | **covered** (minor delta) | Best-effort `👀` reaction after validated `202` admission (off polling thread, even with Activity off; never on commands/buttons/errors/duplicates). Thinking bubble already names the target agent (`⏳ <agent> · thinking…`), making invisible sticky routing explicit. Minor delta: does not append inline `delivery_unverified` text on prompt send. |
| Live tool Activity (tmux) | `L-Tmux` | `GET /agents/{agent}/activity` tail seed + `GET /agents/{agent}/activity/stream` SSE, HTML rolling 20-step `ActivityRender` showing `input`, `tool` name, `output`; finalized by `ReplyPusher` (by `(chat, agent)` key — racy on overlap) or 300 s deadline. | **covered** | `LiveBubble` rolling 12-step HTML Activity (`M1`, tool names only — never args/commands/output), opened only while a tmux wait is open, persisted `/activity [on\|off]` toggle, cleanly closed on first verified reply / supersession / 120 s timeout / `/cancel` / shutdown. |
| Live text streaming (headless / openshell) | `L-Head` | Opens `POST /agents/{agent}/ag-ui` SSE, edits message every 0.8 s with active tool names + streaming text deltas (`TEXT_MESSAGE_CONTENT`), finalizes from `RUN_FINISHED`. | **partial** | Uses resumable envelope admission + `GET /agents/{agent}/runs/stream?stream_id=...` for tool-name Activity + terminal outcome, with final answer strictly from verified mailbox (`GET /agents/api/messages`). **Gap:** does not render live `assistant.delta`/`assistant.message` text previews before mailbox arrival (intentional safety against unverified draft promotion, though users see `⏳ thinking` + tools until final reply). |
| Long message splitting | `L-Head` | Splits at 4,096 Python chars (`\n\n` → `\n` → space → hard). `L-Tmux` did not split. | **covered** | Lossless UTF-16 code-unit splitting at 4,000 units (handles emoji/surrogate pairs safely without Telegram `MESSAGE_TOO_LONG`). |
| Reply delivery & late/unsolicited messages | `L-Tmux` | `ReplyPusher` polls `GET /agents/telegram/messages` every 1 s, pushes every message as `<agent>: <text>`. No correlation to open turns. | **covered** | `/events/stream` wake-up + periodic reconcile drains `GET /agents/api/messages`; first verified `in_reply_to == stream_id` reply finishes the open thinking bubble; all subsequent, post-timeout, uncorrelated, and unsolicited replies post as standalone `<agent>: <text>` messages. |
| Live watchdog alert push & `NO_ALERT_PUSH` | `L-Tmux` | `AlertPusher` consumes `/alerts/stream` unless `NO_ALERT_PUSH=1`. | **partial** | Pushes live alerts when `alerts` grant is present. **Gap:** no env or command knob to honour `NO_ALERT_PUSH=1` / disable alert push while keeping on-demand `/alerts`. |
| Copy-name inline button (`copy_text`) | `L-Tmux` | Offered `📋 Copy name` after Pause/Resume and Hire. | **missing** | Minor UX convenience omitted in `telegram_office`. |

### 1.4 Access Control, Pairing, Concurrency, Error Text & CLI Modes

| Legacy Feature | Source | Legacy Behaviour | New Status | `telegram_office` (`adaf690`) Equivalent & Notes |
| --- | --- | --- | --- | --- |
| Fail-closed chat allowlist | `L-Tmux`, `L-Head` | `L-Tmux`: single `TELEGRAM_CHAT_ID` (string match, allows negative/group IDs if configured). `L-Head`: comma-separated `TELEGRAM_ALLOWED_CHAT_IDS` (allows multiple + negative/group IDs). Both drop unauthorized updates silently. | **covered** (stricter) | `AccessGate` enforces single positive private chat ID (`chat.type == "private"`, `sender.id == chat.id`, `not sender.is_bot`). Group chats and multi-chat lists are intentionally rejected. |
| Single-decision update routing & `allowed_updates` | `L-Tmux` | `ALLOWED_UPDATE_TYPES = ("message", "edited_message", "callback_query")`; refuses multi-type malformed updates; unbinds raw update; asserts `allowed_updates` on every `getUpdates`. | **covered** | Identical structural invariant in `h_ui.surfaces.telegram.access` + `api.py`. |
| `edited_message` handling | `L-Tmux` | Declines edits; notifies operator only if a multi-step flow is open. | **covered** (minor delta) | Silently ignores `edited_message` so edits never trigger sends or wizard inputs (no mid-wizard reminder message). |
| Restart-persistent update dedup & state | `L-Tmux`, `L-Head` | Neither persisted `update_id` dedup; `L-Tmux` persisted separate cursor files (`telegram.cursor.json`, `.alerts.json`) non-atomically; acknowledged Telegram offset before handling. | **covered** (stronger) | Private `0700` dir + atomic `0600` symlink-refusing checkpoint persisting bounded `update_id` claims, independent cursors, send journal, incoming stream IDs, sticky target, Activity preference, and local contexts. |
| Confirmation & double-tap safety | `L-Tmux` | Cleared markup before Pause/Resume; no confirmation on AddTicket, Pause/Resume, Hire, Broadcast; no monotonic expiry; bare `callback_data` could exceed 64 B for 63-char agent names (`lret:<63>` = 68 B). | **covered** (stronger) | Every write requires fresh single-use confirmation bound to owner, message ID, revision, target, payload, and 120 s monotonic timeout, burned before I/O; all callbacks are opaque `<= 64 B` nonces; Stop callbacks verify `LiveBubble.owns_message(message_id)`. |
| Error text & secret scrubbing | `L-Tmux`, `L-Head` | `L-Tmux` echoed raw `resp.get('detail')` and Telegram `description` directly to chat. `L-Head` scrubbed tokens before sending `❌ <detail>`. | **covered** (stronger) | `OfficeError` emits fixed client-authored safe messages only — never raw HTTP `detail`, tracebacks, URLs, tokens, or tool arguments. |
| TLS policy (`--insecure`, `--allow-plaintext`) | `L-Tmux`, `L-Head` | `L-Tmux` offered `--insecure` / `H_MESH_INSECURE=1`; `L-Head` offered `--allow-plaintext` / `H_MESH_ALLOW_PLAINTEXT=1`. | **intentionally dropped** | Strict TLS with hostname verification + optional pinned `BACKEND_CA_FILE` off loopback; plaintext `http://` restricted strictly to literal loopback (`127.0.0.1`, `::1`, `localhost`). |
| Participant enrolment (`enrol()` / `as: "telegram"`) | `L-Tmux` | Called `StartAgent(port_type="api", agent="telegram")` on startup and sent envelopes with `"as": "telegram"`. | **intentionally dropped** | Uses built-in `api` mailbox (omits `as`) because published doors require signed `kid`/`sig` envelopes for `as`. Requires exclusive operator pairing of the `api` mailbox. |
| Pairing flow (`telegram_pairing.py`) | `h-mesh` | Pre-launch CLI checks no live `telegram_*` pidfile, verifies token via `getMe`, polls `getUpdates` for `/start <nonce>` (or `--chat-id`), writes `TELEGRAM_MODE=hui` env (`0600`). | **covered** | Pairing intentionally stays in `h-mesh`; `telegram_office` stays env-only and enforces a local exclusive file lease (`PollerLease`) keyed by non-secret bot ID. |
| Dry-run & CLI one-shot flags (`--dry-run`, `--prompt`, `--status`, `--menu`) | `L-Tmux` | Built into `bot.py` CLI flags. | **intentionally dropped** | `telegram_office` is strictly env-only (`sys.argv` ignored); offline verification uses `tools/demo_telegram_office.py` and `python3 -m tools.run_tests`. |
| Logging verbosity (`H_MESH_LOG_LEVEL`) | `L-Tmux` | Configurable log level via env. | **missing** | `telegram_office` logs only fatal/startup errors to stderr (no structured debug toggle). |

---

## 2. End-to-End `tmux` Story in `telegram_office` (`adaf690`)

### 2.1 Complete Lifecycle of a `tmux` Interaction

1. **Discovery & Capability Gate (`h_ui/office/contract.py`):**
   - On startup (with 30 s jittered retry for transient failures), `Adapter.discover(startup=True)` validates `GET /health`, `GET /whoami`, `GET /capabilities`, and `GET /agents` (capturing the first pre-snapshot `events_cursor`).
   - A `tmux` colleague agent gets `can_send=True` only when `target_grants_by_port_type["tmux"]` includes `submit`, caller kinds permit `Message`, office grants include `messages_feed` + `deliveries`, and the agent's `envelope` path advertises `status_lookup == "delivery"`.
   - `can_activity=True` additionally requires target grant `activity_stream` and `envelope.supports_activity == True`.
   - `can_new`, `can_cancel`, and `can_history` are all `False` for `tmux` agents — so `✨ New chat`, `/new`, `/forget`, `/history`, and the inline `⏹ Stop` button are strictly hidden.

2. **Sending a Prompt (`Controller.send` -> `_sender` -> `_submit`):**
   - Plain text (or leading `@agent <text>`) is deduplicated by `update_id`, validated against `limits.envelope_bytes` (capped at 1 MiB using Python's ASCII-escaped JSON serialization), and assigned a fresh local `turn_id` and 32-hex `Idempotency-Key`.
   - **Paused-target guard:** `Controller._authorize` currently refuses sends when `agent.paused` is `True` (`"This office action is unavailable."`) — it does **not** queue into a paused agent's ingress.
   - **Pre-send thinking bubble:** `Event("thinking")` opens `⏳ <agent> · thinking…` via `LiveBubble` with **`stop_data=None`** (no Stop button). `OfficeStartGate` lets the thinking bubble render before the HTTP POST starts.
   - **Activity tail seed:** When `activity_enabled` is `On` and `can_activity` is `True`, `_submit` pages `GET /agents/{agent}/activity` to its true tail before posting so prior tool events are not replayed.
   - **Admission:** `POST /agents/{agent}/envelopes` with `{"text": "..."}` (omitting `as`) and `Idempotency-Key`.
     - On `202 {stream_id, correlation_id}`: persists admission, emits `Event("accepted")` → best-effort `👀` reaction on the user's prompt message (even if Activity is `Off`), starts the 120 s local wait deadline, and opens `GET /agents/{agent}/activity/stream`.
     - On **lost `202` / timeout / 5xx**: marks turn `uncertain` (never auto-resubmits), closes the thinking bubble with `"Admission uncertain. Do not send again with a new key."`, and offers one single-use **`🔁 Retry safely (same key)`** button reusing the exact frozen bytes and original `Idempotency-Key` within 23 hours (lost on restart).
     - On **`409` reservation conflict**: removes retry, preserves uncertainty (`"Send key conflict or unresolved admission. Check the office before sending again."`), never rotates keys.

3. **Live Activity While Waiting (`Controller._activity`):**
   - Reads `GET /agents/{agent}/activity/stream` only while this tmux turn is the active wait.
   - Renders only `kind == "tool"` records with validated tool names (`[a-zA-Z0-9._:-]{1,80}`) into the rolling 12-step HTML Activity bubble (`M1`). Ignores `input` and `output` records and never invents call IDs, arguments, or completion states.
   - Closes the SSE watcher immediately on first verified reply, supersession, 120 s timeout, `/cancel`, `/activity off`, or shutdown.

4. **Ordered Follow-Ups & Supersession:**
   - If the active wait is a `tmux` turn and the user sends another prompt to a `tmux` agent:
     - The controller accepts the new prompt immediately (FIFO worker queue), closes the prior thinking bubble locally with **`"Superseded. Later replies will appear separately."`**, aborts the prior Activity watcher, opens a fresh thinking bubble for the new turn, and moves Activity observation to the newest wait.
     - Both prompts keep independent `Idempotency-Key`s and independent `👀` receipts; a late `202` for the first prompt still reacts on the first prompt message without hijacking the newer bubble.
   - **Live/tmux cross-overlap rule:** If either the active wait or the new prompt targets a `headless`/`openshell` agent, overlap is rejected (`"A live turn is still active. Wait for its outcome."`) without a receipt or second submission.

5. **Replies — Verified First Reply, Late Replies, Uncorrelated Replies & Never-Replying Agents:**
   - `/events/stream` `message` frames wake `_reconcile`, which drains `GET /agents/api/messages` (the sole authority for full text and validated `in_reply_to`; `/messages` feed text is truncated at 16,384 chars and never trusted for answers).
   - **First verified reply (`in_reply_to == stream_id` and `l2.source == agent` while turn is active):** finishes the open thinking bubble with `<agent>: <text>` (split losslessly at 4,000 UTF-16 units) and, if local voice is configured and enabled, queues TTS after text delivery succeeds.
   - **Second/later replies for the same `stream_id`, replies after 120 s timeout, replies after supersession/dismissal, uncorrelated replies (tmux agent replied without `--reply-to`), and unsolicited messages:** each posts as a **new standalone plain-text message** (`<agent>: <text>`), never editing an earlier bubble and staying silent on voice.
   - **Never-replying agent / delivery failure:** `_reconcile` periodically polls `GET /deliveries/{stream_id}` (`2 s` → `30 s` backoff). If custody transitions to `failed`, the wait ends immediately with `"Delivery failed."`. At **120 s**, the wait closes calmly with `"Stopped waiting. Delivery: <state>. Later replies appear separately."` — never marking an in-progress tmux run as failed and never resubmitting.
   - **Caveat on uncorrelated tmux replies:** If a tmux agent replies without `--reply-to <stream_id>`, the reply still reaches the user immediately as a standalone message, but the open thinking bubble stays open until the 120 s timeout or `/cancel`.

6. **Cancel (`/cancel`) on `tmux`:**
   - There is no remote cancel button. `/cancel` calls `controller.dismiss()`, which closes only the local thinking bubble and Activity watcher (`"Stopped waiting locally. The agent may still reply."`) without claiming the agent stopped.

7. **Pause / Resume & `delivery_unverified`:**
   - `/lifecycle` → pick agent → `⏸ Pause` / `▶️ Resume` → single-use confirmation (120 s expiry, bound to revision) → `POST /agents/host/envelopes` (`PauseAgent` / `ResumeAgent`) with fresh `Idempotency-Key` → polls `GET /agents` for readback verification (`paused` flag) → offers `↩ Undo` opening a new confirmation.
   - `delivery_unverified` from `GET /agents` and `GET /agents/{agent}` appears as an `unverified` tag in `/agents`, `/overview`, and `/status` (`Warning: delivery unverified`), and `confirmation: unverified` appears in `/delivery`.

### 2.2 What Is NOT Possible for `tmux` Through REST v2 Today

| Capability | Why Not Possible Over REST v2 |
| --- | --- |
| Live terminal screen tail (`/watch`) | REST v2 has no pane-capture endpoint; `L-Tmux` used the separate WebSocket `:8081` `/session` door (`capture-pane`). |
| Raw keystroke / CLI slash-command injection (`/run <agent> /clear`) | REST v2 intentionally does not expose `Command` envelopes to external clients. |
| Remote stop / interrupt (`Ctrl-C` / `Esc`) on a stuck `tmux` turn | `POST /agents/{agent}/runs/{id}/cancel` returns `400` for `tmux` (valid for `headless`/`openshell` only). |
| Thread / conversation reset (`/new`) on `tmux` | `tmux` agents advertise `supports_new_session=false` and have one persistent terminal session. |
| Conversation history (`/history`) on `tmux` | `tmux` agents advertise `supports_history=false` and do not record structured context turns. |
| Hiring with a discovered host `profile` or named `account` | `GET /providers` returns model endpoints only; `POST /agents` accepts free-text `profile` (no REST list of profiles) and has no `account` field despite `GET /capabilities` exposing read-only `accounts`. |
| Dedicated unsigned participant mailbox (`as: "telegram"`) on a published door | Published doors require signed (`kid`/`sig`) envelopes for `as`; without signing keys, the client shares the built-in `api` mailbox. |
| Lead-only `doing_duration` / `todo_duration` watchdog alerts | Watchdog pastes those directly into the lead's tmux pane and never writes them to `/alerts`. |

---

## 3. Ranked Gap List & Cutover Recommendation

Ranked by operational impact on replacing both legacy clients (`P0` = cutover blocker, `P1` = high-value parity gap, `P2` = polish/nice-to-have, `Drop` = intentionally not ported).

| Rank | Gap | Effort | Risk | Owner / Exact API Ask | Recommendation |
| --- | --- | --- | --- | --- | --- |
| **P0-1** | **`telegram_hui.py` launcher env mismatches** (missing `TELEGRAM_VOICE_HELPER`/`TELEGRAM_VOICE_DIR` passthrough; `NO_ALERT_PUSH=1` silently ignored; multi-chat `TELEGRAM_ALLOWED_CHAT_IDS` accepted by launcher then exit-2 by child; `https://` loopback `TELEGRAM_API_BASE` mismatch) | **S** | **High** (voice broken via launcher, `NO_ALERT_PUSH=1` broken, confusing exit 2 on multi-ID) | **`h-mesh` (`telegram_hui.py`) + `h-ui` (`telegram_office`)** — see §4 exact contract diff. | **Close now (before cutover).** |
| **P0-2** | **Inbound & outbound `Attachment` support** (photos/documents → `POST /agents/{a}/envelopes` `kind="Attachment"`, and agent `office send-file` `Attachment` in mailbox → `sendDocument`) | **M** | **Med** (both legacy bots support inbound files; `L-Tmux` supports outbound `send-file`; today `telegram_office` silently drops outbound attachments in `_mail`!) | **`h-ui` only** (no `h-mesh` API change — REST v2 already supports `Attachment` in both directions; enforce 10 MiB decoded cap, closed schema, basename/MIME validation, safe error on reject). | **Close now** (at minimum stop silently swallowing outbound `Attachment` entries, and restore bidirectional file transfer). |
| **P1-3** | **Sending to a `paused` `tmux` agent refused vs queued** (`controller._authorize` rejects `a.paused` while `DESIGN-telegram-office.md` §5 says show paused destination as queueing) | **S** | **Low–Med** (operators used to queueing prompts for paused tmux agents get `"This office action is unavailable."`) | **`h-ui` only** — either allow queueing to paused `tmux` with explicit `"Agent is paused; message queued"` notice, or explicitly affirm refusal and update `DESIGN-telegram-office.md` §5. | **Decide & align now.** |
| **P1-4** | **Richer `/alerts` detail rendering** (`blocked` unconsumed minutes, `stalled` ticket title + doing age, `credential` account/cli/status) | **S** | **Low** (`telegram_office` currently shows `kind · agent · ts` only, losing actionable context `L-Tmux` showed) | **`h-ui` only** — `GET /alerts` already returns those safe structured fields in `0aa1b120`; parse bounded safe scalars in `contract.py` + `keyboard.py`. | **Close now.** |
| **P1-5** | **Live streaming text previews on `headless` / `openshell`** (`assistant.delta` / `assistant.message` from `GET /agents/{a}/runs/stream`) | **M** | **Med** (perceived latency regression vs `L-Head` on long headless replies, though final answer must remain strictly mailbox-authoritative) | **`h-ui` only** — `/agents/{agent}/runs/stream` already emits `assistant.delta` and `assistant.message`; feed into `LiveBubble` preview while keeping mailbox-only finalization. | **Close soon (post-cutover or wave 2).** |
| **P1-6** | **Dedicated signed participant mailbox (or coop-scoped operator mailbox)** instead of sharing the built-in `api` mailbox | **M** | **Med** (if another tool uses `api` mailbox in the same office, unsolicited replies or competing reads can collide) | **`h-mesh` API ask:** Either provision a signing keypair (`H_UI_SIGNING_KEY_FILE` + `H_UI_SIGNING_KID` + `H_UI_OFFICE_PARTICIPANT=telegram`) from `telegram_hui.py`, OR allow an operator-bound mailbox alias without per-request signing on loopback. | **Ask `h-mesh` for production multi-client offices; acceptable on single-operator loopback today.** |
| **P2-7** | **Read-only tmux pane snapshot (optional replacement for `/watch`)** | **S** (client) / **M** (`h-mesh`) | **Low** (most operators use tmux directly; Activity already shows tool names) | **`h-mesh` API ask (only if operator wants it):** `GET /agents/{agent}/pane?lines=20` gated on `terminal_watch`, returning sanitized ANSI-stripped plain text (no WS `:8081`, no input). | **Skip / defer unless operator asks.** |
| **P2-8** | **Safe tmux interrupt & reset (optional replacement for `/run /clear` and Stop)** | **S** (client) / **M** (`h-mesh`) | **Med** (tmux has no remote Stop or `/new`) | **`h-mesh` API ask (only if operator wants it):** Typed endpoints `POST /agents/{agent}/interrupt` (sends Ctrl-C/Escape via port) and `POST /agents/{agent}/reset` rather than raw `Command` envelopes. | **Defer unless operator asks.** |
| **P2-9** | **Hire with named host `account` / `profile`** | **S** (client) / **S** (`h-mesh`) | **Low** (`GET /capabilities` already lists read-only `accounts` per CLI, but `POST /agents` has no `account` parameter and no `GET /profiles`) | **`h-mesh` API ask:** Accept optional `account` on `POST /agents` (validated against host `accounts[cli]`) or expose read-only `GET /profiles` if profile selection at hire time is needed. | **Defer until `h-mesh` adds `POST /agents` `account`.** |
| **P2-10** | **`delivery_unverified` inline note on send, `📋 Copy name` button, Mini App `📊 Dashboard` (`MINI_APP_URL`), `H_UI_LOG_LEVEL`** | **S** | **Low** | **`h-ui` only** (plus `MINI_APP_URL` passthrough in `telegram_hui.py` if Dashboard is revived). | **Post-cutover polish.** |
| **Drop** | **WS `:8081` live `/watch`, raw `/run` `Command` injection, `--insecure` / `--allow-plaintext`, cloud TTS, multi-chat/group chat allowlists, `--dry-run` / CLI one-shot flags, AG-UI second admission path** | — | — | None. | **Keep dropped.** |

---

## 4. Launcher & Pairing Contract (`telegram_hui.py` & `telegram_pairing.py`)

### 4.1 How `h-mesh` Launches `h_ui.surfaces.telegram_office` Today

1. **Pairing (`services/telegram_pairing.py`, run before starting the daemon):**
   - Refuses to run if any `telegram_*` daemon pidfile in `H_MESH_RUN_DIR` (default `~/.h-mesh/run/<tenant>`) is live, corrupt, unreadable, or unverified (`ensure_no_live_telegram_poller`).
   - Reads `TELEGRAM_BOT_TOKEN` via `getpass` or `--token-stdin` (never argv) and verifies it via `getMe`.
   - Pairs either via `--chat-id <positive_id>` or one-link `https://t.me/<username>?start=<nonce>`, polling `getUpdates(allowed_updates=["message"])` up to `--timeout` (default 120 s), checking `chat.type == "private"` and positive numeric ID, and advancing Telegram's offset (`offset = matched_uid + 1`) before returning.
   - Persists to `<state_dir>/<tenant>/env` (mode `0600` under `env.lock`):
     - `TELEGRAM_MODE=hui`
     - `TELEGRAM_BOT_TOKEN=<token>`
     - `TELEGRAM_CHAT_ID=<id>`
     - `TELEGRAM_ALLOWED_CHAT_IDS=<id>`
     - Removes stale `TELEGRAM_VOICE` and `TELEGRAM_ALERT_CHAT_IDS`.
   - **Compatibility with `telegram_office`:** Clean. Even if the final `getUpdates(offset=matched_uid+1)` ack fails transiently and `telegram_office` sees `/start <nonce>` on startup, `telegram_office` handles `/start` safely without echoing the nonce.

2. **Daemon Launch (`services/telegram_hui.py`):**
   - Validates daemon identity (`pod`, `tenant`), builds a minimal allowlisted child env (`build_hui_env`, stripping `REDIS_URL` and all unrelated host env), creates `XDG_STATE_HOME=<state_dir>/<tenant>/h-ui-state` with mode `0700` (refusing symlinks), redirects `stdin` to `/dev/null`, and calls `os.execve` directly so `services.daemons` keeps the exact PID and Linux `/proc/<pid>/stat` `starttime`.
   - **Exec argv:**
     - Installed package: `[python, "-I", "-u", "-m", "h_ui.surfaces.telegram_office"]`
     - Checkout (`H_UI_PATH` set, validated absolute & symlink-free): `[python, "-I", "-u", "-c", "<sys.path.insert + runpy.run_module(..., run_name='__main__', alter_sys=True)>", H_UI_PATH, "h_ui.surfaces.telegram_office"]`
   - **Readiness / stdout:** `telegram_hui.py` does **not** wait for a `READY` stdout sentinel (unlike `h-agent`'s Web UI launcher). `h_ui.surfaces.telegram_office` prints `h-ui telegram_office · ready · Ctrl+C to stop` after discovery and enters polling.
   - **Exit codes:** `telegram_hui.py` exits `2` on pre-exec config errors; `h_ui.surfaces.telegram_office` exits `0` on `SIGINT`/`SIGTERM`, `2` on invalid env/auth/TLS/unsafe state, `1` on exhausted 30 s startup retry, duplicate poller lease, or fatal runtime error.

### 4.2 Exact Environment Variable Contract & Required Changes

| Variable | Sent by `telegram_hui.py` | Read by `telegram_office` | Status & Required Change |
| --- | --- | --- | --- |
| `PATH`, `HOME`, `LANG` | Passed through if set | `HOME` fallback for state dir; `LANG` passed to voice helper | **Match.** |
| `XDG_STATE_HOME` | `<state_dir>/<tenant>/h-ui-state` (`0700`) | `<XDG_STATE_HOME>/h-ui/telegram-office` (`0700`) | **Match.** |
| `BACKEND_URL` | Derived from `API_URL`/`H_MESH_API_URL` (`https://` or loopback `http://`) | Required; `https://` or loopback `http://` | **Match.** |
| `BACKEND_TOKEN` | From `API_TOKEN`/`H_MESH_API_TOKEN` | Required operator bearer | **Match.** |
| `BACKEND_CA_FILE` | From `API_CA_CERT`/`H_MESH_CA_CERT` (HTTPS only, symlink-checked) | Optional readable file | **Match.** |
| `TELEGRAM_BOT_TOKEN` | Validated `<id>:<secret>` | Required `<id>:<secret>` | **Minor mismatch:** `telegram_hui.py` allows 4+ char secret (`[A-Za-z0-9_-]{4,}`), while `telegram_office` requires 8–128 chars (`{8,128}`). Real Telegram tokens are ~35 chars; test fixtures must use `>= 8` chars. |
| `TELEGRAM_ALLOWED_CHAT_IDS` | **Comma-separated list** of 1+ positive IDs | **Strictly ONE** positive ID (exit `2` on comma/multiple!) | **Must change (`telegram_hui.py`):** Use `validate_single_positive_chat_id` (matching `telegram_pairing.py` and `telegram_office`) so multi-ID misconfiguration fails clearly in `telegram_hui.py` rather than passing a CSV that `telegram_office` rejects with exit `2`. |
| `TELEGRAM_ALERT_CHAT_IDS` / `NO_ALERT_PUSH` | Set to allowed CSV unless `NO_ALERT_PUSH=1` (omitted when `NO_ALERT_PUSH=1`) | **Ignored** (always pushes alerts to the paired chat when `alerts` grant is present) | **Must change (`h-ui` + `telegram_hui.py`):** Agree on one explicit boolean env var (e.g., `H_UI_OFFICE_ALERT_PUSH=0` or `NO_ALERT_PUSH=1` passed through by `telegram_hui.py` and honoured by `telegram_office` to suppress proactive alert pushes while keeping `/alerts`), and stop passing unused `TELEGRAM_ALERT_CHAT_IDS`. |
| `TELEGRAM_VOICE_HELPER`, `TELEGRAM_VOICE_DIR` | **Not passed** (stripped by allowlist!) | Optional pair enabling local `/voice` replies | **Must change (`telegram_hui.py`):** Validate (absolute, symlink-free, regular file / existing dir, both-or-neither) and pass through when configured in tenant env so local voice replies work under `TELEGRAM_MODE=hui`. |
| `TELEGRAM_API_BASE` | Optional loopback `http://` **or `https://`** | Optional loopback **`http://` only** (exit `2` on `https://`) | **Align:** Restrict `validate_loopback_telegram_api_base` in `telegram_hui.py` to `http://` loopback (or accept loopback `https://` in `telegram_office`), so the two validators agree. |
| `BACKEND_KIND`, `H_UI_SCOPE` | Sent (`mesh`, `<pod>/<tenant>`) | **Ignored** (`telegram_office` is mesh-only and reads `office`/`instance_id` from `/whoami` + `/capabilities`) | **Harmless today**; either remove from `telegram_hui.py` or optionally validate `H_UI_SCOPE == office` at startup in `telegram_office` as an extra tenant-binding check! |
| `H_UI_OFFICE_PARTICIPANT` | Not sent | Optional, defaults to `api` | **Match today**; pass through only if dedicated signed participant support is added later. |

### 4.3 Summary of What Must Change Before Full Replacement

1. **In `h-mesh` (`services/telegram_hui.py`):**
   - Enforce single positive chat ID in `build_hui_env` (`validate_single_positive_chat_id`).
   - Add validated passthrough for `TELEGRAM_VOICE_HELPER` + `TELEGRAM_VOICE_DIR`.
   - Pass an explicit alert-push flag when `NO_ALERT_PUSH=1` (e.g. `H_UI_OFFICE_ALERT_PUSH=0`) instead of relying on omitting `TELEGRAM_ALERT_CHAT_IDS`.
   - Align `TELEGRAM_API_BASE` to loopback `http://` only.
2. **In `h-ui` (`h_ui/surfaces/telegram_office` + `h_ui/office`):**
   - Honour the alert-push suppression env var (disabling proactive alert pushes while keeping `/alerts`).
   - Implement bidirectional `Attachment` support (inbound photo/document → `Attachment` envelope; outbound mailbox `Attachment` → validated `sendDocument`), stopping silent drop of outbound attachments in `controller._mail`.
   - Enrich `/alerts` rendering with `unconsumed_s`, `ticket`/`doing_age_s`, and `account`/`cli`/`status`.
   - Decide & align paused-tmux send behaviour (queue with warning vs refuse).
   - Optionally validate `H_UI_SCOPE` against `GET /whoami` `office` when set, and add live `assistant.delta`/`assistant.message` previews for `headless`/`openshell` turns.
