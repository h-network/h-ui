# Running the PoC core

The core has no polling loop. Use an authenticated surface worker and the
[private config](REPO-LAYOUT.md) to create one controller per bot and
backend authorization scope. Never pass the bot token as the surface ID.

```python
from pathlib import Path
from queue import Queue
from h_ui.adapters.agent_v1 import AgentV1
from h_ui.config import load_config
from h_ui.core import Controller, GetChatSnapshot, Shutdown

config = load_config()
adapter = AgentV1(config.backend, scope="my-deployment")
events = Queue()
core = Controller(adapter, state_dir=Path.home() / ".local/state/h-ui",
                  surface_id="telegram:" + config.telegram.bot_token.split(":")[0],
                  allowed_owners={str(n) for n in config.telegram.allowed_chat_ids if n > 0},
                  emit=events.put)
```

Check private chat type, sender identity and bot status at ingress. Only
dispatch authenticated owners. Group access remains disabled even for a
listed group. Use string chat IDs, prompt references and deduplication
keys. Call `core.dispatch(GetChatSnapshot(chat_id))` on a worker before
submitting. Use `ListTargets` for fresh discovery and `SelectTarget` when
there is more than one choice. Pass the snapshot's opaque IDs back unchanged.

`dispatch(SubmitPrompt(...))` returns the local turn ID or None. Render the
[events](CONTRACT-surface.md) in order on a separate consumer. The callback
must only enqueue. A receipt belongs to `TurnAccepted`, once. Stop uses
`CancelTurn(chat_id, turn_id)`. Finalize on the terminal event. An uncertain
submission requires manual reconciliation. Never resend it automatically.
`Shutdown(timeout_s)` requests Stop and bounds the wait for workers.

One process owns each state directory and surface namespace. Private files
retain target selection, Activity, session labels and bindings, and the most
recent 512 deduplication keys per owner. The namespace includes deployment
and surface identity. Change scope if the backing authorization scope
changes. Standalone sessions stay selected across CLI switches. The PoC
only implements list, new and select for named sessions. Recovery handles
are process-local. There is no replay of submissions after a restart.

## Verification

Run `python -m tools.run_tests` from the checkout. Live checks are opt-in.
Use an isolated h-agent with Claude available, tools disabled, local
inference and a disposable workspace. Set `H_UI_TEST_AGENT_URL` to the
service root and `H_UI_TEST_AGENT_BEARER_FILE` to a private file containing
the bearer alone. The tests send real prompts in fresh conversations, drop
a live SSE reader, check the original job, and cancel a separate run.

## Office mode

Construct `MeshV2(config.backend, scope="my-office")` from
`h_ui.adapters.mesh_v2` in place of `AgentV1`. The client checks the
operator identity, roster and target details. Configure `BACKEND_CA_FILE`
for a private CA. Verification stays enabled. Office controls are described
in [ACTIONS.md](ACTIONS.md). `GetOverview` returns the roster and optional
current ticket titles. `NewSession` rotates the selected memory-capable
agent's private thread. Cleanup of the old context runs separately and
emits `SessionWarning` if removal cannot be confirmed.

On h-mesh `cd7cfd41` and compatible offices, discovery reads operator
grants and limits from `GET /capabilities` and each target's paths,
presence, delivery warning and read-only tuning from `GET /agents`.
The server's selected path determines how the turn runs. Both headless
and tmux targets can advertise `envelope`. Only headless and openshell
use a run feed. The adapter checks the chosen target and grants again
before sending. Refresh the roster if discovery changed during selection.

Only HTTP 404 from `/capabilities` enables the older operator check via
`/whoami`. For legacy roster entries without a capabilities field the
adapter verifies `/agents/{name}` and derives support from `port_type`.
An explicit null or unusable capabilities record excludes that target.
Missing grants disable actions. Authentication, transport and malformed
response errors never trigger a retry with legacy permissions.

Interactive headless and openshell prompts hold the AG-UI POST open.
A dropped reader can trigger cancellation and cannot reattach. A manual
`CheckTurnStatus` can recover a correlated mailbox reply without a second
terminal event. A queued envelope uses the independent run or activity
feed and the shared mailbox. A message without matching source and
`in_reply_to` never supplies a final answer. tmux has no run cancellation
or memory. Attachment and administration controls remain disabled.

To run the office tests, set `H_UI_TEST_MESH_DIR` to a private, extracted
PoC bundle directory. The suite reads `ca.pem` and `poc.env` directly.
It uses `H_MESH_API_URL`, `H_MESH_API_TOKEN`, `H_MESH_HEADLESS_AGENT`
and `H_MESH_TMUX_AGENT` from that file. Only use a dedicated lab office
approved for real prompts, cancellation and deletion of fresh test
contexts. The tests never poll Telegram.

Set `H_UI_TEST_MESH_LEGACY_DIR` to a separate private bundle for a
pre-capabilities office such as `de32630c`. It needs `ca.pem` and a
`poc.env` with `H_MESH_API_URL` and `H_MESH_API_TOKEN`. Both discovery
checks expect a headless and a tmux agent. The legacy check uses only
GET requests. Run `python -m unittest -v tests.test_mesh_discovery`
for read-only checks on both offices.

For tmux, the controller queues sends in chat order. Once the office
accepts one envelope the next can be submitted. Only the newest turn
publishes activity. Older turns may still receive their own correlated
answers. Independent feed readers resume from their last cursor during
the process lifetime. Missing replies become uncertain after the bounded
wait and can be checked manually. Shutdown drops queued work before
submission and stops local observation of accepted tmux turns.

## Telegram surface

Run one poller per bot against the private `0600` config file
(`~/.config/h-ui/telegram.env` by default):

```sh
python3 -m h_ui.surfaces.telegram [--config /path/to/telegram.env] [--scope default]
```

The surface wires `TelegramApi`, fail-closed private-chat `AccessGate`
(group chats remain denied in the PoC), `LiveBubble` (best-effort `👀`
receipt after `TurnAccepted`, rolling 12-step HTML Activity + separate
plain-text answer, non-blocking inline `⏹ Stop`), and capability-driven
keyboards/pickers to `Controller` (`AgentV1` or `MeshV2`). End-to-end
surface checks in `tests/test_telegram_surface_live.py` reuse
`H_UI_TEST_AGENT_URL` / `H_UI_TEST_AGENT_BEARER_FILE` and
`H_UI_TEST_MESH_DIR` with a real loopback Bot API server.
