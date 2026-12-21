# Fixed-Session Telegram GUI Gap Analysis (`h_ui.surfaces.telegram_fixed`)

**Audited Baseline:** `h-ui` `origin/h-sync` @ `b33161b` against `h-agent-dev/single-serve` @ `431ae3a`  
**Spec References:** [`docs/telegram-feature-inventory.md`](telegram-feature-inventory.md), [`docs/telegram-parity.md`](telegram-parity.md), [`docs/TELEGRAM-FIXED.md`](TELEGRAM-FIXED.md), [`docs/HLD.md`](HLD.md)  
**Author:** `h-ui-telegram`

> **Status legend (strict, code-verified):**
> - **`present`** — Implemented in `h_ui/surfaces/telegram_fixed/` (or directly reused from `h_ui/surfaces/telegram/{api,access,bubble,keyboard}.py`) and covered by named tests.
> - **`partial`** — Implemented in part; specific missing piece called out.
> - **`missing`** — Agreed GUI behaviour applicable to `telegram_fixed` and supported by the narrow API, not yet implemented in `telegram_fixed`.
> - **`applicable, blocked on backend: candidate 431ae3a exposes only the narrow API`** — Part of the `h-agent` Telegram client (not an office feature); already implemented in `agent_v1` + the full `TelegramSurface`, but blocked on `telegram_fixed` while backend candidate `431ae3a` exposes only the narrow API (`GET /api/v1/capabilities` `{session, provider}` and `POST /api/v1/runs` `{"prompt": "..."}`).
> - **`not applicable`** — Outside the `h-agent` single-private-chat scope (office/`h-mesh` integrations, multi-chat/group chats, deferred post-PoC items, or permanently dropped legacy items).

---

## Executive Summary

`h_ui.surfaces.telegram_fixed` already implements the core turn lifecycle agreed in the feature inventory and parity docs — fail-closed single-chat access, `⏳ thinking…` + `⏹ Stop` before submit, best-effort `👀` receipt after backend admission, live O(1) streaming with tail preview, rolling 12-step HTML Activity (`M1`, tool names and states only) + separate plain answer (`M2`), non-blocking inline `⏹ Stop` and `/cancel` preserving partial text, busy handling, lossless 4,000 UTF-16 splitting, split `429` rate-limit policy, sequence-resumable SSE + `410`/`409`/`404`/`503`/`storage_failed` handling, Unix-path disambiguation, secret redaction, and fast `SIGTERM` shutdown.

Only **three core gaps** existed on `b33161b` for one fixed conversation in one private chat — all three are now **implemented** in Tier 1 (on `h-ui-telegram/fixed-gui-tier1`):
1. **Restart-persistent `update_id` deduplication (`present`):** `telegram_fixed/state.py` persists the last 512 claimed `update_id`s atomically (`0600`) under `$XDG_STATE_HOME/h-ui/fixed/` before admission.
2. **Per-chat `/activity [on|off]` toggle (`present`):** persisted in the same `0600` state file and wired into `LiveBubble(show_activity=...)`.
3. **`/start`, `/help`, `/status` commands (`present`):** registered via `setMyCommands` alongside `/activity` and `/cancel`.

Three optional compact additions (**minimal 1-row persistent reply keyboard + `🙈 Hide menu` / `/menu`**, **`/usage`** from terminal event counters, and **`🔍 Check status`** on post-admission `uncertain` runs) are listed in §4 for operator / `h-ui-dev` sign-off. The full `h-agent` controls (`/cli`, `/model`, `/effort`, `/memory`/`/recall`, `/sessions`, `/new`, `/rename`, `/delete`, `/profile`, `/settings`) are **applicable to the `h-agent` Telegram client** (already present in `agent_v1` + the full `TelegramSurface`, untouched) and are marked **`applicable, blocked on backend: candidate 431ae3a exposes only the narrow API`** in §2.1; truly non-applicable items (office/`h-mesh`, multi-chat/groups, deferred, dropped) are separated in §2.2.

---

## 1. Agreed GUI Behaviours Applicable to One Fixed Conversation in One Private Chat

