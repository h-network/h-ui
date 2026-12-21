# Fixed-Session Telegram GUI Gap Analysis (`h_ui.surfaces.telegram_fixed`)

**Audited Baseline:** `h-ui` `origin/h-sync` @ `b33161b` against `h-agent-dev/single-serve` @ `431ae3a`  
**Spec References:** [`docs/telegram-feature-inventory.md`](telegram-feature-inventory.md), [`docs/telegram-parity.md`](telegram-parity.md), [`docs/TELEGRAM-FIXED.md`](TELEGRAM-FIXED.md), [`docs/HLD.md`](HLD.md)  
**Author:** `h-ui-telegram`

> **Status legend (strict, code-verified):**
> - **`present`** — Implemented in `h_ui/surfaces/telegram_fixed/` (or directly reused from `h_ui/surfaces/telegram/{api,access,bubble,keyboard}.py`) and covered by named tests on `b33161b`.
> - **`partial`** — Implemented in part; specific missing piece called out.
> - **`missing`** — Agreed GUI behaviour applicable to one fixed conversation in one private chat, not yet implemented in `telegram_fixed`.
> - **`not applicable`** — Outside the narrow single-conversation / single-private-chat scope (`h-agent-dev/single-serve` `431ae3a` and standalone direction in `docs/HLD.md`).

---

## Executive Summary

`h_ui.surfaces.telegram_fixed` already implements the core turn lifecycle agreed in the feature inventory and parity docs — fail-closed single-chat access, `⏳ thinking…` + `⏹ Stop` before submit, best-effort `👀` receipt after backend admission, live O(1) streaming with tail preview, rolling 12-step HTML Activity (`M1`, tool names and states only) + separate plain answer (`M2`), non-blocking inline `⏹ Stop` and `/cancel` preserving partial text, busy handling, lossless 4,000 UTF-16 splitting, split `429` rate-limit policy, sequence-resumable SSE + `410`/`409`/`404`/`503`/`storage_failed` handling, Unix-path disambiguation, secret redaction, and fast `SIGTERM` shutdown.

Only **three core gaps** exist for one fixed conversation in one private chat:
1. **Restart-persistent `update_id` deduplication (`partial` -> in-memory only today):** `telegram_fixed` tracks the last 512 `update_id`s in RAM only and ignores `XDG_STATE_HOME`, so a restart before Telegram advances `getUpdates` offset can replay and re-submit a prompt.
2. **Per-chat `/activity [on|off]` toggle (`missing`):** `show_activity=True` is hardcoded; users cannot mute Activity or persist the preference across restarts.
3. **`/start`, `/help`, `/status` commands (`missing`):** `FIXED_COMMANDS` registers `/cancel` only; Telegram's built-in **Start** button (`/start`) currently replies `"Only prompts and /cancel are supported in this fixed session."`

Three optional compact additions (**minimal 1-row persistent reply keyboard + `🙈 Hide menu` / `/menu`**, **`/usage`** from terminal event counters, and **`🔍 Check status`** on post-admission `uncertain` runs) are listed in §4 for operator / `h-ui-dev` sign-off. All multi-CLI, tuning, session-management, group-chat, office, and post-PoC controls are explicitly marked **not applicable** in §2.

---

## 1. Agreed GUI Behaviours Applicable to One Fixed Conversation in One Private Chat

