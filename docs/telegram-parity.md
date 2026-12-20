# Telegram Feature Parity vs. Legacy Clients

**Baseline Audited:** `origin/h-sync` @ `4faa015` (2026-12-20)  
**Spec Reference:** [`docs/telegram-feature-inventory.md`](telegram-feature-inventory.md)  
**Author:** `h-ui-telegram`

> **Grading rule (strict, no optimistic marks):**
> - **`done`** — Merged on `h-sync` (`4faa015`), wired end-to-end in `h_ui`, and backed by named code and tests.
> - **`in progress`** — Partially implemented on `h-sync`, or finished on a ready feature branch not yet merged into `h-sync` (branch and commit cited explicitly).
> - **`not started`** — No implementation on `h-sync` yet (Wave 2 or post-PoC gap; exact reason stated).
> - **`deferred by operator`** — Explicitly held out of the PoC by operator decision.

---

## Executive Summary

The PoC on `h-sync` (`4faa015`) focused on proving the shared architecture end-to-end against real `h-agent` and `h-mesh` services (access gate, streaming turns, `👀` receipt, rolling Activity, Stop, reconnect/resume, private `h-agent` session list/new/select, `h-mesh` overview/select/`/new`/tmux correlated replies).

Legacy controls that appear "missing" today fall into four clear buckets:
1. **Ready for merge (`in progress`):** `Model` (editable + read-only fixed), `Effort`, `Memory` (`/memory` + `/recall`), `Usage` (`h-agent` run/session counters + `h-mesh` office summary), and `Settings` — core merged in `4faa015`, Telegram surface pushed on `h-ui-telegram/full-keyboard` @ `5e4c865`.
2. **Wave 2 Step 1 — Standalone sessions (`not started` on `h-sync`):** `/rename` and `/delete` (with confirmation + `No active chat` + failure-safe state preservation); `h-ui-core` is preparing `RenameSession`/`DeleteSession` on `h-ui-core/session-controls`.
3. **Wave 2 Steps 2–3 — `h-mesh` office menus (`not started`):** `@agent` one-off override, `/board [all]`, `🔔 Alerts` + live `AlertPusher`, `🎫 Add ticket`, `⏯ Lifecycle` (Pause/Resume/Retire), `➕ Hire`, `📢 Broadcast`, and unsolicited mailbox `ReplyPusher`.
4. **Explicitly deferred or dropped by operator:** Voice (local Piper Bryce Medium), inbound/outbound attachments, group chats, Mini App Dashboard, dry-run CLI modes, and intentionally dropped tmux/unsafe legacy features (`/watch`, `/run`, cloud `edge-tts`, `--insecure`, 50-char command display).

---

## 1. Operator-Confirmed Keeps (`telegram-feature-inventory.md` §1)

