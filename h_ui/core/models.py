"""Public PoC types shared by the surfaces and controller."""

from dataclasses import dataclass, field
from enum import Enum


class UiError(Exception):
    """Safe diagnostic for a declined operation or unavailable service."""


class OfficeAction(str, Enum):
    OVERVIEW = "overview"
    AGENTS_READ = "agents_read"
    AGENTS_ADMIN = "agents_admin"
    PROVIDERS = "providers"
    BOARD_READ = "board_read"
    BOARD_WRITE = "board_write"
    DOCUMENTS = "documents"
    USAGE = "usage"
    ALERTS = "alerts"
    MESSAGES_FEED = "messages_feed"
    BROADCAST = "broadcast"
    OFFICES = "offices"
    COOPS = "coops"
    TERMINAL_WATCH = "terminal_watch"


class TargetAction(str, Enum):
    SUBMIT = "submit"
    CANCEL = "cancel"
    CONTEXTS = "contexts"
    ATTACHMENTS = "attachments"
    ACTIVITY_STREAM = "activity_stream"
    TERMINAL_WATCH = "terminal_watch"


@dataclass(frozen=True)
class PathCaps:
    path_id: str
    supports_streaming: bool
    text_granularity: str
    supports_activity: bool
    supports_cancel: bool
    supports_reattach: bool
    supports_feed_resume: bool
    status_lookup: str


@dataclass(frozen=True)
class Model:
    mode: str = "none"
    fixed: str | None = None
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Profile:
    name: str
    default_history_turns: int | None = None


@dataclass(frozen=True)
class Account:
    name: str
    state: str


@dataclass(frozen=True)
class Tuning:
    model: Model = Model()
    efforts: tuple[str, ...] = ()
    profiles: tuple[Profile, ...] = ()
    profile_fixed: bool = False
    accounts: tuple[Account, ...] = ()


@dataclass(frozen=True)
class Bound:
    default: int | None
    max: int | None


@dataclass(frozen=True)
class Limits:
    prompt_bytes: int | None = None
    history_turns: Bound | None = None
    history_age_seconds: Bound | None = None
    history_budget_bytes: Bound | None = None
    envelope_bytes: int | None = None
    attachment_bytes: int | None = None
    document_bytes: int | None = None


@dataclass(frozen=True)
class TargetCaps:
    paths: tuple[PathCaps, ...]
    selected_path: PathCaps
    supports_history: bool
    supports_named_sessions: bool
    supports_new_session: bool
    supports_attachments: bool
    tuning: Tuning = Tuning()
    limits: Limits = Limits()
    supports_attachment_context: bool = False


@dataclass(frozen=True)
class BackendSummary:
    kind: str
    api_version: str
    auth_ok: bool
    session_scope: str
    permissions_policy: str | None = None
    has_office_adapter: bool = False
    office_grants: frozenset[str] = frozenset()
    effective_office_actions: frozenset[str] = frozenset()
    # Display-only (CLI, normalized reason) pairs, never selectable target IDs.
    unavailable_clis: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class TargetSummary:
    id: str
    label: str
    port_type: str
    presence: str
    cli: str | None
    delivery_unverified: bool
    caps: TargetCaps
    grants: frozenset[str]
    effective_actions: frozenset[str] = frozenset()
    model: str | None = None
    effort: str | None = None


@dataclass(frozen=True)
class SessionSummary:
    id: str
    label: str
    active: bool


@dataclass(frozen=True)
class Preferences:
    activity: bool = True


@dataclass(frozen=True)
class SelectedTuning:
    model: str | None = None
    effort: str | None = None
    profile: str | None = None
    history_turns: int | None = None
    effective_model: str = "Default"
    effective_effort: str = "Default"
    effective_memory: str = "Default"


@dataclass(frozen=True)
class ActiveTurn:
    turn_id: str
    target_id: str
    state: str
    cancellable: bool


