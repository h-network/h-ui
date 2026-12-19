# Proposed h-ui repository layout

This checkout is a Python source tree for the [shared UI](HLD.md).
It contains importable package boundaries, a private config reader and
creator, and a test runner. Importing the package performs no I/O. There is
no launcher, poller, backend implementation or release artifact yet.

## Source boundaries

```text
h_ui/
    __init__.py
    config.py             read or create one private config at startup
    core/__init__.py      shared decisions and language-neutral UI concepts
    adapters/__init__.py  backend protocol implementations
    surfaces/__init__.py  input and rendering
tests/
    __init__.py
    test_config.py
    test_run_tests.py
tools/
    __init__.py
    run_tests.py
docs/
```

The proposed dependency direction follows the [contract](CONTRACT.md).

- **Core** owns intents, UI events, adapter interfaces, allowed actions,
  session ownership and the turn lifecycle. It imports neither concrete
  adapters nor surfaces. A local turn ID exists before any network request.
- **Adapters** implement the core interfaces. Future `adapters/agent_v1`
  and `adapters/mesh_v2` own their authenticated HTTP, SSE parsing, wire IDs
  and cursors. No product internals, Redis, tmux or vendor CLI dependencies.
- **Surfaces** translate user actions to intents and render core events.
  Future `surfaces/telegram` owns the Bot API, callbacks, message limits and
  formatting. A later web surface can use the same core.
- **Startup** wires these together. Read the file once, give only
  `BackendConfig` to the chosen adapter and `TelegramConfig` to the Telegram
  transport and access check. Neither the core nor any UI event needs
  credentials. The host owns backend startup and workspace policy.

This proposal uses the standard library on POSIX and Python 3.10+ syntax.
The host launch interface, managed bearer handoff, distribution format,
install paths and release pinning remain open.

## One private file

The default path is `~/.config/h-ui/telegram.env`. An absolute
`XDG_CONFIG_HOME` replaces `~/.config`. No other environment setting
overrides file content. The proposed keys below use placeholders. Replace
them before creating the file, and keep it outside the checkout.

```text
BACKEND_KIND=agent
BACKEND_URL=http://127.0.0.1:8765
BACKEND_TOKEN=<service bearer without the Bearer prefix>
TELEGRAM_BOT_TOKEN=<BotFather token>
TELEGRAM_ALLOWED_CHAT_IDS=123456,-100123456
```

| Key | Meaning |
| --- | --- |
| `BACKEND_KIND` | `agent` for REST v1 or `mesh` for REST v2. |
| `BACKEND_URL` | Service root, optionally with a reverse proxy path prefix. Use HTTPS, or HTTP on `127.0.0.1`, `[::1]` or `localhost`. No user information, query or fragment. |
| `BACKEND_TOKEN` | Nonempty visible ASCII without spaces. Use the submitting bearer for h-agent or the office operator bearer for h-mesh. |
| `BACKEND_CA_FILE` | Optional absolute path to the backend's trusted CA. The future transport must verify certificates and hostnames. The loader only checks the path form. |
| `TELEGRAM_BOT_TOKEN` | Bot identifier followed by a colon and its token suffix. Use one poller per bot. |
| `TELEGRAM_ALLOWED_CHAT_IDS` | Required comma-separated decimal IDs, each with 1–20 ASCII digits and an optional minus sign. Group access requires an explicitly listed negative ID. One malformed entry rejects the whole file. |

The file is UTF-8 data with one literal `KEY=value` per line. Blank lines
and whole-line `#` comments are allowed. The first equals sign separates
the key. Further equals signs and inline hashes are literal. Shell quoting,
substitution and `export` syntax have no special meaning. Never source the
file. Duplicate, unknown, empty or missing required settings fail validation.

For initial setup, a host can call `h_ui.config.create_config(text)` with
the complete contents in memory. It validates first, creates a missing
`h-ui` directory privately and creates the file exclusively with mode
`0600`. It refuses to overwrite an existing file. For manual setup, create
the private file with mode `0600` **before** entering credentials.
`load_config()` checks the open file's type, effective user ownership and
exact mode before reading. It rejects final symlinks. Both functions accept
an explicit `path` for isolated tests. Never log the input or serialize
the config records, even though their repr omits token fields.

Keep mutable state such as session labels, ownership, deduplication keys
and feed checkpoints separate from this file. Storage choices are pending.

## Run the tests

From the checkout root, run `python -m tools.run_tests`. No installation
or service credentials are required. The runner discovers `tests/test*.py`
with `unittest` and prints collected and passed counts. It counts only
successful test cases as passed. Failures, errors, unexpected successes
and empty discovery exit nonzero. Add an `__init__.py` in nested test
directories for discovery.

The tests exercise real temporary files and the runner itself. Future
backend integration checks need real services and isolated credentials.
