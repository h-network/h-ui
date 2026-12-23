# Office Telegram v2 coverage and decisions

Baseline is the deployed interface in h-ui `0bb5dc2` (before the separate usage correction). A handler in `tools/office_fixture.py` or a stub in the keyboard does not count as client coverage. Original inventory pinned to h-mesh [0aa1b120](https://github.com/h-network/h-mesh/tree/0aa1b120b505704dd9fb6a1c196c102c04a536f2). Cross-checked `docs/telegram-office-api.md` §§1–11, `docs/building-clients.md` §§2–7, `h-app/modules/api/{README.md,server.py,schemas.py,capabilities.py,wave3.py}`, and the headless and watchdog publishers. This is the union of router registrations including routes hidden from OpenAPI.

**Reading the tables.** A = `/agents/{agent}`, T = grant for the target port type. All actions require a paired private chat and matching office. The original matrix describes operator access. The live checks below also cover device restrictions. Grant names are client gates, not a claim that the server checks each one independently. Target views also need `agents_read` and a current colleague. “Read” means no destructive effect or fan-out. “Now” means retain or build in v2. “Later” and “skip” have no live controls.

## Live verification

### Cutover checks on a370633

On 2026-12-23 the team ran h-ui `e6ae2de` against the upgraded
h-mesh `a370633` office over verified HTTPS. The Bot API ran on loopback.
The file and queue checks used the enrolled `telegram` participant.

| Case | Observed result |
|---|---|
| Inbound attachment | Passed. One receipt and one admission to `pane2`. Delivery reached `delivered`. Independent inspection found one file containing exactly 10,485,760 ASCII X bytes. The one-off target left the lead selected. |
| Outbound attachment and next text | Passed. The enrolled `reviewer` sent a file and a separate message. The client made one document upload with the expected name, MIME type and all 10 MiB, then sent the expected text once. |
| Paused tmux | Passed. Confirmed pause on `pane2`, two separate receipts and queue notices, supersession, two queued custody records and matching office feed order. After confirmed resume both records reached `delivered` and ingress was empty. The agent remained unpaused. |
| Isolated launcher | Passed. The real host exported both alert settings, the chat fallback, scope, participant and voice paths. The isolated child loaded a mode 0400 helper, showed the voice setting and live overview, and exited cleanly on SIGTERM. Seven invalid configurations exited with status 2 before polling. No audio was synthesized. |

### Original checks on 5034098

On 2026-12-23 the client used h-mesh `5034098` over verified HTTPS with
a simulated loopback Bot API. Each check used temporary client state.
The operator used the enrolled `telegram` mailbox on a private door.
No signature was requested. The device and launcher used `api`.

| Case | Observed result |
|---|---|
| Headless and delivery | Passed. One receipt for the prompt to `coder`, owned run stream activity, separate verified mailbox reply containing the requested marker and working `/delivery`. |
| Ordered tmux follow-ups | Passed. Two admissions on `pane` in send order, two receipts, a superseded bubble, Activity frames and a bounded local wait. This agent lacked a provider login and gave no reply. |
| Late tmux reply | Passed. `pane2` returned a verified `in_reply_to` after the shortened local wait. The reply appeared separately against the correct prompt and the one-off mention preserved the selection. |
| Roster, presence and boards | Passed. The roster marked `pane` as lead despite a different colleague named `lead`. First launch selected the flagged agent and excluded it from retirement. Presence updates, `/overview`, `/status`, `/board` and `/board all` worked. |
| Alerts | Passed for a retained credential alert. Replayed its cursor into the push path and read `/alerts`. No blocked or stalled record was verified. |
| Cursor expiry | Passed. A stale local `1-0` cursor received HTTP 410 from `/events/stream`. Snapshot recovery resumed the stream without replaying a send. |
| Container restart | Passed separately. A coordinated restart preserved the state volume. The held reader reconnected and the read commands passed again. The restart itself did not establish cursor expiry. |
| Pause and resume | Passed. Each required confirmation, then the roster showed the requested state. Left `reviewer` unpaused. |
| Cancellation | Passed. Stop on an owned live run was accepted, cancellation became terminal and a repeated stale tap issued no second request. Stop tapped after a successful reply was also acknowledged as stale without a cancellation request. |
| Device scope | Passed. The server returned 403 for provider, cooperation and dead-letter reads. The client refused lifecycle, dead-letter and accounts commands while allowing board reads. No device write was attempted. |
| Pairing and handoff | Passed. The real pairing helper ignored group and incorrect nonce updates, saved only the matched private chat in a 0600 file, then the isolated launcher served the live overview only to that chat and exited cleanly on SIGTERM. |

Still open for live verification are real Bot API delivery and rate limits,
published-door signing, shared-mailbox isolation across other clients,
`openshell`, blocked and stalled watchdog records,
voice synthesis, ticket writes, hiring, retirement and broadcast. The
[opt-in harness](TELEGRAM-OFFICE.md#live-verification) targets a disposable
office. No live retirement was attempted.

## Discovery, controls and permissions

| Route or field group | PoC | Gate | Effect and Telegram UX | Decision |
|---|---|---|---|---|
| GET /health → status | Used | operator | Read at startup, retry transient outages | Now |
| GET /whoami → office, participant, kinds, api | Partial | operator | Read identity. Require matching operator or device role, office and kinds. `api` versions this reply only. | Now, ignore additive api version |
| GET /capabilities → backend, api_version, office, instance_id, session_scope, caller.{role,participant,kinds}, grants.{office_grants,target_grants_by_port_type} | Partial | operator | Read on startup and before writes. Derive controls per target and allowed kind, retain target-scoped memory. | Now |
| limits.{envelope_bytes,prompt_bytes,attachment_bytes,document_bytes,history_turns,history_age_seconds,history_budget_bytes} | Partial | operator | Bound serialized envelopes. History windows have default/max, budget can be null. Other limits govern AG-UI, files and server recall. | Now for envelopes, later for other limits |
| accounts.{cli} and target tuning.accounts | Unused | operator | Read-only /accounts. Default-first names, possible default-only fallback. No login state, selection endpoint or hire account field. | Now, skip switching |
| GET /agents → agents, agent_details[].{agent,lead,port_type,cli,provider,model,effort,presence,paused,delivery_unverified,capabilities}, events_cursor | Partial | agents_read, overview for overview | Read roster, picker, status and safe configuration. Only real colleagues selectable. Include infrastructure in name collision checks. | Now |
| capabilities.paths[].{path_id,supports_streaming,text_granularity,supports_activity,supports_cancel,supports_reattach,supports_feed_resume,status_lookup}, selected_path | Partial | T.submit | Read. Select resumable envelope even where selected_path prefers ag_ui. No reattach. Granularity delta/message/both/none does not establish a final answer. | Now |
| supports_history, supports_named_sessions, supports_new_session, supports_attachments, supports_attachment_context, tuning.{model.{mode,fixed,choices},efforts,accounts,profile_fixed,profiles} | Unused | T.contexts / T.attachments as applicable | Read fixed model or none, effort, accounts, context affordances. Empty selectors and fixed profiles provide no live setters. | Now for display, contexts and files |
| GET A → agent, port_type, depths.{ingress,egress,dead}, paused, presence.{state,since,last_activity}, delivery_unverified, ingress_stalled, events_cursor | Partial | agents_read | Read /status and recovery. Working, idle, unknown only. Stuck is a warning, stalled and blocked are alerts. Pause, queue and verification are separate signals. | Now |
| GET /providers → providers[].{name,url,model,small_model,has_token} | Unused | providers + agents_admin | Read hire picker. Return names and models only. | Now |
| POST /providers {name,url,model,small_model?,token?} → provider + existed. DELETE /providers/{name} → removed | Unused | providers | Credential write or disruptive deletion. Requires separate admin consent. | Skip, CLI only |
| POST /agents {name,cli?,port_type?,provider?,profile?,model?,effort?,cwd?} → 202 agent,port_type,cli,stream_id | Unused | agents_admin + providers | Creates resources. Confirm exact name, CLI, port and discovered provider. Optional known model and low/medium/high effort for headless/openshell only. Omit profile and cwd. Refresh roster. | Now |
| DELETE A → 202 agent,stream_id | Unused | agents_admin | Destructive. Pick eligible colleague, type exact name, then confirm. Exclude infrastructure, roster lead, current selection and in-flight targets. Check disappearance. | Now |
| POST /agents/host/envelopes {kind: PauseAgent or ResumeAgent,payload:{agent}} | Used | agents_admin + kind | Confirm each queue-affecting transition and read paused back. Use dedicated hire and retire routes for StartAgent and StopAgent. | Now |
| POST /agents/all/envelopes, Message | Unused | broadcast + Message | Fan-out. Confirm full text and audience. Every registry member except sender, including host, gets a copy. Host dead-letters it. Partial delivery possible. The server cannot limit delivery to a reviewed roster. | Now |

## Chat, custody and memory

| Route or fields | PoC | Gate | Effect and Telegram UX | Decision |
|---|---|---|---|---|
| POST A/envelopes {text} or {kind,payload,as?} → 202 stream_id,correlation_id | Partial | T.submit + Message, messages_feed, deliveries | Explicit Send. Default to implicit api. Private operator mailboxes use as without kid/sig. Ordered tmux follow-ups. Live targets use Message.payload.{text,context} and reject overlap. Receipt only after 202. | Now |
| Attachment payload.{filename,mime_type,content_base64,caption?} | Unused | T.attachments + kind + supports_attachments | Writes a workspace file, context unsupported. Validate file metadata, declared sizes and actual bytes before submission. Cap decoded files at 10 MiB. | Verified live in both directions |
| GET /deliveries/{stream_id} → stream_id,state,locations[].{agent,stage},confirmation | Used | deliveries | Read journaled custody only. queued/delivering/delivered/failed/unresolved/partial/unknown. Confirmation null/pending/unverified. No read or reply guarantee. | Now, include controls |
| GET A/dead?limit → agent,depth,dead[].{position,valid,size_bytes,stream_id,kind,source,destination,correlation_id,in_reply_to,text,error,preview} | Unused | operator + agents_read (no dead grant) | Read /dead metadata only, including host diagnostics. Suppress text, errors and previews. | Now for inspection. Skip replay, no API |
| GET A/messages?after&limit → agent,messages,next_cursor | Used | messages_feed | Read the configured participant mailbox only. Validate cursor, stream_id, l2.source/destination, kind, payload.text and in_reply_to. v, ts, l3, hops, ttl, correlation_id are not reply proof. | Now |
| GET /messages?after&limit → messages,next_cursor | Partial | messages_feed | Read on gap recovery. Rows cursor,ts,stream_id,correlation_id,in_reply_to,source,destination,context,text. Office traffic and 16,384-character previews stay out of chat. | Now, recovery only |
| GET A/activity?after&limit → agent,activity,next_cursor | Used | T.activity_stream | Read to true tail before tmux send. Tool names only. | Now |
| POST A/runs/{run_id}/cancel → 202 agent,run_id,status=cancel_requested | Unused | T.cancel + supports_cancel | Explicit Stop on an owned active live turn by server stream_id only. Request is not completion. tmux dismisses locally. | Now |
| Local /new and /forget | Unused | T.contexts + supports_new_session | Confirm private target-key rotation. No deletion, no tmux reset. Previous memory remains. | Now |
| GET A/contexts → agent,contexts,context_details[].{context,turn_count,updated_at,ttl_seconds} | Unused | T.contexts | Read would enumerate other clients' keys. | Skip enumeration |
| GET A/contexts/{context} → agent,context,turns[].{role,content,ts} | Unused | T.contexts + supports_history | Read /history for this pairing's current locally generated key only. | Now |
| DELETE A/contexts/{context} → agent,context,removed | Unused | T.contexts | Destructive server deletion needs distinct consent. | Later, never /forget |
| POST A/ag-ui {threadId,runId,messages[{id,role,content}],protocolVersion,parentRunId,state,tools,context,forwardedProps,resume} | Unused | T.submit + ag_ui | Alternative ephemeral turn. Disconnect cancels. No replay. X-H-Mesh-Stream-Id is server identity. | Skip second admission path |
| AG-UI data-only SSE type RUN_STARTED, TEXT_MESSAGE_START/CONTENT/END, TOOL_CALL_START/END/RESULT, RUN_FINISHED, RUN_ERROR | Unused | same | threadId,runId,protocolVersion,messageId,role,name,delta,toolCallId,toolCallName,parentMessageId,content,outcome.type,code,message. A new messageId replaces the draft. | Skip with AG-UI |

## Streams and watchdog

All six GET streams support exclusive `after` or Last-Event-ID. Query wins. Omit absent cursors, never send a blank. Frame id matches data.cursor. Keepalive comments carry no state. Stream error closes delivery, including on revocation. A 410 requires recovery within that feed. Keep the **first** pre-snapshot events_cursor from /agents, even null. Deduplicate across feeds by semantic identity.

| Route and event | PoC | Gate | Read-only UX | Decision |
|---|---|---|---|---|
| GET /events/stream message, alert | Used | events_stream + respective grant | Mixed feed is operator-wide. Wake mailbox or /alerts readers, never forward raw traffic. | Now |
| GET /events/stream presence | Used | events_stream + agents_read | event,agent,state,previous_state,since,last_activity,ts,cursor. Refresh roster after gaps. | Now |
| GET /events/stream run | Unused | events_stream + owned live path | Same run fields as below. Avoid two renderers. | Skip duplicate source |
| GET A/runs/stream?stream_id, event run | Unused | T.submit + envelope streaming/feed resume | ts,agent,stream_id,correlation_id,context,run_id,sequence,type,text,tool,call_id,status,duration_ms,usage,error. Dedup agent/stream_id/sequence. run.started, assistant.delta/message, tool.started/completed, run.completed/failed/cancelled. Names only for Activity. Final answer comes only from mailbox. | Now |
| GET A/activity/stream activity | Used | T.activity_stream + supports_activity | v,agent,ts,kind=input/output/tool,tool?,cursor. No invented call IDs or tool results. | Now |
| GET /messages/stream message and GET A/messages/stream message | Unused | messages_feed | Same feed row and mailbox envelope respectively. Mixed wake-up plus paged drains already cover these. | Skip redundant readers |
| GET /alerts?after&limit → alerts,next_cursor,events_cursor | Partial | alerts | /alerts and pushes. alert_id or legacy cursor, v,writer,kind,agent,ts. blocked since/stream_id/unconsumed_s, stalled ticket/ages/unchecked/window_missing/blocked/last_activity_kind/tool, credential cli/account/status/expires_ts (may lack agent). Bound to safe summaries. | Now |
| GET /alerts/stream alert | Unused | alerts | Same stable alert_id and payload. | Skip redundant reader |

## Boards, metering and administration

| Route and fields | PoC | Gate | Effect and Telegram UX | Decision |
|---|---|---|---|---|
| GET /board → agents[] and GET A/board → agent,todo,doing,hold,done | Unused | board_read | Read /board all or selected. Ticket id, title, description, priority and state from lane. Leave notes, related, authority, timestamps, creator and outcome in office. | Now |
| POST A/board {title,description,priority?,related?,id?,authority?} → 202 id,agent,title,stream_id,correlation_id,status=queued | Unused | board_write | Confirm creation. Generate 32 hex ID. Priority is one trimmed line or omitted for null. No authority or related entry. Check ID when readable. | Now |
| PATCH A/board/{ticket_id} → agent,state,ticket. DELETE same → agent,id,state,deleted | Unused | board_write | State-changing retitle(title), note(text), hold/cancel(reason?), reopen(todo?) or irreversible deletion. Need ticket version and transition review. | Later, confirm each |
| GET /usage?since → total_usd,rows,headless,by_agent | Partial | usage | Read /usage. rows agent,cli,model,input,cache_read,cache_write,output,usd,unpriced. by_agent agent,usd,headless_runs. headless agent,cli,model,runs,usage,usage_is_incomplete. Preserve usage fix, no invented pricing. | Now for existing view, later since filter |
| GET A/usage?limit → agent,runs,summary.{runs,usage,usage_is_incomplete} | Unused | usage | Read detailed native usage instead of office totals. | Later, avoid duplicating /usage |
| GET /documents, GET /documents/{ref}, GET /documents/{ref}/raw | Unused | documents | Read documents[].{hash,short,ref,name,names,filename,mime_type,size,by,ts}, detail adds content_base64, raw bytes and Content-Disposition. Needs safe file delivery. | Later |
| POST /documents {name,content_base64 or text} → hash,short,ref,name,size,by,ts | Unused | documents | Persistent office upload, confirm sharing. | Later |
| GET /coops, POST /coops, DELETE /coops/{token_id} | Unused | coops | Read coops[].{id,participant,kinds,created_at,created_ts}, grant participant/kinds → id,participant,kinds,one-time token, revoke → id,revoked. Credential and access changes. | Skip, CLI only |
| GET /offices, POST /offices, DELETE /offices/{name} | Unused | offices | Read offices[].{name,url,participant,added_by,added_ts,has_ca_cert}, write name,url,participant,token,allow_http, remove → removed. Trust changes. | Skip, CLI only |
| GET A/audit?after&limit and POST A/audit | Unused | operator (no audit grant) | audit,next_cursor. v,tool,args,exit,out_bytes,ts,cli,session,call_id,phase plus agent,recv_ts,args_truncated,args_sha256,prev_hash,cursor. Write → id. Agent hooks and sensitive diagnostics. | Skip |
| GET /docs, /redoc, /restdoc, /openapi.json | Unused | API documentation policy | Read developer HTML or schema. | Skip |
| Separate WS /session | Unused | terminal_watch, operator | Terminal subscribe/mode/refresh and agent/data. Keystroke injection and terminal contents are outside REST. | Skip |

**Write policy.** Burn the one-use confirmation before I/O, bind target, payload and revision, recheck current grants, journal before dispatch and attach a fresh Idempotency-Key to every write. Only envelopes honor the key. Reservation 409 can mean unknown admission. Never rotate the key to bypass it. Only an explicit bounded same-body chat recovery may reuse a lost admission key. Never replay hire, retirement or ticket creation. Ticket IDs conflict only after materialization, so a queued duplicate can create two tickets. A 202 queues work. Refresh for effects or report pending, and keep earlier state on refusal. See [the authorization matrix](DESIGN-telegram-office.md#5-office-controls-and-authorization).
