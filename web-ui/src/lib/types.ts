export type ThemeMode = "system" | "dark" | "light";

export interface ConnectionItem {
  id: string;
  kind: string;
  label: string;
}

export interface ProviderProfile {
  name: string;
  local?: boolean;
}

export interface ProviderAccount {
  name: string;
  state: string;
}

export interface ProviderInfo {
  name: string;
  installed: boolean;
  available: boolean;
  reason?: string | null;
  model_fixed?: string | null;
  model_allowed?: string[] | null;
  model_preferences?: string[] | null;
  efforts?: string[] | null;
  profiles?: ProviderProfile[] | null;
  accounts?: ProviderAccount[] | null;
}

export interface HistoryLimits {
  turns_default?: number | null;
  turns_max?: number | null;
  budget_bytes?: number | null;
  age_default_s?: number | null;
  age_max_s?: number | null;
}

export interface HostSettings {
  startup_profile?: string | null;
  skip_permissions?: boolean;
  local_endpoint?: boolean;
  mcp_injection?: boolean;
  capture?: boolean;
  idle_compaction?: boolean;
  claude_tools?: string[] | null;
  management_groups?: string[] | null;
}

export interface TuningState {
  model?: string | null;
  effort?: string | null;
  history_turns?: number | null;
}

export interface ChatSnapshot {
  revision: number;
  startup_session: string;
  selected_provider?: string | null;
  active_turn_id?: string | null;
  activity_enabled: boolean;
  effective_actions: string[];
  providers: ProviderInfo[];
  tuning?: TuningState | null;
  history_limits?: HistoryLimits | null;
  settings?: HostSettings | null;
  attachment_limits?: AttachmentLimits | null;
}

export interface AttachmentLimits {
  max_bytes: number;
  max_per_run: number;
  max_pending: number;
  ttl_seconds: number;
}

export interface AttachmentRef {
  attachment_id: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
  direction: "in" | "out";
}

export interface ActivityStep {
  call_id?: string | null;
  kind: string;
  name?: string | null;
  state: string;
  updatedAt?: string | null;
}

export interface TurnTerminalPayload {
  turn_id?: string;
  outcome: "completed" | "cancelled" | "failed" | "uncertain" | string;
  final_text?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  storage_failed?: boolean;
  can_check_status?: boolean;
  attachments?: AttachmentRef[];
  attachment_error?: string | null;
}

export interface StatusCheckResult {
  outcome: "running" | "completed" | "cancelled" | "failed" | "uncertain" | string;
  final_text?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  storage_failed?: boolean;
  attachments?: AttachmentRef[];
  attachment_error?: string | null;
}

export interface HydratedTurn {
  turn_id: string;
  provider?: string | null;
  phase?: string | null;
  admitted?: boolean;
  segment_id?: string | null;
  draft?: string | null;
  draft_truncated?: boolean;
  activity?: ActivityStep[] | null;
  terminal?: TurnTerminalPayload | null;
}

export interface SnapshotResponse {
  snapshot: ChatSnapshot;
  turn?: HydratedTurn | null;
  checks?: string[] | null;
  cursor?: string | null;
}

export interface UsageLastRun {
  provider: string;
  model?: string | null;
  duration_ms?: number | null;
  history_turns_included?: number | null;
  history_truncated?: boolean;
  usage_is_incomplete?: boolean;
  counters?: Record<string, number> | null;
}

export interface UsagePayload {
  last_run?: UsageLastRun | null;
  session_totals_by_provider?: Record<string, Record<string, number>> | null;
}

export interface HistoryExchange {
  id?: string | null;
  exchange_id?: string | null;
  prompt?: string | null;
  response?: string | null;
  completed_at?: string | null;
  attachments?: AttachmentRef[];
  attachment_error?: string | null;
}

export interface HistoryPayload {
  exchanges: HistoryExchange[];
  has_more?: boolean;
  next_cursor?: string | null;
}

export type TurnStatusPhase =
  | "thinking"
  | "working"
  | "stopping"
  | "completed"
  | "cancelled"
  | "failed"
  | "uncertain"
  | "busy"
  | "rejected";

export interface UserMessageEntry {
  id: string;
  kind: "user";
  turnId: string | null;
  historyKey?: string;
  text: string;
  timestamp: string;
  completedAtIso?: string | null;
  accepted: boolean;
  attachments?: AttachmentRef[];
}

export interface AssistantTurnEntry {
  id: string;
  kind: "assistant";
  turnId: string;
  historyKey?: string;
  provider: string;
  phase: TurnStatusPhase;
  cancellable: boolean;
  stopping: boolean;
  settled: boolean;
  timestamp: string;
  completedAtIso?: string | null;
  segmentId: string | null;
  bodyText: string;
  steps: ActivityStep[];
  activityOpen: boolean;
  warningText: string | null;
  errorText: string | null;
  canCheckStatus: boolean;
  checkInFlight: boolean;
  recoveredNote: string | null;
  attachments?: AttachmentRef[];
  attachmentError?: string | null;
}

export interface NoticeEntry {
  id: string;
  kind: "notice";
  text: string;
  tone: "info" | "warn" | "error";
  timestamp: string;
}

export type TimelineEntry = UserMessageEntry | AssistantTurnEntry | NoticeEntry;

export interface BannerItem {
  id: string;
  kind: "error" | "warn" | "info";
  text: string;
  checkTurnId?: string;
  checking?: boolean;
  resolvedText?: string;
}

export interface ToastItem {
  id: string;
  text: string;
  tone: "info" | "ok" | "warn" | "error";
}

export interface ExpandedBlockState {
  kind: "code" | "table" | "mermaid";
  title: string;
  lang: string;
  raw: string;
  tableHeaders?: string[];
  tableRows?: string[][];
}

export type StageTab =
  | { id: "chat"; kind: "chat"; title: string }
  | { id: "history-all"; kind: "history-all"; title: string }
  | {
      id: string;
      kind: "exchange";
      title: string;
      exchangeKey: string;
      exchange: HistoryExchange;
    };

function fnv1aHex(input: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < input.length; i += 1) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return (h >>> 0).toString(16).padStart(8, "0");
}

export function historyExchangeKey(ex: HistoryExchange): string {
  const explicitId = (ex.id || ex.exchange_id || "").trim();
  if (explicitId) return `id:${explicitId}`;
  const rawTs = (ex.completed_at || "").trim();
  const parsedMs = rawTs ? Date.parse(rawTs) : Number.NaN;
  const normTs = Number.isNaN(parsedMs) ? rawTs : String(parsedMs);
  const pr = (ex.prompt || "").trim();
  const re = (ex.response || "").trim();
  return `ex:${normTs}:${fnv1aHex(`${pr}\u0000${re}`)}:${pr.length}:${re.length}`;
}
