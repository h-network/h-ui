"""Per-owner admission, cancellation and event ordering. No authenticated HTTP here."""

from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
import secrets
import threading
import time

from . import models as m
from .backend import Accepted, BackendAdapter, CancelSignal, Progress, Rejected, Result, Text
from .state import Index
from .tuning import select_target, selected_tuning, set_option, tuning_actions, turn_options
from .usage import UsageBook
from .office import alert_event, confirmed_action, retirable_targets, route, watch_alerts


def effective_target(target, backend):
    actions = set()
    caps, grants = target.caps, target.grants
    path = caps.selected_path
    if not backend.auth_ok or path not in caps.paths:
        return replace(target, effective_actions=frozenset())
    if backend.kind == "agent" or "agents_read" in backend.office_grants:
        actions.add("select_target")
    if "submit" in grants:
        actions.add("submit")
        if backend.kind == "agent":
            actions.update(tuning_actions(caps))
            actions.add("usage")
        if "cancel" in grants and path.supports_cancel:
            actions.add("cancel")
        if path.supports_activity and (path.supports_streaming or "activity_stream" in grants):
            actions.add("activity")
    if "contexts" in grants:
        if caps.supports_new_session:
            actions.add("new_session")
        if backend.kind == "agent" and caps.supports_named_sessions:
            actions.update(("list_sessions", "select_session", "rename_session", "delete_session"))
    return replace(target, effective_actions=frozenset(actions))


@dataclass
class _Turn:
    intent: m.SubmitPrompt
    target: m.TargetSummary
    session: str | None
    turn_id: str
    options: dict
    implicit: bool = False
    started: int = field(default_factory=time.monotonic_ns)
    signal: CancelSignal = field(default_factory=CancelSignal)
    handle: object = None
    cancelling: bool = False

    @property
    def path(self):
        return self.target.caps.selected_path

    @property
    def cancellable(self):
        return "cancel" in self.target.effective_actions

    @property
    def ids(self):
        return self.intent.chat_id, self.turn_id