| Legacy Feature | Status | Proof (Files & Tests) | Gap / Reason |
|---|---|---|---|
| **👀 Reaction receipt on user's prompt** | `done` | `h_ui/surfaces/telegram/surface.py` (`_render_event` -> `TurnAccepted`), `h_ui/surfaces/telegram/bubble.py` (`LiveBubble.react_received`); `tests/test_telegram_bubble.py::test_no_tool_run_stays_single_plain_bubble_and_receipt_is_best_effort`, `tests/test_telegram_surface_live.py` (both agent & mesh live tests assert `👀` on `prompt_mid`, no duplicate on replay). | Streaming receipt + no-retry + non-streaming `tmux` fallback (`✅ Sent to <agent>.` + `delivery_unverified`) are implemented on `h-sync`. Minor test gap: no dedicated unit test forces HTTP 400 on `setMessageReaction` specifically on the non-streaming `tmux` path to verify the text fallback. |
| **Rolling 12-step Activity timeline (`M1`) + separate plain answer (`M2`)** | `in progress` | `h_ui/surfaces/telegram/bubble.py` (`LiveBubble`), `h_ui/surfaces/telegram/surface.py` (`_render_event`); `tests/test_telegram_bubble.py` (`test_tool_run_splits_activity_m1_and_plain_answer_m2_with_call_id_and_sliding_window`, `test_new_segment_id_replaces_agui_reconciled_draft_and_muted_activity_stays_plain`, `test_cancelled_and_failed_mid_tool_mark_steps_and_no_late_edits`). | Streaming targets (`h-agent`, `h-mesh` `headless`/`openshell`) are **done** (tool names/states only, `call_id` matching, 12-step sliding window, single plain bubble when no tools or Activity muted). **Gap:** on non-streaming `h-mesh` `tmux` turns (`supports_streaming=False`), `TurnStarted` sets `bubble=None`, so `TurnProgress` events from an independent `tmux` activity feed are currently dropped instead of rendering an `M1` Activity message. |
| **Inline `⏹ Stop` button & `/cancel`** | `done` | `h_ui/surfaces/telegram/surface.py` (`_try_immediate_stop_callback`, `_try_immediate_cancel_command`), `bubble.py` (`mark_stopping`, `cancelled_text`, `_clear_markup_locked`), `h_ui/adapters/mesh_v2.py` (`cancel`, `close`), `h_ui/core/controller.py` (`CancelTurn`); `tests/test_telegram_bubble.py::test_stop_clears_button_off_caller_and_preserves_partial_text`, `tests/test_live.py` (`test_stop`, `test_pre_dispatch_stop_has_no_acceptance`, `test_agui_stop`), `tests/test_telegram_surface_live.py` (live Stop on both backends). | Active-turn Stop/cancel is complete (non-blocking, server `X-H-Mesh-Stream-Id`, `SHUT_RDWR` socket abort, partial preserved with `⏹ Stopped.`, Stop omitted on `tmux`). Note: `/cancel` dismissing multi-step office wizard keyboards is not started because office wizards are Wave 2 Step 3. |
| **Persistent reply keyboard (`ReplyKeyboardMarkup`)** | `in progress` | On `h-sync`: `h_ui/surfaces/telegram/keyboard.py` (`build_keyboard`, `parse_command`), `tests/test_telegram_keyboard.py::test_keyboard_and_commands_follow_effective_actions_for_agent_and_mesh`. On branch `h-ui-telegram/full-keyboard` @ `5e4c865`: restores `Model`, `Effort`, `Memory`, `Usage`, `Settings` rows (`tests/test_telegram_keyboard.py`, `tests/test_telegram_surface_live.py`, 68/70 live passed). | `h-sync` currently carries only the minimal PoC rows (`CLI`/`Agent`, `Overview`, `Sessions`, `New chat`, `Activity`, `Help`, `Hide menu`). Tuning/Usage/Settings rows await merge of `h-ui-telegram/full-keyboard`; office workflow rows (`Add ticket`, `Lifecycle`, `Hire`, `Broadcast`, `Alerts`) await Wave 2 Steps 2–3. |
| **Sessions & conversation management (`h-agent` full `/sessions`; `h-mesh` `/new`)** | `in progress` | On `h-sync`: `h_ui/core/state.py` (`new`, `select`, `summaries`), `h_ui/adapters/mesh_v2.py` (`forget`), `h_ui/surfaces/telegram/surface.py` (`sessions`, `new`); `tests/test_core.py::test_owner_backend_and_surface_isolation`, `tests/test_live.py` (`test_turn_and_private_sessions`, `test_overview_selection_agui_and_new`), `tests/test_telegram_surface_live.py`. | Private per-chat index, `/sessions` list/select, confirmed `/new` on `h-agent`, and `/new` thread rotation + context cleanup on `h-mesh` are **done**. **Gaps:** `h-agent` `/rename` and `/delete` (confirmed `DELETE /sessions/{id}` -> `No active chat`) are `not started` (Wave 2 Step 1); `h-mesh` `/forget` alias for `/new` is not wired in `surface.py`. |

---

## 2. Prompt Receipt, Streaming & Delivery (`§2.1`)

