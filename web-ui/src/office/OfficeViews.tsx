/* Clean-room Office Views: Overview, Conversations, Per-Agent Ticket Board, Alerts & Deliveries, Settings */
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
import { agentMood, providerColorHint } from "./OfficeChatView";
import type {
  AgentBoard,
  BoardTicket,
  ConversationMessage,
  DeliveryCustody,
  OfficeAgent,
  OfficeAlert,
  OfficeSnapshot,
  OfficeTheme,
  OfficeTurn,
} from "./types";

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
    <div class="off-modal-backdrop" role="dialog" aria-modal="true">
      <div class="off-modal-card">
        <div class="off-modal-head">
          <div class="off-modal-title">{props.title}</div>
          <Show when={props.badge}>
            <span
              class={
                "off-mpill " +
                (props.badgeTone === "danger"
                  ? "is-failed"
                  : props.badgeTone === "warn"
                    ? "is-hold"
                    : "is-neutral")
              }
            >
              {props.badge}
            </span>
          </Show>
        </div>
        <div class="off-modal-body">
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
        </div>
        <div class="off-modal-foot">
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
        </div>
      </div>
    </div>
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
                          style="pill"
                          size="sm"
                          mood={agentMood(ag, null)}
                          provider={providerColorHint(ag.name)}
                        />
                        <div class="off-min-0">
                          <div class="off-agent-card-title">
                            <span>{ag.name}</span>
                            <Show when={isLead()}>
                              <span class="off-lead-tag">Lead</span>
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
                        <span class="off-mono off-dim-sm">
                          {ag.presence.last_activity || ag.presence.since || "active"}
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
                          <span class="off-mono off-dim-sm">{msg.ts}</span>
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
                          <strong>{al.agent || "office"}</strong>
                          <span class="off-mono off-dim-sm">{al.ts}</span>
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
                        <span class="off-msg-ts">{th.latest.ts}</span>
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
                    </div>

                    <Show when={th.messages.length > 1}>
                      <For each={th.messages.slice(1)}>
                        {(reply) => (
                          <div class="off-thread-reply">
                            <strong>{reply.from}:</strong> {reply.text}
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

/* ---- 3. Per-Agent Ticket Board + Capability-Gated Mutations ---- */
export function BoardView(props: {
  snapshot: OfficeSnapshot;
  boards: AgentBoard[];
  selectedAgent: string;
  polledAgo: string;
  refreshing: boolean;
  canWrite: boolean;
  isMobile: boolean;
  onSelectAgent: (agent: string) => void;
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
  const [selectedTicketId, setSelectedTicketId] = createSignal<string | null>(null);
  const [showCreate, setShowCreate] = createSignal(false);
  const [createTitle, setCreateTitle] = createSignal("");
  const [createDesc, setCreateDesc] = createSignal("");
  const [createPrio, setCreatePrio] = createSignal("");
  const [createRev, setCreateRev] = createSignal(0);

  const [pendingAction, setPendingAction] = createSignal<null | {
    action: "note" | "hold" | "cancel" | "reopen";
    ticket: BoardTicket;
    capturedRev: number;
  }>(null);
  const [actionText, setActionText] = createSignal("");
  const [reopenTodo, setReopenTodo] = createSignal(true);
  const [mutating, setMutating] = createSignal(false);

  const currentBoard = createMemo<AgentBoard>(() => {
    const found = props.boards.find((b) => b.agent === props.selectedAgent);
    return (
      found || {
        agent: props.selectedAgent,
        todo: [],
        doing: [],
        hold: [],
        done: [],
      }
    );
  });

  const allTickets = createMemo(() => {
    const b = currentBoard();
    return [
      ...b.doing.map((t) => ({ lane: "doing", ticket: t })),
      ...b.hold.map((t) => ({ lane: "hold", ticket: t })),
      ...b.todo.map((t) => ({ lane: "todo", ticket: t })),
      ...b.done.map((t) => ({ lane: "done", ticket: t })),
    ];
  });

  const selectedEntry = createMemo(() => {
    const id = selectedTicketId();
    const list = allTickets();
    if (!id) return props.isMobile ? null : list[0] || null;
    return list.find((e) => e.ticket.id === id) || null;
  });

  function openCreate() {
    setCreateTitle("");
    setCreateDesc("");
    setCreatePrio("");
    setCreateRev(props.snapshot.revision);
    setShowCreate(true);
  }

  async function submitCreate() {
    setMutating(true);
    const ok = await props.onCreateTicket(
      props.selectedAgent,
      createTitle(),
      createDesc(),
      createPrio(),
      createRev(),
    );
    setMutating(false);
    if (ok) setShowCreate(false);
  }

  function startAction(action: "note" | "hold" | "cancel" | "reopen", ticket: BoardTicket) {
    setActionText("");
    setReopenTodo(true);
    setPendingAction({ action, ticket, capturedRev: props.snapshot.revision });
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
      props.selectedAgent,
      pa.ticket.id,
      pa.action,
      extra,
      pa.capturedRev,
    );
    setMutating(false);
    if (ok) setPendingAction(null);
  }

  const lanes: Array<{ key: "todo" | "doing" | "hold" | "done"; label: string }> = [
    { key: "todo", label: "todo" },
    { key: "doing", label: "doing" },
    { key: "hold", label: "hold" },
    { key: "done", label: "done" },
  ];

  return (
    <div class="off-stage-col">
      <header class="off-toolbar">
        <div class="off-tb-left">
          <div class="off-tb-title-wrap">
            <div class="off-tb-title">
              <span>Ticket Board</span>
              <span class="off-mpill is-neutral">Per-agent board</span>
            </div>
            <Show when={!props.isMobile}>
              <div class="off-tb-subtitle">
                No board SSE events in h-mesh · press R or click Refresh · no shared backlog
              </div>
            </Show>
          </div>
        </div>
        <div class="off-tb-right">
          <span class="off-mpill is-neutral">
            <Clock size={11} />
            <span>{props.polledAgo}</span>
          </span>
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
              <span>New ticket</span>
            </button>
          </Show>
        </div>
      </header>

      <div class="off-stage-body off-rel">
        <div class="off-stage-scroll">
          <div class="off-board-controls">
            <div class="off-agent-switcher">
              <For each={props.snapshot.agents}>
                {(ag) => {
                  const b = () => props.boards.find((x) => x.agent === ag.name);
                  const cnt = () =>
                    b()
                      ? (b()!.todo.length + b()!.doing.length + b()!.hold.length + b()!.done.length)
                      : 0;
                  return (
                    <button
                      type="button"
                      class={
                        "off-agent-sw-btn " +
                        (props.selectedAgent === ag.name ? "is-active" : "")
                      }
                      onClick={() => {
                        props.onSelectAgent(ag.name);
                        setSelectedTicketId(null);
                      }}
                    >
                      <span>{ag.name}</span>
                      <span class="off-mpill is-neutral">{cnt()}</span>
                    </button>
                  );
                }}
              </For>
            </div>
            <Show when={!props.isMobile}>
              <span class="off-muted-sm">
                Viewing <strong>{props.selectedAgent}</strong>’s board · No cross-agent reassign
              </span>
            </Show>
          </div>

          <div class="off-board-lanes">
            <For each={lanes}>
              {(lane) => {
                const items = () => currentBoard()[lane.key];
                return (
                  <div class="off-lane-col">
                    <div class="off-lane-head">
                      <span class={"off-mpill is-" + lane.key}>{lane.label}</span>
                      <span class="off-mono off-dim-sm">{items().length}</span>
                    </div>
                    <Show
                      when={items().length > 0}
                      fallback={<div class="off-lane-empty">Empty</div>}
                    >
                      <For each={items()}>
                        {(t) => (
                          <button
                            type="button"
                            class={
                              "off-ticket-card " +
                              (selectedEntry()?.ticket.id === t.id ? "is-selected " : "") +
                              (lane.key === "hold" ? "is-hold" : "")
                            }
                            onClick={() => setSelectedTicketId(t.id)}
                          >
                            <div class="off-ticket-id-row">
                              <span class="off-mono">#{t.id.slice(0, 8)}</span>
                              <Show when={t.priority}>
                                <span>{t.priority}</span>
                              </Show>
                            </div>
                            <div class="off-ticket-title">{t.title}</div>
                            <Show when={t.description}>
                              <div class="off-ticket-preview">
                                {t.description.slice(0, 96)}
                              </div>
                            </Show>
                            <Show when={t.notes.length > 0}>
                              <div class="off-ticket-tags">
                                <span class="off-mpill is-neutral">
                                  {t.notes.length}{" "}
                                  {t.notes.length === 1 ? "note" : "notes"}
                                </span>
                              </div>
                            </Show>
                          </button>
                        )}
                      </For>
                    </Show>
                  </div>
                );
              }}
            </For>
          </div>
        </div>

        <Show when={selectedEntry()}>
          {(entry) => (
            <aside class="off-inspector-col off-board-detail">
              <div class="off-insp-tabs">
                <div class="off-insp-tab is-active">Ticket Detail</div>
                <Show when={props.isMobile}>
                  <button
                    type="button"
                    class="off-btn off-btn-xs"
                    onClick={() => setSelectedTicketId(null)}
                  >
                    <X size={13} />
                  </button>
                </Show>
              </div>
              <div class="off-insp-scroll">
                <div class="off-insp-card">
                  <div class="off-insp-card-head">
                    <span class="off-mono">#{entry().ticket.id.slice(0, 12)}</span>
                    <span class={"off-mpill is-" + entry().lane}>
                      {entry().ticket.status || entry().lane}
                    </span>
                  </div>
                  <div class="off-detail-title">{entry().ticket.title}</div>
                  <div class="off-detail-desc">{entry().ticket.description}</div>
                  <div class="off-kv-list">
                    <div class="off-kv-row">
                      <span class="off-kv-k">Board owner</span>
                      <span class="off-kv-v">{props.selectedAgent} (per-agent)</span>
                    </div>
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
                          <div class="off-mono off-dim-sm">{n.ts}</div>
                          <div>{n.text}</div>
                        </div>
                      )}
                    </For>
                  </Show>
                </div>

                <Show when={props.canWrite}>
                  <div class="off-insp-card">
                    <div class="off-insp-card-head">
                      <span>Ticket Actions</span>
                      <span class="off-mpill is-neutral">confirmed</span>
                    </div>
                    <div class="off-action-grid">
                      <button
                        type="button"
                        class="off-btn"
                        onClick={() => startAction("note", entry().ticket)}
                      >
                        Add note
                      </button>
                      <Show when={entry().lane !== "hold" && entry().lane !== "done"}>
                        <button
                          type="button"
                          class="off-btn"
                          onClick={() => startAction("hold", entry().ticket)}
                        >
                          Hold
                        </button>
                      </Show>
                      <Show when={entry().lane === "done" || entry().lane === "hold"}>
                        <button
                          type="button"
                          class="off-btn is-active"
                          onClick={() => startAction("reopen", entry().ticket)}
                        >
                          Reopen
                        </button>
                      </Show>
                      <Show when={entry().lane !== "done"}>
                        <button
                          type="button"
                          class="off-btn off-btn-danger-soft"
                          onClick={() => startAction("cancel", entry().ticket)}
                        >
                          Cancel ticket
                        </button>
                      </Show>
                    </div>
                  </div>
                </Show>
              </div>
            </aside>
          )}
        </Show>

        {/* Create Ticket Confirmation Modal */}
        <Show when={showCreate()}>
          <ConfirmModal
            title={`New ticket on ${props.selectedAgent}’s board`}
            badge="Queued create"
            revision={props.snapshot.revision}
            capturedRevision={createRev()}
            summary={`Creates a new ticket directly on ${props.selectedAgent}’s per-agent board. Queued creates are never auto-retried; inspect the board after submitting.`}
            confirmLabel="Confirm & create"
            busy={mutating()}
            confirmDisabled={!createTitle().trim() || !createDesc().trim()}
            onCancel={() => setShowCreate(false)}
            onConfirm={submitCreate}
          >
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
              badge={props.selectedAgent}
              badgeTone={pa().action === "cancel" ? "danger" : "neutral"}
              danger={pa().action === "cancel"}
              revision={props.snapshot.revision}
              capturedRevision={pa().capturedRev}
              summary={`Target: ${pa().ticket.title} (on ${props.selectedAgent}’s board).`}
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

function formatAlertAge(isoTs: string): string {
  if (!isoTs) return "";
  const ms = Date.parse(isoTs);
  if (Number.isNaN(ms)) return isoTs;
  const diffS = Math.max(0, Math.floor((Date.now() - ms) / 1000));
  if (diffS < 60) return `${diffS}s ago`;
  if (diffS < 3600) return `${Math.floor(diffS / 60)}m ago`;
  if (diffS < 86400) return `${Math.floor(diffS / 3600)}h ago`;
  return `${Math.floor(diffS / 86400)}d ago`;
}

function formatAlertSentence(al: OfficeAlert): string {
  if (al.kind === "credential") {
    const target = [al.cli, al.account].filter(Boolean).join("/") || "account";
    const status = al.status || "attention";
    const exp =
      al.expires_ts && al.expires_ts.length >= 16
        ? ` at ${al.expires_ts.slice(11, 16)} UTC`
        : "";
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

  // stalled
  const ticketPart = al.ticket ? `ticket ${al.ticket}` : "active ticket";
  const idleDur = formatDurationMinutes(al.no_activity_s ?? al.doing_age_s);
  const toolPart = al.last_activity_tool
    ? ` (last tool: ${al.last_activity_tool})`
    : "";
  return idleDur
    ? `${who}: ${ticketPart} has had no activity for ${idleDur}${toolPart}`
    : `${who}: ${ticketPart} stalled${toolPart}`;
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
                        (al.kind === "credential" && !isRecoveredCred()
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
                                : al.kind === "credential"
                                  ? "is-failed"
                                  : "is-stalled")
                            }
                          >
                            {al.kind}
                          </span>
                          <strong>{formatAlertSentence(al)}</strong>
                        </div>
                        <div class="off-mini-head off-alert-sub">
                          <span class="off-mono off-dim-sm">
                            {formatAlertAge(al.ts) || al.ts}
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
