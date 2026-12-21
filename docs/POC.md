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
changes. Standalone sessions stay selected across CLI switches. Recovery handles
are process-local. There is no replay of submissions after a restart.

## Standalone CLI availability

Only installed, available providers with no reported failure reason appear
in the keyboard or picker. The adapter checks each provider separately.
An unfamiliar reason or account state disables that CLI. A known `missing`
optional account still permits a usable service default. An unusable
default disables the provider with `account_unavailable`.

`BackendSummary.unavailable_clis` carries display-only pairs of CLI name and
normalized reason. Telegram shows local explanations in `/cli`, `/status`
and `/settings`. Unknown values get a generic explanation. Account names
and raw service diagnostics stay out of these messages. If no CLI is
available, `/start` and `/help` explain why. Use `/cli` to refresh discovery.

## Standalone sessions

Use `ListSessions` and `SelectSession` with the owner's local session IDs.
Confirm before dispatching `NewSession` on h-agent. Render status and help
from the snapshot. `RenameSession(chat_id, session_id, label, dedup_key)`
acts on the active session. Names must be unique in the chat and contain
1–48 printable characters after trimming.

Bind a single-use delete confirmation to the owner, active session ID and
original menu. On confirmation, dispatch
`DeleteSession(chat_id, session_id, dedup_key, confirmed=True)` on a worker.
Core rejects stale IDs, unconfirmed requests and attempts during a turn.
While deletion is pending, the owner cannot start a turn or change sessions.
Other chats can continue.

The adapter deletes only the private conversation bound to that ID.
An empty conversation may have no transcript (HTTP 404). A busy session,
transport failure or invalid success response keeps the local entry and
usage intact. After success, usage and recovery references are cleared.
No other chat becomes active. Resume an existing chat explicitly or send
a prompt to allocate the next unused `Chat N`. The counter survives deletion
and restart. Mesh continues to use per-target thread rotation only.

## Tuning and usage

Use the selected target's `effective_actions` to decide which standalone
controls are editable. Each setter takes an optional final `dedup_key`,
returns the updated `ChatSnapshot` and emits `ChatStateChanged`. Render
the resolved labels from `snapshot.tuning`. A submitted turn retains its
original options even when the owner changes settings during the run.

| Action | Intent | Rules |
| --- | --- | --- |
| `model` | `SetModel(chat_id, model)` | A fixed model is display-only. An empty allow-list disables selection. An unrestricted model accepts a valid REST v1 name, including names outside the suggestions. `None` clears an editable override. |
| `effort` | `SetEffort(chat_id, effort)` | Choose an advertised string. `""` explicitly requests native defaults if offered. The initial inherited setting omits the field. Null is invalid. |
| `memory` | `SetMemory(chat_id, history_turns)` | Use an integer from zero through the advertised maximum. Zero disables recall while successful exchanges can still be saved. `None` restores the service default. |
| `usage` | `GetUsage(chat_id)` | Read the active session's last run and per-target totals. |

Tuning is stored in the private owner index. New sessions retain tuning.
A CLI change preserves the conversation and recall setting, and clears
model and effort. Settings excluded by refreshed capabilities are omitted.

`GetUsage` returns a `UsageSnapshot`. Standalone usage lasts for the
controller lifetime. `last_run` keeps the CLI label, incomplete flag and
numeric terminal counters, including explicit zeros. Nested names use
dotted paths. `session_totals` maps local target IDs to sums of individual
token counters. Counters may overlap, so avoid summing different fields
into one token count. Missing usage leaves earlier session totals intact.

In office mode, check `snapshot.backend.effective_office_actions` for
`usage`. Only a granted office can fetch the read-only `GET /usage`
report. The result populates `office_summary` with reported USD totals
and per-agent counters. Per-agent `runs` counts headless runs. Headless
native counters carry no inferred price. The legacy fallback grants no
office usage. Both mesh versions keep live tuning disabled.

## Verification

Run `python -m tools.run_tests` from the checkout. Live checks are opt-in.
Use an isolated h-agent with Claude available, tools disabled, local
inference and a disposable workspace. Set `H_UI_TEST_AGENT_URL` to the
service root and `H_UI_TEST_AGENT_BEARER_FILE` to a private file containing
the bearer alone. The tests send real prompts in fresh conversations, drop
a live SSE reader, check the original job, and cancel a separate run.
Use a fixed local model with native effort enabled and terminal usage
counters for the tuning check.

