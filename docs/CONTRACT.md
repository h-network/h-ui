# h-ui contract (DRAFT v0)

Status: draft for operator review, then joint review with h-agent-dev and
mesh-dev. Language-neutral on purpose: later desktop and mobile clients in
other repos reuse it. Inputs: `backend-differences.md` (h-ui-core) and
`telegram-feature-inventory.md` (h-ui-telegram), both on their own branches.

## 1. Layers

```
Surface (Telegram, later web)      renders events, sends user intents
        |  intents / UiEvents
Core                               sessions, turn controller, capability
        |                          intersection, per-chat ownership
        |  BackendAdapter
Adapter: agent-v1 | mesh-v2       wire IDs, cursors, auth, HTTP/SSE
        |
h-agent REST v1 + SSE | h-mesh REST v2 / AG-UI
```

Rules: surfaces never see wire IDs, cursors or tokens. Adapters never render.
The core never imports h-agent or h-mesh internals; HTTP only.

## 2. Capability model

Three levels, intersected at use: `allowed = grants AND target AND path`.

```
Backend   { kind: agent|mesh, api_version, auth_ok }
Target    { id, label, port_type: headless|openshell|tmux|cli,
            presence: active|idle|offline|unknown,
            cli?: claude|codex|agy|grok }           # one target per standalone CLI
Caps (per target) {
  supports_streaming   bool    # live assistant output (not text granularity)
  text_granularity     delta | message | both | none
  supports_activity    bool    # tool progress
  supports_cancel      bool
  supports_reattach    bool    # reader can resume the same turn
  supports_history     bool
  supports_named_sessions bool
  supports_attachments bool
  tuning { model: fixed|allowed[]|none, effort[]|none, profiles[] }
  limits { prompt_bytes, history_turns }
}
Grants (per caller) { actions allowed on this target }
```

- Standalone fills Caps from `GET /capabilities`; mesh from `port_type`,
  `GET /agents/{a}` presence and `GET /whoami` until `/capabilities` exists.
  Unknown means no inferred actions.
- `supports_streaming` is separate from `text_granularity` (Codex streams
  activity but delivers whole messages).
- Surfaces show an action only when grants and target support allow it.
- Target and handle are frozen per accepted turn; a later selection change
  must not redirect Stop or a late answer.

## 3. BackendAdapter interface

```
backend_info() -> Backend
list_targets() -> [Target]
capabilities(target) -> Caps
submit(target, session, text, opts) -> TurnHandle | Uncertain
events(turn) -> stream of TurnEvent        # adapter handles reconnect/cursors
cancel(turn) -> CancelResult
status(turn) -> TurnStatus                 # authoritative terminal lookup
sessions.list/history/delete(owner)        # optional, gated on capability
```

`TurnHandle` is opaque to surfaces and carries the path chosen at submit
(agent job | mesh ag-ui | mesh envelope | mesh tmux envelope). The path is
chosen before sending and never switched after an uncertain submit.

## 4. Normalized TurnEvent

```
accepted        turn exists server-side
progress        tool started/finished: {call_id?, name, state}   (names only)
text_delta      append to draft
text_message    replace draft with this message (may repeat)
terminal        {outcome: completed | failed | cancelled | unknown,
                 text?, warnings[], usage?}
```

- Warnings include `storage_failed` (text kept, persistence uncertain) and
  `reply_unavailable` (run completed, reply unreadable in time).
- Finalize once per turn. Authoritative text: last assistant message (mesh
  AG-UI: final `messageId` only, never concatenated); `run.completed.response`
  (agent).
- Cancelled partial text is marked stopped, never committed or voiced.
- Decide the final UI state from the terminal event, never from a 202.

## 5. Turn lifecycle

```
idle -> submitting -> running -> {completed | failed | cancelled}
              \-> uncertain  (lost response / lost job / retries exhausted)
```

- `uncertain` never auto-resubmits. The surface shows it and offers a manual
  check (history / delivery lookup) before any retry.
- Reader loss: agent job reattaches by sequence; mesh AG-UI cannot reattach
  (disconnect cancels), so interactive text uses AG-UI and anything that must
  survive a reader uses envelopes plus cursor feeds.
- Stop is independent of the reader and never blocks other turns; a pending
  Stop is recorded until a handle exists.
- One active run per chat for streaming targets (busy rejection); tmux
  targets queue per chat.

## 6. Ownership and sessions

- Core keeps a private map: (surface user/chat, backend, target) -> session
  handle. Ownership is checked on list, read, continue and delete. Never show a
  scope-wide or agent-wide list as one user's sessions.
- h-ui stores: selected target/session, labels, preferences, chat ownership,
  recent update IDs. The backend stores history and applies recall limits.
- PoC: agent gets full sessions; mesh gets `/new` (rotates thread id).

## 7. Access and secrets

- Access: explicit allowlist of integer chat IDs, fail closed, silent
  ignore otherwise, negative group IDs only if listed, bot senders rejected.
- Credentials: Authorization header only; redact tokens and raw error bodies
  in every log and message. TLS always verified (no insecure flag); optional
  pinned CA.
- Config: one private (0600) file, host hands h-ui backend URL and bearer.

## 8. Versioning and compatibility

- Contract version in this file; adapters declare supported backend versions.
  First targets: h-agent main c5069be (REST v1 1.0.0) and h-mesh develop
  de32630.
- Clients tolerate extra response fields and unknown progress events;
  requests stay strict.

## 9. Open items (need decisions)

1. Mesh `/capabilities` and per-target flags: mesh-dev builds once names are
   agreed with h-agent-dev and h-ui.
2. Launcher handoff for managed mode (h-agent owns service startup and bearer).
3. Attachments without context: post-PoC; no API change needed.
4. Release artifact, license, Node for web, scoped tokens: after PoC.