| # | Agreed GUI Behaviour | Status | Proof in `telegram_fixed` (Code & Tests on `b33161b`) | Gap & Smallest Addition |
|---|---|---|---|---|
| 1 | **`👀` reaction receipt on user's prompt** (single best-effort `👀` off polling thread strictly after backend returns `run_id`, even with Activity off; none on commands/buttons/duplicates/busy/rejected/unauthorized; `retry=False`, never resubmits) | `present` | `telegram_fixed/surface.py` (`_run_turn` -> `bubble.react_received(turn.prompt_mid)` after `submit` returns `accepted`), reusing `telegram/bubble.py::LiveBubble.react_received`.<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls`, `test_offline_demo_script_runs_and_prints_real_transcript`; `test_telegram_bubble.py::test_no_tool_run_stays_single_plain_bubble_and_receipt_is_best_effort`. | None (stays independent of `show_activity` once `/activity` is added). |
| 2 | **Initial thinking bubble (`⏳ <provider> · thinking…`) + 4.5 s typing refresh** (sent before submit so Stop can abort pre-launch) | `present` | `telegram_fixed/surface.py` (`_run_turn` -> `bubble.start()`), reusing `telegram/bubble.py::LiveBubble.start` & `_ticker_loop` (default `typing_interval=4.5` s with `429` backoff).<br>Tests: `test_telegram_fixed.py::test_offline_demo_script_runs_and_prints_real_transcript`; `test_telegram_bubble.py::test_no_tool_run_stays_single_plain_bubble_and_receipt_is_best_effort`. | None. |
| 3 | **Live text streaming with bounded O(1) buffer, tail preview, & debounced edits** | `present` | `telegram_fixed/surface.py` (`delta`/`replace` -> `LiveBubble.on_text_delta`/`on_text_replace`, default `edit_interval=1.0` s), reusing `telegram/bubble.py::_BoundedText` & `_flush_live`.<br>Tests: `test_telegram_fixed.py::test_offline_demo_script_runs_and_prints_real_transcript`; `test_telegram_bubble.py::test_long_stream_tail_preview_and_lossless_utf16_final_split`, `test_two_thousand_throttled_deltas_stay_fast_and_preserve_final_fidelity`. | None. |
| 4 | **Rolling 12-step HTML Activity (`M1`) + separate plain-text answer (`M2`)** (tool names & states only; parallel tools matched by `call_id`; no-tool runs stay in a single plain bubble) | `present` | `telegram_fixed/adapter.py` (maps `call_id`, passes `tool` name only, ignores `outcome`/args/output), `telegram_fixed/surface.py` (`tool_started`/`tool_completed` -> `LiveBubble.on_progress`), reusing `telegram/bubble.py::LiveBubble`.<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls` (asserts `Read` shown and `denied` omitted), `test_offline_demo_script_runs_and_prints_real_transcript`; `test_telegram_bubble.py::test_tool_run_splits_activity_m1_and_plain_answer_m2_with_call_id_and_sliding_window`. | None. |
| 5 | **Activity on/off (`/activity [on\|off]`, persisted across restart)** (muting Activity hides `M1` tool timeline and keeps runs in one plain bubble while keeping streaming text and `👀`) | `present` | `telegram_fixed/surface.py` (`cmd == "activity"`, `LiveBubble(show_activity=self._activity)`), `telegram_fixed/state.py` (`FixedStateStore`).<br>Tests: `test_telegram_fixed.py::test_restart_persistent_dedup_activity_toggle_commands_and_pre_dispatch_stop`; `test_telegram_bubble.py::test_new_segment_id_replaces_agui_reconciled_draft_and_muted_activity_stays_plain`. | Implemented in Tier 1. |
| 6 | **Inline `⏹ Stop` button & `/cancel`** (non-blocking on polling thread, `owns_message` + constant-time nonce check, pre-launch abort without `👀`, race-safe cancel, strips Stop on terminal flush, preserves partial output with `⏹ Stopped.`) | `present` | `telegram_fixed/surface.py` (`_handle_callback`, `_handle_message` `cmd == "cancel"`, `_request_cancel`, `_send_cancel`), `telegram_fixed/adapter.py` (`CancelSignal` `SHUT_RDWR`, `cancel` handling `202`/`409`/`404`), reusing `LiveBubble.mark_stopping` & `cancelled_text`.<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls`, `test_restart_persistent_dedup_activity_toggle_commands_and_pre_dispatch_stop`, `test_offline_demo_script_runs_and_prints_real_transcript`; `test_telegram_bubble.py::test_stop_clears_button_off_caller_and_preserves_partial_text`. | None. |
| 7 | **Busy handling (local active run + backend `409 busy`)** (clear busy notice, no `👀`, never queues or cancels the running turn) | `present` | `telegram_fixed/surface.py` (`self._active is not None` -> `BUSY_TEXT`; `submitted.kind == "busy"` -> `BUSY_TEXT`).<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls` (`409 busy`), `test_offline_demo_script_runs_and_prints_real_transcript` (local busy). | None. |
| 8 | **Lossless long-answer splitting (4,000 UTF-16 code units) & lone-surrogate sanitization** | `present` | Reuses `telegram/api.py` (`chunks`, `utf16_len`, `fit_head`, `fit_tail`, `_sanitize_utf8`) via `LiveBubble.finish` and `FixedTelegramSurface._send_text`.<br>Tests: `test_telegram_api.py::test_utf16_splitting_and_surrogate_sanitization`, `test_telegram_bubble.py::test_long_stream_tail_preview_and_lossless_utf16_final_split`. | None. |
| 9 | **Rate-limit policy (`429 retry_after` split), swallow `message is not modified`, edit-`400` fallback, zero ambiguous retry** | `present` | Reuses `telegram/api.py::TelegramApi` (`retry=False` on live edits/reactions/typing; bounded single `429 <= 60s` retry on final `sendMessage`/`editMessageText`; zero retry on ambiguous network error) and `LiveBubble` (`_backoff_live`, `_edit_final`).<br>Tests: `test_telegram_api.py::test_429_split_retry_policy_and_not_modified_and_no_ambiguous_retry`, `test_telegram_bubble.py::test_400_edit_broken_falls_back_once_and_ambiguous_final_never_duplicates`. | None. |
| 10 | **Duplicate-update handling & persistence across restart** (persist recent `update_id`s on disk before admission so crash/restart redelivery never re-executes a prompt) | `present` | `telegram_fixed/state.py` (`FixedStateStore`, `state_file_path`, atomic `0600` under `$XDG_STATE_HOME/h-ui/fixed/`), `telegram_fixed/surface.py` (`_claim_update(..., persist=True)`).<br>Tests: `test_telegram_fixed.py::test_restart_persistent_dedup_activity_toggle_commands_and_pre_dispatch_stop`, `test_state_store_symlink_refusal_and_corrupt_recovery`. | Implemented in Tier 1. |
| 11 | **`/start`, `/help`, `/status` text & `setMyCommands` registration** | `present` | `telegram_fixed/surface.py` (`FIXED_COMMANDS`, `_format_help`, `_format_status`).<br>Tests: `test_telegram_fixed.py::test_restart_persistent_dedup_activity_toggle_commands_and_pre_dispatch_stop`. | Implemented in Tier 1. |
| 12 | **Persistent reply keyboard (`ReplyKeyboardMarkup`) + `/menu` & `🙈 Hide menu`** | `missing` | `telegram_fixed` sends no `ReplyKeyboardMarkup`; `/menu` and `🙈 Hide menu` return `UNSUPPORTED_CMD_TEXT`. | **Needs operator / lead choice (see §4 Option A vs B):** Full 5-row keyboard does not apply (no CLI/Model/Effort/Memory/Sessions). Either add a minimal 1-row bar `[🛠 Activity · On, 📊 Status, ❓ Help, 🙈 Hide menu]` (plus `/menu`) for visual continuity with the agreed GUI, or keep no persistent keyboard in fixed mode and use Telegram's `/` picker only. |
| 13 | **`/usage` (last-run numeric counters + cumulative `*tokens` session totals)** | `missing` | `single-serve` terminal events optionally include `usage` and `usage_is_incomplete`; `telegram_fixed/adapter.py` currently ignores them and `surface.py` has no `/usage` command. | Optional compact addition (~35 LOC, zero backend API changes): parse optional `usage` / `usage_is_incomplete` into `TerminalOutcome`, accumulate in memory per session run, and serve `/usage` (showing `"No usage recorded yet."` when absent). |
| 14 | **SSE sequence resume (`?after=N`), `410 replay_expired` -> `GET` poll, `503` start failure, `storage_failed` (no response), `404` / lost POST -> `uncertain` (never resubmit)** | `present` | `telegram_fixed/adapter.py` (`submit`, `get_run`, `stream_events`, `_parse_terminal`), `telegram_fixed/surface.py` (`_format_submit_failure`, `_format_terminal`).<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls`, `test_api_v1_prefix_enforced_and_bare_paths_rejected`, `test_offline_demo_script_runs_and_prints_real_transcript`. | Optional polish (~25 LOC): attach a `🔍 Check status` inline button on post-admission `uncertain` outcomes (when `run_id` is known, never on lost `POST`) calling `GET /api/v1/runs/{run_id}` once on tap. |
| 15 | **Access gate (single positive private chat, bot/group/wrong-sender silent drop), single-decision routing, `allowed_updates`, `edited_message` decline, Unix-path disambiguation, non-text notice** | `present` | Reuses `telegram/access.py::AccessGate`, `telegram/api.py::poll`, `telegram/keyboard.py::parse_command`; `telegram_fixed/surface.py` (`handle_update`, `_handle_message`).<br>Tests: `test_telegram_access.py` (3 tests), `test_telegram_api.py::test_poll_registers_commands_asserts_allowed_updates_and_advances_offset`, `test_telegram_keyboard.py::test_parse_command_distinguishes_commands_sticky_buttons_and_unix_paths`, `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls`, `test_restart_persistent_dedup_activity_toggle_commands_and_pre_dispatch_stop`. | None. |
| 16 | **Secret redaction, loopback-only validation, zero-side-effect `python3 -I` import, prompt exit codes (`0`/`1`/`2`), fast `<5 s` `SIGTERM`** | `present` | `telegram_fixed/{config,adapter,surface,__main__}.py`.<br>Tests: `test_telegram_fixed.py::test_valid_config_and_secret_redaction_in_repr`, `test_rejects_non_loopback_https_and_bad_chat_ids`, `test_isolated_import_check_has_zero_side_effects_and_no_core_dependency`, `test_prompt_exit_codes_launcher_runpy_and_sigterm`. | None. |

