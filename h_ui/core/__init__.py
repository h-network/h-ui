"""Shared surface boundary. All IDs here are local to the UI."""

from .models import (
    Account, ActiveTurn, BackendSummary, Bound, CancelTurn, ChatSnapshot,
    BoardEntry, GetAlerts, GetBoard, OfficeAlert,
    AddTicket, Broadcast, ControlTarget, OfficeWriteResult,
    HireAgent, ListProviders, ProviderSummary, RetireAgent,
    ChatStateChanged, CheckTurnStatus, GetChatSnapshot, GetOverview, Intent,
    DeleteSession, RenameSession,
    GetUsage, OfficeUsage, RunUsage, SetEffort, SetMemory, SetModel, TargetUsage, UsageSnapshot,
    Limits, ListSessions, ListTargets, Model, NewSession, OfficeAction, OverviewEntry,
    PathCaps, Preferences, Profile, SelectedTuning, SelectSession, SelectTarget,
    SessionSummary, SessionWarning, SetPreference, Shutdown, SubmitPrompt, TargetAction, TargetCaps,
    TargetSummary, Tuning, TurnAccepted, TurnBusy, TurnCheckResult, TurnEvent,
    TurnProgress, TurnRejected, TurnStarted, TurnStopping, TurnTerminal,
    TurnTextDelta, TurnTextReplace, UiError, UiEvent,
)
from .controller import Controller
from .office import parse_mention
