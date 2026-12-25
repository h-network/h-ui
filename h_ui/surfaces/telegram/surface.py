"""Greenfield single-agent, single-session Telegram surface over `h_ui.core`.

Architecture:
- Polling thread runs `AccessGate.authorize(update)`, silently declines
  `edited_message`, handles inline `⏹ Stop` and `/cancel` immediately
  (non-blocking), and enqueues all other authorized updates onto a FIFO command
  worker.
- `Controller` emits `UiEvent`s non-blockingly into `events_queue`; a dedicated
  FIFO event worker renders `TurnStarted -> TurnAccepted -> Progress/Text ->
  TurnTerminal` in causal order without stalling polling or SSE reads.
- `prompt_ref` (user's prompt `message_id`) stays strictly on the surface keyed
  by `turn_id` and is synchronized before turn events are consumed.
"""
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, field
import io
import queue
import secrets
import sys
import threading
import time
from typing import Any

from h_ui.core import (
    ATTACHMENT_MAX_BYTES,
    ATTACHMENT_MAX_PER_RUN,
    AttachmentRef,
    CancelTurn,
    ChatSnapshot,
    CheckRunStatus,
    ControllerError,
    GetHistory,
    GetSnapshot,
    GetUsage,
    SelectProvider,
    SetActivity,
    SetEffort,
    SetMemory,
    SetModel,
    Shutdown,
    StateChanged,
    StatusCheckResult,
    SubmitPrompt,
    TurnAccepted,
    TurnBusy,
    TurnEvent,
    TurnProgress,
    TurnRejected,
    TurnStarted,
    TurnStopping,
    TurnTerminal,
    TurnTextDelta,
    TurnTextReplace,
    sanitize_attachment_filename,
)

from .access import AccessGate, AuthorizedUpdate
from .api import TelegramApi, TelegramError, chunks, poll
from .attachments import (
    ATTACHMENTS_DISABLED_TEXT,
    EMPTY_FILE_TEXT,
    UNSUPPORTED_MEDIA_TEXT,
    InboundFile,
    extract_inbound_file,
    format_attachment_error,
    format_too_large,
    format_too_many,
)
from .bubble import EMPTY_MARKUP, LiveBubble
from .keyboard import (
    build_commands,
    build_keyboard,
    build_picker,
    effort_label,
    format_help,
    format_history,
    format_settings,
    format_status,
    format_usage,
    memory_choices,
    memory_label,
    nonce,
    parse_input,
    reason_label,
)

BUSY_TEXT = "Still working. Use Stop or /cancel before starting another run."
ATTACHMENT_BUSY_TEXT = "Still working. Use Stop or /cancel, then resend your files."
EXTERNAL_BUSY_TEXT = (
    "The agent is busy with a run started from another client. "
    "Wait for it to finish, or stop it in the client that started it."
)
UNCERTAIN_TEXT = "Run outcome unknown. Check history or workspace before repeating the request."
SESSION_MGMT_REFUSAL = "Session management is handled on the CLI, not in Telegram."
_SESSION_MGMT_CMDS = frozenset({"sessions", "new", "rename", "fork", "delete"})
_STOP_SENTINEL = object()
DEFAULT_ALBUM_SETTLE_S = 1.5


@dataclass
class _AlbumBuffer:
    media_group_id: str
    first_auth: AuthorizedUpdate
    items: list[InboundFile | None] = field(default_factory=list)
    existing_names: set[str] = field(default_factory=set)
    caption: str = ""
    created_at: float = field(default_factory=time.monotonic)
    max_deadline: float = 0.0
    timer: threading.Timer | None = None


@dataclass(frozen=True)
class _FlushAlbum:
    buf: _AlbumBuffer


@dataclass
class _TurnView:
    turn_id: str
    bubble: LiveBubble
    stop_data: str | None


@dataclass
class _PendingMenu:
    kind: str  # "cli" | "model" | "effort" | "memory" | "history"
    title: str
    items: list[tuple[str, dict[str, Any]]]
    menu_nonce: str
    message_id: int | None
    revision: int
    actions: dict[str, dict[str, Any]]
    footer: str | None = None
    page: int = 0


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
                print("telegram: worker failed handling an item.", file=sys.stderr, flush=True)
            finally:
                self._queue.task_done()


class TurnStartGate:
    """Blocks `Controller`'s `before_submit(turn_id)` until Thinking+Stop is posted (or stopped)."""

    def __init__(self, *, timeout_s: float = 5.0) -> None:
        self._timeout_s = max(0.1, float(timeout_s))
        self._lock = threading.Lock()
        self._events: dict[str, threading.Event] = {}
        self._ready: set[str] = set()
        self._closed = False

    def wait(self, turn_id: str) -> None:
        """Pass as `Controller(..., before_submit=gate.wait)`."""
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
        """Release the gate once `bubble.start()` completes or the turn is cancelled."""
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


