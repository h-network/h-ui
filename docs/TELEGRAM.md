# Full `h-agent` Telegram Client (`h_ui.surfaces.telegram`)

Capability-driven Telegram client for a single `h-agent` server on the expanded
REST + SSE API (`h-agent-dev/single-serve` @ `6507f4a`). Treats `h-agent` as
**one agent with one session** (*usage on Telegram; session management on the CLI*).

*(The earlier narrow fixed-session client `h_ui.surfaces.telegram_fixed` and
[`docs/TELEGRAM-FIXED.md`](TELEGRAM-FIXED.md) remain intact and untouched.)*

## Launch & Environment Variables

Run with Python 3.10+ (standard library only). Reads
environment variables only (ignores `sys.argv` completely) and exits cleanly on
`SIGINT` / `SIGTERM`:

```sh
BACKEND_URL=http://127.0.0.1:8765 \
BACKEND_TOKEN=<bearer> \
TELEGRAM_BOT_TOKEN=<bot_id>:<secret> \
TELEGRAM_ALLOWED_CHAT_IDS=<single_positive_chat_id> \
python3 -s -m h_ui.surfaces.telegram
```

| Environment variable | Required | Rules |
| --- | --- | --- |
| `BACKEND_URL` | Yes | Loopback `http://` (`127.0.0.1`, `localhost`, `::1`) without credentials, query, or fragment. |
| `BACKEND_TOKEN` | Yes | Private bearer supplied by `h-agent serve`. Never logged. |
| `TELEGRAM_BOT_TOKEN` | Yes | `<bot_id>:<secret>` token. Never logged. One poller per bot. |
| `TELEGRAM_ALLOWED_CHAT_IDS` | Yes | Exactly one positive private chat ID (`[1-9][0-9]{0,19}`). Unauthorized chats, groups, and bots are ignored silently. |
| `XDG_STATE_HOME` | No | Optional absolute state root. Private `0600` state (dedup IDs, Activity, provider/tuning prefs) is stored under `$XDG_STATE_HOME/h-ui/telegram/` (default `~/.local/state/h-ui/telegram/`). |
| `TELEGRAM_API_BASE` | No | Optional loopback `http://` Bot API stub for offline demos/tests. Defaults to `https://api.telegram.org`. |
| `TELEGRAM_VOICE_HELPER` | No | Absolute path to a trusted local Python renderer. Set together with `TELEGRAM_VOICE_DIR`. |
| `TELEGRAM_VOICE_DIR` | No | Absolute path to the renderer’s existing working directory. |
| `TELEGRAM_VOICE_MAX_CHARS` | No | Maximum Unicode characters per `/voice full` note (`1`–`3000` decimal; default `600` when unset). Invalid values warn once on stderr without echoing the value and fall back to `600`. Ignored by the office client. |

Exit codes: `0` normal shutdown (`SIGINT`/`SIGTERM`), `2` invalid environment or
backend startup/auth/capability failure (`401`/`403`/unreachable), `1` Telegram
API startup or fatal polling error.

## Session Model

- Telegram uses the served agent's startup session (`capabilities.session`) by
  omitting `conversation_id` on `POST /api/v1/runs`, sharing
  `~/.h-agent/sessions/<SESSION>.jsonl` with `h-agent run --session <SESSION>`.
- Session creation, switching, renaming, forking, and deletion stay on the CLI
  (sending `/sessions`, `/new`, `/rename`, `/fork`, or `/delete` in Telegram
  directs the user to the CLI without touching the backend).

## File Attachments

When `GET /api/v1/capabilities` advertises `limits.attachment_bytes`,
`limits.attachments`, `limits.attachment_pending`, and `limits.attachment_ttl_s`,
the Telegram client supports sending and receiving files directly in the chat
(no `/attach`, staging, or discard commands):

- **Supported inbound types:** Telegram `photo` and `document` messages only.
  Other non-text messages (`voice`, `audio`, `video`, `sticker`) receive the
  standard text-only prompt refusal.
- **Captions and file-only runs:** A message caption becomes the prompt; sending
  a photo or document without a caption submits a file-only run (`prompt`
  omitted on `POST /api/v1/runs`).
