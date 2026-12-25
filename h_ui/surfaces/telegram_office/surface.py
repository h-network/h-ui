"""Telegram surface for an `h-mesh` office (`h_ui.surfaces.telegram_office`).

Reuses `h_ui.surfaces.telegram.{api,access,bubble}` without modifying them.
"""
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, field
import queue
import re
import sys
import threading
import time
from typing import Any

from h_ui.office import Alert, Attachment, Event, OfficeError, Snapshot
from h_ui.office.contract import (
    valid_attachment_filename,
    valid_attachment_mime_type,
)
from h_ui.office.models import ATTACHMENT_MAX_BYTES, ATTACHMENT_MAX_CAPTION_BYTES
from h_ui.surfaces.telegram.access import AccessGate, AuthorizedUpdate
from h_ui.surfaces.telegram.api import TelegramApi, TelegramError, chunks, poll, utf16_len
from h_ui.surfaces.telegram.bubble import EMPTY_MARKUP, LiveBubble

from .keyboard import (
    HIRE_CLIS,
    HIRE_EFFORTS,
    HIRE_PORT_TYPES,
    POC_STUB_COMMANDS,
    agent_badge,
    build_office_commands,
    build_office_keyboard,
    build_picker,
    can_broadcast,
    format_accounts,
    format_alert,
    format_alerts,
    format_board,
    format_dead,
    format_delivery,
    format_help,
    format_history,
    format_overview,
    format_status,
    format_usage,
    has_any_grant,
    has_grant,
    nonce,
    parse_mention,
    parse_office_input,
    selected_agent_obj,
    valid_hire_name,
)

_STOP_SENTINEL = object()
TELEGRAM_GETFILE_MAX_BYTES = 20 * 1024 * 1024
TELEGRAM_CAPTION_MAX_UTF16 = 1024
NON_TEXT_STUB = "Voice, audio, video, and sticker messages are not supported. Send plain text, a photo, or a document."


