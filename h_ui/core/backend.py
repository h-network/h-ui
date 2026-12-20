"""Private boundary between the controller and authenticated adapters."""

from dataclasses import dataclass
import threading
from typing import Callable, Iterator, Protocol

from .models import AddTicket, BackendSummary, BoardEntry, Broadcast, ControlTarget, OfficeUsage, TargetSummary, UiError
from .models import HireAgent, ProviderSummary, RetireAgent


class CancelSignal:
    """Wake a pending submit without doing network I/O on the caller's thread."""

    def __init__(self):
        self.stopped = threading.Event()
        self._lock = threading.Lock()
        self._abort = None

    def bind(self, abort: Callable | None):
        with self._lock:
            self._abort = abort
            if abort and self.stopped.is_set():
                abort()

    def stop(self):
        self.stopped.set()
        with self._lock:
            if self._abort:
                self._abort()


@dataclass(frozen=True)
class Accepted:
    handle: object


@dataclass(frozen=True)
class Rejected:
    code: str
    message: str


@dataclass(frozen=True)
class Uncertain:
    """A submitted turn may exist even though no usable handle arrived."""


@dataclass(frozen=True)
class Progress:
    kind: str
    call_id: str | None = None
    name: str | None = None
    state: str | None = None


@dataclass(frozen=True)
class Text:
    segment_id: str
    text: str
    replace: bool = False


@dataclass(frozen=True)
class Result:
    outcome: str
    final_text: str | None = None
    error_code: str | None = None
    error_text: str | None = None
    warnings: tuple[str, ...] = ()
    usage: dict | None = None


class BackendAdapter(Protocol):
    instance_id: str
    summary: BackendSummary

    def list_targets(self) -> tuple[TargetSummary, ...]: ...
    def submit(self, target, path_id, session, text, opts, cancel_signal) -> Accepted | Rejected | Uncertain: ...
    def events(self, handle) -> Iterator[Progress | Text | Result]: ...
    def cancel(self, handle) -> str: ...
    def status(self, handle) -> Result: ...
    def close(self, handle) -> None: ...


class SessionAdapter(BackendAdapter, Protocol):
    def delete_session(self, session: str) -> None: ...


@dataclass(frozen=True)
class Alert:
    kind: str
    agent: str | None
    detail: str
    ts: str


class OfficeAdapter(BackendAdapter, Protocol):
    def list_providers(self) -> tuple[ProviderSummary, ...]: ...
    def hire(self, intent: HireAgent) -> None: ...
    def retire(self, target: TargetSummary, intent: RetireAgent) -> None: ...
    def broadcast(self, targets: tuple[TargetSummary, ...], intent: Broadcast) -> str: ...
    def write(self, target: TargetSummary, intent: AddTicket | ControlTarget) -> str: ...
    def board(self, targets, *, single=False) -> tuple[BoardEntry, ...]: ...
    def alerts(self, limit) -> tuple[tuple[Alert, ...], str]: ...
    def stream_alerts(self, after, signal) -> Iterator[tuple[str, Alert | None]]: ...
    def usage(self) -> OfficeUsage: ...
    def overview(self) -> dict[str, str]: ...
    def forget(self, target, session) -> None: ...
