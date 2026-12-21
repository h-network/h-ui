# h-ui high-level design (DRAFT)

Status: draft for operator review. Scope: the whole stack, with h-ui stopping at
the Telegram and web clients. Desktop, macOS and iOS clients come later.

## The stack

```
                  USERS (operator, approved chats)
                      |                    |
                   Telegram               Web
                      |                    |
  +-------------------+--------------------+------------------+
  |  h-ui  (shared module: ONE UI for both products)           |
  |                                                            |
  |   Telegram client        Web client                        |
  |        \                    /                              |
  |         UI core: keyboard, streaming bubble, Activity,     |
  |         Stop, sessions, settings, capability-driven        |
  |         controls                                           |
  |                  |                                         |
  |         Backend adapter interface                          |
  |           /                        \                       |
  |   REST v1 + SSE adapter      REST v2 / AG-UI adapter       |
  +--------|----------------------------|----------------------+
           |                            |
  pinned & embedded by            pinned & embedded by
           |                            |
  +--------v----------+       +---------v--------------------------+
  | h-agent           |       | h-mesh (office)                    |
  | install.sh        |       | setup.sh                           |
  | `h-agent serve`   |       | API :8080  roster, routing, grants |
  |  REST v1 + SSE    |       | Redis chat memory                  |
  |  local sessions   |       | headless/openshell -> h-agent run  |
  |                   |       |   --stream (JSONL -> AG-UI)        |
  |                   |       | tmux agents -> envelopes/activity  |
  +--------+----------+       +---------+--------------------------+
           |                            |
           +------------+---------------+
                        |
                 vendor CLIs: claude, codex, agy, grok

  +------------------------------------------------------------+
  | base: Ubuntu 24.04 image, the common image the products    |
  | run on. h-agent is installed into it at build; h-mesh and  |
  | h-ui reach it through their products' installers.          |
  +------------------------------------------------------------+
```

## Modes

```
Standalone:  h-ui -> h-agent serve (REST v1 + SSE) -> vendor CLI
Office:      h-ui -> h-mesh API (REST v2 / AG-UI)  -> selected office agent
```

- Both backends run without h-ui. h-ui needs no Redis, tmux or vendor CLI access.
- Standalone uses h-agent's local sessions. In an office, h-mesh owns routing,
  permissions and Redis chat memory.
- h-ui shows an action only where caller grants and target support both allow it.

## Ownership and release

```
h-ui team     publishes versioned h-ui releases, owns the UI contract
h-agent team  tests a release, pins that exact version in install.sh
h-mesh team   tests a release, pins that exact version in setup.sh
```

- Each product upgrades its pin on its own schedule. A user who opts into a UI
  gets it during the same install.
- First compatibility target: h-agent main c5069be, REST v1 1.0.0.
- Later desktop and mobile clients are expected to be separate repos that use
  the same contract (capability model and backend adapter interface).

## Open items

- Capability schema: normalize h-agent `/capabilities` and h-mesh per-target
  flags; keep a separate `supports_streaming` boolean. mesh fields are proposed.
- Launch handoff: h-agent owns local service startup and bearer; exact handoff
  to h-ui needs agreement.
- Release artifact type, license, and whether the web client needs Node.
- Auth and deployment beyond the single operator token, after the PoC.

## Direction update (2026-12-21)

Relayed by h-agent-dev as the operator's explicit design choice:

- Standalone h-agent is deliberately simple: one `h-agent serve` process binds
  one configured agent and one conversation. With Telegram that means one
  private chat. h-ui owns presentation; the same small REST + streaming API is
  available to scripts.
- The standalone test target is `h_ui.surfaces.telegram_fixed` against the
  fixed h-agent candidate `h-agent-dev/single-serve` at 431ae3a, with h-ui
  `h-sync` as pinned by the team.
- The richer standalone features (session management, agent/CLI switching,
  tuning controls) are outside that candidate's scope and are not recreated for
  this integration. The `agent_v1` adapter and the full Telegram surface stay in
  the tree, untouched, and the existing live test bot keeps its working
  (older) backend. No decision yet to restore a richer service or retire
  `agent_v1`.
- The h-mesh office integration (`mesh_v2`, office menus) is unchanged.
