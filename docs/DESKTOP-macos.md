# h-ui for macOS and iPhone

A native SwiftUI app for one remote h-agent. It talks to the agent's `/api/v1` directly over `URLSession` and draws replies with native views. There is no gateway process, no Python, no listener on the Mac and no web view. The Swift sources in `desktop/shared` carry the iPad and iPhone apps later; `desktop/macos` is the thin macOS shell.

Visual design uses system materials, system controls and SF type, with the pill mascot, the Activity Bottle and the recall meter drawn as SwiftUI shapes.

Status: unsigned development build. Signing, notarisation and the iPad and iPhone shells wait for the architect's confirmation.

![Main window](screenshots/macos-main.png)

## Layout

| Area | Native control |
| --- | --- |
| Window | `NavigationSplitView` with the system sidebar material, unified toolbar |
| Sidebar | Agent card with the pill mascot (left half the CLI colour, right half the live state), **Activity Bottle** (the 12 newest steps, falling / settled / failed), **Usage** (last run tokens, duration, 16-segment recall meter), **Session settings** (effort, memory recall, model, server) |
| Toolbar | Quick Controls popover (model, effort, memory, activity) and dictation. CLI, History and Stop live in the composer |
| Conversation | `ScrollView` with `LazyVStack`, follows the newest text unless scrolled up, text selection, system overlay scrollers |
| Cards | Code card with copy and light syntax colouring; table card with status dots; Mermaid flowcharts drawn natively with a Preview / Code switch and Quick Look; cards sit side by side when there is room |
| Composer | One integrated card (see Composer below) |
| History | Trailing `.inspector` with search over the loaded pages, newest first, *Load older…* |
| Connect | Native sheet: server URL, token (Keychain), notifications switch |
| Menus | `File`, `Edit`, `View`, **Agent** (Send ⌘↩, Stop ⌘., CLI ⌘1–⌘9, memory recall, activity bottle, history ⇧⌘H, check status ⌘R, connect ⇧⌘K, disconnect ⌥⌘D), `Window`, `Help` |
| Menu bar | `MenuBarExtra` pill (idle, working with a count, error) and a status popover |
| Notifications | `UserNotifications` banners with Reply and Open actions; Dock badge for running or needs-attention |

Mermaid previews cover `graph` / `flowchart` diagrams. Other diagram types stay as code. Nothing runs script and nothing is loaded from the network to draw them.

## Architecture

```
SwiftUI views ── AppModel ── Controller (actor) ── AgentBackend ──HTTPS──▶ h-agent /api/v1
 (shared UI)      │   │           │                (HAgentBackend)
                  │   └ ChatStore  └ StateStore (private checkpoint)
                  └ Keychain profile
```

- **`AgentBackend`** is the seam to the agent. `HAgentBackend` speaks the h-agent single-serve `/api/v1` (capabilities, runs, run events over SSE, lookup, cancel, history), ported from `h_ui/core/adapter.py`. `HMeshBackend` is a stub slot for the h-mesh office API (REST v2); it says "not supported" and encodes no guess about that contract.
- **Certificate pin.** An agent with a self-signed certificate is connected by pinning the SHA-256 of its leaf certificate in the Connect sheet (stored in the Keychain with the address and token). A pinned connection accepts that certificate and nothing else; a mismatch is a hard failure (*Certificate does not match the pin*), never a prompt. Without a pin the system trust decides, so a self-signed agent shows *Certificate not trusted*.
- **`Controller`** ports `h_ui.core.Controller`: one turn slot, durable duplicate keys, revision checks, cancel, usage, uncertain outcomes and recovery. It is a Swift actor where the Python uses a lock: every state change is one synchronous step and network waits happen outside it. The same fixed texts and error codes are kept.
- **Transcript.** The model lives at app level, not in the window: closing and reopening the window (or a Dock click) keeps the transcript and a running turn. On connect the latest four saved exchanges are loaded from the agent's history (newest at the bottom); older ones load five at a time when scrolling up, or from the History inspector. A relaunch therefore shows the last exchanges, not an empty chat.
- **`ChatStore`** reduces controller events into what the conversation shows: one active turn, activity capped at 12 steps, the draft is the current text segment, the terminal text is authoritative.
- **`StateStore`** keeps the same private checkpoint as the Python client: selection, tuning, revision, the last 512 duplicate keys and a pending turn reference. No prompts, replies or credentials. One file per server and session, mode 0600 in a 0700 folder under `~/Library/Application Support/H-UI/state`.
- **`Feed`** (the browser event reducer, kept from the web gateway port) is not used by the native views.

