/* Clean-room TypeScript types for h-ui Web Office mode (/api/connections/office/*) */

export type OfficeAction =
  | "alerts"
  | "attachments"
  | "board"
  | "conversations"
  | "coop_create"
  | "coop_revoke"
  | "coops"
  | "delivery"
  | "hire"
  | "ticket"
  | "switch_port";

export type AgentAction =
  | "attachments"
  | "send"
  | "stop"
  | "history"
  | "pause"
  | "resume"
  | "retire"
  | "switch_port";

export type PortType = "headless" | "openshell" | "tmux";
export type CliKind = "claude" | "codex" | "agy" | "grok";
export type EffortKind = "low" | "medium" | "high";

export interface OfficePresence {
  state: "idle" | "working" | "unknown";
  since: string;
  last_activity: string;
}

export interface OfficeAgent {
  name: string;
  port_type: PortType;
  cluster?: string | null;
  lead?: boolean;
  paused: boolean;
  presence: OfficePresence;
  delivery_unverified: boolean;
  actions: AgentAction[];
  attachment_max_bytes?: number;
  cli?: CliKind | null;
  switching?: { from_port: "headless" | "tmux"; to_port: "headless" | "tmux"; since: string; stream_id: string } | null;
  switch_models?: string[];
  switch_efforts?: EffortKind[];
}

export interface OfficeTurn {
  turn_id: string;
  op: string;
  phase: string;
  agent?: string;
  ticket_id?: string;
  draft?: string;
  stopping?: boolean;
  stream?: string;
  from_port?: "headless" | "tmux";
  to_port?: "headless" | "tmux";
}

export interface OfficeSnapshot {
  office: string;
  lead?: string | null;
  revision: number;
  actions: OfficeAction[];
  agents: OfficeAgent[];
  hire_models?: Record<string, string[]>;
  turns: OfficeTurn[];
  cursor: string;
}

export interface OfficeHistoryTurn {
  role: "user" | "assistant";
  content: string;
}

export interface OfficeHistoryResponse {
  turns: OfficeHistoryTurn[];
  source: "context" | "gateway";
  has_more: boolean;
  next_cursor: string | null;
}

export interface ConversationMessage {
  from: string;
  to: string;
  ts: string;
  stream_id: string;
  correlation_id: string | null;
  in_reply_to: string | null;
  text: string;
  kind?: "Attachment";
  attachments?: AttachmentRef[];
  attachment_error?: string | null;
}

export interface AttachmentRef {
  attachment_id: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
  direction: "in" | "out";
}

export interface ConversationsResponse {
  messages: ConversationMessage[];
  next_cursor: string | null;
  has_more: boolean;
}

export interface DeliveryCustody {
  state:
    | "queued"
    | "delivering"
    | "delivered"
    | "failed"
    | "unresolved"
    | "partial"
    | "unknown";
  confirmation: null | "pending" | "unverified";
  reason?: "drain_timeout" | "invalid_state" | "host_error" | null;
}

export interface OfficeAlert {
  kind: string;
  agent: string | null;
  cluster?: string | null;
  reason?: string | null;
  ts: string;
  alert_id: string | null;
  cursor?: string | null;
  since?: string | null;
  stream_id?: string | null;
  unconsumed_s?: number | null;
  ticket?: string | null;
  doing_age_s?: number | null;
  no_activity_s?: number | null;
  no_output_s?: number | null;
  last_activity_kind?: string | null;
  last_activity_tool?: string | null;
  account?: string | null;
  cli?: string | null;
  status?: string | null;
  expires_ts?: string | null;
}

export interface AlertsResponse {
  alerts: OfficeAlert[];
}

export interface TicketNote {
  text: string;
  ts: string;
}

export interface BoardTicket {
  id: string;
  status: string;
  title: string;
  description: string;
  priority: string | null;
  notes: TicketNote[];
  outcome?: string | null;
  created_ts?: string | null;
  started_ts?: string | null;
  done_ts?: string | null;
  updated_ts?: string | null;
}

export interface AgentBoard {
  agent: string;
  todo: BoardTicket[];
  doing: BoardTicket[];
  hold: BoardTicket[];
  done: BoardTicket[];
}

export interface BoardResponse {
  agents: AgentBoard[];
}

export interface CoopItem {
  id: string;
  participant: string;
  kinds: string[];
}

export interface CoopsResponse {
  coops: CoopItem[];
}

export interface CoopCreateResponse {
  id: string;
  participant: string;
  kinds: string[];
  token: string;
}

export interface ApiErrorInfo {
  code: string;
  message: string;
  turn_id?: string;
  ticket_id?: string;
}

export interface ToolStepItem {
  id: string;
  tool: string;
  state: "running" | "done";
  ts: string;
}

export interface LocalChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  text: string;
  ts: string;
  turnId?: string;
  streamId?: string;
  phase?: string;
  tools?: ToolStepItem[];
  stopping?: boolean;
  uncertain?: boolean;
  attachments?: AttachmentRef[];
  attachment_error?: string | null;
}

export type OfficeView =
  | "overview"
  | "chat"
  | "conversations"
  | "board"
  | "alerts"
  | "admin-agents"
  | "admin-coops"
  | "settings";

export type OfficeTheme = "system" | "dark" | "light";
