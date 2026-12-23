# Telegram for an h-mesh office

This records the original design. For the shipped caller roles, lead protection
and private mailbox selection see [the client guide](TELEGRAM-OFFICE.md).


The contract reference is h-mesh `origin/develop` at `0aa1b120b505704dd9fb6a1c196c102c04a536f2`
([REST and SSE contract](https://github.com/h-network/h-mesh/blob/0aa1b120b505704dd9fb6a1c196c102c04a536f2/docs/telegram-office-api.md),
[client guide](https://github.com/h-network/h-mesh/blob/0aa1b120b505704dd9fb6a1c196c102c04a536f2/docs/building-clients.md);
the earlier `telegram-office` branch is archived as tag `archive/telegram-office` at `ecee3ca`).
This design describes the broader client. See [the office client guide](TELEGRAM-OFFICE.md)
for implemented commands and deferred controls.

The design separates three facts. A 202 acknowledges admission. A delivery record describes custody. A verified mailbox message supplies the reply. A tmux agent may reply repeatedly, late or never.

## 1. Host handoff and process lifetime

h-mesh owns enrollment, pairing, credentials, installation and supervision. Install h-ui at a reviewed immutable **implementation** SHA in the child interpreter's environment. Run `python3 -I -m h_ui.surfaces.telegram_office` from outside the checkout. The child takes configuration only from an allowlisted environment. It never prompts for pairing, scans host config, opens a port or imports the host's storage or CLI internals. No change to either h-agent client or the legacy clients.

| Proposed handoff to confirm with h-mesh | Child contract |
| --- | --- |
| `BACKEND_URL`, `BACKEND_TOKEN` | Office API root and operator bearer, distinct from Telegram credentials. HTTP only on literal loopback. Otherwise require HTTPS, hostname verification and a valid trust chain. Reject userinfo, query, fragment, redirects and ambient proxies. |
| `BACKEND_CA_FILE` | Optional readable pinned CA for a private HTTPS endpoint. Fail on missing configured CA or certificate mismatch. No insecure switch. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_CHAT_IDS` | One bot token and exactly one positive host-paired private chat ID. Reject a list, blank, zero or negative ID. The child receives no pairing code, contact list or group permission. |
| `XDG_STATE_HOME` or `HOME` | Host-owned private persistent location, distinct per deployment. For offline tests only allow `TELEGRAM_API_BASE` pointing to a loopback fake Bot API. Ignore unrelated environment keys. |

**Single poller.** The supervisor stops and reaps any setup, legacy or previous poller before launching the new one. Hold a local exclusive lease keyed by nonsecret bot ID in the shared deployment state area. A conflicting Telegram poll is fatal. Never take over by resetting webhooks or draining someone else's updates. Host coordination remains necessary across machines.

Validate config and state, then perform authenticated `GET /health`, `GET /whoami`, `GET /capabilities` and `GET /agents` before starting commands, feeds or polling. Verify the same office, operator role, supported API version and baseline read permissions. A coop bearer cannot satisfy this office client. Retry transient startup failures with jitter and bounded per-request timeouts inside **one 30-second monotonic budget**. Do not retry invalid credentials, incompatible discovery or TLS policy errors. Empty roster is valid.

- **Exit 2** for invalid configuration, credentials, role, binding or unsafe state. **Exit 1** for exhausted startup retries, duplicate poller or fatal runtime failure. **Exit 0** for orderly stop.
- On SIGTERM cease intake, interrupt held Bot API polls and SSE reads, close local waits, flush checkpoints and bound worker joins. The parent waits a documented grace period, then SIGKILLs and reaps a stuck child before any replacement. Exiting Telegram never retires an agent, cancels office work or replays a pending write.

## 2. Office adapter, capabilities and state

The office module reuses pure Telegram primitives. It owns a small office-specific REST/SSE adapter and controller because a tmux exchange has no authoritative terminal job event. The h-agent controller stays unchanged.

| Component | Responsibility |
| --- | --- |
| Office adapter | Fixed typed routes, URL-encoded validated segments, one bearer per request, bounded HTTP, JSON, complete SSE frames and safe error classes. No arbitrary client-selected route, envelope kind or sender. |
| Office controller | One ordered state writer for the paired chat. Resolve sticky target and optional leading mention, freeze the selected agent and port type, claim dedup keys, authorize actions, track custody and correlate replies. Async reads and writes return with the original operation and revision. |
| Telegram surface | Authenticate first. Parse commands and callbacks, render only sanitized events, issue one receipt, throttle edits and send final messages. Keep network waits off the poll loop. Separate readers and a bounded delivery queue let Stop and callback acknowledgment remain responsive. |

Check private chat type, exact paired chat and sender, non-bot sender and matching callback message before allocating work. Restrict `allowed_updates` to messages and callback queries. Ignore edits, groups and unauthorized updates silently. Refresh discovery on reconnect, authorization changes and before confirmed writes. Reconcile roster changes by revision so a late refresh cannot undo a new target choice. If the chosen agent disappears, clear selection and expire its menus. Never reroute a pending prompt.

**Persistent state.** Namespace by host deployment, `instance_id`, sender participant, bot ID and paired chat. Use one writer, owner-only 0700 directory and atomic 0600 files with schema/owner checks, no symlinks, fsync and replace. Bind the bot lease independently of the paired chat. Refuse a corrupt checkpoint. Persist:

- Sticky target, Activity and alert preferences, menu generation and any approved per-target context keys.
- Bounded recent update claims, consumed confirmations, confirmed operations and send journal. Include local attempt ID, original prompt message ID, destination, kind, creation time, idempotency key and request fingerprint, returned IDs, deadline and receipt/final-delivery flags. Keep the exact body only while recovery is possible, private and expiring. Never store credentials or an office transcript. A lost body forbids replay.
- Independent cursors per office, route and agent, recent incoming stream IDs, pending reply references and output decisions. Do not advance Telegram polling offset past an unclaimed action. Commit the claim and pending intent before side effects. Keep callback maps and wizard inputs in memory only. Restart invalidates buttons and never executes a saved operation automatically.

## 3. Sending, delivery and replies

### Admission and loss of the HTTP reply

Use one resumable envelope path for all colleague types. Require `submit` and an advertised `envelope` path even when a live agent prefers AG-UI. Never submit via both. A background bot can reconnect without cancelling the underlying job. Validate the roster, capture the current mailbox tail after draining pending inbound work, and bind the local turn before POST. Buffer potentially matching replies arriving before the HTTP result, then reconcile them against the returned ID. Do not block unrelated inbox delivery indefinitely.

1. For a plain prompt, `POST /agents/{agent}/envelopes` with `{"text":"…"}`. Use the full `{"kind":"Message","payload":{"text":"…","context":"…"}}` form only for confirmed memory support. Default sender is `api` by **omitting** `as`. Never let a user supply identity, signatures or raw kinds. On a shared office, delivery to this chat requires an agreed dedicated mailbox or explicit host authorization for that mailbox (§10).
2. Generate one random 32-lowercase-hex `Idempotency-Key` per envelope action. Send exactly one header. The API permits 1–128 printable ASCII characters without spaces. Freeze office, authenticated caller, source, destination, kind and exact body. Respect advertised `limits.envelope_bytes` and the 1 MiB ceiling measured by the server's default JSON serialization, including escaped Unicode. Validate any tighter applicable prompt bound. Reject oversize locally without splitting into several sends.
3. On 202 validate and persist `stream_id` (32 lowercase hex) and `correlation_id`. Mark admission and attempt the prompt receipt once. A replay returning the original 202 cannot repeat the receipt or create another bubble. For commands and controls show queued/admitted status only.
4. After timeout, disconnect, 5xx or a malformed success, mark admission uncertain. **No automatic resubmission.** With no known ID, offer one explicit same-key recovery of the original request, subject to unchanged identity/grants and a conservative cutoff (proposed 23 hours from the initial attempt, earlier if clock continuity is doubtful). Recovery can cause the first actual send if the original never arrived. Explain this before the tap. For an office mutation require a fresh exact confirmation as well. If the body, scope, recipient set or validity window cannot be proved unchanged, disable recovery.
5. The office and caller scope each key. Changing `as` changes the caller. A completed matching request returns its original 202. A 409 can indicate a different request, a request still running after 0.5 seconds, or a reservation left by an interrupted write. **Admission can remain unknown after a 409.** Stop retries, clear the retry button and preserve uncertainty. Never generate a replacement key, wait for expiry to send again or infer failure from missing feed records. Inspect authorized office evidence before deciding what to do next.

### Custody and completion

Once the ID is known, use read-only `GET /deliveries/{stream_id}` as the **delivery authority**. Check the echoed ID. Inspect `locations[].agent/stage` and optional `confirmation` (null, pending, unverified). Query on request, timeout and resync, with bounded backoff while resolving an outstanding send. Never send again to discover its state.

| State | What Telegram may say |
| --- | --- |
| `queued`, `delivering` | Waiting in custody or an effect has begun. No answer inferred. |
| `delivered` | Pasted or stored. This does not establish reading, completion or a reply. |
| `failed` | Dead-lettered or destination retired. Show safe delivery failure and stop waiting for success. |
| `unresolved`, `unknown` | Effect may have happened or records are unavailable. Preserve uncertainty. |
| `partial` | Broadcast copies differ. Show per-destination evidence where available. Never repeat the entire broadcast. |

**Mailbox rule.** Treat a multiplexed `message` as a wake-up. The switch records each hop before mailbox correlation checks and caps feed text at 16,384 characters. Read `GET /agents/api/messages` for the actual envelope. Require the paired mailbox, `kind=Message`, expected `l2.source`, and validated `in_reply_to` equal to the original outbound `stream_id`. Use `payload.text` and deduplicate by the **incoming** stream ID. Neither arrival order, `correlation_id` alone, matching prose nor presence is sufficient. Ignore other destinations and unrelated office traffic. When mailbox ownership is unclear, suppress unsolicited delivery until the host resolves it.

**tmux.** There is no run slot and no completion event. Preserve FIFO ordering of outbound requests without waiting for a reply or blocking Telegram polling. Each send has its own update claim, key, prompt message ID, frozen target, returned stream ID and receipt decision. Only the newest wait owns an Activity watcher. When a new send supersedes a tmux wait, close the old bubble locally with “Superseded. Later replies will appear separately.” Preserve visible content, send a separate status note if an edit is definitively refused, and keep the original prompt mapping. A late HTTP result can still acknowledge its own prompt, never claim the newer bubble.

**Wait boundary.** Atomically claim the first qualifying reply for the open bubble or close the local wait on the proposed 120-second deadline. A definitive delivery failure or local dismissal also ends the wait. Late, superseded, additional and uncorrelated authorized messages each get a fresh Telegram message, even if the user has since changed targets. For a known verified reply, thread that new message to the original Telegram prompt when available. A lost edit acknowledgment cannot trigger a duplicate answer.

**Headless and openshell.** Deduplicate by `(agent, stream_id, sequence)`. Pre-start cancellations can share `run_id="unknown"` and sequence 1. Deltas and complete assistant segments are previews. Tool transitions end the current segment. A run terminal supplies status and optional `usage` and `duration_ms`. Read final text from the mailbox. Use the verified mailbox reply once, even if it races the terminal. On completed execution without a reply, wait a bounded grace period, then show “completed, reply unavailable” without promoting draft text. If run evidence is missing, show only verified delivery/reply evidence. A failed or cancelled run may have no reply. The server accepts a stream ID or run ID for cancellation. This client uses the frozen stream ID, with no switch to the current picker target. A 202 means cancellation was requested. A competing completion can win.

## 4. Stream ownership and recovery

One authenticated `GET /events/stream` reader handles office notifications. Parse complete UTF-8 SSE records, join data lines and require `id` to match the JSON `cursor`. Keep the SSE event name separate from the run's `type`. Ignore 3-second keepalives. Bound frame size and queues. Use a 15–30 s idle read timeout and jittered backoff for ordinary disconnects. An `error` event followed by closure requires revalidation, especially for revocation. A gap or unreadable entry is possible even with a valid cursor.

| `event` | Dispatch |
| --- | --- |
| `message` | Filter to the authorized destination, wake the mailbox reader and deduplicate there. Reconcile periodically even without a feed notification because publication is best effort. Never forward the whole office feed. |
| `run` | For live targets only, match the saved attempt (§3). Dedup by agent, outbound ID, run ID and sequence. A gap triggers delivery/mailbox reconciliation and, if permitted, filtered `GET /agents/{agent}/runs/stream?stream_id=…`. Never concatenate unverified segments over a gap. |
| `alert` | Gate on `alerts` and local notification preference. Wake a paged `GET /alerts` read from its own cursor so a repeated notification cannot deliver an alert twice. Render only safe watchdog fields. |
| `presence` | Update the matching colleague by observation time, preserve separate flags and refresh `GET /agents` on reconnect. `working`, `idle` and `unknown` are observations. tmux activity lags by a sampling interval and an approximately 30 s idle window. `paused`, `delivery_unverified` and `ingress_stalled` are independent. `blocked` and `stalled` are alerts. |

**Activity is separate.** For an admitted open tmux wait with Activity enabled, read the current agent's `GET /agents/{agent}/activity/stream` only with its grant. Seed the activity tail just before sending where possible. Records contain `v`, `agent`, `ts`, `kind` and `cursor`. Only `kind=tool` has a `tool` name. Ignore `input` and `output` for the tool timeline. There is no call ID, completion state or turn association. Never pair observations by name or infer a reply. Live targets use correlated `run` tool events. Close a watcher on first reply, terminal, supersession, timeout, dismissal, toggle off or shutdown. Late frames must carry the same local generation to affect the bubble.

**Cursor discipline.** Use a separate checkpoint for each stream. After applying or safely journaling a frame, save its ID. On ordinary reconnect send that stream’s `Last-Event-ID`. After a snapshot use the query rule below. The API gives `?after=` precedence, so never send both. IDs are two decimal unsigned 64-bit components, excluding the maximal pair. Compare numerically within one stream only. An absent cursor or `0-0` reads retained history. Blank and invalid IDs give 400. An empty stream cannot prove continuity. Never infer adjacent IDs.

**First use and 410 Gone.** Keep first-time tail seeding distinct from catching up an existing chat. Page to an empty page, carrying `next_cursor` as exclusive `after` and detecting non-advancing cursors. Do not stop at an arbitrary page or push historical messages on first pair. The office stream and mailbox each retain roughly 1,000 entries. Recovery can leave a real gap.

1. Mark the affected feed incomplete, keep all admitted IDs and freeze stale projections. Refresh `GET /agents` and `GET /agents/{agent}` for selected and pending targets. Query `GET /deliveries/{stream_id}` for each outstanding admitted send.
2. Rebuild authorized `GET /messages`, `GET /alerts` and mailbox pages. For a known chat replay only previously unseen eligible retained inbox items, using persisted incoming IDs and the delivery journal. A timed-out or already rendered answer stays closed. Alert notifications use the alerts cursor. Never use a feed snapshot to reconstruct missing text or fabricate execution success.
3. Keep the **first** `events_cursor` across `GET /agents`, `GET /agents/{agent}` and all `GET /alerts` pages. Each response samples the office stream before its snapshot. Resume with `/events/stream?after=<first cursor>`. Null means empty or unreadable and stays null. Omit both the query cursor and `Last-Event-ID` in this case. Apply retained presence changes in order and re-read the roster to avoid regressing current state. Repeat snapshot recovery on another 410. Deduplicate feed messages by `(stream_id, destination)`, run events by `(agent, stream_id, sequence)` and alerts by `alert_id`. Older alerts have no ID. Use `(stream, cursor)` within each stream and tolerate duplicates across streams. The PoC uses only the paged alerts route to render notifications.
4. For an activity-only 410, page `GET /agents/{agent}/activity` and resume its own tail only if the same wait is still open. The office watermark cannot retrieve earlier run events. For an active run use its filtered run stream, reconcile target and delivery, reopen without cursor with the same filter and skip already processed sequences. Do not resubmit a prompt on any recovery path.

## 5. Office controls and authorization

Permissions are the intersection of the authenticated operator role, `grants.office_grants`, `grants.target_grants_by_port_type[port_type]`, `agent_details[].capabilities`, caller kinds, supported routes and local policy. Require the current roster for any real colleague target. A missing grant or incompatible path disables the feature and rejects crafted or stale callbacks. UI visibility alone conveys no authority.

The table combines server grants with UI safeguards. Unknown grants never expand access.
The mixed stream is operator-only and carries all event kinds without grant filtering.

| Endpoint or operation | Minimum gate and effect |
| --- | --- |
| Health, identity, capabilities | Authenticated bootstrap. Require `backend=mesh`, supported version, office identity, `caller.role=operator` and valid limits. `GET /whoami` must agree. |
| `GET /agents`, `GET /agents/{agent}` | `agents_read`. Filter to real colleague port types. Overview additionally needs `overview`. Fetch current ticket titles only with `board_read`. |
| `GET /events/stream`, `GET /messages`, paired mailbox GET | Operator with `events_stream` for the mixed feed. Require `messages_feed` for feed and mailbox reads. Never expose alerts without `alerts`. |
| `POST /agents/{agent}/envelopes` for a single message | Target `submit`, `Message` allowed, `envelope` path. The sender and every selectable destination are fixed by the verified office. |
| `GET /deliveries/{stream_id}` | Operator with `deliveries`, restricted to a journaled operation. For chat require the path's `status_lookup=delivery`. No arbitrary ID input. |
| Activity GET and SSE | Target `activity_stream` and activity support. Only the current open wait. |
| Live run SSE and `POST /agents/{agent}/runs/{stream_id}/cancel` | Stream only an owned live turn with streaming and feed-resume support. Stop also requires target `cancel` and `supports_cancel`. This is the operator's explicit Stop on their own active run. No lifecycle command or remote tmux Stop. |
| `GET /board`, `GET /agents/{agent}/board` and `POST /agents/{agent}/board` | `board_read` for reads. `board_write` for a confirmed ticket with nonblank title/description, optional priority and a client-generated 32-hex ticket ID. Match it on readback if permitted. Omission gives `priority: null`. A repeated ID conflicts only after materialization. A duplicate while queued can add two tickets. |
| `POST /agents/host/envelopes` | `agents_admin` and allowed `PauseAgent` or `ResumeAgent`, payload `{agent}`. Validate the desired transition against `paused` and poll it after admission. Show a paused destination as queueing. |
| `GET /providers`, `POST /agents` | `providers` plus `agents_admin` for the hire flow. Display safe provider names and model metadata only. Validate `name`, `cli`, `port_type`, discovered `provider` and allowed optional live model/effort. No raw environment, URL, token or cwd entry. Verify the roster and target after 202. |
| `DELETE /agents/{agent}` | `agents_admin`, fresh colleague lookup, exclude infrastructure, selected and in-flight targets. Exact typed name, then a separate confirmation. Refresh until removed or mark pending. A lookup failure alone never proves retirement. |
| `POST /agents/all/envelopes` | `broadcast`, permitted `Message`, explicit full-audience warning and confirmation. Every registered participant except the sender receives a copy. The host dead-letters a plain Message and delivery can be `partial`. The server cannot constrain fan-out to a reviewed roster. |
| `GET /usage`, `GET /alerts` | `usage` or `alerts` respectively. Show reported totals alongside input/output token counts and run counts when present; render missing or zero unpriced-model cost as `cost unknown` rather than `$0.0000`. Alert push is restricted to the paired chat. |
| Local `/new` | Require `contexts`, `supports_new_session` and confirmed `Message.payload.context` semantics. Rotate a random private 1–62 character lowercase/digit/hyphen key per target after confirmation. The legacy `/forget` alias opens the same confirm with an explicit warning, “Start a new local conversation. Previous server memory is not deleted.” No terminal reset. Hide both commands whenever either capability is absent, including current tmux. |

Before each office write re-read relevant grants and target state. A confirmation expires on timeout, restart, changed grants, roster, payload or selection. Burn it durably before I/O. Preserve prior UI state on rejection. Poll for effects with a bounded deadline. No response by the deadline means pending or unknown. Do not automatically replay hire, retire or ticket creation on transport failure. Re-read roster or board before any new operator action.

**Error handling.** A 400 means invalid input, cursor, ID or unsupported route. Repair locally. A 401 or stream revocation stops access and prompts host intervention. A 403 disables the operation and refreshes grants. A 404 triggers scoped reconciliation, never an implicit target switch. Handle 409 according to route (§3, duplicate hire or ticket ID), and 410 as above. Treat 413/422 as size or validation refusals. Never display raw `detail` strings or validation lists. On timeout, 429 or 5xx back off reads only. An ambiguous write requires reconciliation. Never retry a Telegram final send with uncertain delivery. Honor explicit Telegram 429 retry delays on final delivery within a bounded policy. Suppress unchanged edits, coalesce live edits and clear inline controls on terminal flush.

## 6. Telegram screens and confirmations

`h_ui.surfaces.telegram_office` is a separate env-only surface module alongside `h_ui.surfaces.telegram` and `h_ui.surfaces.telegram_fixed` (neither `h-agent` surface is modified). It reuses the stdlib Bot API transport (`api.py`), fail-closed `AccessGate` (`access.py`, receiving only the single paired private chat ID by env — pairing stays in `h-mesh`), and `LiveBubble` (`bubble.py`), preserving lossless 4,000 UTF-16 splitting, the split `429` retry policy, and restart-persistent `update_id` deduplication.

### 6.1 Persistent keyboard, commands and target selection

Every keyboard button, slash command, and inline action is gated on `GET /capabilities` (`grants.office_grants` and `grants.target_grants_by_port_type`). Unavailable controls and empty rows are omitted automatically.

- **Persistent keyboard layout (capability-filtered):**
  1. `🎯 Agent: <name>` (or `🎯 Choose agent` when none selected; auto-selects when exactly one colleague agent is enrolled; excludes `api`, `host`, `relay`)
  2. `📋 Overview` (`overview` + `agents_read`, plus `board_read` for titles) · `🎫 Add ticket` (`board_write`)
  3. `⏯ Lifecycle` (`agents_admin`) · `➕ Hire` (`agents_admin` + `providers`)
  4. `🔔 Alerts` (`alerts`) · `📢 Broadcast` (`broadcast`, disabled in PoC)
  5. `✨ New chat` (`contexts` + `supports_new_session` on active `headless`/`openshell` target only — hidden on `tmux`) · `📊 Usage` (`usage`)
  6. `🛠 Activity · On|Off` · `❓ Help` · `🙈 Hide menu` (`ReplyKeyboardRemove`; `/menu` restores)
- **Registered slash commands (`setMyCommands`, `all_private_chats`, grant-filtered):** `/start`, `/menu`, `/agents`, `/overview`, `/board`, `/ticket`, `/lifecycle`, `/hire`, `/broadcast` (disabled in PoC), `/alerts`, `/usage`, `/new` and `/forget` (eligible targets only), `/voice` (configured helper only), `/activity`, `/status`, `/cancel`, `/help`.
- **Target picker (`/agents`, `🎯 Agent: <name>`):** Lists all colleague agents (`headless`, `openshell`, `tmux`) with port-type tag, live presence (`working` / `idle` / `unknown`), `paused` marker, and `delivery_unverified` warning icon when set. Uses paginated (`PAGE_SIZE = 7`) opaque `<= 64 B` callbacks (`<nonce>:<idx>`, safe for 63-char agent names) bound to the chat's menu revision; stale taps answer `"Expired."`.
- **One-off `@agent <message>` routing:** Strictly anchored to the start of the message (inline `@word` is ordinary text). Validates agent name syntax and live colleague roster without changing the sticky target; empty `@agent` prompts for message text. Prompts routed to a non-default sticky target note the destination explicitly.

### 6.2 Chat turns, receipts, Activity and tmux semantics

- **👀 Receipt invariant:** A single best-effort `👀` reaction (`setMessageReaction`, `retry=False`, off the polling thread) is placed on the user's prompt `message_id` **only after backend admission succeeds** (validated envelope `202`), even when Activity is `Off`. Never reacts on commands, keyboard buttons, callbacks, duplicates, rejections, busy declines, or unauthorized chats. A failed reaction never triggers resubmission.
- **Overlap policy:** Open `⏳ <agent> · thinking…` before dispatch. Reject overlap during a live headless/openshell turn without receipt or a second submission. For tmux, accept ordered follow-ups immediately, each with its own key and receipt after admission. Close the prior wait as superseded and move the watcher to the new turn (§3). **Rejected option:** declining new prompts during the 120-second tmux wait. The deadline only bounds a local indicator.
- **`headless` / `openshell` turns (streaming + remote Stop):**
  - Renders rolling 12-step HTML Activity (`M1`, tool names and states only, parallel tools matched by `call_id`, never commands/args/output) and streams the answer separately in plain-text `M2` (or a single plain bubble when Activity is `Off` or no tools run).
  - Inline `⏹ Stop` and `/cancel` trigger non-blocking cancellation (`POST /agents/{agent}/runs/{stream_id}/cancel`); a 202 means the request was queued. The run terminal determines execution outcome, the verified mailbox provides final text and `GET /deliveries/{stream_id}` reports custody only.
- **`tmux` turns (no completion event, no remote cancel):**
  - Dispatched via `POST /agents/{agent}/envelopes` (`kind: "Message"`, implicit `api` sender, omit `as`) carrying a stable per-action `Idempotency-Key`.
  - **No remote cancel:** The `tmux` thinking indicator does **not** offer a remote `⏹ Stop` button. `/cancel` only dismisses the local wait indicator (never claiming the remote tmux agent stopped).
  - **Per-agent Activity stream:** Opened **only while the chat's thinking indicator for that agent is open** (when `activity_enabled` is `On` and `activity_stream` is granted), displaying tool names only; closed as soon as the thinking indicator ends.
  - **Indicator completion (first correlated reply or 120 s timeout):** `/events/stream` `message` frames act as a wake-up; `GET /agents/api/messages` is the authority for full verified replies (the office feed truncates text at 16,384 chars and can omit `in_reply_to`). Unless superseded or dismissed, the thinking bubble finishes on the **first verified `api` mailbox reply from the frozen agent with `in_reply_to == stream_id`**, replacing/finalizing cleanly with that reply. If no correlated reply arrives within **120 s**, the indicator ends with a calm status note queried from `GET /deliveries/{stream_id}` (e.g., `"Delivered to <agent>; no reply within 120s — later replies will arrive as separate messages."` or dead-letter/failed/unresolved detail), **never** marking an in-progress tmux run as failed and **never** auto-resubmitting.
  - **Later and unsolicited replies:** Any follow-up message after the first correlated reply, any reply arriving after the 120 s wait, and any authorized unsolicited message in the paired mailbox is posted as its **own separate plain-text Telegram message** (prefixed with `<agent>:` and split losslessly at 4,000 UTF-16 units) — **never editing** an older bubble or finalizing an unrelated turn.
- **Lost 202.** Never auto-resubmit. Offer one explicit **Retry safely (same key)** action using the frozen request and original key within 23 hours. Explain that this can make the first send if the original never arrived. On a reservation 409 remove the button and show “Admission unknown. Your message may already be queued. Check the office before sending again.” Do not react with 👀. When a stream ID is known, use `GET /deliveries/{stream_id}` for custody.
- **Live alerts:** Incoming `alert` frames from `/events/stream` (`blocked`, `stalled`, `credential`) render as standalone notices in the paired chat without disturbing active turn bubbles; `/alerts` displays the recent tail on demand.

### 6.3 Office controls, capability gating and confirmation rules

**Confirmation rule.** Every administrative, board, context or fan-out write requires a **fresh, single-use confirmation** bound to the chat owner, message ID, revision, target, and exact payload parameters via an opaque `<= 64 B` nonce callback. Tapping clears the inline keyboard immediately, rejects duplicate/stale taps with `"Expired."`, preserves state with a safe error on backend failure, and treats `202` as `"queued"` / `"admitted"` (never `"done"`). `/cancel` aborts any open wizard. Undo actions always require their own fresh confirmation.

| Control | Required Grant(s) | Interactive Flow & Confirmation Rule | Backend Route & Displayed Status |
| --- | --- | --- | --- |
| **List agents & presence** (`/agents`, `🎯`) | `agents_read` | Read-only inline picker showing port type, presence, `paused`, `delivery_unverified`. | `GET /agents` (and `GET /agents/{agent}`) |
| **Office Overview** (`📋 Overview`, `/overview`) | `overview` + `agents_read`, `board_read` for tickets | Read-only summary of every colleague agent: presence, `paused`, `delivery_unverified`, and current `doing[0]` title when permitted. | `GET /agents` + `GET /board` |
| **Task board** (`/board [all]`) | `board_read` | Read-only `doing`, `todo` (up to 10), `hold`, and `done` count for the active agent or whole office. | `GET /agents/{agent}/board` or `GET /board` |
| **Usage** (`📊 Usage`, `/usage`) | `usage` | Read-only office `total_usd`, `by_agent` totals, and unpriced headless counters. | `GET /usage` |
| **Alerts** (`🔔 Alerts`, `/alerts`) | `alerts` | Read-only tail of recent watchdog alerts (plus live `/events/stream` `alert` push). | `GET /alerts` |
| **Add ticket** (`🎫 Add ticket`, `/ticket`) | `board_write` | Wizard: pick colleague agent → title → nonblank description (typing `-` copies the title, since the server requires a nonblank description) → optional trimmed single-line priority (free text, omitted gives null) → **single-use Confirm card** showing exact agent, title, description, priority. | `POST /agents/{agent}/board` → `"queued"` |
| **Pause / Resume** (`⏯ Lifecycle`, `/lifecycle`) | `agents_admin` | Pick colleague agent → choose `Pause` or `Resume` → **single-use Confirm card** naming agent and action. Optional `↩ Undo` opens a new confirmation. | `POST /agents/host/envelopes` (`PauseAgent` / `ResumeAgent`) → `"queued"`; verify via `GET /agents/{agent}` `paused` |
| **Hire agent** (`➕ Hire`, `/hire`) | `agents_admin` + `providers` | Wizard: validated agent name (rejecting reserved `host`/`api`/`relay`/`all`/`switch`/`watchdog`/`office`) → supported CLI → `port_type` (`headless`/`openshell`/`tmux`) → discovered provider from `GET /providers` (no free-text URLs or secrets) → model/effort (`headless`/`openshell` only; omitted on `tmux`) → **single-use Confirm card** with exact summary. | `POST /agents` → `"admitted"` (+ `📋 Copy name`; poll `GET /agents/{name}`) |
| **Retire agent** (`⏯ Lifecycle` → Retire) | `agents_admin` | **Never one tap.** Pick eligible colleague agent (infrastructure `api`/`host`/`relay` and the currently selected target excluded) → **exact case-sensitive typed name confirmation** (mismatch re-prompts) → **separate single-use Confirm button**. | `DELETE /agents/{agent}` → `"admitted"`; refresh `GET /agents` |
| **Broadcast** (`📢 Broadcast`, `/broadcast`, disabled in the PoC) | `broadcast` | Show the exact message and the audience warning below before a single-use **Confirm broadcast** button. | `POST /agents/all/envelopes` → `queued`. Report mixed delivery as `partial`. |
| **New chat** (`✨ New chat`, `/new`) | `contexts` + `supports_new_session` (`headless` / `openshell` only) | **Single-use Confirm card** naming the target agent whose conversation context will rotate (strictly hidden when `supports_new_session=false`, including all `tmux` targets). | Local per-target `payload.context` rotation (no server deletion) |

**Broadcast confirmation copy for a future implementation**

> Broadcast to every registered participant, including `host`? Only the sender is excluded. The server cannot limit delivery to the roster you reviewed. The host will dead-letter its copy of a plain message, so delivery may be partial.

Keep the exact message visible with this warning. Checking the roster again cannot freeze the recipients. Do not retry the whole broadcast after partial delivery. The PoC does not register a broadcast action or send to `all`.

**Ticket creation after a lost response**

A ticket ID provides a lookup reference. The server checks for a duplicate only once the ticket appears on the board. Two submissions with the same ID can both queue and create two tickets. After a lost 202, look for the ID with `GET /agents/{agent}/board`. If it is absent, show “Ticket creation unknown. It may still be queued.” Never retry automatically or offer the envelope retry button for a ticket.

## 7. Legacy feature mapping

Mapping of every legacy `h-mesh` (classic + headless) and shared Telegram feature from `archive/rich-standalone:docs/telegram-feature-inventory.md` to `h_ui.surfaces.telegram_office` against the final contract (`docs/telegram-office-api.md` + `docs/building-clients.md`).

| Legacy Feature | Source(s) | Status in `telegram_office` | Mapped `h-mesh` Endpoint / Mechanism | Notes |
| --- | --- | --- | --- | --- |
| `👀` receipt on user prompt | HA-Prev, HM-Classic | **Keep** | Telegram `setMessageReaction` after envelope `202` | Best-effort `retry=False`, off polling thread; never on commands/buttons/errors. |
| Thinking bubble + typing indicator | HA-Prev, HM-Head | **Keep** | Telegram `sendChatAction("typing")` + `LiveBubble` | One active indicator per chat; ends on first correlated reply or 120 s on `tmux`. |
| Rolling 12-step Activity `M1` + separate plain `M2` | HA-Prev, HM-Classic | **Keep** | `GET /agents/{agent}/activity/stream` (opened only during active turn) + `/events/stream` `run` / `message` | tmux exposes only tool names. Use call IDs only for correlated live run events. |
| Inline `⏹ Stop` & `/cancel` | HA-Prev, HM-Head | **Keep (scoped)** | `POST /agents/{agent}/runs/{stream_id}/cancel` (`headless`/`openshell`) | No remote cancel for `tmux` (`/cancel` closes local wait/wizard only). |
| Per-chat `/activity [on\|off]` | HA-Prev | **Keep** | Local `0600` state under `XDG_STATE_HOME` | Persisted across restarts; `👀` receipt still fires when `Off`. |
| Persistent keyboard, `/menu`, `🙈 Hide menu`, `/start`, `/help`, `/status` | HM-Classic, HM-Head | **Keep (unified)** | `GET /capabilities` + `GET /agents` | Capability-filtered rows and `setMyCommands`. |
| Agent roster & target picker (`/agents`, `🎯`) | HM-Head, HM-Classic | **Keep (unified)** | `GET /agents`, `GET /agents/{agent}` | Shows all colleague port types (`headless`, `openshell`, `tmux`); `<= 64 B` opaque callbacks. |
| Leading `@agent <message>` one-off routing | HM-Classic | **Keep** | `GET /agents` + `POST /agents/{agent}/envelopes` | Anchored to message start only; sticky target unchanged. |
| `📋 Overview` & `/board [all]` | HM-Classic, HM-Head | **Keep (both)** | `GET /agents`, `GET /board`, `GET /agents/{agent}/board` | Presence + active `doing[0]` in Overview; full columns in `/board`. |
| `🎫 Add ticket` wizard | HM-Classic | **Planned, disabled in PoC** | `POST /agents/{agent}/board` | Single-use confirmation. A queued ticket ID cannot prevent duplicates. |
| `⏯ Lifecycle` Pause / Resume | HM-Classic | **Keep (confirm added)** | `POST /agents/host/envelopes` (`PauseAgent`/`ResumeAgent`) + `GET /agents/{agent}` | Single-use confirm; `Undo` requires new confirm; host actions are queued. |
| `⏯ Lifecycle` Retire | HM-Classic | **Keep (hardened)** | `DELETE /agents/{agent}` | Excludes `api`/`host`/`relay` & active target; exact typed name + separate confirm. |
| `➕ Hire` wizard | HM-Classic | **Keep (REST v2 + confirm)** | `GET /providers` + `POST /agents` + `GET /agents/{name}` | Discovered providers only (no free-text secrets/URLs); single-use confirm; reports `"admitted"`. |
| `📢 Broadcast` | HM-Classic | **Planned, disabled in PoC** | `POST /agents/all/envelopes` | Show the §6 warning about the host copy and the lack of a roster restriction. |
| `🔔 Alerts` & live `AlertPusher` | HM-Classic | **Keep** | `GET /alerts` + `GET /events/stream` (`event: alert`, `Last-Event-ID` resume) | Use the first snapshot watermark and read alert pages on their own cursor (§4). |
| Async mailbox `ReplyPusher` & unsolicited messages | HM-Classic | **Keep (unified)** | `/events/stream` (`event: message` wake-up) + `GET /agents/api/messages` (authority for full verified replies) + `GET /deliveries/{stream_id}` | Later & unsolicited replies posted as separate messages, never edits; `410` resync via `GET`. |
| `✨ New chat` (`/new`, alias `/forget`) | HM-Head | **Capability-gated** | Local per-target `payload.context` rotation (`contexts` + `supports_new_session`) | `headless`/`openshell` only; strictly hidden on `tmux` (`supports_new_session=false`); single-use confirm. |
| `📊 Usage` (`/usage`) | HM-Head | **Keep** | `GET /usage` | Office `total_usd` + `by_agent` + unpriced headless counters. |
| Lossless 4,000 UTF-16 split, split `429` retry, `update_id` dedup, TLS + CA pinning, secret scrubbing | All legacy | **Keep** | Reused from `h_ui.surfaces.telegram` + office state store | No `--insecure`; strict TLS off loopback; `Idempotency-Key` on envelope sends. |
| `👁 Watch` / `/watch` / `/unwatch` (WS `:8081` pane tail) | HM-Classic | **Dropped** | None | Coupled to tmux WS `:8081`; tmux already shows live output (see §8). |
| `/run <agent> <cmd>` (`Command` envelope) | HM-Classic | **Dropped** | None | Unsafe raw terminal command injection (`building-clients.md` forbids exposing `Command`). |
| `--insecure` / `H_MESH_INSECURE=1` | HM-Classic | **Dropped** | None | Strict TLS cert + hostname verification with optional CA bundle only. |
| Single-bubble transient tool header | HM-Head | **Dropped** | None | Superseded by rolling Activity `M1` + separate answer `M2`. |
| Cloud `edge-tts` voice | HM-Classic | **Dropped** | None | Speech uses an optional local helper. |
| In-bot pairing & group chats | HM-Classic, HM-Head | **Dropped / Host-owned** | Env from `h-mesh` launcher | Pairing stays in `h-mesh`; `h-ui` accepts only the paired private chat ID via env. |
| Voice replies (local renderer) | HA-Cur | **Optional in PoC** | Local helper and Telegram `sendVoice` | Deliver text first. Speak only a verified reply that ends the current wait. |
| Inbound & outbound attachments (`Attachment` / `sendDocument`) | HM-Head, HM-Classic | **Deferred (post-v1)** | `POST /agents/{agent}/envelopes` (`Attachment`, no memory/context) + `sendDocument` | v1 replies with a clear text-only notice on non-text messages (see §8). |
| `📊 Dashboard` Mini App (`MINI_APP_URL`) | HM-Classic | **Deferred (post-v1)** | `web_app` button / `setChatMenuButton` | Revisit once `h-ui` web surface supports offices. |
| Ticket edits/deletes (`PATCH`/`DELETE /agents/{agent}/board/{id}`), `/documents`, federation (`/coops`, `/offices`) | REST v2 | **Out of scope (v1)** | CLI / future | Not part of legacy Telegram parity or v1 scope. |
| Live answer segments, bounded previews and reconciliation | HM-Head | Adapt | `GET /events/stream` run frames + verified mailbox | Bound the tail and coalesce edits. Replace `assistant.message`, append deltas, finish from the mailbox. Drop AG-UI as a second submission path and never concatenate distinct final messages. |
| REST v1 sequences and `storage_failed` | HA-Prev | Drop wire format | Office SSE, delivery and mailbox (§§3–4) | Keep safe error, empty reply, cancelled partial and missing-reply treatment. No h-agent job lookup in office mode. |
| Silent reply threading, edit fallback, unchanged edits | HM-Head, HA-Prev | Keep | Bot API `sendMessage`, `editMessageText` | Thread the thinking card to the user's prompt where supported. Ignore unchanged edits. Only a definite edit refusal can justify a fallback send. |
| Poll abort, update filtering and per-chat ordering | Shared | Keep | Bot API `getUpdates`, local workers | Interrupt held sockets on shutdown. Ignore edits, isolate exceptions, never await slow REST on the poller. |
| Target compare-and-set, stale menus, ForceReply and paginated pickers | Shared | Keep | Fresh `GET /agents`, local revisions | Bind opaque callbacks to owner, originating message, action, target and revision. Newer target choices win. |
| Slash parser, file-like paths, help and settings | Shared | Adapt | Local parser, `GET /capabilities`, `GET /agents/{agent}` | Treat Unix paths as text. Put read-only office context in `/status`. Drop standalone `/settings` controls. |
| Session index, Chat N, `/sessions`, `/rename`, `/delete` | h-agent | Drop | None | Office targets are colleagues. Local context rotation is covered separately. |
| `/memory`, `/recall`, `/cli`, `/model`, `/effort`, `/profile` | h-agent | Drop | None for a turn | No standalone tuning on an office target. Creation choices live only in Hire. |
| Stdlib transport, redaction and safe Unicode | Shared | Keep | HTTPS, SSE, Bot API | Shape-only logs. Redact bearer, bot URL, signatures, raw error bodies, message text and tool data. Sanitize malformed Unicode before rendering. |
| Managed launchers, pairing, dry-run and one-shot flags | Shared | Replace or drop | Host supervision (§1) | Drop in-process h-agent setup, old daemon wrappers and classic CLI modes. Exercise offline HTTP fixtures instead. |

## 8. Operator decisions

The table records current PoC choices and options for later releases.

| # | Topic | Options | Recommendation |
| --- | --- | --- | --- |
| 1 | **`/watch` tmux pane snapshot** | Add a static one-shot REST pane snapshot button/command (requires new `h-mesh` REST route) vs. keep `/watch` dropped. | **Skip in v1.** Legacy WS `:8081` live pane tail stays dropped; tmux already shows live output, and `/agents/{agent}/activity/stream` covers tool visibility while a turn is open. |
| 2 | **Voice replies** | Configure both local renderer paths or leave both unset. | **Available.** Register `/voice` only when configured. Muting drops pending speech. See [voice setup](TELEGRAM-OFFICE.md). |
| 3 | **Attachments (inbound + outbound `send-file`)** | Build in v1 vs. defer to post-v1 (inbound `Attachment` without joining chat memory/context, 10 MiB cap, strict basename/MIME; outbound `sendDocument`). | **Defer (post-v1).** v1 replies with a clear text-only notice on photos/documents; recheck the final transfer contract before adding either direction. |

## 9. Offline verification

Use two isolated fake HTTP services on loopback, one implementing the final h-mesh API examples and fault responses and one recording Bot API calls. Use synthetic credentials, a disposable HOME and state directory, deterministic time and scripted connection drops. No live office, Telegram, vendors or real enrollment. Run `python -m tools.run_tests` and report collected, passed and skipped counts.

| Test group | Observable contract |
| --- | --- |
| Install and lifecycle | Launch the installed module under isolated Python. Check missing or multiple chat IDs, malformed URL, trust failure, wrong office, coop token, missing grants, empty roster, one poller, 30 s retry ceiling, exit codes, SIGTERM interrupt of long polls and supervisor escalation. Assert no secrets in output, tracebacks or callback payloads. |
| Access and routing | Drop group, wrong-sender, bot, edited and forged callback updates before work. Verify leading-only mentions, sticky target revision, removed targets, 64-byte callbacks, stale menus, double taps, restart dedup and failed checkpoints. |
| Admission | Capture exact encoded envelope and header. Lose the first 202 before and after queue admission. Verify zero automatic retry, explicit same-key recovery, one receipt, no duplicated send, 409 variants, 24-hour expiry, changed caller and a restart without recoverable body. Exercise all delivery states and null/pending/unverified confirmation. |
| tmux | No terminal frames. Test first verified reply before/after HTTP response, ordered follow-ups with unique keys and independent receipts, supersession during a delayed edit, missing or stripped correlation, wrong sender, same sender answering another question, duplicate item, long truncated feed vs full mailbox, concurrent timeout, local dismissal, subsequent replies and unsolicited messages. Only the first matching reply may finish the open bubble. |
| Live agents | Verify headless and openshell drafts, tool interleaving, segment replacement, cancellation racing success, terminal without mailbox, mailbox before terminal and dropped terminal. No duplicate final, leaked tool data or synthetic completion. |
| Streams | Replay split SSE frames, keepalives, malformed and stale IDs, multiple pages, empty streams, cross-stream reordering, revocation and each 410 path. Assert snapshot reads and independent cursors. Activity ends with its owning wait. Test working/idle/unknown, paused, stalled and unverified independently. |
| Controls and delivery | Exercise each §5 route with/without grants, modified confirmation fields, changed roster, expiry, cancellation and repeated taps. Assert no write before confirmation. Include typed retirement, exclusions, queued host action, lost admin response, partial broadcast, unpriced usage, long Unicode, 429 and ambiguous Telegram sends. |

## 10. Contract decisions and remaining deployment checks

- The PoC uses the built-in `api` sender. The operator omits `as`. A dedicated
  mailbox needs an enrolled participant and signed `as` on a published door.
  The tmux CLI supplies correlation only through `--reply-to`.
- Only envelope writes support `Idempotency-Key`, including host and broadcast
  envelopes. Hire, retire and board writes lack that protection. After an
  uncertain ticket creation, check the board for the client ID and never
  auto-retry, even if the request has yet to materialize.
- Hire and retire need `agents_admin`. The hire UI also requires `providers`
  for discovery. The server accepts supported CLI values with
  headless, tmux or openshell. Model and effort apply only to headless and
  openshell. Only headless supports a working-directory override.
- Context rotation requires `contexts` and `supports_new_session`. It changes
  `Message.payload.context` for headless and openshell. A tmux session cannot rotate.
- Named-account discovery is available read-only in `0aa1b120`: operator
  `GET /capabilities` carries `accounts` (per-CLI host account names, never paths,
  tokens or login state) and `GET /agents` carries
  `agent_details[].capabilities.tuning.accounts`. Both fields are available in the
  contract but not used by the PoC.

Before release, verify mailbox ownership, actual provider availability,
supervisor handoff and real-service timing. A name alone does not establish
continuity after retirement and re-enrollment.