The optional hosted-policy test only performs discovery. Set
`H_UI_TEST_POLICY_URL` to a separate hosted-mode h-agent service root
with Claude installed. Set `H_UI_TEST_POLICY_DIR` to a private directory
with three separate bearer files named `allowed`, `empty` and
`unrestricted`. Configure their respective scopes to allow only
`sonnet` and `opus`, deny all explicit models and efforts, and leave
the model list unrestricted. This test never submits a hosted turn.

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

## Office routing, boards and alerts

After priming the roster, submit a leading `@agent message` unchanged.
Only the first token can route. Names ignore ASCII case, and the body may
contain more mentions. An empty body or unavailable colleague triggers a
safe error. Already parsed prompts can use a local `target_override` ID.
The chosen target owns this turn's path and thread. The sticky selection
stays unchanged. Use `parse_mention` to bypass a missing-selection picker
for explicitly addressed messages.

Use `GetOverview(chat_id)` for the whole roster with current work.
With `board_read`, `GetBoard(chat_id)` reads the selected board and
`GetBoard(chat_id, "all")` reads all colleague boards. Each `BoardEntry`
contains its target, doing titles, up to ten todo titles, held titles and
a done count. The adapter excludes infrastructure agents.

With `alerts`, `GetAlerts(chat_id, limit=10)` returns recent watchdog
events in chronological order. Background delivery is opt-in. Pass
`alert_recipients` to the controller as a collection of explicitly
designated owner IDs. For Telegram, use strings from the optional
`TELEGRAM_ALERT_CHAT_IDS` setting. An empty set starts no reader.
Only allowlisted recipients get `OfficeAlert` events, one per owner.
Credential alerts omit account identifiers and raw evidence.

On first use the reader paginates to the true tail. It then follows
`/alerts/stream`, saving the cursor after enqueue in private state scoped
by surface, deployment and recipient set. Reconnects and restarts resume
from that cursor. Shutdown interrupts the held connection. Delivery to
the surface queue does not guarantee delivery by the messaging service.
The live replay test requires a retained watchdog event.

## Confirmed office writes

Use `board_write` for `AddTicket` and `agents_admin` for
`ControlTarget` with `pause` or `resume`. Require a fresh, explicit
confirmation for each action, including an undo. Bind the exact payload,
local target ID, owner and original message to a single-use menu. Expire
stale menus and clear the controls immediately after a tap. Pass
`confirmed=True` and one stable, nonempty `dedup_key` for that confirmation.
Never generate a different key for another tap on the same confirmation.

The controller consumes the key in private state before network I/O.
Duplicates return `None`. The adapter rechecks the grant and roster.
A successful dispatch returns `OfficeWriteResult` with status `queued`.
An ambiguous response requires checking the office before trying again.
The adapter never retries a write. Ticket creation accepts priorities
`low`, `normal` and `high`, defaulting to `normal`. The REST API requires
a description, so a skipped description uses the title. Show that fallback
in the confirmation.

`Broadcast(chat_id, text, dedup_key, confirmed=True)` requires the
`broadcast` office action. Show the full message and the office-wide
destination before confirmation. This sends one plain Message through
`POST /agents/all/envelopes`. The adapter checks the current colleague
roster and envelope size before sending. A queued result has
`target_id=None` and `target_label="All"`. It gives no guarantee that
every recipient opened the message. This operation creates no local turn,
does not change the selected chat target and is never retried automatically.

On h-mesh `cd7cfd41` the switch forwards to every registered participant
except the sender. That includes the fixed host. Its lifecycle-only port
dead-letters an ordinary Message, so delivery can remain partial even when
colleagues acknowledge. Inspect the office feed before considering any
further action.

The regression suite never broadcasts. `H_UI_TEST_BROADCAST_AFTER` can
point to the feed cursor immediately before the single approved PoC
broadcast while it is retained. The read-only check verifies one stream
and one copy for each of the four colleagues and the host.