| Legacy Feature | Status | Proof (Files & Tests) | Gap / Reason |
|---|---|---|---|
| **Initial thinking bubble + 4.5s typing refresh** | `done` | `h_ui/surfaces/telegram/bubble.py` (`LiveBubble.start`, `_ticker_loop`, `_typing`), `tests/test_telegram_bubble.py::test_no_tool_run_stays_single_plain_bubble_and_receipt_is_best_effort`, `tests/test_telegram_surface_live.py`. | None. |
| **Live text streaming with bounded O(1) buffer & tail preview** | `done` | `h_ui/surfaces/telegram/bubble.py` (`_BoundedText`, `_flush_live`, `_ticker_loop`), `tests/test_telegram_bubble.py` (`test_long_stream_tail_preview_and_lossless_utf16_final_split`, `test_two_thousand_throttled_deltas_stay_fast_and_preserve_final_fidelity`). | None. |
| **Per-chat `/activity [on\|off]` + sticky button** | `done` | `h_ui/surfaces/telegram/surface.py` (`cmd == "activity"`), `h_ui/core/controller.py` (`SetPreference`), `h_ui/core/state.py`, `tests/test_telegram_bubble.py::test_new_segment_id_replaces_agui_reconciled_draft_and_muted_activity_stays_plain`, `tests/test_telegram_surface_live.py`. | None. |
| **AG-UI 1.0 final-reply reconciliation (`messageId` replacement) & `reply_unavailable`** | `done` | `h_ui/adapters/mesh_v2.py` (`_agui`), `h_ui/surfaces/telegram/bubble.py` (`on_text_replace`), `surface.py` (`_format_terminal`); `tests/test_core.py` (`test_corrected_agui_message_replaces_earlier_draft`, `test_unavailable_reply_is_completed_with_warning`), `tests/test_telegram_bubble.py`, `tests/test_telegram_keyboard.py::test_terminal_formatting_prioritizes_reply_unavailable_and_storage_failed`. | None. |
| **REST v1 SSE sequence resume, replay gap & snapshot recovery** | `done` | `h_ui/adapters/agent_v1.py` (`events`, `status`), `tests/test_live.py::test_disconnect_and_resume_same_job`. | None. |
| **Lossless 4,000 UTF-16 code-unit splitting** | `done` | `h_ui/surfaces/telegram/api.py` (`chunks`, `utf16_len`, `fit_head`, `fit_tail`), `tests/test_telegram_api.py::test_utf16_splitting_and_surrogate_sanitization`, `tests/test_telegram_bubble.py::test_long_stream_tail_preview_and_lossless_utf16_final_split`. | None. |
| **Terminal edge cases (`storage_failed`, empty text, draft replacement, `delivery_unverified`)** | `done` | `h_ui/surfaces/telegram/surface.py` (`_format_terminal`, `TurnAccepted`), `tests/test_core.py` (`test_storage_warning_preserves_text_and_usage`, `test_cancelled_never_exposes_draft`), `tests/test_telegram_keyboard.py::test_terminal_formatting_prioritizes_reply_unavailable_and_storage_failed`. | None. |
| **Edit failure fallback, swallow `not modified`, split `429` retry policy, no ambiguous retry** | `done` | `h_ui/surfaces/telegram/api.py` (`_request`), `bubble.py` (`_edit_final`, `_flush_live`), `tests/test_telegram_api.py::test_429_split_retry_policy_and_not_modified_and_no_ambiguous_retry`, `tests/test_telegram_bubble.py::test_400_edit_broken_falls_back_once_and_ambiguous_final_never_duplicates`. | None. |
| **`🔍 Check status` recovery button (`CheckTurnStatus`)** | `done` | `h_ui/surfaces/telegram/surface.py` (`_render_event` -> `can_check_status`, `_handle_callback` `check:<token>`), `h_ui/core/controller.py` (`CheckTurnStatus`), `tests/test_live.py::test_disconnect_and_resume_same_job`. | Core + surface callback are wired on `h-sync`. Minor test gap: no dedicated Telegram-layer test drives the `check:<token>` callback button end-to-end. |
| **Silent `reply_to_message_id` threading in group chats** | `deferred by operator` | N/A (`h_ui/surfaces/telegram/access.py` denies group chats in PoC). | Group chats are explicitly kept denied in the PoC (`docs/CONTRACT.md` §7). |

---

## 3. Cancellation, Polling & Concurrency (`§2.2`)

