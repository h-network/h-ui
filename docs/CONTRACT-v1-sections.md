# Proposed replacements for contract sections 2, 3 and 6

Draft for integration into [CONTRACT.md](CONTRACT.md). These are shared
client semantics. The field names below do not require new backend routes.

## 2. Capability model

The core computes effective actions when displaying controls and again at
dispatch. An action requires backend and target support, a compatible path
when applicable, caller permission and enablement in this client release.
Missing support or permission denies the action. Discovery never makes an
inference request.

```text
Backend { kind: agent | mesh, api_version, auth_ok, instance_id,
          session_scope: backend | target }
Target  { id, label, port_type: cli | headless | openshell | tmux,
          cli?, presence: working | idle | offline | unknown,
          delivery_unverified: bool }
Grants  { office_grants: Set[OfficeAction], target_grants: Map[Target.id, Set[TargetAction]] }
TargetCaps { paths: [PathCaps], selected_path: PathCaps,
          supports_history, supports_named_sessions, supports_new_session,
          supports_attachments, tuning, limits }
PathCaps { path_id,
           supports_streaming, text_granularity: delta | message | both | none,
           supports_activity, supports_cancel, supports_reattach,
           supports_feed_resume, status_lookup: job | delivery | none }
Tuning  { model: {mode: fixed | allowed | unrestricted | none,
                  fixed?, choices[]},
          efforts[], accounts[{name, state}], profile_fixed,
          profiles[{name, default_history_turns?}] }
Limits  { prompt_bytes?, history_turns?: {default, max},
          history_age_seconds?: {default, max}, history_budget_bytes?: {default, max} }
```

`instance_id` is a stable local namespace for one backend deployment and
authorization scope. Keep it independent of short-lived credentials.
`Target.id` is a local reference within that namespace. Keep presence and
delivery warnings separate from permission. Preserve `working` and `idle`
from mesh, use `unknown` when unavailable, and require explicit evidence
for `offline`.

`path_id` is an opaque key. The core selects the interactive path from the
supported paths. Show a path only when it is available for that action.
Office actions such as overview require `office_grants`. Target actions
such as submit and cancel require the selected target's grants.

| Path | Live output and activity | Stop | Recovery |
| --- | --- | --- | --- |
| Standalone job | Provider-specific text and tool events | Yes | Same job by sequence, authoritative job status |
| Headless or openshell AG-UI | Live assistant text and tool events | Best effort | No reattach. Disconnect requests cancellation before completion. Delivery and mailbox checks remain possible. |
| Headless or openshell envelope | Run feed drafts and tool events, mailbox answer | Best effort | Retained feeds by cursor, delivery check |
| tmux envelope | Agent activity and asynchronous mailbox messages | No | Retained feeds by cursor, delivery check |

- `supports_streaming` describes live assistant output. Whole-message output
  can still arrive during execution. Agent activity alone does not imply
  assistant streaming or a turn terminal. `supports_reattach` is specific
  to a resumable turn reader. `supports_feed_resume` covers independent
  subscriptions and is bounded by feed retention.
- **Standalone** exposes one CLI target per available provider from
  `GET /api/v1/capabilities`. Preserve provider streaming mode, prepared
  accounts, granted profiles and their recall defaults, efforts and limits.
  A hosted null model allow-list means unrestricted well-formed names.
  In unrestricted mode the choices are preference suggestions only.
  An empty list grants no explicit choice. A fixed local model allows no
  override. Model authorization by the vendor remains unverified. Omit
  inherited selectors. Empty effort is an explicit choice and zero history
  disables recall for that turn.
- **Mesh** uses `GET /whoami`, `GET /agents` and `GET /agents/{a}` at the
  pinned revision. Exclude infrastructure participants and unknown port
  types. Token authority bounds the actions a caller can receive. A shared
  operator token conveys no individual chat policy. There is no live
  tuning. Headless and openshell support memory. The PoC enables only
  starting fresh on those targets. Attachment support on envelopes does
  not imply shared context or PoC enablement.

## 3. BackendAdapter interface

```text
backend_info() -> Backend
list_targets() -> [Target]
capabilities(target) -> TargetCaps
grants(owner) -> Grants
submit(target, path_id, session?, text, opts, cancel_signal)
    -> Accepted(handle) | Rejected(code, message) | Uncertain
events(handle) -> stream of TurnEvent
cancel(handle) -> requested | already_terminal | unsupported | unknown
status(handle) -> JobSnapshot | DeliverySnapshot | Unknown | Unsupported
sessions.history(session, before?, limit?) -> HistoryPage
sessions.delete(session) -> deleted | absent | busy | failed | uncertain
```

