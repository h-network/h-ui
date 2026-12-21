# A small Telegram client for expanded h-agent

Design for review · h-ui `origin/h-sync-lean` at `ff495ff` · h-agent `h-agent-dev/single-serve` at `6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff`

One h-agent process serves one agent, several CLI choices and several conversations. **Only one job can run at a time.** One Telegram poller serves one positive private chat. A bearer can read or mutate every served conversation. The client must establish ownership locally before it ever reads, displays or changes a transcript.

The wire contract is [docs/serve.md at the pinned revision](https://github.com/h-network/h-agent/blob/6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff/docs/serve.md), with field types in [OpenAPI](https://github.com/h-network/h-agent/blob/6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff/api/v1/openapi.yaml). Build the full client in `h_ui.surfaces.telegram`, using the existing environment handoff and shutdown protocol. Leave `h_ui.surfaces.telegram_fixed` and its host launch pin untouched. The architect coordinates a separate `CLIENT_MODULE` handoff after verification. The names below are internal to h-ui and match the companion Telegram design at `a22ffad`. No server, installer or launcher change is requested.

## 1. Three responsibilities

| Part | Owns | Boundary |
| --- | --- | --- |
| Telegram surface | Existing Bot API transport, access gate, command parsing, short callback tokens, menus, Activity bubble, receipt and final delivery | Authenticate before dispatch. Resolve callbacks locally. Keep message IDs and markup here. |
| Controller and private state | One owner, one active turn, session index, tuning, deduplication, usage, confirmations and recovery references | `dispatch(intent)` returns a snapshot, query result or turn ID. `emit(event)` only enqueues. No HTTP under a state lock. |
| One h-agent adapter | Loopback HTTP, capability decoding, request validation, session operations, SSE and run lookup | Return typed values and safe errors. No Telegram objects, persistence, plugin registry or generic multi-backend interface. |

Use the existing standard library and process. A FIFO command worker handles slow queries and mutations. Prompt admission reserves the slot before starting a turn worker. Busy prompts are answered immediately, never queued for later inference. Stop sets a signal immediately and sends HTTP cancellation on a worker. A single ordered consumer renders events. Neither polling nor SSE reading waits for Telegram edits. Shutdown stops intake, aborts long polling, requests Stop for the active run and bounds worker joins.

## 2. State and owner boundary

Use one versioned private record under the existing XDG state root. Scope it by bot ID, authorized private chat ID and the server's startup session within this deployment. Keep the same scope when the port or selected CLI changes. Isolate different deployments with different state roots. Never derive ownership from a bearer, CLI, user-entered name or a server list.

| Lifetime | Data |
| --- | --- |
| Durable owner state | Schema version, revision, last 512 claimed update IDs, Activity setting, selected provider, tuning overrides, active local session ID or none, monotonic chat number and session entries. |
| Session entry | Opaque local ID, private generated `conversation_id` (`hui-` plus 32 random lowercase hex digits), Unicode label and commitment state. Track missing or unresolved entries separately from fresh drafts. Never expose the backend key as a picker value. |
| Durable pending operation | Only the minimum needed to reconcile an interrupted write or turn. Record operation, local IDs, generated destination where relevant, frozen provider, turn ID and admitted run ID if known. No prompt, response, event body, callback token or credential. |
| Process only | Capabilities, outstanding menu actions, cursor stack, live draft, tool IDs, last processed sequence, bounded status handles and usage totals by owner, local session and provider. |

Use one writer, a mode-0700 directory, regular mode-0600 files, validated schema and owner, no symlink following, temporary write, flush, fsync and atomic replacement. Claim each mutating update and persist the pending operation **before** sending. A duplicate causes no side effect. A failed checkpoint blocks dispatch. A corrupt owner index blocks writes and recovery by guessed ID. Use a separate state file from the pinned fixed client. Do not copy its transcript or modify its state.

**First use.** Create a fresh local `Chat 1` with a random key. The startup `session` identifies the server scope. It never grants access to the default transcript through this UI. Choose the startup provider if usable, otherwise ask the user to select an available CLI. No implicit provider fallback on a previously saved choice becoming unavailable.

**Restart.** An admitted ID permits a read-only status check. An in-flight submission without an ID is uncertain. Never reissue it. Reconcile interrupted session operations by inspecting only the recorded source and destination against the returned key set. Preserve unresolved entries, block conflicting writes and explain uncertainty if identity or completion cannot be proved. The API has no transcript generation number or transactional client checkpoint.

## 3. Controller and surface vocabulary

Every intent and event carries `chat_id` except process shutdown. Verify it against the bound owner. Each persisted user mutation carries a stable `dedup_key`. Stop is idempotent by active turn ID. The table omits these shared fields. Commands run against one immutable snapshot. Bind each confirmation to owner, message, action, session ID and state revision. Consume the single-use token before dispatch. Reject stale, duplicate or wrong-owner actions. Callback data is at most 64 UTF-8 bytes and contains only an opaque token and action index.

| Intent | Result or behavior |
| --- | --- |
| `GetSnapshot` | `ChatSnapshot` for status and controls. |
| `SelectProvider(provider)`, `SetModel(model)`, `SetEffort(effort)` | Validate against discovery, save, return updated snapshot. |
| `SetMemory(history_turns)`, `SetHistoryBudget(history_budget_bytes)`, `SetHistoryAge(history_age)`, `SetActivity(enabled)` | Each changes one setting. Budget and age are optional advanced controls. Activity is local. |
| `ListSessions`, `SelectSession(session_id)`, `NewSession`, `RenameSession(session_id, label)`, `ForkSession(session_id)`, `DeleteSession(session_id)` | List returns owner-only `SessionRef` values. Mutations return a snapshot. Confirm new in the surface. Rename and delete require keyword arguments `confirmed=True` and a matching `expected_revision` (defaults False and None). Fork uses a single-use action on the active session. |
| `GetHistory(session_id, limit=5, before=None)`, `GetUsage` | `HistoryPage(session_id, label, exchanges, has_more, next_cursor)` or `UsageSnapshot(last_run, session_totals_by_provider)`. |
| `SubmitPrompt(text)`, `CancelTurn(turn_id)` | Return an opaque local turn ID for an attempted turn, none on duplicate. Cancel returns whether Stop was accepted locally. Never accept a raw run ID from the user. |
| `CheckRunStatus(turn_id)`, `Shutdown(timeout_s=3.0)` | A single lookup returns `StatusCheckResult`. No second terminal event. Shutdown bounds the wait. |

`ChatSnapshot` contains `chat_id`, `revision`, `startup_session`, `default_provider`, `providers`, `settings`, `history_limits`, `selected_provider`, `active_session`, `sessions_count`, `tuning`, `activity_enabled`, `active_turn_id` and `effective_actions`. A `SessionRef` contains only `id`, `label`, `committed`, `missing`. Use `None` for no active chat or provider. Increment the integer revision on any change that invalidates a menu. Snapshot tuning has optional strings `model`, `effort`, `history_age`, `account`, `profile` and optional integers `history_turns`, `history_budget_bytes`. The controller derives actions from current capabilities, owner, busy state and session state. The surface never treats a visible control as permission to execute.

**Events.** All turn events include `turn_id`. The surface keeps `prompt_ref` locally and associates it with the returned ID before consuming that turn’s events. Register the mapping and release the event consumer in one ordered step to avoid a fast-admission race. State changes emit `StateChanged(chat_id, snapshot)`.

- `TurnStarted(provider, cancellable)` starts the thinking bubble. `TurnAccepted(run_id)` follows a validated 202 exactly once. React to the original prompt once, even with Activity off. A denied reaction never retries the prompt.
- `TurnBusy` or `TurnRejected(reason_code, message)` ends a refused attempt without a receipt. A pre-admission uncertain outcome also has no receipt. Release the slot on every exit.
- `TurnProgress(kind, call_id, name, state, outcome?)`, `TurnTextDelta(segment_id, delta)`, `TurnTextReplace(segment_id, text)` and `TurnStopping` update only the matching turn.
- `TurnTerminal(outcome, final_text, error_code, error_message, storage_failed, can_check_status)` closes the run once. Outcomes are `completed`, `failed`, `cancelled` or `uncertain`. Ignore late frames and stale callbacks. Report progress through a rolling 12-step timeline with a separate plain answer when tools are shown. Retain the existing lossless 4,000 UTF-16 unit splitter and ambiguous-send policy.

## 4. Discovery and requests

Use the service root on IPv4 loopback in the same network namespace. The unauthenticated `GET /healthz` checks liveness only. All other paths below have one `/api/v1` prefix and exactly one bearer header. Disable redirects and proxies. Keep tokens out of URLs, logs, arguments, state and UI. Fetch `GET /capabilities` at startup, refresh on conflicts and revalidate saved selections before use. A failed discovery cannot silently turn a scoped submission into a prompt-only request.

| Discovery | Controller decision |
| --- | --- |
| `session`, `provider`, `mode`, `providers.<cli>` | Require standalone mode. Map each CLI key to `ProviderInfo.name` with `installed`, `available`, `reason`, `streaming`, `model_fixed`, `model_allowed`, `model_preferences`, `efforts`, `accounts` and `profiles`. Require both availability flags. Explain unknown reasons generically. Never infer sign-in. |
| `model.fixed`, `model.allowed`, `model.preferences[].model` | Fixed is display-only. For an explicit name require a leading ASCII alphanumeric and up to 199 further ASCII alphanumerics or `._:/@+-`, excluding `..`. A nonempty array permits only its listed values. Null allows validated names with suggestions. An empty array disables overrides. Display the requested choice separately from any terminal model. |
| `efforts` | Use the selected CLI's advertised order, starting with `""`. Service default clears the override. CLI default sends the empty string. Missing or malformed choices disable the control. |
| `limits` | Keep `prompt_bytes` and `body_bytes` for preflight. Map the default and maximum of `history.turns`, `history.budget_bytes` and `history.age_seconds` into `HistoryLimits` fields `turns_default`, `turns_max`, `budget_bytes_default`, `budget_bytes_max`, `age_seconds_default` and `age_seconds_max`. Null age default means no cutoff. |
| `settings`, `management.operations` | Show read-only `HostSettings` for startup profile, local endpoint flag, permissions, tools, capture, MCP injection and idle compaction. Check operation ID, enabled state, verb and expected path before discovery. Never execute server-supplied commands. |
| `GET /accounts`, `GET /profiles` | Fetch only enabled `accounts.list` and `profiles.list` for Settings. These normally have a null group. Filter by provider and advertised choices. Show safe account name/state and profile name/local flag/history defaults. Preparation does not prove login. Pass 1 has no account or profile switching. |

`effective_actions` covers `submit`, `cancel`, `activity`, `cli`, `model`, `effort`, `memory`, `usage`, `sessions`, `new_session`, `rename_session`, `fork_session`, `delete_session` and `history` as applicable. Read-only settings are distinct from selectors. Keep the active conversation and all history overrides across provider changes. Clear model, effort, account and any incompatible profile. Explain that recalled text can reach another provider. Offer a fresh chat before changing trust boundaries.

**Submit.** Freeze the local owner, provider, session key, validated settings and turn ID before I/O. Send `POST /runs` as one UTF-8 JSON object with known Content-Length. Require nonblank `prompt` without NUL, explicit `provider` and owned `conversation_id`. Check the prompt and the exact encoded body including escaping against the two limits (65,536 and 131,072 bytes here). Omit unset keys. Never serialize selector nulls.

- Optional string `model` must match the pinned schema and allowed choices. Send `effort` only for an explicit advertised string, including `""`. Keep `account` and `profile` unset in pass 1.
- `history_turns` is an integer 0–64 and `history_budget_bytes` an integer 0–1,048,576 within advertised limits. `history_age` is a positive one-to-nine-digit duration with suffix `s`, `m`, `h` or `d`, or `"0"`. Each zero disables recall while successful exchanges still commit. Clear overrides to inherit. The server defaults here are three pairs and 30,720 rendered bytes.
- Do not send `history` or `store:false` alongside a conversation ID. The separate caller-managed and one-shot modes are outside this stored-chat flow. No client-side transcript replay.

### Session operations

Resolve every local ID through the current owner index, recheck active identity and revision before applying results, and encode each path segment once. Serialize mutations against an active turn. Always preserve the previous selection until a remote write is verified.

| Operation | Behavior |
| --- | --- |
| List and select | `GET /sessions` returns the full scope. Intersect `sessions[]` with pre-existing owned keys only. Never display, cache or log foreign entries. A successful list can mark an owned draft committed or a previously committed key missing. A failed list proves nothing. Select locally and block writes to a missing key to avoid silently recreating a moved conversation. |
| New | On confirmation create a local draft, increment the monotonic label counter, preserve previous chats and switch. No HTTP create. First successful commit creates the transcript. |
| Rename | Confirm the owner-private label change. Accept 1–48 trimmed printable Unicode characters, unique for that owner. Works on drafts. Key and usage stay unchanged. |
| Fork | For a committed source, reserve a new random key. `POST /sessions/{id}/fork` with only `{"conversation_id":"hui-…"}`. Require 200 and exact destination echo before adding and selecting a new entry. On collision keep the original. Never retry an ambiguous copy automatically. |
| Delete | Discard a proven empty draft locally after confirmation. Otherwise require `DELETE /sessions/{id}` with empty body and 200 with matching `forgotten`. Clear active selection, usage and recovery handles only on verified success. No auto-switch to another transcript. The next prompt allocates a fresh draft unless the owner explicitly resumes one. A 404 for a committed or uncertain key preserves the entry and flags it missing. |
| History | `GET /sessions/{id}/history?limit=5` starts with the newest page. Validate the response ID. Show `exchanges` in page order, oldest first, using plain text. Keep `run_id` for correlation, `completed_at`, `prompt` and `response` only for the view. When `has_more`, URL-encode opaque `next_cursor` as `before`. Bind page navigation to the session and revision. Bound the page preview to 4,000 UTF-16 units independently of row count. A single exchange may reach 4 MiB. |

### Open: POST /sessions/{id}/rename coverage

Pending operator decision. The API moves the transcript to a different ASCII ID (1–200 letters, digits, underscores, hyphens or dots, no leading dot or `..`). The approved `/rename` edits only the local label. A possible alternative for committed chats would reserve a fresh random destination, POST only `conversation_id`, verify the exact destination echo and atomically remap the local key while preserving the Unicode label. This requires recovery after lost replies or failed local saves, invalidating cursors and stale confirmations, and coordination with other clients that could recreate the old key. Drafts have no transcript to move. Do not issue both operations speculatively.

## 5. Turn lifecycle and recovery

**The new adapter implements both held fixes from the outset.** Decode HTTP status and `error.code` together. A 409 busy is a declined request. A submit 503 is uncertain because the eight-second startup deadline can race a lock release. There is no submission deduplication at the server. Never automatically repeat a lost request.

1. Set a submit timeout longer than the server's eight-second startup window. Admit only HTTP 202 with a valid 32-character lowercase hex `run_id` and running status. Save the handle before reporting acceptance. Stop before send ends locally. If Stop races admission, cancel once when the handle arrives. If no handle comes back, the client cannot prove cancellation.
2. Follow `GET /runs/{id}/events?after=0` with `Accept: text/event-stream`. Parse complete UTF-8 SSE records, ignore keepalives and dispatch JSON `type`. Validate run ID, frozen provider and matching decimal SSE ID and integer `sequence` starting at 1. Ignore duplicates, never apply a gap, and advance only after processing.
3. `run.started` marks input. Append `assistant.delta.text`, replace the segment on `assistant.message.text`, and start the next segment after a tool starts. Match `tool.started` and `tool.completed` by `call_id` when supplied. Tool name is optional. Expose only name, state and optional outcome. A tool outcome never determines turn success.
4. Resume a dropped stream after the last processed sequence. On an early EOF, mismatch, gap or 410, read `GET /runs/{id}`. Validate both outer ID and the nested terminal event. For an active run, use bounded backoff and resume a recoverable stream or poll after expired replay. Bound consecutive transport failures, never the number of healthy running polls. Four jobs share the cache across conversations, with 512 events or 4 MiB per job. Eviction or restart can make lookup impossible.
5. Stop uses empty-body `POST /runs/{id}/cancel`. On 202 or 409 `finished`, fetch the authoritative result. A broken cancel reply also leaves the reader responsible. Closing SSE never cancels. A single terminal gate arbitrates competing GET and SSE responses. A completed commit wins a late Stop.
6. Replace drafts with `run.completed.response`. On `run.failed`, discard streamed text and show a safe error. For `storage_failed`, warn and retain only an explicit terminal response if supplied. On `run.cancelled`, mark any local partial stopped. Neither failure nor cancellation creates a successful exchange. Uncertain outcomes with a known handle allow Check status. Without one, offer history inspection and no automatic replay.
7. Attribute terminal metadata to the frozen owner, session and provider once per run ID, including late recovery. Keep the last run and per-provider token totals since client start. Use finite numeric counters, preserve vendor names and mark `usage_is_incomplete`. Missing values are unknown. Show actual model, duration and recall metadata only when reported. Never confuse vendor session IDs with conversation or job IDs.

| Response | Controller action |
| --- | --- |
| 400, 405, 415, 422 | Correct invalid input, method, encoding or profile. Restart invalid history cursors from the newest page. No retry loop. |
| 401, 403 | Stop retries immediately. Report authentication failure or denied capability safely. Fatal startup discovery exits 2. After admission, preserve the handle and report uncertainty if the result cannot be observed. |
| 404 | Distinguish missing profile, session and job. Refresh affected discovery, preserve a missing owned session, or mark an evicted job uncertain. Never fall back to another owner or conversation. |
| 409 | `busy` on submit emits TurnBusy without receipt. Session lock contention preserves state. `finished` on cancel triggers GET. `session_exists` leaves source intact. Refresh on `model_fixed`, `provider_unavailable`, `account_missing` or `account_conflict`. Do not silently drop a selector and retry. |
| 410 | Replay expired. Recover through the same job's GET result. |
| 413 | Distinguish prompt bytes, encoded body and oversized exchange. Report the affected bound. Do not silently truncate or resubmit. |
| 500, 503, timeout or malformed success | Submit may have run. Emit uncertain without receipt or Check status if there is no validated handle. For reads, report availability separately, including `history_unavailable`. For ambiguous writes preserve state and reconcile before further changes. |

### Deferred, operator decision

Account preparation and sign-in status, probes, registry and native MCP operations, logs, and host requests for login, interactive launch or native sessions remain outside this build even when `--manage` enables them. No privileged buttons, management jobs, consent or credential input. The read-only account and profile discovery above is the only related feature in pass 1.

## 6. Archive inventory and reuse decisions

All 71 paths at `archive/rich-standalone` (`b33161b`) are accounted for below. **CHERRY-PICK as is** means use the indicated logic unchanged, keeping the copy already on lean when present. **REWRITE simpler** means extract only the stated behavior into the new client. **DROP** means leave the archive copy behind. None of these decisions remove or patch the pinned fixed client.

| Archive paths | Decision | Reason |
| --- | --- | --- |
| `.gitignore`, `pyproject.toml`, `h_ui/surfaces/__init__.py`, `tests/__init__.py`, `tools/__init__.py` | CHERRY-PICK as is | Already on lean. Package discovery and stdlib-only installation cover the new module. |
| `h_ui/__init__.py`, `h_ui/surfaces/telegram/__init__.py` | DROP | Keep lean imports. Archived exports load unrelated symbols. |
| `h_ui/surfaces/telegram/api.py`, `h_ui/surfaces/telegram/access.py`, `h_ui/surfaces/telegram/bubble.py` | CHERRY-PICK as is | Retain lean behavior for polling, access, UTF-16 splitting, receipt, Activity and Stop. |
| `h_ui/surfaces/telegram/keyboard.py` | REWRITE simpler | Keep lean nonce and slash parser. Take the pure seven-row picker and compact action indexing. Rebuild only relevant labels, settings and formatting. |
| `h_ui/surfaces/telegram/__main__.py`, `h_ui/surfaces/telegram/surface.py` | REWRITE simpler | New full entry and one-owner dispatch. Preserve isolated rendering and stale-menu checks without office workers. |
| `h_ui/adapters/_http.py`, `h_ui/adapters/agent_v1.py` | REWRITE simpler | One loopback adapter. Reuse complete-frame parsing and identity checks. Replace old busy, timeout, cancellation, capability and session semantics. |
| `h_ui/adapters/__init__.py`, `h_ui/core/__init__.py`, `h_ui/core/backend.py` | DROP | No cross-backend package facade, protocols or adapter registry. |
| `h_ui/core/controller.py`, `h_ui/core/models.py` | REWRITE simpler | One turn slot, typed snapshot and small intent/event set. No target graph, routing or mailbox observers. |
| `h_ui/core/state.py`, `h_ui/core/tuning.py` | REWRITE simpler | Keep private random keys, monotonic labels and omission rules. Add commitment, discovery refresh and revision checks. |
| `h_ui/core/usage.py` | REWRITE simpler | Reuse numeric counter traversal. Key totals by owner, session and CLI and deduplicate late results. |
| `h_ui/config.py` | DROP | Old multi-backend file schema conflicts with the host's environment handoff. |
| `h_ui/surfaces/telegram_fixed/config.py` | CHERRY-PICK as is | Reuse the lean environment validator, including private chat and loopback checks. Keep separate state namespaces. |
| `h_ui/surfaces/telegram_fixed/__init__.py`, `h_ui/surfaces/telegram_fixed/__main__.py`, `h_ui/surfaces/telegram_fixed/adapter.py`, `h_ui/surfaces/telegram_fixed/surface.py` | DROP | Leave archive copies behind. The newer fixed launcher stays intact. Use its flow as a reference without running a second poller or nesting adapters. |
| `h_ui/adapters/_mesh_discovery.py`, `h_ui/adapters/_mesh_membership.py`, `h_ui/adapters/_mesh_reads.py`, `h_ui/adapters/mesh_v2.py`, `h_ui/core/office.py` | DROP | Different backend and lifecycle. No office imports or actions. |
| `h_ui/surfaces/telegram_office/__init__.py`, `h_ui/surfaces/telegram_office/__main__.py`, `h_ui/surfaces/telegram_office/config.py`, `h_ui/surfaces/telegram_office/runner.py` | DROP | No office entry point or credentials. |
| `tools/run_tests.py`, `tests/test_run_tests.py`, `tests/test_telegram_access.py`, `tests/test_telegram_api.py`, `tests/test_telegram_bubble.py` | CHERRY-PICK as is | Lean already tests shared behavior and reports collected and passed counts. |
| `tools/demo_telegram_fixed.py`, `tests/test_telegram_fixed.py` | DROP | Preserve current lean demo and Tier 1 tests. Do not roll back to the archived expectations. |
| `tests/test_agent_availability.py`, `tests/test_core.py`, `tests/test_tuning_usage.py`, `tests/test_telegram_keyboard.py` | REWRITE simpler | Retain provider, ownership, usage, omission and compact picker cases against the smaller boundary. |
| `tests/test_live.py`, `tests/test_telegram_surface_live.py` | REWRITE simpler | Replace archived endpoints and inference assumptions with the pinned installed server, scripted vendors and loopback Bot API. |
| `tests/test_config.py` | DROP | Tests the retired file format. Keep the lean environment validation tests. |
| `tests/test_mesh_discovery.py`, `tests/test_office_membership.py`, `tests/test_office_read.py`, `tests/test_office_writes.py`, `tests/test_telegram_hire_retire.py`, `tests/test_telegram_office.py`, `tests/test_telegram_office_writes.py` | DROP | No office discovery, mutations, membership or lab tests. |
| `docs/HLD.md`, `docs/TELEGRAM-FIXED.md` | DROP | Keep the current lean baseline docs until the separate launcher handoff. |
| `docs/telegram-feature-inventory.md`, `docs/telegram-parity.md` | REWRITE simpler | Extract proven standalone behaviors into the companion UI design and acceptance cases. |
| `docs/ACTIONS.md`, `docs/CONTRACT-surface.md`, `docs/CONTRACT.md`, `docs/POC.md`, `docs/REPO-LAYOUT.md`, `docs/TELEGRAM-OFFICE.md`, `docs/backend-differences.md`, `docs/telegram-surface-notes.md` | DROP | Superseded multi-product proposals. The pinned service guide defines the wire contract. |

## 7. Verification plan for implementation

Use only the scripted vendor executables in h-agent's [installed-launcher fixture](https://github.com/h-network/h-agent/blob/6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff/tests/ci/serve_contract_test.py) at the pinned revision, a disposable HOME and workspace, isolated PATH and loopback Bot API. No real inference, account login, external Telegram or management calls.

- Check all four scripted CLIs and recorded arguments. Prove provider changes preserve the key, fixed models are omitted, native effort differs from inheritance, zero recall still commits, and encoded size limits include escaping.
- Use a second owner’s transcript as a negative case. Verify no import, foreign history, rename, copy or delete. Exercise cursor paging, Unicode labels, external moves, stale actions, double taps, restart dedup and failed checkpoints.
- Exercise 409 busy versus finished, ambiguous 503 with and without a later commit, disconnect and resume, expired replay, 404 eviction, mismatched identities, denied credentials, storage failure, late Stop and incomplete usage. Assert one submission, at most one receipt, one final outcome and no double accounting.
- Run `python -m tools.run_tests` and report both counts. Verify isolated package import and the existing fixed demo separately. The design phase adds no implementation or live-service requirement.