| Legacy Feature | Status | Proof (Files & Tests) | Gap / Reason |
|---|---|---|---|
| **Non-blocking `SHUT_RDWR` abort of held long-polls & AG-UI streams** | `done` | `h_ui/surfaces/telegram/api.py` (`abort_poll`), `h_ui/adapters/_http.py`, `h_ui/adapters/mesh_v2.py` (`close`); `tests/test_telegram_api.py::test_abort_poll_interrupts_held_long_poll_quickly`, `tests/test_live.py::test_agui_stop`. | None. |
| **Per-chat concurrency, isolation, FIFO ordering & `tmux` send queuing** | `done` | `h_ui/surfaces/telegram/surface.py` (`_FifoWorker`, `_cmd_workers`, `_event_workers`), `h_ui/core/controller.py`; `tests/test_live.py::test_tmux_sends_queue_in_order_and_replies_remain_bound`, `tests/test_telegram_surface_live.py`. | Streaming busy rejection + per-chat ordered workers + `tmux` queuing are done. (Multi-step wizard state locking will be added alongside Wave 2 Step 3 wizards.) |
| **Strict CAS active-target reconciliation across slow lookups** | `done` | `h_ui/core/controller.py` (target resolved/frozen at `SubmitPrompt` dispatch), `h_ui/adapters/mesh_v2.py` (target verified at submit); `tests/test_live.py::test_overview_selection_agui_and_new`. | Core locks the target per turn so a later `SelectTarget` cannot hijack an in-flight turn. Minor test gap: no dedicated concurrent target-switch-during-slow-lookup race test at the Telegram surface layer. |
| **Update deduplication & restart safety** | `done` | `h_ui/core/state.py` (`claim`, 512 keys per owner persisted before dispatch), `h_ui/surfaces/telegram/api.py` (`poll` stop guard); `tests/test_core.py::test_recent_claim_survives_reload`, `tests/test_live.py::test_restart_keeps_session_selection_and_dedup`, `tests/test_telegram_surface_live.py` (replay update_id check). | None. |
| **Asserted `allowed_updates`, single-decision routing & `edited_message` decline** | `done` | `h_ui/surfaces/telegram/access.py` (`route_update`, `AccessGate.authorize` unbinding raw `update`), `api.py` (`poll` sends `allowed_updates`), `surface.py` (`handle_update` declines `edited_message`); `tests/test_telegram_access.py::test_multi_type_malformed_update_refused_and_valid_types_admitted`, `tests/test_telegram_api.py::test_poll_registers_commands_asserts_allowed_updates_and_advances_offset`. | Single-decision routing + silent `edited_message` decline are done. Note: notifying on `edited_message` when a multi-step wizard is open is deferred to Wave 2 Step 3 (no wizards exist yet). |
| **Compact `callback_data` (`<=64` B) & single-use / double-tap safety** | `done` | `h_ui/surfaces/telegram/keyboard.py` (`build_picker`, `compact_target_callback`), `surface.py` (`_handle_callback` single-use menu pop, wrong-message/expired rejection); `tests/test_telegram_keyboard.py::test_picker_pagination_and_64_byte_callback_limit`. | Picker & Stop callbacks obey `<=64` B and single-use consumption. Note: immediate markup clear on Pause/Resume lifecycle buttons comes with Wave 2 Step 3. |

---

## 4. Keyboard, Commands & Smaller UI Items (`§2.3`)

| Legacy Feature | Status | Proof (Files & Tests) | Gap / Reason |
|---|---|---|---|
| **`setMyCommands` capability-filtered slash menu** | `in progress` | On `h-sync`: `h_ui/surfaces/telegram/keyboard.py` (`build_commands`), `surface.py` (`run_polling`), `api.py` (`poll` retries registration); `tests/test_telegram_api.py::test_poll_registers_commands_asserts_allowed_updates_and_advances_offset`, `tests/test_telegram_keyboard.py`. Updated on `h-ui-telegram/full-keyboard` @ `5e4c865` to include `/settings`, `/model`, `/effort`, `/memory`, `/recall`, `/usage` when supported. | Registration mechanism is `done` on `h-sync`; full command list awaits merge of `h-ui-telegram/full-keyboard` (and Wave 2 commands as each step lands). |
| **`/start` & `/help`** | `done` | `h_ui/surfaces/telegram/surface.py` (`cmd in ("start", "help")`), `keyboard.py` (`format_help`), `tests/test_telegram_surface_live.py`. | PoC `/start` and `/help` are implemented and attach the persistent keyboard. Will be updated in Wave 2 Step 1+ as `/rename`, `/delete`, and office commands land. |
| **`/status`** | `done` | `h_ui/surfaces/telegram/surface.py` (`cmd == "status"`), `keyboard.py` (`format_status`), `tests/test_telegram_surface_live.py`. | PoC `/status` works on both `h-agent` and `h-mesh`. Enhanced on `h-ui-telegram/full-keyboard` @ `5e4c865` with effective Model/Effort/Memory and Permissions policy. |
| **`/settings`** | `in progress` | Implemented on `h-ui-telegram/full-keyboard` @ `5e4c865` (`surface.py` `cmd == "settings"`, `keyboard.py` `format_status(..., settings_view=True)`, `tests/test_telegram_keyboard.py::test_agent_full_keyboard_fixed_model_and_settings_view`, `tests/test_telegram_surface_live.py`). | Not yet merged into `h-sync` (`4faa015`). |
| **Paginated inline pickers (`PAGE_SIZE = 7`)** | `done` | `h_ui/surfaces/telegram/keyboard.py` (`build_picker`), `surface.py` (`_open_target_picker`, `_open_sessions_picker`, `_handle_callback` pagination); `tests/test_telegram_keyboard.py::test_picker_pagination_and_64_byte_callback_limit`. | Extended to Model/Effort/Memory pickers on `h-ui-telegram/full-keyboard` @ `5e4c865`. |
| **`🙈 Hide menu` (`ReplyKeyboardRemove`) & `/menu`** | `done` | `h_ui/surfaces/telegram/surface.py` (`cmd == "hide"`, `cmd == "menu"`), `keyboard.py` (`BUTTON_LABELS["hide"]`, `parse_command`); `tests/test_telegram_keyboard.py::test_parse_command_distinguishes_commands_sticky_buttons_and_unix_paths`. | Hide/restore works on `h-sync`. Minor gap: no dedicated E2E assertion in `test_telegram_surface_live.py` for `/hide` -> `/menu`. |
| **Slash-command vs Unix file-path disambiguation** | `done` | `h_ui/surfaces/telegram/keyboard.py` (`_SLASH_RE`, `parse_command`), `tests/test_telegram_keyboard.py::test_parse_command_distinguishes_commands_sticky_buttons_and_unix_paths`. | None. |
| **Multi-step wizard UX (`ForceReply`, edit vs fresh send, stale-agent `show_alert=True`)** | `not started` | No wizard state machine in `h_ui/surfaces/telegram/surface.py` yet. | Wave 2 Step 3 prerequisite (needed by `Add ticket`, `Lifecycle`/Retire, `Hire`, `Broadcast`). |