The core creates an opaque local `turn_id` before I/O, checks ownership,
deduplication and busy state, and freezes target, session and path for that
turn. Explicit rejections, including `busy`, produce no acceptance. A lost
POST response is `Uncertain`. Never switch paths or replay an uncertain
request. The core emits `TurnAccepted` once from `Accepted(handle)`, even
when a reader reconnects. Queue acceptance makes no promise of execution.

The adapter owns the handle, wire IDs, cursors and reader lifetime. AG-UI
submission opens the response stream. `events` consumes that same response.
The adapter closes it on terminal, abort or shutdown. Keep reading through
tool calls and quiet periods. Emit a new local `segment_id` for each new
assistant message after tools or AG-UI message change. Append `text_delta`
only within the current segment. A new segment or `text_message` replaces
the draft. Only the authoritative final text can complete an answer.
Normalize progress to `kind = input | tool | output`, optional local
`call_id`, name and `state = started | completed | interrupted`. Keep tool
arguments, commands and output private.

Stop signals a pending submission without blocking the caller. Abort before
dispatch when possible and emit `cancelled` without acceptance. After
dispatch, record the request until a handle exists or interrupt a held
connection if needed. If the outcome is lost,
report `uncertain`. A 202 cancellation request cannot establish a cancelled
terminal. For AG-UI cancel with the server `X-H-Mesh-Stream-Id`. For an
envelope use its returned `stream_id`. Keep these IDs inside the adapter.

Standalone status can recover the authoritative terminal after a replay
gap. Mesh delivery status reports routing. Check retained feeds and
correlated mailbox replies separately. Running turns can become uncertain.
Use `outcome = completed | failed | cancelled | uncertain` and keep
`error_code` and redacted `error_text` separate from `final_text`.
Cancellation has no final text. A `storage_failed` failure keeps generated
text with a persistence warning. A `reply_unavailable` warning means
execution completed with no authoritative reply available yet. Set
`can_check_status` only with a usable recovery reference. Check the original
frozen path. Return a `TurnCheckResult` with a status summary or recovered
answer for that same turn. Deduplicate against prior delivery and never
emit a second `TurnTerminal`.

The core owns session listing and labels. Adapter history and deletion
take an already authorized session reference. The optional `before` is a
local page reference bound to that session. Wire cursors remain private
to the adapter. An optional `OfficeAdapter` supplies overview, boards,
ticket creation, lifecycle, hiring, providers, broadcast, alerts and office
usage. Gate each operation independently. One-off target selection is a
core routing choice and leaves the saved selection unchanged.

## 6. Ownership and sessions

Define `owner` using the surface instance and authenticated user or chat.
For an explicitly allowed group the chat is the shared conversation owner.
Authorize each actor and action separately. Bind every local turn, session,
page reference and pending confirmation to the owner. Check the binding on
every operation, including Stop, status, history and delete.

| Session scope | Private index key | Selection behavior |
| --- | --- | --- |
| `backend` (standalone) | owner + backend instance | Keep the conversation and recall preferences across CLI switches. Reset CLI-specific model, effort, account and non-fixed profile. |
| `target` (mesh) | owner + backend instance + agent | Keep one active thread per memory-capable target in the PoC. No memory controls on tmux. |

Each index holds owned references and an optional `active_session`. List
only owned sessions. Never populate the index from a scope-wide or
agent-wide listing. Standalone create, select and rename are local.
Confirm deletion and preserve the index on failure or uncertainty. After
deleting the active session, set `active_session = None` until selection
or a new prompt. Distinguish an empty local session from lost history.

For mesh, starting fresh rotates the thread ID and persists the new binding.
Forgetting the previous context is best effort. Report cleanup failure
without claiming erasure or reusing the old thread. Keep thread IDs private.

Persist selections, preferences, owned session references and recent
deduplication keys. Checkpoint a mutating intent before backend dispatch.
An interrupted dispatch requires reconciliation before any retry. The
backend owns history and model recall. Keep each feed checkpoint scoped
to its backend, participant, feed and filter.

Route a mailbox reply to a turn only when both the source agent and
`in_reply_to` match the saved submission. Suppress duplicates already
delivered through AG-UI. An uncorrelated tmux reply cannot finalize a turn.
Route unsolicited messages and alerts only to explicitly designated,
authorized recipients. With no destination, leave them unassigned.
