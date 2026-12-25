"""Values shared by the single-session controller and its caller."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class ControllerError(Exception):
    """Only locally defined messages are suitable for display."""

    def __init__(self, code: str, message: str, status: int | None = None):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class AccountInfo:
    name: str
    state: str


@dataclass(frozen=True)
class ProfileInfo:
    name: str
    local: bool
    history_turns: int | None = None


@dataclass(frozen=True)
class ProviderInfo:
    name: str
    installed: bool
    available: bool
    reason: str | None = None
    streaming: str = ""
    efforts: tuple[str, ...] = ()
    model_fixed: str | None = None
    model_allowed: tuple[str, ...] | None = ()
    model_preferences: tuple[str, ...] = ()
    accounts: tuple[AccountInfo, ...] = ()
    profiles: tuple[ProfileInfo, ...] = ()


@dataclass(frozen=True)
class HostSettings:
    skip_permissions: bool = False
    mcp_injection: bool = False
    capture: bool = False
    idle_compaction: bool = False
    claude_tools: tuple[str, ...] | None = None
    local_endpoint: bool = False
    startup_profile: str = ""
    management_groups: tuple[str, ...] = ()


@dataclass(frozen=True)
class HistoryLimits:
    turns_default: int
    turns_max: int
    budget_bytes_default: int
    budget_bytes_max: int
    age_seconds_default: int | None
    age_seconds_max: int


@dataclass(frozen=True)
class AttachmentLimits:
    max_bytes: int
    max_per_run: int
    max_pending: int
    ttl_seconds: int


@dataclass(frozen=True)
class AttachmentRef:
    attachment_id: str
    filename: str
    mime_type: str
    size_bytes: int
    direction: str


@dataclass(frozen=True)
class AttachmentDownload:
    filename: str | None
    mime_type: str
    size_bytes: int | None


@dataclass(frozen=True)
class Tuning:
    model: str | None = None
    effort: str | None = None
    history_turns: int | None = None
    history_budget_bytes: int | None = None
    history_age: str | None = None


@dataclass(frozen=True)
class ChatSnapshot:
    chat_id: str
    revision: int
    startup_session: str
    default_provider: str
    providers: tuple[ProviderInfo, ...]
    settings: HostSettings
    history_limits: HistoryLimits
    selected_provider: str | None
    tuning: Tuning
    activity_enabled: bool
    active_turn_id: str | None
    effective_actions: frozenset[str]
    attachment_limits: AttachmentLimits | None = None


@dataclass(frozen=True)
class Exchange:
    run_id: str
    prompt: str
    response: str
    completed_at: str
    attachments: tuple[AttachmentRef, ...] = ()
    attachment_error: str | None = None


@dataclass(frozen=True)
class HistoryPage:
    exchanges: tuple[Exchange, ...]
    has_more: bool
    next_cursor: str | None


@dataclass(frozen=True)
class RunUsage:
    provider: str
    counters: dict[str, int | float]
    usage_is_incomplete: bool = False
    model: str | None = None
    duration_ms: int | None = None
    history_turns_included: int | None = None
    history_truncated: bool | None = None


@dataclass(frozen=True)
class UsageSnapshot:
    last_run: RunUsage | None
    session_totals_by_provider: dict[str, dict[str, int | float]]


@dataclass(frozen=True)
class StatusCheckResult:
    outcome: str
    final_text: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    storage_failed: bool = False
    attachments: tuple[AttachmentRef, ...] = ()
    attachment_error: str | None = None


@dataclass(frozen=True)
class Intent:
    chat_id: str


@dataclass(frozen=True)
class GetSnapshot(Intent):
    pass


@dataclass(frozen=True)
class GetUsage(Intent):
    pass


@dataclass(frozen=True, kw_only=True)
class GetHistory(Intent):
    limit: int = 5
    before: str | None = None


@dataclass(frozen=True)
class SubmitPrompt(Intent):
    text: str
    dedup_key: str
    attachment_ids: tuple[str, ...] = ()
    return_attachments: bool = False


@dataclass(frozen=True)
class UploadAttachment(Intent):
    filename: str
    stream: Any = field(repr=False)
    size_bytes: int
    mime_type: str | None = None


@dataclass(frozen=True)
class DiscardAttachment(Intent):
    attachment_id: str


@dataclass(frozen=True)
class CancelTurn(Intent):
    turn_id: str


@dataclass(frozen=True)
class CheckRunStatus(Intent):
    turn_id: str


@dataclass(frozen=True)
class SelectProvider(Intent):
    provider: str
    dedup_key: str


@dataclass(frozen=True)
class SetModel(Intent):
    model: str | None
    dedup_key: str


@dataclass(frozen=True)
class SetEffort(Intent):
    effort: str | None
    dedup_key: str


@dataclass(frozen=True)
class SetMemory(Intent):
    history_turns: int | None
    dedup_key: str


@dataclass(frozen=True)
class SetHistoryBudget(Intent):
    history_budget_bytes: int | None
    dedup_key: str


@dataclass(frozen=True)
class SetHistoryAge(Intent):
    history_age: str | None
    dedup_key: str


@dataclass(frozen=True)
class SetActivity(Intent):
    enabled: bool
    dedup_key: str


@dataclass(frozen=True)
class Shutdown:
    timeout_s: float = 3.0


@dataclass(frozen=True)
class UiEvent:
    chat_id: str


@dataclass(frozen=True)
class StateChanged(UiEvent):
    snapshot: ChatSnapshot


@dataclass(frozen=True)
class TurnEvent(UiEvent):
    turn_id: str


@dataclass(frozen=True)
class TurnStarted(TurnEvent):
    provider: str
    cancellable: bool


@dataclass(frozen=True)
class TurnAccepted(TurnEvent):
    run_id: str


@dataclass(frozen=True)
class TurnBusy(TurnEvent):
    pass


@dataclass(frozen=True)
class TurnRejected(TurnEvent):
    reason_code: str
    message: str


@dataclass(frozen=True)
class TurnStopping(TurnEvent):
    pass


@dataclass(frozen=True)
class TurnProgress(TurnEvent):
    kind: str
    call_id: str | None
    name: str | None
    state: str | None
    outcome: str | None = None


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
    error_message: str | None = None
    storage_failed: bool = False
    can_check_status: bool = False
    attachments: tuple[AttachmentRef, ...] = ()
    attachment_error: str | None = None