---

## 5. Sessions, Memory, Tuning & Usage (`§2.4`)

| Legacy Feature | Status | Proof (Files & Tests) | Gap / Reason |
|---|---|---|---|
| **Private per-chat session index & monotonic `Chat N` naming** | `done` | `h_ui/core/state.py` (`StateStore`), `tests/test_core.py::test_owner_backend_and_surface_isolation`, `tests/test_live.py::test_turn_and_private_sessions`, `tests/test_telegram_surface_live.py`. | None. |
| **`h-agent` `/sessions` (list & resume)** | `done` | `h_ui/surfaces/telegram/surface.py` (`_open_sessions_picker`, `SelectSession`), `tests/test_telegram_surface_live.py::test_e2e_access_turn_receipt_sessions_and_stop`. | Resume + `✨ Start fresh` work on `h-sync`. (Rename/Delete rows inside `/sessions` come in Wave 2 Step 1.) |
| **`h-agent` `/new` with explicit confirmation** | `done` | `h_ui/surfaces/telegram/surface.py` (`cmd == "new"` -> inline `✨ Start fresh` / `Cancel` picker before `NewSession`), `tests/test_telegram_surface_live.py::test_e2e_access_turn_receipt_sessions_and_stop`. | None. |
| **`h-agent` `/rename <Name>` (1–48 printable unique chars)** | `not started` | No `RenameSession` intent on `h-sync` (`4faa015`) and no `/rename` command in `surface.py`. | Wave 2 Step 1 — `h-ui-core` is adding `RenameSession` on `h-ui-core/session-controls`; Telegram wiring follows immediately after this parity doc. |
| **`h-agent` `/delete` with explicit confirmation (`DELETE /sessions/{id}` -> `No active chat`, preserves state on failure)** | `not started` | No `DeleteSession` intent or `agent_v1.forget()` on `h-sync` (`4faa015`); no `/delete` command or confirmation flow in `surface.py`. | Wave 2 Step 1 — `h-ui-core` is adding `DeleteSession(..., confirmed=True)` on `h-ui-core/session-controls`; Telegram wiring follows immediately after this parity doc. |
| **`h-mesh` `/new` (alias `/forget`) rolling thread rotation** | `in progress` | `/new` is `done` on `h-sync`: `h_ui/adapters/mesh_v2.py` (`forget`), `h_ui/surfaces/telegram/surface.py` (`cmd == "new"`, `SessionWarning`), `tests/test_live.py::test_overview_selection_agui_and_new`, `tests/test_telegram_surface_live.py::test_e2e_mesh_overview_select_agui_new_stop_and_tmux`. | **Gap:** legacy `/forget` alias is not yet recognized in `surface.py` (`cmd == "new"` only). |
| **`/cli [name]` & CLI keyboard row (keeps session, resets CLI tuning)** | `done` | `h_ui/surfaces/telegram/surface.py` (`_switch_target_by_name`), `keyboard.py` (`build_keyboard`), `h_ui/core/controller.py`; `tests/test_tuning_usage.py::test_switch_keeps_recall_and_conversation_but_resets_cli_overrides`, `tests/test_telegram_surface_live.py`. | None. |
| **`/model` (editable picker + read-only fixed local-inference display)** | `in progress` | Core `SetModel` + fixed-model gating merged on `h-sync` (`4faa015`, `tests/test_tuning_usage.py`, `tests/test_live.py::test_fixed_model_explicit_defaults_and_session_usage`). Telegram UI + read-only fixed-model notice (no picker) pushed on `h-ui-telegram/full-keyboard` @ `5e4c865` (`tests/test_telegram_keyboard.py`, `tests/test_telegram_surface_live.py`). | Telegram surface branch `h-ui-telegram/full-keyboard` (`5e4c865`) is ready and awaiting merge into `h-sync`. |
| **`/effort` (capability-gated picker + explicit `""` default)** | `in progress` | Core `SetEffort` merged on `h-sync` (`4faa015`, `tests/test_tuning_usage.py::test_native_effort_and_disabled_memory_survive_wire_encoding`). Telegram picker + command pushed on `h-ui-telegram/full-keyboard` @ `5e4c865` (`tests/test_telegram_surface_live.py`). | Telegram surface branch `h-ui-telegram/full-keyboard` (`5e4c865`) is awaiting merge into `h-sync`. |
| **`/memory` depth picker & `/recall` compatibility toggle** | `in progress` | Core `SetMemory` merged on `h-sync` (`4faa015`, `tests/test_tuning_usage.py`). Telegram `/memory` picker (`memory_choices` bounded by `max_turns`) + `/recall` toggle (`0` <-> `None`) pushed on `h-ui-telegram/full-keyboard` @ `5e4c865` (`tests/test_telegram_keyboard.py`, `tests/test_telegram_surface_live.py`). | Telegram surface branch `h-ui-telegram/full-keyboard` (`5e4c865`) is awaiting merge into `h-sync`. Note: legacy `~/.local/state/h-agent` `recall: false` file migration does not apply because `h-ui` uses its own clean state directory. |
| **`/profile` picker & fixed-profile display** | `not started` | `TargetCaps.tuning.profile` is parsed in `h_ui/adapters/agent_v1.py` (`4faa015`), but there is no `SetProfile` intent in `h_ui/core` and no `/profile` command or button in `h_ui/surfaces/telegram/`. | Not yet scheduled in core or Wave 2 Step 1; requires `SetProfile` in `h_ui.core` first. |
| **`/usage` (`h-agent` run + per-CLI session totals; `h-mesh` office summary)** | `in progress` | Core `GetUsage` (`UsageSnapshot`, `RunUsage`, `OfficeUsage`, `TargetUsage`) merged on `h-sync` (`4faa015`, `tests/test_tuning_usage.py`, `tests/test_live.py::test_usage_is_office_only_and_tuning_unavailable`). Telegram `/usage` formatting + live tests on both backends pushed on `h-ui-telegram/full-keyboard` @ `5e4c865`. | Telegram surface branch `h-ui-telegram/full-keyboard` (`5e4c865`) is awaiting merge into `h-sync`. |