Modules (one-way dependencies, Core ← Kit ← Agent): **Core** is the engine without any UI framework; **Kit** (`UI/Kit`) is the reusable SwiftUI kit (theme, pill mascot, markdown and cards, Mermaid, syntax colours, platform seams, preferences); **Agent** (`UI/Agent`) is the single-agent scene (app model, sidebar, conversation, history, iPhone shell). A future office scene sits beside Agent and reuses Kit; `tests/test_desktop_sources.py` fails if Kit reaches into the agent scene. `AgentBackend` is the seam an `HMeshBackend` implements; its `Discovery` and event shapes are h-agent's today and will be generalised with that contract, not before.

Source layout: `desktop/shared/Sources/Core` (JSON, models, backend, controller, stores; no UI framework), `desktop/shared/Sources/UI` (SwiftUI views and models; platform calls only in `Platform.swift`), `desktop/macos/Sources` (app, commands, menu-bar pill, development snapshot hook).

## h-mesh offices (work in progress)

The same app connects to an h-mesh office. On connect the app asks `GET /capabilities`: `backend: "mesh"` means an office, anything else is treated as a single h-agent, so the Connect sheet and the Keychain entry are the same for both (token form; h-mesh pairing is not available yet). An office always has at least one colleague, so the app opens on a **direct chat with the lead** (the colleague the office flags as lead, top-level `lead` or `agent_details[].lead`, shown with a LEAD badge in the roster; the first colleague only when none is flagged; the name is never used; the last colleague you opened is remembered), using today's conversation view unchanged.

How a colleague maps onto the conversation: a prompt is a `Message` envelope (`Idempotency-Key`, one key per user action, never retried automatically); the run is followed on `/agents/{name}/runs/stream?stream_id=…` (deltas, steps, usage); the final text is read from the `api` participant's mailbox, matched by `in_reply_to`, because terminal run events never carry it; Stop is `POST …/runs/{stream_id}/cancel`; history is rebuilt from the office feed (prompts) and the mailbox (replies). Model, effort and memory are the office's settings for that colleague and are shown, not changed. The pinned certificate is checked on every connection, including the streams. 

Office views beside the chat (Mac/iPad sidebar section "Office", iPhone tabs Chat, Feed, Alerts, Board):

- **Roster.** `GET /agents` for the snapshot, then `/events/stream` from its `events_cursor`; presence frames update the pills live (working, idle, unknown, paused). Any gap (dropped stream, 410) re-reads the snapshot and reconnects. Tapping a colleague opens a direct chat; one session is kept across colleague switches.
- **Board.** Read-only `GET /board`, all agents or one, in the lanes Doing, Todo, Hold and Done, with a ticket sheet. The server has no board events, so it is polled every 20 s only while it is on screen and the app is in the foreground, and says when it last looked ("Polled Ns ago").
- **Conversations.** The office has no thread list, so the app groups `GET /messages` and the `message` frames of the same event stream by the pair of participants, newest first, and searches their text and names. Messages are deduplicated by `(stream_id, destination)` because a broadcast is one copy per recipient. The read is bounded: `/messages` only pages forward (`after`, oldest first) and the office retains about the newest 1000, so a read is one 1000-message page (at most three requests), after a gap it continues from the last cursor, and the app holds at most 1000. The view uses the newest 200 and says **Loaded messages only (last N)** with a **Load older** action that reveals 200 more of what is already held. The operator's own participant (`api`) reads as "You". For messages you sent, a custody chip comes from `GET /deliveries/{stream_id}` (queued, delivering, delivered, failed, unresolved, partial, unknown); *delivered* means delivered, not read or answered, and a chip that is not yet delivered or failed is asked again. Nothing here sends anything.

