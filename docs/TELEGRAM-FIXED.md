# Fixed-Session Standalone Telegram PoC (`h_ui.surfaces.telegram_fixed`)

Narrow standalone Telegram surface for a single fixed positive private chat ID
and a single fixed loopback `h-agent` conversation (ticket `64e57e90`, narrow
API `h-agent-core 3dfc7df0` / `b92064e`).

## Scope

- **Supported:** text prompts (including Unix paths), `/start`, `/help`,
  `/status`, persisted per-chat `/activity [on|off]`, best-effort `👀` receipt
  after backend admission (even with Activity off), streaming text + rolling
  12-step HTML Activity (`M1`, tool names/states only) with separate plain-text
  answer (`M2`), non-blocking inline `⏹ Stop` and `/cancel`, restart-persistent
  `update_id` deduplication (`0600` atomic state under `$XDG_STATE_HOME/h-ui/fixed/`),
  and authoritative final delivery (`completed`, `cancelled` with partial text,
  `failed` including `storage_failed` showing the safe failure plus persistence
  warning without inventing text — keeping a `response` only if a terminal ever
  carries one, `503` start failure allowing manual user retry, `uncertain`
  without automatic resubmission).
- **Omitted by design:** target/CLI/session/model/effort/memory/usage/settings
  switching, persistent reply keyboard, `h_ui.core` dependency, attachments,
  voice, and group chats.

## Launch & Launcher Compatibility

h-ui is a module, not a launcher: the host project (h-agent) owns the loopback
API and starts and reaps this client as a separate Python process. With
`h-agent serve --client telegram`, h-agent runs `python3 -I -c` with
`runpy.run_module("h_ui.surfaces.telegram_fixed", run_name="__main__")`. That
way the module loads from the interpreter's site-packages or from a trusted
checkout named in `H_AGENT_UI_PATH`. A bare `python3 -I -m` only works when
the package is already importable in isolated mode.

It runs strictly from environment variables (ignores `sys.argv` completely).
For a manual run:

```sh
PYTHONPATH=/path/to/h-ui \
BACKEND_URL=http://127.0.0.1:8080 \
BACKEND_TOKEN=<bearer> \
TELEGRAM_BOT_TOKEN=<bot_id>:<secret> \
TELEGRAM_ALLOWED_CHAT_IDS=<single_positive_chat_id> \
python3 -s -m h_ui.surfaces.telegram_fixed
```

Optional for offline demos/tests: `TELEGRAM_API_BASE=http://127.0.0.1:<port>`
(loopback `http://` only; defaults to `https://api.telegram.org` when unset).
Optional `XDG_STATE_HOME` controls where the private `0600` per-bot state file
(last 512 claimed `update_id`s and `/activity` preference) is persisted
(`$XDG_STATE_HOME/h-ui/fixed/`, fallback `~/.local/state/h-ui/fixed/`).

### Presence Check, Validation & Exit Codes

- Importing `h_ui.surfaces.telegram_fixed` (e.g. under `python3 -I` in launcher
  `check` mode) has **zero side effects** — it reads no env vars, opens no
  sockets, and spawns no threads.
- `BACKEND_URL` and optional `TELEGRAM_API_BASE` must be loopback `http://`
  (`127.0.0.1`, `localhost`, `::1`) without credentials, query, or fragment.
- `TELEGRAM_ALLOWED_CHAT_IDS` must contain **exactly one** positive integer ID.
- Exit codes:
  - `0`: normal shutdown (`SIGINT` / `SIGTERM`, stops promptly well within 5 s)
  - `2`: invalid configuration or backend startup/capabilities failure
  - `1`: Telegram startup or fatal polling error (exits promptly; never hangs)

## Narrow Backend API (`h-agent-core 3dfc7df0` / `b92064e`)

Only `GET /healthz` is unprefixed; every other route uses the `/api/v1` prefix
and requires `Authorization: Bearer <token>`:

- `GET /healthz` -> `200 {"ok": true}`
- `GET /api/v1/capabilities` -> `{"session": "<name>", "provider": "<name>"}`
- `POST /api/v1/runs` with exact JSON body `{"prompt": "..."}` (`Content-Type: application/json`) -> `202 {"run_id", "status"}` (`409` busy;
  `503` runner failed to start within 10 s -> rejected submit with safe message
  allowing manual user retry, never auto-retried)
- `GET /api/v1/runs/<id>` -> `{"run_id", "status", "result"?}`
- `GET /api/v1/runs/<id>/events?after=<N>` -> SSE (`id: <sequence>`, `data: <JSON>`);
  server retains only the last 4 runs and last 512 events (4 MiB) per run:
  `410` (`replay_expired`) falls back to polling `GET /api/v1/runs/<id>` for
  the result; `404` (`not_found`) or lost `POST` ends `uncertain` without
  resubmitting. Terminal `run.failed` in the narrow service carries
  `error: {code, message}` only (no `response`, including for `storage_failed`);
  the surface shows the safe failure plus a persistence warning without
  inventing answer text (and preserves a `response` only defensively if a
  terminal ever carries one).
- `POST /api/v1/runs/<id>/cancel` (empty body) -> `202` running, `409`
  (`finished`) already finished (read `GET /api/v1/runs/<id>`), `404`
  (`not_found`) unknown/evicted run

## Offline QA Demo

Run with zero external network or Telegram traffic (the loopback Bot API
recorder and narrow SSE fixture live strictly under `tools/`, never in the
shipped `h_ui` package). Scenario 5 demonstrates the realistic narrow-service
`410 replay_expired` -> `GET` recovery with `storage_failed` carrying no
`response`; Scenario 6 is explicitly labelled **`[SYNTHETIC]`** to exercise
defensive preservation if a `storage_failed` terminal ever carries a
`response`:

```sh
python3 -s tools/demo_telegram_fixed.py
```

Optional live loopback check against a running `h-agent-core/single-serve`:

```sh
python3 -s tools/demo_telegram_fixed.py \
  --backend-url http://127.0.0.1:<port> \
  --backend-token-file /path/to/h-agent-serve.token
```

(`--backend-token <bearer>` is also accepted.)
