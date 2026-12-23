# Embedded Web UI proof of concept

One operator, one h-agent startup session, one active Web turn across tabs. The browser uses packaged HTML, CSS and JavaScript. Python 3.10+ serves those files and the authenticated gateway. See [DESIGN-web.md](DESIGN-web.md) for the protocol and [the verification plan](DESIGN-web.md#7-offline-verification).

## Try scripted replies

From this checkout, point the demo at a **trusted local checkout** of h-agent single-serve `6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff`. The tool executes that checkout's contract fixture. It creates a private temporary home, installs the four scripted CLI recorders, and starts an ephemeral loopback backend. The recorders return fixed replies such as `answer-claude`. They perform no inference or tool calls. No account login, external credentials, Telegram or host installation is needed.

```sh
export H_UI_AGENT_SOURCE=/path/to/h-agent-6507f4a
python3 -s tools/demo_web.py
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

Use a private environment with the package installed and a separately running loopback h-agent backend. This branch adds no launcher integration. Set the following four values through a trusted parent process. Keep secrets out of shell history, URLs sent to the server, logs and process arguments.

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
| 0 | Normal SIGINT or SIGTERM shutdown. Revoke browser access, close streams and ask core to cancel its own pending turn with a three-second shutdown budget. |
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

- Select an available CLI, model, effort and memory (changes apply on the next prompt; lists with 6 or more entries include an inline filter field). A single compact integrated composer container houses the auto-growing prompt input on top and a slim bottom toolbar inside its lower edge: `+` (reserved attachments slot showing `Attachments coming soon`), `CLI` (with provider availability), and `Effort` (`Auto` through `Max`) on the left, with an icon-only `History` toggle and the round `Send`/`Stop` action button on the right (on mobile `≤768px`, duplicate CLI/History controls leave the top header and invisible hit-area padding preserves `≥44px` touch targets without inflating chip height). While a turn runs, the Liquid Gel `Working · N pills` progress strip attaches flush to the top edge of the same container and `Stop` replaces `Send` in the round action button. Changing CLI keeps the session and recall settings and resets model and effort. Recalled text can reach the new provider. Recall off sends zero history turns and still allows storage. Settings and startup-session History are read-only; History groups saved exchanges under `TODAY` / `YESTERDAY` / `EARLIER` with compact relative timestamps (`2m`, `1h`). Usage reports observed runs since this Web process started.
- On desktop, Enter sends and Shift+Enter inserts a newline. On touch devices use Send. A receipt means upstream admission. Activity shows up to 12 steps with tool names, states, and client-observed timestamps inside a per-message collapsible card (collapsed by default behind the `N pills` chip), using the Hybrid Pill system (Liquid Gel for identity/live-motion pills and Matte Soft-Touch Ceramic for dense status badges and usage segments). While scrolled up during live streaming, a floating `↓ N new · Jump to bottom` pill counts incoming streamed updates and resumes auto-follow when activated. Fenced `diff` blocks render as syntax-highlighted unified diffs with dual line numbers, `+N / -M` delta badges, `Copy Patch`, and a collapsible `Turn Diff` summary footer when a reply contains multiple files. Stop acts only on this client's current turn. Another client's busy response offers no local cancellation.
- A lost submission is never retried automatically. Check history or workspace before repeating it. A known uncertain run can offer one status lookup. A storage warning means the answer may be missing from history. Signing out or closing a tab does not cancel the run.
- Login consumes the fragment once. A host-only HttpOnly SameSite=Strict cookie scoped to `/api` plus in-memory CSRF protects mutations. Expiry is 30 minutes idle or eight hours absolute. Sign-out, expiry or restart requires a fresh launch. Cookies share a host across ports. Trust the OS account, browser profile and other listeners on this host. Do not proxy or expose the product listener.

## Limits and checks

The server limits concurrency to 16 handlers, four SSE readers and ten ordinary action slots. Stop has independent dispatch. Socket I/O timeout is five seconds. Targets are capped at 2 KiB, headers at 16 KiB, send JSON at 160 KiB and other JSON at 4 KiB. Backend limits also apply. Per minute, allow five login attempts, 120 authenticated reads and 30 normal mutations. Stop and sign-out bypass the normal quota.

One reducer retains 512 frames or 4 MiB, a 64 KiB draft tail and the latest terminal result. SSE heartbeats run every 15 seconds. Reconnect prefers Last-Event-ID. A stale cursor triggers snapshot recovery. The private mode-0600 checkpoint under `h-ui/web` retains settings, up to 512 action keys and pending turn references. It contains no prompts, replies, auth secrets or browser cursors. There is no permanent exactly-once guarantee.

Run `python -m tools.run_tests` without `H_UI_AGENT_SOURCE` for offline regression checks, then again with the pinned local source for the scripted contract tests. These use loopback sockets, a cookie jar, SSE readers, fault injection and temporary state. Browser layout, native EventSource reconnect, CSP enforcement, clipboard, keyboard, touch and accessibility still need a real browser check. No network deployment is part of the test suite.