- **Alerts.** Read-only. `GET /alerts` is read on every (re)connect and the `alert` frames of the event stream are added, deduplicated by `alert_id` (a legacy alert without one by stream and cursor; a duplicate across streams is tolerated). Records have no severity and no text, so the sentence is built here from the structured fields: *blocked* (agent, `unconsumed_s`: "message waiting 5 min"), *stalled* (agent, ticket, `no_activity_s` or `doing_age_s`, last tool: "ticket X has had no activity for 15 min (last tool: Bash)") and *credential* (account level, no agent: "Credential claude/default expiring at 01:00"; a later `present` record is the recovery). The office never clears blocked or stalled alerts, so each shows its age and the agent's current state from the roster. The sidebar row and the iPhone tab carry a badge for alerts that arrived after the app connected; opening the view clears it (in memory only). Delivery state is shown as the chips on sent messages in Conversations.

## Composer

One composer on the Mac, iPad and iPhone, the same as the other clients. A single rounded card (20 pt radius, 18 pt on the phone) holds the text and, inside its bottom edge, a slim toolbar:

- **Text** grows upward from one line to about seven (15 pt type on the phone). No hint line.
- **Left:** `+` (greyed, attachments are not available yet), then for one h-agent the CLI and Effort menus, and in an office the colleague's port type (locked, the office sets it) and **Tickets (N)**, which opens the board on that colleague.
- **Right:** an icon-only History button and a round **Send** (36 pt, 32 pt on the phone) that becomes a red round **Stop** while a run is going.
- **Working:** a Liquid Gel strip sits flush on top of the same card with the running step and "N pills".
- **Geometry:** idle height 92 pt on the Mac and iPad, 78 pt on the phone; chips are 28 pt matte capsules with a hit area of at least 44 pt that does not add height. The card and the transcript share one 840 pt measure with a 24 pt inset (14 pt on the phone), so their edges line up with the sidebar or history open or closed.
- **Keys:** Return sends and Shift+Return adds a line on the Mac and iPad; on the phone Return adds a line and the button sends. ⌘. stops and ⌥Space dictates through the menus.
- Colours, radii and the type scale come from one token set in `UI/Kit/ComposerStyle.swift`. Office roster rows are at least 44 pt tall with a 10 pt selected tint, and the lead badge is the office's own flag.

![](screenshots/macos-composer-idle.png) ![](screenshots/macos-composer-working.png)

![](screenshots/iphone-composer-idle-dark.png) ![](screenshots/iphone-composer-working-light.png) ![](screenshots/ipad-office-composer-dark.png)

## Pairing (v1)

The Connect sheet has two methods: **Pair with code** (default) and **Use a token** (the manual connection, unchanged). Pairing follows h-agent's frozen v1 contract (`docs/pairing.md` in h-agent): the host shows a QR with `{"v":1,"url","cert_sha256","code"}`; the app trades the 10-character code for its own device token with `POST /api/v1/pair`.

- **Input.** iPhone and iPad: **Scan QR code** (VisionKit; hidden where there is no camera, e.g. the simulator). Everywhere, including the Mac: paste the QR JSON, or enter address, certificate fingerprint and code by hand. The camera text says what it is for; nothing is recorded.
- **Checks.** Integer version 1 and all four fields, duplicate keys and other versions refused, unknown keys ignored. The address must be an `https://` origin (name or IPv4, optional port; no userinfo, path, query or fragment). Codes are case-insensitive, with or without the middle hyphen. The device name is the system name reduced to printable ASCII, 1 to 64 characters.
- **Pin first.** The certificate's SHA-256 is compared with the QR's pin during the TLS handshake, **before any request byte (and so the code) is sent**. A mismatch is a hard failure; redirects are refused. Every later connection, including the event stream, checks the same pin again.
- **One attempt.** The POST is never retried. The token is stored once in the Keychain with the origin, pin and device id, and is never shown or logged; codes are never logged.
- **Errors** map to fixed texts: `invalid_code` (401), `code_spent` (410), `pairing_throttled` (429), `pairing_unavailable` (503), `invalid_request` (400), a pin mismatch, an unreachable host.
- **Test.** `desktop/macos/Tests/pairing.sh` runs the client against h-agent's disposable HTTPS fixture (`Tests/fixtures/pair_mock.py`) for the scenarios ok, expired, used and throttled, including a wrong pin (code stays valid), a wrong code, reuse and the token over the pinned connection.

## Pairing with an h-mesh office

The same QR and the same `POST /api/v1/pair` (the pair path is `/api/v1/pair` on an office too, with the same pin-first rules) give a **device token**. After pairing the app reads `GET /capabilities` as before: `backend: "mesh"` with `api_version` 2.x is an office, so it opens office mode on the un-prefixed routes with the device token.