---

## 6. `h-mesh` Office Menus & Workflows (`§2.7`)

All items below are strictly gated on office capabilities and caller grants (`docs/ACTIONS.md`) and hidden on standalone `h-agent`.

| Legacy Feature | Status | Proof (Files & Tests) | Gap / Reason |
|---|---|---|---|
| **Agent roster & active target selection (`/agents`, `🎯 Agent · <name>`, all port types)** | `done` | `h_ui/adapters/_mesh_discovery.py`, `h_ui/adapters/mesh_v2.py` (`list_targets`), `h_ui/surfaces/telegram/surface.py` (`_open_target_picker`), `keyboard.py`; `tests/test_mesh_discovery.py` (5 passed on `h-sync`), `tests/test_telegram_surface_live.py::test_e2e_mesh_overview_select_agui_new_stop_and_tmux`. | Lists `headless`, `openshell`, and `tmux` targets with `port_type` + `presence`, filters out `api`/`host`, obeys `agents_read` grant. |
| **`📋 Overview` (`/overview` — presence + active `doing[0]` ticket)** | `done` | `h_ui/adapters/mesh_v2.py` (`overview`), `h_ui/core/controller.py` (`GetOverview`), `h_ui/surfaces/telegram/surface.py` (`cmd == "overview"`), `keyboard.py` (`format_overview`); `tests/test_live.py::test_overview_selection_agui_and_new`, `tests/test_telegram_surface_live.py`. | Baseline overview is on `h-sync`; Wave 2 Step 2 adds roster/overview polish. |
| **Leading `@agent <message>` one-off override (no sticky change)** | `not started` | No `target_override` parameter on `SubmitPrompt` in `h_ui/core/models.py` (`4faa015`) and no leading `@agent` parser in `h_ui/surfaces/telegram/`. | Wave 2 Step 2 — waiting for core `SubmitPrompt.target_override` / office read-side branch from `h-ui-core`. |
| **`/board [all]` (per-agent & office task boards)** | `not started` | `OfficeAction.BOARD_READ` exists in `h_ui/core/models.py` (`docs/ACTIONS.md`), but no `GetBoard` intent in `h_ui/core` or `/board` handler in `surface.py`. | Not yet wired in core or surface (office read side beyond PoC). |
| **`🔔 Alerts` & live `AlertPusher` (`/alerts` + `/alerts/stream` cursor resume)** | `not started` | `OfficeAction.ALERTS` exists in `h_ui/core/models.py`, but no alerts stream/query in `h_ui/adapters/mesh_v2.py`, `h_ui/core`, or `surface.py`. | Wave 2 Step 2 — waiting for core alerts stream + `OfficeAdapter` support from `h-ui-core`. |
| **Office `/usage` (total USD + per-agent breakdown + headless run counts)** | `in progress` | Core `GetUsage` -> `OfficeUsage` merged on `h-sync` (`4faa015`, `tests/test_live.py::test_usage_is_office_only_and_tuning_unavailable`, `tests/test_tuning_usage.py::test_office_native_counters_are_unpriced`). Telegram surface wired on `h-ui-telegram/full-keyboard` @ `5e4c865` (live-tested against `hui/poc`). | Awaiting merge of `h-ui-telegram/full-keyboard` into `h-sync`. |
| **`🎫 Add ticket` wizard (`POST /agents/{agent}/board`, `board_write` grant + confirm)** | `not started` | `OfficeAction.BOARD_WRITE` exists in `h_ui/core/models.py`, but no `AddTicket` intent, adapter call, or Telegram wizard exists. | Wave 2 Step 3 — requires `OfficeAdapter` write intent from `h-ui-core` + explicit confirm wizard. |
| **`⏯ Lifecycle` — Pause / Resume (`agents_admin` grant + confirm, instant clear, Undo)** | `not started` | `OfficeAction.AGENTS_ADMIN` exists in `h_ui/core/models.py`, but no `PauseAgent`/`ResumeAgent` intents or Telegram UI exist. | Wave 2 Step 3 — requires `OfficeAdapter` lifecycle intents from `h-ui-core` + explicit confirm flow. |
| **`⏯ Lifecycle` — Retire (`agents_admin` grant + exact typed agent name confirm)** | `not started` | Not implemented in core, adapter, or surface. | Wave 2 Step 3 (last) — **requires explicit `h-ui-dev` approval before starting**. |
| **`➕ Hire` wizard (`POST /agents` + `GET /providers`, `ForceReply`, `202` admitted)** | `not started` | `OfficeAction.PROVIDERS` and `AGENTS_ADMIN` exist in `h_ui/core/models.py`, but no `ListProviders`/`HireAgent` intents or wizard exist. | Wave 2 Step 3 (last) — **requires explicit `h-ui-dev` approval before starting**. |
| **`📢 Broadcast` (`POST /agents/all/envelopes`, `broadcast` grant + confirm)** | `not started` | `OfficeAction.BROADCAST` exists in `h_ui/core/models.py`, but no `Broadcast` intent or wizard exists. | Wave 2 Step 3 (after Retire/Hire) — requires `OfficeAdapter` broadcast intent + confirm step. |
| **Async unsolicited mailbox `ReplyPusher` (`/agents/api/messages/stream` + persisted tail cursor)** | `not started` | `h_ui/adapters/mesh_v2.py` polls `/agents/api/messages` only for replies correlated (`source` + `in_reply_to`) to an active `tmux` turn (`tests/test_live.py::test_tmux_correlated_reply`). No persistent background unsolicited mailbox feed exists (`OfficeAction.MESSAGES_FEED` disabled in PoC per `docs/ACTIONS.md`). | Deliberately excluded from PoC so uncorrelated messages cannot hijack turns (`docs/POC.md`); requires explicit recipient routing + persisted cursor store in `h_ui.core`/`mesh_v2`. |

