# Embedded Web gateway for one h-mesh office

Reviewed design for 59d553b0, including the Admin and Conversations revisions. Base h-ui `9eb5e64`. Wire references are h-mesh `e30ce00`, `docs/telegram-office-api.md` §§2–11 and `docs/building-clients.md` §§3–6. Use the office-v2 parser and fixture at `adaf690` as references. The Web adapter has a smaller set of operations.

## 1. Connection and browser contract

Keep the existing h-agent discovery first. Only a 404 on the initial `GET /api/v1/capabilities` permits probing `GET /capabilities`. Require `backend="mesh"`, `api_version="2.0"`, `session_scope="target"`, matching `office` and `instance_id`, and an unbound operator matching `/whoami` (office, participant, kinds). Require `agents_read` and `events_stream`. Fail closed on bad credentials, ambiguous identity or malformed discovery. Freeze mode before READY. Preserve all h-agent requests, routes, responses and events.

The host provides the same four [Web variables](WEB.md#run-the-installed-gateway-by-hand). The host can also supply H_UI_WEB_OFFICE_LEAD. Keep literal loopback HTTP on both hops, distinct ports, server-only bearer, exact peer/Host/Origin checks, strict CSP, one-use launch fragment, HttpOnly cookie, CSRF, quotas and no browser storage. Future external mode would require explicit opt-in, a fixed HTTPS origin, hostname verification and a host-provisioned certificate pin, with no redirects or downgrade. It is outside this build.

`GET /api/connections` returns `{"connections":[{"id":"office","kind":"h-mesh","label":"<pod>/<tenant>"}]}`. Only the following actions exist under `/api/connections/office/`. Browser tabs choose colleagues independently. Derive actions from current office grants, caller kinds, target grants by port type and the target's envelope path. Recheck before writing. Accept only current tmux/headless/openshell colleagues, never infrastructure or `all`.

| Browser action | Request and projected result |
|---|---|
| GET snapshot | `{office,revision,agents,actions,turns,cursor}`. Agents expose name, port_type, presence (state, since, last_activity), paused, delivery_unverified and actions. Turns include owned IDs, agent, phase and bounded draft. |
| GET events?after=… | One EventSource for all targets. See §2. |
| POST send | `{agent,text,dedup_key,revision}` → 202 `{turn_id,phase:"admitted"}` only after a valid upstream 202. |
| POST stop | `{turn_id}` → 202 `{stopping:true}`. Independent dispatch. Only a still-active owned live run with cancel support. |
| GET history?agent=… | Optional `limit` (1–100) and opaque `before` → `{turns,has_more,next_cursor}`. Newest page first, chronological within page. |
| GET board | Optional `agent` selects one board. Otherwise return all colleague boards as `{agents:[{agent,todo,doing,hold,done}]}`. |
| POST ticket | `{agent,action,dedup_key,revision,confirmed:true,…}` after explicit review. See below. |
| GET alerts | Optional `limit` (1–100) → recent `{alerts}` with ID, kind, agent and timestamp. |
| GET conversations?after=…&limit=… | messages_feed → projected office previews. Only the paired mailbox can establish a reply. |
| GET coops, POST admin | Grant-gated metadata, lifecycle and cooperation operations below. |
| GET delivery?turn_id=… | Owned send/queued action or previously observed conversations stream_id instead of turn_id → `{state,confirmation}`. Delivered does not imply read or answered. |

Reject unknown fields, routes, methods and query keys. Construct upstream paths and bodies from validated values only. No raw proxy, arbitrary envelope, broadcast, providers, accounts, peer offices, audit, memory administration, context enumeration, attachment, terminal or ticket deletion. Project allowlisted fields only, including inside nested data and errors.

## 2. Ownership, writes and recovery

**Send.** Require Message, submit, messages_feed and deliveries. POST `/agents/{agent}/envelopes` as implicit `api`, kind Message, payload text. For live targets with contexts, reuse one private random context per pairing and colleague. With supports_history, page the verified `GET /agents/{agent}/contexts/{context}` turns locally with a cursor bound to that snapshot. For tmux, page only this gateway's bounded in-memory exchanges. Indicate gaps and expiry. Never accept a browser context or read another client's transcript.

Atomically claim each 32-hex action key before I/O, bind its request digest, and generate one backend Idempotency-Key per send (24-hour upstream reservation). Keep bounded 0600 state scoped to deployment and office with context keys, claims and local turn → agent/stream_id mappings. No credentials or transcripts. Duplicates return the known result or conflict without another write. Never auto-retry. A reservation 409, timeout, lost response or upstream 5xx can mean unknown admission. Return 409 or 503 `admission_unknown` with local ID, retain uncertainty across restart and never silently mint a replacement key. Use the frozen stream_id for `/deliveries/{stream_id}` and `POST /agents/{agent}/runs/{stream_id}/cancel`. Stop requests cancellation only.

**Board.** Require board_read for `GET /board` or `GET /agents/{agent}/board` and additionally board_write for changes. Bind confirmation to current revision, agent, ticket and exact action. Burn the claim once. Create accepts title, description and optional single-line priority. Generate and journal the ticket ID before POST, return 202 with turn_id and ticket_id. A queued ID can still duplicate. On uncertainty return the ID and check the board, never replay. PATCH an existing ticket_id with only note(text), hold(reason?), cancel(reason?) or reopen(todo?). Enforce 2,000-character notes/reasons, warn at 50 notes about dropped cancellation reasons. Return 200 on applied changes. Refresh on transition conflict (409) or uncertain write. No board operation has server idempotency.

**Admin.** Use the same reviewed revision and one-shot claim as tickets. With agents_admin, hire only known CLI/port combinations with live-only advertised models and effort. Omit cwd, provider and profile. Send pause/resume through fixed host envelopes. Verify queued lifecycle effects on the roster. Retirement requires exact typed name and a known different lead. Prefer /agents lead, fall back to host config when absent, disable retirement on disagreement. With coops, list metadata, create Message-only access or revoke by ID. The 201 no-store response is the sole disclosure of the new secret. For the [complete browser contract](WEB.md#office-mode), see WEB.md.

**Events.** One worker follows `/events/stream` with a separate bounded browser replay buffer. Publish only projected `presence`, `alert`, `run` and `message`. Gate each by grant. Treat message as a wake-up. Drain `/agents/api/messages` through the last page, also periodically and after admission. Only forward full chat Message text to api with matching source and verified in_reply_to for an owned send. Deduplicate by (stream_id,destination), alerts by alert_id (legacy stream/cursor), runs by (agent,stream_id,sequence). Follow owned runs only. Show draft text and tool names/states. Terminal events lack the answer. Preserve a completed-without-reply indication until mailbox reconciliation.

Browser Last-Event-ID wins over after. On expired browser cursor emit `reset`, close and refetch snapshot. Resume upstream with its own exclusive after cursor. On backend 410 rebuild from /agents, paged /messages, mailbox and /alerts, retaining the **first** pre-snapshot events_cursor, even null (omit both resume inputs). Recover owned runs via filtered runs/stream without a stale cursor and check custody. Re-read presence after replay. Never mix feed cursors. Reset browser readers across gaps. Session expiry closes readers. Backend auth failure stops the feed and disables writes. Disconnect never resubmits or cancels an envelope.

**Verification.** Scripted loopback mesh plus unchanged h-agent suite. Exercise lost 202, duplicate taps, 409/503, 410 and null watermarks, reconnect, reply isolation, cancel races, board transitions, denied actions, CSP, Host/Origin and CSRF. Update WEB.md alongside code. No frontend or live deployment in this phase.