- **Least privilege.** A device has `caller.role: "device"` and only the `office_grants` the host gives it (no `agents_admin`, `providers`, `broadcast`, `offices`, `coops`, `memory`; no `accounts` key). The app hides what the grants do not allow: Conversations needs `messages_feed`, Alerts `alerts`, Ticket Board `board_read`, and the feed does not even request what is not granted. It has no admin screen at all, so nothing admin is offered. If an answer has no grants at all, nothing is hidden on its account.
- **Identity.** For a device the connection group shows **Paired as** (`device_name` from `GET /whoami`, else the name saved at pairing) and **Access: Device · limited**.
- **Revocation.** Revoking a device closes only its own streams (`event: error`, "token revoked"). The app then reconnects, gets `401`, and shows **This device was revoked** with a **Connect…** action (a new pairing code) and Disconnect. A typed-in token that is refused still reads "Token refused", because only a paired device can be revoked.
- **Test.** `Tests/pairing.sh` pairs against the disposable fixture with `--backend mesh` (a device-shaped `/capabilities`, `/whoami`, `/agents`, and a fixture-only revoke), then checks the office probe, the device identity, the missing admin grants and the `401` after revoking. The fixture reproduces the documented shape; it is not h-mesh's own mock, whose Python imports need the h-mesh tree.

## Changing and removing the connection

The status sheet (iPhone), the iPad/Mac sidebar and the menus all reach the same two actions: **Pair new device / Edit connection…** opens the Connect sheet (Pair with code and Use a token, pre-filled with the last address and fingerprint), and **Disconnect** (after a confirmation) forgets the address, pin, token and paired device name in the Keychain and returns to the Connect sheet. The connection group also shows the server, the pinned fingerprint in short form and, when paired, *Paired as <device name>*. iPhone: the `…` menu in the navigation bar; iPad and Mac: *Connect…* in the sidebar footer and the Agent menu. A new connection replaces the current one only after it works: pairing keeps the old connection until the token is saved, and a typed token must first read the agent's capabilities. The app cannot revoke itself: the confirmation says that the host still lists the device until `h-agent pair --revoke`.

## Pills: gel and matte

`HUIPill` (`UI/Kit/Pill.swift`) is the one pill component, with two materials (gel and matte) and shared hue tokens (CLI: claude, codex, agy, grok; state: idle, working, done, stalled, failed). **Gel** is glossy (four-stop gradient, seam, specular gloss, bounce light, rim, a coloured halo and a contact shadow) and is used for identity and live motion: the mascot, the Activity Bottle steps and the menu-bar pill. **Matte** is flat satin with an embossed seam and no blur or filter, for dense lists; the recall meter uses its look. Below 34 pt a gel pill drops the glint, the halo and the face. The mascot's face follows the state (smile, squint when done, cross eyes when failed, dashes and a `?` badge when the outcome is uncertain).

## Security properties

- The app loads no web content. Reply text is rendered by native views; links go to the default browser or mail client only for `http`, `https` and `mailto`.
- The backend bearer is read from the Keychain, held by `HAgentBackend` and written only into the `Authorization` header of its own requests. It is never in a URL, a log or a view. Redirects from the agent are refused so the bearer cannot follow one to another host. TLS failures are never bypassed.
- The server address must be `https://`. Plain `http://` is accepted only for `127.0.0.1` and `localhost`, to try a local agent. No user info, path or query.
- A lost submission is never retried: a dropped connection or 5xx becomes an *uncertain* turn with the fixed "Run outcome unknown" text. A 409 busy from the agent is shown as busy. Status lookups happen only when the operator asks.
- Notifications are local only (no push). They carry the state, the pill count and a short plain-text preview of the reply (`Done · 4 pills — All CSP gates pass…`), built in one place (`NotificationText`). The preview can be switched off in the Connect sheet, and iOS also applies the system's *Show Previews* setting on the lock screen. A run the operator stopped is silent, and an *uncertain* run never quotes text.
- The only preference stored outside the Keychain is the notifications switch (`UserDefaults`); the window frame is kept by AppKit.

## States

Fixed text only, never raw server text:

