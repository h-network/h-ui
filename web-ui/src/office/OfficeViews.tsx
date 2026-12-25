/* Clean-room Office Views: Overview, Conversations, Ticket Board (All + Per-Agent), Alerts & Deliveries, Settings */
import { For, Show, createEffect, createMemo, createSignal } from "solid-js";
import {
  Clock,
  Lock,
  Plus,
  RefreshCw,
  Search,
  X,
} from "lucide-solid";
import { AgentAvatar } from "../components/AgentAvatar";
import { AttachmentRows } from "../components/AttachmentRows";
import { ModalDialog } from "../shared/ModalDialog";
import { Pill } from "../shared/Pill";
import {
  formatLocalTimestamp,
  formatTooltipTimestamp,
} from "../lib/historyTime";
import { agentMood, providerColorHint } from "./OfficeChatView";
import type {
  AgentBoard,
  AttachmentRef,
  BoardTicket,
  ConversationMessage,
  DeliveryCustody,
  OfficeAgent,
  OfficeAlert,
  OfficeSnapshot,
  OfficeTheme,
  OfficeTurn,
} from "./types";

export const BOARD_ALL_TAB = "__all__";
export type BoardLane = "todo" | "doing" | "hold" | "done";

export interface MergedBoardTicket {
  agent: string;
  lane: BoardLane;
  ticket: BoardTicket;
}

export function agentDotClass(agentName: string): string {
  const hint = providerColorHint(agentName);
  if (hint === "claude") return "off-adot-claude";
  if (hint === "codex") return "off-adot-codex";
  if (hint === "agy") return "off-adot-agy";
  return "off-adot-grok";
}

export function ticketDoneOutcome(ticket: BoardTicket): string {
  const raw = (ticket.outcome || ticket.status || "").trim().toLowerCase();
  if (raw === "completed" || raw === "passed" || raw === "failed" || raw === "cancelled") {
    return raw;
  }
  return "done";
}

function latestNoteTs(ticket: BoardTicket): string | null {
  if (!ticket.notes || ticket.notes.length === 0) return null;
  for (let i = ticket.notes.length - 1; i >= 0; i -= 1) {
    if (ticket.notes[i]?.ts) return ticket.notes[i].ts;
  }
  return null;
}

export function ticketAnchorTs(
  ticket: BoardTicket,
  lane: BoardLane,
  agent?: OfficeAgent,
): string | null {
  if (lane === "doing") {
    return (
      ticket.started_ts ||
      ticket.updated_ts ||
      ticket.created_ts ||
      latestNoteTs(ticket) ||
      agent?.presence.since ||
      null
    );
  }
  if (lane === "done") {
    return (
      ticket.done_ts ||
      ticket.updated_ts ||
      latestNoteTs(ticket) ||
      ticket.created_ts ||
      null
    );
  }
  return (
    ticket.updated_ts ||
    latestNoteTs(ticket) ||
    ticket.created_ts ||
    null
  );
}

export function formatRelativeAge(ts?: string | null): string {
  if (!ts) return "";
  const ms = Date.parse(ts);
  if (!Number.isFinite(ms)) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() - ms) / 1000));
  if (diffSec < 60) return diffSec < 10 ? "now" : `${diffSec}s`;
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 48) return `${hrs}h`;
  const days = Math.floor(hrs / 24);
  return `${days}d`;
}

/* ---- Compact Tickets Summary (Shared between Desktop & Mobile Office Overview) ---- */
export function TicketsSummaryCard(props: {
  snapshot: OfficeSnapshot;
  leadName: string | null;
  boards: AgentBoard[];
  boardPolledAgo: string;
  isMobile?: boolean;
  onOpenBoard: (agentTab: string, ticketRef?: { agent: string; id: string }) => void;
}) {
  const boardByAgent = createMemo(() => {
    const map = new Map<string, AgentBoard>();
    for (const b of props.boards) {
      map.set(b.agent, b);
    }
    return map;
  });

  const agentRows = createMemo(() =>
    props.snapshot.agents.map((ag) => {
      const b = boardByAgent().get(ag.name);
      return {
        agent: ag,
        todo: b?.todo.length || 0,
        doing: b?.doing.length || 0,
        hold: b?.hold.length || 0,
        done: b?.done.length || 0,
      };
    }),
  );

  const doingList = createMemo(() => {
    const out: Array<{ agent: OfficeAgent; ticket: BoardTicket; age: string }> = [];
    for (const ag of props.snapshot.agents) {
      const b = boardByAgent().get(ag.name);
      if (!b) continue;
      for (const t of b.doing) {
        out.push({
          agent: ag,
          ticket: t,
          age: formatRelativeAge(ticketAnchorTs(t, "doing", ag)),
        });
      }
    }
    return out;
  });

  const lastFiveDone = createMemo(() => {
    const all: Array<{
      agent: OfficeAgent;
      ticket: BoardTicket;
      outcome: string;
      age: string;
      sortMs: number;
      seq: number;
    }> = [];
    let seq = 0;
    for (const ag of props.snapshot.agents) {
      const b = boardByAgent().get(ag.name);
      if (!b) continue;
      for (const t of b.done) {
        const ts = ticketAnchorTs(t, "done", ag);
        const parsed = ts ? Date.parse(ts) : NaN;
        all.push({
          agent: ag,
          ticket: t,
          outcome: ticketDoneOutcome(t),
          age: formatRelativeAge(ts),
          sortMs: Number.isFinite(parsed) ? parsed : 0,
          seq: seq++,
        });
      }
    }
    all.sort((a, b) => (b.sortMs !== a.sortMs ? b.sortMs - a.sortMs : b.seq - a.seq));
    return all.slice(0, 5);
  });

  return (
    <div id="overview-tickets-summary" class="off-panel-card off-tickets-summary">
      <div class="off-section-bar">
        <div class="off-min-0">
          <div class="off-section-h">Tickets Summary</div>
          <div class="off-muted-sm">
            Per-agent lane counts · doing now · last 5 done · {props.boardPolledAgo}
          </div>
        </div>
        <button
          type="button"
          class="off-btn off-btn-xs"
          onClick={() => props.onOpenBoard(BOARD_ALL_TAB)}
        >
          Open All Board →
        </button>
      </div>

      <div class="off-ts-matrix-wrap">
        <table class="off-ts-matrix">
          <thead>
            <tr>
              <th>Colleague</th>
              <th>todo</th>
              <th>doing</th>
              <th>hold</th>
              <th>done</th>
            </tr>
          </thead>
          <tbody>
            <For each={agentRows()}>
              {(row) => (
                <tr
                  class="off-ts-matrix-row"
                  onClick={() => props.onOpenBoard(row.agent.name)}
                >
                  <td>
                    <span class="off-inline-flex">
                      <span
                        class={`off-adot ${agentDotClass(row.agent.name)}`}
                        aria-hidden="true"
                      />
                      <strong>{row.agent.name}</strong>
                      <Show when={row.agent.name === props.leadName}>
                        <Pill surface="matte" tone="vio" size="xs">
                          Lead
                        </Pill>
                      </Show>
                    </span>
                  </td>
                  <td>
                    <span class={"off-mpill " + (row.todo > 0 ? "is-todo" : "is-neutral")}>
                      {row.todo}
                    </span>
                  </td>
                  <td>
                    <span class={"off-mpill " + (row.doing > 0 ? "is-doing" : "is-neutral")}>
                      {row.doing}
                    </span>
                  </td>
                  <td>
                    <span class={"off-mpill " + (row.hold > 0 ? "is-hold" : "is-neutral")}>
                      {row.hold}
                    </span>
                  </td>
                  <td>
                    <span class={"off-mpill " + (row.done > 0 ? "is-done" : "is-neutral")}>
                      {row.done}
                    </span>
                  </td>
                </tr>
              )}
            </For>
          </tbody>
        </table>
      </div>

      <div class="off-ts-cols">
        <div class="off-ts-subpanel">
          <div class="off-ts-subhead">
            <span>Doing Now</span>
            <span class={"off-mpill " + (doingList().length > 0 ? "is-doing" : "is-neutral")}>
              {doingList().length} active
            </span>
          </div>
          <Show
            when={doingList().length > 0}
            fallback={<div class="off-muted-copy">No tickets in doing right now.</div>}
          >
            <div class="off-ts-list">
              <For each={doingList()}>
                {(item) => (
                  <button
                    type="button"
                    class="off-ts-row-btn"
                    onClick={() =>
                      props.onOpenBoard(BOARD_ALL_TAB, {
                        agent: item.agent.name,
                        id: item.ticket.id,
                      })
                    }
                  >
                    <span class="off-ts-row-left">
                      <span class="off-mpill is-neutral off-assignee-pill">
                        <span
                          class={`off-adot ${agentDotClass(item.agent.name)}`}
                          aria-hidden="true"
                        />
                        <span>{item.agent.name}</span>
                      </span>
                      <span class="off-ts-row-title">{item.ticket.title}</span>
                    </span>
                    <span class="off-mono off-dim-sm off-ts-age">
                      {item.age || "active"}
                    </span>
                  </button>
                )}
              </For>
            </div>
          </Show>
        </div>

        <div class="off-ts-subpanel">
          <div class="off-ts-subhead">
            <span>Last 5 Done</span>
            <span class="off-mono off-dim-sm">newest first</span>
          </div>
          <Show
            when={lastFiveDone().length > 0}
            fallback={<div class="off-muted-copy">No completed tickets loaded yet.</div>}
          >
            <div class="off-ts-list">
              <For each={lastFiveDone()}>
                {(item) => (
                  <button
                    type="button"
                    class="off-ts-row-btn"
                    onClick={() =>
                      props.onOpenBoard(BOARD_ALL_TAB, {
                        agent: item.agent.name,
                        id: item.ticket.id,
                      })
                    }
                  >
                    <span class="off-ts-row-left">
                      <span class="off-mpill is-neutral off-assignee-pill">
                        <span
                          class={`off-adot ${agentDotClass(item.agent.name)}`}
                          aria-hidden="true"
                        />
                        <span>{item.agent.name}</span>
                      </span>
                      <span class="off-ts-row-title">{item.ticket.title}</span>
                    </span>
                    <span class={"off-mpill is-outcome-" + item.outcome}>
                      {item.outcome}
                    </span>
                  </button>
                )}
              </For>
            </div>
          </Show>
        </div>
      </div>
    </div>
  );
}

