# Env-Only Office Telegram Surface (`h_ui.surfaces.telegram_office`)

Separate-process, environment-only entrypoint for the full `h-mesh` office
Telegram surface (`MeshV2` + `Controller` + `TelegramSurface`). Designed to be
started directly by the `h-mesh` launcher via `os.execve`:

```sh
python3 -I -u -m h_ui.surfaces.telegram_office
```

with empty `argv` (any extra `sys.argv` arguments are ignored) and `stdin`
connected to `/dev/null`.

## Environment Variables

All configuration is read strictly from environment variables (reusing
`h_ui.config` validation). Secrets (`BACKEND_TOKEN`, `TELEGRAM_BOT_TOKEN`) are
never logged or echoed in error messages.

| Variable | Required | Rules |
| --- | --- | --- |
| `BACKEND_KIND` | Yes | Must be `mesh`. |
| `BACKEND_URL` | Yes | `https://...` (with optional `BACKEND_CA_FILE`), or loopback `http://` (`127.0.0.1`, `[::1]`, `localhost`) without CA. No credentials, query, fragment, or whitespace. |
| `BACKEND_TOKEN` | Yes | Visible ASCII bearer token (`[!-~]+`). |
| `BACKEND_CA_FILE` | No | Absolute path to PEM CA bundle for HTTPS backends. |
| `TELEGRAM_BOT_TOKEN` | Yes | Standard `<bot_id>:<secret>` token. |
| `TELEGRAM_ALLOWED_CHAT_IDS` | Yes | Comma-separated **positive** private chat IDs only (`[1-9][0-9]{0,19}`). Negative (group) IDs and `0` are rejected with exit `2`. |
| `TELEGRAM_ALERT_CHAT_IDS` | No | Comma-separated positive private chat IDs; every recipient must be in `TELEGRAM_ALLOWED_CHAT_IDS`. |
| `H_UI_SCOPE` | No | Scope namespace for local state isolation (replaces `--scope`; default `default`). |
| `XDG_STATE_HOME` | No | Absolute state directory root; local state is stored under `$XDG_STATE_HOME/h-ui` (default `~/.local/state/h-ui`). |
| `TELEGRAM_API_BASE` | No | Loopback `http://` Bot API base for offline demos/tests (`127.0.0.1`, `[::1]`, `localhost` only). Defaults to `https://api.telegram.org`. |

## Startup, Shutdown, and Exit Codes

- **Zero-side-effect import:** `importlib.util.find_spec("h_ui.surfaces.telegram_office")`
  and `import h_ui.surfaces.telegram_office` under `python3 -I` with an empty
  environment read no env vars, open no sockets, and start no threads.
- **Fail-fast config & auth:** Invalid environment variables, invalid/unreadable
  `BACKEND_CA_FILE`, non-`mesh` backend kind, HTTP `401`/`403`, or missing
  operator capabilities exit `2` immediately without waiting.
- **Transient backend startup retry:** Transient startup failures
  (`ConnectionRefused`, interrupted connection, HTTP `502`/`503`/`504`) are
  retried with exponential backoff (`0.25 s` -> `2.0 s`) up to `~30 s`, then
  exit `2`. A `SIGTERM` during startup backoff exits `0` immediately.
- **Signals & logging:** `SIGTERM`/`SIGINT` aborts held Telegram long-polls,
  shuts down `Controller` (including the alerts SSE watcher) and workers within
  seconds, and exits `0`. `stdout` and `stderr` are line-flushed with no secrets.
- **Exit codes:**
  - `0`: normal shutdown (`SIGINT` / `SIGTERM`)
  - `1`: Telegram API startup or fatal polling error (`400`/`401`/`403`/`404`/`409`)
  - `2`: invalid configuration, TLS/CA failure, backend auth/capability error, or backend startup timeout

## Verification

Offline tests (config validation, `python3 -I` import check, startup retry and
timeout, exit codes `0`/`1`/`2`, `SIGTERM` shutdown, and loopback office flow):

```sh
python3 -m tools.run_tests
```

Opt-in live read-only check against an `h-mesh` office (runs `/overview`,
`/board all`, `/usage`, and unauthorized-chat silence against a loopback Bot API;
zero writes, zero inference turns, zero real Telegram traffic):

```sh
H_UI_TEST_MESH_URL=https://127.0.0.1:8080 \
H_UI_TEST_MESH_TOKEN=<operator-bearer> \
H_UI_TEST_MESH_CA=/path/to/ca.pem \
python3 -m unittest tests.test_telegram_office.TelegramOfficeLiveReadOnlyTests
```