- **Filenames and pre-download limit checks:** Photos synthesize
  `photo-YYYYMMDD-HHMMSS.jpg` (UTC, with a numeric suffix if multiple photos in
  an album share the same timestamp). Document filenames are sanitized to a safe
  basename (fallback `attachment.bin`). Telegram's reported `file_size` is
  checked against the limit (`10 MiB`, clamped to the server limit) before
  calling `getFile` or downloading; oversize files receive a concise rejection
  message and nothing is downloaded or uploaded.
- **Albums (`media_group_id`):** Multi-file albums are coalesced over a short
  settle window (`1.5 s`) into one run of `1`–`4` files in arrival order. An
  album with more than `4` files is rejected whole with a concise notice and no
  partial download or upload.
- **Turn flow & returned files:** Files are downloaded from Telegram, uploaded
  to `POST /api/v1/attachments`, and submitted with `attachment_ids` and
  `return_attachments: true`. Activity (`M1`) and the final answer (`M2`) render
  as usual, followed by `sendDocument` for each returned outbound file (up to
  `4`) in order, and a warning notice (`⚠️ attachment_error: ...`) if the run
  reported `invalid_reply_file`, `too_many_files`, or `outbox_unavailable`
  without discarding the text reply.
- **Errors & safety:** When attachment limits are absent from capabilities,
  attachment messages are refused and text-only behaviour is unchanged. Busy
  refusals instruct the operator to resend (uploads stay valid for `900 s`).
  Upload quota (`429 attachment_quota`) and download/upload failures are
  reported concisely without blind retries; tokens, file bytes, and local paths
  are never logged.

## Optional spoken replies

The host opts in by supplying `TELEGRAM_VOICE_HELPER` (an absolute path to
a trusted Python script) and `TELEGRAM_VOICE_DIR` (its absolute working
directory), and may optionally set `TELEGRAM_VOICE_MAX_CHARS` (decimal `1`–`3000`,
default `600`; invalid values warn once without echoing the value and fall back
to `600`). The client launches the script with the same Python interpreter
and `-I -B -S`. It supplies only the working directory and `LANG=C.UTF-8` in the
environment, the UTF-8 text on stdin, and expects Ogg Opus bytes on stdout.
Keep installation and model selection on the host. Supplying the helper pair
starts voice in `on` mode (reset at restart). Omitting both gives text only.
Partial or invalid helper paths exit with status `2`. Output above 50 MiB stops
the renderer without an upload.

After a completed text reply is delivered, speech runs on one background worker
with a bounded two-reply queue:

- **`/voice on` (default at startup):** Sends the full reply to the host
  renderer as one note. The host renderer owns the ordinary excerpt length
  (up to 3,000 characters on newer renderers, or 600 on older renderers) and
  any spoken reminder for longer replies.
- **`/voice full`:** Lazily splits the whole reply into ordered parts within
  `TELEGRAM_VOICE_MAX_CHARS` Unicode characters (normalizing whitespace and
  preserving all content, preferring sentence boundaries, then word boundaries,
  then hard splits on unbroken text). There is no 6-note or 12,000-character
  cutoff and no excerpt reminders on full-mode parts. Each note uses a fresh
  helper invocation with its own 40-second timeout and 50 MiB cap, without
  putting individual notes through the two-reply queue. Consecutive sends are
  paced (`0.5 s`), with at most one interruptible retry on an explicit Telegram
  `429` with `1 <= retry_after <= 60` (never blind retries on uncertain
  delivery). If rendering or uploading a note fails, that reply's series stops
  while keeping the text intact and letting the next queued reply proceed.
  **Privacy note:** Edge sends all spoken text to Microsoft; offline Bryce
  stays local.
- **`/voice off`:** Mutes speech immediately and cancels any in-flight
  synthesis, remaining full-mode parts, pacing/429 backoff sleep, and queued
  replies. Re-enabling later never resurrects earlier muted work.

Modes are captured when a reply is submitted. Follow-up prompts do not discard
the rest of an active voice series, and `/cancel` continues to cancel agent
work only. Commands, progress, empty answers, and unsuccessful turns stay
silent.

### Exact `/voice` Messages & Hints (when configured)

- Command hint (`setMyCommands`): `Voice replies · /voice on, full, or off`
- Help line: `/voice [on|full|off] — voice replies (excerpt, whole answer, or off)`
- `/voice` (report):
  - `on`: `Voice replies are on (normal excerpt). Use /voice on, /voice full, or /voice off.`
  - `full`: `Voice replies are full (whole answer as ordered notes). Use /voice on, /voice full, or /voice off.`
  - `off`: `Voice replies are off. Use /voice on, /voice full, or /voice off.`