| State | When | Actions |
| --- | --- | --- |
| Connect to an h-agent | No saved connection | Connect… |
| Connecting | Discovering capabilities | none |
| Server unreachable | Refused, DNS, timeout, network down | Retry, Edit Connection…, Disconnect |
| Certificate not trusted | TLS error. Never bypassed | Retry, Edit Connection…, Disconnect |
| Token refused | 401 or 403 | Edit Connection…, Disconnect |
| Not a compatible h-agent | Capabilities missing or misshapen | Retry, Edit Connection…, Disconnect |

Busy, uncertain, stopping, rejected and storage-failed runs show inside the conversation: a busy notice, an *Unknown* badge with **Check status**, a *Stopping…* state and so on.

## Connection settings

On first run the Connect sheet asks for the server address and the access token. Both go into the login Keychain (service `nl.h-network.h-ui`, accessible when unlocked, this device only). `Agent ▸ Connect to Server…` edits them; `Agent ▸ Disconnect Session` deletes both items after confirmation.

For development, `H_UI_AGENT_URL` and `H_UI_AGENT_TOKEN` in the environment replace the Keychain and are never written back. The pairing protocol for a standalone profile is not designed yet; it will replace the token field behind `ProfileStore` and `HAgentBackend.init`.

## Build and run

On the Mac, with Xcode installed:

```sh
desktop/macos/build.sh            # builds desktop/macos/build/H-UI.app
desktop/macos/build.sh --test     # compiles and runs the Swift self-test
open desktop/macos/build/H-UI.app
```

`build.sh` calls `swiftc` directly (no Xcode project), targets macOS 15 on the building Mac's architecture, renders the Dock icon (the pill mascot on the H-Network navy), applies an **ad-hoc** code signature, which arm64 requires to run. It uses no signing identity and does no notarisation. A rebuild changes the code hash, so macOS may ask once more for Keychain access.

### Trying it without an agent

`desktop/macos/Tests/mock_agent.py` is a scripted stand-in for h-agent's `/api/v1` (not shipped; no inference):

```sh
python3 -I desktop/macos/Tests/mock_agent.py --port 8765 --token "$(openssl rand -hex 16)"
H_UI_AGENT_URL=http://127.0.0.1:8765 H_UI_AGENT_TOKEN=… open -a desktop/macos/build/H-UI.app
```

Prompts: `rich` answers with markdown (list, code, table), `slow` runs until stopped, `fail` fails, anything else answers `echo: <prompt>`.

### Screenshots

Over SSH `screencapture` is refused (no screen-recording permission). `SNAPSHOTS=1 desktop/macos/build.sh` builds a development variant that reads commands from `$H_UI_SNAPSHOT_DIR/cmd` (`send TEXT`, `history on|off`, `host on|off`, `connect`, `stop`, `reconnect`, `shot NAME`, `wait N`) and writes PNGs of its own windows. The hook is compiled out of normal builds.

### Tests

- `desktop/macos/build.sh --test` runs `Tests/selftest.swift` on the shared sources with a scripted backend: JSON, address rules, the controller through the reducer (send, duplicate, stale revision, usage, history, settings, an uncertain submit that is never retried) and the Markdown block parser.
- `python -m tools.run_tests` includes `tests/test_desktop_sources.py`, which checks without a Mac that no web view or listener exists, secrets stay in the Keychain and the bearer in `Backend.swift`, `Core` imports no UI framework, platform calls stay in `Platform.swift`, notifications never carry reply text, and the bundle metadata is well formed.

## Limits

- Needs macOS 15 or later.
- Run state lives in the agent. The checkpoint only remembers selections and a pending turn reference, so a run started on the Mac and still going when the app quits shows as *uncertain* on the next start, with **Check status**.
- Quitting asks the controller to cancel a run this app started, with the three second budget the Python gateway used. Closing the window does not quit: the menu-bar pill keeps the app (and a running turn) alive.
- Dictation uses the system's. `⌥Space` is the default shortcut and may collide with another app's.
- The data model is single-connection today. Multiple connections (one controller and one chat store each, aggregated for the pill and notifications) are planned.
- Not yet done: signing, notarisation, the iPad and iPhone shells.

## iPhone

