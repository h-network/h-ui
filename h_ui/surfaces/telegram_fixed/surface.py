"""Narrow fixed-session, single-chat Telegram surface reusing h-ui primitives.

Scope (ticket 64e57e90):
- One fixed positive private chat ID (fail-closed `AccessGate`).
- One fixed h-agent conversation (no CLI/target/session/settings switching, no persistent keyboard).
- Only: prompt -> streaming text + rolling 12-step Activity -> inline Stop / `/cancel` -> final result.
- Reuses `TelegramApi`, `AccessGate`, `LiveBubble`, `nonce`, and `parse_command`.
"""
from __future__ import annotations

from collections import deque
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
import secrets
import sys
import threading
import time
from typing import Any

from h_ui.surfaces.telegram.access import AccessGate, AuthorizedUpdate
from h_ui.surfaces.telegram.api import TelegramApi, TelegramError, chunks, poll
from h_ui.surfaces.telegram.bubble import LiveBubble
from h_ui.surfaces.telegram.keyboard import nonce, parse_command

from .adapter import CancelSignal, FixedAgentClient, FixedBackendError, FixedCapabilities, TerminalOutcome
from .state import FixedStateStore, MAX_RECENT_UPDATES

BUSY_TEXT = "Still working. Use Stop or /cancel before starting another run."
START_FAILED_TEXT = "Service could not start the run. Please try again."
UNCERTAIN_TEXT = "Run outcome unknown. Check history or workspace before repeating the request."
UNSUPPORTED_CMD_TEXT = "This fixed session supports prompts and /start, /status, /activity, /cancel, /help only."
FIXED_COMMANDS: list[dict[str, str]] = [
    {"command": "start", "description": "Show fixed session info and commands"},
    {"command": "status", "description": "Show fixed session and run status"},
    {"command": "activity", "description": "Toggle tool activity timeline (on|off)"},
    {"command": "cancel", "description": "Stop the active run"},
    {"command": "help", "description": "Show available commands"},
]
_MAX_RECENT_UPDATES = MAX_RECENT_UPDATES


@dataclass
class _ActiveTurn:
    stop_data: str
    prompt_mid: int | None
    bubble: LiveBubble
    cancel_signal: CancelSignal = field(default_factory=CancelSignal)
    run_id: str | None = None
    cancel_requested: bool = False
    done: threading.Event = field(default_factory=threading.Event)