class TelegramSurface:
    """Connects `TelegramApi` + `AccessGate` + `LiveBubble` to `h_ui.core.Controller`."""

    def __init__(
        self,
        api: TelegramApi,
        controller: Any,
        allowed_chat_id: int,
        events_queue: queue.Queue[Any],
        stop_event: threading.Event | None = None,
        *,
        start_gate: TurnStartGate | None = None,
        voice=None,
        edit_interval: float = 1.0,
        typing_interval: float = 4.5,
        album_settle_s: float = DEFAULT_ALBUM_SETTLE_S,
    ) -> None:
        if type(allowed_chat_id) is not int or allowed_chat_id <= 0:
            raise ValueError("allowed_chat_id must be a single positive integer.")
        self._api = api
        self._controller = controller
        self._chat_id = allowed_chat_id
        self._cid_str = str(allowed_chat_id)
        self._access = AccessGate(frozenset({allowed_chat_id}))
        self._events_queue = events_queue
        self._stop = stop_event if stop_event is not None else threading.Event()
        self._start_gate = start_gate
        self._voice = voice
        self._voice_epoch = 0
        if voice is not None:
            from .voice import VoiceReplies
            if isinstance(voice, VoiceReplies):
                voice.ensure_max_chars()
        self._edit_interval = edit_interval
        self._typing_interval = typing_interval
        self._album_settle_s = max(0.02, float(album_settle_s))

        self._lock = threading.RLock()
        self._submit_cond = threading.Condition()
        self._submitting = False
        self._prompt_refs: dict[str, int] = {}
        self._attachment_turns: set[str] = set()
        self._albums: dict[str, _AlbumBuffer] = {}

        self._snapshot: ChatSnapshot | None = None
        self._turns: dict[str, _TurnView] = {}
        self._active_turn_id: str | None = None
        self._pending_menu: _PendingMenu | None = None
        self._checks: dict[str, tuple[str, int | None]] = {}  # cb_data -> (turn_id, message_id)
        self._aux_threads: set[threading.Thread] = set()

        self._cmd_worker = _FifoWorker("tg-cmd", self._process_update)
        self._event_worker = _FifoWorker("tg-ev", self._handle_event)
        self._event_pump = threading.Thread(target=self._pump_events, name="tg-pump", daemon=True)
        self._event_pump.start()

    def _release_gate(self, turn_id: str) -> None:
        if self._start_gate is not None:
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
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        last: dict[str, Any] | None = None
        parts = list(chunks(text))
        for idx, part in enumerate(parts):
            markup = reply_markup if idx == len(parts) - 1 else None
            with suppress(TelegramError):
                last = self._api.send_message(self._chat_id, part, reply_markup=markup, retry=True)
        return last

    def _fresh_snapshot(self) -> ChatSnapshot:
        snap = self._controller.dispatch(GetSnapshot(self._cid_str))
        with self._lock:
            self._snapshot = snap
        return snap

    def _cached_snapshot(self) -> ChatSnapshot:
        with self._lock:
            snap = self._snapshot
        if snap is not None:
            return snap
        return self._fresh_snapshot()

    def _pump_events(self) -> None:
        while True:
            item = self._events_queue.get()
            if item is _STOP_SENTINEL:
                return
            self._event_worker.submit(item)

    # ---- Polling-thread entrypoint (must never block on slow HTTP) ----

    def handle_update(self, update: dict[str, Any]) -> None:
        auth = self._access.authorize(update)
        if auth is None:
            return
        if auth.kind == "edited_message":
            return
        if auth.kind == "callback_query" and self._try_immediate_stop_callback(auth):
            return
        if auth.kind == "message" and self._try_immediate_cancel_command(auth):
            return
        self._cmd_worker.submit(auth)

    def _try_immediate_stop_callback(self, auth: AuthorizedUpdate) -> bool:
        data = auth.payload.get("data")
        if not isinstance(data, str) or not data.startswith("stop:"):
            return False
        qid = auth.payload.get("id") or ""
        msg = auth.payload.get("message")
        mid = msg.get("message_id") if isinstance(msg, dict) else None
        with self._lock:
            turn_id = self._active_turn_id
            view = self._turns.get(turn_id) if turn_id else None
            matched = (
                view is not None
                and view.stop_data is not None
                and secrets.compare_digest(data, view.stop_data)
                and (view.bubble.owns_message(mid) or view.bubble.message_id is None)
            )
        if not matched or view is None or turn_id is None:
            self._answer_cb_async(qid, "Expired.")
            return True
        view.bubble.mark_stopping()
        with suppress(ControllerError):
            self._controller.dispatch(CancelTurn(self._cid_str, turn_id))
        self._release_gate(turn_id)
        self._answer_cb_async(qid, "Stopping…")
        return True

    def _try_immediate_cancel_command(self, auth: AuthorizedUpdate) -> bool:
        text = auth.payload.get("text")
        if not isinstance(text, str):
            return False
        cmd, _arg = parse_input(text)
        if cmd != "cancel":
            return False
        with self._lock:
            turn_id = self._active_turn_id
            view = self._turns.get(turn_id) if turn_id else None
        if view is not None and turn_id is not None:
            view.bubble.mark_stopping()
            with suppress(ControllerError):
                self._controller.dispatch(CancelTurn(self._cid_str, turn_id))
            self._release_gate(turn_id)
        else:
            self._spawn_aux(self._send_text, "No active run.")
        return True

    # ---- Command worker ----

    def _process_update(self, auth: Any) -> None:
        if isinstance(auth, _FlushAlbum):
            self._handle_inbound_files(
                auth.buf.first_auth,
                auth.buf.items,
                auth.buf.caption,
                str(auth.buf.first_auth.update_id),
            )
            return
        if auth.kind == "callback_query":
            self._handle_callback(auth)
        elif auth.kind == "message":
            self._handle_message(auth)

    def _trigger_album_flush(self, media_group_id: str, buf: _AlbumBuffer) -> None:
        with self._lock:
            if self._albums.get(media_group_id) is not buf:
                return
            del self._albums[media_group_id]
        if self._stop.is_set():
            return
        self._cmd_worker.submit(_FlushAlbum(buf))

    def _buffer_album_item(self, auth: AuthorizedUpdate, media_group_id: str) -> None:
        if self._is_dup(str(auth.update_id)):
            return
        with self._lock:
            if self._stop.is_set():
                return
            buf = self._albums.get(media_group_id)
            if buf is None:
                now = time.monotonic()
                buf = _AlbumBuffer(
                    media_group_id=media_group_id,
                    first_auth=auth,
                    created_at=now,
                    max_deadline=now + max(self._album_settle_s * 3.0, 0.2),
                )
                self._albums[media_group_id] = buf
            inbound = extract_inbound_file(auth.payload, existing_names=buf.existing_names)
            buf.items.append(inbound)
            if not buf.caption:
                cap = auth.payload.get("caption")
                if isinstance(cap, str) and cap.strip():
                    buf.caption = cap
            if buf.timer is not None:
                buf.timer.cancel()
            delay = max(0.01, min(self._album_settle_s, buf.max_deadline - time.monotonic()))
            timer = threading.Timer(delay, self._trigger_album_flush, args=(media_group_id, buf))
            timer.daemon = True
            buf.timer = timer
            timer.start()

    def _discard_staged(self, attachment_ids: list[str]) -> None:
        discard = getattr(self._controller, "discard_attachment", None)
        if not callable(discard):
            return
        for aid in attachment_ids:
            with suppress(ControllerError, Exception):
                discard(aid)

    def _handle_inbound_files(
        self,
        auth: AuthorizedUpdate,
        items: list[InboundFile | None],
        prompt_text: str,
        dedup_key: str,
    ) -> None:
        if self._is_dup(dedup_key):
            return
        if not items or any(item is None for item in items):
            self._send_text(UNSUPPORTED_MEDIA_TEXT)
            return
        files = [item for item in items if item is not None]
        snap = self._fresh_snapshot()
        limits = snap.attachment_limits
        if limits is None:
            self._send_text(ATTACHMENTS_DISABLED_TEXT)
            return
        if len(files) > limits.max_per_run:
            self._send_text(format_too_many(len(files), limits.max_per_run))
            return
        with self._lock:
            local_busy = self._active_turn_id is not None
        if local_busy:
            self._send_text(ATTACHMENT_BUSY_TEXT)
            return
        for item in files:
            if item.file_size is not None:
                if item.file_size == 0:
                    self._send_text(EMPTY_FILE_TEXT)
                    return
                if item.file_size > limits.max_bytes:
                    self._send_text(format_too_large(item.filename, item.file_size, limits.max_bytes))
                    return

        uploaded_ids: list[str] = []
        try:
            for item in files:
                if self._stop.is_set():
                    self._discard_staged(uploaded_ids)
                    return
                info = self._api.get_file(item.file_id)
                fsize = info.get("file_size")
                if type(fsize) is int:
                    if fsize == 0:
                        self._discard_staged(uploaded_ids)
                        self._send_text(EMPTY_FILE_TEXT)
                        return
                    if fsize > limits.max_bytes:
                        self._discard_staged(uploaded_ids)
                        self._send_text(format_too_large(item.filename, fsize, limits.max_bytes))
                        return
                try:
                    raw = self._api.download_file(info["file_path"], max_bytes=limits.max_bytes)
                except ValueError:
                    self._discard_staged(uploaded_ids)
                    self._send_text(format_too_large(item.filename, None, limits.max_bytes))
                    return
                if not raw:
                    self._discard_staged(uploaded_ids)
                    self._send_text(EMPTY_FILE_TEXT)
                    return
                ref = self._controller.upload_attachment(
                    item.filename,
                    io.BytesIO(raw),
                    len(raw),
                    mime_type=item.mime_type,
                )
                uploaded_ids.append(ref.attachment_id)
        except ControllerError as exc:
            self._discard_staged(uploaded_ids)
            self._send_text(exc.message)
            return
        except (TelegramError, ValueError):
            self._discard_staged(uploaded_ids)
            self._send_text("Could not download attachment from Telegram. Try sending it again.")
            return

        self._submit_prompt(
            auth,
            prompt_text,
            dedup_key,
            attachment_ids=tuple(uploaded_ids),
            return_attachments=True,
        )

    def _handle_message(self, auth: AuthorizedUpdate) -> None:
        text = auth.payload.get("text")
        if not isinstance(text, str) or not text.strip():
            mgid = auth.payload.get("media_group_id")
            if isinstance(mgid, str) and mgid.strip():
                self._buffer_album_item(auth, mgid.strip())
                return
            inbound = extract_inbound_file(auth.payload)
            if inbound is not None:
                cap = auth.payload.get("caption")
                prompt_text = cap if isinstance(cap, str) and cap.strip() else ""
                self._handle_inbound_files(auth, [inbound], prompt_text, str(auth.update_id))
                return
            self._send_text(UNSUPPORTED_MEDIA_TEXT)
            return

        dedup_key = str(auth.update_id)
        cmd, arg = parse_input(text)
        if cmd is None:
            self._submit_prompt(auth, text, dedup_key)
            return

        if cmd in _SESSION_MGMT_CMDS:
            self._send_text(SESSION_MGMT_REFUSAL)
            return

        if cmd.startswith("cli:"):
            self._select_cli(cmd.split(":", 1)[1], dedup_key)
            return

        if cmd in ("start", "help"):
            snap = self._fresh_snapshot()
            self._send_text(
                format_help(snap, voice_enabled=self._voice is not None),
                reply_markup=build_keyboard(snap),
            )
            return

        if cmd == "menu":
            snap = self._fresh_snapshot()
            self._send_text("Menu restored.", reply_markup=build_keyboard(snap))
            return

        if cmd == "hide":
            self._send_text(
                "Menu hidden. Send /menu to bring it back.",
                reply_markup={"remove_keyboard": True},
            )
            return

        if cmd == "status":
            snap = self._fresh_snapshot()
            self._send_text(format_status(snap), reply_markup=build_keyboard(snap))
            return

        if cmd == "settings":
            snap = self._fresh_snapshot()
            self._send_text(format_settings(snap), reply_markup=build_keyboard(snap))
            return

        if cmd == "voice" and self._voice is not None:
            self._handle_voice(arg)
            return

        if cmd == "usage":
            snap = self._cached_snapshot()
            try:
                usage = self._controller.dispatch(GetUsage(self._cid_str))
            except ControllerError as exc:
                self._send_text(exc.message)
                return
            self._send_text(format_usage(usage), reply_markup=build_keyboard(snap))
            return

        if cmd == "activity":
            self._handle_activity(arg, dedup_key)
            return

        if cmd == "cli":
            if arg:
                self._select_cli(arg.strip().lower(), dedup_key)
            else:
                self._open_cli_picker()
            return

        if cmd == "model":
            self._handle_model(arg, dedup_key)
            return

        if cmd == "effort":
            self._handle_effort(arg, dedup_key)
            return

        if cmd == "memory":
            self._handle_memory(arg, dedup_key)
            return

        if cmd == "recall":
            self._handle_recall(arg, dedup_key)
            return

        if cmd == "history":
            self._open_history()
            return

        self._send_text("Unknown command. Send /help to see available commands.")

    def _voice_mode(self) -> str:
        mode = getattr(self._voice, "mode", None)
        if mode in ("on", "full", "off"):
            return mode
        return "on" if getattr(self._voice, "enabled", False) else "off"

    def _handle_voice(self, arg: str) -> None:
        norm = arg.strip().lower()
        if not norm:
            mode = self._voice_mode()
            if mode == "on":
                self._send_text("Voice replies are on (normal excerpt). Use /voice on, /voice full, or /voice off.")
            elif mode == "full":
                self._send_text("Voice replies are full (whole answer as ordered notes). Use /voice on, /voice full, or /voice off.")
            else:
                self._send_text("Voice replies are off. Use /voice on, /voice full, or /voice off.")
            return

        if norm in ("on", "full", "off"):
            with self._lock:
                if norm == "off":
                    self._voice_epoch += 1
                setter = getattr(self._voice, "set_mode", None)
                if callable(setter):
                    setter(norm)
                else:
                    self._voice.enable(norm != "off")
            if norm == "on":
                self._send_text(
                    "Voice replies set to on (normal excerpt). "
                    "Use /voice full for whole answers or /voice off to mute."
                )
            elif norm == "full":
                self._send_text(
                    "Voice replies set to full (whole answer as ordered notes). "
                    "Edge sends all spoken text to Microsoft; offline Bryce stays local. "
                    "Use /voice on for excerpts or /voice off to mute."
                )
            else:
                self._send_text(
                    "Voice replies set to off. Pending speech cancelled. "
                    "Use /voice on or /voice full to resume."
                )
            return

        mode = self._voice_mode()
        self._send_text(f"Unknown voice mode. Voice replies are {mode}. Use /voice on, /voice full, or /voice off.")

    def _submit_prompt(
        self,
        auth: AuthorizedUpdate,
        text: str,
        dedup_key: str,
        *,
        attachment_ids: tuple[str, ...] = (),
        return_attachments: bool = False,
    ) -> None:
        if self._is_dup(dedup_key):
            return
        mid = auth.payload.get("message_id")
        prompt_mid = mid if type(mid) is int and mid > 0 else None
        with self._submit_cond:
            self._submitting = True
        try:
            turn_id = self._controller.dispatch(
                SubmitPrompt(
                    self._cid_str,
                    text,
                    dedup_key,
                    attachment_ids=attachment_ids,
                    return_attachments=return_attachments,
                )
            )
            with self._submit_cond:
                if turn_id is not None:
                    if prompt_mid is not None:
                        self._prompt_refs[turn_id] = prompt_mid
                    if attachment_ids:
                        self._attachment_turns.add(turn_id)
        except ControllerError as exc:
            self._send_text(exc.message)
        finally:
            with self._submit_cond:
                self._submitting = False
                self._submit_cond.notify_all()

    def _select_cli(self, provider: str, dedup_key: str) -> None:
        if self._is_dup(dedup_key):
            return
        try:
            snap = self._controller.dispatch(SelectProvider(self._cid_str, provider, dedup_key))
        except ControllerError as exc:
            self._send_text(exc.message)
            return
        with self._lock:
            self._snapshot = snap
            self._pending_menu = None
        self._send_text(
            f"Switched CLI to {snap.selected_provider} (session {snap.startup_session} kept; "
            "recalled text can reach this provider).",
            reply_markup=build_keyboard(snap),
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
            updated = self._controller.dispatch(SetActivity(self._cid_str, target, dedup_key))
        except ControllerError as exc:
            self._send_text(exc.message)
            return
        with self._lock:
            self._snapshot = updated
        self._send_text(
            f"Activity: {'On' if updated.activity_enabled else 'Off'}.",
            reply_markup=build_keyboard(updated),
        )

    def _active_provider(self, snap: ChatSnapshot):
        for prov in snap.providers:
            if prov.name == snap.selected_provider:
                return prov
        return None

    def _open_picker(
        self,
        kind: str,
        title: str,
        items: list[tuple[str, dict[str, Any]]],
        revision: int,
        *,
        footer: str | None = None,
    ) -> None:
        text, markup, actions, tok, _pages = build_picker(title, items, page=0, footer=footer)
        sent = self._send_text(text, reply_markup=markup)
        mid = sent.get("message_id") if isinstance(sent, dict) else None
        with self._lock:
            self._pending_menu = _PendingMenu(
                kind=kind,
                title=title,
                items=items,
                menu_nonce=tok,
                message_id=mid,
                revision=revision,
                actions=actions,
                footer=footer,
                page=0,
            )

    def _open_cli_picker(self) -> None:
        snap = self._fresh_snapshot()
        usable = [p for p in snap.providers if p.installed and p.available]
        unavail = [f"{p.name} ({reason_label(p.reason)})" for p in snap.providers if not (p.installed and p.available)]
        footer = ("Unavailable: " + ", ".join(unavail)) if unavail else None
        if not usable:
            self._send_text("No usable CLI available." + (f"\n{footer}" if footer else ""))
            return
        items = [
            (f"{p.name} ●" if p.name == snap.selected_provider else p.name, {"kind": "cli", "value": p.name})
            for p in usable
        ]
        self._open_picker("cli", "Choose CLI", items, snap.revision, footer=footer)

    def _handle_model(self, arg: str, dedup_key: str) -> None:
        snap = self._fresh_snapshot()
        prov = self._active_provider(snap)
        if prov is not None and prov.model_fixed:
            self._send_text(f"Model is fixed by the backend: {prov.model_fixed}.", reply_markup=build_keyboard(snap))
            return
        if "model" not in snap.effective_actions or prov is None:
            self._send_text("Model selection is disabled by the backend.", reply_markup=build_keyboard(snap))
            return
        if arg:
            if self._is_dup(dedup_key):
                return
            norm = arg.strip()
            value = None if norm.lower() in ("default", "clear", "none") else norm
            try:
                updated = self._controller.dispatch(SetModel(self._cid_str, value, dedup_key))
            except ControllerError as exc:
                self._send_text(exc.message)
                return
            with self._lock:
                self._snapshot = updated
            self._send_text(
                f"Model: {updated.tuning.model or 'Service default'}.",
                reply_markup=build_keyboard(updated),
            )
            return

        current = snap.tuning.model
        items: list[tuple[str, dict[str, Any]]] = [
            ("Service default ●" if current is None else "Service default", {"kind": "model", "value": None})
        ]
        choices = prov.model_allowed if prov.model_allowed is not None else prov.model_preferences
        for name in choices:
            label = f"{name} ●" if current == name else name
            items.append((label, {"kind": "model", "value": name}))
        footer = "Or send /model <name> to use any valid model." if prov.model_allowed is None else None
        self._open_picker("model", f"Choose model ({prov.name})", items, snap.revision, footer=footer)

    def _handle_effort(self, arg: str, dedup_key: str) -> None:
        snap = self._fresh_snapshot()
        prov = self._active_provider(snap)
        if "effort" not in snap.effective_actions or prov is None or not prov.efforts:
            self._send_text("Effort selection is not available for this CLI.", reply_markup=build_keyboard(snap))
            return
        if arg:
            if self._is_dup(dedup_key):
                return
            norm = arg.strip().lower()
            if norm in ("default", "service"):
                value: str | None = None
            elif norm in ("cli", "native"):
                value = ""
            else:
                value = norm
            try:
                updated = self._controller.dispatch(SetEffort(self._cid_str, value, dedup_key))
            except ControllerError as exc:
                self._send_text(exc.message)
                return
            with self._lock:
                self._snapshot = updated
            self._send_text(
                f"Effort: {effort_label(updated.tuning.effort)}.",
                reply_markup=build_keyboard(updated),
            )
            return

        current = snap.tuning.effort
        items: list[tuple[str, dict[str, Any]]] = [
            ("Service default ●" if current is None else "Service default", {"kind": "effort", "value": None})
        ]
        for eff in prov.efforts:
            lbl = "CLI default" if eff == "" else eff
            if current == eff:
                lbl += " ●"
            items.append((lbl, {"kind": "effort", "value": eff}))
        self._open_picker("effort", f"Choose effort ({prov.name})", items, snap.revision)

    def _handle_memory(self, arg: str, dedup_key: str) -> None:
        snap = self._fresh_snapshot()
        if "memory" not in snap.effective_actions:
            self._send_text("Memory depth control is not available.", reply_markup=build_keyboard(snap))
            return
        if arg:
            if self._is_dup(dedup_key):
                return
            norm = arg.strip().lower()
            if norm in ("default", "clear"):
                value: int | None = None
            elif norm == "off":
                value = 0
            elif norm.isdigit():
                value = int(norm)
            else:
                self._send_text("Usage: /memory [turns|off|default]")
                return
            try:
                updated = self._controller.dispatch(SetMemory(self._cid_str, value, dedup_key))
            except ControllerError as exc:
                self._send_text(exc.message)
                return
            with self._lock:
                self._snapshot = updated
            self._send_text(
                f"Memory: {memory_label(updated.tuning.history_turns)}.",
                reply_markup=build_keyboard(updated),
            )
            return

        current = snap.tuning.history_turns
        items = [
            (f"{lbl} ●" if current == val else lbl, {"kind": "memory", "value": val})
            for lbl, val in memory_choices(snap.history_limits)
        ]
        self._open_picker("memory", "Choose memory depth", items, snap.revision)

    def _handle_recall(self, arg: str, dedup_key: str) -> None:
        if self._is_dup(dedup_key):
            return
        snap = self._fresh_snapshot()
        if "memory" not in snap.effective_actions:
            self._send_text("Memory depth control is not available.", reply_markup=build_keyboard(snap))
            return
        norm = arg.strip().lower()
        if norm == "off":
            target: int | None = 0
        elif norm == "on":
            target = None
        elif norm == "":
            target = 0 if snap.tuning.history_turns != 0 else None
        else:
            self._send_text("Usage: /recall [on|off]")
            return
        try:
            updated = self._controller.dispatch(SetMemory(self._cid_str, target, dedup_key))
        except ControllerError as exc:
            self._send_text(exc.message)
            return
        with self._lock:
            self._snapshot = updated
        desc = "Off (0 — still saves)" if updated.tuning.history_turns == 0 else "On (service default)"
        self._send_text(f"Recall: {desc}.", reply_markup=build_keyboard(updated))

    def _open_history(self, *, before: str | None = None, edit_mid: int | None = None, page_num: int = 1) -> None:
        snap = self._fresh_snapshot()
        if "history" not in snap.effective_actions:
            self._send_text("History is not available.")
            return
        try:
            page = self._controller.dispatch(GetHistory(chat_id=self._cid_str, limit=5, before=before))
        except ControllerError as exc:
            self._send_text(exc.message)
            return
        text = format_history(snap.startup_session, page, page_num=page_num)
        tok = nonce()
        actions: dict[str, dict[str, Any]] = {}
        markup: dict[str, Any] | None = None
        if page.has_more and page.next_cursor:
            cb_older = f"{tok}:0"
            cb_close = f"{tok}:1"
            actions[cb_older] = {"kind": "history_older", "cursor": page.next_cursor, "page_num": page_num + 1}
            actions[cb_close] = {"kind": "close"}
            markup = {
                "inline_keyboard": [[
                    {"text": "‹ Older", "callback_data": cb_older},
                    {"text": "Close", "callback_data": cb_close},
                ]]
            }
        if edit_mid is not None:
            with suppress(TelegramError):
                self._api.edit_message_text(self._chat_id, edit_mid, text, reply_markup=markup or EMPTY_MARKUP, retry=True)
            mid: int | None = edit_mid
        else:
            sent = self._send_text(text, reply_markup=markup)
            mid = sent.get("message_id") if isinstance(sent, dict) else None
        with self._lock:
            if actions:
                self._pending_menu = _PendingMenu(
                    kind="history",
                    title="History",
                    items=[],
                    menu_nonce=tok,
                    message_id=mid,
                    revision=snap.revision,
                    actions=actions,
                    page=page_num,
                )
            else:
                self._pending_menu = None

    # ---- Inline callback handler (command worker) ----

    def _handle_callback(self, auth: AuthorizedUpdate) -> None:
        qid = auth.payload.get("id") or ""
        data = auth.payload.get("data")
        msg = auth.payload.get("message")
        mid = msg.get("message_id") if isinstance(msg, dict) else None
        if not isinstance(data, str):
            self._answer_cb_async(qid, "Expired.")
            return

        # 1. Single-use 🔍 Check status callback on post-admission uncertain runs.
        if data.startswith("check:"):
            with self._lock:
                entry = self._checks.pop(data, None)
            if entry is None or (entry[1] is not None and entry[1] != mid):
                self._answer_cb_async(qid, "Expired.")
                return
            turn_id, check_mid = entry
            self._answer_cb_async(qid, "Checking…")
            if check_mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_reply_markup(self._chat_id, check_mid, reply_markup=EMPTY_MARKUP)
            try:
                res = self._controller.dispatch(CheckRunStatus(self._cid_str, turn_id))
            except ControllerError as exc:
                self._send_text(exc.message)
                return
            self._send_text(self._format_status_check(res))
            if res.outcome == "completed":
                self._deliver_outbound_attachments(res.attachments, res.attachment_error)
            elif res.attachment_error:
                self._send_text(format_attachment_error(res.attachment_error))
            return

        # 2. Pending inline picker / history menu callback.
        with self._lock:
            menu = self._pending_menu
            cur_snap = self._snapshot
        if (
            menu is None
            or mid != menu.message_id
            or data not in menu.actions
            or (cur_snap is not None and cur_snap.revision != menu.revision)
        ):
            self._answer_cb_async(qid, "Expired.")
            return

        action = menu.actions[data]
        akind = action.get("kind")

        if akind == "page":
            new_page = int(action["page"])
            text, markup, actions, tok, _pages = build_picker(
                menu.title,
                menu.items,
                page=new_page,
                menu_nonce=menu.menu_nonce,
                footer=menu.footer,
            )
            with self._lock:
                if self._pending_menu is menu:
                    menu.page = new_page
                    menu.actions = actions
            if mid is not None:
                with suppress(TelegramError):
                    self._api.edit_message_text(self._chat_id, mid, text, reply_markup=markup, retry=True)
            self._answer_cb_async(qid)
            return

        if akind == "history_older":
            with self._lock:
                if self._pending_menu is menu:
                    self._pending_menu = None
            self._answer_cb_async(qid)
            self._open_history(
                before=action.get("cursor"),
                edit_mid=mid,
                page_num=int(action.get("page_num", 2)),
            )
            return

        # Consume menu atomically before mutating / closing.
        with self._lock:
            if self._pending_menu is not menu:
                self._answer_cb_async(qid, "Expired.")
                return
            self._pending_menu = None

        if mid is not None:
            with suppress(TelegramError):
                self._api.edit_message_reply_markup(self._chat_id, mid, reply_markup=EMPTY_MARKUP)

        if akind in ("cancel", "close"):
            self._answer_cb_async(qid, "Closed.")
            return

        dedup_key = str(auth.update_id)
        if self._is_dup(dedup_key):
            self._answer_cb_async(qid)
            return
        try:
            if akind == "cli":
                updated = self._controller.dispatch(SelectProvider(self._cid_str, str(action["value"]), dedup_key))
                reply = (
                    f"Switched CLI to {updated.selected_provider} (session {updated.startup_session} kept; "
                    "recalled text can reach this provider)."
                )
            elif akind == "model":
                updated = self._controller.dispatch(SetModel(self._cid_str, action["value"], dedup_key))
                reply = f"Model: {updated.tuning.model or 'Service default'}."
            elif akind == "effort":
                updated = self._controller.dispatch(SetEffort(self._cid_str, action["value"], dedup_key))
                reply = f"Effort: {effort_label(updated.tuning.effort)}."
            elif akind == "memory":
                updated = self._controller.dispatch(SetMemory(self._cid_str, action["value"], dedup_key))
                reply = f"Memory: {memory_label(updated.tuning.history_turns)}."
            else:
                self._answer_cb_async(qid, "Expired.")
                return
        except ControllerError as exc:
            self._answer_cb_async(qid, "Failed.")
            self._send_text(exc.message)
            return

        with self._lock:
            self._snapshot = updated
        self._answer_cb_async(qid, "Updated.")
        self._send_text(reply, reply_markup=build_keyboard(updated))

    # ---- Event worker (causal turn rendering) ----

    def _handle_event(self, event: Any) -> None:
        if isinstance(event, StateChanged):
            with self._lock:
                self._snapshot = event.snapshot
            return

        if not isinstance(event, TurnEvent):
            return

        with self._submit_cond:
            while self._submitting:
                self._submit_cond.wait(timeout=0.5)

        if isinstance(event, TurnStarted):
            snap = self._cached_snapshot()
            stop_data = f"stop:{nonce()}" if event.cancellable else None
            bubble = LiveBubble(
                self._api,
                self._chat_id,
                event.provider,
                stop_data,
                show_activity=snap.activity_enabled,
                edit_interval=self._edit_interval,
                typing_interval=self._typing_interval,
            )
            view = _TurnView(turn_id=event.turn_id, bubble=bubble, stop_data=stop_data)
            with self._lock:
                self._turns[event.turn_id] = view
                self._active_turn_id = event.turn_id
            try:
                with suppress(TelegramError):
                    bubble.start()
            finally:
                self._release_gate(event.turn_id)
            return

        if isinstance(event, TurnAccepted):
            with self._lock:
                view = self._turns.get(event.turn_id)
                prompt_mid = self._prompt_refs.pop(event.turn_id, None)
            if view is not None and prompt_mid is not None:
                view.bubble.react_received(prompt_mid)
            return

        if isinstance(event, TurnBusy):
            view, is_att = self._pop_turn_with_kind(event.turn_id)
            if view is not None:
                # Telegram had no active turn of its own; backend returned 409 busy from another client.
                if is_att:
                    snap = self._cached_snapshot()
                    limits = getattr(snap, "attachment_limits", None)
                    raw_ttl = getattr(limits, "ttl_seconds", None)
                    ttl = raw_ttl if type(raw_ttl) is int and raw_ttl > 0 else 900
                    busy_msg = f"{EXTERNAL_BUSY_TEXT} Resend your files once idle (uploads stay valid for {ttl} s)."
                else:
                    busy_msg = EXTERNAL_BUSY_TEXT
                with suppress(TelegramError):
                    view.bubble.finish(busy_msg, outcome="failed", has_output=False)
            else:
                # Telegram already has an active turn of its own; Stop or /cancel applies.
                self._send_text(ATTACHMENT_BUSY_TEXT if is_att else BUSY_TEXT)
            return

        if isinstance(event, TurnRejected):
            view = self._pop_turn(event.turn_id)
            text = event.message or f"Request rejected · {event.reason_code}"
            if view is not None:
                with suppress(TelegramError):
                    view.bubble.finish(text, outcome="failed", has_output=False)
            else:
                self._send_text(text)
            return

        if isinstance(event, TurnStopping):
            with self._lock:
                view = self._turns.get(event.turn_id)
            if view is not None:
                view.bubble.mark_stopping()
            return

        if isinstance(event, TurnProgress):
            with self._lock:
                view = self._turns.get(event.turn_id)
            if view is not None:
                # Tool names and states only (ignore event.outcome).
                view.bubble.on_progress(event.kind, call_id=event.call_id, name=event.name, state=event.state)
            return

        if isinstance(event, TurnTextDelta):
            with self._lock:
                view = self._turns.get(event.turn_id)
            if view is not None:
                view.bubble.on_text_delta(event.segment_id, event.delta)
            return

        if isinstance(event, TurnTextReplace):
            with self._lock:
                view = self._turns.get(event.turn_id)
            if view is not None:
                view.bubble.on_text_replace(event.segment_id, event.text)
            return

        if isinstance(event, TurnTerminal):
            with self._lock:
                voice_epoch = self._voice_epoch
                voice_active = self._voice is not None and bool(self._voice.enabled)
            view = self._pop_turn(event.turn_id)
            bubble = view.bubble if view is not None else None
            text, has_output = self._format_terminal(event, bubble)
            has_spoken_text = isinstance(event.final_text, str) and bool(event.final_text.strip())
            delivered = False
            if bubble is not None:
                with suppress(TelegramError):
                    bubble.finish(text, outcome=event.outcome, has_output=has_output)
                    delivered = True
            else:
                delivered = self._send_text(text) is not None
            if delivered and voice_active and event.outcome == "completed" and has_spoken_text:
                with self._lock:
                    if self._voice_epoch == voice_epoch:
                        self._voice.submit(text)
            if event.outcome == "completed":
                self._deliver_outbound_attachments(event.attachments, event.attachment_error)
            elif event.attachment_error:
                self._send_text(format_attachment_error(event.attachment_error))
            if event.can_check_status:
                cb = f"check:{nonce()}"
                markup = {"inline_keyboard": [[{"text": "🔍 Check status", "callback_data": cb}]]}
                sent = self._send_text("Check the backend status before repeating the request.", reply_markup=markup)
                cmid = sent.get("message_id") if isinstance(sent, dict) else None
                with self._lock:
                    self._checks[cb] = (event.turn_id, cmid)

    def _deliver_outbound_attachments(
        self,
        attachments: tuple[AttachmentRef, ...],
        attachment_error: str | None,
    ) -> None:
        if not attachments and not attachment_error:
            return
        snap = self._cached_snapshot()
        limits = getattr(snap, "attachment_limits", None)
        raw_bytes = getattr(limits, "max_bytes", None)
        raw_count = getattr(limits, "max_per_run", None)
        cap_bytes = raw_bytes if type(raw_bytes) is int and raw_bytes > 0 else ATTACHMENT_MAX_BYTES
        cap_count = raw_count if type(raw_count) is int and raw_count > 0 else ATTACHMENT_MAX_PER_RUN
        out_files = [ref for ref in attachments if ref.direction == "out"][:cap_count]
        for ref in out_files:
            if self._stop.is_set():
                return
            safe_name = sanitize_attachment_filename(ref.filename)
            try:
                with self._controller.download_attachment(ref.attachment_id, max_bytes=cap_bytes) as (meta, stream):
                    data = b"".join(stream)
                if not data:
                    raise ValueError("empty")
                final_name = sanitize_attachment_filename(ref.filename or meta.filename)
                final_mime = meta.mime_type or ref.mime_type or "application/octet-stream"
                self._api.send_document(self._chat_id, final_name, data, mime_type=final_mime)
            except (ControllerError, TelegramError, ValueError):
                self._send_text(f"Could not deliver returned file: {safe_name}.")
        if attachment_error:
            self._send_text(format_attachment_error(attachment_error))

    def _pop_turn_with_kind(self, turn_id: str) -> tuple[_TurnView | None, bool]:
        self._release_gate(turn_id)
        with self._lock:
            self._prompt_refs.pop(turn_id, None)
            is_att = turn_id in self._attachment_turns
            self._attachment_turns.discard(turn_id)
            view = self._turns.pop(turn_id, None)
            if self._active_turn_id == turn_id:
                self._active_turn_id = None
            return view, is_att

    def _pop_turn(self, turn_id: str) -> _TurnView | None:
        view, _is_att = self._pop_turn_with_kind(turn_id)
        return view

    @staticmethod
    def _format_terminal(event: TurnTerminal, bubble: LiveBubble | None) -> tuple[str, bool]:
        if event.outcome == "completed":
            if isinstance(event.final_text, str) and event.final_text.strip():
                return event.final_text, True
            out_count = sum(1 for ref in event.attachments if ref.direction == "out")
            if out_count:
                return f"Returned {out_count} {'file' if out_count == 1 else 'files'}.", True
            return "Completed without text.", False
        if event.outcome == "cancelled":
            return (bubble.cancelled_text() if bubble is not None else "⏹ Stopped."), False
        if event.outcome == "failed":
            if event.storage_failed:
                if isinstance(event.final_text, str) and event.final_text.strip():
                    return "Could not save this exchange.\n\n" + event.final_text, True
                detail = event.error_message.strip() if event.error_message and event.error_message.strip() else ""
                if detail and detail != "Could not save this exchange.":
                    return f"Run failed · storage_failed: {detail}\n\nCould not save this exchange.", False
                return "Run failed · storage_failed\n\nCould not save this exchange.", False
            code = event.error_code or "run_failed"
            if event.error_message and event.error_message.strip():
                if code in ("unauthorized", "forbidden"):
                    return event.error_message.strip(), False
                return f"Run failed · {code}: {event.error_message.strip()}", False
            return f"Run failed · {code}", False
        return UNCERTAIN_TEXT, False

    @staticmethod
    def _format_status_check(res: StatusCheckResult) -> str:
        if res.outcome == "running":
            return "Run is still in progress."
        if res.outcome == "completed":
            if isinstance(res.final_text, str) and res.final_text.strip():
                return res.final_text
            out_count = sum(1 for ref in res.attachments if ref.direction == "out")
            if out_count:
                return f"Returned {out_count} {'file' if out_count == 1 else 'files'}."
            return "Completed without text."
        if res.outcome == "cancelled":
            return "⏹ Stopped."
        if res.outcome == "failed":
            if res.storage_failed:
                if isinstance(res.final_text, str) and res.final_text.strip():
                    return "Could not save this exchange.\n\n" + res.final_text
                detail = res.error_message.strip() if res.error_message and res.error_message.strip() else ""
                if detail and detail != "Could not save this exchange.":
                    return f"Run failed · storage_failed: {detail}\n\nCould not save this exchange."
                return "Run failed · storage_failed\n\nCould not save this exchange."
            code = res.error_code or "run_failed"
            if res.error_message and res.error_message.strip():
                return f"Run failed · {code}: {res.error_message.strip()}"
            return f"Run failed · {code}"
        return UNCERTAIN_TEXT

    # ---- Lifecycle ----

    def run_polling(self, *, poll_timeout: int = 25) -> None:
        """Register capability-filtered commands synchronously, then long-poll until stopped."""
        snap = self._fresh_snapshot()
        commands = build_commands(snap)
        if self._voice is not None:
            commands.append({"command": "voice", "description": "Voice replies · /voice on, full, or off"})
        self._api.set_my_commands(commands)
        recovery = getattr(self._controller, "recovery", None)
        if recovery is not None:
            if getattr(recovery, "run_id", None):
                cb = f"check:{nonce()}"
                markup = {"inline_keyboard": [[{"text": "🔍 Check status", "callback_data": cb}]]}
                sent = self._send_text(
                    "A previous run was interrupted before finishing. Check the backend status before repeating the request.",
                    reply_markup=markup,
                )
                cmid = sent.get("message_id") if isinstance(sent, dict) else None
                with self._lock:
                    self._checks[cb] = (recovery.turn_id, cmid)
            else:
                self._send_text(
                    "A previous run had an unknown outcome before restart. Check /history or workspace before repeating the request."
                )
        if self._stop.is_set():
            return
        poll(self._api, self.handle_update, self._stop, commands=None, poll_timeout=poll_timeout)

    def wait_idle(self, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                return False
            with self._lock:
                active = self._active_turn_id
                pending_albums = bool(self._albums)
            if (
                active is None
                and not pending_albums
                and self._cmd_worker.wait_drained(timeout=min(0.05, rem))
                and self._events_queue.empty()
                and self._event_worker.wait_drained(timeout=min(0.05, rem))
            ):
                with self._lock:
                    if self._active_turn_id is None and not self._albums:
                        return True
            time.sleep(0.01)

    def stop(self, *, timeout_s: float = 3.0) -> None:
        self._stop.set()
        self._api.abort_poll()
        with self._lock:
            album_timers = [buf.timer for buf in self._albums.values() if buf.timer is not None]
            self._albums.clear()
        for timer in album_timers:
            timer.cancel()
        if self._voice is not None:
            self._voice.close()
        if self._start_gate is not None:
            self._start_gate.close()
        with suppress(Exception):
            self._controller.dispatch(Shutdown(timeout_s=timeout_s))
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        with self._lock:
            turns = list(self._turns.values())
            aux = list(self._aux_threads)
        for view in turns:
            view.bubble.close()
        self._cmd_worker.stop()
        self._cmd_worker.join(timeout=max(0.0, deadline - time.monotonic()))
        self._events_queue.put(_STOP_SENTINEL)
        self._event_pump.join(timeout=max(0.0, deadline - time.monotonic()))
        self._event_worker.stop()
        self._event_worker.join(timeout=max(0.0, deadline - time.monotonic()))
        for t in aux:
            if t is not threading.current_thread():
                t.join(timeout=max(0.0, deadline - time.monotonic()))
