"""Live-updating Telegram reply bubble, 👀 receipt, and rolling 12-step Activity.

Invariants (CONTRACT.md §§4-5, CONTRACT-surface.md §5):
- No-tool runs and runs with Activity muted stay in a single plain-text bubble.
- Tool runs with Activity enabled maintain an HTML-escaped rolling 12-step
  Activity timeline in M1 (tool names and states only — never commands/args/output)
  and stream/deliver the plain-text answer separately in M2 below it.
- Parallel tools match strictly by non-empty `call_id`.
- Switching `segment_id` (after tools or on a reconciled AG-UI `messageId`)
  replaces the draft buffer cleanly instead of concatenating.
- `mark_stopping()` is non-blocking on the polling thread and clears `Stop` off-thread.
- Live edits use `retry=False` with ticker backoff on 429; final delivery uses
  `retry=True` and never duplicates on ambiguous network errors.
"""
from __future__ import annotations

from collections import deque
from contextlib import suppress
import html
import threading
import time
from typing import Any, Callable

from .api import TELEGRAM_MAX_UTF16, TelegramApi, TelegramError, chunks, fit_head, fit_tail, utf16_len

MAX_UNITS = TELEGRAM_MAX_UTF16
MAX_TOOL_LINES = 12
EMPTY_MARKUP: dict[str, Any] = {"inline_keyboard": []}
_HEAD_KEEP = MAX_UNITS + 256
_TAIL_KEEP = MAX_UNITS + 64
_OUTCOME_LABELS = {
    "completed": "completed",
    "cancelled": "stopped",
    "failed": "failed",
    "uncertain": "ended",
}


def _clean_tool(name: Any) -> str:
    if not isinstance(name, str):
        return "tool"
    cleaned = " ".join("".join(ch if ch.isprintable() else " " for ch in name).split())
    if not cleaned:
        return "tool"
    if len(cleaned) > 48:
        return cleaned[:47] + "…"
    return cleaned


class _BoundedText:
    """O(1)-append bounded head/tail buffer for live previews and cancelled partials."""

    def __init__(self) -> None:
        self._head: list[str] = []
        self._head_len = 0
        self._head_capped = False
        self._tail: deque[str] = deque()
        self._tail_len = 0
        self._tail_dropped = False
        self.has_text = False

    def append(self, text: str) -> None:
        if not self.has_text and text.strip():
            self.has_text = True
        if not self._head_capped:
            if not self.has_text and self._head_len > 64:
                self._head.clear()
                self._head_len = 0
            self._head.append(text)
            self._head_len += len(text)
            if self._head_len > _HEAD_KEEP and self.has_text:
                joined = "".join(self._head).lstrip("\n")
                if len(joined) > _HEAD_KEEP:
                    self._head = [joined[:_HEAD_KEEP]]
                    self._head_len = _HEAD_KEEP
                    self._head_capped = True
                else:
                    self._head = [joined]
                    self._head_len = len(joined)
        self._tail.append(text)
        self._tail_len += len(text)
        while len(self._tail) > 1 and self._tail_len - len(self._tail[0]) >= _TAIL_KEEP:
            self._tail_len -= len(self._tail.popleft())
            self._tail_dropped = True
        if len(self._tail) == 1 and self._tail_len > _TAIL_KEEP * 2:
            trimmed = self._tail[0][-_TAIL_KEEP:]
            self._tail[0] = trimmed
            self._tail_len = len(trimmed)
            self._tail_dropped = True

    def set_text(self, text: str) -> None:
        self.has_text = bool(text.strip())
        self._head_capped = False
        if len(text) > _HEAD_KEEP and self.has_text:
            stripped = text.lstrip("\n")
            if len(stripped) > _HEAD_KEEP:
                self._head = [stripped[:_HEAD_KEEP]]
                self._head_len = _HEAD_KEEP
                self._head_capped = True
            else:
                self._head = [stripped]
                self._head_len = len(stripped)
        else:
            self._head = [text]
            self._head_len = len(text)
        self._tail_dropped = len(text) > _TAIL_KEEP
        tail = text[-_TAIL_KEEP:] if self._tail_dropped else text
        self._tail = deque([tail])
        self._tail_len = len(tail)

    def preview(self, budget: int) -> str:
        if not self.has_text:
            return ""
        if not self._tail_dropped:
            full = "".join(self._tail).lstrip("\n")
            if utf16_len(full) <= budget:
                return full
            return "…" + fit_tail(full, max(1, budget - 1))
        tail = "".join(self._tail)
        return "…" + fit_tail(tail, max(1, budget - 1))

    def partial(self, budget: int) -> tuple[str, bool]:
        """Return `(text, truncated)` bounded to `budget` UTF-16 units for cancelled output."""
        if not self.has_text:
            return "", False
        head = "".join(self._head).strip()
        if not self._head_capped and utf16_len(head) <= budget:
            return head, False
        return fit_head(head, max(1, budget - 1)).rstrip(), True


