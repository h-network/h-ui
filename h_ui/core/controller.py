"""One private chat, one served session and at most one active turn."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import secrets
import threading
import time

from . import models as m
from .adapter import (
    ATTACHMENT_MAX_BYTES, Adapter, TERMINAL, invalid, parse_attachment_error,
    parse_attachments, safe_error,
)
from .state import Pending, Store
from .usage import Usage


@dataclass
class _Turn:
    ref: Pending
    sending: bool = False
    stop: bool = False
    done: threading.Event = field(default_factory=threading.Event)
    sequence: int = 0
    segment: int = 0


def _result(event):
    if event is None:
        return m.StatusCheckResult("running")
    attachments = parse_attachments(event.get("attachments"))
    attachment_error = parse_attachment_error(event.get("attachment_error"))
    if event["status"] == "failed":
        error = safe_error(None, event)
        storage = error.code == "storage_failed"
        text = event.get("response") if storage else None
        return m.StatusCheckResult("failed", text if isinstance(text, str) else None,
                                   error.code, error.message, storage,
                                   attachments=attachments, attachment_error=attachment_error)
    return m.StatusCheckResult(event["status"], event.get("response") if event["status"] == "completed" else None,
                               attachments=attachments, attachment_error=attachment_error)


class Controller:
    """Call dispatch from the command worker. CancelTurn only signals work."""

    def __init__(self, adapter: Adapter, *, chat_id: str, bot_id: str, state_dir, emit, before_submit=None):
        self.api = adapter
        self.chat = chat_id
        self.emit = emit
        self._before_submit = before_submit
        self._lock = threading.RLock()
        self._closed = False
        self._workers = set()
        self._turn = None
        self._usage = Usage()
        self._checks = {}
        self.caps = adapter.discover()
        self._store = Store(state_dir, bot_id, chat_id, self.caps.session)
        default = self.caps.provider if self.caps.usable(self.caps.provider) else None
        self.state = self._store.load(default)
        self._revalidate()
        self.recovery = self.state.pending
        if self.recovery and self.recovery.run_id:
            self._checks[self.recovery.turn_id] = self.recovery

    def _revalidate(self):
        try:
            self.caps.validate(self.state.selected, self.state.tuning)
        except m.ControllerError as exc:
            # Never silently turn recall back on if a saved depth is invalid.
            if exc.code == "invalid_history":
                raise
            self.state = replace(self.state, selected=None,
                                 tuning=replace(self.state.tuning, model=None, effort=None))

    def _snapshot(self):
        state, caps = self.state, self.caps
        provider = caps.usable(state.selected)
        actions = {"usage", "activity", "history"}
        if self._turn:
            actions.add("cancel")
        else:
            if any(caps.usable(p.name) for p in caps.providers):
                actions.add("cli")
            if provider:
                actions.add("submit")
                if caps.attachment_limits is not None:
                    actions.add("attachments")
                if not provider.model_fixed and provider.model_allowed != ():
                    actions.add("model")
                if provider.efforts:
                    actions.add("effort")
                if caps.history.turns_max:
                    actions.add("memory")
        return m.ChatSnapshot(
            self.chat, state.revision, caps.session, caps.provider, caps.providers, caps.settings,
            caps.history, state.selected, state.tuning, state.activity,
            self._turn.ref.turn_id if self._turn else None, frozenset(actions),
            caps.attachment_limits,
        )

    def _save(self, state, *, changed=False):
        if changed:
            state = replace(state, revision=state.revision + 1)
        self._store.save(state)
        self.state = state

    def _changed(self):
        snapshot = self._snapshot()
        self.emit(m.StateChanged(self.chat, snapshot))
        return snapshot

    def is_duplicate(self, dedup_key: str) -> bool:
        """Read-only preflight for the surface. Dispatch still claims atomically."""
        with self._lock:
            return dedup_key in self.state.recent

    def dispatch(self, intent):
        if isinstance(intent, m.Shutdown):
            return self._shutdown(intent.timeout_s)
        if intent.chat_id != self.chat:
            raise m.ControllerError("denied", "Access denied.")
        with self._lock:
            if self._closed:
                raise m.ControllerError("closed", "Client stopped.")
            if isinstance(intent, m.GetSnapshot):
                return self._snapshot()
            if isinstance(intent, m.GetUsage):
                return self._usage.snapshot()
            if isinstance(intent, m.CancelTurn):
                return self._stop(intent.turn_id)
            if isinstance(intent, m.UploadAttachment):
                limits = self.caps.attachment_limits
                if limits is None:
                    raise m.ControllerError("attachments_disabled", "Attachments are not supported by the backend.", 403)
                upload_cap = limits.max_bytes
            elif isinstance(intent, m.DiscardAttachment):
                pass
            elif isinstance(intent, m.CheckRunStatus):
                ref = self._checks.get(intent.turn_id)
                if ref is None:
                    raise m.ControllerError("stale", "This status check is no longer available.")
            elif isinstance(intent, m.GetHistory):
                session = self.caps.session
            elif intent.dedup_key in self.state.recent:
                return None if isinstance(intent, m.SubmitPrompt) else self._snapshot()
            elif isinstance(intent, m.SubmitPrompt):
                return self._submit(intent)
            else:
                return self._setting(intent)
        # Slow I/O never holds the turn lock.
        if isinstance(intent, m.UploadAttachment):
            return self.api.upload_attachment(
                intent.filename, intent.stream, intent.size_bytes,
                mime_type=intent.mime_type, max_bytes=upload_cap,
            )
        if isinstance(intent, m.DiscardAttachment):
            return self.api.discard_attachment(intent.attachment_id)
        if isinstance(intent, m.GetHistory):
            return self.api.history(session, intent.limit, intent.before)
        try:
            event = self.api.lookup(ref.run_id, ref.provider)
        except m.ControllerError as exc:
            return m.StatusCheckResult("uncertain", error_code=exc.code, error_message=exc.message)
        with self._lock:
            if event and self._checks.pop(ref.turn_id, None):
                self._usage.add(event)
                if self.state.pending == ref:
                    self._save(replace(self.state, pending=None))
        return _result(event)

    def _setting(self, intent):
        state = self.state.claim(intent.dedup_key)
        if isinstance(intent, m.SetActivity) and type(intent.enabled) is bool:
            state = replace(state, activity=intent.enabled)
        else:
            if self._turn:
                raise m.ControllerError("busy", "Wait for the current run to finish.")
            if isinstance(intent, m.SelectProvider):
                if intent.provider != state.selected:
                    state = replace(state, selected=intent.provider,
                                    tuning=replace(state.tuning, model=None, effort=None))
            else:
                fields = {m.SetModel: "model", m.SetEffort: "effort", m.SetMemory: "history_turns",
                          m.SetHistoryBudget: "history_budget_bytes", m.SetHistoryAge: "history_age"}
                key = fields.get(type(intent))
                if not key:
                    raise m.ControllerError("invalid_setting", "Invalid setting.")
                state = replace(state, tuning=replace(state.tuning, **{key: getattr(intent, key)}))
            self.caps.validate(state.selected, state.tuning)
        self._save(state, changed=True)
        return self._changed()

    def _spawn(self, func, *args):
        def run():
            try:
                func(*args)
            finally:
                with self._lock:
                    self._workers.discard(threading.current_thread())
        thread = threading.Thread(target=run, daemon=True)
        self._workers.add(thread)
        thread.start()

    def upload_attachment(self, filename: str, stream, size_bytes: int, *, mime_type: str | None = None):
        return self.dispatch(m.UploadAttachment(self.chat, filename, stream, size_bytes, mime_type))

    def discard_attachment(self, attachment_id: str) -> str:
        return self.dispatch(m.DiscardAttachment(self.chat, attachment_id))

    def download_attachment(self, attachment_id: str, *, max_bytes: int | None = None):
        with self._lock:
            if self._closed:
                raise m.ControllerError("closed", "Client stopped.")
            limits = self.caps.attachment_limits
            cap = limits.max_bytes if limits is not None else ATTACHMENT_MAX_BYTES
        if max_bytes is not None:
            cap = min(cap, max_bytes)
        return self.api.download_attachment(attachment_id, max_bytes=cap)

    def _submit(self, intent):
        state = self.state.claim(intent.dedup_key)
        tid = secrets.token_hex(16)
        if self._turn:
            self._save(state)
            self.emit(m.TurnBusy(self.chat, tid))
            return tid
        try:
            body = self.caps.encode(
                state.selected, state.tuning, intent.text,
                attachment_ids=intent.attachment_ids,
                return_attachments=intent.return_attachments,
            )
        except m.ControllerError as exc:
            self._save(state)
            self.emit(m.TurnRejected(self.chat, tid, exc.code, exc.message))
            return tid
        turn = _Turn(Pending(tid, state.selected))
        self._save(replace(state, pending=turn.ref), changed=True)
        self._turn = turn
        self.emit(m.TurnStarted(self.chat, tid, turn.ref.provider, True))
        self._changed()
        self._spawn(self._run, turn, body)
        return tid

    def _run(self, turn, body):
        tid = turn.ref.turn_id
        try:
            if self._before_submit:
                try:
                    self._before_submit(tid)
                except Exception:
                    self._finish(turn, m.TurnRejected(self.chat, tid, "not_sent", "Prompt was not sent."))
                    return
            with self._lock:
                if turn.stop:
                    return
                turn.sending = True
            try:
                run_id = self.api.submit(body)
            except m.ControllerError as exc:
                if exc.status == 409 and exc.code == "busy":
                    self._finish(turn, m.TurnBusy(self.chat, tid))
                elif exc.status and 400 <= exc.status < 500:
                    if exc.status in (404, 409):
                        self._refresh()
                    self._finish(turn, m.TurnRejected(self.chat, tid, exc.code, exc.message))
                else:
                    self._uncertain(turn, exc)
                return
            with self._lock:
                turn.ref = replace(turn.ref, run_id=run_id)
                self._save(replace(self.state, pending=turn.ref))
                self.emit(m.TurnAccepted(self.chat, tid, run_id))
                if turn.stop:
                    self._spawn(self._cancel, turn)
            self._follow(turn)
        except m.ControllerError as exc:
            self._uncertain(turn, exc)
        except Exception:
            # Never log untrusted frame bodies or strand the turn slot.
            self._uncertain(turn, invalid())

    def _refresh(self):
        try:
            caps = self.api.discover()
        except m.ControllerError:
            caps = None
        with self._lock:
            if caps is None or caps.session != self.caps.session:
                self._closed = True
                self._checks.clear()
                return
            self.caps = caps
            self._revalidate()

    def _follow(self, turn):
        ref = turn.ref
        poll_only = False
        failures = 0
        while not turn.done.is_set():
            if not poll_only:
                try:
                    for event in self.api.events(ref.run_id, ref.provider, turn.sequence):
                        with self._lock:
                            if turn.done.is_set():
                                return
                            seq = event["sequence"]
                            if seq <= turn.sequence:
                                continue
                            if seq != turn.sequence + 1:
                                break
                            if event["type"] in TERMINAL:
                                self._complete(turn, event)
                                return
                            self._progress(turn, event)
                            turn.sequence = seq
                            failures = 0
                except m.ControllerError as exc:
                    if exc.status in (401, 403, 404):
                        raise
                    poll_only = exc.status == 410
            if turn.done.is_set():
                return
            try:
                event = self.api.lookup(ref.run_id, ref.provider)
                if event:
                    self._complete(turn, event)
                    return
                failures = 0
            except m.ControllerError as exc:
                failures += 1
                if exc.status in (401, 403, 404) or failures >= 3:
                    raise
            turn.done.wait(0.25 * 2**failures)

    def _progress(self, turn, event):
        prefix = (self.chat, turn.ref.turn_id)
        kind = event["type"]
        if kind == "run.started":
            self.emit(m.TurnProgress(*prefix, "input", None, None, "started"))
        elif kind in ("assistant.delta", "assistant.message"):
            if not isinstance(event.get("text"), str):
                raise invalid()
            cls = m.TurnTextDelta if kind == "assistant.delta" else m.TurnTextReplace
            self.emit(cls(*prefix, str(turn.segment), event["text"]))
        elif kind in ("tool.started", "tool.completed"):
            if kind == "tool.started":
                turn.segment += 1
            self.emit(m.TurnProgress(*prefix, "tool", event.get("call_id"), event.get("tool"),
                                     kind[5:], event.get("outcome")))

    def _stop(self, tid):
        turn = self._turn
        if not turn or turn.ref.turn_id != tid:
            return False
        if not turn.stop:
            turn.stop = True
            self.emit(m.TurnStopping(self.chat, tid))
            if not turn.sending:
                self._spawn(self._finish, turn, m.TurnTerminal(self.chat, tid, "cancelled"))
            elif turn.ref.run_id:
                self._spawn(self._cancel, turn)
        return True

    def _cancel(self, turn):
        ref = turn.ref
        try:
            self.api.cancel(ref.run_id)
            event = self.api.lookup(ref.run_id, ref.provider)
            if event:
                self._complete(turn, event)
        except m.ControllerError:
            # A broken cancel response cannot decide the outcome. Keep reading.
            pass

    def _complete(self, turn, event):
        result = _result(event)
        self._finish(turn, m.TurnTerminal(self.chat, turn.ref.turn_id, **vars(result)), event)

    def _uncertain(self, turn, exc):
        message = (exc.message if exc.status in (401, 403) else
                   "Run outcome unknown. Check history or workspace before repeating the request.")
        self._finish(turn, m.TurnTerminal(self.chat, turn.ref.turn_id, "uncertain",
                                          error_code=exc.code, error_message=message,
                                          can_check_status=bool(turn.ref.run_id)))

    def _finish(self, turn, terminal, event=None):
        with self._lock:
            if self._turn is not turn:
                return
            uncertain = isinstance(terminal, m.TurnTerminal) and terminal.outcome == "uncertain"
            if uncertain and turn.ref.run_id:
                self._checks[turn.ref.turn_id] = turn.ref
                if len(self._checks) > 16:
                    del self._checks[next(iter(self._checks))]
            if event:
                self._usage.add(event)
            turn.done.set()
            self._turn = None
            try:
                self._save(replace(self.state, pending=turn.ref if uncertain else None), changed=True)
            except m.ControllerError:
                self._closed = True
            self.emit(terminal)
            self._changed()

    def _shutdown(self, timeout):
        end = time.monotonic() + timeout
        with self._lock:
            self._closed = True
            if self._turn:
                self._stop(self._turn.ref.turn_id)
            workers = list(self._workers)
        for thread in workers:
            thread.join(max(0, end - time.monotonic()))