class Controller:
    """One running surface instance. emit must enqueue events without blocking."""

    def __init__(self, adapter: BackendAdapter, *, state_dir: Path, surface_id: str,
                 allowed_owners, emit, alert_recipients=()):
        self._adapter = adapter
        self._dir = Path(state_dir)
        self._namespace = (surface_id, adapter.instance_id)
        self._allowed = frozenset(allowed_owners)
        self._emit = emit
        self._lock = threading.RLock()
        self._threads = set()
        self._targets = ()
        self._refresh_id = 0
        self._applied = 0
        self._active = {}
        self._queued = {}
        self._observers = {}
        self._latest = {}
        self._selections = {}
        self._checks = {}
        self._usage = UsageBook()
        self._deleting = set()
        self._membership_changes = set()
        self._closed = False
        self._alert_stop = CancelSignal()
        if isinstance(alert_recipients, str):
            raise m.UiError("Expected a collection of office alert recipients.")
        recipients = frozenset(alert_recipients)
        if recipients:
            if (adapter.summary.kind != "mesh" or not recipients <= self._allowed
                    or any(not isinstance(o, str) or not o or o.startswith("-") or o == "0" for o in recipients)):
                raise m.UiError("Invalid office alert recipients.")
            self._spawn(watch_alerts, adapter, self._dir, self._namespace,
                        tuple(sorted(recipients)), self._alert_stop, self._emit)

    def _index(self, owner):
        return Index(self._dir, self._namespace, owner)

    def _refresh(self):
        with self._lock:
            self._refresh_id += 1
            revision = self._refresh_id
        targets = self._adapter.list_targets()
        with self._lock:
            if revision > self._applied:
                self._targets = tuple(effective_target(t, self._adapter.summary) for t in targets)
                self._applied = revision

    def _target(self, target_id):
        return next((t for t in self._targets if t.id == target_id), None)

    def _selected(self, index):
        target = self._target(index.data["target"])
        if not target and len(self._targets) == 1 and index.data["target"] is None:
            target = self._targets[0]
        return target

    def _scope(self, target):
        return "backend" if self._adapter.summary.session_scope == "backend" else target.id

    def _snapshot(self, owner, index):
        target = self._selected(index)
        session = None
        tuning = m.SelectedTuning()
        if target:
            session = next((s for s in index.summaries(self._scope(target)) if s.active), None)
            tuning = selected_tuning(index, target)
        active = None
        turn = self._active.get(owner)
        if turn:
            state = "stopping" if turn.signal.stopped.is_set() else "running" if turn.handle else "submitting"
            active = m.ActiveTurn(turn.turn_id, turn.target.id, state, turn.cancellable)
        summary = self._adapter.summary
        office = (summary.office_grants & {"overview", "usage", "board_read", "alerts",
                                           "board_write", "agents_admin", "broadcast"}
                  if summary.auth_ok else frozenset())
        if "agents_admin" in office and "providers" in summary.office_grants:
            office = office | {"providers"}
        return m.ChatSnapshot(owner, replace(summary, effective_office_actions=office),
                              self._targets, target.id if target else None,
                              self._targets[0].id if len(self._targets) == 1 else None,
                              session, tuning, m.Preferences(index.data["activity"]), active,
                              retirable_targets(summary, self._targets, target))

    def dispatch(self, intent: m.Intent):
        if isinstance(intent, m.Shutdown):
            return self._shutdown(intent.timeout_s)
        owner = intent.chat_id
        if not isinstance(owner, str) or owner not in self._allowed or owner.startswith("-"):
            return None
        with self._lock:
            if self._closed:
                raise m.UiError("Controller is shut down.")
            if isinstance(intent, m.SelectTarget):
                if not self._index(owner).claim(intent.dedup_key):
                    return None
                selection = self._selections[owner] = object()
        if isinstance(intent, (m.AddTicket, m.ControlTarget, m.Broadcast)):
            return self._office_write(intent)
        if isinstance(intent, m.ListProviders):
            if self._adapter.summary.kind != "mesh":
                raise m.UiError("Office providers unavailable.")
            self._refresh()
            if not {"agents_admin", "providers"} <= self._adapter.summary.office_grants:
                raise m.UiError("Office providers unavailable.")
            return self._adapter.list_providers()
        if isinstance(intent, (m.HireAgent, m.RetireAgent)):
            return self._change_membership(intent)
        if isinstance(intent, m.CheckTurnStatus):
            return self._check(owner, intent.turn_id)
        if isinstance(intent, m.GetUsage) and self._adapter.summary.kind == "mesh":
            self._refresh()
            if "usage" not in self._adapter.summary.office_grants:
                raise m.UiError("Office usage unavailable.")
            return m.UsageSnapshot(office_summary=self._adapter.usage())
        if isinstance(intent, (m.ListTargets, m.GetOverview, m.GetAlerts, m.GetBoard, m.SelectTarget)) or (
                not self._targets and not isinstance(intent, (m.CancelTurn, m.SubmitPrompt))):
            self._refresh()
        if isinstance(intent, m.GetAlerts):
            if ("alerts" not in self._adapter.summary.office_grants
                    or type(intent.limit) is not int or not 1 <= intent.limit <= 1000):
                raise m.UiError("Office alerts unavailable or invalid limit.")
            rows, _ = self._adapter.alerts(intent.limit)
            return tuple(alert_event(owner, self._targets, row) for row in rows)
        if isinstance(intent, m.GetBoard):
            if "board_read" not in self._adapter.summary.office_grants:
                raise m.UiError("Office board unavailable.")
            if intent.scope == "all" and intent.target_id is None:
                return self._adapter.board(self._targets)
            if intent.scope != "target":
                raise m.UiError("Invalid board scope.")
            with self._lock:
                target = (self._target(intent.target_id) if intent.target_id is not None
                          else self._selected(self._index(owner)))
                self._require(target, "select_target")
            return self._adapter.board((target,), single=True)
        if isinstance(intent, m.GetOverview):
            if "overview" not in self._adapter.summary.office_grants:
                raise m.UiError("Office overview unavailable.")
            doing = self._adapter.overview()
            return tuple(m.OverviewEntry(t, doing.get(t.label)) for t in self._targets)
        if isinstance(intent, m.DeleteSession):
            return self._delete_session(intent)
        with self._lock:
            if self._closed:
                raise m.UiError("Controller is shut down.")
            index = self._index(owner)
            if isinstance(intent, m.SelectTarget):
                if self._selections[owner] is not selection:
                    return None  # A newer selection raced this roster lookup.
            elif not index.claim(getattr(intent, "dedup_key", None)):
                return None
            if isinstance(intent, m.CancelTurn):
                return self._stop(owner, intent.turn_id)
            if isinstance(intent, m.GetChatSnapshot):
                return self._snapshot(owner, index)
            if isinstance(intent, m.ListTargets):
                return self._targets
            if owner in self._deleting and isinstance(intent, (m.SubmitPrompt, m.NewSession,
                                                               m.SelectSession, m.RenameSession)):
                raise m.UiError("Session deletion in progress.")
            target = self._selected(index)
            if isinstance(intent, m.SelectTarget):
                target = self._target(intent.target_id)
                self._require(target, "select_target")
                if target.label in self._membership_changes:
                    raise m.UiError("Agent membership change in progress.")
                select_target(index, target)
            elif isinstance(intent, m.SubmitPrompt):
                return self._start(index, intent, target)
            elif isinstance(intent, m.ListSessions):
                self._require(target, "list_sessions")
                return index.summaries(self._scope(target))
            elif isinstance(intent, m.GetUsage):
                self._require(target, "usage")
                session = index.active(self._scope(target))
                return self._usage.read(owner, session["key"]) if session else m.UsageSnapshot()
            elif isinstance(intent, m.SetModel):
                self._require(target, "model")
                set_option(index, target, "model", intent.model)
            elif isinstance(intent, m.SetEffort):
                self._require(target, "effort")
                set_option(index, target, "effort", intent.effort)
            elif isinstance(intent, m.SetMemory):
                self._require(target, "memory")
                set_option(index, target, "history_turns", intent.history_turns)
            elif isinstance(intent, m.SetPreference):
                self._require(target, "activity")
                if intent.key != "activity" or not (type(intent.value) is bool or intent.value == "toggle"):
                    raise m.UiError("Invalid preference.")
                index.data["activity"] = not index.data["activity"] if intent.value == "toggle" else intent.value
                index.save()
            elif isinstance(intent, (m.NewSession, m.SelectSession, m.RenameSession)):
                if owner in self._active:
                    self._emit(m.TurnBusy(owner, self._active[owner].turn_id))
                    return None
                if isinstance(intent, m.NewSession):
                    self._require(target, "new_session")
                    old = index.new(self._scope(target), named=target.caps.supports_named_sessions)
                    if old and self._adapter.summary.session_scope == "target":
                        self._spawn(self._forget, target, old["key"], owner)
                elif isinstance(intent, m.RenameSession):
                    self._require(target, "rename_session")
                    index.rename(self._scope(target), intent.session_id, intent.label)
                else:
                    self._require(target, "select_session")
                    index.select(self._scope(target), intent.session_id)
            else:
                raise m.UiError("Unsupported action.")
            snapshot = self._snapshot(owner, index)
            self._emit(m.ChatStateChanged(owner, snapshot))
            return snapshot

    def _change_membership(self, intent):
        action, grant = confirmed_action(intent)
        with self._lock:
            summary = self._adapter.summary
            if (self._closed or summary.kind != "mesh" or not summary.auth_ok
                    or grant not in summary.office_grants):
                raise m.UiError("Agent administration unavailable.")
            index = self._index(intent.chat_id)
            if not index.claim(intent.dedup_key):
                return None
            if isinstance(intent, m.HireAgent):
                name = intent.name
                if "providers" not in summary.office_grants:
                    raise m.UiError("Office providers unavailable.")
                if any(t.label == name for t in self._targets):
                    raise m.UiError("That agent name is already in use.")
            else:
                target = self._target(intent.target_id)
                eligible = retirable_targets(summary, self._targets, self._selected(index))
                if not target or target.id not in eligible or intent.confirm_name != target.label:
                    raise m.UiError("Check the agent name and current selection before retiring.")
                name = target.label
            if name in self._membership_changes:
                raise m.UiError("Agent membership change in progress.")
            self._membership_changes.add(name)
        try:
            # Keep unrelated chats responsive. A concurrent selection cannot
            # make this agent current while the retirement request is pending.
            if isinstance(intent, m.HireAgent):
                self._adapter.hire(intent)
                return m.OfficeWriteResult(action, None, name, "admitted")
            self._adapter.retire(target, intent)
            return m.OfficeWriteResult(action, target.id, name, "admitted")
        finally:
            with self._lock:
                self._membership_changes.discard(name)

    def _office_write(self, intent):
        action, grant = confirmed_action(intent)
        with self._lock:
            summary = self._adapter.summary
            if (self._closed or summary.kind != "mesh" or not summary.auth_ok
                    or grant not in summary.office_grants):
                raise m.UiError("Office action unavailable.")
            targets = self._targets
            if isinstance(intent, m.Broadcast):
                if not targets:
                    raise m.UiError("Office roster unavailable.")
            else:
                target = self._target(intent.target_id)
                self._require(target, "select_target")
            # Consume the confirmation before network I/O, including ambiguous
            # outcomes. A second tap must never issue a second POST.
            if not self._index(intent.chat_id).claim(intent.dedup_key):
                return None
        if isinstance(intent, m.Broadcast):
            self._adapter.broadcast(targets, intent)
            return m.OfficeWriteResult(action, None, "All")
        self._adapter.write(target, intent)
        return m.OfficeWriteResult(action, target.id, target.label)

    def _delete_session(self, intent):
        owner = intent.chat_id
        with self._lock:
            if self._closed or intent.confirmed is not True:
                raise m.UiError("Session deletion requires confirmation.")
            index = self._index(owner)
            if not index.claim(intent.dedup_key):
                return None
            target = self._selected(index)
            self._require(target, "delete_session")
            scope = self._scope(target)
            key = index.require_active(scope, intent.session_id)["key"]
            if owner in self._active:
                self._emit(m.TurnBusy(owner, self._active[owner].turn_id))
                return None
            if owner in self._deleting:
                raise m.UiError("Session deletion in progress.")
            self._deleting.add(owner)
        try:
            # Keep Stop and other owners responsive during the remote operation.
            self._adapter.delete_session(key)
            with self._lock:
                index = self._index(owner)
                index.remove_active(scope, intent.session_id)
                self._usage.forget(owner, key)
                for ids, check in list(self._checks.items()):
                    if ids[0] == owner and check[1] == key:
                        del self._checks[ids]
                snapshot = self._snapshot(owner, index)
                self._emit(m.ChatStateChanged(owner, snapshot))
                return snapshot
        finally:
            with self._lock:
                self._deleting.discard(owner)

    @staticmethod
    def _require(target, action):
        if not target or action not in target.effective_actions:
            raise m.UiError("Action unavailable for this target.")

    def _forget(self, target, session, owner):
        try:
            self._adapter.forget(target, session)
        except m.UiError:
            self._emit(m.SessionWarning(owner, "Could not confirm removal of the previous context."))

    def _spawn(self, fn, *args):
        def work():
            try:
                fn(*args)
            finally:
                with self._lock:
                    self._threads.discard(threading.current_thread())
        thread = threading.Thread(target=work, daemon=True)
        self._threads.add(thread)
        thread.start()

    def _start(self, index, intent, target):
        owner = intent.chat_id
        office = self._adapter.summary.kind == "mesh"
        if office:
            intent, target = route(intent, target, self._targets)
        current = self._active.get(owner)
        if current and (current.path.supports_streaming or not target or target.caps.selected_path.supports_streaming):
            self._emit(m.TurnBusy(owner, current.turn_id))
            return None
        self._require(target, "submit")
        turn_id = secrets.token_hex(12)
        try:
            valid = (intent.text.strip() and "\0" not in intent.text and
                     len(intent.text.encode()) <= (target.caps.limits.prompt_bytes or 1048576))
        except UnicodeError:
            valid = False
        if not valid or (not office and intent.target_override is not None):
            self._emit(m.TurnRejected(owner, turn_id, "invalid_request", "Invalid prompt or target."))
            return None
        session = None
        if "new_session" in target.effective_actions:
            scope = self._scope(target)
            if not index.active(scope):
                index.new(scope, named=target.caps.supports_named_sessions)
            session = index.active(scope)["key"]
        implicit = office and intent.target_override is None and len(self._targets) > 1
        turn = _Turn(intent, target, session, turn_id, turn_options(index, target), implicit)
        self._latest[owner] = turn_id
        if current:
            self._queued.setdefault(owner, deque()).append(turn)
        else:
            self._active[owner] = turn
        self._emit(m.TurnStarted(*turn.ids, target.id, target.label, turn.path, turn.cancellable, intent.prompt_ref))
        if not current:
            self._spawn(self._run, turn)
        return turn_id

    def _release(self, turn):
        """Serialize sends per chat. Mailbox reads can outlive their send slot."""
        owner = turn.intent.chat_id
        if self._active.get(owner) is turn:
            del self._active[owner]
            queue = self._queued.get(owner)
            if queue and not self._closed:
                following = self._active[owner] = queue.popleft()
                self._spawn(self._run, following)

    def _stop(self, owner, turn_id):
        turn = self._active.get(owner)
        if not turn or not turn.cancellable or (turn_id is not None and turn_id != turn.turn_id):
            return False
        if not turn.signal.stopped.is_set():
            turn.signal.stop()
            self._emit(m.TurnStopping(*turn.ids))
            self._cancel_if_ready(turn)
        return True

    def _cancel_if_ready(self, turn):
        if turn.signal.stopped.is_set() and turn.handle and not turn.cancelling:
            turn.cancelling = True
            self._spawn(self._cancel, turn.handle)

    def _cancel(self, handle):
        try:
            self._adapter.cancel(handle)
        except m.UiError:
            pass  # The reader still decides the result.

    def _execute(self, turn):
        if turn.signal.stopped.is_set():
            return Result("cancelled")
        response = self._adapter.submit(turn.target, turn.path.path_id, turn.session,
                                        turn.intent.text, turn.options, turn.signal)
        if isinstance(response, Rejected):
            return Result("cancelled") if response.code == "cancelled" else response
        if not isinstance(response, Accepted):
            return Result("uncertain")
        with self._lock:
            turn.handle = response.handle
            warnings = ("delivery_unverified",) if turn.target.delivery_unverified else ()
            self._emit(m.TurnAccepted(*turn.ids, turn.intent.prompt_ref, turn.target.id,
                                      turn.target.label, turn.path, turn.implicit, warnings))
            self._cancel_if_ready(turn)
            if not turn.path.supports_streaming:
                self._observers[turn.ids] = turn
                self._release(turn)
                if self._closed:
                    return Result("uncertain")
        for event in self._adapter.events(turn.handle):
            if isinstance(event, Result):
                return event
            if isinstance(event, Progress):
                with self._lock:
                    if self._latest.get(turn.intent.chat_id) == turn.turn_id:
                        self._emit(m.TurnProgress(*turn.ids, event.kind, event.call_id, event.name, event.state))
            elif isinstance(event, Text):
                cls = m.TurnTextReplace if event.replace else m.TurnTextDelta
                self._emit(cls(*turn.ids, event.segment_id, event.text))
        return Result("uncertain")

    def _run(self, turn):
        try:
            try:
                result = self._execute(turn)
            finally:
                if turn.handle:
                    self._adapter.close(turn.handle)
        except Exception:
            # Isolate workers and never forward exceptions carrying HTTP data.
            result = Result("uncertain", error_code="reader_lost")
        with self._lock:
            self._observers.pop(turn.ids, None)
            self._release(turn)
            if isinstance(result, Rejected):
                self._emit(m.TurnRejected(*turn.ids, result.code, result.message))
                return
            check = bool(turn.handle and turn.path.status_lookup != "none"
                         and (result.outcome == "uncertain" or "reply_unavailable" in result.warnings))
            if turn.handle and "usage" in turn.target.effective_actions and result.outcome != "uncertain":
                self._usage.record(turn.intent.chat_id, turn.session, turn.target, turn.started, result)
            if check:
                self._checks[turn.ids] = (turn.handle, turn.session, turn.target, turn.started)
                if len(self._checks) > 128:
                    self._checks.pop(next(iter(self._checks)))
            self._emit(m.TurnTerminal(*turn.ids, result.outcome, result.final_text, result.error_code,
                                      result.error_text, result.warnings, result.usage, check))

    def _check(self, owner, turn_id):
        with self._lock:
            check = self._checks.get((owner, turn_id))
        if not check:
            raise m.UiError("No recovery reference for this turn.")
        handle, session, target, started = check
        result = self._adapter.status(handle)
        with self._lock:
            record_usage = "usage" in target.effective_actions and result.outcome in ("completed", "failed", "cancelled")
            if result.final_text or record_usage:
                if self._checks.pop((owner, turn_id), None) is None:
                    raise m.UiError("Answer already recovered.")
                if record_usage:
                    self._usage.record(owner, session, target, started, result)
        return m.TurnCheckResult(owner, turn_id, result.outcome, result.final_text,
                                 result.error_text or result.outcome, result.warnings)

    def _shutdown(self, timeout):
        deadline = time.monotonic() + timeout
        with self._lock:
            self._closed = True
            self._alert_stop.stop()
            for queue in self._queued.values():
                while queue:
                    self._emit(m.TurnTerminal(*queue.popleft().ids, "cancelled"))
            for owner, turn in list(self._active.items()):
                if not self._stop(owner, None):
                    turn.signal.stop()
            for turn in self._observers.values():
                self._adapter.close(turn.handle)
            workers = list(self._threads)
        for thread in workers:
            if thread is not threading.current_thread():
                thread.join(max(0, deadline - time.monotonic()))