| # | Agreed GUI Behaviour | Status | Proof in `telegram_fixed` (Code & Tests on `b33161b`) | Gap & Smallest Addition |
|---|---|---|---|---|
| 1 | **`👀` reaction receipt on user's prompt** (single best-effort `👀` off polling thread strictly after backend returns `run_id`, even with Activity off; none on commands/buttons/duplicates/busy/rejected/unauthorized; `retry=False`, never resubmits) | `present` | `telegram_fixed/surface.py` (`_run_turn` -> `bubble.react_received(turn.prompt_mid)` after `submit` returns `accepted`), reusing `telegram/bubble.py::LiveBubble.react_received`.<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls`, `test_offline_demo_script_runs_and_prints_real_transcript`; `test_telegram_bubble.py::test_no_tool_run_stays_single_plain_bubble_and_receipt_is_best_effort`. | None (stays independent of `show_activity` once `/activity` is added). |
| 2 | **Initial thinking bubble (`⏳ <provider> · thinking…`) + 4.5 s typing refresh** (sent before submit so Stop can abort pre-launch) | `present` | `telegram_fixed/surface.py` (`_run_turn` -> `bubble.start()`), reusing `telegram/bubble.py::LiveBubble.start` & `_ticker_loop` (default `typing_interval=4.5` s with `429` backoff).<br>Tests: `test_telegram_fixed.py::test_offline_demo_script_runs_and_prints_real_transcript`; `test_telegram_bubble.py::test_no_tool_run_stays_single_plain_bubble_and_receipt_is_best_effort`. | None. |
| 3 | **Live text streaming with bounded O(1) buffer, tail preview, & debounced edits** | `present` | `telegram_fixed/surface.py` (`delta`/`replace` -> `LiveBubble.on_text_delta`/`on_text_replace`, default `edit_interval=1.0` s), reusing `telegram/bubble.py::_BoundedText` & `_flush_live`.<br>Tests: `test_telegram_fixed.py::test_offline_demo_script_runs_and_prints_real_transcript`; `test_telegram_bubble.py::test_long_stream_tail_preview_and_lossless_utf16_final_split`, `test_two_thousand_throttled_deltas_stay_fast_and_preserve_final_fidelity`. | None. |
| 4 | **Rolling 12-step HTML Activity (`M1`) + separate plain-text answer (`M2`)** (tool names & states only; parallel tools matched by `call_id`; no-tool runs stay in a single plain bubble) | `present` | `telegram_fixed/adapter.py` (maps `call_id`, passes `tool` name only, ignores `outcome`/args/output), `telegram_fixed/surface.py` (`tool_started`/`tool_completed` -> `LiveBubble.on_progress`), reusing `telegram/bubble.py::LiveBubble`.<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls` (asserts `Read` shown and `denied` omitted), `test_offline_demo_script_runs_and_prints_real_transcript`; `test_telegram_bubble.py::test_tool_run_splits_activity_m1_and_plain_answer_m2_with_call_id_and_sliding_window`. | None. |
| 5 | **Activity on/off (`/activity [on\|off]`, persisted across restart)** (muting Activity hides `M1` tool timeline and keeps runs in one plain bubble while keeping streaming text and `👀`) | `missing` | `telegram_fixed/surface.py` hardcodes `show_activity=True` (`_handle_message`, line 202); no `/activity` command or persisted preference. (`LiveBubble` itself already supports `show_activity=False`, covered by `test_telegram_bubble.py::test_new_segment_id_replaces_agui_reconciled_draft_and_muted_activity_stays_plain`.) | Add `/activity [on\|off]` handler + `FIXED_COMMANDS` entry, pass persisted `activity: bool` (default `True`) into `LiveBubble(show_activity=...)`, and store in the per-bot `0600` state file (#10). (~25 LOC) |
| 6 | **Inline `⏹ Stop` button & `/cancel`** (non-blocking on polling thread, `owns_message` + constant-time nonce check, pre-launch abort without `👀`, race-safe cancel, strips Stop on terminal flush, preserves partial output with `⏹ Stopped.`) | `present` | `telegram_fixed/surface.py` (`_handle_callback`, `_handle_message` `cmd == "cancel"`, `_request_cancel`, `_send_cancel`), `telegram_fixed/adapter.py` (`CancelSignal` `SHUT_RDWR`, `cancel` handling `202`/`409`/`404`), reusing `LiveBubble.mark_stopping` & `cancelled_text`.<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls`, `test_offline_demo_script_runs_and_prints_real_transcript`; `test_telegram_bubble.py::test_stop_clears_button_off_caller_and_preserves_partial_text`. | Add one unit test in `test_telegram_fixed.py` specifically exercising pre-dispatch Stop (stopping before `POST /api/v1/runs` completes -> no `👀`, aborted/cancelled cleanly). |
| 7 | **Busy handling (local active run + backend `409 busy`)** (clear busy notice, no `👀`, never queues or cancels the running turn) | `present` | `telegram_fixed/surface.py` (`self._active is not None` -> `BUSY_TEXT`; `submitted.kind == "busy"` -> `BUSY_TEXT`).<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls` (`409 busy`), `test_offline_demo_script_runs_and_prints_real_transcript` (local busy). | None. |
| 8 | **Lossless long-answer splitting (4,000 UTF-16 code units) & lone-surrogate sanitization** | `present` | Reuses `telegram/api.py` (`chunks`, `utf16_len`, `fit_head`, `fit_tail`, `_sanitize_utf8`) via `LiveBubble.finish` and `FixedTelegramSurface._send_text`.<br>Tests: `test_telegram_api.py::test_utf16_splitting_and_surrogate_sanitization`, `test_telegram_bubble.py::test_long_stream_tail_preview_and_lossless_utf16_final_split`. | None. |
| 9 | **Rate-limit policy (`429 retry_after` split), swallow `message is not modified`, edit-`400` fallback, zero ambiguous retry** | `present` | Reuses `telegram/api.py::TelegramApi` (`retry=False` on live edits/reactions/typing; bounded single `429 <= 60s` retry on final `sendMessage`/`editMessageText`; zero retry on ambiguous network error) and `LiveBubble` (`_backoff_live`, `_edit_final`).<br>Tests: `test_telegram_api.py::test_429_split_retry_policy_and_not_modified_and_no_ambiguous_retry`, `test_telegram_bubble.py::test_400_edit_broken_falls_back_once_and_ambiguous_final_never_duplicates`. | None. |
| 10 | **Duplicate-update handling & persistence across restart** (persist recent `update_id`s on disk before admission so crash/restart redelivery never re-executes a prompt) | `partial` | `telegram_fixed/surface.py` (`_claim_update`, `_MAX_RECENT_UPDATES = 512`) deduplicates in RAM only.<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls` (in-process replay only). | **Missing disk persistence:** `XDG_STATE_HOME` is forwarded by `h-agent-cli`'s launcher but ignored by `telegram_fixed`. Add a minimal atomic `0600` JSON store (`telegram_fixed/state.py`, ~50 LOC) under `$XDG_STATE_HOME/h-ui/fixed/` (fallback `~/.local/state/h-ui/fixed/`) keyed by `(bot_id, backend_url, session, chat_id)` persisting `recent_updates` (before `POST /api/v1/runs`) and `activity`. No `h_ui.core` import. |
| 11 | **`/start`, `/help`, `/status` text & `setMyCommands` registration** | `missing` | `telegram_fixed/surface.py` registers only `FIXED_COMMANDS = [{"command": "cancel", ...}]`; `/start`, `/help`, and `/status` all return `UNSUPPORTED_CMD_TEXT`. | Add `/start`, `/help`, and `/status` handlers + register them in `FIXED_COMMANDS` (~45 LOC). `/start` & `/help` greet with `<provider>` + `<session>` and list available commands (fixing Telegram's built-in Start button). `/status` reports fixed provider, fixed session, `Working`/`Idle`, and `Activity: On\|Off`. |
| 12 | **Persistent reply keyboard (`ReplyKeyboardMarkup`) + `/menu` & `🙈 Hide menu`** | `missing` | `telegram_fixed` sends no `ReplyKeyboardMarkup`; `/menu` and `🙈 Hide menu` return `UNSUPPORTED_CMD_TEXT`. | **Needs operator / lead choice (see §4 Option A vs B):** Full 5-row keyboard does not apply (no CLI/Model/Effort/Memory/Sessions). Either add a minimal 1-row bar `[🛠 Activity · On, 📊 Status, ❓ Help, 🙈 Hide menu]` (plus `/menu`) for visual continuity with the agreed GUI, or keep no persistent keyboard in fixed mode and use Telegram's `/` picker only. |
| 13 | **`/usage` (last-run numeric counters + cumulative `*tokens` session totals)** | `missing` | `single-serve` terminal events optionally include `usage` and `usage_is_incomplete`; `telegram_fixed/adapter.py` currently ignores them and `surface.py` has no `/usage` command. | Optional compact addition (~35 LOC, zero backend API changes): parse optional `usage` / `usage_is_incomplete` into `TerminalOutcome`, accumulate in memory per session run, and serve `/usage` (showing `"No usage recorded yet."` when absent). |
| 14 | **SSE sequence resume (`?after=N`), `410 replay_expired` -> `GET` poll, `503` start failure, `storage_failed` (no response), `404` / lost POST -> `uncertain` (never resubmit)** | `present` | `telegram_fixed/adapter.py` (`submit`, `get_run`, `stream_events`, `_parse_terminal`), `telegram_fixed/surface.py` (`_format_submit_failure`, `_format_terminal`).<br>Tests: `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls`, `test_api_v1_prefix_enforced_and_bare_paths_rejected`, `test_offline_demo_script_runs_and_prints_real_transcript`. | Optional polish (~25 LOC): attach a `🔍 Check status` inline button on post-admission `uncertain` outcomes (when `run_id` is known, never on lost `POST`) calling `GET /api/v1/runs/{run_id}` once on tap. |
| 15 | **Access gate (single positive private chat, bot/group/wrong-sender silent drop), single-decision routing, `allowed_updates`, `edited_message` decline, Unix-path disambiguation, non-text notice** | `present` | Reuses `telegram/access.py::AccessGate`, `telegram/api.py::poll`, `telegram/keyboard.py::parse_command`; `telegram_fixed/surface.py` (`handle_update`, `_handle_message`).<br>Tests: `test_telegram_access.py` (3 tests), `test_telegram_api.py::test_poll_registers_commands_asserts_allowed_updates_and_advances_offset`, `test_telegram_keyboard.py::test_parse_command_distinguishes_commands_sticky_buttons_and_unix_paths`, `test_telegram_fixed.py::test_narrow_api_edge_cases_and_surface_controls`. | Add 1 test assertion in `test_telegram_fixed.py` for non-text message (`"Send a text message."`, no `👀`, zero backend POSTs). |
| 16 | **Secret redaction, loopback-only validation, zero-side-effect `python3 -I` import, prompt exit codes (`0`/`1`/`2`), fast `<5 s` `SIGTERM`** | `present` | `telegram_fixed/{config,adapter,surface,__main__}.py`.<br>Tests: `test_telegram_fixed.py::test_valid_config_and_secret_redaction_in_repr`, `test_rejects_non_loopback_https_and_bad_chat_ids`, `test_isolated_import_check_has_zero_side_effects_and_no_core_dependency`, `test_prompt_exit_codes_launcher_runpy_and_sigterm`. | None. |

---

## 2. Full-Keyboard & Legacy Features Explicitly NOT Applicable in Narrow Scope

Per the operator's standalone direction ([`docs/HLD.md`](HLD.md)) and the fixed wire contract of `h-agent-dev/single-serve` (`431ae3a`, where `GET /api/v1/capabilities` returns only `{session, provider}` and `POST /api/v1/runs` accepts strictly `{"prompt": "..."}`), the following features from `docs/telegram-feature-inventory.md` and `docs/telegram-parity.md` are **not applicable** to `telegram_fixed` and must **not** be recreated here:

| Category | Features Explicitly Not Applicable | Why Not Applicable in Narrow Scope |
|---|---|---|
| **Full standalone keyboard tuning & CLI controls** | `/cli` & CLI switcher row (`claude`/`codex`/`agy`/`grok`); `/model` (editable picker or fixed-model row); `/effort` picker; `/memory` depth picker & `/recall` toggle; `/profile` picker; `/settings` (tuning/permissions view) | `single-serve` locks one `AGENT_CLI`, account, launch profile, and recall policy at startup and rejects any extra field on `POST /api/v1/runs` (`400 invalid_prompt`). `/status` covers the fixed provider, session, run state, and Activity toggle. |
| **Session & conversation management** | `/sessions` picker (list/resume), `/new` (confirmed start fresh), `/rename <Name>`, `/delete` (confirmed delete -> `No active chat`), private multi-session index & monotonic `Chat N` numbering | `single-serve` serves **one fixed `SESSION`** for the lifetime of the server process; no session list/create/rename/delete endpoints exist. |
| **Multi-chat & group chats** | Comma-separated multi-chat allowlist, negative group chat IDs, group `reply_to_message_id` threading | Narrow standalone mode is strictly **one fixed positive private chat ID** (`TELEGRAM_ALLOWED_CHAT_IDS` rejects lists and negative IDs at startup with exit `2`). |
| **`h-mesh` office workflows** | `/agents`, `🎯 Agent` picker, `/overview`, `/board [all]`, `@agent` one-off override, `🎫 Add ticket`, `⏯ Lifecycle` (Pause/Resume/Retire), `➕ Hire`, `📢 Broadcast`, `🔔 Alerts` / `AlertPusher`, unsolicited `ReplyPusher`, AG-UI `messageId` reconciliation / `reply_unavailable`, `delivery_unverified`, `ForceReply` wizards, CAS target switching | Office-only (`h_ui.surfaces.telegram_office` + `mesh_v2`). |
| **Deferred post-PoC features** | Local Piper Bryce Medium voice (`/voice`, `sendVoice`), inbound/outbound attachments (`sendDocument`), Mini App Dashboard (`MINI_APP_URL`) | Explicitly deferred by operator across all modes. |
| **Permanently dropped legacy features** | `/watch` (tmux WS pane tail), `/run` (raw tmux command paste), cloud `edge-tts`, `--insecure` TLS bypass, 50-char tool command text in Activity, single-bubble transient tool header | Confirmed dropped by operator. |

*(All unsupported switching commands — `/cli`, `/model`, `/effort`, `/memory`, `/recall`, `/sessions`, `/new`, `/rename`, `/delete`, `/settings`, `/profile` — continue to receive a clean fixed-session refusal with no `👀` and zero backend calls.)*

---

## 3. Proposed Smallest Additions (Recommended Scope)

All additions stay inside `h_ui/surfaces/telegram_fixed/` (no `h_ui.core` dependency, zero `h-agent-dev/single-serve` API changes, zero side effects on `python3 -I` import):

### Tier 1 — Recommended Immediately (~120 LOC total + focused tests)

1. **`telegram_fixed/state.py` (~50 LOC) — Restart-safe local state store:**
   - Honors `XDG_STATE_HOME` (fallback `~/.local/state`) -> `$XDG_STATE_HOME/h-ui/fixed/<bot_id>-<sha256(url,session,chat_id)[:16]>.json` (`0700` dir, atomic `0600` temp-file + `os.replace`).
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
