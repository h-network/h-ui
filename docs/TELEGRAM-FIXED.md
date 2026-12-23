# Run the fixed-session Telegram client

Use Python 3.10+ and the single-session h-agent service at `431ae3a`.
The client has no runtime dependencies beyond the Python standard library. The host can start
it with `h-agent serve --client telegram SESSION` and owns its shutdown.
Keep one poller per bot.

## Startup

The host loads `h_ui.surfaces.telegram_fixed` with an isolated Python
interpreter. Install the package in that interpreter's environment or
use the host's trusted checkout option, `H_AGENT_UI_PATH`. Importing
the module alone starts no workers and opens no network connections.

| Environment variable | Required value |
| --- | --- |
| `BACKEND_URL` | Loopback HTTP service root without credentials, query or fragment |
| `BACKEND_TOKEN` | Private bearer supplied by h-agent |
| `TELEGRAM_BOT_TOKEN` | Private bot token |
| `TELEGRAM_ALLOWED_CHAT_IDS` | Exactly one positive private chat ID |
| `TELEGRAM_API_BASE` | Optional loopback HTTP Bot API for tests. The default uses Telegram HTTPS. |
| `XDG_STATE_HOME` | Optional absolute state root. Defaults to `~/.local/state`. |

Keep secrets out of command arguments and logs. A configuration or
capabilities failure exits with code 2. Telegram startup or fatal polling
errors exit with code 1. Normal shutdown exits with code 0.

## Chat behavior

Send text to submit a prompt. Unix paths such as `/var/log/messages`
remain text. Use `/start` or `/help` for instructions, `/status` for the
current session and run, and `/activity [on|off]` to toggle or set Activity.
The last 512 claimed update IDs and the Activity preference survive
restarts in an atomic mode-`0600` file under `$XDG_STATE_HOME/h-ui/fixed/`,
scoped by bot, provider, session and chat.

The eyes receipt follows admission even with Activity off. With tools and
Activity enabled, a rolling timeline shows up to 12 steps without tool
arguments or output. A separate plain-text message carries the answer.
Other turns stay in one bubble. Long final answers split losslessly at
4,000 UTF-16 units. Stop or `/cancel` preserves partial text as stopped.

## Narrow service API

The client checks capabilities at startup. The adapter also exposes a
liveness check. All routes under `/api/v1` require bearer authentication.

| Request | Purpose |
| --- | --- |
| `GET /healthz` | Check for `{"ok": true}` |
| `GET /api/v1/capabilities` | Read the fixed session and provider |
| `POST /api/v1/runs` | Send only `{"prompt": "..."}`. A 202 admits the run. A 409 means busy. A 503 permits a manual retry. |
| `GET /api/v1/runs/{id}/events?after=N` | Resume SSE after the last sequence. On 410, recover via run lookup. |
| `GET /api/v1/runs/{id}` | Read the current status and terminal result when available |
| `POST /api/v1/runs/{id}/cancel` | Request cancellation with an empty body. A 409 means the run already finished. |

The server retains four runs and up to 512 events or 4 MiB per run.
Lost submission responses and unavailable run IDs can leave an uncertain
outcome. The client never resends these prompts automatically.
A storage failure produces a warning and retains any response actually
provided by the service.

## Verification

Run the suite and demo from the checkout. The demo uses local HTTP
servers for both the Bot API and the narrow service.

```sh
python -m tools.run_tests
python3 -s tools/demo_telegram_fixed.py
```

For the opt-in live test, supply `H_UI_TEST_SINGLE_SERVE_URL` and
`H_UI_TEST_SINGLE_SERVE_TOKEN` through a private environment and rerun
the suite. It sends a prompt to the specified disposable h-agent session
using a loopback Bot API. No real Telegram account is needed.

For an offline archive check, use a venv with setuptools and wheel-building
support installed. Run outside the checkout.

```sh
python3 -m pip install --no-index --no-build-isolation /path/to/h-ui.tar.gz
python3 -I -c "import h_ui.surfaces.telegram_fixed"
```