---

## 2. Full `h-agent` Controls Blocked on Narrow Backend vs. Truly Not Applicable Items

### 2.1 `h-agent` Telegram Controls (`applicable, blocked on backend: candidate 431ae3a exposes only the narrow API`)

These are **`h-agent` features** (NOT office/`h-mesh` features) and ARE part of the full `h-agent` Telegram client. They are already implemented in `h_ui/adapters/agent_v1.py` + `h_ui/core/` + `h_ui/surfaces/telegram/` (which remain intact and untouched), and are only unavailable in `telegram_fixed` while backend candidate `h-agent-dev/single-serve` (`431ae3a`) exposes only the narrow API (`GET /api/v1/capabilities` `{session, provider}` and `POST /api/v1/runs` `{"prompt": "..."}`):

| Category | `h-agent` Features | Status in `telegram_fixed` | Backend Blocker (`431ae3a`) |
|---|---|---|---|
| **CLI switching** | `/cli [name]` & CLI switcher row (`claude`/`codex`/`agy`/`grok`) | `applicable, blocked on backend: candidate 431ae3a exposes only the narrow API` | `single-serve` locks one `AGENT_CLI` provider at startup and does not advertise sibling CLIs or per-run provider selection. |
| **Model, effort, memory & profile tuning** | `/model` (editable picker or fixed-model display), `/effort` picker, `/memory` depth picker & `/recall` toggle, `/profile` picker, `/settings` (tuning/permissions view) | `applicable, blocked on backend: candidate 431ae3a exposes only the narrow API` | `GET /api/v1/capabilities` returns `{session, provider}` only; `POST /api/v1/runs` rejects any extra field beyond `{"prompt": "..."}` (`400 invalid_prompt`). |
| **Sessions & `/new`** | `/sessions` picker (list/resume), `/new` (confirmed start fresh), `/rename <Name>`, `/delete` (confirmed delete -> `No active chat`), private per-chat session index & monotonic `Chat N` numbering | `applicable, blocked on backend: candidate 431ae3a exposes only the narrow API` | `single-serve` binds one fixed `SESSION` for the lifetime of the process and exposes no session list/create/rename/delete endpoints. |