---

## 7. Security, Auth, Transport, Config & Process Lifecycle (`§2.8`)

| Legacy Feature | Status | Proof (Files & Tests) | Gap / Reason |
|---|---|---|---|
| **Fail-closed chat allowlist + bot/wrong-sender rejection (private chats)** | `done` | `h_ui/surfaces/telegram/access.py` (`AccessGate`), `h_ui/config.py`; `tests/test_telegram_access.py` (3 tests), `tests/test_config.py::test_missing_or_malformed_allowlist_rejects_entire_file`. | Private-chat fail-closed gate is complete. Negative group chat admission is **`deferred by operator`** for PoC (`AccessGate` rejects group chats even if negative IDs are listed in config). |
| **Secret redaction & safe diagnostics** | `done` | `h_ui/surfaces/telegram/api.py` (`scrub_secrets`), `h_ui/config.py`, `h_ui/adapters/_http.py`; `tests/test_telegram_api.py::test_url_and_token_validation_and_redaction`, `tests/test_config.py::test_invalid_urls_do_not_leak_input`. | Zero-secret exceptions and scrubbers are done. Minor gap: configurable `H_MESH_LOG_LEVEL` shape-only structured logging is not yet added (only fixed stderr error lines). |
| **TLS enforcement, pinned CA (`BACKEND_CA_FILE`) & lone-surrogate sanitization** | `done` | `h_ui/config.py`, `h_ui/adapters/_http.py`, `h_ui/surfaces/telegram/api.py` (`_sanitize_utf8`); `tests/test_config.py` (`test_url_policy`, `test_mesh_prefix_ca_and_literal_values`), `tests/test_telegram_api.py::test_utf16_splitting_and_surrogate_sanitization`, `tests/test_mesh_discovery.py::test_enriched_office`. | None (`--insecure` permanently dropped). |
| **Pure Python stdlib transport (zero third-party deps)** | `done` | All modules under `h_ui/` (`core/`, `adapters/`, `surfaces/telegram/`) use Python stdlib only. | None. |
| **Private `0600` config file & standalone launcher (`python3 -m h_ui.surfaces.telegram`)** | `done` | `h_ui/config.py`, `h_ui/surfaces/telegram/__main__.py`, `tests/test_config.py` (11 tests), `docs/REPO-LAYOUT.md`, `docs/POC.md`. | Standalone PoC config + launcher are done. Product installer integration (pinning `h-ui` from `h-agent` / `h-mesh` daemons and setup wizards) stays outside this repo per `docs/HLD.md` (`not started`). |