- `/voice on`: `Voice replies set to on (normal excerpt). Use /voice full for whole answers or /voice off to mute.`
- `/voice full`: `Voice replies set to full (whole answer as ordered notes). Edge sends all spoken text to Microsoft; offline Bryce stays local. Use /voice on for excerpts or /voice off to mute.`
- `/voice off`: `Voice replies set to off. Pending speech cancelled. Use /voice on or /voice full to resume.`
- `/voice <invalid>`: `Unknown voice mode. Voice replies are <mode>. Use /voice on, /voice full, or /voice off.`

## Persistent 4-Row Keyboard & Commands

Keyboard rows are driven by `GET /api/v1/capabilities` (unavailable controls
and empty rows are hidden automatically):

1. **CLI:** `🤖 Claude` · `⚙️ Codex` · `💫 Agy` · `🚀 Grok` (`installed && available` only; active marked `●`)
2. **Tuning:** `🎛 Model · <val>` (read-only when `model.fixed` is set) · `⚡ Effort · <val>`
3. **Memory & Usage:** `🧠 Memory · <val>` · `📊 Usage`
4. **Controls:** `🛠 Activity · On|Off` · `⚙️ Settings` · `❓ Help` · `🙈 Hide menu`

### Slash Commands

- `/start`, `/help`, `/menu` — onboarding/help and restore persistent keyboard (`🙈 Hide menu` dismisses it)
- `/cli [name]` — switch between usable CLIs (keeps the served session and all history overrides; clears CLI-specific `model` & `effort`; lists unavailable CLIs with safe reasons)
- `/model [name|default]` — pick from allowed/suggested models, set a typed model when unrestricted, or show the read-only fixed model
- `/effort [level|default]` — pick `Service default` (omit), `CLI default` (`""`), or a provider-advertised level
- `/memory [turns|off|default]` & `/recall [on|off]` — set prior-turn recall (`0` disables recall while still committing turns)
- `/usage` — last run's raw numeric counters (`(partial)` when incomplete) + per-CLI session totals since startup
- `/history` — read-only paginated view of saved exchanges in the served session (`GET /api/v1/sessions/{session}/history`)
- `/activity [on|off]` — toggle persisted rolling 12-step HTML Activity (`M1`, tool names and states only) + separate plain answer (`M2`)
- `/voice [on|full|off]` — inspect or switch spoken voice replies when configured (`on` excerpt, `full` whole answer, `off` mute + cancel)
- `/status` — concise active CLI, run state (`Idle`/`Working`), served session, tuning, and Activity state
- `/settings` — read-only view of tuning, host settings (`capabilities.settings`), and discovered profiles & accounts (`GET /profiles`, `GET /accounts`; privileged `--manage` ops are deferred)
- `/cancel` — non-blocking cancellation (or tap inline `⏹ Stop`; preserves streamed partial output with `⏹ Stopped.`)

## Turn Guarantees & Error Handling

- **Receipt & streaming:** `⏳ <cli> · thinking…` + `⏹ Stop` before submit; single best-effort `👀` receipt off-thread strictly after `202` admission (even with Activity off); lossless 4,000 UTF-16 final splitting; split `429` retry policy; restart-persistent `update_id` deduplication (`0600` atomic state).
- **Errors & recovery:** Telegram's own active turn declines overlapping prompts with Stop/`/cancel` guidance (no `👀`, no retry); backend `409 busy` from another client tells the user to wait or stop the run in the client that started it (no `👀`, no retry); `503` on submit (8 s startup timeout) treated as **uncertain** (no `👀`, no auto-retry, no one-tap retry); `410` replay gap polls `GET /api/v1/runs/{id}`; `404` / lost stream with known `run_id` offers single-use `🔍 Check status`; `409 finished` on cancel reads `GET`; `403` reports capability disabled; `401` reports auth failure without leaking tokens; `413` reports message size limit; `storage_failed` shows safe failure + persistence warning without inventing text.

## Verification & Offline Demo

```sh
# Offline unit, surface, keyboard, and demo tests (no real inference, no real Telegram)
python3 -m tools.run_tests

# Include real h-agent single-serve (6507f4a) contract + surface tests using scripted vendors
H_UI_AGENT_SOURCE=/path/to/h-agent-6507f4a python3 -m tools.run_tests

# Real-rendering offline QA transcript
python3 -s tools/demo_telegram.py
```