*(While running against `431ae3a`, `telegram_fixed` refuses these commands cleanly with `UNSUPPORTED_CMD_TEXT`, zero `👀`, and zero backend calls.)*

### 2.2 Truly Not Applicable in `h-agent` Standalone Scope

| Category | Features | Status | Reason |
|---|---|---|---|
| **`h-mesh` office integrations** | `/agents`, `🎯 Agent` picker, `/overview`, `/board [all]`, `@agent` one-off override, `🎫 Add ticket`, `⏯ Lifecycle` (Pause/Resume/Retire), `➕ Hire`, `📢 Broadcast`, `🔔 Alerts` / `AlertPusher`, unsolicited `ReplyPusher`, AG-UI `messageId` reconciliation / `reply_unavailable`, `delivery_unverified`, `ForceReply` wizards, CAS target switching | `not applicable` | Office-only (`h-mesh` integrations; out of pure `h-agent` standalone scope). |
| **Multi-chat & group chats** | Comma-separated multi-chat allowlist, negative group chat IDs, group `reply_to_message_id` threading | `not applicable` | `telegram_fixed` is strictly one fixed positive private chat ID (`TELEGRAM_ALLOWED_CHAT_IDS` rejects lists and negative IDs at startup with exit `2`). |
| **Deferred post-PoC features** | Local Piper Bryce Medium voice (`/voice`, `sendVoice`), inbound/outbound attachments (`sendDocument`), Mini App Dashboard (`MINI_APP_URL`) | `not applicable` (deferred) | Explicitly deferred by operator across all modes. |
| **Permanently dropped legacy features** | `/watch` (tmux WS pane tail), `/run` (raw tmux command paste), cloud `edge-tts`, `--insecure` TLS bypass, 50-char tool command text in Activity, single-bubble transient tool header | `not applicable` (dropped) | Confirmed dropped by operator. |