class FixedTelegramSurface:
    """Single-chat, single-conversation Telegram surface over `FixedAgentClient`."""

    def __init__(
        self,
        api: TelegramApi,
        client: FixedAgentClient,
        capabilities: FixedCapabilities,
        allowed_chat_id: int,
        stop_event: threading.Event | None = None,
        *,
        edit_interval: float = 1.0,
        typing_interval: float = 4.5,
        state_path: Path | None = None,
    ) -> None:
        if type(allowed_chat_id) is not int or allowed_chat_id <= 0:
            raise ValueError("allowed_chat_id must be a single positive integer.")
        self._api = api
        self._client = client
        self._caps = capabilities
        self._chat_id = allowed_chat_id
        self._access = AccessGate(frozenset({allowed_chat_id}))
        self._stop = stop_event if stop_event is not None else threading.Event()
        self._edit_interval = edit_interval
        self._typing_interval = typing_interval
        self._state = FixedStateStore(state_path) if state_path is not None else None

        self._lock = threading.RLock()
        self._active: _ActiveTurn | None = None
        if self._state is not None:
            loaded_recent, loaded_activity = self._state.load()
            self._recent_order: deque[int] = loaded_recent
            self._recent_set: set[int] = set(loaded_recent)
            self._activity: bool = loaded_activity
        else:
            self._recent_order = deque()
            self._recent_set = set()
            self._activity = True
        self._workers: set[threading.Thread] = set()

    @property
    def label(self) -> str:
        return self._caps.provider

    @property
    def activity_enabled(self) -> bool:
        with self._lock:
            return self._activity

    def _persist_state_locked(self) -> None:
        if self._state is not None:
            self._state.save(self._recent_order, self._activity)

    def _format_help(self) -> str:
        return (
            f"Fixed session · {self._caps.provider} ({self._caps.session})\n\n"
            "Send any message to continue this conversation.\n\n"
            "Commands:\n"
            "/status — show session, run, and activity state\n"
            "/activity [on|off] — show or hide tool activity\n"
            "/cancel — stop the active run\n"
            "/help — show this message"
        )

    def _format_status(self) -> str:
        with self._lock:
            run_state = "Working" if self._active is not None else "Idle"
            act_state = "On" if self._activity else "Off"
        return (
            f"Provider: {self._caps.provider}\n"
            f"Session: {self._caps.session}\n"
            f"Run: {run_state}\n"
            f"Activity: {act_state}"
        )

    def _spawn(self, target, *args) -> None:
        def _run() -> None:
            try:
                target(*args)
            except Exception:
                print("telegram_fixed: worker error.", file=sys.stderr)
            finally:
                with self._lock:
                    self._workers.discard(threading.current_thread())

        thread = threading.Thread(target=_run, daemon=True)
        with self._lock:
            self._workers.add(thread)
        thread.start()

    def _send_text(self, text: str) -> None:
        for part in chunks(text):
            with suppress(TelegramError):
                self._api.send_message(self._chat_id, part, retry=True)

    def _answer_cb_async(self, query_id: str, text: str = "") -> None:
        if not query_id:
            return

        def _work() -> None:
            with suppress(TelegramError):
                self._api.answer_callback_query(query_id, text=text)

        self._spawn(_work)

    def _claim_update(self, update_id: int, *, persist: bool = False) -> bool:
        with self._lock:
            if update_id in self._recent_set:
                return False
            self._recent_set.add(update_id)
            self._recent_order.append(update_id)
            while len(self._recent_order) > _MAX_RECENT_UPDATES:
                evicted = self._recent_order.popleft()
                self._recent_set.discard(evicted)
            if persist:
                self._persist_state_locked()
            return True

    def _request_cancel(self, turn: _ActiveTurn) -> None:
        turn.cancel_signal.stop()
        turn.bubble.mark_stopping()
        with self._lock:
            run_id = turn.run_id
            already = turn.cancel_requested
            if run_id is not None and not already:
                turn.cancel_requested = True
            else:
                run_id = None
        if run_id is not None:
            self._spawn(self._send_cancel, run_id)

    def _send_cancel(self, run_id: str) -> None:
        with suppress(FixedBackendError):
            self._client.cancel(run_id)

    def handle_update(self, update: dict[str, Any]) -> None:
        """Polling-thread entrypoint: fail-closed access check, immediate Stop, turn dispatch."""
        auth = self._access.authorize(update)
        if auth is None:
            return
        if auth.kind == "edited_message":
            return
        if auth.kind == "callback_query":
            self._handle_callback(auth)
            return
        if auth.kind == "message":
            self._handle_message(auth)

    def _handle_callback(self, auth: AuthorizedUpdate) -> None:
        qid = auth.payload.get("id") or ""
        data = auth.payload.get("data")
        msg = auth.payload.get("message")
        mid = msg.get("message_id") if isinstance(msg, dict) else None
        with self._lock:
            turn = self._active
        if (
            turn is not None
            and isinstance(data, str)
            and secrets.compare_digest(data, turn.stop_data)
            and turn.bubble.owns_message(mid)
        ):
            self._request_cancel(turn)
            self._answer_cb_async(qid, "Stopping…")
            return
        self._answer_cb_async(qid, "Expired.")

    def _handle_message(self, auth: AuthorizedUpdate) -> None:
        text = auth.payload.get("text")
        if not isinstance(text, str) or not text.strip():
            self._spawn(self._send_text, "Send a text message.")
            return

        cmd, arg = parse_command(text)
        if cmd == "cancel":
            with self._lock:
                turn = self._active
            if turn is not None:
                self._request_cancel(turn)
            else:
                self._spawn(self._send_text, "No active run.")
            return

        if cmd in ("start", "help"):
            if not self._claim_update(auth.update_id):
                return
            self._spawn(self._send_text, self._format_help())
            return

        if cmd == "status":
            if not self._claim_update(auth.update_id):
                return
            self._spawn(self._send_text, self._format_status())
            return

        if cmd == "activity":
            norm = arg.strip().lower()
            if norm not in ("", "on", "off"):
                if not self._claim_update(auth.update_id):
                    return
                self._spawn(self._send_text, "Usage: /activity [on|off]")
                return
            with self._lock:
                if not self._claim_update(auth.update_id):
                    return
                if norm == "on":
                    self._activity = True
                elif norm == "off":
                    self._activity = False
                else:
                    self._activity = not self._activity
                state_label = "On" if self._activity else "Off"
                self._persist_state_locked()
            self._spawn(self._send_text, f"Activity: {state_label}.")
            return

        if cmd is not None:
            if not self._claim_update(auth.update_id):
                return
            self._spawn(self._send_text, UNSUPPORTED_CMD_TEXT)
            return

        if not self._claim_update(auth.update_id, persist=True):
            return

        mid = auth.payload.get("message_id")
        prompt_mid = mid if type(mid) is int and mid > 0 else None

        with self._lock:
            if self._active is not None:
                self._spawn(self._send_text, BUSY_TEXT)
                return
            stop_data = f"stop:{nonce()}"
            bubble = LiveBubble(
                self._api,
                self._chat_id,
                self.label,
                stop_data,
                show_activity=self._activity,
                edit_interval=self._edit_interval,
                typing_interval=self._typing_interval,
            )
            turn = _ActiveTurn(stop_data=stop_data, prompt_mid=prompt_mid, bubble=bubble)
            self._active = turn

        self._spawn(self._run_turn, turn, text)

    def _run_turn(self, turn: _ActiveTurn, prompt: str) -> None:
        bubble = turn.bubble
        try:
            with suppress(TelegramError):
                bubble.start()

            if turn.cancel_signal.stopped.is_set() or self._stop.is_set():
                with suppress(TelegramError):
                    bubble.finish("⏹ Stopped.", outcome="cancelled", has_output=False)
                return

            submitted = self._client.submit(prompt, turn.cancel_signal)
            if submitted.kind != "accepted" or not submitted.run_id:
                final_text, outcome = self._format_submit_failure(submitted.kind, submitted.error_code)
                with suppress(TelegramError):
                    bubble.finish(final_text, outcome=outcome, has_output=False)
                return

            run_id = submitted.run_id
            should_cancel_now = False
            with self._lock:
                turn.run_id = run_id
                if turn.cancel_signal.stopped.is_set() and not turn.cancel_requested:
                    turn.cancel_requested = True
                    should_cancel_now = True

            # Best-effort 👀 receipt strictly after backend admission (never resubmits on failure).
            if turn.prompt_mid is not None:
                bubble.react_received(turn.prompt_mid)

            if should_cancel_now:
                self._spawn(self._send_cancel, run_id)

            terminal: TerminalOutcome | None = None
            for item in self._client.stream_events(run_id, self._stop):
                if item.kind == "input":
                    bubble.on_progress("input")
                elif item.kind == "delta":
                    bubble.on_text_delta(item.segment_id, item.text)
                elif item.kind == "replace":
                    bubble.on_text_replace(item.segment_id, item.text)
                elif item.kind == "tool_started":
                    bubble.on_progress("tool", call_id=item.call_id, name=item.tool, state="started")
                elif item.kind == "tool_completed":
                    bubble.on_progress("tool", call_id=item.call_id, name=item.tool, state="completed")
                elif item.kind == "terminal":
                    terminal = item.terminal
                    break

            if terminal is None:
                if self._stop.is_set():
                    terminal = TerminalOutcome("cancelled")
                else:
                    terminal = TerminalOutcome("uncertain")

            final_text, has_output = self._format_terminal(terminal, bubble)
            with suppress(TelegramError):
                bubble.finish(final_text, outcome=terminal.status, has_output=has_output)
        finally:
            bubble.close()
            with self._lock:
                if self._active is turn:
                    self._active = None
            turn.done.set()

    @staticmethod
    def _format_submit_failure(kind: str, error_code: str | None) -> tuple[str, str]:
        if kind == "cancelled":
            return "⏹ Stopped.", "cancelled"
        if kind == "busy":
            return BUSY_TEXT, "failed"
        if kind == "start_failed":
            return START_FAILED_TEXT, "failed"
        if kind == "rejected":
            return f"Request rejected · {error_code or 'rejected'}", "failed"
        return UNCERTAIN_TEXT, "uncertain"

    @staticmethod
    def _format_terminal(outcome: TerminalOutcome, bubble: LiveBubble) -> tuple[str, bool]:
        if outcome.status == "completed":
            if isinstance(outcome.response, str) and outcome.response.strip():
                return outcome.response, True
            return "Completed without text.", False
        if outcome.status == "cancelled":
            return bubble.cancelled_text(), False
        if outcome.status == "failed":
            if outcome.storage_failed:
                if isinstance(outcome.response, str) and outcome.response.strip():
                    return "Could not save this exchange.\n\n" + outcome.response, True
                detail = (
                    outcome.error_message.strip()
                    if outcome.error_message and outcome.error_message.strip()
                    else ""
                )
                if detail and detail != "Could not save this exchange.":
                    return f"Run failed · storage_failed: {detail}\n\nCould not save this exchange.", False
                return "Run failed · storage_failed\n\nCould not save this exchange.", False
            code = outcome.error_code or "run_failed"
            if outcome.error_message and outcome.error_message.strip():
                return f"Run failed · {code}: {outcome.error_message.strip()}", False
            return f"Run failed · {code}", False
        return UNCERTAIN_TEXT, False

    def run_polling(self, *, poll_timeout: int = 25) -> None:
        """Fail-fast Telegram startup registration, then long-poll until stopped."""
        # Register minimal /cancel command synchronously so any startup TelegramError
        # (invalid token, 401/404/409, unreachable Telegram API) fails immediately.
        self._api.set_my_commands(FIXED_COMMANDS)
        if self._stop.is_set():
            return
        poll(
            self._api,
            self.handle_update,
            self._stop,
            commands=None,
            poll_timeout=poll_timeout,
        )

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Wait until any active turn finishes cleaning up."""
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            with self._lock:
                active = self._active
            if active is None:
                return True
            rem = deadline - time.monotonic()
            if rem <= 0:
                return False
            active.done.wait(timeout=rem)

    def stop(self, *, timeout_s: float = 2.0) -> None:
        """Interrupt held polls/streams, cancel any active turn, and exit promptly."""
        self._stop.set()
        self._api.abort_poll()
        with self._lock:
            active = self._active
            workers = list(self._workers)
        if active is not None:
            self._request_cancel(active)
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        if active is not None:
            active.done.wait(timeout=max(0.0, deadline - time.monotonic()))
            active.bubble.close()
        for worker in workers:
            if worker is threading.current_thread():
                continue
            worker.join(timeout=max(0.0, deadline - time.monotonic()))
