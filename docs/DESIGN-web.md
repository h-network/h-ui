# Web UI for one h-agent session

Design for review on h-ui develop `3eeabb7`. Embedded mode is the only proposed build. The host starts `h_ui.surfaces.web` as a sibling of [Telegram](TELEGRAM.md). One process serves both packaged assets and a small authenticated API on **one loopback listener**. Its only upstream is the h-agent process that launched it. The [HLD note](HLD.md#embedded-web-listener) records this exception.

One operator uses the agent's startup transcript, shared with the host CLI. All tabs share one controller and one turn slot. Switching providers can disclose recalled text to the next provider. Session and host administration stay on the CLI. This design adds no changes to `h_ui.core`, Telegram or the backend API.

## 1. Launch and ownership

The installer opts in to a pinned h-ui package. On explicit Web launch, h-agent starts its API, chooses the Web address and port, creates separate credentials and starts the installed module under isolated Python. h-ui does not scan for servers, read a connection file in embedded mode, start inference, or open a second port for static files or health checks. Use Python stdlib `http.server`, JSON and SSE, plus installed HTML, CSS and vanilla JS assets with no build step.

The proposed environment consists of four required inputs. Unknown variables have no effect on the profile or its security policy. Allow the usual private state location via `XDG_STATE_HOME` or `HOME`.

| Variable | Embedded validation and use |
| --- | --- |
| `H_UI_WEB_BIND` | One literal `127.0.0.1:PORT` or `[::1]:PORT`. Require canonical decimal 1–65535. No DNS, wildcard, interface zone, whitespace, implicit port or zero. Bind only the supplied family and tuple. Set IPv6-only on IPv6. |
| `BACKEND_URL` | Host's actual absolute HTTP loopback root with explicit port, e.g. `http://127.0.0.1:8765`. Use the same literal address rules. Reject userinfo, paths beyond an optional slash, query, fragment and the Web listener's own tuple. |
| `BACKEND_TOKEN` | Nonempty visible ASCII bearer without whitespace. Pass only to `Adapter`. No URL, CLI argument, generated HTML or browser response contains it. |
| `H_UI_WEB_LAUNCH_TOKEN` | Independent 32 random bytes from the host, encoded as 43 unpadded base64url characters. Validate canonical encoding and reject equality with the bearer. Used once for browser login. |

Validate before network I/O. Construct the one connection and check discovery, bind once and report readiness to the parent only after the listener and controller are ready. The host must wait for this signal before offering a launch link. A different process on a busy port must never receive it.

| Exit | Meaning |
| --- | --- |
| 0 | Normal shutdown including SIGTERM/SIGINT. Stop admission, revoke browser sessions, wake streams, dispatch `Shutdown(timeout_s=3)` for the Web-owned turn, close the listener and join workers within the host grace period. |
| 2 | Missing, malformed or unsafe configuration, invalid connection, failed initial discovery/authentication, or unsafe private state. No usable listener. |
| 1 | Bind failure including port in use, missing packaged assets or fatal listener/runtime failure. No port substitution, wildcard fallback, autorestart or browser redirect. |

The launcher supervises the child. Closing a tab, losing SSE or signing out only ends browser access. Killing the client is a different operation and can request cancellation of **its own** active run.

## 2. Connections and security boundaries

| Layer | Responsibility |
| --- | --- |
| 1. Host | h-agent controls install, bind, tokens, workspace, tool policy, process lifetime and the served transcript. |
| 2. Connection layer | A launch profile produces a validated list of `{id, kind, endpoint, credential, capabilities}`. Keep credentials private to the server. Resolve an authorized ID before controller access. |
| 3. Web authentication | Bind one operator to an expiring cookie and allowed connection IDs. Verify request origin, host and CSRF independently of backend credentials. |
| 4. Gateway | Allow only the actions in §4. Validate fields, size, rate, revision, capabilities and turn ownership. Expose a safe projection of each response. |
| 5. Core | One browser-independent `Controller` and `Adapter` use the existing [intents and events](../h_ui/core/models.py). The core owns selections, durable deduplication, admission, cancellation, usage and backend recovery. |
| 6. Backend | h-agent checks its bearer and enforces provider limits, single-job admission and management grants. A backend grant never creates a Web route. |

**Embedded.** Construct exactly one record, with stable local ID `agent`, kind `h-agent`, endpoint and credential from the host and capabilities from authenticated `GET /api/v1/capabilities`. Reject zero, duplicate, unexpected, incomplete or unresolvable records. Require a valid standalone session. An unavailable CLI is a disabled choice. The gateway gets an ID-bound controller, never a request-selected URL. The browser gets only `{id,kind,label}` from the list and the display-safe capability subset from its snapshot. The listener and frontend never branch on configuration source.

Use fixed internal controller identities for this deployment and operator (the constructor's `bot_id` and `chat_id` parameters). Never derive these from a tab, cookie, port or chosen CLI. Isolate deployments with separate state roots. Use `h-ui/web` below the private state root, distinct from Telegram. Core scopes its mode-0600 atomic checkpoint by identity and startup session. It retains preferences, revision, the last 512 claims and minimal pending-turn references. Browser auth, live content, cursors and event replay stay in memory. Start with `controller.recovery` when present. Do not copy transcript files.

**Standalone, later.** A separate profile could read a protected backend list, apply per-user grants and expose authorized connections through the same list boundary. First consider h-agent, then offices with their own adapters and lifecycle. Require user login, TLS, a hardened serving stack, credential management, remote-capable backends, tenant isolation, and explicit rules for switching during a turn. Launching h-ui independently changes host ownership and requires an operator decision. No standalone entry point, remote bind, profile switch, backend editor or office code ships here.

## 3. Browser authentication and request policy

**Trust model.** Protect against unrelated sites, forged browser requests, DNS rebinding, accidental credential disclosure and untrusted model output. Trust the local machine, OS account, browser profile and other listeners on this host. [Cookies share a host across ports](https://www.rfc-editor.org/rfc/rfc6265.html#section-8.5). A malicious local process, browser extension or same-host server able to steal a cookie is outside embedded protection. Do not expose this listener through a proxy, tunnel or LAN. Python documents the [limits of http.server](https://docs.python.org/3/library/http.server.html).

1. The host hands the operator a private link to the exact listener with `/#launch=<token>`. The [fragment stays out of the HTTP request](https://www.rfc-editor.org/rfc/rfc3986.html#section-3.5). JS copies it into memory and replaces the current history entry before making any API call. Never accept bootstrap secrets in a query or a GET. A copied URL, earlier history or a clipboard can still leak it.
2. Exchange it once, within 120 seconds of readiness, on the same origin. Check it in constant time and consume it atomically. Issue a fresh independent 256-bit opaque session ID and CSRF secret. Do not adopt a supplied cookie. Discard the launch token. A lost exchange reply permits a same-origin cookie check, never a second exchange of that token. Fresh login requires a new host launch link.
3. Set `h_ui_web` with `HttpOnly`, `SameSite=Strict`, `Path=/api`, no Domain and no persistent lifetime. Loopback HTTP does not rely on `Secure` cookie support. Future HTTPS must set `Secure`. Use a server-side 30-minute idle and 8-hour absolute expiry. Heartbeats never extend access. Revoke on logout or exit, expire the cookie at the same path and terminate corresponding streams. Store CSRF only in JS memory. Require `X-H-UI-CSRF` on every authenticated mutation including logout.
4. Require the exact canonical Host for the bound numeric origin, accounting for default port serialization. Check the socket peer is loopback. Reject duplicate Host, absolute request targets, spoofed forwarding headers and foreign or null Origin. Require exact Origin including scheme and effective port for all writes, including bootstrap. For protected reads and EventSource require exact Origin or, when absent, `Sec-Fetch-Site: same-origin`. Reject contradictory fetch metadata. Do not enable CORS, JSONP or permissive preflight. Host prevents an attacker-controlled DNS name rebinding to loopback. Origin and CSRF also protect against cross-port requests.
5. Serve only named assets with fixed MIME types. Use `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff` and CSP `default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`. No inline code, third-party resources, executable markup, service workers or browser persistence of content.
6. Disable default HTTP access/error logging. Log route templates, status, timings and random diagnostic IDs only. Omit query strings, headers, raw URLs, request/response bodies, SSE records, message content, labels, cookies, credentials and exception dumps. Use fixed safe messages for the browser.

Timeouts and limits below are proposed implementation defaults for review. Bound concurrency **before** spawning workers. Start with 16 handlers, up to 4 streams, reserved capacity for Stop, 5-second header/body and blocked-write deadlines, 16 KiB aggregate headers and a 2 KiB request target. Limit login attempts to 5/minute per listener, authenticated reads to 120/minute and mutations to 30/minute per session. Give Stop a separate idempotent path so chat traffic cannot exhaust it. Return `429` with `Retry-After` for rate limits and `503` on saturation. Refuse work before dispatch and never queue a prompt behind a running turn.

## 4. Gateway actions

Paths below are exhaustive. `C` means `/api/connections/{id}` with an exact authorized connection ID. Upstream paths below are relative to `/api/v1`. The gateway calls intents on the existing controller. It never exposes a generic request function, path prefix proxy, session chooser, host operation, provider credentials or arbitrary backend headers. Discovery runs on startup and conflict refresh, including capability-gated `GET /accounts` and `GET /profiles` when enabled. Settings and current status are read from the snapshot.

Require UTF-8 JSON objects for nonempty writes and a single valid Content-Length. Reject duplicate keys, unknown fields, wrong types including booleans as integers, invalid Unicode, nonfinite numbers, compressed/chunked bodies, GET bodies, ambiguous paths and extra or repeated query keys. Cap send envelopes at 160 KiB and other writes at 4 KiB. Core enforces the exact upstream limits after encoding. Responses use JSON except for assets, empty responses and SSE. Errors use `{error:{code,message}}` with safe local strings.

| Browser request | Input and successful result | Core or upstream effect, refusals |
| --- | --- | --- |
| `GET /`, `GET /app.js`, `GET /app.css` | Public shell and packaged files only. No secrets or preloaded state. | No upstream call. All other assets 404. |
| `POST /api/session` | `{launch_token}` → 200 `{csrf}` and cookie. | Local exchange. Invalid, expired or reused token 401. |
| `GET /api/session` | Authenticated reload → 200 `{csrf}`. | Local cookie and origin check. Expired 401. |
| `DELETE /api/session` | Empty body → 204. | Revoke browser access only. Bad CSRF 403. |
| `GET /api/connections` | 200 `{connections:[{id,kind,label}]}`. | Filter server records for this operator. No secret fields. |
| `GET C/snapshot` | 200 `{snapshot,turn,checks,cursor}`. | `GetSnapshot` plus consistent event state (§5). No transcript lookup. |
| `POST C/send` | `{text,dedup_key,revision}` → 202 `{turn_id}` for a local attempt. Nonblank text without NUL. | `SubmitPrompt` → at most one `POST /runs`. Check usable CLI and advertised sizes. Busy, rejection and acceptance are distinct events. |
| `POST C/stop` | `{turn_id}` for current local turn → 202 `{stopping:true}`. | `CancelTurn` signals immediately. At most one empty `POST /runs/{run_id}/cancel` after admission. Stale or foreign handle 409. |
| `POST C/cli` | Choice envelope with an installed, available CLI name. | `SelectProvider` retains recall, clears model and effort on change. Disabled choice 409. |
| `POST C/model` | Choice with allowed model or null. For unrestricted names apply the core's 200-character grammar, disallow `..`. | `SetModel`. Fixed is read-only, empty allowlist disables overrides. Invalid 400 or conflict 409. |
| `POST C/effort` | Choice with a listed string including `""`, or null. | `SetEffort`. Empty string explicitly selects native CLI behavior. Invalid 400. |
| `POST C/memory` | Choice with integer 0 through `turns_max`, or null. | `SetMemory`. Zero disables recall and still saves successful exchanges. Invalid 400. |
| `POST C/activity` | Choice with strict boolean. | `SetActivity`. Local visibility can change while running. Invalid 400. |
| `GET C/usage` | 200 `{last_run,session_totals_by_provider}`. | `GetUsage` reads observed terminal data. No vendor or billing request. |
| `GET C/history?limit=5` | Optional URL-encoded `before` from the prior page. Return `{exchanges,has_more,next_cursor}`. | Optional `GetHistory` → `GET /sessions/{startup_session}/history`. Verify echoed session, strip run IDs, no list. Missing transcript → empty page. Invalid cursor 400, busy 409, oversized 413, unavailable 503. |
| `POST C/check` | `{turn_id}` from `checks` → 200 `StatusCheckResult`. | Consume the offered check once. `CheckRunStatus` performs one `GET /runs/{run_id}`. Invalid or spent 409. A missing job is uncertain. |
| `GET C/events?after=<cursor>` | Authenticated `text/event-stream`. Bad cursor syntax 400. | Subscribe to the gateway event log. Never open an upstream stream per tab. |

**Choice envelope.** Send `{value,dedup_key,revision}`. Return 200 `{snapshot}`. Setters update private preferences, with no upstream mutation until the next prompt. Null resets to service inheritance. Core omits unset fields, `conversation_id`, `store` and `history`. It sends `prompt`, a provider override when needed and validated tuning. The browser cannot supply account, profile, history budget/age, session, raw arguments or arbitrary settings.

**Ordering and validation.** Serialize the revision check and dispatch of choices and sends per connection. Re-read `GetSnapshot`, enforce `effective_actions` and reject stale revisions with `409 stale_revision` plus a snapshot refresh. A concurrent send against an already active Web turn can be refused locally with `409 busy` and `scope:"own"`. A `TurnBusy` emitted by core without `TurnStarted` has the same meaning. A started attempt declined upstream is external. Stop and Check use local turn identity instead of a menu revision. Run slow history/check reads outside the mutation queue and keep Stop independent.

Each new send or choice uses a fresh 32-character lowercase hex `dedup_key`. The browser keeps it for that action only. Reject known claims with `409 duplicate` without dispatching again, including a duplicate reported by core. The 512-claim checkpoint is bounded. It cannot provide permanent exactly-once delivery. Never automatically resubmit a lost POST, even with its old key. Fetch state after a dropped reply and reconcile using the current turn, history or workspace. A local 202 or lost browser response alone proves nothing about backend admission.

Use 400 for malformed data, 401 for browser authentication, 403 for request policy, 404 for unknown paths or unauthorized connection IDs, 405 for unsupported methods, 413 for size, 415 for media type, and 409 for conflicting state. Fail closed on checkpoint failure. Keep backend authorization failures distinct from browser login failures. Report backend errors as safe turn events or a `502 backend_access` read error. A refused local action issues no backend request.

## 5. Streaming, recovery and delivery

**Two independent cursors.** The controller owns backend run IDs and sequences. The gateway owns an in-memory stream for one connection across turns. No browser event ID becomes a backend sequence or credential.

1. Supply a nonblocking `emit` sink. One ordered consumer reduces events into a current view and a replay log. Initialize from `GetSnapshot` and `controller.recovery` before serving. Update the view, append a frame and advance the gateway cursor together. Under that same lock copy the reduced snapshot and its cursor. Never combine a newer controller snapshot with an older draft. Refresh authorization and live controller state separately at action time.
2. `snapshot` is the display-safe `ChatSnapshot` without `chat_id`. `turn` is null or the current/latest local attempt with `turn_id`, provider, phase, admission flag, current segment and bounded draft, last 12 activity steps and any terminal result. `checks` contains only local IDs eligible for a single status lookup. Preserve a pending submission with no backend ID as uncheckable uncertainty. There is no prompt archive in the gateway. A tab can receive events before the send response. Merge by `turn_id` and render only one assistant card per attempt.
3. Issue opaque `epoch:sequence` IDs using a random process epoch and increasing integer. `EventSource` starts after the snapshot cursor. On reconnect use the [Last-Event-ID header](https://html.spec.whatwg.org/multipage/server-sent-events.html#the-last-event-id-header) in preference to `after`. Register replay and live delivery without a gap. Ignore duplicates. A stale epoch, future ID or evicted cursor gets a named `reset` frame and stream close. The browser closes that source, reloads the snapshot and opens a new one. A detected gap takes the same path. Never expose backend 410 as an opaque EventSource failure.
4. Keep up to 512 frames or 4 MiB per connection, a bounded 64 KiB draft tail with a truncation flag and the latest full terminal answer separately within the adapter response bound. On a frame too large for replay advance the replay floor and force snapshot recovery for lagging tabs. Never silently truncate final text. Each subscriber tracks a cursor. Disconnect slow writers instead of blocking the reducer. Send comment heartbeats every 15 seconds. Check cookie validity at open, on each delivery and heartbeat. On revocation end delivery immediately. On an opaque SSE error probe `GET /api/session` to distinguish expired login from connectivity loss. Reconnect reads with capped backoff and jitter.
5. Emit named JSON events from [the existing types](../h_ui/core/models.py). Drop `chat_id`, backend `run_id`, raw errors and unused fields. `TurnStarted` begins thinking, `TurnAccepted` marks admission once, `TurnBusy` adds `scope`, `TurnRejected` ends a refused attempt, `TurnStopping` marks a request in progress. `TurnProgress` carries only phase, tool name, state and correlation ID. `TurnTextDelta` appends, `TurnTextReplace` replaces, and a new segment discards the prior draft. `TurnTerminal` settles a turn once. `StateChanged` refreshes the projected snapshot. Separately returned status checks update the same card. A local busy notice cannot displace an existing active turn.

### Backend decisions retained from core

| Condition | Result |
| --- | --- |
| Submit 202 with validated running handle | One receipt, follow `GET /runs/{id}/events?after=0`. Validate provider, ID, SSE ID and sequence. |
| Submit 409 `busy` or selector conflict | External busy or safe rejection, respectively. Refresh capabilities on selector conflicts. No receipt or retry. |
| Submit 400/401/403/413/422 | Reject safely, distinguish authentication, policy, sizes and validation. No receipt. |
| Submit 5xx including 503, timeout, lost or malformed success | Uncertain, no inferred handle, receipt, Check or automatic replay. The job might still commit. |
| Early EOF, gap, identity mismatch or expired replay (410) | `GET /runs/{id}`. If running, resume recoverable SSE after the last processed sequence. After 410 poll GET with backoff. Bound consecutive transport failures. |
| Missing job (404), post-admission 401/403 or exhausted recovery | Stop retrying. Uncertain with a known handle permits one manual check. Restart recovery uses saved handle only. |
| Stop before POST, during admission or after admission | Before dispatch cancel locally. During admission remember Stop and cancel once a handle arrives. On cancel 202 or 409 `finished`, read the result. A broken cancel response leaves the reader responsible. A completed commit wins. |
| Terminal event or recovered result | Use authoritative final text, mark cancelled partials stopped, discard failed drafts. On `storage_failed` warn and retain only an explicit final response. Count usage once. |

## 6. Screens and interaction

The Web UI is a zero-build, static HTML/CSS/vanilla-JS surface served as same-origin external files by the single stdlib gateway listener. It runs under a strict Content Security Policy (`default-src 'self'; script-src 'self'; style-src 'self'`, no inline scripts or styles, no external CDNs), uses **no browser storage** (`localStorage`, `sessionStorage`, or `IndexedDB`), keeps the CSRF token in JS memory only (sent as `X-H-UI-CSRF` on every protected mutation), and renders all untrusted text via DOM `textContent` — never `innerHTML` or raw HTML passthrough. It mirrors the single-agent, single-session scope and error/uncertain guarantees of `h_ui.surfaces.telegram`: **usage on the Web UI; session and host management on the CLI**.

### 6.1 Layout and header controls

- **Single focused workspace:** One full-height chat column with a compact sticky header, scrollable turn timeline, and bottom composer. There is **no session sidebar** and no New / Rename / Fork / Delete session controls.
- **Connection badge (future-ready boundary):** Populated from `GET /api/connections` (`{connections: [{id, kind, label}]}`; endpoints and credentials are never sent to the browser). In embedded mode (`len == 1`), the header shows a read-only badge (`<label> · <startup_session>`) with no switcher chrome. When the future standalone profile returns `len > 1`, the same slot upgrades to a connection switcher without restructuring the workspace. Below, let `C = /api/connections/{id}`.
- **Capability-driven header controls** (driven by `snapshot.effective_actions` from `GET C/snapshot` and `StateChanged`; hidden when unsupported; disabled while a turn is active, except Activity; each selector change sends `{value, dedup_key, revision}` with `X-H-UI-CSRF`, where `dedup_key` is 32 random lowercase hex chars from `crypto.getRandomValues`):
  - **CLI selector (`POST C/cli`):** Lists only `installed && available` providers with the active CLI marked. Unavailable providers appear read-only with their safe reason (`not installed`, `disabled`, `no account`, etc.). Switching CLI keeps `startup_session` and all history/recall overrides, clears CLI-specific `model` and `effort`, and appends an inline notice (*"Switched CLI to `<cli>` — session `<session>` kept; recalled text can reach this provider"*).
  - **Model control (`POST C/model`):** When `provider.model_fixed` is set, displays a read-only pill (`Model: <fixed>`) with no picker or input. When editable with a finite `model_allowed` list, renders a selector (`Service default` -> `null`, plus allowed models). When `model_allowed` is `null` (unrestricted), renders `Service default`, `model_preferences` suggestions, and a bounded text input for custom model names. Hidden when neither editable nor fixed.
  - **Effort selector (`POST C/effort`):** Hidden when `provider.efforts` is empty. Offers `Service default` (`null`), `CLI default` (`""` when advertised), and each advertised level.
  - **Memory & Recall control (`POST C/memory`):** Hidden when `history_limits.turns_max == 0`. Dropdown offering `Service default (<default> turns)` (`null`), `Off (0 — still saves)` (`0`), and capability-bounded presets (`1, 3, 5, 10, 20, 40, 64` capped at `turns_max`), paired with a quick **Recall** toggle (`0` vs `null` / service default; turning Recall back on restores service default rather than a prior number).
  - **Activity toggle (`POST C/activity`, `On` / `Off`):** Persisted locally via `SetActivity` and toggleable even during an active turn (controls local Activity card visibility without interrupting the run).
  - **Utility drawers & sign-out:** Compact header buttons for **Usage**, **Settings** (read-only), **History** (optional, read-only), **Help**, and **Sign out** (`DELETE /api/session`), with drawers opening as slide-overs/modals so the chat remains unobstructed.

### 6.2 Chat, streaming and formatted code blocks

The browser subscribes to `GET C/events?after=<cursor>` via `EventSource` (`Last-Event-ID` takes precedence; opaque `epoch:sequence` cursor) and consumes named semantic `UiEvent`s (`TurnStarted`, `TurnAccepted`, `TurnBusy`, `TurnRejected`, `TurnStopping`, `TurnProgress`, `TurnTextDelta`, `TurnTextReplace`, `TurnTerminal`, `StateChanged`) keyed by opaque local `turn_id` — never raw backend SSE frames, `chat_id`, or backend `run_id`s.

- **Prompt submission & receipt:** Submitting calls `POST C/send` with `{text, dedup_key, revision}` (`dedup_key` = 32 random lowercase hex chars held for that draft so double-clicks or key bounce never launch duplicate runs). `202 {turn_id}` confirms only the local attempt, not backend admission. On `TurnStarted`, an assistant card appears immediately with `"<provider> · thinking…"` and active **Stop**. On `TurnAccepted`, the user's prompt bubble receives a single subtle receipt indicator (`👀` / `Accepted`). Rejected, busy, or pre-dispatch-cancelled prompts never show the receipt.
- **Streaming & segment replacement:** `TurnTextDelta` appends to the active `segment_id`; `TurnTextReplace` replaces the buffer for that `segment_id` cleanly (never concatenating reconciled text). DOM updates coalesce via `requestAnimationFrame` to prevent jitter on rapid token bursts. Auto-scroll pins to the bottom while the user is at the bottom and pauses if the user scrolls up, showing a `"Jump to latest"` pill.
- **Formatted code blocks (safe text-only DOM builder):** A small vanilla-JS renderer parses a strict Markdown subset (fenced ` ```lang ` code blocks, inline `` `code` ``, bold/italic, lists, and blockquotes) into DOM nodes using `textContent` exclusively — zero raw HTML, zero `innerHTML`. Each fenced block renders in `<pre><code>` with a language badge and a one-click **Copy** button (gracefully omitted if clipboard access is unavailable). Unclosed fences in flight render cleanly as an open code block and re-render deterministically on `TurnTerminal`. Any linkified URLs allow only `http://` and `https://` with `target="_blank" rel="noopener noreferrer"`.

### 6.3 Rolling Activity with expandable steps

- Rendered as a collapsible `<details>` card at the top of the assistant turn (separate from the answer body) when `activity_enabled` is `On` and `TurnProgress` events arrive (or seeded from `turn`'s last 12 steps on `GET C/snapshot` reload).
- **Names and states only:** Each step displays only its tool/phase name and state (`✓ Input received`, `⏳ Read`, `✓ Bash`, `⏳ Writing reply…`), matching parallel tool calls by `call_id`. Tool arguments, shell commands, tool outputs, and `TurnProgress.outcome` are never shown.
- **Expandable disclosure:** Stays expanded during active tool execution (rolling 12-step window with an `"… +N earlier steps"` counter if a turn exceeds 12 steps) and collapses automatically on `TurnTerminal` into a compact summary header (`Activity (claude) · completed · 4 steps ▸`) that the user can expand or collapse on demand.
- When **Activity** is `Off`, no Activity card is created; the thinking state transitions directly into the streamed answer (the `👀` admission receipt still appears on `TurnAccepted`).

### 6.4 Stop and cancellation

- While a turn is active, the composer's primary button switches from **Send** to a danger-styled **Stop** button (also duplicated on the active assistant card for pointer convenience).
- Clicking **Stop** immediately transitions the control to disabled `"Stopping…"` (idempotent on double-clicks) and dispatches `POST C/stop {turn_id}` without blocking UI interaction.
- **Stop before the backend POST begins** ends locally as `cancelled` with `"⏹ Stopped."` and no `👀` receipt.
- If the POST is in flight, show Stopping until admission is known. A lost reply can still mean uncertainty. Only a confirmed cancellation preserves any partial streamed text followed by `"⏹ Stopped."`. If cancellation races completion (`409 finished`), the final completed answer is rendered instead.

### 6.5 Usage, read-only Settings and optional History

- **Usage drawer (`GET C/usage`):** Displays the **last run** (provider, optional model, duration, `history_turns_included` + `truncated` badge when set, raw numeric `counters` verbatim, and an explicit `(partial)` warning badge if `usage_is_incomplete` is true — never fabricated USD costs) and **session totals since web start** grouped by provider. Shows `"No usage recorded since this client started."` before any completed run.
- **Read-only Settings drawer:** Renders `snapshot` state without any write controls: `startup_session`, active CLI, current Model/Effort/Memory/Activity overrides, advertised `history_limits` (turns, budget bytes, age default/max), `capabilities.settings` host flags (`skip_permissions`, `mcp_injection`, `capture`, `idle_compaction`, `claude_tools`, `local_endpoint`, `startup_profile`, `management_groups`), and discovered read-only `profiles` and `accounts` when advertised. Footer notes: *"Read-only. Manage sessions, accounts, profiles, and host settings on the CLI."*
- **Optional History drawer (`GET C/history?limit=5&before=<opaque>`):** Read-only view of saved exchanges for `startup_session`. Each entry renders prompt, response (via the same safe code-block renderer), and timestamp. When `has_more` is `true`, a **`Load older`** button requests the next page with `next_cursor`. Empty/404 history shows `"No saved exchanges yet in <session>."`; an expired cursor shows a safe notice and offers a reload from page 1.

### 6.6 Error, busy, uncertain and lifecycle states

- **Own active turn busy (`TurnBusy` with `scope: "own"`):** Inline notice `"Still working. Use Stop before starting another run."` Keeps **Stop** active, adds no `👀` receipt, and retains the user's draft text in the composer.
- **External busy (`TurnBusy` with `scope: "external"`, backend `409 busy` when the Web UI has no active turn):** Distinct inline notice `"The agent is busy with a run started from another client. Wait for it to finish, or stop it in the client that started it."` Clears the thinking state and **Stop** button, adds no `👀` receipt, never auto-retries, and does not suggest stopping locally.
- **Uncertain with known turn (`TurnTerminal` `outcome="uncertain"`, `can_check_status=true`, or `turn_id` present in `GET C/snapshot` `checks`):** Displays `"Run outcome unknown. Check history or workspace before repeating the request."` with a **single-use `Check status` button** bound to that opaque `turn_id`. Clicking disables the button, calls `POST C/check {turn_id}`, and renders the returned `StatusCheckResult` (still running, recovered answer, cancelled, failed, or still uncertain) inline — never creating a second terminal turn.
- **Uncertain admission (`503` startup timeout or lost `POST` before `202`, `can_check_status=false`):** Displays the same `"Run outcome unknown…"` notice with **no `👀` receipt, no `Check status` button, no auto-retry, and no one-tap Retry button** — the user must re-send deliberately after checking history or workspace.
- **`storage_failed`:** Shows safe failure + `"Could not save this exchange."` persistence warning; displays `final_text` only when explicitly present on the terminal event, never inventing text or promoting unconfirmed draft text.
- **Rejections (`401` / `403` / `413` / validation `TurnRejected` or stale `revision`):** Safe fixed-text inline error banner (auth failure, capability disabled, prompt/body limit exceeded, invalid selector value, or stale state refreshed via `GET C/snapshot`); no `👀`, no token or raw backend details.
- **Startup & reload recovery (`GET C/snapshot` `turn` + `checks`):** On initial load or reload, rehydrates any active `turn` (bounded draft + last 12 activity steps + active **Stop**) and renders a top recovery banner for any pending checkable `turn_id` in `checks` with a single-use **`Check status`** button (or an `"outcome unknown before restart — check History or workspace"` notice when uncheckable).
- **Launch, reload, session expiry & offline states:**
  - *Launch via `/#launch=<token>` (HTTP `GET /`)* Immediately removes `#launch=<token>` from the address bar via `history.replaceState` **before** calling `POST /api/session {launch_token}`, shows `"Connecting…"`, stores the returned `{csrf}` in JS memory only (`HttpOnly` `h_ui_web` cookie managed by the browser), then fetches `GET /api/connections`, `GET C/snapshot`, and opens `EventSource`.
  - *Reload:* Calls `GET /api/session` -> `{csrf}` using the existing `h_ui_web` cookie, then rehydrates via `GET /api/connections` + `GET C/snapshot` + `EventSource`.
  - *Session expired (`401` from gateway or failed session validation):* Closes the `EventSource`, clears in-memory CSRF, disables mutating actions, keeps visible chat text readable/copyable, and shows a persistent banner: *"Session expired. Re-open the Web UI from `h-agent` for a fresh launch link."*
  - *SSE `reset` & offline reconnect:* On a named `reset` event, closes the `EventSource`, re-fetches `GET C/snapshot`, and reattaches `EventSource` with the fresh `cursor` (never replaying prompts). While disconnected/offline, shows a non-blocking `"Reconnecting…"` pill in the header and disables **Send** so prompts are never silently queued or replayed across a disconnect.

### 6.7 Keyboard, mobile and accessibility

- **Keyboard behavior:** On desktop (`pointer: fine`), `Enter` submits and `Shift+Enter` inserts a newline; on touch devices, `Enter` inserts a newline and the explicit **Send** button submits. `Esc` closes any open drawer/modal first, or invokes **Stop** when no drawer is open and a turn is active. Standard `Tab` / `Shift+Tab` navigation works across header controls, Activity `<details>`, code **Copy** buttons, and drawers, with focus trapped inside open modals and restored to the trigger on close.
- **Mobile & narrow viewports (`< 768px`):** Header controls collapse into a single compact row (`<CLI> · <session>`, a `Controls` sheet for CLI/Model/Effort/Memory/Activity, and an overflow button for Usage/Settings/History/Sign out), preserving vertical space for streaming output. Uses `100dvh` and `env(safe-area-inset-bottom)` so virtual keyboards never cover the composer or **Stop** button.
- **Accessibility & theming:** Semantic HTML landmarks (`<header>`, `<main>`, `<footer>`, `<details>`), `aria-live="polite"` on turn status and error banners (announcing state transitions rather than every streamed token), `aria-label` on icon-only controls, automatic light/dark palette via `prefers-color-scheme`, and animations disabled under `prefers-reduced-motion`.

## 7. Offline verification

Use a disposable HOME and state root, loopback only, a fake browser HTTP client with a cookie jar and SSE parser, and the installed single-serve [scripted vendor fixture](https://github.com/h-network/h-agent/blob/6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff/tests/ci/serve_contract_test.py) at `6507f4a` as the baseline. Verify the eventual integration pin separately. No real inference, Telegram, account login or host management jobs.

| Exercise | Required observations |
| --- | --- |
| Install and lifecycle | Isolated import and packaged assets work outside the checkout. Verify exact IPv4 and IPv6 binds, occupied port, malformed or missing variables, wildcard and remote rejection, no alternate socket, exit codes, clean signal shutdown with a held stream and a pending turn. |
| Auth and isolation | Race two exchanges, expire and replay a launch token, try fixation, missing cookies, invalid CSRF, foreign/null Origin, DNS rebinding Host, cross-port and forwarded headers. Verify logout and expiry cut off live streams. Inspect cookie attributes, CSP and logs with synthetic secret markers. |
| Gateway | Probe unsupported methods, encoded path escapes, unknown IDs, backend URLs, forbidden fields, disabled selectors, arbitrary management/session paths, invalid cursors, duplicate JSON and oversized/rate-limited requests. Assert zero unintended upstream calls. Saturate readers and verify Stop still works. |
| One session | Exercise all four scripted providers, selector omission vs empty effort, recall off with successful storage, CLI switching, shared CLI history, only startup-session reads, usage aggregation and no double count. Verify two tabs, stale revisions, double clicks, failed checkpoints and restart deduplication. |
| Stream and uncertainty | Inject loopback HTTP faults for the §5 matrix. Drop the send reply, hold admission during Stop, race cancel and completion, expire both kinds of cursor independently, restart mid-turn, feed a slow tab, evict a job and simulate storage failure. Assert one upstream submit, at most one receipt and one terminal outcome. |
| Browser rendering | Exercise the packaged UI offline in a local browser as well. Check focus, touch, scroll, screen-reader announcements, hostile HTML/links, split Unicode and code fences, 12-step rollover, parallel calls, partial cancellation, safe copy and sign-out. HTTP tests alone cannot verify DOM or CSP behavior. |

Run `python -m tools.run_tests` for regressions and report collected, passed and skipped counts separately from the opt-in contract run. This ticket changes documentation only.

## 8. Request to h-agent-dev

These are proposed host changes for implementation review. This document changes no launcher, installer, API or pin.

1. Add an explicit installer opt-in for h-ui with the Web module and packaged assets. Pin a reviewed **implementation** SHA after joint testing. Preserve existing Telegram and no-client paths.
2. Extend the client allowlist with `h-agent serve --client web --web-bind HOST:PORT SESSION`. Keep the existing backend `--port` separate. Start the API first and run the installed module as `python3 -I -m h_ui.surfaces.web` in the host's isolated environment. No arbitrary module argument or Telegram configuration required.
3. Pass the four variables in §1 and only necessary runtime environment. Generate a fresh launch secret independently of the bearer. Withhold both and all Web-specific inputs from vendor and tool subprocesses. Supply a stable private state root per deployment.
4. Agree a minimal readiness signal such as one fixed `READY` line on a private child stdout pipe. Only after readiness, place the fragment link in an owner-only temporary file, report only its path locally and remove it at expiry or exit. No token in process arguments, logs or terminal output. Restart with fresh secrets for a new launch.
5. Supervise startup failure and joint shutdown. Propagate sanitized failure and exit status, terminate the Web process before stopping its API, allow bounded cleanup and reap the child. Verify exact bind ownership, environment filtering, launch handoff and signal behavior in the host's installed offline tests.