The live write test is separately opt-in. Set `H_UI_TEST_MESH_WRITES=wt-tmux`
only for an approved, initially unpaused disposable `wt-tmux` in the
dedicated PoC office. Keep exclusive use of that target during the test.
It verifies host delivery of pause and resume, resumes in a cleanup block,
checks one ticket reaches the board after resume, and deletes only its
own uniquely titled test ticket. The office API does not expose a paused
flag. Request a separate state check if delivery cannot be confirmed.

## Office membership

Hire and retire operate only on h-mesh. Each confirmation binds the
owner, message, original menu and exact choices to a single-use key.
Both intents return `OfficeWriteResult(status="admitted")` on HTTP 202.
The host applies the request asynchronously. Refresh the roster before
reporting a completed change. An ambiguous response requires checking
the roster. Never automatically repeat a membership request.

- **Hire** requires both `agents_admin` and `providers` in the effective
  office actions. Use `ListProviders(chat_id)` for the provider names
  and model choices. The CLI and port options follow the REST v2 schema.
  The surface receives no provider URLs, tokens or credential metadata.
  Show name, CLI, port, provider and model before the final
  `HireAgent(..., confirmed=True)`. For tmux, show the provider default
  and omit the model selector. Recheck the catalog before submitting.
- **Retire** requires `agents_admin`. Present only the IDs in
  `snapshot.retirable_target_ids`. Infrastructure and the current
  selection are excluded. After the operator types the name exactly,
  ask separately for confirmation. Dispatch
  `RetireAgent(chat_id, target_id, confirm_name, dedup_key, confirmed=True)`.
  Core rechecks selection and live identity. A failed operation leaves
  the chosen target, threads and preferences intact.

The destructive integration check is off by default. Only for a coordinated
PoC test, point `H_UI_TEST_HIRE_DIR` at the private PoC bundle. The test
requires the exact baseline roster and creates a random `wt-hire-<n>`
headless Claude agent using the discovered local provider. It waits for
the agent to appear, verifies its identity, retires only that test agent,
waits for HTTP 404 and compares the full roster to the original. This
ownership restriction is for the test. Production eligibility depends
on grants, agent type and the current selection.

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
keyboards/pickers to `Controller` (`AgentV1` or `MeshV2`). Persistent
controls and slash commands (`Model`, `Effort`, `Memory` / `/recall`,
`Usage`, `Settings`, `Sessions`, `/rename`, `/delete`, `New chat`,
`Overview`, `/board [all]`, `Add ticket`, `Lifecycle`, `Hire`, `/retire`,
`Alerts`, `Broadcast`, `/status`, `/help`) are shown strictly from
`effective_actions` and `effective_office_actions`; a fixed
local-inference model (`tuning.model.mode == "fixed"`) is displayed
read-only with no picker, standalone `/new` and `/delete` require explicit
inline confirmation (failed deletes preserve the active session; confirmed
deletes clear it to `No active chat`), and unsupported controls are hidden.
In office mode, leading `@agent <message>` prompts route one turn without
changing the sticky target (bypassing the missing-selection picker),
configured `TELEGRAM_ALERT_CHAT_IDS` are forwarded as `alert_recipients`
so live `OfficeAlert` events render per recipient, and granted office
writes (`/addticket`, `/lifecycle`, `/broadcast`, `/hire`, `/retire`) run
behind single-use confirmation menus bound to stable deduplication keys
(clearing buttons before network I/O, showing `queued` or `admitted`
only, requiring a fresh confirmation for Undo, warning that broadcasts
reach the whole office including the host copy, requiring discovered
providers/models for `/hire` with provider-default omission on `tmux`,
requiring exact case-sensitive typed name + separate confirm for `/retire`
on `retirable_target_ids` only, and declining `edited_message` while a
wizard prompt is open). End-to-end surface checks in
`tests/test_telegram_surface_live.py` reuse `H_UI_TEST_AGENT_URL` /
`H_UI_TEST_AGENT_BEARER_FILE` and `H_UI_TEST_MESH_DIR` with a real
loopback Bot API server. For the narrow single-chat fixed-session
standalone PoC (`h_ui.surfaces.telegram_fixed`) and its offline QA demo,
see [TELEGRAM-FIXED.md](TELEGRAM-FIXED.md).
