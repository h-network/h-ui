"""Private-chat office values."""
from __future__ import annotations

from dataclasses import dataclass, field


class OfficeError(Exception):
    """Fixed client-authored messages only, never raw HTTP or exception text."""

    def __init__(self, code: str, message: str, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retryable = code == "transport" or status in (408, 429, 500, 502, 503, 504)


ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024
ATTACHMENT_MAX_CAPTION_BYTES = 65536


@dataclass(frozen=True)
class Attachment:
    """Validated attachment payload; raw bytes are excluded from repr() to prevent leakage."""

    filename: str
    mime_type: str
    data: bytes = field(repr=False)
    caption: str = ""


@dataclass(frozen=True)
class Switching:
    from_port: str
    to_port: str
    since: str
    stream_id: str


@dataclass(frozen=True)
class Agent:
    name: str
    port_type: str
    presence: str = "unknown"
    paused: bool = False
    delivery_unverified: bool = False
    can_send: bool = False
    can_activity: bool = False
    cli: str | None = None
    provider: str | None = None
    model: str | None = None
    effort: str | None = None
    accounts: tuple[str, ...] = ()
    can_new: bool = False
    can_cancel: bool = False
    can_history: bool = False
    lead: bool = False
    can_attach: bool = False
    can_switch_port: bool = False
    switching: Switching | None = None
    switch_models: tuple[str, ...] = ()
    switch_efforts: tuple[str, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    office: str
    revision: int
    agents: tuple[Agent, ...]
    selected_agent: str | None
    office_grants: frozenset[str]
    activity_enabled: bool
    active_turn_id: str | None
    last_turn_id: str | None
    accounts: dict[str, tuple[str, ...]] = field(default_factory=dict)
    can_broadcast: bool = False
    active_agent: str | None = None
    can_cancel: bool = False
    retirable: tuple[str, ...] = ()
    can_pause: bool = False
    lead: str | None = None
    role: str = "operator"
    attachment_limit: int = ATTACHMENT_MAX_BYTES


@dataclass(frozen=True)
class Provider:
    name: str
    model: str | None
    small_model: str | None


@dataclass(frozen=True)
class Ticket:
    agent: str
    id: str
    state: str
    title: str
    description: str
    priority: str | None
    status: str = ""


@dataclass(frozen=True)
class DeadLetter:
    position: int
    valid: bool
    stream_id: str | None
    kind: str | None
    source: str | None
    destination: str | None
    size_bytes: int


@dataclass(frozen=True)
class Turn:
    role: str
    content: str
    ts: int | float


@dataclass(frozen=True)
class Status:
    agent: str
    ingress: int
    egress: int
    dead: int
    stalled: bool
    delivery_unverified: bool


@dataclass(frozen=True)
class WriteResult:
    stream_id: str
    status: str
    ticket_id: str | None = None


@dataclass(frozen=True)
class Delivery:
    stream_id: str
    state: str
    confirmation: str | None
    locations: tuple[tuple[str, str], ...] = ()
    reason: str | None = None


@dataclass(frozen=True)
class Usage:
    total_usd: float | None
    by_agent: tuple[dict, ...]
    headless: tuple[dict, ...] = ()
    rows: tuple[dict, ...] = ()


@dataclass(frozen=True)
class Alert:
    alert_id: str | None
    kind: str
    agent: str | None
    ts: str
    cursor: str = ""
    status: str | None = None
    reason: str | None = None
    cluster: str | None = None

    @property
    def dedup_key(self):
        return self.alert_id or "/alerts:" + self.cursor


@dataclass(frozen=True)
class Event:
    """thinking -> accepted -> reply/ended, or rejected/uncertain.

    message is always a new message. A superseded attempt may be accepted
    later and still receives its receipt on the original prompt.
    """
    kind: str
    turn_id: str | None = None
    agent: str | None = None
    prompt_ref: int | None = None
    text: str = ""
    tool: str | None = None
    code: str | None = None
    can_retry: bool = False
    snapshot: Snapshot | None = None
    alert: Alert | None = None
    stream_id: str | None = None
    attachment: Attachment | None = None
