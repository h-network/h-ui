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
