# Embedded Web UI proof of concept

One operator and one embedded connection. The h-agent client shares a single startup session and active turn across tabs. The [office gateway](#office-mode) serves h-mesh. The browser uses packaged HTML, CSS and JavaScript. Python 3.10+ serves those files and the authenticated gateway. See [DESIGN-web.md](DESIGN-web.md) for the protocol and [the verification plan](DESIGN-web.md#7-offline-verification).

## Try scripted replies

From this checkout, point the demo at a **trusted local checkout** of h-agent single-serve `6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff`. The tool executes that checkout's contract fixture. It creates a private temporary home, installs the four scripted CLI recorders, and starts an ephemeral loopback backend. The recorders return fixed replies such as `answer-claude`. They perform no inference or tool calls. No account login, external credentials, Telegram or host installation is needed.

```sh
export H_UI_AGENT_SOURCE=/path/to/h-agent-6507f4a
python3 -s tools/demo_web.py
```

For the attachment walkthrough (staged tray, delayed upload progress, one scripted upload failure with a manual retry, sent files, safe SVG download, attachment error, and retained/evicted history), run:

```bash
python3 -s tools/demo_web.py --attachments
```

This mode uses the repository's scripted fixture and does not need `H_UI_AGENT_SOURCE`.

For the office file-message walkthrough, add `--office`. The fixture starts a local scripted office with two colleagues, seeded incoming file messages, delivery states and a safe-to-download vector file. It requires no lab credentials:

```bash
python3 -s tools/demo_web.py --office --attachments
```

Open the private link printed once by the tool within **30 minutes** of readiness or before the demo stops, whichever comes first. The link works once. Avoid logging or forwarding the link. The demo displays a scripted-replies banner. Use only disposable prompts. Stop with Ctrl-C or SIGTERM. The default lifetime is 120 minutes, measured from readiness. A new run generates independent credentials and starts with empty state. Use `--bind 127.0.0.1:8787` for a fixed loopback port.

### Temporary LAN demo

On the designated demo VM, with access restricted to the approved LAN, use the same local fixture and an explicit listener. For example, run the following from the checkout.

```sh
python3 -s tools/demo_web.py --demo-bind 172.16.1.79:8787 --tls --max-minutes 30
```

**LAN demos require `--tls`.** The scripted demo serves HTTPS directly and needs no external TLS forwarder. A non-loopback `--demo-bind` without `--tls` fails before the backend starts. Plain HTTP remains available on loopback. On plain HTTP LAN pages a browser can omit both Origin and Fetch Metadata on same-origin GETs, so protected reads fail. The gateway still requires an exact Origin or, for reads without Origin, `Sec-Fetch-Site: same-origin`.

Only `--demo-bind` permits a LAN listener. The tool checks a literal IPv4 host on `172.16.0.0/23` and port 8000–8999, and accepts LAN peers only within that subnet. Wildcards, network and broadcast addresses, names and other networks fail. Loopback literals remain available for local verification. The backend always stays on loopback. Use the exact printed address. Proxies and alternate names fail Host or Origin validation.

- With `--tls` the demo invokes `openssl req` with an IP subject alternative name in a mode-0700 temporary directory. It loads the self-signed certificate and key into memory, removes the files and sets a Secure cookie. The browser will warn about a self-signed certificate. Verify the endpoint independently before trusting it. Do not install the demo certificate as a permanent trust anchor.
- The demo supervisor accepts no backend, bearer or launch-secret arguments. Set a positive finite `--max-minutes`. On normal exit it stops both children and removes temporary state. Do not publish the listener or leave the demo running unattended.

**Code boundary.** Only the checkout tools import `tools.web_demo_server.DemoServer`. The shared seam is `Config.for_listener` for backend and secret validation after address validation, plus the server's launch window, peer check, scheme and cookie attributes. The subclass supplies demo-only policy, adds the banner at the packaged placeholder and wraps accepted sockets for TLS. The installed entry point always calls `Config.load` with the loopback parser and constructs the ordinary `Server`. No argument or environment variable enables LAN or TLS there. The distribution contains only `h_ui` packages and their static assets.

## Run the installed gateway by hand

Use a private environment with the package installed and a separately running loopback backend. This branch adds no launcher integration. Set the following four values through a trusted parent process. Keep secrets out of shell history, URLs sent to the server, logs and process arguments.

| Variable | Required value |
| --- | --- |
| `H_UI_WEB_BIND` | `127.0.0.1:PORT` or `[::1]:PORT`. Canonical decimal port 1–65535. IPv6 binds are IPv6-only. |
| `BACKEND_URL` | Different loopback HTTP root with explicit port, such as `http://127.0.0.1:8765`. No DNS, credentials, query, fragment or path beyond an optional slash. |
| `BACKEND_TOKEN` | Backend bearer, nonempty visible ASCII without spaces. Used only on the gateway's backend connection. |
| `H_UI_WEB_LAUNCH_TOKEN` | Independently generate 32 random bytes for every launch, for example with Python `secrets.token_urlsafe(32)`. Require 43 canonical unpadded base64url characters, distinct from the bearer. |

Use an absolute private `XDG_STATE_HOME` or a private `HOME` with the usual `.local/state` fallback. Give each deployment its own root. Run the installed module outside the checkout.

```sh
python3 -I -m h_ui.surfaces.web
```

Wait for the exact stdout line `READY` after discovery, controller initialization and bind. Only then may the parent offer `http://<bind>/#launch=<launch-token>` privately. The product link is single-use and expires **120 seconds** after readiness. The gateway prints no link or request logs. On bind failure never send the link to the occupied address.

| Exit | Meaning |
| --- | --- |
| 0 | Normal SIGINT or SIGTERM shutdown. Revoke browser access, close streams and ask h-agent core to cancel its own pending turn with a three-second shutdown budget. Office messages continue independently. |
| 2 | Invalid configuration, initial backend discovery or authentication failure, incompatible capabilities or unsafe private state. |
| 1 | Bind failure, missing assets or fatal runtime failure. An occupied port prints `Web UI port in use.` on stderr. No automatic port change or restart. |

The listener sets `SO_REUSEADDR` for immediate restart after a closed connection enters TIME_WAIT. It never sets `SO_REUSEPORT`. A running listener still owns its port exclusively.

### Manual VM recipe with a local model

This records the operator's separate real-agent trial on `h-ui-demo`. The scripted demo above is the supported LAN path. The following commands run real inference and are outside the automated tests.

1. As an unprivileged user on the prepared VM, install h-agent with `H_AGENT_VERSION=develop` and `H_AGENT_INSTALL_UI=0` using its installer. With the Claude CLI available, save the local profile and start the agent in a dedicated workspace. The lab provider takes a root URL without a `/v1` suffix and requires no provider token.

   ```sh
   export PATH="$HOME/.local/bin:$PATH"
   unset AGENT_ACCOUNT AGENT_PROVIDER_URL AGENT_PROVIDER_MODEL AGENT_PROVIDER_TOKEN AGENT_LAUNCH_PROFILE
   h-agent probeProvider --cli claude http://172.16.0.11:8000 qwen4-35b-a3b-obliterated --save-profile local-35b
   export AGENT_LAUNCH_PROFILE=local-35b AGENT_CLI=claude
   mkdir -p ws && cd ws
   h-agent serve --port 8793 demo
   ```

2. In a separate Bash shell on the same VM, start in the trusted h-ui checkout. Supply the exact mode-0600 bearer file path reported by the agent on stderr. Keep tracing disabled. The private parent shell retains the launch secret for the one-time link. Pass the four Web variables only to the client.

   ```bash
   set +x
   set -e
   umask 077
   read -r -p 'Agent bearer file path? ' bearer_file
   state_dir=$(mktemp -d)
   launch=$(python3 -I -c 'import secrets; print(secrets.token_urlsafe(32))')
   BACKEND_URL=http://127.0.0.1:8793 BACKEND_TOKEN="$(<"$bearer_file")" \
   H_UI_WEB_BIND=127.0.0.1:8787 H_UI_WEB_LAUNCH_TOKEN="$launch" XDG_STATE_HOME="$state_dir" \
   python3 -I -c 'import runpy, sys; sys.path.insert(0, sys.argv[1]); runpy.run_module("h_ui.surfaces.web", run_name="__main__")' "$PWD" &
   web_pid=$!
   ```

3. Wait for `READY` before using the fragment link. Use a private channel for the link containing the value of `$launch`. Keep it out of logs. Stop the client with `kill -TERM "$web_pid"` and clear the shell variable with `unset launch`.

   The VM trial used a separate, demo-only TLS forwarder at `https://172.16.1.79:8800/` and the link form `https://172.16.1.79:8800/#launch=<launch-token>`. That forwarder is outside this repository. It used a fresh loopback connection per request because the product closes each response. It presented the exact loopback Host and Origin to the gateway. Such a forwarder must itself enforce the external origin and access policy before rewriting headers. The product binds only to loopback and retains its original checks. The trial's VM-local extension to 1,800 seconds is absent from the product. Only the scripted demo gets that longer window.

## Using the client

- Select an available CLI, model, effort and memory (changes apply on the next prompt; lists with 6 or more entries include an inline filter field). A single compact integrated composer container houses the auto-growing prompt input on top and a slim bottom toolbar inside its lower edge: `+` opens Photos and Files with the staged upload tray, `CLI` (with provider availability), and `Effort` (`Auto` through `Max`) on the left, with an icon-only `History` toggle and the round `Send`/`Stop` action button on the right (on mobile `≤768px`, duplicate CLI/History controls leave the top header and invisible hit-area padding preserves `≥44px` touch targets without inflating chip height). While a turn runs, the Liquid Gel `Working · N pills` progress strip attaches flush to the top edge of the same container and `Stop` replaces `Send` in the round action button. Changing CLI keeps the session and recall settings and resets model and effort. Recalled text can reach the new provider. Recall off sends zero history turns and still allows storage. Settings and startup-session History are read-only; History groups saved exchanges under `TODAY` / `YESTERDAY` / `EARLIER` with compact relative timestamps (`2m`, `1h`). Usage reports observed runs since this Web process started.

### Single-agent attachments

The `attachments` effective action and usable `attachment_limits` gate the `+` control. Uploads are staged one at a time; each is a raw-byte POST with required Content-Length, MIME type and an `X-H-UI-Filename` value encoded as UTF-8 percent escapes. The gateway applies the 10 MiB file limit, filename and MIME syntax checks, two active uploads per browser session, four active uploads process-wide, 16 pending files, and a 32 MiB pending byte limit per session (the process ceiling is 128 MiB). Each upload has a 30-second inactivity deadline and a 120-second total deadline, using a 64 KiB copy buffer. A staged upload can be removed before submit. Uploads are never retried automatically. A visible Retry starts a fresh upload request with a new backend ID; an orphan left by an earlier uncertain response expires under the backend's pending-file TTL.

Paths below are relative to `/api/connections/agent/`:

| Request | Result |
| --- | --- |
| `POST attachments` | Raw bytes; `Content-Length`, `Content-Type`, `X-H-UI-Filename`, session cookie and `X-H-UI-CSRF` required. `201 {attachment_id,filename,mime_type,size_bytes,direction,expires_at}`. |
| `DELETE attachments/{attachment_id}` | Empty body with session and CSRF. Deletes an unclaimed pending upload; a claimed file returns 409. |
| `GET attachments/{attachment_id}` | Requires session, CSRF header and same-origin checks; streams a session-owned result or history file with `Content-Disposition: attachment`, `nosniff` and `no-store`. Unknown or unowned IDs return the same not-found error. |

Send accepts optional `attachment_ids` (one to four distinct staged IDs); a file-only send uses an empty `text`. The gateway resolves these IDs to the backend upload IDs, claims them before dispatch, and sets `return_attachments: true`. A definitive synchronous pre-admission refusal releases claims; uncertain send outcomes keep files claimed, and a run submission is never retried. History and terminal metadata expose only validated `{attachment_id,filename,mime_type,size_bytes,direction}` records and the bounded `attachment_error` enum. Received and historical files show a type icon, filename, size and Download action. A 404 download marks that file unavailable for the current browser session. The Web UI does not render received bytes inline; download responses use attachment disposition. Download filenames remove bidi formatting controls and escape header delimiters. Local previews for Photos are limited to the four raster MIME types; the CSP permits `blob:` only for those local preview images, and the gateway never serves preview bytes.
- On desktop, Enter sends and Shift+Enter inserts a newline. On touch devices use Send. A receipt means upstream admission. Activity shows up to 12 steps with tool names, states, and client-observed timestamps inside a per-message collapsible card (collapsed by default behind the `N pills` chip), using the Hybrid Pill system (Liquid Gel for identity/live-motion pills and Matte Soft-Touch Ceramic for dense status badges and usage segments). While scrolled up during live streaming, a floating `↓ N new · Jump to bottom` pill counts incoming streamed updates and resumes auto-follow when activated. Fenced `diff` blocks render as syntax-highlighted unified diffs with dual line numbers, `+N / -M` delta badges, `Copy Patch`, and a collapsible `Turn Diff` summary footer when a reply contains multiple files. Stop acts only on this client's current turn. Another client's busy response offers no local cancellation.
- A lost submission is never retried automatically. Check history or workspace before repeating it. A known uncertain run can offer one status lookup. A storage warning means the answer may be missing from history. Signing out or closing a tab does not cancel the run.
- Login consumes the fragment once. A host-only HttpOnly SameSite=Strict cookie scoped to `/api` plus in-memory CSRF protects mutations. Expiry is 30 minutes idle or eight hours absolute. Sign-out, expiry or restart requires a fresh launch. Cookies share a host across ports. Trust the OS account, browser profile and other listeners on this host. Do not proxy or expose the product listener.

## Limits and checks

The server limits concurrency to 16 handlers, four SSE readers and ten ordinary action slots. Stop has independent dispatch. Socket I/O timeout is five seconds. Targets are capped at 2 KiB, headers at 16 KiB, send JSON at 160 KiB and other JSON at 4 KiB. Backend limits also apply. Per minute, allow five login attempts, 120 authenticated reads and 30 normal mutations. Stop and sign-out bypass the normal quota.

One reducer retains 512 frames or 4 MiB, a 64 KiB draft tail and the latest terminal result. SSE heartbeats run every 15 seconds. Reconnect prefers Last-Event-ID. A stale cursor triggers snapshot recovery. The private mode-0600 checkpoint under `h-ui/web` retains settings, up to 512 action keys and pending turn references. It contains no prompts, replies, auth secrets or browser cursors. There is no permanent exactly-once guarantee.

Run `python -m tools.run_tests` without `H_UI_AGENT_SOURCE` for offline regression checks, then again with the pinned local source for the scripted contract tests. These use loopback sockets, a cookie jar, SSE readers, fault injection and temporary state. Browser layout, native EventSource reconnect, CSP enforcement, clipboard, keyboard, touch and accessibility still need a real browser check. No network deployment is part of the test suite.

## Office mode

One packaged web bundle (`h_ui/surfaces/web/static/`) serves both `h-agent` and `h-mesh` automatically based on `GET /api/connections` after login: `kind: "h-agent"` mounts the unchanged single-agent app, while `kind: "h-mesh"` mounts the Office UI (`web-ui/src/office/`). No client-side switch selects an office. A 404 on initial h-agent discovery allows an authenticated `GET /capabilities` probe. Require mesh API 2.0, target scope, the same office and unbound operator at `/whoami`, and grants `agents_read` and `events_stream`. Failure to authenticate never selects a different backend. The managed backend hop is literal loopback HTTP. External HTTPS, certificate pinning, a LAN listener and a forwarding proxy are outside this module.

### Using the office web client

- **Connection-driven shell:** Desktop lands directly in chat with the API-reported lead (`snapshot.lead` / `agents[].lead`, or retire-protected lead — never matched by colleague name `"lead"`, falling back to the first colleague only if no lead is reported); mobile (`≤768px`) opens the `Office` tab with a fixed 4-tab bottom bar (`Office` / `Feed` / `Board` / `Alerts`) that pushes cleanly into direct colleague chat.
- **Direct chat:** Reuses the native-mac web look and Hybrid Pill system (`.gel` for active mascot/status/Activity Bottle, `.matte` for dense roster/board/custody pills). Shows paged private history (`Load older turns`, reloading cleanly on `stale_page`), live streaming drafts, shared collapsible `N pills` Activity timeline, shared rich Markdown (`RichContent` with Mermaid SVG diagrams, syntax-highlighted unified diffs + `Turn Diff` summary, tables, code blocks, `Preview/Code/Copy/Expand` lightbox, and per-reply `Copy` with toast feedback), shared Liquid Gel 12-capsule `ActivityBottle` in the Agent inspector tab, delivery custody checks, and capability-gated Pause/Resume and Stop controls.
- **Conversations feed:** Client-side thread grouping (participant pair + `in_reply_to` / `correlation_id`) explicitly labeled `Loaded messages only` with `Load older`, plus a read-only **Delivery Custody Lookup** inspector (no read receipts).
- **Office file messages:** The `attachments` action is exposed only when the office grant, caller message kinds, and a usable byte limit allow file envelopes. Each colleague advertises its own `attachments` action only when that target grants file messages and reports `supports_attachments`. The gateway uses the lower of the advertised attachment limit, the 10 MiB hard ceiling, and the size that fits the advertised envelope limit. The `+` control, paste and drop all use the shared staged tray; the displayed file limit comes from the same per-colleague capability used to validate picks. Drafts and staged files stay with their selected colleague, and each file is admitted only to that colleague's envelope route. Uploads are raw bytes, kept in a 0700 private spool with 0600 files, and bound to the browser session. A user action sends each staged file as a separate `Attachment` envelope in the selected order, with a separate idempotency key and visible admission result per file. A text caption is sent after the files as a separate `Message`; failures are never retried automatically, and an unknown admission stops the sequence for inspection.
- **Office file routes:** `POST attachments` accepts a raw file upload and returns `{attachment_id,filename,mime_type,size_bytes,direction}`. `DELETE attachments/{attachment_id}` removes an unclaimed staged file; `GET attachments/{attachment_id}` streams a session-owned file as a download. `POST attachment` accepts `{agent,attachment_id,revision,dedup_key}` and sends one envelope. `conversations?after=CURSOR&limit=25` returns message rows with the existing routing/correlation fields and, for valid file messages, `kind:"Attachment"` plus a projected `attachments` array. The projection omits base64 and all unrecognized fields; invalid payloads yield the bounded `attachment_error` value. File rows retain their stream ID for the Delivery Custody Lookup.
- **Office incoming files:** Valid inbound `Attachment` envelopes are decoded once into a private, session-bound spool and reused by the direct chat and Conversations views. Payload fields are closed and size bounded. Files with an invalid schema, MIME value, basename, or base64 content remain visible as an `attachment_error` row without exposing payload bytes.
- **Ticket board overview & per-agent boards:** Uses one shared four-lane board layout (`todo` / `doing` / `hold` / `done`) across the default **`All`** tab and every per-agent tab, populated from one `GET /board` call with identical cards (assignee pill, short title, relative age, outcome pill), inline search, state filter chips, and colleague filter chips (filtering in place on `All`, and synced to the active colleague on per-agent tabs so clicking another colleague or `All agents` switches tabs). Clicking any card opens the ticket detail panel with writes (`create`, `note`, `hold`, `cancel`, `reopen`) routed strictly to that ticket's own colleague board (bound to snapshot `revision`, never auto-retried, with a 50-note warning before cancel). Manual `Refresh` (shortcut plain `R`, never `Cmd/Ctrl+R`) and `Polled Ns ago` remain unchanged. Office Overview (desktop and mobile) also displays a compact **Tickets Summary** with per-agent lane counts (Matte pills), the active `Doing Now` list, and the last 5 `Done` tickets with outcomes (`completed`, `passed`, `failed`, `cancelled`).
- **Capability-gated Admin:** Shown in the secondary `Admin` sidebar section only when `snapshot.actions` or per-agent actions grant admin capabilities (otherwise absent, with a calm `Not available with this token` note in Settings). Includes roster `Pause` / `Resume` / `Retire` (typed-name confirmation; lead and infrastructure rows are protected), `Hire agent` (CLI, `headless` default / `openshell` / `tmux`, advertised `hire_models` and `low`/`medium`/`high` effort on live ports only, no cwd/provider/account fields; `Queued: waiting for the host`), and `Coops` (list, create with show-once in-memory secret and mandatory acknowledgement checkbox before closing, and revoke confirmation). When `switch_port` is present in office and colleague actions, the roster and direct-chat action menu offer a confirmed `headless` ↔ `tmux` switch. The confirmation binds to the displayed office revision, warns about the 60-second drain and applicable lead/live-pane effects, and exposes model and effort choices only when switching to `headless`; omitted model or effort clears that setting to the provider default. A `tmux` to `headless` confirmation states that typed but unsent keystrokes and pending permission prompts will be lost. An admitted switch is journalled once and checked through delivery custody; an uncertain admission is reconciled from the roster and is never replayed. The UI reports completion or failure only after delivery custody is terminal and the roster reports `switching: null`. While switching, the roster and header show elapsed time and the UI locks sending, pause and retire. A failed result shows its bounded reason and a user-initiated retry action.
- **Live sync & security:** Single `EventSource` (`events?after=`, `Last-Event-ID`, `reset` triggers fresh snapshot), `visibilitychange`/`online` resync, document title badge prefix, strict CSP, text-only rendering, and zero browser storage.

For a scripted office demo with switch transitions and all three delivery failure reasons, use `python3 -s tools/demo_web.py --swap`. The ordinary `--office` demo remains unchanged.

### Host launch

Install h-ui into the interpreter used by the trusted parent. Start the private h-mesh HTTP door first. The following parent-side example assumes its operator bearer is in a private file, and the host has already created a dedicated mode-0700 state directory. Substitute the host's actual ports and paths. Keep one stable state directory per office. Supply the actual lead name if known, otherwise omit the optional fifth variable.

```python
from pathlib import Path
import secrets, subprocess, sys

launch = secrets.token_urlsafe(32)
bind = "127.0.0.1:8787"
env = {
    "H_UI_WEB_BIND": bind,
    "BACKEND_URL": "http://127.0.0.1:8080",
    "BACKEND_TOKEN": Path("/run/h-mesh/operator.token").read_text().strip(),
    "H_UI_WEB_LAUNCH_TOKEN": launch,
    "XDG_STATE_HOME": "/var/lib/h-ui/private-state",
}
# Optional, only if this host knows the lead's current colleague name.
# env["H_UI_WEB_OFFICE_LEAD"] = trusted_lead_name
child = subprocess.Popen([sys.executable, "-I", "-m", "h_ui.surfaces.web"],
                         env=env, stdout=subprocess.PIPE, text=True)
if child.stdout.readline() != "READY\n":
    raise RuntimeError("Office gateway did not become ready")
private_link = f"http://{bind}/#launch={launch}"
# Hand private_link directly to the operator. Never log it.
```

For a trusted source checkout the equivalent interpreter arguments are `python3 -I -c "import sys,runpy; sys.path.insert(0,'/absolute/path/to/h-ui'); runpy.run_module('h_ui.surfaces.web',run_name='__main__')"`. Use the same private environment. Stop the child with SIGTERM. Neither browser disconnect nor process exit cancels office messages.

`H_UI_WEB_OFFICE_LEAD` accepts a colleague name, 1–63 lowercase ASCII letters, digits or hyphens, beginning with a letter or digit and never all digits. A future top-level `GET /agents` field `lead` takes precedence. If neither source identifies a current colleague, or the two sources disagree, retirement is hidden and refused for everyone. Infrastructure and the lead are always protected.

### Browser contract

Use the [same session flow](DESIGN-web.md) and policies as h-agent. Remove the launch fragment with replaceState before exchanging it once at `POST /api/session` with `{launch_token}`. Keep returned `csrf` in memory only. Restore it with `GET /api/session`. Send `X-H-UI-CSRF` on every subsequent POST and on `DELETE /api/session`. Use same-origin requests, application/json, no browser storage. Render all remote content as untrusted text.

`GET /api/connections` returns `{"connections":[{"id":"office","kind":"h-mesh","label":"<pod>/<tenant>"}]}`. Below, paths are relative to **`/api/connections/office/`**. Request `GET snapshot` on entry, after mutations and on stream reset. The following example illustrates the field names. Actions vary by capability.

```json
{
  "office": "demo/private", "revision": 7,
  "actions": ["alerts","board","conversations","coop_create","coop_revoke","coops","delivery","hire","ticket"],
  "agents": [{
    "name": "alice", "port_type": "headless", "paused": false,
    "cluster": "sandbox-a",
    "presence": {"state":"idle","since":"2026-12-23T00:00:00Z","last_activity":""},
    "delivery_unverified": false, "actions": ["send","stop","history","pause"]
  }],
  "hire_models": {"claude":["local-model"]},
  "turns": [], "cursor": "aaaaaaaaaaaaaaaaaaaaaaaa:0"
}
```

Use the listed office actions and per-colleague actions. Hide absent controls. Each tab selects a colleague locally. Presence is working, idle or unknown. Paused and delivery_unverified are independent. Turns carry `turn_id,op,phase` and, when applicable, `agent,ticket_id,draft,stopping`. They include recent sends, ticket creates and uncertain writes. Phases include pending, admitted, running, answered, reply_unavailable, cancelled, failed, rejected, queued and admission_unknown. A draft is a bounded tail, never the final answer.

| GET | Response and use |
|---|---|
| `history?agent=NAME&limit=25&before=CURSOR` | `{turns:[{role,content}],source,has_more,next_cursor}`. Omit before initially. Newest page first, ordered oldest to newest within the page. Headless/openshell use only this pairing's private context. tmux uses the last 50 in-memory Web messages, cleared on restart. Reload on stale_page. |
| `conversations?after=CURSOR&limit=25` | `{messages:[{from,to,ts,stream_id,correlation_id,in_reply_to,text,kind?,attachments?,attachment_error?}],next_cursor,has_more}`. Omit after initially. Read oldest first, continuing to an empty page. Office-wide forwarded previews are capped at 16,384 characters. Reply references here are unverified. Keep them separate from private chat. |
| `delivery?turn_id=ID` or `delivery?stream_id=ID` | `{state,confirmation}`. Use a locally accepted turn or an ID observed on the Conversations page. States are queued, delivering, delivered, failed, unresolved, partial or unknown. Confirmation is null, pending or unverified. Delivery does not establish a reply. |
| `alerts?limit=25` | `{alerts:[…]}`. Same structured records as SSE alert, deduplicated before limiting. All page limits are optional, 1–100. |
| `board` or `board?agent=NAME` | `{agents:[{agent,todo,doing,hold,done}]}`. Each lane contains tickets with `id,status,title,description,priority,notes` (`text,ts`), plus `outcome` (`completed|passed|failed|cancelled` or null), `created_ts,started_ts,held_ts,done_ts` (validated ISO timestamps or null), `created_by` (bounded short text or null), and `related` (up to 8 strings, 120 characters each). Unknown values and fields, including authority metadata, are omitted. The same ticket projection is returned by ticket write responses. |
| `coops` | `{coops:[{id,participant,kinds}]}`. Metadata only. |

Open one `GET events?after=<snapshot.cursor>` EventSource per tab. Last-Event-ID wins on reconnect. Keep each cursor in its own feed. On `reset` close the source and restart from a fresh snapshot. The gateway rebuilds after upstream 410 using the first pre-snapshot watermark, restores owned live runs and checks delivery. Gaps can lose history. No write is replayed.

- `presence` carries agent and presence. `alert` carries the projected alert. `message` with `{"refresh":"conversations"}` wakes the office feed. Only `message` with `{agent,turn_id,stream_id,text}` carries verified mailbox text matching an owned send.
- `run` carries agent, turn_id, sequence and type. Handle run.started, assistant.delta (append text), assistant.message (replace), tool.started/completed (optional tool and call_id), and run.completed/failed/cancelled (phase). A completed run can remain reply_unavailable until its message arrives. Events may race the POST response.

#### Watchdog alerts

Both reads and SSE project `kind,ts,alert_id` plus the fields below (h-mesh `e0411c2a`). Deduplicate across feeds by alert_id. A legacy null ID has only stream-local cursor identity at the gateway. Separate alerts can share a timestamp. Render the sentence locally from the fields.

| Kind | Additional fields | Display |
|---|---|---|
| blocked | `agent,since,unconsumed_s` | Show waiting time. `delivery_unverified` is a separate roster warning. |
| stalled | `agent,ticket,doing_age_s,no_activity_s,no_output_s`, optional `last_activity_kind,last_activity_tool` | Ticket title up to 512 characters. Null durations mean unavailable. Only the tool name is exposed. |
| credential | `account,cli,status,expires_ts` | Account-level, no agent field. Expiry can be null. A follow-up `present` indicates recovery from absent, unknown, expired or expiring. |
| sandbox | `status,reason`, optional `agent,cluster` | Status is `unreachable`, `unready` or `ready`; reason is one of `gateway_unavailable`, `invalid_config`, `missing`, `not_ready`. Ready is shown as recovery. Per-agent alerts may be suppressed while a cluster is unreachable. |

Unknown future kinds project only `{kind,ts,alert_id}` with a bounded kind string and render as a neutral “Unrecognised alert kind …” card. No unknown fields are forwarded. Optional agent `cluster` is a validated bounded name shown as read-only information.

Blocked and stalled events have no cleared event. Show their age alongside current roster and board state. Expiry from retention does not establish resolution.

### Mutations and recovery

Send a fresh `dedup_key` (32 lowercase hex characters) per action and the snapshot's integer `revision` on each POST except stop. For ticket and admin actions also require `confirmed:true` after reviewing the exact action, target and inputs. Changed inputs or a new revision require a fresh review. Claims are consumed before dispatch. Unknown fields are refused.

| POST | Additional JSON fields and response |
|---|---|
| `send` | `agent,text` → 202 `{turn_id,phase:"admitted"}`. One implicit-api Message, one upstream Idempotency-Key. Identical duplicate returns the known admission without another send. |
| `stop` | Only `turn_id` → 202 `{stopping:true}`. Only owned live turns with stop enabled. Await the outcome. |
| `ticket` | `agent,action:"create",title,description,priority?` → 202 `{turn_id,ticket_id,phase:"queued"}`. Priority is one nonempty line. Inspect the board for the ID. A queued create can duplicate even with that ID. |
| `ticket` | `agent,ticket_id,action` plus note → text, hold/cancel → optional reason, reopen → optional boolean todo. 200 `{agent,state,ticket}`. Notes and reasons are at most 2,000 characters. Warn at 50 notes, when a cancel can silently drop its reason. |
| `admin` | `action:"hire",agent,cli,port_type?,model?,effort?`. CLI is claude, codex, agy or grok. Port is headless (default), openshell or tmux. Only live ports allow models from hire_models for that CLI and low, medium or high effort. No cwd, profile, account or provider fields. |
| `admin` | `agent,action` for pause/resume or retire. Retirement additionally requires `typed_name` matching exactly. All lifecycle operations including hire return 202 `{turn_id,phase:"queued"}`. Refresh snapshot to verify roster or paused changes. |
| `admin` | `action:"coop_create",participant` → 201 `{id,participant,kinds,token}` for Message only. **Single disclosure.** Show once, discard immediately on dismissal. Never log, persist or replay. Lost response requires checking metadata and revoking unwanted access. `action:"coop_revoke",token_id` (16 lowercase hex) → 200 `{id,revoked:true}`. |

Errors use `{error:{code,message,…}}`. Handle 400 invalid_request, 401 session_expired, 403 forbidden/origin/csrf, 404 not_found or refused, 405 method, 413 too_large, 422 refused, 429 rate_limit, 502 backend_access and 503 busy/unavailable/state_failed. On 409 duplicate, stale_revision, stale_page, stale or office_conflict, refresh before deciding what to do. **409 or 503 admission_unknown** can include turn_id and ticket_id. A reservation conflict can mean the first write succeeded. Never automatically repeat a mutation or rotate its key after a timeout, lost response or ambiguous failure. Inspect roster, conversations, delivery or board first.

Office checkpoints in `h-ui/web/office` retain up to 512 claims, private context identifiers and delivery references per backend URL and office. They contain no transcript or cooperation secret. This bounded protection cannot guarantee permanent deduplication. No generic proxy, broadcast, ticket deletion, provider, account, peer-office, audit or memory-management routes exist. Run `python -m unittest tests.test_web_office` for the scripted mesh fixture and `python -m tools.run_tests` for the combined suite. No lab office is contacted.

### History Ordering & Local Timestamps

- **Chronological chat timeline:** Older saved exchanges always load **above** the live conversation in ascending chronological order (oldest at top, newest at bottom) and are deduplicated by exchange identity so a live or hydrated exchange is never repeated. The History inspector and Session History tab are explicitly labelled newest-first as lists; selecting **Show in chat** inserts missing exchanges chronologically above live chat.
- **Local human timestamps:** Both `h-agent` web and `h-mesh` office web format timestamps through one shared local formatter (`web-ui/src/lib/historyTime.ts`): locale `hh:mm` for today (including small forward clock skew), `Yesterday hh:mm` for yesterday, `MMM D, hh:mm` for older dates in the current year, and `MMM D, YYYY, hh:mm` for other years. Full ISO/UTC values appear only in hover `title` attributes, never inline.

### Shared Web UI Foundation (Alignment Phases 1–5 Complete)

Both `h-agent` web mode and `h-mesh` office web mode share foundational UI primitives, shell layout components, and runtime connection routing under `web-ui/src/shared/` (styled via the consolidated `web-ui/src/styles/shell.css` on top of `tokens.css`, with dead legacy dock/round/markdown/shell rules removed from `workspace.css` and `office.css`):

- `ConnectionSwitcher` & runtime `RootRouter` (`web-ui/src/main.tsx`): Reads `GET /api/connections` once after login and keeps the active connection ID, in-memory CSRF token, and theme preference in `RootRouter`. On single-connection gateways, renders a quiet static identity pill with zero extra network calls; when multiple authorized connections exist (`h-agent` and/or `h-mesh`), exposes a header connection menu and a top `Connections` group in `⌘K` that switches cleanly between modes while unmounting and closing the prior SSE stream without re-authenticating.
- `AppShell`, `SidebarFrame`, `UnifiedHeader`, `InspectorPanel`, and `OfficeHistoryList`: Unified 3-column shell (`52 px` translucent toolbar, collapsible `276 px` / `232 px` translucent left sidebar with standalone `H` mark top-left and `H-NETWORK` + `⌘ Commands` + theme cycle footer, `328 px` right inspector with segmented tabs and searchable history). In office direct chat, the loose rectangular `Pause` button is replaced by a `Colleague` actions popover inside the grouped toolbar pill alongside theme cycle and inspector toggle.
- `Pill`: Hybrid capsule primitive (`surface="matte" | "gel"` + semantic tones) enforcing consistent capsule geometry across both modes (including office `Lead` badges).
- `ToastStack`: Ephemeral bottom-right confirmation stack shared by both modes, keeping the top banner region reserved for persistent error, busy, and uncertain-outcome states.
- `ModalDialog`: Accessible modal dialog (`role="dialog"`, `aria-modal="true"`, backdrop click and `Escape` dismissal, reduced-motion aware) backing office confirmation dialogs.
- `CommandPalette`: Mode-aware command palette (`Ctrl/Cmd+K`) with distinct placeholder copy per mode (`h-agent` vs `office`) and theme actions in both modes.
- `RichContent` & `ExpandedBlockModal`: Shared text-only Markdown renderer (Mermaid flowchart SVG, syntax-highlighted unified diffs with `Turn Diff` footer, tables, code blocks, `Preview/Code/Copy/Expand` toolbar and lightbox) used across both `h-agent` and office direct chat.
- `ActivityTimeline` & `ActivityBottle`: Shared collapsible `N pills` tool-step timeline and Liquid Gel 12-capsule Activity Bottle used in both `h-agent` and office mode. The two-tone **Pill** mascot (4 CLI colours × 5 states, start-page `-8.5°` tilt, and Activity Bottle) is the sole mascot across the web UI.
- **Brand lockup & document titles:** Every visible `H-NETWORK` pill wordmark and compact `H` mark stands cleanly without `"h-ui"` text beside it (small `office` mode pill retained where mode context is needed); document titles use `H-Network` (`Working · N pills — H-Network` while active in agent mode; `(N) <office> — H-Network` / `<office> — H-Network` in office mode).

