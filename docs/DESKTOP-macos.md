# h-ui for macOS

A standalone native app: one window, the packaged web front end, and a native gateway that talks directly to a remote h-agent. There is no h-ui gateway process, no Python and no listener on the Mac. The same Swift sources (`desktop/shared`) are meant to carry the iOS app later.

Status: unsigned development build. Signing, notarisation and iOS wait for the architect's confirmation.

## Choice: plain Swift and WKWebView

| | Swift + WKWebView | Tauri |
| --- | --- | --- |
| Toolchain | Xcode's `swiftc`, nothing else | Rust, Node and a Tauri CLI on the build Mac |
| Keychain, URLSession, SSE | Native, no bridge | Plugins or a JS bridge into the webview |
| Webview attack surface | No script bridge at all | Tauri's IPC is on by default and has to be locked down |
| iOS | Same `shared` sources | Mobile support is younger and brings its own project layout |
| Build | One shell script, no Xcode project | Cargo plus bundler |

Swift wins because the one thing the app must do well, keep a bearer away from a web page, is easiest when the page has no channel to native code. The page only ever sees `hui://app/`.

## Shape

```
WKWebView  ──hui://app/──▶  AppSchemeHandler ─▶ AppGateway ─▶ Controller ─▶ AgentBackend ──HTTPS──▶ h-agent /api/v1
 (bundled h_ui/surfaces/web/static)                   │            │            (HAgentBackend)
                                                      └─ Feed ◀────┘   StateStore (private checkpoint)
```

- **Assets.** `index.html`, `app.js` and `app.css` are copied from `h_ui/surfaces/web/static` into `Contents/Resources/web` at build time and served by the scheme handler. Nothing in `web-ui/` is touched.
- **`AppGateway`** is the native replacement for `h_ui.surfaces.web`: the same fixed same-origin routes the front end already calls (`/api/session`, `/api/connections`, `/api/connections/agent/{snapshot,usage,history,events,send,stop,check,cli,model,effort,memory,activity}`), the same JSON bodies and the same SSE frames and cursors. It is a port of `gateway.py`, `events.py` and `policy.py`. It is not a proxy: a request that is not one of those routes is a 404, and no URL ever comes from the page.
- **`Controller`** ports `h_ui.core.Controller`: one turn slot, durable duplicate keys, revision checks, cancel, usage, uncertain outcomes and recovery. It is a Swift actor where the Python uses a lock; every state change is one synchronous step and network waits happen outside it.
- **`AgentBackend`** is the seam to the agent. `HAgentBackend` speaks the h-agent single-serve `/api/v1` (capabilities, runs, run events over SSE, run lookup, cancel, history), ported from `h_ui/core/adapter.py`. `HMeshBackend` is a stub slot for the h-mesh office API (REST v2); it answers every call with "not supported" and encodes no guess about that contract.
- **`Feed`** reduces controller events into the snapshot, the current turn and a bounded replay window (512 frames or 4 MiB), exactly as `events.py` does, so reconnects with `Last-Event-ID` or `?after=` behave the same.
- **`StateStore`** keeps the same private checkpoint as the Python client: selection, tuning, revision, the last 512 duplicate keys and a pending turn reference. No prompts, replies or credentials. One file per server and session, mode 0600 in a 0700 folder under `~/Library/Application Support/H-UI/state`.

## Security properties

- The webview loads only `hui://app/`. The navigation delegate cancels everything else; `http`, `https` and `mailto` links the user clicks open in the default browser. `window.open` is refused (external links go to the browser). A WebKit content rule list blocks every other load as a second line, and fails closed: if it cannot be compiled nothing is loaded.
- The page has no script bridge (`WKScriptMessageHandler` is not used) and no persistent website data (`WKWebsiteDataStore.nonPersistent()`). Camera and microphone requests are denied.
- Responses carry the same headers as the Python gateway: `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, `Cross-Origin-Resource-Policy: same-origin` and the strict CSP (`default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`).
- The backend bearer is read from the Keychain, held by `HAgentBackend` and written only into the `Authorization` header of its own requests. It is never in a URL, a response, a log or the web page. Redirects from the agent are refused so the bearer cannot follow one to another host. TLS failures are never bypassed.
- The server address must be `https://`. Plain `http://` is accepted only for `127.0.0.1` and `localhost`, for trying a local agent. No user info, path or query.
- Request handling keeps the Python limits: strict JSON (no duplicate keys, no floats, no unpaired surrogates), 160 KiB for send and 4 KiB otherwise, UTF-8 JSON content type, exact field sets, at most four event streams.
- Sessions: the page logs in by exchanging a per-load one-time launch token (`#launch=…`) for a CSRF secret, as today, so the front end needs no change. There is no cookie. The token is generated natively for every page load and is only ever visible inside the app. Sign-out in the web app ends that session; the app then reloads with a new token. The idle and absolute expiry of the browser deployment do not apply: the scheme is reachable only by this webview.
- A lost submission is never retried (a 503 or dropped connection becomes an *uncertain* turn with the fixed "Run outcome unknown" text). A 409 busy from the agent is shown as busy. Status lookups happen only when the operator asks.