def _format_size_limit(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MiB"
    if size >= 1024:
        return f"{size / 1024:.1f} KiB"
    return f"{size} B"
BROADCAST_WARNING = (
    "Broadcast to every registered participant, including host? "
    "Only the sender is excluded. The server cannot limit delivery to the roster you reviewed. "
    "The host will dead-letter its copy of a plain message, so delivery may be partial."
)


class OfficeStartGate:
    """Blocks `Controller`'s `before_submit(turn_id)` until Thinking bubble starts (or timeout/close)."""

    def __init__(self, *, timeout_s: float = 5.0) -> None:
        self._timeout_s = max(0.1, float(timeout_s))
        self._lock = threading.Lock()
        self._events: dict[str, threading.Event] = {}
        self._ready: set[str] = set()
        self._closed = False

    def wait(self, turn_id: str) -> None:
        with self._lock:
            if self._closed or turn_id in self._ready:
                self._ready.discard(turn_id)
                return
            ev = self._events.setdefault(turn_id, threading.Event())
        ev.wait(timeout=self._timeout_s)
        with self._lock:
            self._events.pop(turn_id, None)
            self._ready.discard(turn_id)

    def release(self, turn_id: str) -> None:
        with self._lock:
            ev = self._events.pop(turn_id, None)
            if ev is not None:
                ev.set()
            else:
                if len(self._ready) > 64:
                    self._ready.clear()
                self._ready.add(turn_id)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            events = list(self._events.values())
            self._events.clear()
            self._ready.clear()
        for ev in events:
            ev.set()


@dataclass
class _PendingMenu:
    kind: str
    title: str
    items: list[tuple[str, dict[str, Any]]]
    menu_nonce: str
    message_id: int | None
    revision: int
    actions: dict[str, dict[str, Any]]
    data: dict[str, Any] = field(default_factory=dict)
    page: int = 0
    expires_at: float = 0.0


@dataclass
class _PendingWizard:
    kind: str  # "ticket_title" | "ticket_desc" | "ticket_prio" | "hire_name" | "retire_type" | "broadcast_text"
    revision: int
    data: dict[str, Any] = field(default_factory=dict)
    expires_at: float = 0.0


class _FifoWorker:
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

    def wait_drained(self, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            if self._queue.unfinished_tasks == 0:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.01)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP_SENTINEL:
                self._queue.task_done()
                return
            try:
                self._handler(item)
            except Exception:
                print("telegram_office: worker failed handling an item.", file=sys.stderr, flush=True)
            finally:
                self._queue.task_done()


class OfficeTelegramSurface:
    """Connects `TelegramApi` + `AccessGate` + `LiveBubble` to `h_ui.office.Controller`."""

    def __init__(
        self,
        api: TelegramApi,
        controller: Any,
        allowed_chat_id: int,
        events_queue: queue.Queue[Any],
        stop_event: threading.Event | None = None,
        *,
        alert_push: bool = True,
        start_gate: OfficeStartGate | None = None,
        voice=None,
        edit_interval: float = 1.0,
        typing_interval: float = 4.5,
        confirm_timeout_s: float = 120.0,
    ) -> None:
        if type(allowed_chat_id) is not int or allowed_chat_id <= 0:
            raise ValueError("allowed_chat_id must be a single positive integer.")
        self._allowed_chat_ids: tuple[int, ...] = (allowed_chat_id,)
        self._chat_id = allowed_chat_id
        self._alert_push = bool(alert_push)
        self._alert_chat_ids: tuple[int, ...] = (allowed_chat_id,) if self._alert_push else ()

        self._api = api
        self._controller = controller
        self._access = AccessGate(frozenset({allowed_chat_id}))
        self._events_queue = events_queue
        self._stop = stop_event if stop_event is not None else threading.Event()
        self._start_gate = start_gate
        self._voice = voice
        self._voice_revision = 0
        self._edit_interval = edit_interval
        self._typing_interval = typing_interval
        self._confirm_timeout_s = max(0.01, float(confirm_timeout_s))

        self._lock = threading.RLock()
        self._local = threading.local()
        self._snapshot: Snapshot | None = None
        self._bubbles: dict[str, LiveBubble] = {}
        self._pending_menus: dict[int, _PendingMenu] = {}
        self._pending_wizards: dict[int, _PendingWizard] = {}
        self._retry_buttons: dict[str, tuple[str, int | None, int]] = {}  # cb_data -> (turn_id, msg_id, chat_id)
        self._swap_watchers: set[str] = set()
        self._turn_chats: dict[str, int] = {}
        self._active_send_chat: int | None = None
        self._fatal_error: str | None = None
        self._aux_threads: set[threading.Thread] = set()

        self._cmd_worker = _FifoWorker("tg-off-cmd", self._process_update)
        self._event_worker = _FifoWorker("tg-off-ev", self._handle_event)
        self._event_pump = threading.Thread(target=self._pump_events, name="tg-off-pump", daemon=True)
        self._event_pump.start()

    def _active_chat_id(self) -> int:
        cid = getattr(self._local, "chat_id", None)
        return cid if type(cid) is int else self._chat_id

    def _remember_turn_chat(self, turn_id: str | None, chat_id: int) -> None:
        if not turn_id:
            return
        with self._lock:
            self._turn_chats[turn_id] = chat_id
            while len(self._turn_chats) > 256:
                self._turn_chats.pop(next(iter(self._turn_chats)))

    def _chat_for_turn(self, turn_id: str | None) -> int:
        with self._lock:
            if turn_id and turn_id in self._turn_chats:
                return self._turn_chats[turn_id]
            return self._chat_id

    def _has_turn_chat(self, turn_id: str | None) -> bool:
        if not turn_id:
            return False
        with self._lock:
            return turn_id in self._turn_chats

    @property
    def fatal_error(self) -> str | None:
        with self._lock:
            return self._fatal_error

    def _release_gate(self, turn_id: str | None) -> None:
        if turn_id and self._start_gate is not None:
            self._start_gate.release(turn_id)

    def _is_dup(self, dedup_key: str) -> bool:
        fn = getattr(self._controller, "is_duplicate", None)
        return bool(callable(fn) and fn(dedup_key))

    def _spawn_aux(self, fn, *args) -> None:
        def _run() -> None:
            try:
                fn(*args)
            except Exception:
                pass
            finally:
                with self._lock:
                    self._aux_threads.discard(threading.current_thread())

        t = threading.Thread(target=_run, daemon=True)
        with self._lock:
            self._aux_threads.add(t)
        t.start()

    def _answer_cb_async(self, query_id: str, text: str = "") -> None:
        if not query_id:
            return

        def _work() -> None:
            with suppress(TelegramError):
                self._api.answer_callback_query(query_id, text=text)

        self._spawn_aux(_work)

    def _send_text(
        self,
        text: str,
        *,
        chat_id: int | None = None,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        target_chat = self._active_chat_id() if chat_id is None else chat_id
        last: dict[str, Any] | None = None
        parts = list(chunks(text))
        for idx, part in enumerate(parts):
            markup = reply_markup if idx == len(parts) - 1 else None
            with suppress(TelegramError):
                last = self._api.send_message(target_chat, part, reply_markup=markup, retry=True)
        return last

    def _react_received(self, prompt_mid: int | None, *, chat_id: int | None = None) -> None:
        """Best-effort 👀 on the user's prompt message after 202 admission (off polling thread)."""
        if type(prompt_mid) is not int or prompt_mid <= 0:
            return
        target_chat = self._chat_id if chat_id is None else chat_id
        with suppress(TelegramError):
            self._api.set_message_reaction(target_chat, prompt_mid, "👀")

    def _sync_commands(self, snap: Snapshot) -> None:
        with suppress(TelegramError):
            self._api.set_my_commands(build_office_commands(snap, voice_enabled=self._voice is not None))

    def _fresh_snapshot(self, *, refresh: bool = False) -> Snapshot:
        snap = self._controller.snapshot(refresh=refresh)
        with self._lock:
            self._snapshot = snap
        return snap

    def _cached_snapshot(self) -> Snapshot:
        with self._lock:
            snap = self._snapshot
        if snap is not None:
            return snap
        return self._fresh_snapshot(refresh=False)

    def _menu_deadline(self) -> float:
        return time.monotonic() + self._confirm_timeout_s

    def _clear_interactive(self, chat_id: int | None = None) -> bool:
        cid = self._active_chat_id() if chat_id is None else chat_id
        with self._lock:
            had = (cid in self._pending_menus) or (cid in self._pending_wizards)
            self._pending_menus.pop(cid, None)
            self._pending_wizards.pop(cid, None)
            return had

    def _pump_events(self) -> None:
        while True:
            item = self._events_queue.get()
            if item is _STOP_SENTINEL:
                return
            self._event_worker.submit(item)

    # ---- Polling thread (never blocks on slow HTTP) ----

    def handle_update(self, update: dict[str, Any]) -> None:
        auth = self._access.authorize(update)
        if auth is None:
            return
        if auth.kind == "edited_message":
            return
        # Fast lane for live-run Stop so it never queues behind slow reads/renders.
        if auth.kind == "callback_query":
            cb = auth.payload.get("data")
            if isinstance(cb, str) and cb.startswith("stop:"):
                self._spawn_aux(self._handle_stop_callback, auth)
                return
        self._cmd_worker.submit(auth)

    def _handle_stop_callback(self, auth: AuthorizedUpdate) -> None:
        qid = auth.payload.get("id") or ""
        data = auth.payload.get("data") or ""
        msg = auth.payload.get("message")
        mid = msg.get("message_id") if isinstance(msg, dict) else None
        turn_id = data.split(":", 1)[1] if ":" in data else ""
        if not turn_id:
            self._answer_cb_async(qid, "Expired.")
            return
        with self._lock:
            bubble = self._bubbles.get(turn_id)
            owner_chat = self._turn_chats.get(turn_id, self._chat_id)
        if bubble is None or owner_chat != auth.chat_id or not bubble.owns_message(mid):
            self._answer_cb_async(qid, "Expired.")
            return
        try:
            ok = bool(self._controller.cancel(turn_id, str(auth.update_id)))
        except OfficeError as exc:
            self._answer_cb_async(qid, "Failed.")
            self._send_text(exc.message, chat_id=auth.chat_id)
            return
        if ok:
            if bubble is not None:
                with suppress(TelegramError):
                    bubble.mark_stopping()
            self._answer_cb_async(qid, "Stopping…")
        else:
            self._answer_cb_async(qid, "Already finished.")

    # ---- Command worker ----

    def _process_update(self, auth: AuthorizedUpdate) -> None:
        prev = getattr(self._local, "chat_id", None)
        self._local.chat_id = auth.chat_id
        try:
            if auth.kind == "callback_query":
                self._handle_callback(auth)
            elif auth.kind == "message":
                self._handle_message(auth)
        finally:
            self._local.chat_id = prev

    def _handle_message(self, auth: AuthorizedUpdate) -> None:
        payload = auth.payload
        if "photo" in payload or "document" in payload:
            self._handle_inbound_attachment(auth)
            return
        if any(k in payload for k in ("voice", "audio", "video", "sticker", "animation", "video_note")):
            self._send_text(NON_TEXT_STUB)
            return
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            self._send_text("Send a text message, photo, or document.")
            return

        cid = auth.chat_id
        dedup_key = str(auth.update_id)
        mid = payload.get("message_id")
        prompt_mid = mid if type(mid) is int and mid > 0 else 0

        cmd, arg = parse_office_input(text)

        # If a text wizard is active in this chat, plain text advances it; /cancel aborts it; other commands replace it.
        with self._lock:
            wizard = self._pending_wizards.get(cid)
        if wizard is not None:
            if wizard.expires_at and time.monotonic() >= wizard.expires_at:
                self._clear_interactive(cid)
                if cmd is None and parse_mention(text) is None:
                    self._send_text("Menu expired. Open it again.")
                    return
            elif cmd == "cancel":
                self._clear_interactive(cid)
                self._send_text("Cancelled.")
                return
            elif cmd is None and parse_mention(text) is None:
                self._handle_wizard_text(wizard, text)
                return
            else:
                with self._lock:
                    self._pending_wizards.pop(cid, None)

        # Leading @agent <text> one-off override.
        mention = parse_mention(text)
        if mention is not None:
            agent_name, body = mention
            if not body:
                self._send_text(f"Include a message after @{agent_name}.")
                return
            self._send_prompt(body, dedup_key, prompt_mid, target_override=agent_name)
            return

        if cmd is None:
            self._send_prompt(text, dedup_key, prompt_mid)
            return

        if cmd in POC_STUB_COMMANDS:
            self._send_text(POC_STUB_COMMANDS[cmd])
            return

        if cmd in ("start", "help"):
            snap = self._fresh_snapshot(refresh=True)
            self._send_text(
                format_help(snap, voice_enabled=self._voice is not None),
                reply_markup=build_office_keyboard(snap),
            )
            return

        if cmd == "voice":
            if self._voice is None:
                self._send_text("Voice replies are not configured on this host.")
                return
            norm = arg.strip().lower()
            with self._lock:
                if norm in ("on", "off") and self._voice.enabled != (norm == "on"):
                    self._voice_revision += 1
                    self._voice.enable(norm == "on")
            state = "on" if self._voice.enabled else "off"
            self._send_text(f"Voice replies are {state}. Use /voice on or /voice off.")
            return

        if cmd == "menu":
            snap = self._fresh_snapshot(refresh=True)
            self._send_text("Menu restored.", reply_markup=build_office_keyboard(snap))
            return

        if cmd == "hide":
            self._send_text("Menu hidden. Send /menu to bring it back.", reply_markup={"remove_keyboard": True})
            return

        if cmd == "status":
            snap = self._fresh_snapshot(refresh=True)
            agent_status = None
            if snap.selected_agent and callable(getattr(self._controller, "status", None)):
                with suppress(OfficeError):
                    agent_status = self._controller.status(snap.selected_agent)
            self._send_text(format_status(snap, agent_status), reply_markup=build_office_keyboard(snap))
            return

        if cmd == "accounts":
            snap = self._fresh_snapshot(refresh=True)
            if snap.role != "operator":
                self._send_text("Account discovery is unavailable.")
                return
            self._send_text(format_accounts(snap), reply_markup=build_office_keyboard(snap))
            return

        if cmd == "overview":
            snap = self._fresh_snapshot(refresh=True)
            if not has_any_grant(snap, "overview", "agents_read"):
                self._send_text("Office overview is not permitted by this token.")
                return
            tickets = None
            if has_grant(snap, "board_read") and callable(getattr(self._controller, "board", None)):
                with suppress(OfficeError):
                    tickets = self._controller.board(None)
            self._send_text(format_overview(snap, tickets), reply_markup=build_office_keyboard(snap))
            return

        if cmd == "board":
            self._handle_board(arg)
            return

        if cmd == "ticket":
            self._start_ticket_wizard(arg)
            return

        if cmd == "dead":
            self._handle_dead(arg)
            return

        if cmd == "history":
            self._handle_history(arg)
            return

        if cmd == "agents":
            if arg:
                self._select_agent(arg.strip().lower(), dedup_key)
            else:
                self._open_agents_picker()
            return

        if cmd == "lifecycle":
            self._open_lifecycle_picker()
            return

        if cmd == "port":
            self._start_port_swap(arg)
            return

        if cmd == "hire":
            self._start_hire_wizard()
            return

        if cmd == "broadcast":
            self._start_broadcast_wizard(arg)
            return

        if cmd in ("new", "forget"):
            self._open_new_session_confirm(is_forget=(cmd == "forget"))
            return

        if cmd == "alerts":
            snap = self._cached_snapshot()
            if not has_grant(snap, "alerts"):
                self._send_text("Alerts are not permitted by this token.")
                return
            try:
                rows = self._controller.alerts(limit=10)
            except OfficeError as exc:
                self._send_text(exc.message)
                return
            self._send_text(format_alerts(rows), reply_markup=build_office_keyboard(snap))
            return

        if cmd == "usage":
            snap = self._cached_snapshot()
            if not has_grant(snap, "usage"):
                self._send_text("Usage is not permitted by this token.")
                return
            try:
                usage = self._controller.usage()
            except OfficeError as exc:
                self._send_text(exc.message)
                return
            self._send_text(format_usage(usage), reply_markup=build_office_keyboard(snap))
            return

        if cmd == "delivery":
            snap = self._cached_snapshot()
            if not has_grant(snap, "deliveries"):
                self._send_text("Delivery lookup is not permitted by this token.")
                return
            try:
                delivery = self._controller.delivery()
            except OfficeError as exc:
                self._send_text(exc.message)
                return
            self._send_text(format_delivery(delivery), reply_markup=build_office_keyboard(snap))
            return

        if cmd == "activity":
            self._handle_activity(arg, dedup_key)
            return

        if cmd == "cancel":
            self._handle_cancel_command(dedup_key)
            return

        self._send_text("Unknown command. Send /help to see available commands.")

    # ---- Read-only commands ----

    def _handle_board(self, arg: str) -> None:
        snap = self._fresh_snapshot(refresh=False)
        if not has_grant(snap, "board_read"):
            self._send_text("Task board is not permitted by this token.")
            return
        norm = arg.strip().lower()
        if norm == "all" or (not norm and not snap.selected_agent):
            scope_arg: str | None = None
            label = "all"
        elif norm:
            scope_arg = norm
            label = norm
        else:
            scope_arg = snap.selected_agent
            label = snap.selected_agent or "all"
        try:
            tickets = self._controller.board(scope_arg)
        except OfficeError as exc:
            self._send_text(exc.message)
            return
        self._send_text(format_board(tickets, label), reply_markup=build_office_keyboard(snap))

    def _handle_dead(self, arg: str) -> None:
        snap = self._cached_snapshot()
        if snap.role != "operator" or not has_grant(snap, "agents_read"):
            self._send_text("Inspecting dead letters is not permitted by this token.")
            return
        target = arg.strip().lower() or snap.selected_agent
        if not target:
            self._send_text("Specify an agent (or host): /dead <agent|host>")
            return
        try:
            entries = self._controller.dead(target, limit=10)
        except OfficeError as exc:
            self._send_text(exc.message)
            return
        self._send_text(format_dead(target, entries), reply_markup=build_office_keyboard(snap))

    def _handle_history(self, arg: str) -> None:
        snap = self._fresh_snapshot(refresh=False)
        target_name = arg.strip().lower() or snap.selected_agent
        if not target_name:
            self._send_text("Select an agent first (/agents) or pass /history <agent>.")
            return
        ag = next((a for a in snap.agents if a.name == target_name), None)
        if ag is None or not getattr(ag, "can_history", False):
            self._send_text(f"Conversation history is not supported for {target_name}.")
            return
        try:
            turns = self._controller.history(target_name, limit=10)
        except OfficeError as exc:
            self._send_text(exc.message)
            return
        self._send_text(format_history(target_name, turns), reply_markup=build_office_keyboard(snap))

    def _handle_cancel_command(self, dedup_key: str) -> None:
        had_interactive = self._clear_interactive()
        snap = self._cached_snapshot()
        if snap.active_turn_id and getattr(snap, "can_cancel", False) and callable(getattr(self._controller, "cancel", None)):
            try:
                stopped = bool(self._controller.cancel(snap.active_turn_id, dedup_key))
            except OfficeError as exc:
                self._send_text(exc.message)
                return
            if stopped:
                with self._lock:
                    bubble = self._bubbles.get(snap.active_turn_id)
                if bubble is not None:
                    with suppress(TelegramError):
                        bubble.mark_stopping()
                self._send_text("Stop requested.")
                return
        dismissed = False
        with suppress(OfficeError):
            dismissed = bool(self._controller.dismiss())
        if dismissed:
            return
        if had_interactive:
            self._send_text("Cancelled.")
        else:
            self._send_text("No active wait or open menu.")

    # ---- Chat send / target / activity ----

    def _send_prompt(
        self,
        text: str,
        dedup_key: str,
        prompt_mid: int,
        *,
        target_override: str | None = None,
    ) -> None:
        if self._is_dup(dedup_key):
            return
        cid = self._active_chat_id()
        snap = self._cached_snapshot()
        if target_override is None and not snap.selected_agent:
            self._open_agents_picker()
            return
        with self._lock:
            self._active_send_chat = cid
        try:
            turn_id = self._controller.send(text, dedup_key, prompt_mid, agent=target_override)
        except OfficeError as exc:
            self._send_text(exc.message, chat_id=cid)
            return
        finally:
            with self._lock:
                if self._active_send_chat == cid:
                    self._active_send_chat = None
        if isinstance(turn_id, str) and turn_id:
            self._remember_turn_chat(turn_id, cid)

    def _handle_inbound_attachment(self, auth: AuthorizedUpdate) -> None:
        cid = auth.chat_id
        dedup_key = str(auth.update_id)
        if self._is_dup(dedup_key):
            return
        payload = auth.payload
        mid = payload.get("message_id")
        prompt_mid = mid if type(mid) is int and mid > 0 else 0

        with self._lock:
            wizard = self._pending_wizards.get(cid)
        if wizard is not None:
            if wizard.expires_at and time.monotonic() >= wizard.expires_at:
                self._clear_interactive(cid)
            else:
                self._send_text("Send plain text for the open prompt, or /cancel before sending a file.", chat_id=cid)
                return

        raw_caption = payload.get("caption")
        if raw_caption is None:
            raw_caption = ""
        elif not isinstance(raw_caption, str):
            self._send_text("Attachment caption is invalid.", chat_id=cid)
            return

        target_override: str | None = None
        caption = raw_caption
        mention = parse_mention(raw_caption)
        if mention is not None:
            target_override, caption = mention

        if len(caption.encode("utf-8")) > ATTACHMENT_MAX_CAPTION_BYTES:
            self._send_text("Attachment caption is too long.", chat_id=cid)
            return

        snap = self._cached_snapshot()
        if target_override is None and not snap.selected_agent:
            self._open_agents_picker()
            return
        target_name = target_override or snap.selected_agent
        ag = next((a for a in snap.agents if a.name == target_name), None)
        if ag is None:
            snap = self._fresh_snapshot(refresh=True)
            ag = next((a for a in snap.agents if a.name == target_name), None)
        if ag is None:
            self._send_text(f"Unknown colleague agent: {target_name}.", chat_id=cid)
            return
        if not getattr(ag, "can_attach", False):
            self._send_text(f"Attachments are not permitted or supported for {ag.name}.", chat_id=cid)
            return
        if ag.paused and ag.port_type != "tmux":
            self._send_text(f"{ag.name} is paused and cannot accept attachments right now.", chat_id=cid)
            return

        file_id: str | None = None
        file_size: int | None = None
        filename = "attachment.bin"
        mime_type = "application/octet-stream"

        doc = payload.get("document")
        photos = payload.get("photo")
        if isinstance(doc, dict):
            file_id = doc.get("file_id") if isinstance(doc.get("file_id"), str) else None
            file_size = doc.get("file_size") if type(doc.get("file_size")) is int else None
            raw_name = doc.get("file_name")
            if isinstance(raw_name, str) and raw_name:
                filename = raw_name
            raw_mime = doc.get("mime_type")
            if isinstance(raw_mime, str) and raw_mime:
                mime_type = raw_mime
        elif isinstance(photos, list) and photos:
            candidates = [p for p in photos if isinstance(p, dict) and isinstance(p.get("file_id"), str)]
            if candidates:
                best = max(
                    candidates,
                    key=lambda p: (
                        (p.get("width") if type(p.get("width")) is int else 0)
                        * (p.get("height") if type(p.get("height")) is int else 0),
                        p.get("file_size") if type(p.get("file_size")) is int else 0,
                    ),
                )
                file_id = best.get("file_id")
                file_size = best.get("file_size") if type(best.get("file_size")) is int else None
                uid_part = best.get("file_unique_id")
                safe_uid = re.sub(r"[^A-Za-z0-9_-]", "", uid_part)[:32] if isinstance(uid_part, str) else ""
                filename = f"photo-{safe_uid}.jpg" if safe_uid else "photo.jpg"
                mime_type = "image/jpeg"

        if not file_id:
            self._send_text("Attachment could not be read from Telegram.", chat_id=cid)
            return
        if not valid_attachment_filename(filename):
            self._send_text("Attachment filename is invalid.", chat_id=cid)
            return
        if not valid_attachment_mime_type(mime_type):
            self._send_text("Attachment MIME type is invalid.", chat_id=cid)
            return

        limit = min(int(getattr(snap, "attachment_limit", ATTACHMENT_MAX_BYTES)), ATTACHMENT_MAX_BYTES)
        limit_label = _format_size_limit(limit)
        if file_size is not None:
            if file_size > TELEGRAM_GETFILE_MAX_BYTES:
                self._send_text("Attachment exceeds Telegram's 20 MiB download limit.", chat_id=cid)
                return
            if file_size > limit:
                self._send_text(f"Attachment exceeds the {limit_label} office size limit.", chat_id=cid)
                return

        try:
            meta = self._api.get_file(file_id)
            meta_size = meta.get("file_size") if type(meta.get("file_size")) is int else None
            if meta_size is not None and meta_size > TELEGRAM_GETFILE_MAX_BYTES:
                self._send_text("Attachment exceeds Telegram's 20 MiB download limit.", chat_id=cid)
                return
            if meta_size is not None and meta_size > limit:
                self._send_text(f"Attachment exceeds the {limit_label} office size limit.", chat_id=cid)
                return
            data = self._api.download_file(str(meta["file_path"]), max_bytes=limit)
            if any(size is not None and size != len(data) for size in (file_size, meta_size)):
                raise TelegramError()
        except ValueError:
            self._send_text(f"Attachment exceeds the {limit_label} office size limit.", chat_id=cid)
            return
        except TelegramError:
            self._send_text("Could not download attachment from Telegram.", chat_id=cid)
            return

        if not data:
            self._send_text("Attachment is empty.", chat_id=cid)
            return

        with self._lock:
            self._active_send_chat = cid
        try:
            turn_id = self._controller.send_attachment(
                filename,
                mime_type,
                data,
                dedup_key,
                prompt_mid,
                caption=caption,
                agent=target_name,
            )
        except OfficeError as exc:
            self._send_text(exc.message, chat_id=cid)
            return
        finally:
            with self._lock:
                if self._active_send_chat == cid:
                    self._active_send_chat = None
        if isinstance(turn_id, str) and turn_id:
            self._remember_turn_chat(turn_id, cid)

    def _select_agent(self, agent_name: str, dedup_key: str, *, revision: int | None = None) -> None:
        if self._is_dup(dedup_key):
            return
        cid = self._active_chat_id()
        try:
            snap = self._controller.select(agent_name, dedup_key, revision=revision)
        except OfficeError as exc:
            self._send_text(exc.message)
            return
        with self._lock:
            self._snapshot = snap
            self._pending_menus.pop(cid, None)
            self._pending_wizards.pop(cid, None)
        self._sync_commands(snap)
        self._send_text(
            f"Selected agent: {snap.selected_agent}.",
            reply_markup=build_office_keyboard(snap),
        )

    def _handle_activity(self, arg: str, dedup_key: str) -> None:
        if self._is_dup(dedup_key):
            return
        snap = self._cached_snapshot()
        norm = arg.strip().lower()
        if norm == "on":
            target = True
        elif norm == "off":
            target = False
        elif norm == "":
            target = not snap.activity_enabled
        else:
            self._send_text("Usage: /activity [on|off]")
            return
        try:
            updated = self._controller.set_activity(target, dedup_key)
        except OfficeError as exc:
            self._send_text(exc.message)
            return
        with self._lock:
            self._snapshot = updated
        self._send_text(
            f"Activity: {'On' if updated.activity_enabled else 'Off'}.",
            reply_markup=build_office_keyboard(updated),
        )

    # ---- Pickers & confirmations ----

    def _open_picker(
        self,
        kind: str,
        title: str,
        items: list[tuple[str, dict[str, Any]]],
        revision: int,
    ) -> None:
        cid = self._active_chat_id()
        text, markup, actions, tok, _pages = build_picker(title, items, page=0)
        menu = _PendingMenu(
            kind=kind,
            title=title,
            items=items,
            menu_nonce=tok,
            message_id=None,
            revision=revision,
            actions=actions,
            page=0,
            expires_at=self._menu_deadline(),
        )
        with self._lock:
            self._pending_menus[cid] = menu
        sent = self._send_text(text, chat_id=cid, reply_markup=markup)
        mid = sent.get("message_id") if isinstance(sent, dict) else None
        if mid is not None:
            with self._lock:
                if self._pending_menus.get(cid) is menu:
                    menu.message_id = mid

    def _open_confirm_menu(
        self,
        kind: str,
        prompt_text: str,
        confirm_label: str,
        confirm_action: dict[str, Any],
        revision: int,
    ) -> None:
        cid = self._active_chat_id()
        tok = nonce()
        cb_yes = f"{tok}:y"
        cb_no = f"{tok}:n"
        actions = {
            cb_yes: confirm_action,
            cb_no: {"kind": "cancel"},
        }
        markup = {
            "inline_keyboard": [[
                {"text": confirm_label, "callback_data": cb_yes},
                {"text": "Cancel", "callback_data": cb_no},
            ]]
        }
        menu = _PendingMenu(
            kind=kind,
            title=confirm_label,
            items=[],
            menu_nonce=tok,
            message_id=None,
            revision=revision,
            actions=actions,
            expires_at=self._menu_deadline(),
        )
        with self._lock:
            self._pending_menus[cid] = menu
            self._pending_wizards.pop(cid, None)
        sent = self._send_text(prompt_text, chat_id=cid, reply_markup=markup)
        mid = sent.get("message_id") if isinstance(sent, dict) else None
        if mid is not None:
            with self._lock:
                if self._pending_menus.get(cid) is menu:
                    menu.message_id = mid

    def _start_port_swap(self, arg: str) -> None:
        snap = self._fresh_snapshot(refresh=True)
        if snap.role != "operator" or not has_grant(snap, "agents_switch_port"):
            self._send_text("Port switching is not permitted by this token.")
            return
        eligible = [agent for agent in snap.agents if agent.can_switch_port]
        if not arg.strip():
            if not eligible:
                self._send_text("No headless or tmux colleague can be switched with this token.")
                return
            self._open_picker("port_target", "Port switch — choose agent", [
                (agent_badge(agent), {"kind": "port_target", "agent": agent.name}) for agent in eligible
            ], snap.revision)
            return
        agent_name = arg.strip().lower()
        target = next((agent for agent in snap.agents if agent.name == agent_name), None)
        if target is None:
            self._send_text(f"Port switching is unavailable for {agent_name}.")
            return
        if not target.can_switch_port:
            self._send_text(
                f"Port switching is unavailable for {agent_name} ({target.port_type}). "
                "Only tmux and headless colleagues can switch ports."
            )
            return
        if target.switching is not None:
            self._send_text(f"A port switch is already running for {agent_name}; checking its roster state.")
            self._start_port_watch(agent_name, target.switching.from_port, target.switching.to_port,
                                   target.switching.stream_id, self._active_chat_id(), None)
            return
        self._open_port_confirm(target, snap.revision)

    def _port_swap_text(self, menu: _PendingMenu) -> str:
        agent = str(menu.data["agent"])
        source = str(menu.data["from"])
        target_port = str(menu.data["to"])
        lines = [f"Confirm port switch for {agent}: {source} → {target_port}?",
                 "The running turn may finish for up to 60 seconds before the port is replaced."]
        if target_port == "headless":
            model = menu.data.get("model") or "provider default"
            effort = menu.data.get("effort") or "provider default"
            lines.append(f"Model: {model}. Effort: {effort}.")
            lines.append("Omitting model or effort clears that setting to the provider default.")
            lines.append("Inline rows list model choices first, then effort; ✓ marks the current choice.")
        target = next((row for row in self._cached_snapshot().agents if row.name == agent), None)
        if target is not None and target.lead:
            lines.append("⚠ This colleague is the office lead. The lead role stays after the switch.")
        if source == "tmux" and target_port == "headless":
            lines.append("⚠ Keystrokes typed but not sent and any pending permission prompt will be lost.")
        return "\n".join(lines)

    def _port_swap_markup(self, menu: _PendingMenu) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        target = next((row for row in self._cached_snapshot().agents if row.name == menu.data["agent"]), None)
        if target is None:
            return {"inline_keyboard": [[{"text": "Cancel", "callback_data": menu.menu_nonce + ":n"}]]}, {}
        actions: dict[str, dict[str, Any]] = {}
        rows: list[list[dict[str, str]]] = []
        if menu.data["to"] == "headless":
            model_options = [(None, "Default")] + [(value, value) for value in target.switch_models]
            model_rows: list[list[dict[str, str]]] = []
            for index, (value, label) in enumerate(model_options):
                cb = f"{menu.menu_nonce}:m{index}"
                selected = menu.data.get("model") == value
                short = label if len(label) <= 16 else label[:15] + "…"
                button = {"text": ("✓ " if selected else "") + short, "callback_data": cb}
                if index % 2 == 0:
                    model_rows.append([])
                model_rows[-1].append(button)
                actions[cb] = {"kind": "port_choice", "field": "model", "value": value}
            rows.extend(model_rows)
            effort_options = [(None, "Default")] + [(value, value) for value in target.switch_efforts]
            effort_rows: list[list[dict[str, str]]] = []
            for index, (value, label) in enumerate(effort_options):
                cb = f"{menu.menu_nonce}:e{index}"
                selected = menu.data.get("effort") == value
                button = {"text": ("✓ " if selected else "") + label, "callback_data": cb}
                if index % 2 == 0:
                    effort_rows.append([])
                effort_rows[-1].append(button)
                actions[cb] = {"kind": "port_choice", "field": "effort", "value": value}
            rows.extend(effort_rows)
        cb_yes, cb_no = f"{menu.menu_nonce}:y", f"{menu.menu_nonce}:n"
        actions[cb_yes] = {"kind": "port_confirm", "agent": menu.data["agent"],
                           "from": menu.data["from"], "to": menu.data["to"]}
        actions[cb_no] = {"kind": "cancel"}
        rows.append([{"text": "✓ Confirm switch", "callback_data": cb_yes},
                     {"text": "Cancel", "callback_data": cb_no}])
        return {"inline_keyboard": rows}, actions

    def _open_port_confirm(self, target: Any, revision: int) -> None:
        destination = "headless" if target.port_type == "tmux" else "tmux"
        menu = _PendingMenu(
            kind="port_confirm", title=f"Switch {target.name}", items=[], menu_nonce=nonce(),
            message_id=None, revision=revision, actions={},
            data={"agent": target.name, "from": target.port_type, "to": destination,
                  "model": None, "effort": None}, expires_at=self._menu_deadline(),
        )
        markup, menu.actions = self._port_swap_markup(menu)
        cid = self._active_chat_id()
        with self._lock:
            self._pending_menus[cid] = menu
        sent = self._send_text(self._port_swap_text(menu), chat_id=cid, reply_markup=markup)
        mid = sent.get("message_id") if sent else None
        if mid is not None:
            with self._lock:
                if self._pending_menus.get(cid) is menu:
                    menu.message_id = mid

    def _send_port_retry(self, agent: str, source: str, target: str, cid: int, reason_text: str) -> None:
        snap = self._fresh_snapshot(refresh=True)
        row = next((item for item in snap.agents if item.name == agent), None)
        if row is None or row.port_type != source or row.switching is not None or not row.can_switch_port:
            self._send_text("The colleague's port changed. Refresh the roster before trying another switch.", chat_id=cid)
            return
        tok = nonce()
        cb = tok + ":r"
        menu = _PendingMenu("port_retry", f"Retry {agent}", [], tok, None, snap.revision,
                            {cb: {"kind": "port_retry", "agent": agent, "to": target}},
                            expires_at=self._menu_deadline())
        with self._lock:
            self._pending_menus[cid] = menu
        sent = self._send_text(f"Port switch stopped: {reason_text} {agent} remains on {source}.", chat_id=cid,
                               reply_markup={"inline_keyboard": [[{"text": f"↻ Retry {source} → {target}",
                                                                      "callback_data": cb},
                                                                     {"text": "Cancel", "callback_data": tok + ":n"}]]})
        mid = sent.get("message_id") if sent else None
        if mid is not None:
            with self._lock:
                if self._pending_menus.get(cid) is menu:
                    menu.message_id = mid

    def _start_port_watch(self, agent: str, source: str, target: str, stream_id: str | None,
                          cid: int, message_id: int | None) -> None:
        watch_key = stream_id or f"unknown:{agent}:{source}:{target}:{nonce()}"
        with self._lock:
            if watch_key in self._swap_watchers:
                return
            self._swap_watchers.add(watch_key)

        def watch() -> None:
            try:
                self._watch_port_swap(agent, source, target, stream_id, cid, message_id)
            finally:
                with self._lock:
                    self._swap_watchers.discard(watch_key)
        self._spawn_aux(watch)

    def _watch_port_swap(self, agent: str, source: str, target: str, stream_id: str | None,
                         cid: int, message_id: int | None) -> None:
        started = time.monotonic()
        deadline = started + 75.0
        observed_stream = stream_id
        last_edit = 0.0
        while not self._stop.is_set() and time.monotonic() < deadline:
            try:
                snap = self._controller.snapshot(refresh=True)
                row = next((item for item in snap.agents if item.name == agent), None)
                if row is None:
                    self._send_text(f"Port switch status unavailable: {agent} is no longer in the roster. No retry was sent.", chat_id=cid)
                    return
                if observed_stream is None and row.switching is not None:
                    if row.switching.to_port == target and row.switching.from_port == source:
                        observed_stream = row.switching.stream_id
                    else:
                        self._send_text(f"Another port switch is running for {agent}. No request was repeated.", chat_id=cid)
                        return
                if observed_stream is None and row.switching is None and row.port_type == target:
                    self._send_text(
                        f"Port switch reconciled from the roster: {agent} is now {target}. No request was repeated.",
                        chat_id=cid,
                    )
                    return
                custody = self._controller.delivery_stream(observed_stream) if observed_stream else None
                if custody is not None and custody.state in ("delivered", "failed") and row.switching is None:
                    if custody.state == "delivered" and row.port_type == target:
                        lead_note = " (lead preserved)" if row.lead else ""
                        self._send_text(f"Port switch complete: {agent} is now {target}{lead_note}.", chat_id=cid)
                    elif custody.state == "failed" and row.port_type == source:
                        reason_text = {
                            "drain_timeout": "The running turn did not finish in time.",
                            "invalid_state": "The colleague state changed before the switch.",
                            "host_error": "The replacement port could not start.",
                        }.get(custody.reason, "The office stopped the port switch.")
                        self._send_port_retry(agent, source, target, cid, reason_text)
                    else:
                        self._send_text(f"Port switch outcome reconciled: {agent} is on {row.port_type}. No request was repeated.", chat_id=cid)
                    return
                if message_id is not None and time.monotonic() - last_edit >= 4:
                    elapsed = max(0, int(time.monotonic() - started))
                    text = f"Switching {agent}: {source} → {target} · {elapsed}s. Sending, pause and retire are locked while the switch is checked."
                    with suppress(TelegramError):
                        self._api.edit_message_text(cid, message_id, text, retry=True)
                    last_edit = time.monotonic()
            except OfficeError as exc:
                if not exc.retryable:
                    self._send_text(f"Port switch outcome unknown for {agent}. Check the roster before trying again; no request was repeated.", chat_id=cid)
                    return
            self._stop.wait(.8)
        if not self._stop.is_set():
            self._send_text(f"Port switch status remains unknown for {agent}. Check the roster before acting again; no request was repeated.", chat_id=cid)

    def _open_agents_picker(self) -> None:
        snap = self._fresh_snapshot(refresh=True)
        if not has_grant(snap, "agents_read"):
            self._send_text("Listing agents is not permitted by this token.")
            return
        if not snap.agents:
            self._send_text("No colleague agents are enrolled in this office.")
            return
        items = [
            (
                f"{agent_badge(ag)} ●" if ag.name == snap.selected_agent else agent_badge(ag),
                {"kind": "select_agent", "agent": ag.name},
            )
            for ag in snap.agents
        ]
        self._open_picker("agents", "Choose target agent", items, snap.revision)

    def _open_lifecycle_picker(self) -> None:
        snap = self._fresh_snapshot(refresh=True)
        if not has_grant(snap, "agents_admin"):
            self._send_text("Agent lifecycle controls are not permitted by this token.")
            return
        if not snap.agents:
            self._send_text("No colleague agents are enrolled in this office.")
            return
        items = [
            (agent_badge(ag), {"kind": "lc_pick", "agent": ag.name, "paused": ag.paused})
            for ag in snap.agents
        ]
        self._open_picker("lifecycle_pick", "Lifecycle — choose agent", items, snap.revision)

    def _open_lifecycle_actions(self, agent_name: str, currently_paused: bool, snap: Snapshot) -> None:
        tok = nonce()
        actions: dict[str, dict[str, Any]] = {}
        row: list[dict[str, str]] = []
        can_p = getattr(snap, "can_pause", True)
        target = next((agent for agent in snap.agents if agent.name == agent_name), None)
        switching = bool(target and target.switching is not None)
        if can_p and not switching:
            verb = "Resume" if currently_paused else "Pause"
            cb_p = f"{tok}:p"
            actions[cb_p] = {"kind": "lc_pause_step", "agent": agent_name, "paused": not currently_paused}
            row.append({"text": f"{'▶️' if currently_paused else '⏸'} {verb}", "callback_data": cb_p})
        retirable = set(getattr(snap, "retirable", ()) or ())
        if agent_name in retirable:
            cb_r = f"{tok}:r"
            actions[cb_r] = {"kind": "lc_retire_step", "agent": agent_name}
            row.append({"text": "🗑 Retire", "callback_data": cb_r})
        cb_c = f"{tok}:c"
        actions[cb_c] = {"kind": "cancel"}
        rows_kb = [row] if row else []
        rows_kb.append([{"text": "Cancel", "callback_data": cb_c}])
        menu = _PendingMenu(
            kind="lifecycle_action",
            title=f"Lifecycle · {agent_name}",
            items=[],
            menu_nonce=tok,
            message_id=None,
            revision=snap.revision,
            actions=actions,
            expires_at=self._menu_deadline(),
        )
        cid = self._active_chat_id()
        with self._lock:
            self._pending_menus[cid] = menu
        note = ("\n(Port switching is in progress; pause and retire are locked.)" if switching else
                "" if agent_name in retirable else
                "\n(Cannot retire the office lead, the selected agent or an active target.)")
        sent = self._send_text(
            f"Choose lifecycle action for {agent_name}:{note}",
            chat_id=cid,
            reply_markup={"inline_keyboard": rows_kb},
        )
        mid = sent.get("message_id") if isinstance(sent, dict) else None
        if mid is not None:
            with self._lock:
                if self._pending_menus.get(cid) is menu:
                    menu.message_id = mid

    def _open_pause_confirm(self, agent_name: str, paused: bool, revision: int) -> None:
        verb = "Pause" if paused else "Resume"
        self._open_confirm_menu(
            "lifecycle_confirm",
            f"Confirm: {verb} agent {agent_name}?\n(Queues {'PauseAgent' if paused else 'ResumeAgent'} to host.)",
            f"Confirm {verb}",
            {"kind": "lc_confirm", "agent": agent_name, "paused": paused},
            revision,
        )

    def _start_ticket_wizard(self, arg: str) -> None:
        snap = self._fresh_snapshot(refresh=True)
        if not has_grant(snap, "board_write"):
            self._send_text("Adding tickets is not permitted by this token.")
            return
        if not snap.agents:
            self._send_text("No colleague agents are enrolled in this office.")
            return
        norm = arg.strip().lower()
        if norm:
            if not any(ag.name == norm for ag in snap.agents):
                self._send_text(f"Unknown colleague agent: {norm}.")
                return
            cid = self._active_chat_id()
            with self._lock:
                self._pending_menus.pop(cid, None)
                self._pending_wizards[cid] = _PendingWizard("ticket_title", snap.revision, {"agent": norm}, expires_at=self._menu_deadline())
            self._send_text(f"Add ticket for {norm} — send the ticket title (or /cancel):")
            return
        items = [(agent_badge(ag), {"kind": "tk_agent", "agent": ag.name}) for ag in snap.agents]
        self._open_picker("ticket_agent", "Add ticket — choose agent", items, snap.revision)

    def _open_ticket_priority_step(self, agent: str, title: str, description: str, revision: int) -> None:
        tok = nonce()
        actions: dict[str, dict[str, Any]] = {}
        row1: list[dict[str, str]] = []
        for label, val in (("Skip (none)", None), ("low", "low"), ("normal", "normal"), ("high", "high")):
            cb = f"{tok}:{label.split()[0].lower()}"
            actions[cb] = {
                "kind": "tk_prio",
                "agent": agent,
                "title": title,
                "description": description,
                "priority": val,
            }
            row1.append({"text": label, "callback_data": cb})
        cb_c = f"{tok}:cancel"
        actions[cb_c] = {"kind": "cancel"}
        menu = _PendingMenu(
            kind="ticket_prio",
            title="Ticket priority",
            items=[],
            menu_nonce=tok,
            message_id=None,
            revision=revision,
            actions=actions,
            expires_at=self._menu_deadline(),
        )
        cid = self._active_chat_id()
        with self._lock:
            self._pending_menus[cid] = menu
            self._pending_wizards[cid] = _PendingWizard(
                "ticket_prio",
                revision,
                {"agent": agent, "title": title, "description": description},
                expires_at=self._menu_deadline(),
            )
        sent = self._send_text(
            "Choose a priority, tap Skip, or type any single-line custom priority (or /cancel):",
            chat_id=cid,
            reply_markup={"inline_keyboard": [row1, [{"text": "Cancel", "callback_data": cb_c}]]},
        )
        mid = sent.get("message_id") if isinstance(sent, dict) else None
        if mid is not None:
            with self._lock:
                if self._pending_menus.get(cid) is menu:
                    menu.message_id = mid

    def _open_ticket_confirm(self, agent: str, title: str, description: str, priority: str | None, revision: int) -> None:
        prio_label = priority if priority else "none"
        summary = (
            f"Confirm: Add ticket for {agent}?\n"
            f"Title: {title}\n"
            f"Description: {description}\n"
            f"Priority: {prio_label}"
        )
        self._open_confirm_menu(
            "ticket_confirm",
            summary,
            "Confirm Add Ticket",
            {
                "kind": "tk_confirm",
                "agent": agent,
                "title": title,
                "description": description,
                "priority": priority,
            },
            revision,
        )

    def _start_hire_wizard(self) -> None:
        snap = self._fresh_snapshot(refresh=True)
        if not has_grant(snap, "agents_admin", "providers"):
            self._send_text("Hiring agents is not permitted by this token.")
            return
        try:
            providers = self._controller.providers()
        except OfficeError as exc:
            self._send_text(exc.message)
            return
        if not providers:
            self._send_text("No providers are configured on this office.")
            return
        cid = self._active_chat_id()
        with self._lock:
            self._pending_menus.pop(cid, None)
            self._pending_wizards[cid] = _PendingWizard("hire_name", snap.revision, {"providers": providers}, expires_at=self._menu_deadline())
        self._send_text("Hire agent — send the new agent name (lowercase letters, digits, hyphens; or /cancel):")

    def _open_hire_cli_picker(self, state: dict[str, Any], revision: int) -> None:
        items = [(cli, {"kind": "hire_cli", **state, "cli": cli}) for cli in HIRE_CLIS]
        self._open_picker("hire_cli", f"Hire {state['name']} — choose CLI", items, revision)

    def _open_hire_port_picker(self, state: dict[str, Any], revision: int) -> None:
        items = [(pt, {"kind": "hire_port", **state, "port_type": pt}) for pt in HIRE_PORT_TYPES]
        self._open_picker("hire_port", f"Hire {state['name']} ({state['cli']}) — choose port type", items, revision)

    def _open_hire_provider_picker(self, state: dict[str, Any], revision: int) -> None:
        providers = state["providers"]
        items: list[tuple[str, dict[str, Any]]] = []
        for p in providers:
            label = p.name if not p.model else f"{p.name} ({p.model})"
            items.append((label, {"kind": "hire_provider", **state, "provider_obj": p, "provider": p.name}))
        self._open_picker("hire_provider", f"Hire {state['name']} — choose provider", items, revision)

    def _open_hire_model_picker(self, state: dict[str, Any], revision: int) -> None:
        p = state["provider_obj"]
        choices: list[tuple[str, str | None]] = [("Provider default", None)]
        seen: set[str] = set()
        for m in (getattr(p, "model", None), getattr(p, "small_model", None)):
            if isinstance(m, str) and m and m not in seen:
                seen.add(m)
                choices.append((m, m))
        items = [(label, {"kind": "hire_model", **state, "model": val}) for label, val in choices]
        self._open_picker("hire_model", f"Hire {state['name']} — choose model", items, revision)

    def _open_hire_effort_picker(self, state: dict[str, Any], revision: int) -> None:
        choices: list[tuple[str, str | None]] = [("Default", None)] + [(e, e) for e in HIRE_EFFORTS]
        items = [(label, {"kind": "hire_effort", **state, "effort": val}) for label, val in choices]
        self._open_picker("hire_effort", f"Hire {state['name']} — choose effort", items, revision)

    def _open_hire_confirm(self, state: dict[str, Any], revision: int) -> None:
        port = state["port_type"]
        model_disp = "n/a (tmux)" if port == "tmux" else (state.get("model") or "provider default")
        effort_disp = "n/a (tmux)" if port == "tmux" else (state.get("effort") or "default")
        summary = (
            f"Confirm: Hire agent {state['name']}?\n"
            f"CLI: {state['cli']}\n"
            f"Port: {port}\n"
            f"Provider: {state['provider']}\n"
            f"Model: {model_disp}\n"
            f"Effort: {effort_disp}"
        )
        self._open_confirm_menu(
            "hire_confirm",
            summary,
            "Confirm Hire",
            {
                "kind": "hire_confirm",
                "name": state["name"],
                "cli": state["cli"],
                "port_type": port,
                "provider": state["provider"],
                "model": state.get("model"),
                "effort": state.get("effort"),
            },
            revision,
        )

    def _start_broadcast_wizard(self, arg: str) -> None:
        snap = self._fresh_snapshot(refresh=True)
        if not can_broadcast(snap):
            self._send_text("Broadcast is not permitted by this token.")
            return
        body = arg.strip()
        if body:
            self._open_broadcast_confirm(body, snap.revision)
            return
        cid = self._active_chat_id()
        with self._lock:
            self._pending_menus.pop(cid, None)
            self._pending_wizards[cid] = _PendingWizard("broadcast_text", snap.revision, {}, expires_at=self._menu_deadline())
        self._send_text("Broadcast — send the message to broadcast to the whole office (or /cancel):")

    def _open_broadcast_confirm(self, body: str, revision: int) -> None:
        self._open_confirm_menu(
            "broadcast_confirm",
            f"{BROADCAST_WARNING}\n\nMessage:\n{body}",
            "Confirm Broadcast",
            {"kind": "bc_confirm", "text": body},
            revision,
        )

    def _open_new_session_confirm(self, *, is_forget: bool) -> None:
        snap = self._fresh_snapshot(refresh=True)
        sel = selected_agent_obj(snap)
        if sel is None:
            self._send_text("Select an agent first (/agents).")
            return
        if not getattr(sel, "can_new", False):
            self._send_text(f"Starting a new local conversation is not supported for {sel.name}.")
            return
        if is_forget:
            prompt = f"Start a new local conversation for {sel.name}? Previous server memory is not deleted."
        else:
            prompt = (
                f"Start a new local conversation for {sel.name}?\n"
                "(Rotates local context only; previous server memory is not deleted.)"
            )
        self._open_confirm_menu(
            "new_session_confirm",
            prompt,
            "Confirm New Chat",
            {"kind": "new_confirm", "agent": sel.name},
            snap.revision,
        )

    # ---- Text wizard progression ----

    def _handle_wizard_text(self, wizard: _PendingWizard, raw_text: str) -> None:
        cid = self._active_chat_id()
        val = raw_text.strip()
        if not val:
            self._send_text("Input cannot be blank (or send /cancel).")
            return

        if wizard.kind == "ticket_title":
            with self._lock:
                self._pending_wizards[cid] = _PendingWizard(
                    "ticket_desc",
                    wizard.revision,
                    {"agent": wizard.data["agent"], "title": val},
                    expires_at=self._menu_deadline(),
                )
            self._send_text("Send the ticket description (or send - to copy the title, or /cancel):")
            return

        if wizard.kind == "ticket_desc":
            desc = wizard.data["title"] if val == "-" else val
            self._open_ticket_priority_step(wizard.data["agent"], wizard.data["title"], desc, wizard.revision)
            return

        if wizard.kind == "ticket_prio":
            if "\n" in val or "\r" in val:
                self._send_text("Priority must be a single line (or tap Skip, or /cancel).")
                return
            with self._lock:
                self._pending_wizards.pop(cid, None)
            snap = self._fresh_snapshot(refresh=True)
            self._open_ticket_confirm(
                wizard.data["agent"],
                wizard.data["title"],
                wizard.data["description"],
                None if val == "-" else val,
                snap.revision,
            )
            return

        if wizard.kind == "hire_name":
            name = valid_hire_name(val)
            if name is None:
                self._send_text("Invalid or reserved agent name. Use lowercase letters, digits, hyphens (or /cancel):")
                return
            snap = self._fresh_snapshot(refresh=True)
            if any(ag.name == name for ag in snap.agents):
                self._send_text(f"Agent {name} already exists. Enter a different name (or /cancel):")
                return
            with self._lock:
                self._pending_wizards.pop(cid, None)
            state = {"name": name, "providers": wizard.data["providers"]}
            self._open_hire_cli_picker(state, snap.revision)
            return

        if wizard.kind == "retire_type":
            expected = wizard.data["agent"]
            # Exact raw match only — never strip leading/trailing whitespace on typed retirement confirmation.
            if raw_text != expected:
                self._send_text(
                    f'Name did not match "{expected}" (exact, case-sensitive, no extra spaces). '
                    f'Type "{expected}" to continue, or /cancel.'
                )
                return
            snap = self._fresh_snapshot(refresh=True)
            if expected not in set(getattr(snap, "retirable", ()) or ()):
                with self._lock:
                    self._pending_wizards.pop(cid, None)
                self._send_text(f"Agent {expected} is no longer eligible for retirement.")
                return
            self._open_confirm_menu(
                "retire_confirm",
                f"Final confirmation: Retire agent {expected}?\nThis permanently removes {expected} from the office.",
                f"Confirm Retire {expected}",
                {"kind": "retire_confirm", "agent": expected, "typed_name": raw_text},
                snap.revision,
            )
            return

        if wizard.kind == "broadcast_text":
            with self._lock:
                self._pending_wizards.pop(cid, None)
            snap = self._fresh_snapshot(refresh=True)
            self._open_broadcast_confirm(val, snap.revision)
            return

    # ---- Callback worker ----

    def _handle_callback(self, auth: AuthorizedUpdate) -> None:
        cid = auth.chat_id
        qid = auth.payload.get("id") or ""
        data = auth.payload.get("data")
        msg = auth.payload.get("message")
        mid = msg.get("message_id") if isinstance(msg, dict) else None
        if not isinstance(data, str):
            self._answer_cb_async(qid, "Expired.")
            return

        dedup_key = str(auth.update_id)

        # 1. Single-use "Retry safely (same key)" button after lost 202 on chat send.
        if data.startswith("retry:"):
            with self._lock:
                existing = self._retry_buttons.get(data)
                if existing is not None and existing[2] == cid and (existing[1] is None or existing[1] == mid):
                    entry = self._retry_buttons.pop(data, None)
                else:
                    entry = None
            if entry is None:
                self._answer_cb_async(qid, "Expired.")
                return
            turn_id, retry_mid, _owner_cid = entry
            clear_mid = retry_mid if retry_mid is not None else mid
            if clear_mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_reply_markup(cid, clear_mid, reply_markup=EMPTY_MARKUP)
            if self._is_dup(dedup_key):
                self._answer_cb_async(qid)
                return
            self._answer_cb_async(qid, "Retrying safely…")
            with self._lock:
                self._active_send_chat = cid
            try:
                ok = bool(self._controller.retry(turn_id, dedup_key))
            except OfficeError as exc:
                self._send_text(exc.message, chat_id=cid)
                return
            finally:
                with self._lock:
                    if self._active_send_chat == cid:
                        self._active_send_chat = None
            if not ok:
                self._send_text("Safe retry is no longer available for this request.", chat_id=cid)
            else:
                self._remember_turn_chat(turn_id, cid)
            return

        # 2. Pending inline picker / wizard / confirmation callback (strictly per chat).
        now = time.monotonic()
        with self._lock:
            menu = self._pending_menus.get(cid)
            cur_snap = self._snapshot
            expired_by_time = bool(menu is not None and menu.expires_at and now >= menu.expires_at)
            if expired_by_time:
                self._pending_menus.pop(cid, None)
                self._pending_wizards.pop(cid, None)
        if (
            menu is None
            or expired_by_time
            or (menu.message_id is not None and mid != menu.message_id)
            or data not in menu.actions
            or (cur_snap is not None and cur_snap.revision != menu.revision)
        ):
            if expired_by_time and mid is not None and (menu.message_id is None or mid == menu.message_id):
                with suppress(TelegramError):
                    self._api.edit_message_reply_markup(cid, mid, reply_markup=EMPTY_MARKUP)
            self._answer_cb_async(qid, "Expired.")
            return

        action = menu.actions[data]
        akind = action.get("kind")

        if akind == "port_choice" and menu.kind == "port_confirm":
            field_name = str(action.get("field"))
            if field_name not in ("model", "effort"):
                self._answer_cb_async(qid, "Expired.")
                return
            menu.data[field_name] = action.get("value")
            markup, actions = self._port_swap_markup(menu)
            with self._lock:
                if self._pending_menus.get(cid) is menu:
                    menu.actions = actions
                else:
                    self._answer_cb_async(qid, "Expired.")
                    return
            self._answer_cb_async(qid)
            if mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_text(cid, mid, self._port_swap_text(menu), reply_markup=markup, retry=True)
            return

        if akind == "page":
            new_page = int(action["page"])
            text, markup, actions, _tok, _pages = build_picker(
                menu.title, menu.items, page=new_page, menu_nonce=menu.menu_nonce
            )
            with self._lock:
                if self._pending_menus.get(cid) is menu:
                    menu.page = new_page
                    menu.actions = actions
            if mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_text(cid, mid, text, reply_markup=markup, retry=True)
            self._answer_cb_async(qid)
            return

        # Burn menu atomically before any I/O or wizard transition.
        with self._lock:
            if self._pending_menus.get(cid) is not menu:
                self._answer_cb_async(qid, "Expired.")
                return
            self._pending_menus.pop(cid, None)
            if akind in ("cancel", "close", "tk_prio"):
                self._pending_wizards.pop(cid, None)

        if mid is not None:
            with suppress(TelegramError):
                self._api.edit_message_reply_markup(cid, mid, reply_markup=EMPTY_MARKUP)

        if akind in ("cancel", "close"):
            self._answer_cb_async(qid, "Closed.")
            return

        if akind == "select_agent":
            if self._is_dup(dedup_key):
                self._answer_cb_async(qid)
                return
            self._answer_cb_async(qid, "Selected.")
            self._select_agent(str(action["agent"]), dedup_key, revision=menu.revision)
            return

        # ---- Lifecycle callbacks ----

        if akind == "lc_pick":
            agent_name = str(action["agent"])
            currently_paused = bool(action["paused"])
            self._answer_cb_async(qid)
            snap = self._fresh_snapshot(refresh=True)
            ag = next((a for a in snap.agents if a.name == agent_name), None)
            if ag is None:
                self._send_text(f"Agent {agent_name} is no longer in the office.")
                return
            self._open_lifecycle_actions(agent_name, ag.paused if ag is not None else currently_paused, snap)
            return

        if akind == "lc_pause_step":
            self._answer_cb_async(qid)
            snap = self._fresh_snapshot(refresh=True)
            self._open_pause_confirm(str(action["agent"]), bool(action["paused"]), snap.revision)
            return

        if akind == "lc_retire_step":
            agent_name = str(action["agent"])
            self._answer_cb_async(qid)
            snap = self._fresh_snapshot(refresh=True)
            if agent_name not in set(getattr(snap, "retirable", ()) or ()):
                self._send_text(f"Agent {agent_name} is not eligible for retirement.")
                return
            with self._lock:
                self._pending_wizards[cid] = _PendingWizard("retire_type", snap.revision, {"agent": agent_name}, expires_at=self._menu_deadline())
            self._send_text(
                f'Retire {agent_name} — type "{agent_name}" exactly (case-sensitive) to continue, or /cancel.'
            )
            return

        if akind == "lc_undo":
            self._answer_cb_async(qid)
            snap = self._fresh_snapshot(refresh=True)
            self._open_pause_confirm(str(action["agent"]), bool(action["paused"]), snap.revision)
            return

        if akind == "lc_confirm":
            if self._is_dup(dedup_key):
                self._answer_cb_async(qid)
                return
            agent_name = str(action["agent"])
            target_paused = bool(action["paused"])
            verb = "Pause" if target_paused else "Resume"
            try:
                stream_id = self._controller.set_paused(
                    agent_name,
                    target_paused,
                    dedup_key,
                    confirmed=True,
                    revision=menu.revision,
                )
            except OfficeError as exc:
                self._answer_cb_async(qid, "Failed.")
                self._send_text(exc.message)
                return
            if stream_id is None:
                self._answer_cb_async(qid)
                return
            snap = self._fresh_snapshot(refresh=True)
            self._answer_cb_async(qid, f"{verb} queued.")
            tok = nonce()
            cb_undo = f"{tok}:u"
            undo_verb = "Resume" if target_paused else "Pause"
            markup = {"inline_keyboard": [[{"text": f"↩ Undo ({undo_verb})", "callback_data": cb_undo}]]}
            undo_menu = _PendingMenu(
                kind="lifecycle_action",
                title=f"Undo {verb}",
                items=[],
                menu_nonce=tok,
                message_id=None,
                revision=snap.revision,
                actions={cb_undo: {"kind": "lc_undo", "agent": agent_name, "paused": not target_paused}},
                expires_at=self._menu_deadline(),
            )
            with self._lock:
                self._pending_menus[cid] = undo_menu
            sent = self._send_text(f"{verb} queued for {agent_name}.", chat_id=cid, reply_markup=markup)
            umid = sent.get("message_id") if isinstance(sent, dict) else None
            if umid is not None:
                with self._lock:
                    if self._pending_menus.get(cid) is undo_menu:
                        undo_menu.message_id = umid
            return

        if akind == "retire_confirm":
            if self._is_dup(dedup_key):
                self._answer_cb_async(qid)
                return
            agent_name = str(action["agent"])
            typed_name = str(action["typed_name"])
            try:
                res = self._controller.retire(
                    agent_name,
                    typed_name,
                    dedup_key,
                    confirmed=True,
                    revision=menu.revision,
                )
            except OfficeError as exc:
                self._answer_cb_async(qid, "Failed.")
                if exc.code == "uncertain":
                    self._send_text(f"Retirement outcome unknown for {agent_name}. Check /overview before trying again.")
                else:
                    self._send_text(exc.message)
                return
            if res is None:
                self._answer_cb_async(qid)
                return
            snap = self._fresh_snapshot(refresh=True)
            self._sync_commands(snap)
            self._answer_cb_async(qid, f"Retire {res.status}.")
            self._send_text(
                f"Retirement {res.status} for {agent_name}.",
                reply_markup=build_office_keyboard(snap),
            )
            return

        if akind == "port_target":
            agent_name = str(action["agent"])
            self._answer_cb_async(qid)
            snap = self._fresh_snapshot(refresh=True)
            target = next((agent for agent in snap.agents if agent.name == agent_name), None)
            if target is None or not target.can_switch_port:
                self._send_text(f"Port switching is no longer available for {agent_name}.")
                return
            if target.switching is not None:
                self._send_text(f"A port switch is already running for {agent_name}; checking its roster state.")
                self._start_port_watch(agent_name, target.switching.from_port, target.switching.to_port,
                                       target.switching.stream_id, cid, None)
                return
            self._open_port_confirm(target, snap.revision)
            return

        if akind == "port_retry":
            agent_name = str(action["agent"])
            self._answer_cb_async(qid)
            snap = self._fresh_snapshot(refresh=True)
            target = next((agent for agent in snap.agents if agent.name == agent_name), None)
            if target is None or not target.can_switch_port or target.switching is not None:
                self._send_text(f"Port switching is unavailable for {agent_name}; refresh the roster before trying again.")
                return
            self._open_port_confirm(target, snap.revision)
            return

        if akind == "port_confirm":
            agent_name = str(action["agent"])
            to_port = str(action["to"])
            model = menu.data.get("model")
            effort = menu.data.get("effort")
            self._answer_cb_async(qid, "Switch queued…")
            try:
                result = self._controller.switch_port(
                    agent_name, to_port, dedup_key, model=model, effort=effort,
                    confirmed=True, revision=menu.revision,
                )
            except OfficeError as exc:
                snap = None
                with suppress(OfficeError):
                    snap = self._fresh_snapshot(refresh=True)
                if exc.code == "swap_in_progress" or exc.status == 409:
                    self._send_text(f"Port switch conflict for {agent_name}: another switch is already running. No request was repeated.")
                    target = next((agent for agent in snap.agents if agent.name == agent_name), None) if snap else None
                    if target and target.switching:
                        self._start_port_watch(agent_name, target.switching.from_port, target.switching.to_port,
                                               target.switching.stream_id, cid, None)
                    return
                if exc.code == "uncertain":
                    sent = self._send_text(f"Port switch admission is unknown for {agent_name}. Checking the roster; no request will be repeated.", chat_id=cid)
                    mid2 = sent.get("message_id") if sent else None
                    self._start_port_watch(agent_name, str(action["from"]), to_port, None, cid, mid2)
                    return
                self._send_text(exc.message, chat_id=cid)
                return
            if result is None:
                return
            sent = self._send_text(
                f"Switching {agent_name}: {action['from']} → {to_port} · 0s. Sending, pause and retire are locked while the switch is checked.",
                chat_id=cid,
            )
            mid2 = sent.get("message_id") if sent else None
            self._start_port_watch(agent_name, str(action["from"]), to_port, result.stream_id, cid, mid2)
            return

        # ---- Ticket wizard & confirm callbacks ----

        if akind == "tk_agent":
            agent_name = str(action["agent"])
            self._answer_cb_async(qid)
            with self._lock:
                self._pending_wizards[cid] = _PendingWizard("ticket_title", menu.revision, {"agent": agent_name}, expires_at=self._menu_deadline())
            self._send_text(f"Add ticket for {agent_name} — send the ticket title (or /cancel):")
            return

        if akind == "tk_prio":
            self._answer_cb_async(qid)
            snap = self._fresh_snapshot(refresh=True)
            self._open_ticket_confirm(
                str(action["agent"]),
                str(action["title"]),
                str(action["description"]),
                action.get("priority"),
                snap.revision,
            )
            return

        if akind == "tk_confirm":
            if self._is_dup(dedup_key):
                self._answer_cb_async(qid)
                return
            agent_name = str(action["agent"])
            try:
                res = self._controller.add_ticket(
                    agent_name,
                    str(action["title"]),
                    str(action["description"]),
                    dedup_key,
                    priority=action.get("priority"),
                    confirmed=True,
                    revision=menu.revision,
                )
            except OfficeError as exc:
                self._answer_cb_async(qid, "Failed.")
                if exc.code == "uncertain":
                    self._send_text("Ticket creation unknown. It may still be queued. Check /board before trying again.")
                else:
                    self._send_text(exc.message)
                return
            if res is None:
                self._answer_cb_async(qid)
                return
            self._answer_cb_async(qid, f"Ticket {res.status}.")
            tid_part = f" ({res.ticket_id[:8]})" if res.ticket_id else ""
            self._send_text(f"Ticket {res.status} for {agent_name}{tid_part}.")
            return

        # ---- Hire wizard & confirm callbacks ----

        if akind == "hire_cli":
            self._answer_cb_async(qid)
            state = {k: v for k, v in action.items() if k != "kind"}
            self._open_hire_port_picker(state, menu.revision)
            return

        if akind == "hire_port":
            self._answer_cb_async(qid)
            state = {k: v for k, v in action.items() if k != "kind"}
            self._open_hire_provider_picker(state, menu.revision)
            return

        if akind == "hire_provider":
            self._answer_cb_async(qid)
            state = {k: v for k, v in action.items() if k != "kind"}
            if state["port_type"] == "tmux":
                state["model"] = None
                state["effort"] = None
                snap = self._fresh_snapshot(refresh=True)
                self._open_hire_confirm(state, snap.revision)
            else:
                self._open_hire_model_picker(state, menu.revision)
            return

        if akind == "hire_model":
            self._answer_cb_async(qid)
            state = {k: v for k, v in action.items() if k != "kind"}
            self._open_hire_effort_picker(state, menu.revision)
            return

        if akind == "hire_effort":
            self._answer_cb_async(qid)
            state = {k: v for k, v in action.items() if k != "kind"}
            snap = self._fresh_snapshot(refresh=True)
            self._open_hire_confirm(state, snap.revision)
            return

        if akind == "hire_confirm":
            if self._is_dup(dedup_key):
                self._answer_cb_async(qid)
                return
            name = str(action["name"])
            cli = str(action["cli"])
            port_type = str(action["port_type"])
            provider = str(action["provider"])
            try:
                res = self._controller.hire(
                    name,
                    cli,
                    port_type,
                    provider,
                    dedup_key,
                    model=action.get("model"),
                    effort=action.get("effort"),
                    confirmed=True,
                    revision=menu.revision,
                )
            except OfficeError as exc:
                self._answer_cb_async(qid, "Failed.")
                if exc.code == "uncertain":
                    self._send_text(f"Hire outcome unknown for {name}. Check /overview before trying again.")
                else:
                    self._send_text(exc.message)
                return
            if res is None:
                self._answer_cb_async(qid)
                return
            snap = self._fresh_snapshot(refresh=True)
            self._sync_commands(snap)
            self._answer_cb_async(qid, f"Hire {res.status}.")
            self._send_text(
                f"Hire {res.status} for {name} ({cli}, {port_type}).",
                reply_markup=build_office_keyboard(snap),
            )
            return

        # ---- Broadcast confirm callback ----

        if akind == "bc_confirm":
            if self._is_dup(dedup_key):
                self._answer_cb_async(qid)
                return
            try:
                res = self._controller.broadcast(
                    str(action["text"]),
                    dedup_key,
                    confirmed=True,
                    revision=menu.revision,
                )
            except OfficeError as exc:
                self._answer_cb_async(qid, "Failed.")
                if exc.code == "uncertain":
                    self._send_text("Broadcast outcome unknown. Check /delivery or /dead host before trying again.")
                else:
                    self._send_text(exc.message)
                return
            if res is None:
                self._answer_cb_async(qid)
                return
            self._answer_cb_async(qid, f"Broadcast {res.status}.")
            self._send_text(
                f"Broadcast {res.status}. Delivery may be partial (host dead-letters plain messages); "
                "use /delivery or /dead host to inspect."
            )
            return

        # ---- Local /new confirm callback ----

        if akind == "new_confirm":
            if self._is_dup(dedup_key):
                self._answer_cb_async(qid)
                return
            agent_name = str(action["agent"])
            try:
                snap = self._controller.new_session(
                    agent_name,
                    dedup_key,
                    confirmed=True,
                    revision=menu.revision,
                )
            except OfficeError as exc:
                self._answer_cb_async(qid, "Failed.")
                self._send_text(exc.message)
                return
            if snap is None:
                self._answer_cb_async(qid)
                return
            with self._lock:
                self._snapshot = snap
            self._answer_cb_async(qid, "New chat started.")
            self._send_text(
                f"Started a new local conversation for {agent_name}. (Previous server memory is not deleted.)",
                reply_markup=build_office_keyboard(snap),
            )
            return

        self._answer_cb_async(qid, "Expired.")

    # ---- Event worker ----

    def _handle_event(self, event: Any) -> None:
        if not isinstance(event, Event):
            return

        kind = event.kind

        if kind == "snapshot":
            if event.snapshot is not None:
                with self._lock:
                    self._snapshot = event.snapshot
            return

        if kind == "thinking":
            tid = event.turn_id
            if not tid:
                return
            with self._lock:
                cid = self._turn_chats.get(tid) or self._active_send_chat or self._chat_id
                self._turn_chats[tid] = cid
            snap = self._cached_snapshot()
            label = event.agent or "agent"
            ag_obj = next((a for a in snap.agents if a.name == event.agent), None)
            stop_data = f"stop:{tid}" if (ag_obj is not None and getattr(ag_obj, "can_cancel", False)) else None
            bubble = LiveBubble(
                self._api,
                cid,
                label,
                stop_data=stop_data,
                show_activity=snap.activity_enabled,
                edit_interval=self._edit_interval,
                typing_interval=self._typing_interval,
            )
            with self._lock:
                self._bubbles[tid] = bubble
            try:
                with suppress(TelegramError):
                    bubble.start()
            finally:
                self._release_gate(tid)
            return

        if kind == "accepted":
            cid = self._chat_for_turn(event.turn_id)
            # Superseded attempts can still be admitted later and still receive 👀 on original prompt.
            self._react_received(event.prompt_ref, chat_id=cid)
            if event.code == "paused":
                label = event.agent or "Agent"
                self._send_text(f"⏸ {label} is paused — queued until resume.", chat_id=cid)
            return

        if kind == "activity":
            tid = event.turn_id
            if not tid:
                return
            with self._lock:
                bubble = self._bubbles.get(tid)
            if bubble is not None and event.tool:
                # Tool names only (never args/commands/output).
                bubble.on_progress("tool", name=event.tool)
            return

        if kind == "reply":
            # A mute transition during text delivery must never revive this reply.
            with self._lock:
                speech = self._voice is not None and self._voice.enabled
                revision = self._voice_revision
            tid = event.turn_id
            cid = self._chat_for_turn(tid)
            bubble = self._pop_bubble(tid)
            raw_text = event.text if isinstance(event.text, str) else ""
            has_output = bool(raw_text.strip())
            body = raw_text if has_output else "Completed without text."
            if event.agent:
                body = f"{event.agent}: {body}"
            delivered = False
            if bubble is not None:
                with suppress(TelegramError):
                    bubble.finish(body, outcome="completed", has_output=has_output)
                    delivered = True
            else:
                delivered = self._send_text(body, chat_id=cid) is not None
            if delivered and speech and has_output:
                with self._lock:
                    if revision == self._voice_revision:
                        self._voice.submit(raw_text)
            return

        if kind == "ended":
            tid = event.turn_id
            cid = self._chat_for_turn(tid)
            bubble = self._pop_bubble(tid)
            code = event.code or ""
            msg = event.text or ("Stopped." if code == "cancelled" else ("Run failed." if code == "failed" else "Wait ended."))
            outcome = "failed" if code == "failed" else ("uncertain" if code in ("completed_no_reply", "reply_unavailable") else "cancelled")
            if bubble is not None:
                with suppress(TelegramError):
                    bubble.finish(msg, outcome=outcome, has_output=False)
            else:
                self._send_text(msg, chat_id=cid)
            return

        if kind == "rejected":
            tid = event.turn_id
            cid = self._chat_for_turn(tid)
            bubble = self._pop_bubble(tid)
            msg = event.text or f"Request rejected ({event.code or 'rejected'})."
            if bubble is not None:
                with suppress(TelegramError):
                    bubble.finish(msg, outcome="failed", has_output=False)
            else:
                self._send_text(msg, chat_id=cid)
            return

        if kind == "uncertain":
            tid = event.turn_id
            cid = self._chat_for_turn(tid)
            bubble = self._pop_bubble(tid)
            msg = event.text or "Delivery outcome unknown. Check office status before sending again."
            if bubble is not None:
                with suppress(TelegramError):
                    bubble.finish(msg, outcome="uncertain", has_output=False)
            else:
                self._send_text(msg, chat_id=cid)
            if event.can_retry and tid:
                cb = f"retry:{nonce()}"
                markup = {"inline_keyboard": [[{"text": "🔁 Retry safely (same key)", "callback_data": cb}]]}
                with self._lock:
                    self._retry_buttons[cb] = (tid, None, cid)
                sent = self._send_text(
                    "Admission was interrupted. Tap to retry once using the same Idempotency-Key (or ignore to avoid sending if it never arrived).",
                    chat_id=cid,
                    reply_markup=markup,
                )
                rmid = sent.get("message_id") if isinstance(sent, dict) else None
                if rmid is not None:
                    with self._lock:
                        if cb in self._retry_buttons:
                            self._retry_buttons[cb] = (tid, rmid, cid)
            return

        if kind == "message":
            # Later replies, replies after 120s timeout, and unsolicited messages are ALWAYS new standalone messages.
            body = event.text or ""
            if event.agent:
                body = f"{event.agent}: {body}"
            if body.strip():
                if event.turn_id and self._has_turn_chat(event.turn_id):
                    self._send_text(body, chat_id=self._chat_for_turn(event.turn_id))
                else:
                    for cid in self._allowed_chat_ids:
                        self._send_text(body, chat_id=cid)
            return

        if kind == "attachment":
            att = event.attachment
            if not isinstance(att, Attachment):
                return
            agent = event.agent or "agent"
            if att.caption.strip():
                full_cap = f"from {agent}: {att.caption}"
                if utf16_len(full_cap) <= TELEGRAM_CAPTION_MAX_UTF16:
                    doc_cap = full_cap
                    extra_text = None
                else:
                    doc_cap = f"from {agent}"
                    extra_text = f"{agent}: {att.caption}"
            else:
                doc_cap = f"from {agent}"
                extra_text = None
            targets = (
                (self._chat_for_turn(event.turn_id),)
                if event.turn_id and self._has_turn_chat(event.turn_id)
                else self._allowed_chat_ids
            )
            for cid in targets:
                try:
                    self._api.send_document(
                        cid,
                        att.filename,
                        att.data,
                        mime_type=att.mime_type,
                        caption=doc_cap,
                    )
                except TelegramError:
                    self._send_text(
                        f"Could not deliver attachment {att.filename} from {agent} to Telegram.",
                        chat_id=cid,
                    )
                else:
                    if extra_text:
                        self._send_text(extra_text, chat_id=cid)
            return

        if kind == "attachment_rejected":
            msg = event.text or f"{event.agent or 'Agent'} sent an attachment that was refused."
            targets = (
                (self._chat_for_turn(event.turn_id),)
                if event.turn_id and self._has_turn_chat(event.turn_id)
                else self._allowed_chat_ids
            )
            for cid in targets:
                self._send_text(msg, chat_id=cid)
            return

        if kind == "alert":
            if not self._alert_chat_ids:
                return
            if event.alert is not None:
                text = format_alert(event.alert)
            elif event.text:
                text = f"🔔 Alert\n{event.text}"
            else:
                return
            for cid in self._alert_chat_ids:
                self._send_text(text, chat_id=cid)
            return

        if kind == "fatal":
            with self._lock:
                self._fatal_error = event.text or "Fatal office stream error."
            self._stop.set()
            self._api.abort_poll()
            return

    def _pop_bubble(self, turn_id: str | None) -> LiveBubble | None:
        self._release_gate(turn_id)
        if not turn_id:
            return None
        with self._lock:
            return self._bubbles.pop(turn_id, None)

    # ---- Lifecycle ----

    def run_polling(self, *, poll_timeout: int = 25) -> None:
        snap = self._fresh_snapshot(refresh=False)
        self._sync_commands(snap)
        self._controller.start()
        if self._stop.is_set():
            return
        poll(self._api, self.handle_update, self._stop, commands=None, poll_timeout=poll_timeout)

    def wait_idle(self, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                return False
            if (
                self._cmd_worker.wait_drained(timeout=min(0.05, rem))
                and self._events_queue.empty()
                and self._event_worker.wait_drained(timeout=min(0.05, rem))
            ):
                return True
            time.sleep(0.01)

    def stop(self, *, timeout_s: float = 3.0) -> None:
        self._stop.set()
        self._api.abort_poll()
        if self._voice is not None:
            self._voice.close()
        if self._start_gate is not None:
            self._start_gate.close()
        with suppress(Exception):
            self._controller.shutdown(timeout_s=timeout_s)
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        with self._lock:
            bubbles = list(self._bubbles.values())
            aux = list(self._aux_threads)
        for bubble in bubbles:
            bubble.close()
        self._cmd_worker.stop()
        self._cmd_worker.join(timeout=max(0.0, deadline - time.monotonic()))
        self._events_queue.put(_STOP_SENTINEL)
        self._event_pump.join(timeout=max(0.0, deadline - time.monotonic()))
        self._event_worker.stop()
        self._event_worker.join(timeout=max(0.0, deadline - time.monotonic()))
        for t in aux:
            if t is not threading.current_thread():
                t.join(timeout=max(0.0, deadline - time.monotonic()))
