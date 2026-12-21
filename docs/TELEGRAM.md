# Full `h-agent` Telegram Client (`h_ui.surfaces.telegram`)

Capability-driven Telegram client for a single `h-agent` server on the expanded
REST + SSE API (`h-agent-dev/single-serve` @ `6507f4a`). Treats `h-agent` as
**one agent with one session** (*usage on Telegram; session management on the CLI*).

*(The earlier narrow fixed-session client `h_ui.surfaces.telegram_fixed` and
[`docs/TELEGRAM-FIXED.md`](TELEGRAM-FIXED.md) remain intact and untouched.)*

## Launch & Environment Variables

Run with Python 3.10+ (zero third-party runtime dependencies). Reads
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

## Optional spoken replies

The host opts in by supplying `TELEGRAM_VOICE_HELPER` (an absolute path to
a trusted Python script) and `TELEGRAM_VOICE_DIR` (its absolute working
directory). The client launches the script with the same Python interpreter
and `-I -B -S`. It supplies the working directory and locale in the environment,
the final UTF-8 reply on stdin and expects Ogg Opus bytes on stdout.
Keep installation and model selection on the host. Supplying the pair enables
voice at startup. Omitting both gives text only. Partial or invalid paths
exit with status 2. Output above 50 MiB stops the renderer without an upload.

After a completed text reply, the client uploads one note via `sendVoice`
to the same authorized chat. Use `/voice` to check the setting or
`/voice on` and `/voice off` to change it until restart. Muting discards
pending speech. A single worker handles one note at a time with room for
two waiting. A full queue, a 40-second render timeout or an upload failure
leaves the text reply in place. Uploads are never retried. Commands,
progress, empty answers and unsuccessful turns stay silent.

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