The iPhone app is the same shared views in a different shell (`desktop/ios`): a `NavigationStack` with the conversation, a translucent navigation bar (sidebar button, pill and title with session, CLI and state, history), and sheets for **status and controls** (the sidebar's content: agent card, Activity Bottle, usage and recall, session controls) and **History** (search, newest first, *Load older exchanges…*). The Connect sheet is the same view as on the Mac. Regular-width devices (iPad) get the split view with the status sidebar, and History opens as a trailing inspector (`docs/screenshots/ipad-chat-light.png`, `ipad-chat-dark.png`, `ipad-history-dark.png`; run them with `SNAPSHOTS=1 desktop/ios/build.sh` on an iPad simulator). Deployment target is iOS 18.

| Chat | Status and controls | History | Connect |
| --- | --- | --- | --- |
| ![](screenshots/iphone-chat-dark.png) | ![](screenshots/iphone-status-light.png) | ![](screenshots/iphone-history-dark.png) | ![](screenshots/iphone-connect-light.png) |

Light and dark variants of each are in `docs/screenshots/iphone-*-light.png` and `-dark.png`.

### Build and run in the Simulator

No Xcode project: `desktop/ios/build.sh` calls `swiftc` against the iPhone Simulator SDK and writes `desktop/ios/build/iphonesimulator/H-UI.app`.

```sh
desktop/ios/build.sh
xcrun simctl boot "iPhone 17 Pro"
xcrun simctl install booted desktop/ios/build/iphonesimulator/H-UI.app
SIMCTL_CHILD_H_UI_AGENT_URL=http://127.0.0.1:8765 SIMCTL_CHILD_H_UI_AGENT_TOKEN=… \
  xcrun simctl launch booted nl.h-network.h-ui
xcrun simctl ui booted appearance dark      # or light
xcrun simctl io booted screenshot chat.png
```

The simulator shares the Mac's loopback, so the mock agent works unchanged. A simulator runtime must be installed (`xcodebuild -downloadPlatform iOS`, then `xcrun simctl runtime add` on the exported bundle; both need an administrator once). `SNAPSHOTS=1 desktop/ios/build.sh` adds a development driver that reads `$H_UI_SNAPSHOT_DIR/cmd` (`send TEXT`, `status on|off`, `history on|off`, `connect on|off`, `host on|off`, `stop`, `state`, `wait N`) so sheets can be opened for screenshots; it is compiled out of normal builds and it skips the notification permission prompt.

Backgrounding keeps the app-level model alive; a relaunch hydrates the last four exchanges from the agent, like on the Mac. A run in flight when iOS suspends the app is followed again with a status lookup on return, and shows as uncertain with **Check status** only if the agent cannot say.

### Real device (free Apple ID)

A free Apple ID is enough to run the app on your own phone: no push, TestFlight or other paid entitlements are used. The provisioning profile is valid for **7 days**; after that the app stops opening until it is installed again with the same steps. A free account can have 3 apps with development profiles per device and 10 new App IDs per week.

1. **Phone.** Cable to the Mac. Unlock it, tap **Trust** on *Trust This Computer?* and enter the passcode. Turn on **Settings ▸ Privacy & Security ▸ Developer Mode** (it appears after the Mac has talked to the phone once; the phone restarts and asks to confirm). Keep the screen on until the install has finished. `xcrun devicectl list devices` must show the phone as *available (paired)*; *unavailable* means it is locked, asleep or not trusted.
2. **Mac.** Xcode signed in with the Apple ID (Settings ▸ Accounts). The team id is in `defaults read com.apple.dt.Xcode IDEProvisioningTeamByIdentifier` (`teamID`, a *Personal Team*).
3. **Project.** `DEVELOPMENT_TEAM=<team id> desktop/ios/make-xcodeproj.sh` writes `desktop/ios/build/xcode/H-UI.xcodeproj` (not committed) with automatic signing and the bundle id `nl.h-network.h-ui.dev` (override with `BUNDLE_ID`; it must be unique to the Apple ID). The swiftc builds stay the way to build for the simulator and the Mac.
4. **Build and install.** Signing needs the Mac's logged-in desktop session (a plain SSH shell gets *User interaction is not allowed*), so run the build from Terminal on the Mac, or start a `.command` file with `open -a Terminal`:

   ```sh
   xcodebuild -project desktop/ios/build/xcode/H-UI.xcodeproj -scheme H-UI -configuration Debug \
     -destination "id=<device udid>" -derivedDataPath desktop/ios/build/xcode/dd -allowProvisioningUpdates build
   xcrun devicectl device install app --device <device udid> desktop/ios/build/xcode/dd/Build/Products/Debug-iphoneos/H-UI.app
   xcrun devicectl device process launch --device <device udid> nl.h-network.h-ui.dev
   ```

5. **Trust the developer.** The first launch says *Untrusted Developer*: **Settings ▸ General ▸ VPN & Device Management ▸ (your Apple ID) ▸ Trust**.
6. **Connect.** Enter the agent's `https://` address, the token and, for a self-signed agent, the certificate's SHA-256 in the Connect sheet. For a set-up without typing the token, copy a `h-ui-pairing.json` (`{"url": …, "token": …, "pin": …}`) into the app's Documents folder with `xcrun devicectl device copy to --device <udid> --domain-type appDataContainer --domain-identifier nl.h-network.h-ui.dev --source h-ui-pairing.json --destination Documents/h-ui-pairing.json`; the app moves it into the Keychain and deletes it on the next launch.

## Real-agent test (h-agent single-serve over TLS, local model)

Run against a lab agent (`https://…:8765`, session `mac`, `claude` CLI, local inference) with its certificate pinned. Credentials came from a `0600` token file through `H_UI_AGENT_TOKEN_FILE` (a development override that keeps the token out of argument lists); nothing was written to logs or files in the repository.

| Case | Result |
| --- | --- |
| Connect with the pin | Capabilities parsed (6 effort levels, 64-turn memory), history hydrated |
| Chat, usage, duration | Streams; usage tiles and the recall meter fill from the real counters ![](screenshots/real-macos-streaming.png) |
| Rich answer from the real model | Heading, bullets, code, table and a Mermaid flowchart with a loop-back edge render natively ![](screenshots/real-macos-rich-answer.png) |
| Stop | Draft kept, *Stopped.* shown, agent idle again ![](screenshots/real-macos-stopped.png) |
| History | Newest first, with the agent's fractional-second timestamps ![](screenshots/real-macos-history.png) |
| Busy (409) | A run started from another client: *Not sent: the agent is busy.* plus a notice, no stuck card ![](screenshots/real-macos-busy.png) |
| Uncertain | App killed mid-run, relaunched: *Unknown* card with **Check status**; the lookup says *still going*, then shows the finished answer ![](screenshots/real-macos-uncertain.png) |
| Server restart while connected (kill -9, back after ~10 s) | The run in flight turns *Unknown* with its partial text and **Check status** ![](screenshots/real-macos-restart-unknown.png); the check says *The agent no longer has this run, possibly after a restart* ![](screenshots/real-macos-restart-lost-run.png); the next prompt works with no reconnect step ![](screenshots/real-macos-restart-recovered.png) |
| Wrong token | *Token refused* ![](screenshots/real-macos-token-refused.png) |
| Wrong pin | *Certificate does not match the pin* ![](screenshots/real-macos-pin-mismatch.png) |
| No pin on a self-signed agent | *Certificate not trusted* ![](screenshots/real-macos-untrusted.png) |
| iPhone and iPad simulators | Same hydrate, rich answer and layout ![](screenshots/real-iphone-rich-answer.png) ![](screenshots/real-ipad-chat.png) |

Differences from the mock that this found and fixed:

- A history page runs **oldest to newest**, the first page is the **latest**, and the cursor is opaque. The transcript and the History list were reversed.
- The agent answers history reads with **409 busy while any run is going**, including one started elsewhere. Hydration now retries until the run ends; the History list shows the fixed text meanwhile.
- Timestamps carry fractional seconds (`…20.448821Z`); they were shown raw and mis-dated.
- A refused (busy or rejected) turn left a *Working…* card and could mark an old saved message as *Not sent*. Refused turns now drop the card and the refusal lands on the new message.
- Narrow cards (iPhone): the Mermaid card header and the effort control no longer truncate. A flowchart with a loop-back edge ("No" returning to an earlier step) is laid out in order with the loop drawn as an arc.
- A run the agent lost in a restart answered the status check with "Request rejected by the backend."; it now says the agent no longer has the run.
- Not testable from here: a real 503 on submit. It is covered by the self-test's scripted backend (an uncertain submit is never retried), and *unreachable* is the state shown when the address is wrong.