## States

The wrapper shows a native page for what the web app cannot show itself, with fixed text only:

| State | When | Actions |
| --- | --- | --- |
| Connect to an h-agent | No saved connection, or the saved one is invalid | Connect… |
| Connecting | Discovering capabilities | none |
| Server unreachable | Connection refused, DNS, timeout, network down | Retry, Edit Connection…, Disconnect |
| Certificate not trusted | TLS error. Never bypassed | Retry, Edit Connection…, Disconnect |
| Token refused | 401 or 403 from the agent | Edit Connection…, Disconnect |
| Not a compatible h-agent | Capabilities are missing or not shaped as the contract requires | Retry, Edit Connection…, Disconnect |

Busy, uncertain, stopping, rejected and storage-failed runs are turn states of the web app itself, driven by the gateway's events exactly as in the browser deployment.

## Connection settings

On first run a sheet asks for the **server address** and the **access token**. Both go into the login Keychain (service `nl.h-network.h-ui`, accessible when unlocked, this device only). Nothing is written to files or UserDefaults. `Server ▸ Edit Connection…` changes them; `Server ▸ Disconnect and Forget Server…` deletes both items. The window frame is the only value stored in preferences.

For development, `H_UI_AGENT_URL` and `H_UI_AGENT_TOKEN` in the environment replace the Keychain and are never written back.

The pairing protocol for a standalone profile is not designed yet. It will replace the token field behind `ProfileStore` and `HAgentBackend.init`, nowhere else.

## Build and run

On the Mac, with Xcode installed:

```sh
desktop/macos/build.sh            # builds desktop/macos/build/H-UI.app
desktop/macos/build.sh --test     # compiles and runs the Swift self-test
open desktop/macos/build/H-UI.app
```

`build.sh` calls `swiftc` directly (no Xcode project), copies the front end and notices, renders the Dock icon from the pill logo and applies an **ad-hoc** code signature, which arm64 requires to run. It uses no signing identity and does no notarisation. A rebuild changes the code hash, so macOS may ask once more for Keychain access.

### Trying it without an agent

`desktop/macos/Tests/mock_agent.py` is a scripted stand-in for h-agent's `/api/v1` (not shipped; no inference):

```sh
python3 -I desktop/macos/Tests/mock_agent.py --port 8765 --token "$(openssl rand -hex 16)"
H_UI_AGENT_URL=http://127.0.0.1:8765 H_UI_AGENT_TOKEN=… open -a desktop/macos/build/H-UI.app
```

Prompts: `slow` runs until stopped, `fail` fails, anything else answers `echo: <prompt>`.

### Tests

- `desktop/macos/build.sh --test` runs `Tests/selftest.swift` against the shared sources with a scripted backend: JSON, address and origin rules, the full gateway route table, login, snapshot shape, send, duplicate and stale-revision handling, event replay and reset, usage, history, settings validation, an uncertain submit that is never retried, and sign-out.
- `python -m tools.run_tests` includes `tests/test_desktop_sources.py`, which checks without a Mac that the Swift route table matches the Python gateway, the response headers match, the wrapper opens no listener, the bearer appears only in `Backend.swift`, and the bundle metadata is well formed.

## Limits

- Needs macOS 13 or later (arm64 or x86_64, per the building Mac).
- The front end is the committed build of the branch this was cut from. Rebuild the app after the web front end changes.
- Run state lives in the agent. The app's checkpoint only remembers selections and a pending turn reference, so a run started on the Mac and still going when the app quits shows as *uncertain* on the next start, with a status check, as in the browser deployment.
- The webview keeps no cookies or storage. Quitting and reopening starts a fresh page session; the connection comes from the Keychain.
- Quitting asks the gateway to cancel a run this app started, with the three second budget the Python gateway uses.
- Event streams are served by polling the in-process feed every 40 ms. That is simple and cheap on a Mac; iOS may want a wake-up signal instead.
- Not yet done: signing, notarisation, a bundled update path and iOS (it will reuse `desktop/shared` and add a UIKit shell).