@dataclass(frozen=True)
class ChatSnapshot:
    chat_id: str
    backend: BackendSummary
    targets: tuple[TargetSummary, ...]
    selected_target_id: str | None
    default_target_id: str | None
    active_session: SessionSummary | None
    tuning: SelectedTuning
    preferences: Preferences
    active_turn: ActiveTurn | None
    retirable_target_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class OverviewEntry:
    target: TargetSummary
    doing: str | None


@dataclass(frozen=True)
class GetBoard:
    chat_id: str
    scope: str = "target"
    target_id: str | None = None


@dataclass(frozen=True)
class ListProviders:
    chat_id: str


@dataclass(frozen=True)
class ProviderSummary:
    name: str
    models: tuple[str, ...]
    clis: tuple[str, ...]
    port_types: tuple[str, ...]


@dataclass(frozen=True)
class HireAgent:
    chat_id: str
    name: str
    cli: str
    port_type: str = "headless"
    provider: str | None = None
    model: str | None = None
    dedup_key: str | None = None
    confirmed: bool = field(default=False, kw_only=True)


@dataclass(frozen=True)
class RetireAgent:
    chat_id: str
    target_id: str
    confirm_name: str
    dedup_key: str | None = None
    confirmed: bool = field(default=False, kw_only=True)


@dataclass(frozen=True)
class AddTicket:
    chat_id: str
    target_id: str
    title: str
    description: str | None = None
    priority: str = "normal"
    dedup_key: str | None = None
    confirmed: bool = field(default=False, kw_only=True)


@dataclass(frozen=True)
class ControlTarget:
    chat_id: str
    target_id: str
    action: str
    dedup_key: str | None = None
    confirmed: bool = field(default=False, kw_only=True)


@dataclass(frozen=True)
class Broadcast:
    chat_id: str
    text: str
    dedup_key: str | None = None
    confirmed: bool = field(default=False, kw_only=True)


@dataclass(frozen=True)
class OfficeWriteResult:
    action: str
    target_id: str | None
    target_label: str
    status: str = "queued"


@dataclass(frozen=True)
class BoardEntry:
    target: TargetSummary
    doing: tuple[str, ...]
    todo: tuple[str, ...]
    hold: tuple[str, ...]
    done_count: int


@dataclass(frozen=True)
class GetAlerts:
    chat_id: str
    limit: int = 10


@dataclass(frozen=True)
class OfficeAlert:
    chat_id: str
    kind: str
    target_id: str | None
    target_label: str | None
    detail: str
    ts: str

    @property
    def recipient_chat_ids(self):
        return (self.chat_id,)


@dataclass(frozen=True)
class RunUsage:
    label: str
    incomplete: bool
    counters: dict[str, int | float]


@dataclass(frozen=True)
class TargetUsage:
    label: str
    usd: float | None
    runs: int
    counters: dict[str, int | float]
    incomplete: bool


@dataclass(frozen=True)
class OfficeUsage:
    total_usd: float | None
    by_target: tuple[TargetUsage, ...]


@dataclass(frozen=True)
class UsageSnapshot:
    last_run: RunUsage | None = None
    session_totals: dict[str, dict[str, int | float]] = field(default_factory=dict)
    office_summary: OfficeUsage | None = None


@dataclass(frozen=True)
class GetUsage:
    chat_id: str


@dataclass(frozen=True)
class SetModel:
    chat_id: str
    model: str | None
    dedup_key: str | None = None


@dataclass(frozen=True)
class SetEffort:
    chat_id: str
    effort: str
    dedup_key: str | None = None


@dataclass(frozen=True)
class SetMemory:
    chat_id: str
    history_turns: int | None
    dedup_key: str | None = None


@dataclass(frozen=True)
class GetChatSnapshot:
    chat_id: str


@dataclass(frozen=True)
class ListTargets:
    chat_id: str


@dataclass(frozen=True)
class GetOverview:
    chat_id: str


