# Backend differences for the shared UI

**Choose the turn path before sending.** A standalone job survives a lost
reader. A live office turn asks the server to cancel on disconnect. An office
envelope can outlive its readers, who can catch up while feed records remain.
Switching paths after an uncertain submission risks running the prompt twice.

This comparison supports the [draft HLD](HLD.md). It describes
[h-agent REST v1 1.0.0 at c5069be](https://github.com/h-network/h-agent/tree/c5069be80f2ea90f827dfb5634384b4d307c5c9a/api/v1)
and [h-mesh REST v2 and AG-UI 1.0 at de32630](https://github.com/h-network/h-mesh/blob/de32630c5887e2afbe3a0139bb7b512d5929fc3f/docs/building-clients.md).
Below, prepend `/api/v1` to standalone paths. Office paths start at the API
root. `{a}` is the selected office agent.

| Turn path | Acceptance and handle | Where the answer comes from | Reader disconnect | Stop |
| --- | --- | --- | --- | --- |
| h-agent job | 202, server `run_id` | Terminal event or job status | Reattach by sequence | Cancel job |
| h-mesh headless or openshell, AG-UI | 200 SSE, server `X-H-Mesh-Stream-Id` | Last assistant message on success | Best-effort cancel, no reattach | Request cancel by server ID |
| h-mesh headless or openshell, envelope | 202 queued, body `stream_id` | Correlated mailbox reply | Resume independent feeds by cursor | Request cancel by server ID |
| h-mesh tmux, envelope | 202 queued, body `stream_id` | Mailbox, correlation optional | Resume mailbox and activity by cursor | No run cancellation |

## Capabilities and target selection

- **Standalone.** Send a bearer on every API call. Only `GET /healthz` at
  the server root is public. Read [`GET /capabilities` for the caller's scope](https://github.com/h-network/h-agent/blob/c5069be80f2ea90f827dfb5634384b4d307c5c9a/docs/service-policy.md).
  Use provider `available`, streaming mode, allowed models, efforts, prepared
  accounts, granted profiles and prompt/history limits. A prepared account
  does not prove model access. In local mode the model is fixed, named
  accounts are unavailable and agy is unavailable. Omit unused selectors.
  Explicit null is invalid and an empty effort requests native defaults.
- **Office.** Every route requires a bearer. Check `GET /whoami` for office,
  participant and allowed kinds. The operator token enables the UI. A
  cooperation token only allows identity lookup, sending `Message` and
  reading its own mailbox. There is no `/capabilities` at this revision.
  Read `GET /agents` → `agent_details[].port_type`, then `GET /agents/{a}`
  for current type and presence. Exclude infrastructure participants such
  as `api` and `host`. Presence describes activity only. Recheck
  the selection after a roster change. Unknown types get no inferred actions.
- **Office settings.** CLI and provider are chosen at hire. Model and effort
  at hire require headless or openshell. No per-turn tuning or live CLI
  switch is available. Boards, hiring, lifecycle operations, broadcasts and
  alerts are office features with their own permissions.

For the shared core, intersect caller grants with target support and the
chosen turn path. Keep `supports_streaming` (live assistant output) separate
from text granularity, activity, cancellation, reattachment, feed catch-up,
memory and file support. A whole-message provider still has job events.
A tmux activity feed provides no assistant stream. Freeze the target and
handle for each accepted turn so a later selection cannot redirect Stop or
a late answer.

Keep wire IDs, cursors and authenticated HTTP in the adapters. Both clients
need to distinguish acceptance, execution, reply availability and storage.
For example, `storage_failed` has text with an uncertain commit, while
`reply_unavailable` has a completed run with missing text. A single
success flag would lose the recovery action in each case.

Use the Authorization header and redact credentials and raw error bodies.
Standalone request errors carry an `error` code. Office `detail` can be a
string or a validation list that echoes input. A browser reading SSE
directly needs a streaming HTTP client that can set headers. When enabled,
office CORS exposes `X-H-Mesh-Stream-Id` to allowed origins.

## Submit

**Standalone job.** `POST /runs` takes `provider`, `conversation_id` and a
nonblank `prompt` (up to 64 KiB UTF-8), plus optional tuning and recall
limits. Send only the new prompt. Save the returned job snapshot. Same-scope
turns in one conversation queue in order on that instance. A 429 `busy` on
submission rejects the request. An optional `Idempotency-Key` reuses a job
only for the same bearer and equivalent parameters while retained on that
instance. Changed parameters return 409. Restart or eviction loses the key.

**Live office text.** `POST /agents/{a}/ag-ui` takes a stable `threadId`, a
client `runId` and `messages`. Send one message with an `id`, role `user` and
text `content` (up to 1 MiB UTF-8). The server validates earlier messages
but sends only the last user text. A trailing non-user role returns 400.
Non-text parts and `resume` are ignored. Capture the server stream ID from
the response headers as soon as available. `RUN_STARTED` echoes client IDs
before the worker necessarily starts. Client IDs provide no retry guarantee.

**Office envelope.** Use `POST /agents/{a}/envelopes` for background work,
files or tmux. With the default sender `api`, snapshot its mailbox first
as described below. Send `kind: "Message"` with `payload.text` and optionally
`payload.context` for targets with memory. The 1 MiB limit applies to the
entire reserialized JSON body with non-ASCII characters escaped. A 202
returns `stream_id` and `correlation_id`. Keep the former for delivery,
reply matching and supported cancellation. Queue acceptance says nothing
about eventual delivery or execution.

**Files.** Standalone v1 accepts text only. All three office targets accept
`kind: "Attachment"` with `filename`, `mime_type`, padded `content_base64`
(10 MiB decoded maximum) and optional `caption` in the payload. Enforce the
limit while reading and reject truncated transfers. At this revision
[`payload.context` is rejected with 422](https://github.com/h-network/h-mesh/blob/de32630c5887e2afbe3a0139bb7b512d5929fc3f/h-app/modules/api/server.py#L272-L285).
An attachment can have live run progress on headless or openshell but
cannot join an existing memory context.

## Stream and finalize

Decode UTF-8 SSE incrementally across reads. Ignore heartbeat comments and
keep watching through quiet periods, tool calls and intermediate messages.
Match parallel tools by `call_id` or `toolCallId` when present. Expose only
tool names and states. Keep progress, provisional text and final answers
separate. Finalize once per turn, even if two readers observe the outcome.

- **[Standalone events](https://github.com/h-network/h-agent/blob/c5069be80f2ea90f827dfb5634384b4d307c5c9a/api/v1/events.md).**
  `GET /runs/{run_id}/events` carries `run.started`, `tool.started`,
  `tool.completed` and assistant events. Append `assistant.delta.text`.
  Replace the draft on `assistant.message`, which can repeat it. Claude and
  Grok can send both forms, agy deltas and Codex whole messages. Replace any draft
  with `run.completed.response`, even if it is the first text received.
  On `run.failed`, surface the safe error. For `storage_failed`, preserve
  the generated response with a storage warning and check history. Preserve
  optional native `usage` and `usage_is_incomplete` on all terminal outcomes.
- **AG-UI.** The POST response carries JSON in SSE `data:` only. Group
  `TEXT_MESSAGE_START`, `TEXT_MESSAGE_CONTENT` deltas and `TEXT_MESSAGE_END`
  by `messageId`. A continuation extends the same ID. A corrected reply
  starts a new ID. On `RUN_FINISHED` with `outcome.type = success`, use
  **only the last assistant message**. For example, draft A followed by
  corrected B yields B. `TOOL_CALL_START`, `TOOL_CALL_END` and
  `TOOL_CALL_RESULT` are progress. `RUN_ERROR` can mean run failure,
  delivery failure, timeout or stream error. In particular,
  `reply_unavailable` means the run completed but the authoritative reply
  could not be read in time. Look for a late correlated reply.
- **Office feeds.** On headless and openshell,
  `GET /agents/{a}/runs/stream?stream_id={sid}` carries draft, tool and
  terminal events, potentially including usage. Even `run.completed` omits
  the final response. Read the mailbox for the answer. On tmux,
  `GET /agents/{a}/activity/stream` describes agent activity without a
  per-turn terminal guarantee. The optional WebSocket `/session` mirrors a
  terminal pane and supplies no conversation history.

### Correlating office replies

1. Before posting an envelope, page `GET /agents/api/messages?limit=500`
   to the tail. Pass each `next_cursor` as `after` until the cursor stops
   advancing, including when unrelated records fill multiple pages.
   Preserve the last cursor if the final page is empty. An empty mailbox
   initially has no cursor.
2. Poll from that snapshot or follow `GET /agents/api/messages/stream`
   after it. Advance over unrelated records too. The mailbox is shared.
   Match **both** `l2.source == selected_agent` and
   `in_reply_to == submitted_stream_id` before accepting `payload.text`.
   A tmux reply can omit correlation. Leave it unassigned, even if it is
   the next message from the expected agent.
3. For a missing reply, inspect `GET /deliveries/{stream_id}`, run events
   where available and `GET /agents/{a}/dead`. Delivery alone cannot prove
   success. Empty replies, failure or cancellation can leave no answer.
   The office-wide `/messages` feed can truncate text and covers other
   conversations. It cannot replace the mailbox.

## Cancel

Keep cancellation independent of the stream reader. Record a pending Stop
while waiting for a handle and avoid blocking other turns. On confirmed
cancellation, mark any visible partial text as stopped and exclude it from
successful answers. A late successful completion still stands.

- **Standalone.** `POST /runs/{run_id}/cancel` returns 200 with a terminal
  snapshot for queued cancellation or already finished work. Running work
  returns 202 `cancelling`. Follow events or status until terminal.
  `run.cancelled` may be the only event.
- **Headless and openshell.** `POST /agents/{a}/runs/{stream_id}/cancel`
  uses the AG-UI **response header** or the envelope **response body**,
  never the client `runId`. A 202 `cancel_requested` sets a 300-second
  marker even for unknown or finished runs. It can expire in the queue or
  lose a race with commit. Headless stops a process group. OpenShell
  cancels the execution RPC, with remote termination up to the gateway.
  Confirm via `RUN_FINISHED` with `outcome.type = cancelled` or a matching
  `run.cancelled` feed event. A dead-letter race can yield `delivery_failed`.
- **tmux.** AG-UI, run feeds and run cancel return 400. Stopping an
  activity reader only stops observation.

## Reconnect without resubmitting

| Reader | Recovery |
| --- | --- |
| Standalone job | Save the last contiguous `sequence` for this `run_id`. Resume the same GET with `?after=N` or `Last-Event-ID: N`. IDs start at 1. Ignore duplicates, consume unknown progress sequences and reject mismatched runs. |
| AG-UI POST | No SSE IDs or replay. Disconnect before observed completion requests cancellation. During final reconciliation the server skips cancellation. If the terminal is missing, use the saved server ID to search retained mailbox records and check delivery. |
| Office GET feeds | Save the opaque SSE `id` independently per office, feed, target and filter. Resume with `?after=cursor` or `Last-Event-ID`. Closing the reader leaves work alone. |

Both resumable paths use exclusive cursors with query precedence. Heartbeats
never advance them. For standalone jobs, HTTP 410, an idless `gap` frame
carrying `replay_gap` or a sequence jump indicates an incomplete draft.
Poll `GET /runs/{run_id}` for the terminal `result`. Also check status
after an empty stream. A future cursor returns 400. A 404 can mean wrong
bearer, eviction or restart. Check
committed history and surface uncertainty if the outcome is lost.

Office mailbox, run, activity, message, alert and multiplexed `/events/stream`
feeds have bounded retention (roughly 1,000 mailbox records). Reconnect
transient failures with backoff. A feed cursor is distinct from a run
sequence or a server stream ID. Catch-up cannot restore trimmed records or
reattach an AG-UI POST. On either backend, never automatically resubmit an
uncertain prompt, including when a response was lost before receiving an ID.

## Sessions and history

Keep a private mapping from authenticated user or chat and backend to its
own conversation handles, including the office target where applicable.
Check ownership on list, read, continue and delete. Backend credentials
can span multiple users. Never expose a scope-wide or agent-wide list as
one user's sessions.

| Operation | Standalone | Office headless and openshell |
| --- | --- | --- |
| Start or continue | Choose a fresh `conversation_id` or reuse one within the scope. A provider switch keeps it and resets provider-specific tuning. | Choose or reuse a stable `threadId` per target. The context is `agui-` plus the first 24 hex digits of SHA-256 over its UTF-8 bytes. A Message envelope can supply that name in `payload.context`. Omission gives a stateless turn. |
| List | `GET /sessions` lists committed names shared by all bearers in scope. Only the submitting bearer can inspect a job. | `GET /agents/{a}/contexts` lists live names, counts, update times and TTLs. Retain the original thread ID locally to continue via AG-UI. |
| Read | `GET /sessions/{id}/history?limit=20` returns committed exchanges including `run_id`, newest page first, chronological within each page. Follow `before=next_cursor` while `has_more`. Uncommitted names return 404. | `GET /agents/{a}/contexts/{context}` returns retained turns oldest first. Completed turns with memory are bounded and expire within 24 hours. Failed or cancelled runs add no exchange. |
| Forget | `DELETE /sessions/{id}` after draining jobs across instances. Encode the entire ID as one path segment. A busy session returns 409. | `DELETE /agents/{a}/contexts/{context}` is idempotent. Zero removed keys is valid. |

Standalone committed files survive a service restart. Display pagination is
independent of `history_turns`, `history_age` and `history_budget_bytes`,
which control model recall under operator caps. Office tmux agents have
[no context API (404)](https://github.com/h-network/h-mesh/blob/de32630c5887e2afbe3a0139bb7b512d5929fc3f/h-app/modules/api/server.py#L2290-L2299).
Do not offer memory controls or infer a private transcript from office feeds.
