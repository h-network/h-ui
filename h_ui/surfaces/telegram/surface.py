"""Telegram surface wiring Bot API transport, access gate, bubble, and keyboard to h_ui.core.

Architecture:
- `handle_update(update)` runs on the polling thread:
  1. Single-decision routing & fail-closed private-chat authorization (`AccessGate`).
  2. Immediate non-blocking `CancelTurn` + `bubble.mark_stopping()` on Stop taps
     and `/cancel` (never waits behind slow HTTP on any chat).
  3. All other authorized updates enqueue onto a per-chat FIFO command worker
     (created lazily only for authorized chats; worker exceptions isolated).
- `Controller` emits `UiEvent`s non-blockingly into `events_queue`; a lightweight
  router fans events out to per-chat FIFO event workers so causal turn ordering
  (`TurnStarted -> TurnAccepted -> TurnProgress/Text -> TurnTerminal`) is preserved
  per chat while slow Telegram HTTP on one chat never stalls another chat or SSE reads.
"""
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
import queue
import re
import secrets
import sys
import threading
import time
from typing import Any

from h_ui.core import (
    AddTicket,
    Broadcast,
    CancelTurn,
    ChatSnapshot,
    ChatStateChanged,
    CheckTurnStatus,
    ControlTarget,
    DeleteSession,
    GetAlerts,
    GetBoard,
    GetChatSnapshot,
    GetOverview,
    GetUsage,
    HireAgent,
    ListProviders,
    ListSessions,
    ListTargets,
    NewSession,
    OfficeAlert,
    OfficeWriteResult,
    RenameSession,
    RetireAgent,
    SelectSession,
    SelectTarget,
    SessionWarning,
    SetEffort,
    SetMemory,
    SetModel,
    SetPreference,
    Shutdown,
    SubmitPrompt,
    TurnAccepted,
    TurnBusy,
    TurnProgress,
    TurnRejected,
    TurnStarted,
    TurnStopping,
    TurnTerminal,
    TurnTextDelta,
    TurnTextReplace,
    UiError,
    parse_mention,
)

from h_ui.core.office import colleague_name

from .access import AccessGate, AuthorizedUpdate
from .api import TelegramApi, TelegramError, chunks, poll
from .bubble import LiveBubble
from .keyboard import (
    CLI_LABELS,
    build_commands,
    build_keyboard,
    build_picker,
    format_alert,
    format_alerts,
    format_board,
    format_help,
    format_overview,
    format_status,
    format_usage,
    memory_choices,
    nonce,
    parse_command,
)

BUSY_TEXT = "Still working. Use Stop or /cancel before starting another run."
UNCERTAIN_TEXT = "Run outcome unknown. Check history or workspace before repeating the request."
REPLY_UNAVAILABLE_TEXT = "Run completed, but the reply could not be read in time."
_STOP_SENTINEL = object()


@dataclass
class _TurnView:
    turn_id: str
    bubble: LiveBubble | None
    stop_data: str | None
    prompt_ref: str | None
    target_label: str
    streaming: bool


class _FifoWorker:
    """Single-thread FIFO queue worker with isolated exception handling."""

    def __init__(self, name: str, handler) -> None:
        self._handler = handler
        self._queue: queue.Queue[Any] = queue.Queue()
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    def submit(self, item: Any) -> None:
        self._queue.put(item)

    def stop(self) -> None:
        self._queue.put(_STOP_SENTINEL)

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout=timeout)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP_SENTINEL:
                self._queue.task_done()
                return
            try:
                self._handler(item)
            except Exception:
                print("telegram: worker failed handling an item.", file=sys.stderr)
            finally:
                self._queue.task_done()