/* ---- Shared Revision-Bound Confirmation Dialog ---- */
export function ConfirmModal(props: {
  title: string;
  badge?: string;
  badgeTone?: "neutral" | "warn" | "danger";
  revision: number;
  capturedRevision: number;
  summary: string;
  danger?: boolean;
  confirmLabel: string;
  busy?: boolean;
  children?: any;
  confirmDisabled?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const revisionStale = createMemo(() => props.revision !== props.capturedRevision);
  return (
    <ModalDialog
      title={props.title}
      badge={props.badge}
      badgeTone={props.badgeTone || "neutral"}
      onClose={() => props.onCancel()}
      footer={
        <>
          <button type="button" class="off-btn" onClick={() => props.onCancel()}>
            Cancel
          </button>
          <button
            type="button"
            class={props.danger ? "off-btn off-btn-danger" : "off-btn is-primary"}
            disabled={props.busy || revisionStale() || props.confirmDisabled}
            onClick={() => props.onConfirm()}
          >
            {props.busy ? "Working…" : props.confirmLabel}
          </button>
        </>
      }
    >
      <div class={props.danger ? "off-callout-danger" : "off-callout-info"}>
        {props.summary}
      </div>
      {props.children}
      <Show when={revisionStale()}>
        <div class="off-callout-warn">
          Office revision changed ({props.capturedRevision} → {props.revision}).
          Close and review the refreshed state before confirming.
        </div>
      </Show>
      <div class="off-mono off-dim-line">
        Bound to snapshot revision #{props.capturedRevision} · one-shot action, never auto-retried
      </div>
    </ModalDialog>
  );
}

/* ---- 1. Overview View ---- */
export function OverviewView(props: {
  snapshot: OfficeSnapshot;
  leadName: string | null;
  boards: AgentBoard[];
  conversations: ConversationMessage[];
  alerts: OfficeAlert[];
  boardPolledAgo: string;
  onOpenChat: (agent: string) => void;
  onOpenBoard: (agentTab: string, ticketRef?: { agent: string; id: string }) => void;
  onOpenAlerts: () => void;
  onOpenConversations: () => void;
}) {
  const workingCount = createMemo(
    () => props.snapshot.agents.filter((a) => a.presence.state === "working").length,
  );
  const activeTickets = createMemo(() =>
    props.boards.reduce((acc, b) => acc + b.doing.length + b.hold.length, 0),
  );
  const holdTickets = createMemo(() =>
    props.boards.reduce((acc, b) => acc + b.hold.length, 0),
  );

  function firstTicket(agentName: string): { lane: string; ticket: BoardTicket } | null {
    const b = props.boards.find((x) => x.agent === agentName);
    if (!b) return null;
    if (b.doing[0]) return { lane: "doing", ticket: b.doing[0] };
    if (b.hold[0]) return { lane: "hold", ticket: b.hold[0] };
    if (b.todo[0]) return { lane: "todo", ticket: b.todo[0] };
    return null;
  }

  return (
    <div class="off-stage-col">
      <header class="off-toolbar">
        <div class="off-tb-left">
          <div class="off-tb-title-wrap">
            <div class="off-tb-title">
              <span>Office Overview</span>
              <span class="off-mpill is-idle">
                <span class="off-dot-sm dot-idle" />
                Stream synced
              </span>
            </div>
            <div class="off-tb-subtitle">
              {props.snapshot.office} · rev #{props.snapshot.revision} ·{" "}
              {props.leadName ? `default landing = ${props.leadName}` : "select a colleague"}
            </div>
          </div>
        </div>
        <div class="off-tb-right">
          <button
            type="button"
            class="off-btn"
            onClick={() => props.onOpenBoard(BOARD_ALL_TAB)}
          >
            Ticket Board →
          </button>
          <Show when={props.leadName}>
            {(lead) => (
              <button
                type="button"
                class="off-btn is-primary"
                onClick={() => props.onOpenChat(lead())}
              >
                Open {lead()} chat
              </button>
            )}
          </Show>
        </div>
      </header>

      <div class="off-stage-body">
        <div class="off-stage-scroll">
          <div class="off-overview-wrap">
            <div class="off-kpi-strip">
              <div class="off-kpi-card">
                <div class="off-kpi-label">Colleagues</div>
                <div class="off-kpi-val">
                  <span>{props.snapshot.agents.length}</span>
                  <span class="off-mpill is-working">{workingCount()} working</span>
                </div>
                <div class="off-kpi-foot">
                  {props.snapshot.agents.map((a) => a.name).join(", ") || "None"}
                </div>
              </div>
              <div class="off-kpi-card">
                <div class="off-kpi-label">Active Tickets</div>
                <div class="off-kpi-val">
                  <span>{activeTickets()}</span>
                  <Show when={holdTickets() > 0}>
                    <span class="off-mpill is-hold">{holdTickets()} on hold</span>
                  </Show>
                </div>
                <div class="off-kpi-foot">
                  Per-agent boards · {props.boardPolledAgo}
                </div>
              </div>
              <div class="off-kpi-card">
                <div class="off-kpi-label">Watchdog Alerts</div>
                <div class="off-kpi-val">
                  <span>{props.alerts.length}</span>
                  <span
                    class={
                      "off-mpill " +
                      (props.alerts.length > 0 ? "is-stalled" : "is-idle")
                    }
                  >
                    {props.alerts.length > 0 ? "attention" : "clear"}
                  </span>
                </div>
                <div class="off-kpi-foot">Streamed live over SSE</div>
              </div>
              <div class="off-kpi-card">
                <div class="off-kpi-label">Observed Turns</div>
                <div class="off-kpi-val">
                  <span>{props.snapshot.turns.length}</span>
                  <span class="off-mpill is-neutral">rev #{props.snapshot.revision}</span>
                </div>
                <div class="off-kpi-foot">Owned writes &amp; sends</div>
              </div>
            </div>

            <TicketsSummaryCard
              snapshot={props.snapshot}
              leadName={props.leadName}
              boards={props.boards}
              boardPolledAgo={props.boardPolledAgo}
              onOpenBoard={props.onOpenBoard}
            />

            <div class="off-section-bar">
              <div class="off-section-h">Colleagues</div>
              <span class="off-muted-sm">
                Click any colleague to open direct chat · Config is read-only in h-mesh
              </span>
            </div>

            <div class="off-agent-grid">
              <For each={props.snapshot.agents}>
                {(ag) => {
                  const isLead = () => ag.name === props.leadName;
                  const ft = createMemo(() => firstTicket(ag.name));
                  const stateLabel = () =>
                    ag.paused ? "paused" : ag.presence.state;
                  const pillTone = () =>
                    ag.paused
                      ? "is-paused"
                      : ag.presence.state === "working"
                        ? "is-working"
                        : ag.presence.state === "idle"
                          ? "is-idle"
                          : "is-neutral";
                  return (
                    <div
                      class={
                        "off-agent-card " + (ag.paused ? "is-warn-border" : "")
                      }
                    >
                      <div class="off-agent-card-top">
                        <AgentAvatar
                          size="sm"
                          mood={agentMood(ag, null)}
                          provider={providerColorHint(ag.name)}
                        />
                        <div class="off-min-0">
                          <div class="off-agent-card-title">
                            <span>{ag.name}</span>
                            <Show when={isLead()}>
                              <Pill surface="matte" tone="vio" size="xs">
                                Lead
                              </Pill>
                            </Show>
                          </div>
                          <div class="off-mono off-agent-card-sub">
                            {ag.port_type}
                            {ag.delivery_unverified ? " · unverified" : ""}
                          </div>
                        </div>
                        <span class={"off-mpill off-ml-auto " + pillTone()}>
                          {stateLabel()}
                        </span>
                      </div>

                      <Show when={ft()}>
                        {(entry) => (
                          <div class="off-agent-ticket-box">
                            <div class="off-agent-ticket-label">
                              <span class="off-mono">
                                {entry().lane} · {entry().ticket.id.slice(0, 8)}
                              </span>
                              <span
                                class={"off-mpill is-" + entry().lane}
                              >
                                {entry().lane}
                              </span>
                            </div>
                            <div class="off-agent-ticket-title">
                              {entry().ticket.title}
                            </div>
                          </div>
                        )}
                      </Show>

                      <div class="off-agent-card-actions">
                        <span
                          class="off-mono off-dim-sm"
                          title={formatTooltipTimestamp(
                            ag.presence.last_activity || ag.presence.since,
                          )}
                        >
                          {formatLocalTimestamp(
                            ag.presence.last_activity || ag.presence.since,
                          ) || "active"}
                        </span>
                        <button
                          type="button"
                          class={"off-btn " + (isLead() ? "is-active" : "")}
                          onClick={() => props.onOpenChat(ag.name)}
                        >
                          Open chat →
                        </button>
                      </div>
                    </div>
                  );
                }}
              </For>
            </div>

            <div class="off-two-col">
              <div class="off-panel-card">
                <div class="off-section-bar">
                  <div class="off-section-h">Recent Feed Messages</div>
                  <button
                    type="button"
                    class="off-btn off-btn-xs"
                    onClick={() => props.onOpenConversations()}
                  >
                    Open Conversations →
                  </button>
                </div>
                <Show
                  when={props.conversations.length > 0}
                  fallback={
                    <div class="off-muted-copy">
                      No office-wide messages loaded yet.
                    </div>
                  }
                >
                  <For each={props.conversations.slice(-3).reverse()}>
                    {(msg) => (
                      <div class="off-mini-row">
                        <div class="off-mini-head">
                          <strong>
                            {msg.from} → {msg.to}
                          </strong>
                          <span
                            class="off-mono off-dim-sm"
                            title={formatTooltipTimestamp(msg.ts)}
                          >
                            {formatLocalTimestamp(msg.ts)}
                          </span>
                        </div>
                        <div class="off-mini-text">{msg.text.slice(0, 160)}</div>
                      </div>
                    )}
                  </For>
                </Show>
              </div>

              <div class="off-panel-card">
                <div class="off-section-bar">
                  <div class="off-section-h">Watchdog Alerts</div>
                  <button
                    type="button"
                    class="off-btn off-btn-xs"
                    onClick={() => props.onOpenAlerts()}
                  >
                    Open Alerts →
                  </button>
                </div>
                <Show
                  when={props.alerts.length > 0}
                  fallback={
                    <div class="off-muted-copy">No active watchdog alerts.</div>
                  }
                >
                  <For each={props.alerts.slice(0, 3)}>
                    {(al) => (
                      <div class="off-mini-row">
                        <div class="off-mini-head">
                          <span class="off-mpill is-stalled">{al.kind}</span>
                          <strong>{al.agent || al.cluster || "office"}</strong>
                          <span
                            class="off-mono off-dim-sm"
                            title={formatTooltipTimestamp(al.ts)}
                          >
                            {formatLocalTimestamp(al.ts)}
                          </span>
                        </div>
                      </div>
                    )}
                  </For>
                </Show>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ---- 2. Conversations Feed View (Client-Grouped, Loaded Messages Only, Delivery Lookup) ---- */
interface ThreadGroup {
  key: string;
  label: string;
  participants: string;
  messages: ConversationMessage[];
  latest: ConversationMessage;
}

export function ConversationsView(props: {
  messages: ConversationMessage[];
  loading: boolean;
  hasMore: boolean;
  canDelivery: boolean;
  deliveryCache: Record<string, DeliveryCustody>;
  isMobile: boolean;
  onLoadOlder: () => void;
  onLookupStream: (streamId: string) => void;
  onDownloadAttachment: (item: AttachmentRef) => Promise<"downloaded" | "missing" | "failed">;
  onOpenChat: (agent: string) => void;
}) {
  const [filter, setFilter] = createSignal("");
  const [selectedKey, setSelectedKey] = createSignal<string | null>(null);
  const [lookupId, setLookupId] = createSignal("");

  const threads = createMemo<ThreadGroup[]>(() => {
    const q = filter().trim().toLowerCase();
    const filtered = q
      ? props.messages.filter(
          (m) =>
            m.from.toLowerCase().includes(q) ||
            m.to.toLowerCase().includes(q) ||
            m.text.toLowerCase().includes(q) ||
            Boolean(m.attachments?.some((item) => item.filename.toLowerCase().includes(q))) ||
            m.stream_id.toLowerCase().includes(q) ||
            (m.correlation_id || "").toLowerCase().includes(q),
        )
      : props.messages;

    const byKey = new Map<string, ConversationMessage[]>();
    for (const msg of filtered) {
      const pair = [msg.from, msg.to].sort().join(" ↔ ");
      const key = msg.correlation_id
        ? `${pair}::${msg.correlation_id}`
        : msg.in_reply_to
          ? `${pair}::${msg.in_reply_to}`
          : `${pair}::${msg.stream_id}`;
      const list = byKey.get(key) || [];
      list.push(msg);
      byKey.set(key, list);
    }

    const out: ThreadGroup[] = [];
    for (const [key, list] of byKey.entries()) {
      const latest = list[list.length - 1];
      const pairLabel =
        latest.to === "all"
          ? `${latest.from} → all (broadcast)`
          : `${latest.from} ↔ ${latest.to}`;
      out.push({
        key,
        label: pairLabel,
        participants: pairLabel,
        messages: list,
        latest,
      });
    }
    return out.reverse();
  });

  const selectedThread = createMemo(() => {
    const list = threads();
    if (list.length === 0) return null;
    const k = selectedKey();
    return list.find((t) => t.key === k) || list[0];
  });

  createEffect(() => {
    const sel = selectedThread();
    if (sel && !lookupId()) {
      setLookupId(sel.latest.stream_id);
    }
  });

  const activeCustody = createMemo(() => {
    const id = lookupId().trim();
    return id ? props.deliveryCache[id] || null : null;
  });

  return (
    <div class="off-stage-col">
      <header class="off-toolbar">
        <div class="off-tb-left">
          <div class="off-tb-title-wrap">
            <div class="off-tb-title">
              <span>Conversations</span>
              <span class="off-mpill is-neutral">Client-grouped</span>
            </div>
            <Show when={!props.isMobile}>
              <div class="off-tb-subtitle">
                Participant pair + in_reply_to / correlation_id · No named rooms or read receipts
              </div>
            </Show>
          </div>
        </div>
        <div class="off-tb-right">
          <span class="off-mpill is-hold">
            Loaded messages only ({props.messages.length})
          </span>
          <button
            type="button"
            class="off-btn"
            disabled={props.loading}
            onClick={() => props.onLoadOlder()}
          >
            {props.loading ? "Loading…" : "Load older"}
          </button>
        </div>
      </header>

      <div class="off-stage-body">
        <div class="off-stage-scroll">
          <div class="off-scope-banner">
            <div class="off-search-box">
              <Search size={13} />
              <input
                type="text"
                class="off-search-input"
                placeholder="Filter loaded messages only (agent, text, correlation_id)…"
                value={filter()}
                onInput={(e) => setFilter(e.currentTarget.value)}
              />
            </div>
            <span class="off-muted-sm">
              {threads().length} {threads().length === 1 ? "thread" : "threads"}
            </span>
          </div>

          <Show
            when={threads().length > 0}
            fallback={
              <div class="off-panel-card off-muted-copy">
                No conversations match the loaded messages filter.
              </div>
            }
          >
            <For each={threads()}>
              {(th) => {
                const cust = () => props.deliveryCache[th.latest.stream_id];
                const isSel = () => selectedThread()?.key === th.key;
                return (
                  <div
                    class={"off-thread-card " + (isSel() ? "is-selected" : "")}
                    onClick={() => {
                      setSelectedKey(th.key);
                      setLookupId(th.latest.stream_id);
                    }}
                  >
                    <div class="off-thread-head">
                      <div class="off-thread-participants">
                        <strong>{th.label}</strong>
                        <span class="off-mpill is-neutral">
                          {th.messages.length}{" "}
                          {th.messages.length === 1 ? "msg" : "msgs"}
                        </span>
                      </div>
                      <div class="off-inline-flex">
                        <Show when={cust()}>
                          {(c) => (
                            <span class={"off-mpill is-" + c().state}>
                              {c().state}
                            </span>
                          )}
                        </Show>
                        <Show when={props.canDelivery}>
                          <button
                            type="button"
                            class="off-btn off-btn-xs"
                            onClick={(e) => {
                              e.stopPropagation();
                              setLookupId(th.latest.stream_id);
                              props.onLookupStream(th.latest.stream_id);
                            }}
                          >
                            Lookup custody
                          </button>
                        </Show>
                        <span
                          class="off-msg-ts"
                          title={formatTooltipTimestamp(th.latest.ts)}
                        >
                          {formatLocalTimestamp(th.latest.ts)}
                        </span>
                      </div>
                    </div>

                    <div class="off-thread-meta">
                      <span class="off-mono">
                        stream: {th.latest.stream_id.slice(0, 12)}
                      </span>
                      <Show when={th.latest.correlation_id}>
                        <span class="off-mono">
                          · corr: {th.latest.correlation_id?.slice(0, 12)}
                        </span>
                      </Show>
                      <Show when={th.latest.in_reply_to}>
                        <span class="off-mono">
                          · reply_to: {th.latest.in_reply_to?.slice(0, 12)}
                        </span>
                      </Show>
                    </div>

                    <div class="off-thread-excerpt">
                      <strong>{th.messages[0].from}:</strong> {th.messages[0].text}
                      <AttachmentRows items={th.messages[0].attachments} direction={th.messages[0].to === "api" ? "in" : "out"}
                        onDownload={(item) => void props.onDownloadAttachment(item)} />
                      <Show when={props.canDelivery}>
                        <div class="off-inline-flex">
                          <Show when={props.deliveryCache[th.messages[0].stream_id]}>
                            {(custody) => <span class={"off-mpill is-" + custody().state}>{custody().state}</span>}
                          </Show>
                          <button type="button" class="off-btn off-btn-xs" onClick={(event) => {
                            event.stopPropagation(); props.onLookupStream(th.messages[0].stream_id);
                          }}>Check delivery</button>
                        </div>
                      </Show>
                      <Show when={th.messages[0].attachment_error}><div class="turn-callout attachment-error-callout">
                        <span aria-hidden="true">⚠</span><strong>attachment_error:</strong><span>{th.messages[0].attachment_error}</span></div></Show>
                    </div>

                    <Show when={th.messages.length > 1}>
                      <For each={th.messages.slice(1)}>
                        {(reply) => (
                          <div class="off-thread-reply">
                            <strong>{reply.from}:</strong> {reply.text}
                            <AttachmentRows items={reply.attachments} direction={reply.to === "api" ? "in" : "out"}
                              onDownload={(item) => void props.onDownloadAttachment(item)} />
                            <Show when={props.canDelivery}>
                              <div class="off-inline-flex">
                                <Show when={props.deliveryCache[reply.stream_id]}>
                                  {(custody) => <span class={"off-mpill is-" + custody().state}>{custody().state}</span>}
                                </Show>
                                <button type="button" class="off-btn off-btn-xs" onClick={(event) => {
                                  event.stopPropagation(); props.onLookupStream(reply.stream_id);
                                }}>Check delivery</button>
                              </div>
                            </Show>
                            <Show when={reply.attachment_error}><div class="turn-callout attachment-error-callout">
                              <span aria-hidden="true">⚠</span><strong>attachment_error:</strong><span>{reply.attachment_error}</span></div></Show>
                          </div>
                        )}
                      </For>
                    </Show>
                  </div>
                );
              }}
            </For>
          </Show>

          <div class="off-center-row">
            <button
              type="button"
              class="off-btn"
              disabled={props.loading}
              onClick={() => props.onLoadOlder()}
            >
              {props.loading
                ? "Loading…"
                : props.hasMore
                  ? "Load older messages"
                  : "Check for more messages"}
            </button>
          </div>
        </div>

        <Show when={!props.isMobile && props.canDelivery}>
          <aside class="off-inspector-col">
            <div class="off-insp-tabs">
              <div class="off-insp-tab is-active">Delivery Custody Lookup</div>
            </div>
            <div class="off-insp-scroll">
              <div class="off-insp-card">
                <div class="off-insp-card-head">
                  <span>Stream ID Lookup</span>
                  <span class="off-mpill is-neutral">read-only</span>
                </div>
                <div class="off-lookup-row">
                  <input
                    type="text"
                    class="off-form-input off-mono"
                    placeholder="32-hex stream_id"
                    value={lookupId()}
                    onInput={(e) => setLookupId(e.currentTarget.value)}
                  />
                  <button
                    type="button"
                    class="off-btn is-primary"
                    disabled={!lookupId().trim()}
                    onClick={() => props.onLookupStream(lookupId().trim())}
                  >
                    Lookup
                  </button>
                </div>
                <Show
                  when={activeCustody()}
                  fallback={
                    <div class="off-muted-copy">
                      Select a loaded message and click Lookup to inspect journaled
                      switch custody. No read receipts.
                    </div>
                  }
                >
                  {(c) => (
                    <div class="off-kv-list">
                      <div class="off-kv-row">
                        <span class="off-kv-k">State</span>
                        <span class={"off-mpill is-" + c().state}>{c().state}</span>
                      </div>
                      <div class="off-kv-row">
                        <span class="off-kv-k">Confirmation</span>
                        <span class="off-kv-v">{c().confirmation || "none"}</span>
                      </div>
                    </div>
                  )}
                </Show>
              </div>
              <div class="off-insp-card">
                <div class="off-insp-card-head">
                  <span>Feed Guardrail</span>
                </div>
                <div class="off-muted-copy">
                  Office feed previews are separate from private direct chat. Reply
                  references here are unverified; custody does not imply a reply.
                </div>
              </div>
            </div>
          </aside>
        </Show>
      </div>
    </div>
  );
}

/* ---- 3. Ticket Board (Merged 'All' Overview Tab + Per-Agent Tabs + Capability-Gated Mutations) ---- */
export function BoardView(props: {
  snapshot: OfficeSnapshot;
  boards: AgentBoard[];
  selectedAgent: string;
  initialTicketRef?: { agent: string; id: string } | null;
  polledAgo: string;
  refreshing: boolean;
  canWrite: boolean;
  isMobile: boolean;
  onSelectAgent: (agent: string) => void;
  onClearInitialTicketRef?: () => void;
  onRefresh: () => void;
  onCreateTicket: (
    agent: string,
    title: string,
    description: string,
    priority: string,
    capturedRev: number,
  ) => Promise<boolean>;
  onMutateTicket: (
    agent: string,
    ticketId: string,
    action: "note" | "hold" | "cancel" | "reopen",
    extra: { text?: string; reason?: string; todo?: boolean },
    capturedRev: number,
  ) => Promise<boolean>;
}) {
  const [selectedRef, setSelectedRef] = createSignal<{ agent: string; id: string } | null>(null);
  const [searchQuery, setSearchQuery] = createSignal("");
  const [agentFilter, setAgentFilter] = createSignal<string | null>(null);
  const [stateFilter, setStateFilter] = createSignal<BoardLane | null>(null);

  const [showCreate, setShowCreate] = createSignal(false);
  const [createAgent, setCreateAgent] = createSignal("");
  const [createTitle, setCreateTitle] = createSignal("");
  const [createDesc, setCreateDesc] = createSignal("");
  const [createPrio, setCreatePrio] = createSignal("");
  const [createRev, setCreateRev] = createSignal(0);

  const [pendingAction, setPendingAction] = createSignal<null | {
    agent: string;
    action: "note" | "hold" | "cancel" | "reopen";
    ticket: BoardTicket;
    capturedRev: number;
  }>(null);
  const [actionText, setActionText] = createSignal("");
  const [reopenTodo, setReopenTodo] = createSignal(true);
  const [mutating, setMutating] = createSignal(false);

  const isAllTab = createMemo(() => props.selectedAgent === BOARD_ALL_TAB);
  const activeColleagueChip = createMemo<string | null>(() =>
    isAllTab() ? agentFilter() : props.selectedAgent,
  );

  createEffect(() => {
    if (!isAllTab()) {
      setAgentFilter(null);
    }
  });

  createEffect(() => {
    const ref = props.initialTicketRef;
    if (ref) {
      setSelectedRef(ref);
      props.onClearInitialTicketRef?.();
    }
  });

  const agentMap = createMemo(() => {
    const map = new Map<string, OfficeAgent>();
    for (const ag of props.snapshot.agents) {
      map.set(ag.name, ag);
    }
    return map;
  });

  const totalAllCount = createMemo(() =>
    props.boards.reduce(
      (sum, b) => sum + b.todo.length + b.doing.length + b.hold.length + b.done.length,
      0,
    ),
  );

  const lanes: Array<{ key: BoardLane; label: string }> = [
    { key: "todo", label: "todo" },
    { key: "doing", label: "doing" },
    { key: "hold", label: "hold" },
    { key: "done", label: "done" },
  ];

  const sourceBoards = createMemo<AgentBoard[]>(() => {
    if (!isAllTab()) {
      const found = props.boards.find((b) => b.agent === props.selectedAgent);
      return found
        ? [found]
        : [{ agent: props.selectedAgent, todo: [], doing: [], hold: [], done: [] }];
    }
    const af = agentFilter();
    if (af) {
      const found = props.boards.find((b) => b.agent === af);
      return found ? [found] : [];
    }
    // Preserve roster order first, then any remaining boards
    const byAgent = new Map(props.boards.map((b) => [b.agent, b]));
    const ordered: AgentBoard[] = [];
    for (const ag of props.snapshot.agents) {
      const b = byAgent.get(ag.name);
      if (b) {
        ordered.push(b);
        byAgent.delete(ag.name);
      }
    }
    for (const rest of byAgent.values()) {
      ordered.push(rest);
    }
    return ordered;
  });

  function matchesSearch(entry: MergedBoardTicket, q: string): boolean {
    if (!q) return true;
    const t = entry.ticket;
    if (t.title.toLowerCase().includes(q)) return true;
    if (t.id.toLowerCase().includes(q)) return true;
    if (entry.agent.toLowerCase().includes(q)) return true;
    if (t.description.toLowerCase().includes(q)) return true;
    if ((t.priority || "").toLowerCase().includes(q)) return true;
    if (ticketDoneOutcome(t).includes(q)) return true;
    return t.notes.some((n) => n.text.toLowerCase().includes(q));
  }

  const mergedByLane = createMemo<Record<BoardLane, MergedBoardTicket[]>>(() => {
    const q = searchQuery().trim().toLowerCase();
    const out: Record<BoardLane, MergedBoardTicket[]> = {
      todo: [],
      doing: [],
      hold: [],
      done: [],
    };
    for (const b of sourceBoards()) {
      for (const lane of ["todo", "doing", "hold", "done"] as BoardLane[]) {
        for (const t of b[lane]) {
          const item: MergedBoardTicket = { agent: b.agent, lane, ticket: t };
          if (matchesSearch(item, q)) {
            out[lane].push(item);
          }
        }
      }
    }
    return out;
  });

  const visibleLanes = createMemo(() => {
    const sf = stateFilter();
    return sf ? lanes.filter((l) => l.key === sf) : lanes;
  });

  const flatVisibleTickets = createMemo<MergedBoardTicket[]>(() => {
    const byLane = mergedByLane();
    const order: BoardLane[] = ["doing", "hold", "todo", "done"];
    const sf = stateFilter();
    const out: MergedBoardTicket[] = [];
    for (const lane of order) {
      if (sf && lane !== sf) continue;
      out.push(...byLane[lane]);
    }
    return out;
  });

  const selectedEntry = createMemo<MergedBoardTicket | null>(() => {
    const ref = selectedRef();
    const list = flatVisibleTickets();
    if (!ref) return props.isMobile ? null : list[0] || null;
    const exact = list.find((e) => e.ticket.id === ref.id && e.agent === ref.agent);
    if (exact) return exact;
    // Also check unfiltered boards in case user clicked from Overview while a filter was set
    for (const b of props.boards) {
      if (b.agent !== ref.agent) continue;
      for (const lane of ["doing", "hold", "todo", "done"] as BoardLane[]) {
        const hit = b[lane].find((t) => t.id === ref.id);
        if (hit) return { agent: b.agent, lane, ticket: hit };
      }
    }
    return null;
  });

  function openCreate() {
    const target = isAllTab()
      ? agentFilter() || props.snapshot.agents[0]?.name || ""
      : props.selectedAgent;
    setCreateAgent(target);
    setCreateTitle("");
    setCreateDesc("");
    setCreatePrio("");
    setCreateRev(props.snapshot.revision);
    setShowCreate(true);
  }

  async function submitCreate() {
    const target = createAgent() || props.snapshot.agents[0]?.name || "";
    if (!target) return;
    setMutating(true);
    const ok = await props.onCreateTicket(
      target,
      createTitle(),
      createDesc(),
      createPrio(),
      createRev(),
    );
    setMutating(false);
    if (ok) setShowCreate(false);
  }

  function startAction(
    agent: string,
    action: "note" | "hold" | "cancel" | "reopen",
    ticket: BoardTicket,
  ) {
    setActionText("");
    setReopenTodo(true);
    setPendingAction({ agent, action, ticket, capturedRev: props.snapshot.revision });
  }

  async function submitAction() {
    const pa = pendingAction();
    if (!pa) return;
    setMutating(true);
    const extra =
      pa.action === "note"
        ? { text: actionText() }
        : pa.action === "hold" || pa.action === "cancel"
          ? { reason: actionText() }
          : { todo: reopenTodo() };
    const ok = await props.onMutateTicket(
      pa.agent,
      pa.ticket.id,
      pa.action,
      extra,
      pa.capturedRev,
    );
    setMutating(false);
    if (ok) setPendingAction(null);
  }

  return (
    <div class="off-stage-col">
      <header class="off-toolbar">
        <div class="off-tb-left">
          <div class="off-tb-title-wrap">
            <div class="off-tb-title">
              <span>Ticket Board</span>
              <Show when={!props.isMobile}>
                <span class="off-mpill is-doing">
                  {isAllTab() ? "All colleagues" : `${props.selectedAgent}’s board`}
                </span>
              </Show>
            </div>
            <Show when={!props.isMobile}>
              <div class="off-tb-subtitle">
                Press R or click Refresh · writes stay per-agent
              </div>
            </Show>
          </div>
        </div>
        <div class="off-tb-right">
          <Show when={!props.isMobile}>
            <span class="off-mpill is-neutral">
              <Clock size={11} />
              <span>{props.polledAgo}</span>
            </span>
          </Show>
          <button
            type="button"
            class="off-btn"
            disabled={props.refreshing}
            onClick={() => props.onRefresh()}
          >
            <RefreshCw size={13} />
            <span>{props.refreshing ? "Refreshing…" : "Refresh"}</span>
          </button>
          <Show when={props.canWrite}>
            <button
              type="button"
              class="off-btn is-primary"
              onClick={openCreate}
            >
              <Plus size={13} />
              <span>{props.isMobile ? "New" : "New ticket"}</span>
            </button>
          </Show>
        </div>
      </header>

      <div class="off-stage-body off-rel">
        <div class="off-stage-scroll">
          <div class="off-board-controls">
            <div class="off-agent-switcher" role="tablist" aria-label="Ticket board view">
              <button
                id="board-tab-all"
                type="button"
                role="tab"
                aria-selected={isAllTab()}
                class={"off-agent-sw-btn " + (isAllTab() ? "is-active" : "")}
                onClick={() => {
                  props.onSelectAgent(BOARD_ALL_TAB);
                  setAgentFilter(null);
                  setSelectedRef(null);
                }}
              >
                <span>All</span>
                <span class={"off-mpill " + (isAllTab() ? "is-doing" : "is-neutral")}>
                  {totalAllCount()}
                </span>
              </button>
              <For each={props.snapshot.agents}>
                {(ag) => {
                  const b = () => props.boards.find((x) => x.agent === ag.name);
                  const cnt = () =>
                    b()
                      ? b()!.todo.length + b()!.doing.length + b()!.hold.length + b()!.done.length
                      : 0;
                  return (
                    <button
                      type="button"
                      role="tab"
                      aria-selected={props.selectedAgent === ag.name}
                      class={
                        "off-agent-sw-btn " +
                        (props.selectedAgent === ag.name ? "is-active" : "")
                      }
                      onClick={() => {
                        props.onSelectAgent(ag.name);
                        setAgentFilter(null);
                        setSelectedRef(null);
                      }}
                    >
                      <span
                        class={`off-adot ${agentDotClass(ag.name)}`}
                        aria-hidden="true"
                      />
                      <span>{ag.name}</span>
                      <span
                        class={
                          "off-mpill " +
                          (props.selectedAgent === ag.name ? "is-doing" : "is-neutral")
                        }
                      >
                        {cnt()}
                      </span>
                    </button>
                  );
                }}
              </For>
            </div>
            <Show when={props.isMobile}>
              <span class="off-mpill is-neutral">
                <Clock size={11} />
                <span>{props.polledAgo}</span>
              </span>
            </Show>
          </div>

          {/* Search & Filter Chips Bar */}
          <div id="board-filter-bar" class="off-board-filter-bar">
            <div class="off-search-box off-board-search">
              <Search size={13} aria-hidden="true" />
              <input
                id="board-search-input"
                type="text"
                class="off-search-input"
                placeholder="Search loaded tickets (title, id, assignee, note)…"
                aria-label="Search loaded tickets"
                value={searchQuery()}
                onInput={(e) => setSearchQuery(e.currentTarget.value)}
              />
              <Show when={searchQuery().length > 0}>
                <button
                  type="button"
                  class="off-search-clear"
                  aria-label="Clear ticket search"
                  onClick={() => setSearchQuery("")}
                >
                  <X size={12} />
                </button>
              </Show>
            </div>

            <div class="off-filter-group" role="group" aria-label="Filter by colleague">
              <button
                type="button"
                aria-pressed={activeColleagueChip() === null}
                class={"off-fchip " + (activeColleagueChip() === null ? "is-active" : "")}
                onClick={() => {
                  if (isAllTab()) {
                    setAgentFilter(null);
                  } else {
                    setAgentFilter(null);
                    setSelectedRef(null);
                    props.onSelectAgent(BOARD_ALL_TAB);
                  }
                }}
              >
                All agents
              </button>
              <For each={props.snapshot.agents}>
                {(ag) => (
                  <button
                    type="button"
                    aria-pressed={activeColleagueChip() === ag.name}
                    class={
                      "off-fchip " + (activeColleagueChip() === ag.name ? "is-active" : "")
                    }
                    onClick={() => {
                      if (isAllTab()) {
                        setAgentFilter((cur) => (cur === ag.name ? null : ag.name));
                      } else if (props.selectedAgent !== ag.name) {
                        setAgentFilter(null);
                        setSelectedRef(null);
                        props.onSelectAgent(ag.name);
                      }
                    }}
                  >
                    <span
                      class={`off-adot ${agentDotClass(ag.name)}`}
                      aria-hidden="true"
                    />
                    <span>{ag.name}</span>
                  </button>
                )}
              </For>
            </div>

            <div class="off-filter-group" role="group" aria-label="Filter by state">
              <button
                type="button"
                class={"off-fchip " + (stateFilter() === null ? "is-active" : "")}
                onClick={() => setStateFilter(null)}
              >
                All states
              </button>
              <For each={lanes}>
                {(lane) => (
                  <button
                    type="button"
                    class={"off-fchip " + (stateFilter() === lane.key ? "is-active" : "")}
                    onClick={() =>
                      setStateFilter((cur) => (cur === lane.key ? null : lane.key))
                    }
                  >
                    <span>{lane.label}</span>
                    <span class="off-mono off-dim-sm">
                      {mergedByLane()[lane.key].length}
                    </span>
                  </button>
                )}
              </For>
            </div>
          </div>

          <div
            class={
              "off-board-lanes " +
              (visibleLanes().length === 1 ? "is-single-lane" : "")
            }
          >
            <For each={visibleLanes()}>
              {(lane) => {
                const items = () => mergedByLane()[lane.key];
                return (
                  <div class="off-lane-col" data-lane={lane.key}>
                    <div class="off-lane-head">
                      <span class={"off-mpill is-" + lane.key}>{lane.label}</span>
                      <span class="off-mono off-dim-sm">{items().length}</span>
                    </div>
                    <Show
                      when={items().length > 0}
                      fallback={<div class="off-lane-empty">No matching tickets</div>}
                    >
                      <For each={items()}>
                        {(item) => {
                          const age = () =>
                            formatRelativeAge(
                              ticketAnchorTs(
                                item.ticket,
                                lane.key,
                                agentMap().get(item.agent),
                              ),
                            );
                          const outcome = () =>
                            lane.key === "done" ? ticketDoneOutcome(item.ticket) : null;
                          const isSelected = () =>
                            selectedEntry()?.ticket.id === item.ticket.id &&
                            selectedEntry()?.agent === item.agent;
                          return (
                            <button
                              type="button"
                              class={
                                "off-ticket-card " +
                                (isSelected() ? "is-selected " : "") +
                                (lane.key === "hold" ? "is-hold" : "")
                              }
                              onClick={() =>
                                setSelectedRef({ agent: item.agent, id: item.ticket.id })
                              }
                            >
                              <div class="off-ticket-top-row">
                                <span class="off-mpill is-neutral off-assignee-pill">
                                  <span
                                    class={`off-adot ${agentDotClass(item.agent)}`}
                                    aria-hidden="true"
                                  />
                                  <span>{item.agent}</span>
                                </span>
                                <span class="off-mono off-dim-sm">
                                  {age() || `#${item.ticket.id.slice(0, 6)}`}
                                </span>
                              </div>
                              <div class="off-ticket-title">{item.ticket.title}</div>
                              <div class="off-ticket-foot">
                                <span class="off-mono">#{item.ticket.id.slice(0, 8)}</span>
                                <span class="off-ticket-tags">
                                  <Show when={outcome()}>
                                    {(o) => (
                                      <span class={"off-mpill is-outcome-" + o()}>
                                        {o()}
                                      </span>
                                    )}
                                  </Show>
                                  <Show when={item.ticket.priority}>
                                    <span class="off-mpill is-neutral">
                                      {item.ticket.priority}
                                    </span>
                                  </Show>
                                  <Show when={item.ticket.notes.length > 0}>
                                    <span class="off-mpill is-neutral">
                                      {item.ticket.notes.length}{" "}
                                      {item.ticket.notes.length === 1 ? "note" : "notes"}
                                    </span>
                                  </Show>
                                </span>
                              </div>
                            </button>
                          );
                        }}
                      </For>
                    </Show>
                  </div>
                );
              }}
            </For>
          </div>
        </div>

        <Show when={selectedEntry()}>
          {(entry) => {
            const detailAge = () =>
              formatRelativeAge(
                ticketAnchorTs(
                  entry().ticket,
                  entry().lane,
                  agentMap().get(entry().agent),
                ),
              );
            const detailOutcome = () =>
              entry().lane === "done" ? ticketDoneOutcome(entry().ticket) : null;
            return (
              <aside class="off-inspector-col off-board-detail">
                <div class="off-insp-tabs">
                  <div class="off-insp-tab is-active">Ticket Detail</div>
                  <Show when={props.isMobile}>
                    <button
                      type="button"
                      class="off-btn off-btn-xs"
                      onClick={() => setSelectedRef(null)}
                    >
                      <X size={13} />
                    </button>
                  </Show>
                </div>
                <div class="off-insp-scroll">
                  <div class="off-insp-card">
                    <div class="off-insp-card-head">
                      <span class="off-mono">#{entry().ticket.id.slice(0, 12)}</span>
                      <span
                        class={
                          "off-mpill " +
                          (detailOutcome()
                            ? "is-outcome-" + detailOutcome()
                            : "is-" + entry().lane)
                        }
                      >
                        {detailOutcome() || entry().ticket.status || entry().lane}
                      </span>
                    </div>
                    <div class="off-detail-title">{entry().ticket.title}</div>
                    <div class="off-detail-desc">{entry().ticket.description}</div>
                    <div class="off-kv-list">
                      <div class="off-kv-row">
                        <span class="off-kv-k">Board owner</span>
                        <span class="off-kv-v off-inline-flex">
                          <span
                            class={`off-adot ${agentDotClass(entry().agent)}`}
                            aria-hidden="true"
                          />
                          <span>{entry().agent} (per-agent)</span>
                        </span>
                      </div>
                      <Show when={detailAge()}>
                        <div class="off-kv-row">
                          <span class="off-kv-k">Age</span>
                          <span class="off-kv-v off-mono">{detailAge()}</span>
                        </div>
                      </Show>
                      <Show when={entry().ticket.priority}>
                        <div class="off-kv-row">
                          <span class="off-kv-k">Priority</span>
                          <span class="off-kv-v">{entry().ticket.priority}</span>
                        </div>
                      </Show>
                    </div>
                  </div>

                  <div class="off-insp-card">
                    <div class="off-insp-card-head">
                      <span>Progress Notes</span>
                      <span class="off-mono">{entry().ticket.notes.length}</span>
                    </div>
                    <Show
                      when={entry().ticket.notes.length > 0}
                      fallback={<div class="off-muted-copy">No notes yet.</div>}
                    >
                      <For each={entry().ticket.notes}>
                        {(n) => (
                          <div class="off-note-item">
                            <div
                              class="off-mono off-dim-sm"
                              title={formatTooltipTimestamp(n.ts)}
                            >
                              {formatLocalTimestamp(n.ts)}
                            </div>
                            <div>{n.text}</div>
                          </div>
                        )}
                      </For>
                    </Show>
                  </div>

                  <Show when={props.canWrite}>
                    <div class="off-insp-card">
                      <div class="off-insp-card-head">
                        <span>Actions ({entry().agent}’s board)</span>
                        <span class="off-mpill is-neutral">confirmed</span>
                      </div>
                      <div class="off-action-grid">
                        <button
                          type="button"
                          class="off-btn"
                          onClick={() =>
                            startAction(entry().agent, "note", entry().ticket)
                          }
                        >
                          Add note
                        </button>
                        <Show when={entry().lane !== "hold" && entry().lane !== "done"}>
                          <button
                            type="button"
                            class="off-btn"
                            onClick={() =>
                              startAction(entry().agent, "hold", entry().ticket)
                            }
                          >
                            Hold
                          </button>
                        </Show>
                        <Show when={entry().lane === "done" || entry().lane === "hold"}>
                          <button
                            type="button"
                            class="off-btn is-active"
                            onClick={() =>
                              startAction(entry().agent, "reopen", entry().ticket)
                            }
                          >
                            Reopen
                          </button>
                        </Show>
                        <Show when={entry().lane !== "done"}>
                          <button
                            type="button"
                            class="off-btn off-btn-danger-soft"
                            onClick={() =>
                              startAction(entry().agent, "cancel", entry().ticket)
                            }
                          >
                            Cancel ticket
                          </button>
                        </Show>
                      </div>
                    </div>
                  </Show>
                </div>
              </aside>
            );
          }}
        </Show>

        {/* Create Ticket Confirmation Modal */}
        <Show when={showCreate()}>
          <ConfirmModal
            title={`New ticket on ${createAgent() || "colleague"}’s board`}
            badge="Queued create"
            revision={props.snapshot.revision}
            capturedRevision={createRev()}
            summary={`Creates a new ticket directly on ${createAgent() || "the selected colleague"}’s per-agent board. Queued creates are never auto-retried; inspect the board after submitting.`}
            confirmLabel="Confirm & create"
            busy={mutating()}
            confirmDisabled={
              !createAgent() || !createTitle().trim() || !createDesc().trim()
            }
            onCancel={() => setShowCreate(false)}
            onConfirm={submitCreate}
          >
            <Show when={isAllTab()}>
              <div class="off-form-field">
                <label class="off-form-label" for="create-ticket-agent">
                  Colleague board
                </label>
                <select
                  id="create-ticket-agent"
                  class="off-form-input"
                  value={createAgent()}
                  onChange={(e) => setCreateAgent(e.currentTarget.value)}
                >
                  <For each={props.snapshot.agents}>
                    {(ag) => <option value={ag.name}>{ag.name}</option>}
                  </For>
                </select>
              </div>
            </Show>
            <div class="off-form-field">
              <label class="off-form-label">Title</label>
              <input
                type="text"
                class="off-form-input"
                placeholder="Add CSV export to the report script"
                value={createTitle()}
                onInput={(e) => setCreateTitle(e.currentTarget.value)}
              />
            </div>
            <div class="off-form-field">
              <label class="off-form-label">Description</label>
              <textarea
                class="off-form-textarea"
                rows={3}
                placeholder="Describe expected scope and verification…"
                value={createDesc()}
                onInput={(e) => setCreateDesc(e.currentTarget.value)}
              />
            </div>
            <div class="off-form-field">
              <label class="off-form-label">
                <span>Priority (optional, single line)</span>
              </label>
              <input
                type="text"
                class="off-form-input"
                placeholder="P1"
                value={createPrio()}
                onInput={(e) => setCreatePrio(e.currentTarget.value.replace(/[\r\n]/g, ""))}
              />
            </div>
          </ConfirmModal>
        </Show>

        {/* Ticket Mutation Confirmation Modal (note / hold / cancel / reopen) */}
        <Show when={pendingAction()}>
          {(pa) => (
            <ConfirmModal
              title={`${pa().action.toUpperCase()} ticket #${pa().ticket.id.slice(0, 8)}`}
              badge={pa().agent}
              badgeTone={pa().action === "cancel" ? "danger" : "neutral"}
              danger={pa().action === "cancel"}
              revision={props.snapshot.revision}
              capturedRevision={pa().capturedRev}
              summary={`Target: ${pa().ticket.title} (on ${pa().agent}’s board).`}
              confirmLabel={`Confirm ${pa().action}`}
              busy={mutating()}
              confirmDisabled={pa().action === "note" && !actionText().trim()}
              onCancel={() => setPendingAction(null)}
              onConfirm={submitAction}
            >
              <Show when={pa().action === "cancel" && pa().ticket.notes.length >= 50}>
                <div class="off-callout-warn">
                  Warning: this ticket already has {pa().ticket.notes.length} notes
                  (cap 50). A cancel reason may be silently dropped by h-mesh.
                </div>
              </Show>
              <Show when={pa().action === "note" || pa().action === "hold" || pa().action === "cancel"}>
                <div class="off-form-field">
                  <label class="off-form-label">
                    <span>
                      {pa().action === "note"
                        ? "Note text (required, max 2000 chars)"
                        : "Reason (optional, max 2000 chars)"}
                    </span>
                    <span class="off-mono off-dim-sm">{actionText().length}/2000</span>
                  </label>
                  <textarea
                    class="off-form-textarea"
                    rows={3}
                    maxLength={2000}
                    value={actionText()}
                    onInput={(e) => setActionText(e.currentTarget.value)}
                  />
                </div>
              </Show>
              <Show when={pa().action === "reopen"}>
                <label class="off-ack-row">
                  <input
                    type="checkbox"
                    checked={reopenTodo()}
                    onChange={(e) => setReopenTodo(e.currentTarget.checked)}
                  />
                  <span>Queue back to todo (uncheck to reopen directly into doing)</span>
                </label>
              </Show>
            </ConfirmModal>
          )}
        </Show>
      </div>
    </div>
  );
}

/* ---- 4. Watchdog Alerts & Read-Only Deliveries View ---- */
function formatDurationMinutes(seconds: number | null | undefined): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds < 0) {
    return "";
  }
  const mins = Math.max(1, Math.round(seconds / 60));
  return `${mins} min`;
}

function formatAlertSentence(al: OfficeAlert): string {
  if (al.kind === "credential") {
    const target = [al.cli, al.account].filter(Boolean).join("/") || "account";
    const status = al.status || "attention";
    const formattedExp = formatLocalTimestamp(al.expires_ts);
    const exp = formattedExp ? ` at ${formattedExp}` : "";
    if (status === "present") {
      return `Credential ${target} recovered (present)`;
    }
    return `Credential ${target} ${status}${exp}`;
  }

  const who = al.agent || "office";
  if (al.kind === "blocked") {
    const wait = formatDurationMinutes(al.unconsumed_s);
    return wait
      ? `${who}: message waiting ${wait}`
      : `${who}: message waiting for delivery confirmation`;
  }

  if (al.kind === "sandbox") {
    if (al.status === "ready") return "Sandbox ready again";
    const cluster = al.cluster ? ` for cluster ${al.cluster}` : "";
    const reason = al.reason ? ` (${al.reason})` : "";
    if (al.status === "unreachable") return `Sandbox unreachable${cluster}${reason}`;
    if (al.status === "unready") return `Sandbox not ready${cluster}${reason}`;
    return "Unrecognised alert kind sandbox";
  }

  if (al.kind === "stalled") {
    const ticketPart = al.ticket ? `ticket ${al.ticket}` : "active ticket";
    const idleDur = formatDurationMinutes(al.no_activity_s ?? al.doing_age_s);
    const toolPart = al.last_activity_tool
      ? ` (last tool: ${al.last_activity_tool})`
      : "";
    return idleDur
      ? `${who}: ${ticketPart} has had no activity for ${idleDur}${toolPart}`
      : `${who}: ${ticketPart} stalled${toolPart}`;
  }
  return `Unrecognised alert kind ${al.kind.slice(0, 64)}`;
}

export function AlertsView(props: {
  alerts: OfficeAlert[];
  agents: OfficeAgent[];
  turns: OfficeTurn[];
  canDelivery: boolean;
  deliveryCache: Record<string, DeliveryCustody>;
  onRefresh: () => void;
  onOpenChat: (agent: string) => void;
  onCheckTurnDelivery: (turnId: string) => void;
}) {
  return (
    <div class="off-stage-col">
      <header class="off-toolbar">
        <div class="off-tb-left">
          <div class="off-tb-title-wrap">
            <div class="off-tb-title">
              <span>Alerts &amp; Deliveries</span>
              <span class={"off-mpill " + (props.alerts.length > 0 ? "is-failed" : "is-idle")}>
                {props.alerts.length} {props.alerts.length === 1 ? "alert" : "alerts"}
              </span>
            </div>
            <div class="off-tb-subtitle">
              Watchdog alerts (blocked/stalled immutable — compare with live state) + read-only custody
            </div>
          </div>
        </div>
        <div class="off-tb-right">
          <button type="button" class="off-btn" onClick={() => props.onRefresh()}>
            <RefreshCw size={13} />
            <span>Resync</span>
          </button>
        </div>
      </header>

      <div class="off-stage-body">
        <div class="off-stage-scroll">
          <div class="off-overview-wrap">
            <div class="off-section-bar">
              <div class="off-section-h">Watchdog Alerts</div>
              <span class="off-muted-sm">
                blocked &amp; stalled have no cleared event; live agent state shown alongside
              </span>
            </div>

            <Show
              when={props.alerts.length > 0}
              fallback={
                <div class="off-panel-card off-muted-copy">
                  No active watchdog alerts in this office.
                </div>
              }
            >
              <For each={props.alerts}>
                {(al) => {
                  const liveAgent = () =>
                    al.kind !== "credential" && al.agent
                      ? props.agents.find((a) => a.name === al.agent) || null
                      : null;
                  const isRecoveredCred = () =>
                    al.kind === "credential" && al.status === "present";
                  return (
                    <div
                      class={
                        "off-alert-card " +
                        ((al.kind === "credential" && !isRecoveredCred()) ||
                        (al.kind === "sandbox" && al.status === "unreachable")
                          ? "is-critical"
                          : "")
                      }
                    >
                      <div class="off-min-0">
                        <div class="off-mini-head">
                          <span
                            class={
                              "off-mpill " +
                              (isRecoveredCred()
                                ? "is-idle"
                                : al.kind === "credential" || al.kind === "sandbox" && al.status === "unreachable"
                                  ? "is-failed"
                                  : al.kind === "sandbox" && al.status === "ready"
                                    ? "is-idle"
                                    : al.kind !== "blocked" && al.kind !== "stalled"
                                      ? "is-neutral"
                                  : "is-stalled")
                            }
                          >
                            {al.kind}
                          </span>
                          <strong>{formatAlertSentence(al)}</strong>
                        </div>
                        <div class="off-mini-head off-alert-sub">
                          <span
                            class="off-mono off-dim-sm"
                            title={formatTooltipTimestamp(al.ts)}
                          >
                            {formatLocalTimestamp(al.ts)}
                          </span>
                          <Show when={al.alert_id}>
                            <span class="off-mono off-dim-sm">
                              · id: {al.alert_id?.slice(0, 12)}
                            </span>
                          </Show>
                          <Show when={liveAgent()}>
                            {(ag) => (
                              <>
                                <span class="off-mpill is-neutral">
                                  live: {ag().paused ? "paused" : ag().presence.state}
                                </span>
                                <Show when={ag().delivery_unverified}>
                                  <span class="off-mpill is-stalled">
                                    delivery unverified
                                  </span>
                                </Show>
                              </>
                            )}
                          </Show>
                        </div>
                      </div>
                      <Show when={al.kind !== "credential" && al.agent}>
                        {(ag) => (
                          <button
                            type="button"
                            class="off-btn is-active"
                            onClick={() => props.onOpenChat(ag())}
                          >
                            Open {ag()} chat →
                          </button>
                        )}
                      </Show>
                    </div>
                  );
                }}
              </For>
            </Show>

            <div class="off-section-bar">
              <div class="off-section-h">Owned Turns &amp; Delivery Custody</div>
              <span class="off-mpill is-neutral">Read-only metadata · No replay</span>
            </div>

            <div class="off-panel-card off-table-card">
              <Show
                when={props.turns.length > 0}
                fallback={
                  <div class="off-muted-copy off-pad-12">
                    No owned sends or queued writes in this session yet.
                  </div>
                }
              >
                <table class="off-delivery-table">
                  <thead>
                    <tr>
                      <th>Turn ID</th>
                      <th>Op</th>
                      <th>Target</th>
                      <th>Phase</th>
                      <th>Custody</th>
                    </tr>
                  </thead>
                  <tbody>
                    <For each={props.turns}>
                      {(t) => {
                        const cust = () => props.deliveryCache[t.turn_id];
                        return (
                          <tr>
                            <td class="off-mono">{t.turn_id.slice(0, 12)}</td>
                            <td class="off-mono">{t.op}</td>
                            <td>{t.agent || "office"}</td>
                            <td>
                              <span
                                class={
                                  "off-mpill " +
                                  (t.phase === "answered"
                                    ? "is-delivered"
                                    : t.phase === "failed" || t.phase === "rejected"
                                      ? "is-failed"
                                      : t.phase === "admission_unknown"
                                        ? "is-stalled"
                                        : "is-working")
                                }
                              >
                                {t.phase}
                              </span>
                            </td>
                            <td>
                              <Show
                                when={cust()}
                                fallback={
                                  <Show when={props.canDelivery}>
                                    <button
                                      type="button"
                                      class="off-btn off-btn-xs"
                                      onClick={() => props.onCheckTurnDelivery(t.turn_id)}
                                    >
                                      Check custody
                                    </button>
                                  </Show>
                                }
                              >
                                {(c) => (
                                  <span class={"off-mpill is-" + c().state}>
                                    {c().state}
                                    {c().confirmation ? ` (${c().confirmation})` : ""}
                                  </span>
                                )}
                              </Show>
                            </td>
                          </tr>
                        );
                      }}
                    </For>
                  </tbody>
                </table>
              </Show>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ---- 5. Settings View (Includes Calm Non-Admin Note) ---- */
export function SettingsView(props: {
  snapshot: OfficeSnapshot;
  hasAdmin: boolean;
  theme: OfficeTheme;
  onSetTheme: (theme: OfficeTheme) => void;
  onSignOut: () => void;
}) {
  return (
    <div class="off-stage-col">
      <header class="off-toolbar">
        <div class="off-tb-left">
          <div class="off-tb-title-wrap">
            <div class="off-tb-title">
              <span>Settings</span>
              <span class="off-mpill is-neutral">
                {props.hasAdmin ? "Admin token" : "Standard operator token"}
              </span>
            </div>
            <div class="off-tb-subtitle">
              {props.snapshot.office} · /api/connections/office/
            </div>
          </div>
        </div>
        <div class="off-tb-right">
          <button
            type="button"
            class="off-btn off-btn-danger-soft"
            onClick={() => props.onSignOut()}
          >
            Sign out
          </button>
        </div>
      </header>

      <div class="off-stage-body">
        <div class="off-stage-scroll">
          <div class="off-settings-wrap">
            <div class="off-panel-card">
              <div class="off-section-bar">
                <div class="off-section-h">Connection &amp; Capabilities</div>
                <span class="off-mpill is-neutral">read-only</span>
              </div>
              <div class="off-kv-list">
                <div class="off-kv-row">
                  <span class="off-kv-k">Office</span>
                  <span class="off-kv-v">{props.snapshot.office}</span>
                </div>
                <div class="off-kv-row">
                  <span class="off-kv-k">Snapshot revision</span>
                  <span class="off-kv-v">#{props.snapshot.revision}</span>
                </div>
                <div class="off-kv-row">
                  <span class="off-kv-k">Granted actions</span>
                  <span class="off-kv-v">
                    {props.snapshot.actions.join(", ") || "none"}
                  </span>
                </div>
              </div>
            </div>

            <Show when={!props.hasAdmin}>
              <div class="off-panel-card">
                <div class="off-section-bar">
                  <div class="off-section-h off-inline-flex">
                    <Lock size={13} />
                    <span>Admin Actions</span>
                  </div>
                  <span class="off-mpill is-neutral">
                    Not available with this token
                  </span>
                </div>
                <div class="off-callout-info">
                  <strong>Not available with this token.</strong> Agent lifecycle
                  actions (Hire, Pause, Resume, Retire) and Coop token management
                  are hidden because this session token does not carry admin grants.
                  Daily office collaboration remains available.
                </div>
              </div>
            </Show>

            <div class="off-panel-card">
              <div class="off-section-bar">
                <div class="off-section-h">Appearance</div>
                <span class="off-mpill is-neutral">In-memory session only</span>
              </div>
              <div class="off-seg-row off-seg-narrow">
                {(["dark", "light", "system"] as OfficeTheme[]).map((t) => (
                  <button
                    type="button"
                    class={"off-seg-pill " + (props.theme === t ? "is-selected" : "")}
                    onClick={() => props.onSetTheme(t)}
                  >
                    {t[0].toUpperCase() + t.slice(1)}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