@dataclass(frozen=True)
class ListSessions:
    chat_id: str


@dataclass(frozen=True)
class SelectTarget:
    chat_id: str
    target_id: str
    dedup_key: str | None = None


@dataclass(frozen=True)
class SelectSession:
    chat_id: str
    session_id: str
    dedup_key: str | None = None


@dataclass(frozen=True)
class NewSession:
    chat_id: str
    dedup_key: str | None = None


@dataclass(frozen=True)
class RenameSession:
    chat_id: str
    session_id: str
    label: str
    dedup_key: str | None = None


@dataclass(frozen=True)
class DeleteSession:
    chat_id: str
    session_id: str
    dedup_key: str | None = None
    confirmed: bool = field(default=False, kw_only=True)


@dataclass(frozen=True)
class SetPreference:
    chat_id: str
    key: str
    value: bool | str
    dedup_key: str | None = None


@dataclass(frozen=True)
class SubmitPrompt:
    chat_id: str
    text: str
    prompt_ref: str | None = None
    dedup_key: str | None = None
    target_override: str | None = None


@dataclass(frozen=True)
class CancelTurn:
    chat_id: str
    turn_id: str | None = None
    dedup_key: str | None = None


@dataclass(frozen=True)
class CheckTurnStatus:
    chat_id: str
    turn_id: str


@dataclass(frozen=True)
class Shutdown:
    timeout_s: float = 3.0


@dataclass(frozen=True)
class ChatStateChanged:
    chat_id: str
    snapshot: ChatSnapshot


@dataclass(frozen=True)
class SessionWarning:
    chat_id: str
    message: str


@dataclass(frozen=True)
class TurnBusy:
    chat_id: str
    active_turn_id: str


@dataclass(frozen=True)
class TurnEvent:
    chat_id: str
    turn_id: str


@dataclass(frozen=True)
class TurnStopping(TurnEvent):
    pass


@dataclass(frozen=True)
class TurnStarted(TurnEvent):
    target_id: str
    target_label: str
    selected_path: PathCaps
    cancellable: bool
    prompt_ref: str | None = None


@dataclass(frozen=True)
class TurnAccepted(TurnEvent):
    prompt_ref: str | None
    target_id: str
    target_label: str
    selected_path: PathCaps
    routed_implicitly: bool
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class TurnRejected(TurnEvent):
    reason_code: str
    message: str


@dataclass(frozen=True)
class TurnProgress(TurnEvent):
    kind: str
    call_id: str | None = None
    name: str | None = None
    state: str | None = None


@dataclass(frozen=True)
class TurnTextDelta(TurnEvent):
    segment_id: str
    delta: str


@dataclass(frozen=True)
class TurnTextReplace(TurnEvent):
    segment_id: str
    text: str


@dataclass(frozen=True)
class TurnTerminal(TurnEvent):
    outcome: str
    final_text: str | None = None
    error_code: str | None = None
    error_text: str | None = None
    warnings: tuple[str, ...] = ()
    usage: dict | None = None
    can_check_status: bool = False


@dataclass(frozen=True)
class TurnCheckResult(TurnEvent):
    state: str
    recovered_text: str | None
    summary: str
    warnings: tuple[str, ...] = ()


Intent = (GetChatSnapshot | ListTargets | GetOverview | GetAlerts | GetBoard | ListSessions | SelectTarget |
          SelectSession | NewSession | RenameSession | DeleteSession | SetPreference | SubmitPrompt | CancelTurn |
          SetModel | SetEffort | SetMemory | GetUsage | AddTicket | ControlTarget | Broadcast |
          ListProviders | HireAgent | RetireAgent | CheckTurnStatus | Shutdown)
UiEvent = (ChatStateChanged | SessionWarning | OfficeAlert | TurnBusy | TurnStarted | TurnAccepted | TurnRejected |
           TurnStopping | TurnProgress | TurnTextDelta | TurnTextReplace | TurnTerminal)
