# `h-mesh` Office Telegram Client (`h_ui.surfaces.telegram_office`)

Standalone env-only Telegram surface for an `h-mesh` office. It leaves the
standalone `h-agent` Telegram clients (`h_ui.surfaces.telegram`,
`h_ui.surfaces.telegram_fixed`), `h-agent` core, and release pins untouched.

Contract reference: `h-mesh` `origin/develop` at
`50340982118f5af4ba501c65cd722305d4548987`
([REST and SSE contract](https://github.com/h-network/h-mesh/blob/50340982118f5af4ba501c65cd722305d4548987/docs/telegram-office-api.md),
[client guide](https://github.com/h-network/h-mesh/blob/50340982118f5af4ba501c65cd722305d4548987/docs/building-clients.md);
the earlier `telegram-office` branch is archived as tag `archive/telegram-office`
at `ecee3ca`). See [OFFICE-V2-GAPS.md](OFFICE-V2-GAPS.md) for the route-by-route
coverage matrix and [DESIGN-telegram-office.md](DESIGN-telegram-office.md) for
the full architecture and security design.

## Launch, Environment Variables & Exit Codes

Runs as an isolated env-only child process (ignores `sys.argv`). Have the host
supervisor supply the private environment below and keep credentials out of
command arguments and shell history.

```sh
python3 -I -c "import runpy; runpy.run_module('h_ui.surfaces.telegram_office', run_name='__main__')"
```

For a host-provided checkout outside `site-packages`, insert its trusted
absolute root into `sys.path` before calling `runpy.run_module`. Isolated mode
(`-I`) ignores `PYTHONPATH`.

| Variable | Required | Rules |
| --- | --- | --- |
| `BACKEND_URL` | Yes | Loopback `http://` (`127.0.0.1`, `localhost`, `::1`) or strict `https://` off loopback, ports `1–65535`, without whitespace, credentials, query, fragment, redirects, or `--insecure`. |
| `BACKEND_TOKEN` | Yes | Non-empty ASCII operator or paired device bearer without whitespace, never logged. Cooperation tokens are rejected. |
| `BACKEND_CA_FILE` | No | Optional readable pinned CA file for private HTTPS offices. |
| `BACKEND_KIND` | No | Optional; when set must be `mesh` (any other value exits `2`). |
| `H_UI_SCOPE` | No | Optional `<pod>/<tenant>` office scope. When set, validated against `GET /whoami` `office` at startup and on refresh (fails closed with exit `2` on mismatch). |
| `TELEGRAM_BOT_TOKEN` | Yes | `<bot_id>:<secret>` where `<bot_id>` is a positive decimal ID of up to 20 digits without leading zeros and `<secret>` matches `[A-Za-z0-9_-]{8,128}` without padding (never logged). Enforces a local exclusive single-poller file lease keyed by non-secret bot ID. |
| `TELEGRAM_ALLOWED_CHAT_IDS` | Yes | Exactly one positive private chat ID (`[1-9][0-9]{0,19}`, no padding; falls back to `TELEGRAM_CHAT_ID` if `TELEGRAM_ALLOWED_CHAT_IDS` is absent). CSV lists, padding, group/negative IDs, zero, bots, and edited messages are rejected/ignored silently. |
| `H_UI_OFFICE_ALERT_PUSH` | No | Exactly `'1'` or `'0'` (default `'1'` when unset; any other value exits `2`). `'0'` suppresses proactive live alert pushes while keeping `/alerts` on demand. `TELEGRAM_ALERT_CHAT_IDS` is ignored. |
| `XDG_STATE_HOME` / `HOME` | No | Private `0700` state directory root (`$XDG_STATE_HOME/h-ui/telegram-office/`). Files are written atomically with `0600` permissions; symlinks and corrupt checkpoints fail closed. |
| `TELEGRAM_API_BASE` | No | Optional loopback `http://` Bot API stub (`127.0.0.1`, `localhost`, `::1`, ports `1–65535`; refuses `https://` and non-loopback hosts; defaults to `https://api.telegram.org`). |
| `TELEGRAM_VOICE_HELPER` | No | Absolute, printable, symlink-free path to a readable regular local Python renderer (no `+x` needed; re-validated without following symlinks at use). Must be set together with `TELEGRAM_VOICE_DIR` (partial, unreadable, symlinked, or invalid paths exit `2`). |
| `TELEGRAM_VOICE_DIR` | No | Absolute, printable, symlink-free path to the renderer's existing working directory (re-validated at use). Set together with `TELEGRAM_VOICE_HELPER`. |
| `H_UI_OFFICE_PARTICIPANT` | No | Optional validated lowercase segment name when set; unset defaults to `api`. An operator can name a pre-enrolled API mailbox on a private door. Devices require the default identity. Published doors requiring a signature cannot use the override. |

When voice is enabled the renderer opens the helper and working directory
one component at a time without following symlinks. It uses those open
descriptors through `/dev/fd` to launch the helper, so changing a path
between validation and execution cannot redirect it. Use the working
directory for relative resources.

The first launch selects the sendable office lead from the roster. A saved
selection takes precedence on restart. The name of a colleague alone conveys
no role. The picker marks the lead and retirement excludes that agent even
after a switch.

The operator can set `H_UI_OFFICE_PARTICIPANT` for an enrolled private
mailbox. The client sends `as` for that identity and checks the destination
on incoming mail. The host launcher tested here supplies the default
`api` identity. Reserve the mailbox for this pairing since other incoming
messages to that participant can also appear in chat.

Device access has a separate checkpoint. A device uses the default mailbox,
retains permitted reads and sends, and cannot use lifecycle, hire, broadcast,
dead-letter inspection or account discovery. Recheck grants before writes.

### Exit Codes & Lifecycle

- **`0`:** Clean shutdown (`SIGINT` / `SIGTERM` interrupts held long-polls and SSE streams promptly).
- **`2`:** Invalid environment, unsupported caller or incompatible office, `401`/`403` auth failure, TLS/CA mismatch, or unsafe state directory (fail-fast; no retry).
- **`1`:** Transient backend startup retries exhausted across the 30-second monotonic budget, duplicate poller lease conflict, or fatal Telegram/runtime error.

## Persistent Keyboard & Commands

Every keyboard row, inline action, and `setMyCommands` entry is gated on
`GET /capabilities` (`grants.office_grants`, `grants.target_grants_by_port_type`,
and `agent_details[].capabilities`). Unavailable controls and empty rows are
omitted automatically.

### Persistent Keyboard (up to 6 rows, capability-filtered)

1. `🎯 Agent: <name>` (or `🎯 Choose agent`) — requires `agents_read`
2. `📋 Overview` (`overview`/`agents_read`) · `🎫 Add ticket` (`board_write`)
3. `⏯ Lifecycle` (`agents_admin`) · `➕ Hire` (`agents_admin` + `providers`) · `🔀 Port` (`agents_switch_port`, operator only)
4. `🔔 Alerts` (`alerts`) · `📢 Broadcast` (`broadcast` + `Message`)
5. `✨ New chat` (selected target has `contexts` + `supports_new_session`; hidden on `tmux`) · `📊 Usage` (`usage`)
6. `🛠 Activity · On|Off` · `❓ Help` · `🙈 Hide menu` (`/menu` restores)

### Registered Slash Commands

| Command | Gate | Behaviour |
| --- | --- | --- |
| `/start`, `/help` | Always | Show office summary, commands, and persistent keyboard. |
| `/menu` | Always | Restore the persistent keyboard (`🙈 Hide menu` removes it). |
| `/status` | Always | Show office identity, selected colleague config (`cli`, `provider`, `model`, `effort`, `accounts`), queue depths (`ingress`, `egress`, `dead`), `stalled` / `delivery_unverified` warnings, Activity, and active turn status. |
| `/agents [name]` | `agents_read` | Paginated `<= 64 B` inline picker of colleague agents (`headless`, `openshell`, `tmux`) with presence, `paused`, and `unverified` markers. |
| `/overview` | `overview` / `agents_read` (+ `board_read` for active task) | Roster summary with presence, safe model/CLI config, and each agent's current `doing[0]` ticket title when `board_read` is granted. |
| `/board [all\|agent]` | `board_read` | Read-only `doing`, `todo` (up to 10), `hold`, and `done` count for the selected agent or whole office. |
| `/ticket [agent]` (`/addticket`) | `board_write` | Multi-step wizard (agent → title → nonblank description, `-` copies title → optional single-line priority) → **single-use confirmation** bound to revision. |
| `/lifecycle` | `agents_admin` | Pick colleague → **Pause / Resume** (single-use confirm; `↩ Undo` opens a fresh confirm) or **Retire** (eligible colleagues only; excludes infrastructure, the office lead, the current selection and in-flight targets; requires exact case-sensitive typed name + separate single-use confirm). |
| `/hire` | `agents_admin` + `providers` | Multi-step wizard: validated name (rejects reserved/duplicate names) → supported CLI → port type (`headless`/`openshell`/`tmux`) → discovered provider from `GET /providers` (names/models only; no free-text URLs/secrets) → optional model/effort (`headless`/`openshell` only) → **single-use confirmation**. |
| `/port [agent]` | Operator + `agents_switch_port` | Confirmed `headless` ↔ `tmux` switch. `tmux` → `headless` confirms that typed but unsent keystrokes and pending permission prompts will be lost; omitted model or effort clears it to the provider default. Delivery is checked without replay, and the final outcome waits until the roster reports `switching: null`. A failure offers a fresh confirmation only after an explicit Retry tap. |
| `/broadcast [text]` | `broadcast` + `Message` | Exact message + explicit full-audience warning (every registered participant except sender receives a copy, including `host` which dead-letters plain messages; delivery may be `partial`; server cannot limit fan-out to a reviewed roster) → **single-use confirmation**. |
| `/alerts` | `alerts` | Show recent watchdog alerts (`blocked`, `stalled`, `credential`, `sandbox`); live alerts also push automatically. Sandbox alerts render status and allowlisted reason/cluster, with `ready` shown as “Sandbox ready again”. Unknown alert kinds render as “Unrecognised alert kind …” with no unrecognized fields. |
| `/usage` | `usage` | Show office cost, per-agent input/output token counts and run counts when present, and `cost unknown` instead of `$0.0000` when price is missing or zero for an unpriced model. |
| `/delivery` | `deliveries` | Check custody of the latest journaled send or administrative write (`GET /deliveries/{stream_id}`). |
| `/dead [agent\|host]` | Operator + `agents_read` | Inspect dead-letter queue metadata only (`position`, `valid`, `kind`, `source`, `destination`, `stream_id`, `size_bytes`), including `host` diagnostics after a broadcast. Never displays raw text, errors, or previews. |
| `/new`, `/forget` | Target `contexts` + `supports_new_session` | Single-use confirmed local context rotation for `headless`/`openshell` targets only (`/forget` warns that previous server memory is not deleted). Hidden on `tmux`. |
| `/history [agent]` | Target `contexts` + `supports_history` | Read-only turns from this pairing's own current locally generated context (never enumerates other clients' contexts). |
| `/accounts` | Operator | Read-only host CLI account names (`GET /capabilities` `accounts`) and per-colleague `tuning.accounts` (names only; no switching or hire account field). |
| `/activity [on\|off]` | Always | Toggle live tool activity display (persisted across restarts). |
| `/voice [on\|off]` | Local voice helper configured | Toggle local voice replies until restart (speech starts enabled when configured). |
| `/cancel` | Always | On an active live (`headless`/`openshell`) turn with `cancel` grant, requests remote cancellation; on `tmux`, dismisses the local wait indicator only; otherwise cancels any open wizard or menu. |

## Messaging, Live Runs, Recovery & Voice

- **Leading `@agent <text>`:** Anchored to the start of a message only; sends a one-off prompt to `<agent>` without changing the sticky target.
- **👀 Receipt invariant:** Best-effort `👀` reaction on the prompt message **only after validated `202` admission** (off the polling thread, even with Activity off; never on commands, buttons, errors, duplicates, or unauthorized chats).
- **`headless` / `openshell` (live) turns:** Sent over the resumable envelope path (`Message.payload.{text,context}`). Only one open wait is allowed whenever either the open wait or the new target is a live (`headless`/`openshell`) agent (concurrent overlap is rejected without receipt or a second submission). Shows an inline `⏹ Stop` button (`POST /agents/{agent}/runs/{stream_id}/cancel`) and streams tool-name Activity from `GET /agents/{agent}/runs/stream?stream_id=...`. Final answers come **only** from the verified paired mailbox (`GET /agents/{participant}/messages`).
- **`tmux` turns:** Ordered follow-ups are accepted immediately; each supersedes the prior thinking bubble (`"Superseded. Later replies will appear separately."`) and moves the Activity watcher (`GET /agents/{agent}/activity/stream`, opened only while a wait is open) to the newest wait. No remote Stop button; the first verified `in_reply_to == stream_id` mailbox reply finishes the bubble (or a 120 s timeout shows `GET /deliveries/{stream_id}` status). Later and unsolicited messages arrive as standalone messages (`<agent>: ...`).
- **Paused `tmux` queueing:** Sending a prompt or attachment to a `paused` `tmux` agent queues it into ingress instead of refusing locally, shows a visible `⏸ <agent> is paused — queued until resume.` notice alongside the `👀` receipt, and preserves all FIFO/supersession and live-overlap ordering rules. Paused `headless`/`openshell` agents are still refused locally.
- **Bidirectional `Attachment` support (REST v2):**
  - **Inbound (Telegram → office):** Accepts Telegram `photo` (largest `PhotoSize`) and `document` messages (supporting leading `@agent [caption]` override in the caption) when the target advertises `attachments` grant and `supports_attachments`. Enforces Telegram's 20 MiB `getFile` ceiling and the decoded office cap (`min(10 MiB, limits.attachment_bytes, max(0, (limits.envelope_bytes - 512) * 3 // 4))`), 64 KiB UTF-8 caption cap, strict basename-only filename validation (no path separators, `..`, or control chars), strict `type/subtype` MIME validation, and closed `Attachment` payload schema (`filename`, `mime_type`, `content_base64`, optional `caption`). Rejects malformed or truncated HTTP bodies and mismatches with either reported file size. Keeps the target chosen before download. Never auto-retries and never caches binary payloads for retry on lost `202` (emits an explicit uncertain notice with no retry button). Voice, audio, video, and sticker messages return a clear refusal without backend calls.
  - **Outbound (office → Telegram):** Validates incoming `kind == "Attachment"` envelopes in the paired mailbox against the same closed schema, strict base64, 10 MiB decoded cap, basename, and MIME rules. Valid files are uploaded once via `sendDocument` (no retry) with `from <agent>[: <caption>]`; invalid payloads or failed Telegram uploads post a clear refusal notice instead of dropping silently. If multiple files exceed the mailbox response budget, the reader requests one row at a time from the same cursor. Raw file bytes and base64 are excluded from `repr()`, state files, and logs.
- **Write & recovery safeguards:**
  - Every confirmation is single-use, bound to owner, message ID, revision, target, and exact payload, and burned before I/O.
  - Every write carries a fresh 32-hex `Idempotency-Key` (envelopes honor it for 24 hours; hire, retire, and board writes lack server idempotency).
  - Lost `202` on chat sends never auto-resubmits; offers a single-use **`Retry safely (same key)`** button within 23 hours, clearing retry on `409` (reservation conflict = admission unknown).
  - Hire, retire, and ticket creation **never** offer automatic replay or a retry button after an uncertain response — re-check `/overview`, `/agents`, or `/board`.
  - `/events/stream` resumes with `Last-Event-ID`; `410 Gone` retains the **first** pre-snapshot `events_cursor` from `GET /agents` (including `null`, omitting both `after` and `Last-Event-ID`), reconciles roster/deliveries/mailbox/alerts, and resumes cleanly.
- **Optional local voice replies:** Text is always delivered first. Enabling voice during delivery cannot speak a muted reply. A mute transition also cancels speech for text still being delivered. Only the first verified reply finishing an open prompt is spoken (up to 40 s timeout, 50 MiB cap, one worker + queue of 2, never retried). Commands, alerts, confirmations, errors, empty/unsolicited/late replies stay silent.

## Explicitly Deferred or Dropped

- **Deferred (CLI only for now):** Board `PATCH`/`DELETE` (ticket edit/delete/reopen/hold), per-agent `/agents/{agent}/usage` drill-down, `/documents` upload/download, and `DELETE /agents/{agent}/contexts/{context}`.
- **Dropped / CLI only:** `/watch` / `/unwatch` (legacy WS `:8081` pane tail), `/run` (`Command` envelope), `POST`/`DELETE /providers`, `/coops`, `/offices`, `/audit`, AG-UI second admission path, and `--insecure`.

## Offline Verification & Demo

```sh
# Full offline suite (office engine, surface, confirmations, voice, fake h-mesh REST/SSE faults, fake Bot API)
python3 -m tools.run_tests

# End-to-end offline real-rendering transcript
python3 -s tools/demo_telegram_office.py
```

## Live verification

The [live results](OFFICE-V2-GAPS.md#live-verification) cover the initial
office at `5034098` and the cutover checks at `a370633`. Both runs used
a simulated Bot API. The original pairing and device checks used `api`.
The cutover used the enrolled `telegram` mailbox and verified both
directions at 10 MiB, the next text, paused sends and the isolated launcher.
Voice configuration was checked without generating audio. See the
[parity assessment](PARITY-telegram-office.md) for host requirements.

For a disposable office only, supply a private directory (0700) containing
`api.crt`, `pin.txt` (leaf SHA-256 hex), and mode 0600 `operator.env` and
`device.env`. Both files contain `API_URL`. They respectively supply
`API_TOKEN` and `DEVICE_TOKEN`. Set `H_UI_TEST_OFFICE_URL` independently
to the same HTTPS root and `BUNDLE` to the directory. For `pairing` and `launcher`,
set `SOURCE` to the trusted h-mesh checkout at the tested revision.

```sh
python -m tools.verify_office_live --bundle "$BUNDLE" read
python -m tools.verify_office_live --bundle "$BUNDLE" device
python -m tools.verify_office_live --bundle "$BUNDLE" pairing --source "$SOURCE"
python -m tools.verify_office_live --bundle "$BUNDLE" launcher --source "$SOURCE"
```

Choose one case per invocation. The roster check expects headless colleagues
`lead`, `coder`, `reviewer`, the silent tmux lead `pane` and optionally the
replying tmux colleague `pane2`. The `headless`, `pane`, `late` and `cancel`
cases send real test prompts. The last requests Stop on its own run.
`lifecycle` pauses and resumes the initially unpaused `reviewer`. Run these
only with permission and exclusive access to those targets. Verify the final
pause state. The `alerts` case needs a retained record. The `resync` case
uses an expired local cursor. For `restart`, coordinate a volume-preserving
restart after the ready signal. The harness never restarts the server.

### Short cutover checks

Use a fresh operator bundle and one harness process at a time. Only
`device` needs the additional device file. Use the launcher source at
`a370633` for `launcher`. This checks the host export, startup refusals,
the fallback chat ID, an isolated child and a mode 0400 voice helper. The
helper is only used for configuration discovery.

- `inbound` sends a synthetic 10 MiB document named `hui-inbound.bin` to
  `pane2` and checks admission and delivery. Have the lab owner verify the
  saved file against 10,485,760 ASCII X bytes.
- `outbound` waits for the dedicated mailbox. After the ready signal the
  lab owner sends `hui-boundary.bin` (the same byte pattern, MIME type
  `application/octet-stream`) from `reviewer` to `telegram` followed by
  `hui-after-file` as a separate message. The harness verifies the actual
  multipart bytes, order and sender. Infrastructure messages are ignored.
- `paused` needs an initially unpaused, empty `pane2`. It confirms pause,
  sends two numbered prompts, checks both receipts, queue notices, custody
  and feed order, then confirms resume even if a check fails. Verify both
  deliveries and final empty ingress. Delivery means terminal paste and
  gives no guarantee of a model reply.