---

## 3. Proposed Smallest Additions (Recommended Scope)

All additions stay inside `h_ui/surfaces/telegram_fixed/` (no `h_ui.core` dependency, zero `h-agent-dev/single-serve` API changes, zero side effects on `python3 -I` import):

### Tier 1 — Recommended Immediately (~120 LOC total + focused tests)

1. **`telegram_fixed/state.py` (~50 LOC) — Restart-safe local state store:**
   - Honors `XDG_STATE_HOME` (fallback `~/.local/state`) -> `$XDG_STATE_HOME/h-ui/fixed/<bot_id>-<sha256(provider,session,chat_id)[:16]>.json` (`0700` dir, atomic `0600` temp-file + `os.replace`, stable across ephemeral `--port 0` restarts).
   - Persists `recent_updates` (last 512 `update_id`s, written **before** `POST /api/v1/runs` admission) and `activity` (`bool`, default `True`).
   - Fail-safe: corrupt/missing file starts cleanly with defaults (never crashes startup); unreadable/unwritable state logs a single safe stderr line without leaking tokens.
2. **`/activity [on|off]` (~25 LOC in `surface.py`):**
   - Toggles per-chat Activity (or sets explicit `on`/`off`), persists to `state.py`, confirms `"Activity: On."` / `"Activity: Off."`, and passes `show_activity=self._activity` into `LiveBubble`.
3. **`/start`, `/help`, `/status` (~45 LOC in `surface.py`):**
   - Register `/start`, `/status`, `/activity`, `/cancel`, `/help` in `FIXED_COMMANDS` (`setMyCommands`).
   - `/start` and `/help`: concise fixed-session intro naming `<provider>` and `<session>` and listing the exact supported commands (fixing Telegram's built-in **Start** button).
   - `/status`: renders provider, fixed session name, `Working` / `Idle`, and `Activity: On | Off`.
4. **Targeted tests (`tests/test_telegram_fixed.py`):**
   - Restart-persistent `update_id` deduplication across two `FixedTelegramSurface` instances sharing a state dir (replayed `update_id` after restart causes 0 `POST /api/v1/runs`).
   - `/activity off` persists across restart, keeps tool run in a single plain bubble (zero `<b>Activity</b>`), and still adds `👀` receipt.
   - `/start`, `/help`, `/status` text and `setMyCommands` registration.
   - Non-text message returns `"Send a text message."` with no `👀` and 0 `POST /api/v1/runs`.
   - Pre-dispatch Stop aborts before submission with no `👀`.

---

## 4. Compact Optional Polish (Decision Needed from Operator / `h-ui-dev`)

Please confirm which (if any) of these three compact items should be included in the same follow-up branch:

1. **Minimal 1-row persistent reply keyboard + `/menu` & `🙈 Hide menu`:**
   - **Option A:** Attach a single compact persistent row (`resize_keyboard: true, is_persistent: true`) on `/start`, `/help`, `/menu`, and `/activity` toggle: `[🛠 Activity · On, 📊 Status, ❓ Help, 🙈 Hide menu]` (plus `📊 Usage` if item #2 is included), with `🙈 Hide menu` sending `ReplyKeyboardRemove`. Gives visual continuity with the agreed GUI without any non-applicable switching buttons.
   - **Option B:** Keep **no** persistent reply keyboard in `telegram_fixed` and rely solely on Telegram's `/` command menu (`setMyCommands`) + inline `⏹ Stop`.
2. **`/usage` command (~35 LOC, zero backend API changes):**
   - Parse optional `usage` and `usage_is_incomplete` from `single-serve` terminal events into `TerminalOutcome` and render last-run numeric counters + cumulative `*tokens` session totals since bot startup (or `"No usage recorded yet."`).
3. **`🔍 Check status` inline button on post-admission `uncertain` outcomes (~25 LOC):**
   - When an admitted run (known `run_id`) ends `uncertain` (e.g. SSE drop + poll timeout), attach a single-use `🔍 Check status` button that calls `GET /api/v1/runs/{run_id}` once to recover a late terminal result before the user retries (omitted when `run_id` is unknown on lost `POST`).
