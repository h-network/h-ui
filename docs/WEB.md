# Embedded Web UI proof of concept

One operator, one h-agent startup session, one active Web turn across tabs. The browser uses packaged HTML, CSS and JavaScript. Python 3.10+ serves those files and the authenticated gateway. See [DESIGN-web.md](DESIGN-web.md) for the protocol and [the verification plan](DESIGN-web.md#7-offline-verification).

## Try scripted replies

From this checkout, point the demo at a **trusted local checkout** of h-agent single-serve `6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff`. The tool executes that checkout's contract fixture. It creates a private temporary home, installs the four scripted CLI recorders, and starts an ephemeral loopback backend. The recorders return fixed replies such as `answer-claude`. They perform no inference or tool calls. No account login, external credentials, Telegram or host installation is needed.

```sh
export H_UI_AGENT_SOURCE=/path/to/h-agent-6507f4a
python3 -s tools/demo_web.py
```

Open the private link printed once by the tool within 120 seconds. Avoid logging or forwarding the link. The demo displays a scripted-replies banner. Use only disposable prompts. Stop with Ctrl-C or SIGTERM. The default lifetime is 120 minutes, measured from readiness. A new run generates independent credentials and starts with empty state. Use `--bind 127.0.0.1:8787` for a fixed loopback port.

### Temporary LAN demo

On the designated demo VM, with access restricted to the approved LAN, use the same local fixture and an explicit listener. For example, run the following from the checkout.

```sh
python3 -s tools/demo_web.py --demo-bind 172.16.1.79:8787 --tls --max-minutes 30
```

Only `--demo-bind` permits a LAN listener. The tool checks a literal IPv4 host on `172.16.0.0/23` and port 8000–8999, and accepts LAN peers only within that subnet. Wildcards, network and broadcast addresses, names and other networks fail. Loopback literals remain available for local verification. The backend always stays on loopback. Use the exact printed address. Proxies and alternate names fail Host or Origin validation.

- Prefer `--tls`. The demo invokes `openssl req` with an IP subject alternative name in a mode-0700 temporary directory. It loads the self-signed certificate and key into memory, removes the files and sets a Secure cookie. The browser will warn about a self-signed certificate. Verify the endpoint independently before trusting it. Do not install the demo certificate as a permanent trust anchor.
- Omitting `--tls` selects **plain HTTP**. Anyone able to observe or modify traffic can capture the login exchange, cookie or content. Use only on a trusted isolated network with disposable data. The startup banner names the transport. Some browsers omit Origin and Fetch Metadata on plain HTTP GETs. In that case only the LAN demo accepts the exact shell URL as a same-origin Referer, with a same-origin referrer policy. Writes always require the exact Origin. No CORS is enabled.
- The demo supervisor accepts no backend, bearer or launch-secret arguments. Set a positive finite `--max-minutes`. On normal exit it stops both children and removes temporary state. Do not publish the listener or leave the demo running unattended.

**Code boundary.** Only the checkout tools import `tools.web_demo_server.DemoServer`. The shared seam is `Config.for_listener` for backend and secret validation after address validation, plus overridable server peer/read checks, scheme, security headers and cookie attributes. The subclass supplies demo-only policy, adds the banner at the packaged placeholder and wraps accepted sockets for TLS. The installed entry point always calls `Config.load` with the loopback parser and constructs the ordinary `Server`. No argument or environment variable enables LAN or TLS there. The distribution contains only `h_ui` packages and their static assets.

## Run the installed gateway by hand

Use a private environment with the package installed and a separately running scripted h-agent backend. This branch adds no launcher integration. Set the following four values through a trusted parent process. Keep secrets out of shell history, URLs sent to the server, logs and process arguments.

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

Wait for the exact stdout line `READY` after discovery, controller initialization and bind. Only then may the parent offer `http://<bind>/#launch=<launch-token>` privately. The gateway prints no link or request logs. On bind failure never send the link to the occupied address.

| Exit | Meaning |
| --- | --- |
| 0 | Normal SIGINT or SIGTERM shutdown. Revoke browser access, close streams and ask core to cancel its own pending turn with a three-second shutdown budget. |
| 2 | Invalid configuration, initial backend discovery or authentication failure, incompatible capabilities or unsafe private state. |
| 1 | Bind failure, missing assets or fatal runtime failure. No automatic port change or restart. |

## Using the client

- Select an available CLI, model, effort and memory. Changing CLI keeps the session and recall settings and resets model and effort. Recalled text can reach the new provider. Recall off sends zero history turns and still allows storage. Settings and startup-session History are read-only. Usage reports observed runs since this Web process started.
- On desktop, Enter sends and Shift+Enter inserts a newline. On touch devices use Send. A receipt means upstream admission. Activity shows up to 12 steps with tool names and states. Stop acts only on this client's current turn. Another client's busy response offers no local cancellation.
- A lost submission is never retried automatically. Check history or workspace before repeating it. A known uncertain run can offer one status lookup. A storage warning means the answer may be missing from history. Signing out or closing a tab does not cancel the run.
- Login consumes the fragment once. A host-only HttpOnly SameSite=Strict cookie scoped to `/api` plus in-memory CSRF protects mutations. Expiry is 30 minutes idle or eight hours absolute. Sign-out, expiry or restart requires a fresh launch. Cookies share a host across ports. Trust the OS account, browser profile and other listeners on this host. Do not proxy or expose the product listener.

## Limits and checks

The server limits concurrency to 16 handlers, four SSE readers and ten ordinary action slots. Stop has independent dispatch. Socket I/O timeout is five seconds. Targets are capped at 2 KiB, headers at 16 KiB, send JSON at 160 KiB and other JSON at 4 KiB. Backend limits also apply. Per minute, allow five login attempts, 120 authenticated reads and 30 normal mutations. Stop and sign-out bypass the normal quota.

One reducer retains 512 frames or 4 MiB, a 64 KiB draft tail and the latest terminal result. SSE heartbeats run every 15 seconds. Reconnect prefers Last-Event-ID. A stale cursor triggers snapshot recovery. The private mode-0600 checkpoint under `h-ui/web` retains settings, up to 512 action keys and pending turn references. It contains no prompts, replies, auth secrets or browser cursors. There is no permanent exactly-once guarantee.

Run `python -m tools.run_tests` without `H_UI_AGENT_SOURCE` for offline regression checks, then again with the pinned local source for the scripted contract tests. These use loopback sockets, a cookie jar, SSE readers, fault injection and temporary state. Browser layout, native EventSource reconnect, CSP enforcement, clipboard, keyboard, touch and accessibility still need a real browser check. No network deployment is part of the test suite.