class LiveBubble:
    """Tracks one turn's 👀 receipt, rolling 12-step Activity (M1), and plain answer (M2)."""

    def __init__(
        self,
        api: Any,
        chat_id: int,
        label: str,
        stop_data: str | None = None,
        *,
        show_activity: bool = True,
        edit_interval: float = 1.0,
        typing_interval: float = 4.5,
        max_tool_lines: int = MAX_TOOL_LINES,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.api = api
        self.chat_id = int(chat_id)
        self.label = label
        self.buttons: dict[str, Any] = (
            {"inline_keyboard": [[{"text": "⏹ Stop", "callback_data": stop_data}]]}
            if stop_data
            else EMPTY_MARKUP
        )
        self._cancellable = bool(stop_data)
        self.show_activity = bool(show_activity)
        self.edit_interval = max(0.0, float(edit_interval))
        self.typing_interval = max(0.0, float(typing_interval))
        self.max_tool_lines = max(1, int(max_tool_lines))
        self._monotonic = monotonic

        self._cond = threading.Condition()
        self._io_lock = threading.Lock()
        self.message_id: int | None = None
        self.answer_message_id: int | None = None
        self._stop_message_id: int | None = None
        self._markup_clear_attempted = False
        self._last_m1_text = ""
        self._last_m1_html = False
        self._last_m2_text = ""
        self._m1_edit_broken = False
        self._m2_edit_broken = False
        self._dirty = False
        self._flushing = False
        self._stopping = False
        self._closed = False
        self._next_edit_at = 0.0
        self._next_typing_at = 0.0
        self._ticker: threading.Thread | None = None

        self._steps: list[dict[str, Any]] = []
        self._step_by_id: dict[str, int] = {}
        self._current: _BoundedText | None = None
        self._prev: _BoundedText | None = None
        self._current_segment_id: str | None = None
        self._segment_closed = True

    def owns_message(self, message_id: int | None) -> bool:
        if message_id is None:
            return False
        with self._cond:
            return message_id in (self.message_id, self.answer_message_id)

    def _call(self, method: str, body: dict[str, Any], *, retry: bool = True) -> Any:
        if not retry and isinstance(self.api, TelegramApi):
            return self.api.request(method, body, retry=False)
        if isinstance(self.api, TelegramApi):
            return self.api.request(method, body, retry=retry)
        return self.api(method, body)

    def _send(self, text: str, markup: dict[str, Any] | None = None, *, retry: bool = True) -> dict[str, Any]:
        body: dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text,
            "link_preview_options": {"is_disabled": True},
        }
        if markup is not None and markup != EMPTY_MARKUP:
            body["reply_markup"] = markup
        return self._call("sendMessage", body, retry=retry)

    def _edit(
        self,
        message_id: int,
        text: str,
        markup: dict[str, Any] | None = None,
        *,
        parse_mode: str | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "chat_id": self.chat_id,
            "message_id": message_id,
            "text": text,
            "link_preview_options": {"is_disabled": True},
            "reply_markup": EMPTY_MARKUP if markup is None else markup,
        }
        if parse_mode is not None:
            body["parse_mode"] = parse_mode
        return self._call("editMessageText", body, retry=retry)

    def react_received(self, prompt_message_id: int | None) -> bool:
        """Best-effort 👀 receipt on the accepted user prompt (off the polling thread)."""
        if type(prompt_message_id) is not int or prompt_message_id <= 0:
            return False
        try:
            self._call(
                "setMessageReaction",
                {
                    "chat_id": self.chat_id,
                    "message_id": prompt_message_id,
                    "reaction": [{"type": "emoji", "emoji": "👀"}],
                },
                retry=False,
            )
            return True
        except TelegramError:
            return False

    def _typing(self) -> None:
        try:
            self._call("sendChatAction", {"chat_id": self.chat_id, "action": "typing"}, retry=False)
        except TelegramError as exc:
            if exc.code == 429:
                with self._cond:
                    delay = max(self.typing_interval, exc.retry_after or 5)
                    self._next_typing_at = max(self._next_typing_at, self._monotonic() + delay)

    def _clear_markup_locked(self) -> None:
        """Clear the inline Stop button once while holding `_io_lock` (off polling thread)."""
        with self._cond:
            mid = self._stop_message_id
            if mid is None or self._markup_clear_attempted or self._closed:
                return
            self._markup_clear_attempted = True
            self._stop_message_id = None
        try:
            self._call(
                "editMessageReplyMarkup",
                {
                    "chat_id": self.chat_id,
                    "message_id": mid,
                    "reply_markup": EMPTY_MARKUP,
                },
                retry=False,
            )
        except TelegramError:
            with self._cond:
                if not self._closed:
                    self._stop_message_id = mid

    def start(self) -> int | None:
        """Send the initial thinking bubble (with Stop if cancellable) and start ticker."""
        self._typing()
        initial = f"⏳ {self.label} · thinking…"
        markup = self.buttons if self._cancellable else None
        sent = self._send(initial, markup, retry=True)
        now = self._monotonic()
        with self._cond:
            self.message_id = sent.get("message_id")
            self._last_m1_text = initial
            self._last_m1_html = False
            self._stop_message_id = self.message_id if self._cancellable else None
            self._next_edit_at = now
            self._next_typing_at = now + self.typing_interval if self.typing_interval > 0 else float("inf")
            stopping = self._stopping
            if not stopping and not self._closed:
                self._ticker = threading.Thread(target=self._ticker_loop, daemon=True)
                self._ticker.start()
        if stopping:
            with self._io_lock:
                self._clear_markup_locked()
        return self.message_id

    def _active_buffer(self) -> _BoundedText | None:
        if self._current is not None and self._current.has_text:
            return self._current
        if self._prev is not None and self._prev.has_text:
            return self._prev
        return None

    def _render_activity_locked(
        self,
        *,
        final_outcome: str | None = None,
        has_output: bool = False,
    ) -> str:
        """Render rolling 12-step HTML Activity (tool names and states only)."""
        label = html.escape(self.label)
        items: list[tuple[str, str]] = [("✓", "💬 <i>input received</i>")]
        has_active_tool = False
        for step in self._steps:
            state = step["state"]
            if state == "completed":
                glyph = "✓"
            elif state == "interrupted":
                glyph = "⏹"
            elif final_outcome == "completed":
                glyph = "✓"
            elif final_outcome == "cancelled":
                glyph = "⏹"
            elif final_outcome in ("failed", "uncertain"):
                glyph = "✗"
            else:
                glyph = "⏳"
                has_active_tool = True
            items.append((glyph, f"<code>{html.escape(step['name'])}</code>"))

        if final_outcome is not None:
            if has_output:
                items.append(("✓", "✍️ <i>output produced</i>"))
        elif self._active_buffer() is not None and not has_active_tool:
            items.append(("⏳", "✍️ <i>writing reply…</i>"))

        total = len(items)
        step_word = "1 step" if total == 1 else f"{total} steps"
        if final_outcome is None:
            header = f"🛠 <b>Activity</b> (<code>{label}</code>)"
        else:
            status_word = _OUTCOME_LABELS.get(final_outcome, "completed")
            header = f"🛠 <b>Activity</b> (<code>{label}</code>) · {status_word} ({step_word})"

        keep = min(total, self.max_tool_lines)
        while keep >= 1:
            omitted = total - keep
            lines = [header]
            if omitted > 0:
                lines.append(f"<i>… {omitted} earlier steps omitted …</i>")
            for idx, (glyph, desc) in enumerate(items[omitted:], start=omitted + 1):
                lines.append(f"{idx}. {glyph} {desc}")
            text = "\n".join(lines)
            if utf16_len(text) <= MAX_UNITS:
                return text
            keep -= 1
        return header

    def _record_tool_started(self, call_id: str | None, name: str | None) -> bool:
        cleaned = _clean_tool(name)
        has_id = isinstance(call_id, str) and bool(call_id)
        if has_id:
            existing = self._step_by_id.get(call_id)
            if existing is not None:
                if self._steps[existing]["name"] == "tool" and cleaned != "tool":
                    self._steps[existing]["name"] = cleaned
                    return True
                return False
            self._step_by_id[call_id] = len(self._steps)
        self._steps.append({"call_id": call_id if has_id else None, "name": cleaned, "state": "started"})
        self._segment_closed = True
        return True

    def _record_tool_finished(self, call_id: str | None, name: str | None, state: str) -> bool:
        cleaned = _clean_tool(name) if name else None
        has_id = isinstance(call_id, str) and bool(call_id)
        index: int | None = None
        if has_id:
            # A known non-empty call_id must never complete a different call_id.
            index = self._step_by_id.get(call_id)
        else:
            for i, step in enumerate(self._steps):
                if step["state"] == "started" and (cleaned is None or step["name"] in (cleaned, "tool")):
                    index = i
                    break
        target_state = "interrupted" if state == "interrupted" else "completed"
        if index is not None:
            if self._steps[index]["state"] != "started":
                return False
            self._steps[index]["state"] = target_state
            if cleaned and self._steps[index]["name"] == "tool":
                self._steps[index]["name"] = cleaned
            return True
        step_name = cleaned or "tool"
        if has_id:
            self._step_by_id[call_id] = len(self._steps)
        self._steps.append({"call_id": call_id if has_id else None, "name": step_name, "state": target_state})
        return True

    def on_progress(
        self,
        kind: str,
        *,
        call_id: str | None = None,
        name: str | None = None,
        state: str | None = None,
    ) -> None:
        """Record one normalized `TurnProgress` event (tool names and states only)."""
        if kind != "tool":
            # `input` is already rendered as step 1; `output` never ends the watcher.
            return
        flush_now = False
        with self._cond:
            if self._closed or self._stopping:
                return
            if state in ("completed", "interrupted"):
                changed = self._record_tool_finished(call_id, name, state)
            else:
                changed = self._record_tool_started(call_id, name)
            if not self.show_activity or not changed:
                return
            flush_now = self._mark_dirty_locked()
        if flush_now:
            self._flush_live()

    def on_text_delta(self, segment_id: str, text: str) -> None:
        """Append a live delta within `segment_id` (new `segment_id` resets draft)."""
        if not isinstance(text, str) or not text:
            return
        flush_now = False
        with self._cond:
            if self._closed or self._stopping:
                return
            if self._segment_closed or self._current is None or segment_id != self._current_segment_id:
                if self._current is not None and self._current.has_text:
                    self._prev = self._current
                self._current = _BoundedText()
                self._current_segment_id = segment_id
                self._segment_closed = False
            self._current.append(text)
            if not self._current.has_text:
                return
            flush_now = self._mark_dirty_locked()
        if flush_now:
            self._flush_live()

    def on_text_replace(self, segment_id: str, text: str) -> None:
        """Replace the live draft with a whole message (Codex or reconciled AG-UI message)."""
        if not isinstance(text, str) or not text:
            return
        flush_now = False
        with self._cond:
            if self._closed or self._stopping:
                return
            if self._segment_closed or self._current is None or segment_id != self._current_segment_id:
                if self._current is not None and self._current.has_text:
                    self._prev = self._current
                self._current = _BoundedText()
                self._current_segment_id = segment_id
            self._current.set_text(text)
            self._segment_closed = True
            if not self._current.has_text:
                return
            flush_now = self._mark_dirty_locked()
        if flush_now:
            self._flush_live()

    def _mark_dirty_locked(self) -> bool:
        was_dirty = self._dirty
        self._dirty = True
        now = self._monotonic()
        can_flush = (not self._m1_edit_broken) or (
            self.show_activity and bool(self._steps) and not self._m2_edit_broken
        )
        if can_flush and not self._flushing and now >= self._next_edit_at:
            self._flushing = True
            return True
        if not was_dirty:
            self._cond.notify()
        return False

    def _backoff_live(self, exc: TelegramError) -> None:
        with self._cond:
            if exc.code == 429:
                delay = max(self.edit_interval, exc.retry_after or 5)
            else:
                delay = max(self.edit_interval * 2, 2.0)
            self._next_edit_at = max(self._next_edit_at, self._monotonic() + delay)
            self._dirty = True
            self._cond.notify()

    def _flush_live(self) -> None:
        try:
            with self._io_lock:
                with self._cond:
                    if self._closed or self._stopping or self.message_id is None:
                        return
                    now = self._monotonic()
                    if now < self._next_edit_at:
                        if self._dirty:
                            self._cond.notify()
                        return
                    in_activity = self.show_activity and bool(self._steps)
                    buf = self._active_buffer()

                    if not in_activity:
                        if self._m1_edit_broken:
                            self._dirty = False
                            return
                        preview = f"⏳ {self.label} · thinking…" if buf is None else buf.preview(MAX_UNITS)
                        if not preview.strip() or (preview == self._last_m1_text and not self._last_m1_html):
                            self._dirty = False
                            return
                        self._dirty = False
                        self._next_edit_at = now + self.edit_interval
                        action: tuple[Any, ...] = ("plain", self.message_id, preview)
                    else:
                        act_html = self._render_activity_locked()
                        ans_preview = buf.preview(MAX_UNITS) if buf is not None else ""
                        need_m2_create = bool(ans_preview.strip()) and self.answer_message_id is None
                        want_m1_stop = self._cancellable and self.answer_message_id is None and not need_m2_create
                        m1_markup = self.buttons if want_m1_stop else EMPTY_MARKUP
                        m1_has_stop = self._stop_message_id == self.message_id
                        need_m1_edit = (
                            not self._m1_edit_broken
                            and (
                                act_html != self._last_m1_text
                                or not self._last_m1_html
                                or m1_has_stop != want_m1_stop
                            )
                        )
                        need_m2_edit = (
                            self.answer_message_id is not None
                            and not self._m2_edit_broken
                            and bool(ans_preview.strip())
                            and ans_preview != self._last_m2_text
                        )
                        if not (need_m1_edit or need_m2_create or need_m2_edit):
                            self._dirty = False
                            return
                        self._dirty = False
                        self._next_edit_at = now + self.edit_interval
                        action = (
                            "activity",
                            self.message_id,
                            self.answer_message_id,
                            need_m1_edit,
                            act_html,
                            m1_markup,
                            want_m1_stop,
                            need_m2_create,
                            need_m2_edit,
                            ans_preview,
                        )

                if action[0] == "plain":
                    _, m1_id, preview = action
                    markup = self.buttons if self._cancellable else EMPTY_MARKUP
                    try:
                        self._edit(m1_id, preview, markup, retry=False)
                    except TelegramError as exc:
                        if exc.code == 400:
                            with self._cond:
                                self._m1_edit_broken = True
                                self._dirty = False
                        else:
                            self._backoff_live(exc)
                    else:
                        with self._cond:
                            self._last_m1_text = preview
                            self._last_m1_html = False
                            self._stop_message_id = m1_id if self._cancellable else None
                            if self._dirty:
                                self._cond.notify()
                else:
                    (
                        _,
                        m1_id,
                        m2_id,
                        need_m1_edit,
                        act_html,
                        m1_markup,
                        want_m1_stop,
                        need_m2_create,
                        need_m2_edit,
                        ans_preview,
                    ) = action
                    rate_limited = False
                    if need_m1_edit:
                        try:
                            self._edit(m1_id, act_html, m1_markup, parse_mode="HTML", retry=False)
                        except TelegramError as exc:
                            if exc.code == 400:
                                with self._cond:
                                    self._m1_edit_broken = True
                            else:
                                self._backoff_live(exc)
                                rate_limited = True
                        else:
                            with self._cond:
                                self._last_m1_text = act_html
                                self._last_m1_html = True
                                if want_m1_stop:
                                    self._stop_message_id = m1_id
                                elif self._stop_message_id == m1_id:
                                    self._stop_message_id = None

                    with self._cond:
                        stop_now = self._stopping or self._closed
                    if not rate_limited and not stop_now:
                        m2_markup = self.buttons if self._cancellable else None
                        if need_m2_create:
                            try:
                                sent = self._send(ans_preview, m2_markup, retry=False)
                            except TelegramError as exc:
                                self._backoff_live(exc)
                            else:
                                with self._cond:
                                    self.answer_message_id = sent.get("message_id")
                                    self._last_m2_text = ans_preview
                                    self._stop_message_id = self.answer_message_id if self._cancellable else None
                                    if self._dirty:
                                        self._cond.notify()
                        elif need_m2_edit and m2_id is not None:
                            try:
                                self._edit(m2_id, ans_preview, m2_markup or EMPTY_MARKUP, retry=False)
                            except TelegramError as exc:
                                if exc.code == 400:
                                    with self._cond:
                                        self._m2_edit_broken = True
                                else:
                                    self._backoff_live(exc)
                            else:
                                with self._cond:
                                    self._last_m2_text = ans_preview
                                    self._stop_message_id = m2_id if self._cancellable else None
                                    if self._dirty:
                                        self._cond.notify()

                with self._cond:
                    clear_now = (
                        self._stopping
                        and not self._closed
                        and self._stop_message_id is not None
                        and not self._markup_clear_attempted
                    )
                if clear_now:
                    self._clear_markup_locked()
        finally:
            with self._cond:
                self._flushing = False
                if self._dirty or self._stopping or self._closed:
                    self._cond.notify_all()

    def _ticker_loop(self) -> None:
        while True:
            do_clear = do_edit = do_typing = False
            with self._cond:
                if self._closed:
                    return
                if (
                    self._stopping
                    and self._stop_message_id is not None
                    and not self._markup_clear_attempted
                ):
                    do_clear = True
                else:
                    now = self._monotonic()
                    wait: float | None = None
                    can_flush = (not self._m1_edit_broken) or (
                        self.show_activity and bool(self._steps) and not self._m2_edit_broken
                    )
                    if (
                        self._dirty
                        and not self._flushing
                        and not self._stopping
                        and can_flush
                        and self.message_id is not None
                    ):
                        rem = self._next_edit_at - now
                        if rem <= 0:
                            self._flushing = True
                            do_edit = True
                        else:
                            wait = rem
                    if not do_edit and self.typing_interval > 0 and not self._stopping:
                        trem = self._next_typing_at - now
                        if trem <= 0:
                            do_typing = True
                            self._next_typing_at = now + self.typing_interval
                        else:
                            wait = trem if wait is None else min(wait, trem)
                    if not do_edit and not do_typing:
                        self._cond.wait(wait)
                        continue
            if do_clear:
                with self._io_lock:
                    self._clear_markup_locked()
            elif do_edit:
                self._flush_live()
            elif do_typing:
                self._typing()

    def mark_stopping(self) -> None:
        """Non-blocking on the polling thread: freeze live edits and clear Stop off-thread."""
        with self._cond:
            if self._closed or self._stopping:
                return
            self._stopping = True
            self._dirty = False
            self._cond.notify_all()

    def cancelled_text(self) -> str:
        """Preserve any streamed partial output with a clear stopped footer."""
        footer = "\n\n⏹ Stopped."
        budget = MAX_UNITS - utf16_len(footer)
        with self._cond:
            buf = self._active_buffer()
            if buf is None:
                return "⏹ Stopped."
            partial, truncated = buf.partial(budget)
        if not partial:
            return "⏹ Stopped."
        return (partial + "…" if truncated else partial) + footer

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._dirty = False
            ticker = self._ticker
            self._ticker = None
            self._cond.notify_all()
        if ticker is not None and ticker is not threading.current_thread():
            ticker.join(timeout=5)

    def _edit_final(self, message_id: int, text: str) -> None:
        try:
            self._edit(message_id, text, EMPTY_MARKUP, retry=True)
            return
        except TelegramError as exc:
            if exc.code != 400:
                raise
        self._send(text, retry=True)

    def finish(
        self,
        final: str | None,
        *,
        outcome: str = "completed",
        has_output: bool | None = None,
    ) -> None:
        """Stop live updates, finalize rolling Activity (when shown), and deliver final plain text."""
        self.close()
        has_real_output = isinstance(final, str) and bool(final.strip())
        text = final if has_real_output else "Completed without text."
        show_output_step = has_real_output if has_output is None else bool(has_output)
        parts = list(chunks(text))
        first = parts[0]
        with self._io_lock:
            use_activity = self.show_activity and bool(self._steps)
            if use_activity and self.message_id is not None:
                with self._cond:
                    act_html = self._render_activity_locked(
                        final_outcome=outcome,
                        has_output=show_output_step,
                    )
                    need_act = (
                        act_html != self._last_m1_text
                        or not self._last_m1_html
                        or self._stop_message_id == self.message_id
                    )
                if need_act:
                    with suppress(TelegramError):
                        self._edit(self.message_id, act_html, EMPTY_MARKUP, parse_mode="HTML", retry=True)
                        self._last_m1_text = act_html
                        self._last_m1_html = True
                        if self._stop_message_id == self.message_id:
                            self._stop_message_id = None
                if self.answer_message_id is not None:
                    if first != self._last_m2_text or self._stop_message_id == self.answer_message_id:
                        self._edit_final(self.answer_message_id, first)
                        self._last_m2_text = first
                        if self._stop_message_id == self.answer_message_id:
                            self._stop_message_id = None
                else:
                    self._send(first, retry=True)
            else:
                if self.message_id is None:
                    self._send(first, retry=True)
                elif first != self._last_m1_text or self._last_m1_html or self._stop_message_id == self.message_id:
                    self._edit_final(self.message_id, first)
                    self._last_m1_text = first
                    self._last_m1_html = False
                    self._stop_message_id = None
            for part in parts[1:]:
                if part.strip():
                    self._send(part, retry=True)
