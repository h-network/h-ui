# A small Telegram client for expanded h-agent

Design for review · h-ui `origin/h-sync-lean` at `ff495ff` · h-agent `h-agent-dev/single-serve` at `6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff`

**One operator, one private chat, one agent, one session.** The client uses the server's startup session throughout. Changing CLI changes the provider for future turns while keeping the same transcript. One Telegram poller serves a single authorized positive private chat. Only one job can run at a time.

The operator accepts that the bearer can read transcripts across the served scope. The startup transcript is shared with `h-agent run --session SESSION`, so Telegram can recall and display exchanges written from the CLI and vice versa. This trust decision applies only to the single-operator deployment. Manage sessions on the CLI. Telegram never enumerates transcripts, accepts a session choice or performs session management.

The wire contract is [docs/serve.md at the pinned revision](https://github.com/h-network/h-agent/blob/6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff/docs/serve.md), with field types in [OpenAPI](https://github.com/h-network/h-agent/blob/6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff/api/v1/openapi.yaml). Build the full client in `h_ui.surfaces.telegram`, using the existing environment handoff and shutdown protocol. Leave `h_ui.surfaces.telegram_fixed` and its host launch pin untouched. The architect coordinates a separate `CLIENT_MODULE` handoff after verification. The names below are internal to h-ui and match the companion `docs/DESIGN-greenfield-ui.md`. No server, installer or launcher change is requested.

## 1. Three responsibilities

| Part | Owns | Boundary |
| --- | --- | --- |
| Telegram surface | Existing Bot API transport, access gate, command parsing, short callback tokens, menus, Activity bubble, receipt and final delivery | Authenticate before dispatch. Resolve callbacks locally. Keep message IDs and markup here. |
| Controller and private state | One active turn, provider selection, tuning, Activity preference, deduplication, usage and recovery references | `dispatch(intent)` returns a snapshot, query result or turn ID. `emit(event)` only enqueues. No HTTP under a state lock. |
| One h-agent adapter | Loopback HTTP, capability decoding, request validation, optional read-only history, SSE and run lookup | Return typed values and safe errors. No Telegram objects, persistence, plugin registry or generic multi-backend interface. |

Use the existing standard library and process. A FIFO command worker handles slow queries and mutations. Prompt admission reserves the slot before starting a turn worker. Busy prompts are answered immediately, never queued for later inference. Stop sets a signal immediately and sends HTTP cancellation on a worker. A single ordered consumer renders events. Neither polling nor SSE reading waits for Telegram edits. Shutdown stops intake, aborts long polling, requests Stop for the active run and bounds worker joins.

## 2. State for the served session

Require a valid `capabilities.session` at startup. Expose it as read-only `startup_session`. Use the saved CLI if still usable, otherwise require an explicit choice. On first use select the startup provider if usable. No silent fallback when a saved provider becomes unavailable.

Use one private record per deployment under the existing XDG state root, bound to the bot ID, authorized chat and startup session. A port or CLI change preserves that binding. On a changed session during discovery, stop dispatch, invalidate menus and recovery handles, and require a fresh startup. Keep the pinned fixed client's state separate.

| Lifetime | Data |
| --- | --- |
| Durable preferences and deduplication | Schema version, revision, last 512 claimed update IDs, Activity setting, selected provider and tuning overrides. |
| Pending turn | Local turn ID, frozen provider and admitted run ID if known. No prompts, responses, event bodies, callback tokens or credentials. |
| Process only | Capabilities, menu tokens, optional history cursors, live draft, tool IDs, last processed sequence, bounded status handles and usage totals by provider since client startup. |

Use one writer, a mode-0700 directory and regular mode-0600 files. Validate file ownership and schema, reject symlinks, flush and fsync a temporary file and replace atomically. Claim a mutating update and persist any pending turn before sending. A duplicate has no side effects. A failed checkpoint blocks dispatch.

On restart a known run ID permits a read-only status check. A pending submission without an ID is uncertain. Never reissue it. Do not infer completion from similar text in a shared transcript.

## 3. Controller and surface vocabulary

Every intent and event carries `chat_id` except process shutdown. Verify it against the authorized private chat. Each persisted user mutation carries a stable `dedup_key`. The table omits these shared fields. Bind picker tokens to the chat, message, action and snapshot revision. Consume each token before dispatch. Reject stale or duplicate actions. Stop is idempotent and bound to the active turn ID. Callback data is at most 64 UTF-8 bytes and contains only an opaque token and action index.

| Intent | Result or behavior |
| --- | --- |
| `GetSnapshot` | `ChatSnapshot` for status and controls. |
| `SelectProvider(provider)`, `SetModel(model)`, `SetEffort(effort)` | Validate against discovery, save, return updated snapshot. |
| `SetMemory(history_turns)`, `SetHistoryBudget(history_budget_bytes)`, `SetHistoryAge(history_age)`, `SetActivity(enabled)` | Each changes one setting. Budget and age are optional advanced controls. Activity is local. |
| `GetUsage` | `UsageSnapshot(last_run, session_totals_by_provider)` for turns observed since client startup. |
| `GetHistory(*, limit=5, before=None)` (optional) | `HistoryPage(exchanges, has_more, next_cursor)` for the served session only. |
| `SubmitPrompt(text)`, `CancelTurn(turn_id)` | Return an opaque local turn ID for an attempted turn, none on duplicate. Cancel returns whether Stop was accepted locally. Never accept a raw run ID from the user. |
| `CheckRunStatus(turn_id)`, `Shutdown(timeout_s=3.0)` | A single lookup returns `StatusCheckResult`. No second terminal event. Shutdown bounds the wait. |

`ChatSnapshot` contains `chat_id`, `revision`, `startup_session`, `default_provider`, `providers`, `settings`, `history_limits`, `selected_provider`, `tuning`, `activity_enabled`, `active_turn_id` and `effective_actions`. A missing provider or turn is `None`. Increment the integer revision on any change that invalidates a menu. Tuning has optional strings `model`, `effort`, `history_age` and optional integers `history_turns`, `history_budget_bytes`. Recheck capabilities, chat and busy state at dispatch.

The persistent keyboard has four rows, omitting unavailable controls and empty rows.

1. CLI choices
2. Model, Effort
3. Memory, Usage
4. Activity, Settings, Help, Hide menu

`/menu` restores the keyboard. `/status` summarizes the current snapshot. Settings is read-only. `/recall` uses `SetMemory` to switch between zero turns and inherited depth. Optional `/history` is command-only.

**Events.** All turn events include `turn_id`. The surface keeps `prompt_ref` locally and associates it with the returned ID before consuming that turn’s events. Register the mapping and release the event consumer in one ordered step to avoid a fast-admission race. State changes emit `StateChanged(chat_id, snapshot)`.

- `TurnStarted(provider, cancellable)` starts the thinking bubble. `TurnAccepted(run_id)` follows a validated 202 exactly once. React to the original prompt once, even with Activity off. A denied reaction never retries the prompt.
- `TurnBusy` or `TurnRejected(reason_code, message)` ends a refused attempt without a receipt. A pre-admission uncertain outcome also has no receipt. Release the slot on every exit.
- `TurnProgress(kind, call_id, name, state, outcome=None)`, `TurnTextDelta(segment_id, delta)`, `TurnTextReplace(segment_id, text)` and `TurnStopping` update only the matching turn.
- `TurnTerminal(outcome, final_text, error_code, error_message, storage_failed, can_check_status)` closes the run once. Outcomes are `completed`, `failed`, `cancelled` or `uncertain`. Ignore late frames and stale callbacks. Report progress through a rolling 12-step timeline with a separate plain answer when tools are shown. Retain the existing lossless 4,000 UTF-16 unit splitter and ambiguous-send policy.

## 4. Discovery and requests

Use the service root on IPv4 loopback in the same network namespace. The unauthenticated `GET /healthz` checks liveness only. All other paths below have one `/api/v1` prefix and exactly one bearer header. Disable redirects and proxies. Keep tokens out of URLs, logs, arguments, state and UI. Fetch `GET /capabilities` at startup, refresh on conflicts and revalidate saved selections before use. Block submission if discovery cannot establish the served session and a usable provider.

| Discovery | Controller decision |
| --- | --- |
| `session`, `provider`, `mode`, `providers.<cli>` | Require standalone mode. Map each CLI key to `ProviderInfo.name` with `installed`, `available`, `reason`, `streaming`, `model_fixed`, `model_allowed`, `model_preferences`, `efforts`, `accounts` and `profiles`. Require both availability flags. Explain unknown reasons generically. Never infer sign-in. |
| `model.fixed`, `model.allowed`, `model.preferences[].model` | Fixed is display-only. For an explicit name require a leading ASCII alphanumeric and up to 199 further ASCII alphanumerics or `._:/@+-`, excluding `..`. A nonempty array permits only its listed values. Null allows validated names with suggestions. An empty array disables overrides. Display the requested choice separately from any terminal model. |
| `efforts` | Use the selected CLI's advertised order, starting with `""`. Service default clears the override. CLI default sends the empty string. Missing or malformed choices disable the control. |
| `limits` | Keep `prompt_bytes` and `body_bytes` for preflight. Map the default and maximum of `history.turns`, `history.budget_bytes` and `history.age_seconds` into `HistoryLimits` fields `turns_default`, `turns_max`, `budget_bytes_default`, `budget_bytes_max`, `age_seconds_default` and `age_seconds_max`. Null age default means no cutoff. |
| `settings`, `management.operations` | Show read-only `HostSettings` for startup profile, local endpoint flag, permissions, tools, capture, MCP injection and idle compaction. Check operation ID, enabled state, verb and expected path before discovery. Never execute server-supplied commands. |
| `GET /accounts`, `GET /profiles` | Fetch only enabled `accounts.list` and `profiles.list` for Settings. These normally have a null group. Filter by provider and advertised choices. Show safe account name/state and profile name/local flag/history defaults. Preparation does not prove login. Pass 1 has no account or profile switching. |

`effective_actions` covers `submit`, `cancel`, `activity`, `cli`, `model`, `effort`, `memory`, `usage` and optional `history` as applicable. Keep all history overrides across provider changes. Clear model and effort. Explain that recalled text from this same session can reach the newly selected provider.

**Submit.** Freeze the chat, startup session, provider, validated settings and turn ID before I/O. Send `POST /runs` as one UTF-8 JSON object with known Content-Length. Require nonblank `prompt` without NUL. Send the selected `provider` for a CLI override. Omission uses the startup provider. **Always omit `conversation_id`**, including after a CLI switch, so the server uses its own startup session. Check the prompt and exact encoded body including escaping against the two limits (65,536 and 131,072 bytes here). Omit unset keys. Never serialize selector nulls.

- Optional string `model` must match the pinned schema and allowed choices. Send `effort` only for an explicit advertised string, including `""`. Keep `account` and `profile` unset in pass 1.
- `history_turns` is an integer 0–64 and `history_budget_bytes` an integer 0–1,048,576 within advertised limits. `history_age` is a positive one-to-nine-digit duration with suffix `s`, `m`, `h` or `d`, or `"0"`. Each zero disables recall while successful exchanges still commit. Clear overrides to inherit. The server defaults here are three pairs and 30,720 rendered bytes.
- Omit both `history` and `store`. The server recalls and commits successful exchanges. Do not resubmit transcript text from the client.

### Optional read-only history

The pinned API supports one request per page on demand. No listing, prefetch, background sync or local transcript copy is needed. Use `GET /sessions/{session}/history?limit=5` with the validated, path-encoded `capabilities.session` only. Never take a name from a command or callback. Require the response's `conversation_id` to match before displaying anything.

Start with the newest page. Show `exchanges` oldest first within the page, using `completed_at`, `prompt` and `response` as plain text. When `has_more`, bind the opaque `next_cursor` to the current menu and URL-encode it as `before` for the next request. Bound the preview to 4,000 UTF-16 units. The API can return 256 KiB of compact exchanges or one larger exchange up to 4 MiB. The optional view never gates submission or recovery.

## 5. Turn lifecycle and recovery

**The new adapter implements both held fixes from the outset.** Decode HTTP status and `error.code` together. A 409 busy is a declined request. A submit 503 is uncertain because the eight-second startup deadline can race a lock release. There is no submission deduplication at the server. Never automatically repeat a lost request.

1. Set a submit timeout longer than the server's eight-second startup window. Admit only HTTP 202 with a valid 32-character lowercase hex `run_id` and running status. Save the handle before reporting acceptance. Stop before send ends locally. If Stop races admission, cancel once when the handle arrives. If no handle comes back, the client cannot prove cancellation.
2. Follow `GET /runs/{id}/events?after=0` with `Accept: text/event-stream`. Parse complete UTF-8 SSE records, ignore keepalives and dispatch JSON `type`. Validate run ID, frozen provider and matching decimal SSE ID and integer `sequence` starting at 1. Ignore duplicates, never apply a gap, and advance only after processing.
3. `run.started` marks input. Append `assistant.delta.text`, replace the segment on `assistant.message.text`, and start the next segment after a tool starts. Match `tool.started` and `tool.completed` by `call_id` when supplied. Tool name is optional. Pass optional outcome to the controller. Telegram displays only tool names and states. A tool outcome never determines turn success.
4. Resume a dropped stream after the last processed sequence. On an early EOF, mismatch, gap or 410, read `GET /runs/{id}`. Validate both outer ID and the nested terminal event. For an active run, use bounded backoff and resume a recoverable stream or poll after expired replay. Bound consecutive transport failures, never the number of healthy running polls. The server caches four jobs across its scope, with 512 events or 4 MiB per job. Eviction or restart can make lookup impossible.
5. Stop uses empty-body `POST /runs/{id}/cancel`. On 202 or 409 `finished`, fetch the authoritative result. A broken cancel reply also leaves the reader responsible. Closing SSE never cancels. A single terminal gate arbitrates competing GET and SSE responses. A completed commit wins a late Stop.
6. Replace drafts with `run.completed.response`. On `run.failed`, discard streamed text and show a safe error. For `storage_failed`, warn and retain only an explicit terminal response if supplied. On `run.cancelled`, mark any local partial stopped. Neither failure nor cancellation creates a successful exchange. Uncertain outcomes with a known handle allow Check status. Without one, suggest inspecting the workspace or shared transcript before any manual repeat.
7. Count each terminal run ID once under its frozen provider, including late recovery. Show the last run and per-CLI token totals observed for this session since client start. CLI-only turns and older transcript entries do not contribute. Use finite numeric counters, preserve vendor names and mark `usage_is_incomplete`. Missing values are unknown. Show actual model, duration and recall metadata only when reported. Never confuse vendor session IDs with the served session or run ID.

| Response | Controller action |
| --- | --- |
| 400, 405, 415, 422 | Correct invalid input, method, encoding or profile. On `invalid_cursor` invite the operator to reopen `/history` at the newest page. No retry loop. |
| 401, 403 | Stop retries immediately. Report authentication failure or denied capability safely. Fatal startup discovery exits 2. After admission, preserve the handle and report uncertainty if the result cannot be observed. |
| 404 | On history, indicate no saved exchanges yet. On missing profile refresh discovery. On a missing job report uncertainty, retaining a known handle for Check status. |
| 409 | `busy` on submit emits TurnBusy without receipt. A busy history read can be tried later. `finished` on cancel triggers GET. Refresh on `model_fixed`, `provider_unavailable`, `account_missing` or `account_conflict`. Do not silently drop a selector and retry. |
| 410 | Replay expired. Recover through the same job's GET result. |
| 413 | Distinguish prompt bytes, encoded body and oversized exchange. Report the affected bound. Do not silently truncate or resubmit. |
| 500, 503, timeout or malformed success | Submit may have run. Emit uncertain without receipt or Check status if there is no validated handle. For reads, report availability separately, including `history_unavailable`. |

### Deferred, operator decision

Account preparation and sign-in status, probes, registry and native MCP operations, logs, and host requests for login, interactive launch or native sessions remain outside this build even when `--manage` enables them. No privileged buttons, management jobs, consent or credential input. The read-only account and profile discovery above is the only related feature in pass 1.

## 6. Archive inventory and reuse decisions

All 71 paths at `archive/rich-standalone` (`b33161b`) are accounted for below. **CHERRY-PICK as is** means use the indicated logic unchanged, keeping the copy already on lean when present. **REWRITE simpler** means extract only the stated behavior into the new client. **DROP** means leave the archive copy behind. None of these decisions remove or patch the pinned fixed client.

| Archive paths | Decision | Reason |
| --- | --- | --- |
| `.gitignore`, `pyproject.toml`, `h_ui/surfaces/__init__.py`, `tests/__init__.py`, `tools/__init__.py` | CHERRY-PICK as is | Already on lean. Package discovery and stdlib-only installation cover the new module. |
| `h_ui/__init__.py`, `h_ui/surfaces/telegram/__init__.py` | DROP | Keep lean imports. Archived exports load unrelated symbols. |
| `h_ui/surfaces/telegram/api.py`, `h_ui/surfaces/telegram/access.py`, `h_ui/surfaces/telegram/bubble.py` | CHERRY-PICK as is | Retain lean behavior for polling, access, UTF-16 splitting, receipt, Activity and Stop. |
| `h_ui/surfaces/telegram/keyboard.py` | REWRITE simpler | Keep lean nonce and slash parser. Take the seven-item inline pager and compact action indexing. Rebuild the four-row reply keyboard and formatters. |
| `h_ui/surfaces/telegram/__main__.py`, `h_ui/surfaces/telegram/surface.py` | REWRITE simpler | New full entry and one-owner dispatch. Preserve isolated rendering and stale-menu checks without office workers. |
| `h_ui/adapters/_http.py`, `h_ui/adapters/agent_v1.py` | REWRITE simpler | One loopback adapter. Reuse complete-frame parsing and identity checks. Replace old busy, timeout, cancellation, and capability handling. Use the startup session throughout. |
| `h_ui/adapters/__init__.py`, `h_ui/core/__init__.py`, `h_ui/core/backend.py` | DROP | No cross-backend package facade, protocols or adapter registry. |
| `h_ui/core/controller.py`, `h_ui/core/models.py` | REWRITE simpler | One turn slot, typed snapshot and small intent/event set. No target graph, routing or mailbox observers. |
| `h_ui/core/state.py` | DROP | Use lean atomic deduplication and preference storage with minimal pending turn metadata. |
| `h_ui/core/tuning.py` | REWRITE simpler | Keep omission rules and validate saved choices against refreshed capabilities. |
| `h_ui/core/usage.py` | REWRITE simpler | Reuse numeric counter traversal. Group observed totals by CLI and deduplicate late results. |
| `h_ui/config.py` | DROP | Old multi-backend file schema conflicts with the host's environment handoff. |
| `h_ui/surfaces/telegram_fixed/config.py` | CHERRY-PICK as is | Reuse the lean environment validator, including private chat and loopback checks. Keep separate state namespaces. |
| `h_ui/surfaces/telegram_fixed/__init__.py`, `h_ui/surfaces/telegram_fixed/__main__.py`, `h_ui/surfaces/telegram_fixed/adapter.py`, `h_ui/surfaces/telegram_fixed/surface.py` | DROP | Leave archive copies behind. The newer fixed launcher stays intact. Use its flow as a reference without running a second poller or nesting adapters. |
| `h_ui/adapters/_mesh_discovery.py`, `h_ui/adapters/_mesh_membership.py`, `h_ui/adapters/_mesh_reads.py`, `h_ui/adapters/mesh_v2.py`, `h_ui/core/office.py` | DROP | Different backend and lifecycle. No office imports or actions. |
| `h_ui/surfaces/telegram_office/__init__.py`, `h_ui/surfaces/telegram_office/__main__.py`, `h_ui/surfaces/telegram_office/config.py`, `h_ui/surfaces/telegram_office/runner.py` | DROP | No office entry point or credentials. |
| `tools/run_tests.py`, `tests/test_run_tests.py`, `tests/test_telegram_access.py`, `tests/test_telegram_api.py`, `tests/test_telegram_bubble.py` | CHERRY-PICK as is | Lean already tests shared behavior and reports collected and passed counts. |
| `tools/demo_telegram_fixed.py`, `tests/test_telegram_fixed.py` | DROP | Preserve current lean demo and Tier 1 tests. Do not roll back to the archived expectations. |
| `tests/test_agent_availability.py`, `tests/test_core.py`, `tests/test_tuning_usage.py`, `tests/test_telegram_keyboard.py` | REWRITE simpler | Retain provider, private-chat access, usage, omission and compact picker cases against the smaller boundary. |
| `tests/test_live.py`, `tests/test_telegram_surface_live.py` | REWRITE simpler | Replace archived endpoints and inference assumptions with the pinned installed server, scripted vendors and loopback Bot API. |
| `tests/test_config.py` | DROP | Tests the retired file format. Keep the lean environment validation tests. |
| `tests/test_mesh_discovery.py`, `tests/test_office_membership.py`, `tests/test_office_read.py`, `tests/test_office_writes.py`, `tests/test_telegram_hire_retire.py`, `tests/test_telegram_office.py`, `tests/test_telegram_office_writes.py` | DROP | No office discovery, mutations, membership or lab tests. |
| `docs/HLD.md`, `docs/TELEGRAM-FIXED.md` | DROP | Keep the current lean baseline docs until the separate launcher handoff. |
| `docs/telegram-feature-inventory.md`, `docs/telegram-parity.md` | REWRITE simpler | Extract proven standalone behaviors into the companion UI design and acceptance cases. |
| `docs/ACTIONS.md`, `docs/CONTRACT-surface.md`, `docs/CONTRACT.md`, `docs/POC.md`, `docs/REPO-LAYOUT.md`, `docs/TELEGRAM-OFFICE.md`, `docs/backend-differences.md`, `docs/telegram-surface-notes.md` | DROP | Superseded multi-product proposals. The pinned service guide defines the wire contract. |

## 7. Verification plan for implementation

Use only the scripted vendor executables in h-agent's [installed-launcher fixture](https://github.com/h-network/h-agent/blob/6507f4a3b5b0eba521eead2bf24fde7a04b3c8ff/tests/ci/serve_contract_test.py) at the pinned revision, a disposable HOME and workspace, isolated PATH and loopback Bot API. No real inference, account login, external Telegram or management calls.

- Check all four scripted CLIs and recorded arguments. Prove every submit omits `conversation_id`, CLI changes keep the startup transcript and recall settings, fixed models are omitted, native effort differs from inheritance, zero recall still commits, and encoded size limits include escaping.
- Seed the shared transcript via the scripted CLI. Verify no session listing or management calls. If history is enabled, verify only the startup path, one request per page, cursor encoding and rejection of mismatched responses. Exercise the four keyboard rows, stale actions, double taps, restart deduplication and failed checkpoints.
- Exercise 409 busy versus finished, ambiguous 503 with and without a later commit, disconnect and resume, expired replay, 404 eviction, mismatched identities, denied credentials, storage failure, late Stop and incomplete usage. Assert one submission, at most one receipt, one final outcome and no double accounting.
- Run `python -m tools.run_tests` and report both counts. Verify isolated package import and the existing fixed demo separately. The design phase adds no implementation or live-service requirement.