class TelegramSurface:
    """Connects `TelegramApi` + `AccessGate` to a `h_ui.core.Controller`."""

    def __init__(
        self,
        api: TelegramApi,
        controller: Any,
        allowed_chat_ids: frozenset[int] | set[int] | tuple[int, ...],
        events_queue: queue.Queue[Any],
        stop_event: threading.Event | None = None,
        *,
        edit_interval: float = 1.0,
        typing_interval: float = 4.5,
    ) -> None:
        self._api = api
        self._controller = controller
        self._access = AccessGate(allowed_chat_ids)
        self._events_queue = events_queue
        self._stop = stop_event if stop_event is not None else threading.Event()
        self._edit_interval = edit_interval
        self._typing_interval = typing_interval

        self._lock = threading.RLock()
        self._cmd_workers: dict[int, _FifoWorker] = {}
        self._event_workers: dict[int, _FifoWorker] = {}
        self._snapshots: dict[int, ChatSnapshot] = {}
        self._turns: dict[tuple[int, str], _TurnView] = {}
        self._active_turn_id: dict[int, str] = {}
        self._menus: dict[int, dict[str, Any]] = {}
        self._wizards: dict[int, dict[str, Any]] = {}
        self._checks: dict[tuple[int, str], str] = {}  # (chat_id, token) -> turn_id

        self._event_router = threading.Thread(
            target=self._route_events_loop,
            name="tg-event-router",
            daemon=True,
        )
        self._event_router.start()

    def _get_cmd_worker(self, chat_id: int) -> _FifoWorker:
        with self._lock:
            worker = self._cmd_workers.get(chat_id)
            if worker is None:
                worker = _FifoWorker(f"tg-cmd-{chat_id}", self._handle_authorized)
                self._cmd_workers[chat_id] = worker
            return worker

    def _get_event_worker(self, chat_id: int) -> _FifoWorker:
        with self._lock:
            worker = self._event_workers.get(chat_id)
            if worker is None:
                worker = _FifoWorker(f"tg-evt-{chat_id}", self._render_event)
                self._event_workers[chat_id] = worker
            return worker

    def _route_events_loop(self) -> None:
        while True:
            event = self._events_queue.get()
            if event is _STOP_SENTINEL:
                self._events_queue.task_done()
                return
            raw_cid = getattr(event, "chat_id", None)
            try:
                cid = int(raw_cid)
            except (TypeError, ValueError):
                self._events_queue.task_done()
                continue
            self._get_event_worker(cid).submit(event)
            self._events_queue.task_done()

    def _send_text(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        parts = list(chunks(text)) or ["(empty)"]
        last_sent: dict[str, Any] = {}
        for idx, part in enumerate(parts):
            markup = reply_markup if idx == len(parts) - 1 else None
            last_sent = self._api.send_message(chat_id, part, reply_markup=markup, retry=retry)
        return last_sent

    def _answer_cb_async(self, query_id: str, text: str = "", *, show_alert: bool = False) -> None:
        if not query_id:
            return

        def _work() -> None:
            with suppress(TelegramError):
                self._api.answer_callback_query(query_id, text=text, show_alert=show_alert)

        threading.Thread(target=_work, daemon=True).start()

    def _prime_snapshot(self, chat_id: int) -> ChatSnapshot | None:
        with self._lock:
            cached = self._snapshots.get(chat_id)
        if cached is not None:
            return cached
        snap = self._controller.dispatch(GetChatSnapshot(str(chat_id)))
        if isinstance(snap, ChatSnapshot):
            with self._lock:
                self._snapshots[chat_id] = snap
            return snap
        return None

    def _fresh_snapshot(self, chat_id: int) -> ChatSnapshot | None:
        snap = self._controller.dispatch(GetChatSnapshot(str(chat_id)))
        if isinstance(snap, ChatSnapshot):
            with self._lock:
                self._snapshots[chat_id] = snap
            return snap
        return None

    def _try_immediate_stop_callback(self, auth: AuthorizedUpdate) -> bool:
        """Handle inline Stop button immediately off the polling thread without blocking."""
        data = auth.payload.get("data")
        if not isinstance(data, str) or not data.startswith("stop:"):
            return False
        msg = auth.payload.get("message")
        mid = msg.get("message_id") if isinstance(msg, dict) else None
        qid = auth.payload.get("id") or ""
        with self._lock:
            active_tid = self._active_turn_id.get(auth.chat_id)
            view = self._turns.get((auth.chat_id, active_tid)) if active_tid else None
        if (
            view is not None
            and view.stop_data
            and secrets.compare_digest(data, view.stop_data)
            and (view.bubble is None or view.bubble.owns_message(mid))
        ):
            if view.bubble is not None:
                view.bubble.mark_stopping()
            self._controller.dispatch(CancelTurn(str(auth.chat_id), view.turn_id, str(auth.update_id)))
            self._answer_cb_async(qid, "Stopping…")
            return True
        self._answer_cb_async(qid, "Expired. That run has already ended.")
        return True

    def _try_immediate_cancel_command(self, auth: AuthorizedUpdate) -> bool:
        text = auth.payload.get("text")
        if not isinstance(text, str):
            return False
        cmd, _ = parse_command(text)
        if cmd != "cancel":
            return False
        with self._lock:
            active_tid = self._active_turn_id.get(auth.chat_id)
            view = self._turns.get((auth.chat_id, active_tid)) if active_tid else None
        if view is not None:
            if view.bubble is not None:
                view.bubble.mark_stopping()
            cancelled = self._controller.dispatch(CancelTurn(str(auth.chat_id), view.turn_id, str(auth.update_id)))
            if cancelled:
                return True
        # No active turn (or already ended) — enqueue cancel handling (wizard/menu or no active run).
        self._get_cmd_worker(auth.chat_id).submit(("cancel_cmd", auth.chat_id))
        return True

    def handle_update(self, update: dict[str, Any]) -> None:
        """Polling-thread entrypoint: authorize, handle fast Stop, dispatch to per-chat worker."""
        auth = self._access.authorize(update)
        if auth is None:
            return
        if auth.kind == "edited_message":
            # An edit is not a send; decline silently unless an interactive wizard prompt is open.
            with self._lock:
                in_wizard = auth.chat_id in self._wizards
            if in_wizard:
                self._get_cmd_worker(auth.chat_id).submit(auth)
            return
        if auth.kind == "callback_query":
            if self._try_immediate_stop_callback(auth):
                return
        elif auth.kind == "message":
            if self._try_immediate_cancel_command(auth):
                return
        self._get_cmd_worker(auth.chat_id).submit(auth)

    def _handle_authorized(self, item: Any) -> None:
        if isinstance(item, tuple) and item[0] == "cancel_cmd":
            cid = item[1]
            with self._lock:
                wizard = self._wizards.pop(cid, None)
                menu = self._menus.pop(cid, None)
            if wizard is not None or menu is not None:
                if menu is not None and menu.get("message_id") is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, menu["message_id"], "Cancelled.", retry=False)
                snap = self._fresh_snapshot(cid)
                markup = build_keyboard(snap) if snap is not None else None
                with suppress(TelegramError):
                    self._send_text(cid, "Cancelled.", reply_markup=markup)
                return
            with suppress(TelegramError):
                self._send_text(cid, "No active run.")
            return
        auth: AuthorizedUpdate = item
        try:
            if auth.kind == "edited_message":
                with self._lock:
                    in_wizard = auth.chat_id in self._wizards
                if in_wizard:
                    self._send_text(
                        auth.chat_id,
                        "Edits don't answer the open prompt. Send a new message, or send /cancel to abort.",
                    )
            elif auth.kind == "callback_query":
                self._handle_callback(auth)
            elif auth.kind == "message":
                self._handle_message(auth)
        except UiError as exc:
            with suppress(TelegramError):
                self._send_text(auth.chat_id, str(exc))
        except TelegramError:
            print("telegram: failed to send response.", file=sys.stderr)

    def _handle_message(self, auth: AuthorizedUpdate) -> None:
        cid = auth.chat_id
        text = auth.payload.get("text")
        if not isinstance(text, str) or not text.strip():
            self._send_text(cid, "Send a text message.")
            return

        cmd, arg = parse_command(text)
        if cmd is not None:
            with self._lock:
                self._wizards.pop(cid, None)
            self._handle_command(cid, auth.update_id, cmd, arg)
            return

        with self._lock:
            wizard = self._wizards.get(cid)
        if wizard is not None:
            self._advance_wizard(cid, text)
            return

        # Ordinary prompt: prime targets on worker if needed, then submit.
        # On mesh, a leading @agent mention routes directly without requiring a sticky selection.
        snap = self._prime_snapshot(cid)
        bypass_picker = snap is not None and snap.backend.kind == "mesh" and parse_mention(text) is not None
        if snap is not None and snap.selected_target_id is None and snap.targets and not bypass_picker:
            self._open_target_picker(cid, page=0)
            return
        with self._lock:
            self._menus.pop(cid, None)
        mid = auth.payload.get("message_id")
        prompt_ref = str(mid) if type(mid) is int and mid > 0 else None
        self._controller.dispatch(
            SubmitPrompt(
                chat_id=str(cid),
                text=text,
                prompt_ref=prompt_ref,
                dedup_key=str(auth.update_id),
            )
        )

    def _handle_command(self, cid: int, update_id: int, cmd: str, arg: str) -> None:
        uid = str(update_id)
        if cmd in ("start", "help"):
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            self._send_text(cid, format_help(snap), reply_markup=build_keyboard(snap))
            return

        if cmd == "menu":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            self._send_text(cid, "Keyboard restored.", reply_markup=build_keyboard(snap))
            return

        if cmd == "hide":
            self._send_text(
                cid,
                "Menu hidden. Send /menu to bring it back.",
                reply_markup={"remove_keyboard": True},
            )
            return

        if cmd == "status":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            self._send_text(cid, format_status(snap), reply_markup=build_keyboard(snap))
            return

        if cmd == "settings":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            self._send_text(cid, format_status(snap, settings_view=True), reply_markup=build_keyboard(snap))
            return

        if cmd == "usage":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            if snap.backend.kind == "agent" and snap.selected_target_id is None and snap.targets:
                self._open_target_picker(cid, page=0)
                return
            if snap.backend.kind == "agent" and snap.active_session is None:
                self._send_text(
                    cid,
                    "No active chat. Open Sessions or send a message to start fresh.",
                    reply_markup=build_keyboard(snap),
                )
                return
            usage = self._controller.dispatch(GetUsage(str(cid)))
            if usage is None:
                return
            target_labels = {
                t.id: (CLI_LABELS.get(t.cli or "", t.label) if snap.backend.kind == "agent" else t.label)
                for t in snap.targets
            }
            self._send_text(cid, format_usage(usage, target_labels=target_labels))
            return

        if cmd == "model":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            if snap.active_turn is not None:
                self._send_text(cid, BUSY_TEXT)
                return
            if snap.selected_target_id is None and snap.targets:
                self._open_target_picker(cid, page=0)
                return
            target = next((t for t in snap.targets if t.id == snap.selected_target_id), None)
            if target is None:
                self._send_text(cid, "Target unavailable.", reply_markup=build_keyboard(snap))
                return
            if target.caps.tuning.model.mode == "fixed":
                self._send_text(
                    cid,
                    f"Local model fixed by the service · {snap.tuning.effective_model}",
                    reply_markup=build_keyboard(snap),
                )
                return
            if "model" not in target.effective_actions:
                self._send_text(cid, "Model selection is not supported for this target.", reply_markup=build_keyboard(snap))
                return
            if arg:
                desired = None if arg.lower() == "default" else arg
                updated = self._controller.dispatch(SetModel(str(cid), desired, dedup_key=uid))
                if isinstance(updated, ChatSnapshot):
                    self._send_text(cid, format_status(updated), reply_markup=build_keyboard(updated))
                return
            self._open_model_picker(cid, snap, target, page=0)
            return

        if cmd == "effort":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            if snap.active_turn is not None:
                self._send_text(cid, BUSY_TEXT)
                return
            if snap.selected_target_id is None and snap.targets:
                self._open_target_picker(cid, page=0)
                return
            target = next((t for t in snap.targets if t.id == snap.selected_target_id), None)
            if target is None or "effort" not in target.effective_actions:
                self._send_text(cid, "Effort selection is not supported for this target.", reply_markup=build_keyboard(snap))
                return
            if arg:
                desired = "" if arg.lower() == "default" else arg.lower()
                updated = self._controller.dispatch(SetEffort(str(cid), desired, dedup_key=uid))
                if isinstance(updated, ChatSnapshot):
                    self._send_text(cid, format_status(updated), reply_markup=build_keyboard(updated))
                return
            self._open_effort_picker(cid, snap, target, page=0)
            return

        if cmd == "memory":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            if snap.active_turn is not None:
                self._send_text(cid, BUSY_TEXT)
                return
            if snap.selected_target_id is None and snap.targets:
                self._open_target_picker(cid, page=0)
                return
            target = next((t for t in snap.targets if t.id == snap.selected_target_id), None)
            if target is None or "memory" not in target.effective_actions:
                self._send_text(cid, "Memory depth is not supported for this target.", reply_markup=build_keyboard(snap))
                return
            self._open_memory_picker(cid, snap, target, page=0)
            return

        if cmd == "recall":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            if snap.active_turn is not None:
                self._send_text(cid, BUSY_TEXT)
                return
            if snap.selected_target_id is None and snap.targets:
                self._open_target_picker(cid, page=0)
                return
            target = next((t for t in snap.targets if t.id == snap.selected_target_id), None)
            if target is None or "memory" not in target.effective_actions:
                self._send_text(cid, "Memory depth is not supported for this target.", reply_markup=build_keyboard(snap))
                return
            new_turns = None if snap.tuning.history_turns == 0 else 0
            updated = self._controller.dispatch(SetMemory(str(cid), new_turns, dedup_key=uid))
            if isinstance(updated, ChatSnapshot):
                self._send_text(cid, format_status(updated), reply_markup=build_keyboard(updated))
            return

        if cmd == "overview":
            entries = self._controller.dispatch(GetOverview(str(cid)))
            snap = self._fresh_snapshot(cid)
            if entries is None or snap is None:
                return
            self._send_text(
                cid,
                format_overview(list(entries), snap.selected_target_id),
                reply_markup=build_keyboard(snap),
            )
            return

        if cmd == "board":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            arg_l = arg.lower()
            if arg_l == "all":
                entries = self._controller.dispatch(GetBoard(str(cid), "all"))
            elif not arg_l:
                if snap.selected_target_id is None and snap.targets:
                    self._open_target_picker(cid, page=0)
                    return
                entries = self._controller.dispatch(GetBoard(str(cid), "target"))
            else:
                targets = self._controller.dispatch(ListTargets(str(cid))) or ()
                match = next((t for t in targets if t.label.lower() == arg_l), None)
                if match is None:
                    self._send_text(
                        cid,
                        "Unknown agent. Use /board or /board all.",
                        reply_markup=build_keyboard(snap),
                    )
                    return
                entries = self._controller.dispatch(GetBoard(str(cid), "target", match.id))
            if entries is None:
                return
            self._send_text(
                cid,
                format_board(list(entries), snap.selected_target_id),
                reply_markup=build_keyboard(snap),
            )
            return

        if cmd == "alerts":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            limit = 10
            if arg:
                if not re.fullmatch(r"[0-9]{1,4}", arg):
                    self._send_text(cid, "Use /alerts or /alerts <count>.", reply_markup=build_keyboard(snap))
                    return
                limit = int(arg)
            alerts = self._controller.dispatch(GetAlerts(str(cid), limit))
            if alerts is None:
                return
            self._send_text(cid, format_alerts(list(alerts)), reply_markup=build_keyboard(snap))
            return

        if cmd == "addticket":
            self._open_addticket_target_picker(cid, page=0)
            return

        if cmd == "lifecycle":
            self._open_lifecycle_target_picker(cid, page=0)
            return

        if cmd == "hire":
            self._start_hire_wizard(cid)
            return

        if cmd == "retire":
            self._open_retire_target_picker(cid, page=0)
            return

        if cmd == "broadcast":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            if snap.backend.kind != "mesh" or "broadcast" not in snap.backend.effective_office_actions:
                self._send_text(cid, "Office broadcast is unavailable.", reply_markup=build_keyboard(snap))
                return
            if arg:
                if "\0" in arg:
                    self._send_text(cid, "A broadcast needs a valid text message.", reply_markup=build_keyboard(snap))
                    return
                self._open_broadcast_confirm(cid, arg)
                return
            with self._lock:
                self._menus.pop(cid, None)
                self._wizards[cid] = {"flow": "broadcast", "step": "text"}
            self._send_text(cid, "Message to broadcast to the whole office? (Send /cancel to abort.)")
            return

        if cmd in ("agents", "cli") or cmd.startswith("cli:"):
            if cmd.startswith("cli:"):
                desired = cmd.partition(":")[2]
                self._switch_target_by_name(cid, desired, uid)
                return
            if cmd == "cli" and arg:
                self._switch_target_by_name(cid, arg.lower(), uid)
                return
            self._open_target_picker(cid, page=0)
            return

        if cmd == "sessions":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            if snap.active_turn is not None:
                self._send_text(cid, BUSY_TEXT)
                return
            if snap.selected_target_id is None and snap.targets:
                self._open_target_picker(cid, page=0)
                return
            self._open_sessions_picker(cid, page=0)
            return

        if cmd == "rename":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            if snap.active_turn is not None:
                self._send_text(cid, BUSY_TEXT)
                return
            if snap.selected_target_id is None and snap.targets:
                self._open_target_picker(cid, page=0)
                return
            target = next((t for t in snap.targets if t.id == snap.selected_target_id), None)
            if target is None or "rename_session" not in target.effective_actions:
                self._send_text(
                    cid,
                    "Renaming conversations is not supported for this target.",
                    reply_markup=build_keyboard(snap),
                )
                return
            if snap.active_session is None:
                self._send_text(
                    cid,
                    "Open a conversation in Sessions or start one with /new first.",
                    reply_markup=build_keyboard(snap),
                )
                return
            if not arg:
                self._send_text(
                    cid,
                    "Use /rename Name with up to 48 characters.",
                    reply_markup=build_keyboard(snap),
                )
                return
            updated = self._controller.dispatch(
                RenameSession(str(cid), snap.active_session.id, arg, dedup_key=uid)
            )
            if isinstance(updated, ChatSnapshot):
                self._send_text(cid, format_status(updated), reply_markup=build_keyboard(updated))
            return

        if cmd == "delete":
            self._open_delete_confirm(cid)
            return

        if cmd == "new":
            snap = self._fresh_snapshot(cid)
            if snap is None:
                return
            if snap.selected_target_id is None and snap.targets:
                self._open_target_picker(cid, page=0)
                return
            if snap.active_turn is not None:
                self._send_text(cid, BUSY_TEXT)
                return
            if snap.backend.kind == "agent":
                prompt = "Start a fresh conversation?"
                if snap.active_session is not None:
                    prompt += " Reopen this one from Sessions."
                menu = build_picker(
                    "new",
                    prompt,
                    [],
                    None,
                    extra_rows=[[("✨ Start fresh", {"reset": True})]],
                )
                sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
                with self._lock:
                    self._menus[cid] = dict(menu, message_id=sent.get("message_id"))
                return
            updated = self._controller.dispatch(NewSession(str(cid), dedup_key=uid))
            if isinstance(updated, ChatSnapshot):
                self._send_text(cid, "Started a fresh conversation thread.", reply_markup=build_keyboard(updated))
            return

        if cmd == "activity":
            choice = arg.lower()
            if choice not in ("", "on", "off"):
                self._send_text(cid, "Use /activity on or /activity off.")
                return
            value: bool | str = "toggle" if not choice else (choice == "on")
            updated = self._controller.dispatch(SetPreference(str(cid), "activity", value, dedup_key=uid))
            if isinstance(updated, ChatSnapshot):
                self._send_text(cid, format_status(updated), reply_markup=build_keyboard(updated))
            return

        self._send_text(cid, f"Unknown command: /{cmd}. Send /help for available commands.")

    def _switch_target_by_name(self, cid: int, name: str, dedup_key: str) -> None:
        targets = self._controller.dispatch(ListTargets(str(cid))) or ()
        match = next(
            (
                t
                for t in targets
                if t.label.lower() == name or (t.cli and t.cli.lower() == name)
            ),
            None,
        )
        if match is None:
            snap = self._fresh_snapshot(cid)
            markup = build_keyboard(snap) if snap is not None else None
            self._send_text(cid, "Target unavailable.", reply_markup=markup)
            return
        updated = self._controller.dispatch(SelectTarget(str(cid), match.id, dedup_key=dedup_key))
        if isinstance(updated, ChatSnapshot):
            self._send_text(cid, format_status(updated), reply_markup=build_keyboard(updated))

    def _open_target_picker(self, cid: int, *, page: int = 0) -> None:
        targets = list(self._controller.dispatch(ListTargets(str(cid))) or ())
        snap = self._fresh_snapshot(cid)
        if snap is None:
            return
        if not targets:
            self._send_text(cid, "No targets available.", reply_markup=build_keyboard(snap))
            return
        if snap.backend.kind == "mesh":
            choices = [(t.id, f"{t.label} [{t.port_type}] — {t.presence}") for t in targets]
            prompt = "Choose an active office agent:"
        else:
            choices = [(t.id, CLI_LABELS.get(t.cli or "", t.label)) for t in targets]
            prompt = "Choose a CLI for this conversation:"
        menu = build_picker("target", prompt, choices, snap.selected_target_id, page=page)
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_model_picker(self, cid: int, snap: ChatSnapshot, target: Any, *, page: int = 0) -> None:
        model_caps = target.caps.tuning.model
        choices: list[tuple[str | None, str]] = [(None, "Service default")] + [
            (choice, choice) for choice in model_caps.choices
        ]
        if len(choices) <= 1:
            if model_caps.mode == "unrestricted":
                self._send_text(
                    cid,
                    "Use /model <name> to choose a model, or /model default to reset.",
                    reply_markup=build_keyboard(snap),
                )
            else:
                self._send_text(cid, "No alternative models configured.", reply_markup=build_keyboard(snap))
            return
        menu = build_picker("model", "Choose a model", choices, snap.tuning.model, page=page)
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_effort_picker(self, cid: int, snap: ChatSnapshot, target: Any, *, page: int = 0) -> None:
        efforts = list(target.caps.tuning.efforts)
        if not efforts:
            self._send_text(cid, "No effort choices configured.", reply_markup=build_keyboard(snap))
            return
        choices: list[tuple[str, str]] = []
        if "" in efforts:
            choices.append(("", "Service default"))
        choices.extend((eff, eff) for eff in efforts if eff)
        selected = snap.tuning.effort if snap.tuning.effort is not None else ("" if "" in efforts else None)
        menu = build_picker("effort", "Choose reasoning effort", choices, selected, page=page)
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_memory_picker(self, cid: int, snap: ChatSnapshot, target: Any, *, page: int = 0) -> None:
        bounds = target.caps.limits.history_turns
        max_turns = bounds.max if bounds is not None else None
        choices = memory_choices(max_turns)
        menu = build_picker(
            "memory",
            "How many previous exchanges should the CLI see? Off still saves new replies.",
            choices,
            snap.tuning.history_turns,
            page=page,
        )
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_sessions_picker(self, cid: int, *, page: int = 0) -> None:
        sessions = list(self._controller.dispatch(ListSessions(str(cid))) or ())
        snap = self._fresh_snapshot(cid)
        if snap is None:
            return
        target = next((t for t in snap.targets if t.id == snap.selected_target_id), None)
        actions = set(target.effective_actions) if target is not None else set()
        choices = [(s.id, s.label) for s in sessions]
        selected = snap.active_session.id if snap.active_session is not None else None
        prompt = "Resume a conversation." if choices else "No saved conversations."
        extra_rows: list[list[tuple[str, dict[str, Any]]]] = []
        if selected is not None:
            if "rename_session" in actions:
                prompt += " Use /rename Name to rename the current one."
            manage_row: list[tuple[str, dict[str, Any]]] = []
            if "rename_session" in actions:
                manage_row.append(("Rename current", {"open": "rename"}))
            if "delete_session" in actions:
                manage_row.append(("Delete current", {"open": "delete"}))
            if manage_row:
                extra_rows.append(manage_row)
            elif "new_session" in actions:
                extra_rows.append([("✨ Start fresh", {"reset": True})])
        elif "new_session" in actions:
            extra_rows.append([("✨ Start fresh", {"reset": True})])
        menu = build_picker(
            "sessions",
            prompt,
            choices,
            selected,
            page=page,
            extra_rows=extra_rows,
        )
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_delete_confirm(self, cid: int) -> None:
        snap = self._fresh_snapshot(cid)
        if snap is None:
            return
        if snap.active_turn is not None:
            self._send_text(cid, BUSY_TEXT)
            return
        if snap.selected_target_id is None and snap.targets:
            self._open_target_picker(cid, page=0)
            return
        target = next((t for t in snap.targets if t.id == snap.selected_target_id), None)
        if target is None or "delete_session" not in target.effective_actions:
            self._send_text(
                cid,
                "Deleting conversations is not supported for this target.",
                reply_markup=build_keyboard(snap),
            )
            return
        if snap.active_session is None:
            self._send_text(
                cid,
                "No active chat. Open Sessions or send a message to start fresh.",
                reply_markup=build_keyboard(snap),
            )
            return
        session = snap.active_session
        menu = build_picker(
            "delete",
            f"Delete the saved conversation “{session.label}”? This cannot be undone.",
            [],
            None,
            extra_rows=[
                [("Delete conversation", {"delete": True, "session_id": session.id, "session_label": session.label})]
            ],
        )
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_addticket_target_picker(self, cid: int, *, page: int = 0) -> None:
        snap = self._fresh_snapshot(cid)
        if snap is None:
            return
        if snap.backend.kind != "mesh" or "board_write" not in snap.backend.effective_office_actions:
            self._send_text(cid, "Adding tickets is unavailable.", reply_markup=build_keyboard(snap))
            return
        targets = list(self._controller.dispatch(ListTargets(str(cid))) or ())
        if not targets:
            self._send_text(cid, "No office agents available.", reply_markup=build_keyboard(snap))
            return
        choices = [(t.id, f"{t.label} [{t.port_type}] — {t.presence}") for t in targets]
        menu = build_picker("addticket_target", "Choose an agent to receive the ticket:", choices, None, page=page)
        menu["target_labels"] = {t.id: t.label for t in targets}
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._wizards.pop(cid, None)
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_addticket_priority_picker(
        self, cid: int, target_id: str, target_label: str, title: str, description: str | None
    ) -> None:
        choices = [("low", "Low"), ("normal", "Normal"), ("high", "High")]
        menu = build_picker("addticket_priority", f"Ticket priority for {target_label}?", choices, "normal")
        menu["ticket"] = {
            "target_id": target_id,
            "target_label": target_label,
            "title": title,
            "description": description,
        }
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_addticket_confirm(
        self,
        cid: int,
        target_id: str,
        target_label: str,
        title: str,
        description: str | None,
        priority: str,
    ) -> None:
        confirm_key = f"ow:ticket:{nonce()}"
        desc_display = f"{title} (same as title)" if description is None else description
        text = (
            f"Confirm: queue ticket for {target_label}?\n"
            f"Title: {title}\n"
            f"Description: {desc_display}\n"
            f"Priority: {priority}"
        )
        menu = build_picker(
            "office_confirm",
            text,
            [],
            None,
            extra_rows=[
                [
                    (
                        "✅ Queue ticket",
                        {
                            "office_write": "add_ticket",
                            "target_id": target_id,
                            "target_label": target_label,
                            "title": title,
                            "description": description,
                            "priority": priority,
                            "confirm_key": confirm_key,
                        },
                    )
                ]
            ],
        )
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_lifecycle_target_picker(self, cid: int, *, page: int = 0) -> None:
        snap = self._fresh_snapshot(cid)
        if snap is None:
            return
        if snap.backend.kind != "mesh" or "agents_admin" not in snap.backend.effective_office_actions:
            self._send_text(cid, "Agent lifecycle controls are unavailable.", reply_markup=build_keyboard(snap))
            return
        targets = list(self._controller.dispatch(ListTargets(str(cid))) or ())
        if not targets:
            self._send_text(cid, "No office agents available.", reply_markup=build_keyboard(snap))
            return
        choices = [(t.id, f"{t.label} [{t.port_type}] — {t.presence}") for t in targets]
        menu = build_picker("lifecycle_target", "Choose an agent to pause or resume:", choices, None, page=page)
        menu["target_meta"] = {t.id: (t.label, t.port_type, t.presence) for t in targets}
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._wizards.pop(cid, None)
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_lifecycle_action_picker(
        self, cid: int, target_id: str, target_label: str, port_type: str, presence: str
    ) -> None:
        snap = self._fresh_snapshot(cid)
        retirable = snap is not None and target_id in snap.retirable_target_ids
        extra_rows: list[list[tuple[str, dict[str, Any]]]] = [
            [
                ("⏸ Pause", {"lifecycle_choose": "pause", "target_id": target_id, "target_label": target_label}),
                ("▶️ Resume", {"lifecycle_choose": "resume", "target_id": target_id, "target_label": target_label}),
            ]
        ]
        if retirable:
            extra_rows.append(
                [("🛑 Retire", {"retire_start": True, "target_id": target_id, "target_label": target_label})]
            )
        menu = build_picker(
            "lifecycle_action",
            f"Choose a lifecycle action for {target_label} [{port_type}] ({presence}):",
            [],
            None,
            extra_rows=extra_rows,
        )
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _start_hire_wizard(self, cid: int) -> None:
        snap = self._fresh_snapshot(cid)
        if snap is None:
            return
        if snap.backend.kind != "mesh" or not ({"agents_admin", "providers"} <= snap.backend.effective_office_actions):
            self._send_text(cid, "Hiring agents is unavailable.", reply_markup=build_keyboard(snap))
            return
        providers = list(self._controller.dispatch(ListProviders(str(cid))) or ())
        if not providers:
            self._send_text(cid, "No office providers available.", reply_markup=build_keyboard(snap))
            return
        with self._lock:
            self._menus.pop(cid, None)
            self._wizards[cid] = {"flow": "hire", "step": "name", "providers": providers}
        self._send_text(
            cid,
            "Name for the new agent? Use lowercase letters, digits, and hyphens (send /cancel to abort).",
            reply_markup={"force_reply": True, "selective": True},
        )

    def _open_hire_provider_picker(self, cid: int, name: str, providers: list[Any], *, page: int = 0) -> None:
        choices = [(p.name, p.name) for p in providers]
        menu = build_picker("hire_provider", f"Choose a provider for {name}:", choices, None, page=page)
        menu["hire"] = {"name": name, "providers": providers}
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_hire_port_picker(self, cid: int, name: str, provider: Any) -> None:
        choices = [(pt, pt) for pt in provider.port_types]
        menu = build_picker("hire_port", f"Choose a port type for {name} ({provider.name}):", choices, None)
        menu["hire"] = {"name": name, "provider": provider}
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_hire_cli_picker(self, cid: int, name: str, provider: Any, port_type: str) -> None:
        choices = [(cli_name, cli_name) for cli_name in provider.clis]
        menu = build_picker("hire_cli", f"Choose a CLI for {name} ({port_type}, {provider.name}):", choices, None)
        menu["hire"] = {"name": name, "provider": provider, "port_type": port_type}
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_hire_model_picker(
        self, cid: int, name: str, provider: Any, port_type: str, cli_name: str, *, page: int = 0
    ) -> None:
        if not provider.models:
            snap = self._fresh_snapshot(cid)
            self._send_text(
                cid,
                "Selected provider has no discovered models for this port type.",
                reply_markup=build_keyboard(snap) if snap else None,
            )
            return
        choices = [(model, model) for model in provider.models]
        menu = build_picker("hire_model", f"Choose a model for {name} ({cli_name}, {provider.name}):", choices, None, page=page)
        menu["hire"] = {"name": name, "provider": provider, "port_type": port_type, "cli": cli_name}
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_hire_confirm(
        self,
        cid: int,
        name: str,
        cli_name: str,
        port_type: str,
        provider_name: str,
        model: str | None,
    ) -> None:
        confirm_key = f"ow:hire:{nonce()}"
        model_display = model if model is not None else "Provider default"
        text = (
            "Confirm: hire new office agent?\n"
            f"Name: {name}\n"
            f"CLI: {cli_name}\n"
            f"Port: {port_type}\n"
            f"Provider: {provider_name}\n"
            f"Model: {model_display}"
        )
        menu = build_picker(
            "office_confirm",
            text,
            [],
            None,
            extra_rows=[
                [
                    (
                        "➕ Confirm hire",
                        {
                            "office_write": "hire",
                            "name": name,
                            "cli": cli_name,
                            "port_type": port_type,
                            "provider": provider_name,
                            "model": model,
                            "confirm_key": confirm_key,
                        },
                    )
                ]
            ],
        )
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_retire_target_picker(self, cid: int, *, page: int = 0) -> None:
        snap = self._fresh_snapshot(cid)
        if snap is None:
            return
        if snap.backend.kind != "mesh" or "agents_admin" not in snap.backend.effective_office_actions:
            self._send_text(cid, "Agent retirement is unavailable.", reply_markup=build_keyboard(snap))
            return
        targets = list(self._controller.dispatch(ListTargets(str(cid))) or ())
        snap = self._fresh_snapshot(cid)
        if snap is None:
            return
        eligible = [t for t in targets if t.id in snap.retirable_target_ids]
        if not eligible:
            self._send_text(
                cid,
                "No eligible agents to retire. Switch away from the active agent first if you want to retire it.",
                reply_markup=build_keyboard(snap),
            )
            return
        choices = [(t.id, f"{t.label} [{t.port_type}] — {t.presence}") for t in eligible]
        menu = build_picker("retire_target", "Choose an agent to retire:", choices, None, page=page)
        menu["target_labels"] = {t.id: t.label for t in eligible}
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._wizards.pop(cid, None)
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _start_retire_typing(self, cid: int, target_id: str, target_label: str) -> None:
        snap = self._fresh_snapshot(cid)
        if snap is None:
            return
        if target_id not in snap.retirable_target_ids:
            self._send_text(
                cid,
                "That agent cannot be retired while it is selected or unavailable.",
                reply_markup=build_keyboard(snap),
            )
            return
        with self._lock:
            self._menus.pop(cid, None)
            self._wizards[cid] = {
                "flow": "retire",
                "step": "confirm_name",
                "target_id": target_id,
                "target_label": target_label,
            }
        self._send_text(
            cid,
            f"⚠️ Retire {target_label}?\n"
            f"Type the exact agent name ({target_label}) to continue, or send /cancel to abort.",
            reply_markup={"force_reply": True, "selective": True},
        )

    def _open_retire_confirm(self, cid: int, target_id: str, target_label: str, confirm_name: str) -> None:
        confirm_key = f"ow:retire:{nonce()}"
        menu = build_picker(
            "office_confirm",
            f"⚠️ Final confirmation: retire {target_label}? This cannot be undone.",
            [],
            None,
            extra_rows=[
                [
                    (
                        "🛑 Confirm retire",
                        {
                            "office_write": "retire",
                            "target_id": target_id,
                            "target_label": target_label,
                            "confirm_name": confirm_name,
                            "confirm_key": confirm_key,
                        },
                    )
                ]
            ],
        )
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_lifecycle_confirm(self, cid: int, target_id: str, target_label: str, action_name: str) -> None:
        confirm_key = f"ow:{action_name}:{nonce()}"
        menu = build_picker(
            "office_confirm",
            f"Confirm: queue {action_name} for {target_label}?",
            [],
            None,
            extra_rows=[
                [
                    (
                        f"✅ Confirm {action_name}",
                        {
                            "office_write": action_name,
                            "target_id": target_id,
                            "target_label": target_label,
                            "confirm_key": confirm_key,
                        },
                    )
                ]
            ],
        )
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _open_broadcast_confirm(self, cid: int, text: str) -> None:
        confirm_key = f"ow:broadcast:{nonce()}"
        prompt = (
            "⚠️ Confirm office-wide broadcast?\n"
            "This sends one message to the whole office (every enrolled colleague plus the host copy) "
            "and cannot be undone.\n\n"
            f"Message:\n{text}"
        )
        menu = build_picker(
            "office_confirm",
            prompt,
            [],
            None,
            extra_rows=[
                [("📢 Queue broadcast", {"office_write": "broadcast", "text": text, "confirm_key": confirm_key})]
            ],
        )
        sent = self._send_text(cid, menu["text"], reply_markup=menu["markup"])
        with self._lock:
            self._menus[cid] = dict(menu, message_id=sent.get("message_id"))

    def _advance_wizard(self, cid: int, text: str) -> None:
        with self._lock:
            wizard = self._wizards.get(cid)
        if wizard is None:
            return
        flow = wizard.get("flow")
        step = wizard.get("step")
        if flow == "addticket":
            if step == "title":
                title = text.strip()
                if not title or "\0" in title:
                    self._send_text(cid, "Ticket title cannot be empty. Send a title, or /cancel to abort.")
                    return
                with self._lock:
                    wizard["title"] = title
                    wizard["step"] = "description"
                self._send_text(cid, "Ticket description? Send - to reuse the title (or /cancel to abort).")
                return
            if step == "description":
                raw = text.strip()
                if not raw or "\0" in raw:
                    self._send_text(cid, "Send a description, - to reuse the title, or /cancel to abort.")
                    return
                description = None if raw == "-" else raw
                with self._lock:
                    self._wizards.pop(cid, None)
                self._open_addticket_priority_picker(
                    cid,
                    wizard["target_id"],
                    wizard["target_label"],
                    wizard["title"],
                    description,
                )
                return
        if flow == "broadcast" and step == "text":
            body = text.strip()
            if not body or "\0" in body:
                self._send_text(cid, "Broadcast message cannot be empty. Send a message, or /cancel to abort.")
                return
            with self._lock:
                self._wizards.pop(cid, None)
            self._open_broadcast_confirm(cid, body)
            return
        if flow == "hire" and step == "name":
            name = text.strip()
            if not colleague_name(name):
                self._send_text(
                    cid,
                    "Invalid or reserved agent name. Use lowercase letters, digits, and hyphens (or /cancel to abort).",
                )
                return
            existing = list(self._controller.dispatch(ListTargets(str(cid))) or ())
            if any(t.label == name for t in existing):
                self._send_text(cid, "An agent with that name already exists. Choose another name (or /cancel to abort).")
                return
            providers = wizard["providers"]
            with self._lock:
                self._wizards.pop(cid, None)
            self._open_hire_provider_picker(cid, name, providers, page=0)
            return
        if flow == "retire" and step == "confirm_name":
            expected = wizard["target_label"]
            if text != expected:
                self._send_text(
                    cid,
                    f"Name did not match. Type {expected} exactly, or send /cancel to abort.",
                )
                return
            target_id = wizard["target_id"]
            with self._lock:
                self._wizards.pop(cid, None)
            self._open_retire_confirm(cid, target_id, expected, text)
            return
        with self._lock:
            self._wizards.pop(cid, None)

    def _handle_callback(self, auth: AuthorizedUpdate) -> None:
        cid = auth.chat_id
        qid = auth.payload.get("id") or ""
        data = auth.payload.get("data") or ""
        msg = auth.payload.get("message")
        mid = msg.get("message_id") if isinstance(msg, dict) else None

        if isinstance(data, str) and data.startswith("check:"):
            token = data.partition(":")[2]
            with self._lock:
                turn_id = self._checks.get((cid, token))
            if not turn_id:
                self._answer_cb_async(qid, "Status check expired.")
                return
            self._answer_cb_async(qid, "Checking status…")
            result = self._controller.dispatch(CheckTurnStatus(str(cid), turn_id))
            if result is None:
                return
            if result.recovered_text and result.recovered_text.strip():
                with self._lock:
                    self._checks.pop((cid, token), None)
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_reply_markup(cid, mid)
                self._send_text(cid, result.recovered_text)
            else:
                self._send_text(cid, f"Turn status · {result.summary}")
            return

        with self._lock:
            busy = cid in self._active_turn_id
            menu = self._menus.get(cid)
        key, _, index = data.partition(":") if isinstance(data, str) else ("", "", "")
        if (
            busy
            or not menu
            or key != menu["id"]
            or mid != menu.get("message_id")
            or not re.fullmatch(r"[0-9]{1,2}", index)
            or int(index) >= len(menu["actions"])
        ):
            self._answer_cb_async(qid, "Expired. Open the menu again.")
            return

        with self._lock:
            if cid in self._active_turn_id or self._menus.get(cid) is not menu:
                self._answer_cb_async(qid, "Expired. Open the menu again.")
                return
            del self._menus[cid]

        action = menu["actions"][int(index)]
        self._answer_cb_async(qid)
        uid = str(auth.update_id)
        closed = "Cancelled." if action.get("dismiss") else menu["text"]
        updated: ChatSnapshot | None = None

        if "page" in action:
            with suppress(TelegramError):
                self._api.edit_message_text(cid, mid, closed, retry=False)
            if menu["field"] == "target":
                self._open_target_picker(cid, page=action["page"])
            elif menu["field"] == "sessions":
                self._open_sessions_picker(cid, page=action["page"])
            elif menu["field"] == "addticket_target":
                self._open_addticket_target_picker(cid, page=action["page"])
            elif menu["field"] == "lifecycle_target":
                self._open_lifecycle_target_picker(cid, page=action["page"])
            elif menu["field"] == "retire_target":
                self._open_retire_target_picker(cid, page=action["page"])
            elif menu["field"] == "hire_provider":
                hire = menu["hire"]
                self._open_hire_provider_picker(cid, hire["name"], hire["providers"], page=action["page"])
            elif menu["field"] == "hire_model":
                hire = menu["hire"]
                self._open_hire_model_picker(
                    cid, hire["name"], hire["provider"], hire["port_type"], hire["cli"], page=action["page"]
                )
            elif menu["field"] in ("model", "effort", "memory"):
                snap = self._fresh_snapshot(cid)
                target = next((t for t in snap.targets if t.id == snap.selected_target_id), None) if snap else None
                if snap is not None and target is not None:
                    if menu["field"] == "model":
                        self._open_model_picker(cid, snap, target, page=action["page"])
                    elif menu["field"] == "effort":
                        self._open_effort_picker(cid, snap, target, page=action["page"])
                    else:
                        self._open_memory_picker(cid, snap, target, page=action["page"])
            return

        if action.get("open") == "rename":
            if mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_text(cid, mid, closed, retry=False)
            self._send_text(cid, "Type /rename followed by a name, for example /rename Research.")
            return

        if action.get("open") == "delete":
            if mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_text(cid, mid, closed, retry=False)
            self._open_delete_confirm(cid)
            return

        if action.get("retire_start"):
            if mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_text(cid, mid, closed, retry=False)
            self._start_retire_typing(cid, action["target_id"], action["target_label"])
            return

        if "lifecycle_choose" in action:
            if mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_text(cid, mid, closed, retry=False)
            self._open_lifecycle_confirm(
                cid,
                action["target_id"],
                action["target_label"],
                action["lifecycle_choose"],
            )
            return

        if "office_write" in action:
            write_kind = action["office_write"]
            confirm_key = action["confirm_key"]
            # Clear confirmation buttons immediately before network I/O.
            pending_label = "Admitting…" if write_kind in ("hire", "retire") else "Queuing…"
            if mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_text(cid, mid, pending_label, retry=False)
            try:
                if write_kind == "add_ticket":
                    result = self._controller.dispatch(
                        AddTicket(
                            str(cid),
                            action["target_id"],
                            action["title"],
                            action["description"],
                            action["priority"],
                            dedup_key=confirm_key,
                            confirmed=True,
                        )
                    )
                elif write_kind in ("pause", "resume"):
                    result = self._controller.dispatch(
                        ControlTarget(
                            str(cid),
                            action["target_id"],
                            write_kind,
                            dedup_key=confirm_key,
                            confirmed=True,
                        )
                    )
                elif write_kind == "broadcast":
                    result = self._controller.dispatch(
                        Broadcast(
                            str(cid),
                            action["text"],
                            dedup_key=confirm_key,
                            confirmed=True,
                        )
                    )
                elif write_kind == "hire":
                    result = self._controller.dispatch(
                        HireAgent(
                            str(cid),
                            action["name"],
                            action["cli"],
                            action["port_type"],
                            action["provider"],
                            action["model"],
                            dedup_key=confirm_key,
                            confirmed=True,
                        )
                    )
                elif write_kind == "retire":
                    result = self._controller.dispatch(
                        RetireAgent(
                            str(cid),
                            action["target_id"],
                            action["confirm_name"],
                            dedup_key=confirm_key,
                            confirmed=True,
                        )
                    )
                else:
                    raise UiError("Unsupported office action.")
            except UiError as exc:
                fail_text = (
                    "Could not admit hire request."
                    if write_kind == "hire"
                    else "Could not admit retirement."
                    if write_kind == "retire"
                    else "Could not queue office action."
                )
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, fail_text, retry=False)
                snap = self._fresh_snapshot(cid)
                markup = build_keyboard(snap) if snap is not None else None
                self._send_text(cid, str(exc), reply_markup=markup)
                return

            if not isinstance(result, OfficeWriteResult):
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, "Duplicate request ignored.", retry=False)
                return

            if write_kind == "hire":
                done_text = (
                    f"✅ Hire admitted for {result.target_label} "
                    f"({action['cli']}, {action['port_type']}, {action['provider']}). "
                    "The host will enrol it shortly."
                )
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, done_text, retry=False)
                with suppress(UiError):
                    self._controller.dispatch(ListTargets(str(cid)))
                    self._fresh_snapshot(cid)
                return

            if write_kind == "retire":
                done_text = (
                    f"✅ Retirement admitted for {result.target_label}. "
                    "The host will remove it shortly."
                )
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, done_text, retry=False)
                with suppress(UiError):
                    self._controller.dispatch(ListTargets(str(cid)))
                    self._fresh_snapshot(cid)
                return

            if write_kind == "add_ticket":
                done_text = (
                    f"✅ Ticket queued for {result.target_label}: "
                    f"{action['title']} [{action['priority']}]."
                )
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, done_text, retry=False)
                return

            if write_kind == "broadcast":
                done_text = "✅ Broadcast queued for All (office-wide; check the office feed to inspect delivery)."
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, done_text, retry=False)
                return

            done_text = f"✅ {write_kind.capitalize()} queued for {result.target_label}."
            if mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_text(cid, mid, done_text, retry=False)
            undo_action = "resume" if write_kind == "pause" else "pause"
            undo_menu = build_picker(
                "lifecycle_undo",
                f"{write_kind.capitalize()} queued for {result.target_label}.",
                [],
                None,
                extra_rows=[
                    [
                        (
                            f"↩ Undo ({undo_action})",
                            {
                                "lifecycle_choose": undo_action,
                                "target_id": result.target_id,
                                "target_label": result.target_label,
                            },
                        )
                    ]
                ],
            )
            sent = self._send_text(cid, undo_menu["text"], reply_markup=undo_menu["markup"])
            with self._lock:
                self._menus[cid] = dict(undo_menu, message_id=sent.get("message_id"))
            return

        if action.get("delete"):
            session_id = action["session_id"]
            label = action["session_label"]
            try:
                updated = self._controller.dispatch(
                    DeleteSession(str(cid), session_id, dedup_key=uid, confirmed=True)
                )
            except UiError as exc:
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, "Could not delete conversation.", retry=False)
                snap = self._fresh_snapshot(cid)
                markup = build_keyboard(snap) if snap is not None else None
                self._send_text(cid, str(exc), reply_markup=markup)
                return
            if isinstance(updated, ChatSnapshot):
                closed = f"Deleted “{label}”. Open Sessions or send a message to start fresh."
            else:
                closed = "Could not delete conversation."
        elif action.get("reset"):
            updated = self._controller.dispatch(NewSession(str(cid), dedup_key=uid))
            closed = "New conversation started." if updated is not None else "Could not start a new conversation."
        elif "value" in action:
            field = menu["field"]
            value = action["value"]
            if field == "target":
                updated = self._controller.dispatch(SelectTarget(str(cid), value, dedup_key=uid))
                closed += " ✓"
            elif field == "sessions":
                updated = self._controller.dispatch(SelectSession(str(cid), value, dedup_key=uid))
                closed += " ✓"
            elif field == "model":
                updated = self._controller.dispatch(SetModel(str(cid), value, dedup_key=uid))
                closed += " ✓"
            elif field == "effort":
                updated = self._controller.dispatch(SetEffort(str(cid), value, dedup_key=uid))
                closed += " ✓"
            elif field == "memory":
                updated = self._controller.dispatch(SetMemory(str(cid), value, dedup_key=uid))
                closed += " ✓"
            elif field == "addticket_target":
                label = menu.get("target_labels", {}).get(value, value)
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, f"Add ticket · {label} ✓", retry=False)
                with self._lock:
                    self._wizards[cid] = {
                        "flow": "addticket",
                        "step": "title",
                        "target_id": value,
                        "target_label": label,
                    }
                self._send_text(cid, f"Ticket title for {label}? (Send /cancel to abort.)")
                return
            elif field == "addticket_priority":
                ticket = menu["ticket"]
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, f"Priority · {value} ✓", retry=False)
                self._open_addticket_confirm(
                    cid,
                    ticket["target_id"],
                    ticket["target_label"],
                    ticket["title"],
                    ticket["description"],
                    value,
                )
                return
            elif field == "lifecycle_target":
                label, port_type, presence = menu.get("target_meta", {}).get(value, (value, "unknown", "unknown"))
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, f"Lifecycle · {label} ✓", retry=False)
                self._open_lifecycle_action_picker(cid, value, label, port_type, presence)
                return
            elif field == "retire_target":
                label = menu.get("target_labels", {}).get(value, value)
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, f"Retire · {label} ✓", retry=False)
                self._start_retire_typing(cid, value, label)
                return
            elif field == "hire_provider":
                hire = menu["hire"]
                provider = next((p for p in hire["providers"] if p.name == value), None)
                if provider is None:
                    self._send_text(cid, "Selected provider is unavailable.")
                    return
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, f"Provider · {provider.name} ✓", retry=False)
                self._open_hire_port_picker(cid, hire["name"], provider)
                return
            elif field == "hire_port":
                hire = menu["hire"]
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, f"Port · {value} ✓", retry=False)
                self._open_hire_cli_picker(cid, hire["name"], hire["provider"], value)
                return
            elif field == "hire_cli":
                hire = menu["hire"]
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, f"CLI · {value} ✓", retry=False)
                if hire["port_type"] == "tmux":
                    self._open_hire_confirm(cid, hire["name"], value, "tmux", hire["provider"].name, None)
                else:
                    self._open_hire_model_picker(cid, hire["name"], hire["provider"], hire["port_type"], value, page=0)
                return
            elif field == "hire_model":
                hire = menu["hire"]
                if mid is not None:
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, mid, f"Model · {value} ✓", retry=False)
                self._open_hire_confirm(
                    cid, hire["name"], hire["cli"], hire["port_type"], hire["provider"].name, value
                )
                return

        if mid is not None:
            with suppress(TelegramError):
                self._api.edit_message_text(cid, mid, closed, retry=False)

        if isinstance(updated, ChatSnapshot):
            self._send_text(cid, format_status(updated), reply_markup=build_keyboard(updated))

    # ------------------------------------------------------------------
    # UiEvent rendering (per-chat FIFO event worker)
    # ------------------------------------------------------------------

    def _render_event(self, event: Any) -> None:
        cid = int(event.chat_id)

        if isinstance(event, ChatStateChanged):
            with self._lock:
                self._snapshots[cid] = event.snapshot
            return

        if isinstance(event, SessionWarning):
            with suppress(TelegramError):
                self._send_text(cid, "⚠️ " + event.message)
            return

        if isinstance(event, OfficeAlert):
            with suppress(TelegramError):
                self._send_text(cid, format_alert(event))
            return

        if isinstance(event, TurnBusy):
            with suppress(TelegramError):
                self._send_text(cid, BUSY_TEXT)
            return

        if isinstance(event, TurnStarted):
            with self._lock:
                snap = self._snapshots.get(cid)
            show_activity = bool(snap.preferences.activity) if snap is not None else True
            streaming = bool(event.selected_path.supports_streaming)
            stop_data = f"stop:{nonce()}" if (event.cancellable and streaming) else None
            bubble: LiveBubble | None = None
            if streaming:
                bubble = LiveBubble(
                    self._api,
                    cid,
                    event.target_label,
                    stop_data,
                    show_activity=show_activity,
                    edit_interval=self._edit_interval,
                    typing_interval=self._typing_interval,
                )
            view = _TurnView(
                turn_id=event.turn_id,
                bubble=bubble,
                stop_data=stop_data,
                prompt_ref=event.prompt_ref,
                target_label=event.target_label,
                streaming=streaming,
            )
            with self._lock:
                self._turns[(cid, event.turn_id)] = view
                self._active_turn_id[cid] = event.turn_id
            if bubble is not None:
                with suppress(TelegramError):
                    bubble.start()
            return

        if isinstance(event, TurnAccepted):
            with self._lock:
                view = self._turns.get((cid, event.turn_id))
            prompt_mid = None
            if event.prompt_ref and event.prompt_ref.isdigit():
                prompt_mid = int(event.prompt_ref)
            reacted = False
            if prompt_mid:
                if view is not None and view.bubble is not None:
                    reacted = view.bubble.react_received(prompt_mid)
                else:
                    try:
                        self._api.set_message_reaction(cid, prompt_mid, "👀")
                        reacted = True
                    except TelegramError:
                        reacted = False
            # Async non-streaming fallback confirmation (tmux path).
            if not event.selected_path.supports_streaming:
                unverified = "delivery_unverified" in event.warnings
                if not reacted or event.routed_implicitly or unverified:
                    notice = f"✅ Sent to {event.target_label}."
                    if unverified:
                        notice += " A prior delivery remains unverified; this send is fresh evidence."
                    with suppress(TelegramError):
                        self._send_text(cid, notice)
            return

        if isinstance(event, TurnRejected):
            view = self._pop_turn(cid, event.turn_id)
            text = f"Request rejected · {event.reason_code}"
            if view is not None and view.bubble is not None:
                with suppress(TelegramError):
                    view.bubble.finish(text, outcome="failed", has_output=False)
            else:
                with suppress(TelegramError):
                    self._send_text(cid, text)
            return

        if isinstance(event, TurnStopping):
            with self._lock:
                view = self._turns.get((cid, event.turn_id))
            if view is not None and view.bubble is not None:
                view.bubble.mark_stopping()
            return

        if isinstance(event, TurnProgress):
            with self._lock:
                view = self._turns.get((cid, event.turn_id))
            if view is not None and view.bubble is not None:
                view.bubble.on_progress(event.kind, call_id=event.call_id, name=event.name, state=event.state)
            return

        if isinstance(event, TurnTextDelta):
            with self._lock:
                view = self._turns.get((cid, event.turn_id))
            if view is not None and view.bubble is not None:
                view.bubble.on_text_delta(event.segment_id, event.delta)
            return

        if isinstance(event, TurnTextReplace):
            with self._lock:
                view = self._turns.get((cid, event.turn_id))
            if view is not None and view.bubble is not None:
                view.bubble.on_text_replace(event.segment_id, event.text)
            return

        if isinstance(event, TurnTerminal):
            view = self._pop_turn(cid, event.turn_id)
            bubble = view.bubble if view is not None else None
            text, has_output = self._format_terminal(event, bubble)
            if bubble is not None:
                with suppress(TelegramError):
                    bubble.finish(text, outcome=event.outcome, has_output=has_output)
            else:
                with suppress(TelegramError):
                    self._send_text(cid, text)
            if event.can_check_status:
                token = nonce()
                with self._lock:
                    self._checks[(cid, token)] = event.turn_id
                markup = {"inline_keyboard": [[{"text": "🔍 Check status", "callback_data": f"check:{token}"}]]}
                with suppress(TelegramError):
                    self._send_text(cid, "Use Check status to verify the outcome before retrying.", reply_markup=markup)

    @staticmethod
    def _format_terminal(event: TurnTerminal, bubble: LiveBubble | None) -> tuple[str, bool]:
        if event.outcome == "completed":
            if isinstance(event.final_text, str) and event.final_text.strip():
                return event.final_text, True
            if "reply_unavailable" in event.warnings:
                return REPLY_UNAVAILABLE_TEXT, False
            return "Completed without text.", False
        if event.outcome == "cancelled":
            return (bubble.cancelled_text() if bubble is not None else "⏹ Stopped."), False
        if event.outcome == "failed":
            if "storage_failed" in event.warnings and isinstance(event.final_text, str) and event.final_text.strip():
                return "Could not save this exchange.\n\n" + event.final_text, True
            code = event.error_code or "error"
            return f"Run failed · {code}", False
        if "reply_unavailable" in event.warnings:
            return REPLY_UNAVAILABLE_TEXT, False
        return UNCERTAIN_TEXT, False

    def _pop_turn(self, chat_id: int, turn_id: str) -> _TurnView | None:
        with self._lock:
            view = self._turns.pop((chat_id, turn_id), None)
            if self._active_turn_id.get(chat_id) == turn_id:
                self._active_turn_id.pop(chat_id, None)
            return view

    def run_polling(self, *, poll_timeout: int = 25) -> None:
        """Register initial slash commands (best-effort) and long-poll until stopped."""
        commands: list[dict[str, str]] | None = None
        if self._access.allowed_private_ids:
            first_cid = min(self._access.allowed_private_ids)
            with suppress(UiError):
                snap = self._fresh_snapshot(first_cid)
                if snap is not None:
                    commands = build_commands(snap)
        poll(self._api, self.handle_update, self._stop, commands=commands, poll_timeout=poll_timeout)

    def stop(self, *, timeout_s: float = 3.0) -> None:
        """Stop polling, cancel active turns in Core, and drain workers within `timeout_s`."""
        self._stop.set()
        self._api.abort_poll()
        with suppress(Exception):
            self._controller.dispatch(Shutdown(timeout_s=timeout_s))
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        with self._lock:
            cmd_workers = list(self._cmd_workers.values())
            turns = list(self._turns.values())
        for view in turns:
            if view.bubble is not None:
                view.bubble.close()
        for worker in cmd_workers:
            worker.stop()
        for worker in cmd_workers:
            worker.join(timeout=max(0.0, deadline - time.monotonic()))
        self._events_queue.put(_STOP_SENTINEL)
        self._event_router.join(timeout=max(0.0, deadline - time.monotonic()))
        with self._lock:
            event_workers = list(self._event_workers.values())
        for worker in event_workers:
            worker.stop()
        for worker in event_workers:
            worker.join(timeout=max(0.0, deadline - time.monotonic()))