---

## 8. Deferred by Operator & Intentionally Dropped Items (Accountability Reference)

### Deferred by Operator (Out of PoC Scope)

| Legacy Feature | Status | Inventory Ref | Notes / Post-PoC Plan |
|---|---|---|---|
| **Local Piper Bryce Medium voice replies (`/voice`, `sendVoice`)** | `deferred by operator` | `§2.5`, Conflict #7 | Post-PoC: local Piper Bryce Medium only on `h-ui` host, opt-in, per-chat mute, text-first, successful final replies only; resolve operator's VM missing-audio report. |
| **Inbound attachments (photos/documents -> `Attachment` envelope, 10 MiB cap)** | `deferred by operator` | `§2.6`, Conflict #10 | PoC returns `"Send a text message."` on non-text messages (`surface.py`). Post-PoC: send without joining chat memory/context (matches current `h-mesh` closed `Attachment` contract). |
| **Outbound agent `send-file` (`Attachment` -> `sendDocument`)** | `deferred by operator` | `§2.6`, Conflict #10 | Post-PoC `h-mesh` mailbox delivery with full closed-schema validation and 1,024-char caption clamp. |
| **Group chat access (allowlisted negative IDs) & group `reply_to_message_id`** | `deferred by operator` | `§2.1`, `§2.8`, Conflict #1 | `h_ui/config.py` parses negative IDs, but `AccessGate` intentionally denies all group chats for the PoC (`docs/CONTRACT.md` §7). |
| **`📊 Dashboard` Mini App (`MINI_APP_URL` + `setChatMenuButton`)** | `deferred by operator` | `§2.7` | Optional hook once `h-ui` has its own web surface. |
| **Classic dry-run & CLI one-shot modes (`--dry-run`, `--prompt`, `--status`, `--menu`)** | `deferred by operator` | `§2.8` | Real-service tests cover verification; developer smoke flags are out of PoC scope. |

### Intentionally Dropped (Confirmed)

| Legacy Feature | Inventory Ref | Reason Dropped |
|---|---|---|
| **`👁 Watch` / `/watch` / `/unwatch` (WS `:8081` tmux pane tail)** | `§2.7` | Operator Decision #1: tmux window already shows live commands; strictly tmux-coupled. |
| **`/run <agent> <cmd>` (raw `Command` envelope)** | `§2.7` | Confirmed with `mesh-office`: unsafe raw tmux pane paste; replaced by semantic `/new`. |
| **Cloud Microsoft `edge-tts` voice** | `§2.5` | Operator Decision #2: local Piper Bryce Medium only; zero cloud speech dependency. |
| **`--insecure` (`H_MESH_INSECURE=1`) TLS bypass** | `§2.8`, Conflict #14 | Always enforce TLS verification with optional pinned CA (`BACKEND_CA_FILE`). |
| **Single-bubble transient tool header (`🔧 running X…`)** | `§2.1` | Replaced by operator-confirmed rolling Activity `M1` + separate plain answer `M2`. |
| **50-char tool command display in Activity timeline** | `§1`, Conflict #3 | Reverted by operator: not adopted, legacy tool-name-and-state-only behaviour kept. |
