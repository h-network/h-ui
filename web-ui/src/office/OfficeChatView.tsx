/* Clean-room Direct Chat View for a single h-mesh colleague */
import { For, Show, createEffect, createMemo, createSignal } from "solid-js";
import {
  ArrowDown,
  ArrowLeft,
  Check,
  Clock,
  Copy,
  Lock,
  PanelRight,
  Pause,
  Play,
} from "lucide-solid";
import { AgentAvatar, type AvatarMood } from "../components/AgentAvatar";
import { copyText } from "../lib/clipboard";
import type { ActivityStep, ExpandedBlockState } from "../lib/types";
import { ActivityBottle } from "../shared/ActivityBottle";
import { ActivityTimeline } from "../shared/ActivityTimeline";
import { ExpandedBlockModal } from "../shared/ExpandedBlockModal";
import { Pill } from "../shared/Pill";
import { RichContent } from "../shared/RichContent";
import type { SharedToastItem } from "../shared/ToastStack";
import {
  ComposerAttachSlot,
  IntegratedComposer,
} from "../components/IntegratedComposer";
import type {
  AgentBoard,
  DeliveryCustody,
  LocalChatMessage,
  OfficeAgent,
  OfficeTurn,
  ToolStepItem,
} from "./types";

export interface OfficeChatViewProps {
  agent: OfficeAgent;
  isLead: boolean;
  isMobile: boolean;
  messages: LocalChatMessage[];
  activeTurn: OfficeTurn | null;
  activeTools: ToolStepItem[];
  historyHasMore: boolean;
  historyLoading: boolean;
  historySource: "context" | "gateway" | null;
  historyStale: boolean;
  canDelivery: boolean;
  deliveryCache: Record<string, DeliveryCustody>;
  agentBoard: AgentBoard | null;
  inspectorOpen: boolean;
  sending: boolean;
  onToggleInspector: () => void;
  onMobileBack: () => void;
  onLoadOlderHistory: () => void;
  onReloadHistory: () => void;
  onSend: (text: string) => void;
  onStop: (turnId: string) => void;
  onCheckDelivery: (turnId: string) => void;
  onOpenBoard: () => void;
  onRequestPauseResume: (action: "pause" | "resume") => void;
  onToast?: (text: string, tone?: SharedToastItem["tone"]) => void;
}

export function agentMood(agent: OfficeAgent, activeTurn: OfficeTurn | null): AvatarMood {
  if (agent.paused) return "waiting";
  if (activeTurn && (activeTurn.phase === "admitted" || activeTurn.phase === "running" || activeTurn.phase === "pending")) {
    return "working";
  }
  if (agent.presence.state === "working") return "working";
  if (agent.presence.state === "idle") return "idle";
  return "waiting";
}

export function providerColorHint(agentName: string): string {
  const n = agentName.toLowerCase();
  if (n.includes("lead") || n.includes("pm") || n.includes("alice")) return "claude";
  if (n.includes("cod") || n.includes("dev") || n.includes("bob")) return "codex";
  if (n.includes("rev") || n.includes("qa")) return "agy";
  return "grok";
}

function toActivitySteps(tools: ToolStepItem[]): ActivityStep[] {
  return tools.map((t) => ({
    call_id: t.id,
    kind: "tool",
    name: t.tool,
    state: t.state === "done" ? "completed" : "running",
    updatedAt: t.ts || null,
  }));
}

export function OfficeChatView(props: OfficeChatViewProps) {
  const [draft, setDraft] = createSignal("");
  const [inspTab, setInspTab] = createSignal<"agent" | "history" | "tickets">("agent");
  const [attachOpen, setAttachOpen] = createSignal(false);
  const [scrolledUp, setScrolledUp] = createSignal(false);
  const [unseenCount, setUnseenCount] = createSignal(0);
  const [expandedBlock, setExpandedBlock] =
    createSignal<ExpandedBlockState | null>(null);
  const [openToolsMap, setOpenToolsMap] = createSignal<Record<string, boolean>>({});
  const [copiedMsgId, setCopiedMsgId] = createSignal<string | null>(null);
  let scrollEl: HTMLDivElement | undefined;

  const canSend = createMemo(
    () => !props.agent.paused && props.agent.actions.includes("send"),
  );
  const canStop = createMemo(() => {
    const t = props.activeTurn;
    return Boolean(
      t &&
        !t.stopping &&
        (t.phase === "admitted" || t.phase === "running") &&
        props.agent.actions.includes("stop"),
    );
  });
  const canPause = createMemo(() => props.agent.actions.includes("pause"));
  const canResume = createMemo(() => props.agent.actions.includes("resume"));
  const isWorking = createMemo(
    () =>
      Boolean(
        props.activeTurn &&
          (props.activeTurn.phase === "pending" ||
            props.activeTurn.phase === "admitted" ||
            props.activeTurn.phase === "running"),
      ) || props.agent.presence.state === "working",
  );
  const providerHint = createMemo(() => providerColorHint(props.agent.name));
  const mood = createMemo(() => agentMood(props.agent, props.activeTurn));

  const activeActivitySteps = createMemo(() => toActivitySteps(props.activeTools));

  async function handleCopyReply(msgId: string, text: string) {
    const ok = await copyText(text);
    setCopiedMsgId(msgId);
    props.onToast?.(ok ? "Copied reply" : "Copy failed", ok ? "ok" : "error");
    window.setTimeout(() => {
      if (copiedMsgId() === msgId) setCopiedMsgId(null);
    }, 1500);
  }

  const ticketCount = createMemo(() => {
    const b = props.agentBoard;
    if (!b) return 0;
    return b.todo.length + b.doing.length + b.hold.length;
  });

  function scrollToBottom() {
    if (!scrollEl) return;
    scrollEl.scrollTop = scrollEl.scrollHeight;
    setScrolledUp(false);
    setUnseenCount(0);
  }

  function handleScroll() {
    if (!scrollEl) return;
    const gap = scrollEl.scrollHeight - scrollEl.scrollTop - scrollEl.clientHeight;
    const up = gap > 72;
    setScrolledUp(up);
    if (!up) setUnseenCount(0);
  }

  createEffect(() => {
    const len = props.messages.length;
    const toolLen = props.activeTools.length;
    void len;
    void toolLen;
    if (!scrolledUp()) {
      queueMicrotask(scrollToBottom);
    } else if (len > 0) {
      setUnseenCount((n) => n + 1);
    }
  });

  function submit() {
    const text = draft().trim();
    if (!text || !canSend() || props.sending) return;
    setDraft("");
    setAttachOpen(false);
    props.onSend(text);
    queueMicrotask(scrollToBottom);
  }

  return (
    <div class="off-stage-col">
      <header class="off-toolbar">
        <div class="off-tb-left">
          <Show when={props.isMobile}>
            <button
              type="button"
              class="off-mob-back"
              onClick={() => props.onMobileBack()}
            >
              <ArrowLeft size={16} />
              <span>Office</span>
            </button>
          </Show>
          <AgentAvatar
            size="sm"
            mood={mood()}
            provider={providerHint()}
          />
          <div class="off-tb-title-wrap">
            <div class="off-tb-title">
              <span>{props.agent.name}</span>
              <Show when={props.isLead}>
                <Pill surface="matte" tone="vio" size="xs">
                  Lead
                </Pill>
              </Show>
              <Show when={isWorking()}>
                <span class="off-gel-chip">
                  <span class="off-gel-dot" />
                  <span>
                    Working
                    {props.activeTools.length > 0
                      ? ` · ${props.activeTools.length} ${props.activeTools.length === 1 ? "pill" : "pills"}`
                      : ""}
                  </span>
                </span>
              </Show>
              <Show when={props.agent.paused}>
                <span class="off-mpill is-paused">paused</span>
              </Show>
              <Show when={props.agent.delivery_unverified}>
                <span class="off-mpill is-stalled">delivery unverified</span>
              </Show>
            </div>
            <Show when={!props.isMobile}>
              <div class="off-tb-subtitle">
                Direct chat · {props.agent.port_type} · presence:{" "}
                {props.agent.presence.state}
              </div>
            </Show>
          </div>
        </div>

        <div class="off-tb-right">
          <Show when={!props.isMobile && canPause()}>
            <button
              type="button"
              class="off-btn"
              onClick={() => props.onRequestPauseResume("pause")}
            >
              <Pause size={13} />
              <span>Pause</span>
            </button>
          </Show>
          <Show when={!props.isMobile && canResume()}>
            <button
              type="button"
              class="off-btn is-active"
              onClick={() => props.onRequestPauseResume("resume")}
            >
              <Play size={13} />
              <span>Resume</span>
            </button>
          </Show>
          <Show when={!props.isMobile}>
            <button
              type="button"
              class={"off-btn off-btn-icon " + (props.inspectorOpen ? "is-active" : "")}
              title="Toggle Agent Inspector"
              aria-label="Toggle Agent Inspector"
              onClick={() => props.onToggleInspector()}
            >
              <PanelRight size={14} />
            </button>
          </Show>
        </div>
      </header>

      <div class="off-stage-body">
        <div class="off-chat-wrap">
          <div
            ref={scrollEl}
            class="off-transcript-scroll"
            onScroll={handleScroll}
          >
            <div class="off-transcript-measure">
              <Show when={props.historyStale}>
                <div class="off-callout-warn off-row-between">
                  <span>Conversation page changed on server. Reload history to resync.</span>
                  <button
                    type="button"
                    class="off-btn off-btn-xs"
                    onClick={() => props.onReloadHistory()}
                  >
                    Reload history
                  </button>
                </div>
              </Show>

              <Show when={props.historyHasMore}>
                <div class="off-center-row">
                  <button
                    type="button"
                    class="off-btn"
                    disabled={props.historyLoading}
                    onClick={() => props.onLoadOlderHistory()}
                  >
                    {props.historyLoading ? "Loading…" : "Load older turns"}
                  </button>
                </div>
              </Show>

              <Show
                when={props.messages.length > 0}
                fallback={
                  <div class="off-chat-empty">
                    <AgentAvatar
                      size="lg"
                      mood={mood()}
                      provider={providerHint()}
                    />
                    <div class="off-chat-empty-title">
                      Direct chat with {props.agent.name}
                      {props.isLead ? " (Lead)" : ""}
                    </div>
                    <div class="off-chat-empty-sub">
                      {props.agent.port_type === "tmux"
                        ? "tmux colleague — private gateway session history is retained in memory (up to 50 messages)."
                        : "Live colleague — private pairing context with streaming run activity and verified mailbox replies."}
                    </div>
                  </div>
                }
              >
                <For each={props.messages}>
                  {(msg) => (
                    <Show
                      when={msg.role === "user"}
                      fallback={
                        <div class="off-msg-agent-row">
                          <AgentAvatar
                            size="xs"
                            mood={
                              msg.phase === "failed" || msg.phase === "rejected"
                                ? "error"
                                : msg.phase === "running" || msg.phase === "admitted"
                                  ? "working"
                                  : msg.uncertain || msg.phase === "reply_unavailable"
                                    ? "waiting"
                                    : "idle"
                            }
                            provider={providerHint()}
                          />
                          <div class="off-msg-agent-body">
                            <div class="off-msg-agent-head">
                              <span class="off-msg-agent-name">{props.agent.name}</span>
                              <Show when={msg.phase}>
                                <span
                                  class={
                                    "off-mpill " +
                                    (msg.phase === "answered"
                                      ? "is-delivered"
                                      : msg.phase === "running" || msg.phase === "admitted"
                                        ? "is-working"
                                        : msg.phase === "failed" || msg.phase === "rejected"
                                          ? "is-failed"
                                          : "is-stalled")
                                  }
                                >
                                  {msg.phase === "reply_unavailable"
                                    ? "awaiting mailbox reply"
                                    : msg.phase === "admission_unknown"
                                      ? "admission unknown"
                                      : msg.phase}
                                </span>
                              </Show>
                              <Show when={msg.turnId ? props.deliveryCache[msg.turnId] : undefined}>
                                {(cust) => (
                                  <span class="off-mpill is-neutral">
                                    custody: {cust().state}
                                    {cust().confirmation ? ` (${cust().confirmation})` : ""}
                                  </span>
                                )}
                              </Show>
                              <span class="off-msg-ts">{msg.ts}</span>
                              <Show when={msg.text.trim()}>
                                <button
                                  type="button"
                                  class="off-msg-copy-btn"
                                  aria-label="Copy reply"
                                  title="Copy reply"
                                  onClick={() => void handleCopyReply(msg.id, msg.text)}
                                >
                                  <Show when={copiedMsgId() === msg.id} fallback={<Copy size={12} />}>
                                    <Check size={12} />
                                  </Show>
                                  <span>{copiedMsgId() === msg.id ? "Copied" : "Copy"}</span>
                                </button>
                              </Show>
                            </div>

                            <Show when={msg.tools && msg.tools.length > 0}>
                              <ActivityTimeline
                                turnId={msg.turnId || msg.id}
                                provider={props.agent.name}
                                steps={toActivitySteps(msg.tools || [])}
                                open={Boolean(openToolsMap()[msg.id])}
                                settled={!(msg.phase === "running" || msg.phase === "admitted")}
                                outcomeLabel={
                                  msg.phase &&
                                  msg.phase !== "running" &&
                                  msg.phase !== "admitted" &&
                                  msg.phase !== "answered"
                                    ? msg.phase
                                    : null
                                }
                                onToggle={() =>
                                  setOpenToolsMap((prev) => ({
                                    ...prev,
                                    [msg.id]: !prev[msg.id],
                                  }))
                                }
                              />
                            </Show>

                            <Show when={msg.text}>
                              <RichContent
                                text={msg.text}
                                onExpand={(b) => setExpandedBlock(b)}
                                onCopied={(ok) =>
                                  props.onToast?.(
                                    ok ? "Copied to clipboard" : "Copy failed",
                                    ok ? "ok" : "error",
                                  )
                                }
                              />
                            </Show>

                            <Show
                              when={
                                msg.phase === "admission_unknown" ||
                                msg.phase === "reply_unavailable"
                              }
                            >
                              <div class="off-callout-warn off-row-between">
                                <span>
                                  {msg.phase === "admission_unknown"
                                    ? "Submission outcome unknown — check Conversations, Delivery, or History before resending."
                                    : "Run completed without a mailbox reply yet. Waiting for verified delivery."}
                                </span>
                                <Show when={msg.turnId && props.canDelivery}>
                                  <button
                                    type="button"
                                    class="off-btn off-btn-xs"
                                    onClick={() =>
                                      msg.turnId && props.onCheckDelivery(msg.turnId)
                                    }
                                  >
                                    Check delivery
                                  </button>
                                </Show>
                              </div>
                            </Show>
                          </div>
                        </div>
                      }
                    >
                      <div class="off-msg-user-row">
                        <div class="off-msg-user-bubble">{msg.text}</div>
                      </div>
                    </Show>
                  )}
                </For>
              </Show>
            </div>
          </div>

          <Show when={scrolledUp()}>
            <button
              type="button"
              class="off-jump-pill"
              onClick={scrollToBottom}
            >
              <ArrowDown size={13} />
              <span>
                {unseenCount() > 0 ? `${unseenCount()} new · ` : ""}Jump to bottom
              </span>
            </button>
          </Show>

          <IntegratedComposer
            shellId="office-composer-shell"
            formId="office-composer-form"
            inputId="office-prompt-input"
            value={draft()}
            onInput={(v) => setDraft(v)}
            onSubmit={submit}
            placeholder={
              props.agent.paused
                ? `${props.agent.name} is paused — resume before messaging`
                : canSend()
                  ? `Message ${props.agent.name}…`
                  : "Sending is unavailable with this token"
            }
            ariaLabel={`Message ${props.agent.name}`}
            disabled={!canSend() || props.sending}
            working={Boolean(isWorking() && props.activeTurn)}
            stopping={Boolean(props.activeTurn?.stopping)}
            canSend={canSend() && !props.sending}
            canStop={canStop()}
            onStop={() => {
              if (props.activeTurn) props.onStop(props.activeTurn.turn_id);
            }}
            hasProgressStrip={Boolean(isWorking() && props.activeTurn)}
            progressStrip={
              <div
                id="composer-pill-strip"
                class="composer-pill-strip"
                role="status"
                aria-live="polite"
              >
                <button
                  type="button"
                  class="cps-main-btn"
                  aria-label="Open Activity Bottle"
                  onClick={() => {
                    setInspTab("agent");
                    if (!props.isMobile && !props.inspectorOpen) {
                      props.onToggleInspector();
                    }
                  }}
                >
                  <span class="cps-pills" aria-hidden="true">
                    <Show
                      when={props.activeTools.length > 0}
                      fallback={<span class="cps-dot is-running" />}
                    >
                      <For each={props.activeTools.slice(-12)}>
                        {(t) => (
                          <span
                            class={`cps-dot ${
                              t.state === "running" ? "is-running" : "is-settled"
                            }`}
                            title={`${t.tool}: ${t.state}`}
                          />
                        )}
                      </For>
                    </Show>
                  </span>
                  <span class="cps-step-name">
                    {props.activeTurn?.stopping
                      ? `${props.agent.name} is stopping…`
                      : props.activeTools.length > 0
                        ? props.activeTools[props.activeTools.length - 1].tool
                        : `${props.agent.name} is working…`}
                  </span>
                  <span class="cps-count">
                    {props.activeTools.length} / 12 pills
                  </span>
                </button>
              </div>
            }
            leadingControls={
              <>
                <Show when={attachOpen()}>
                  <div
                    class="cq-scrim"
                    onClick={() => setAttachOpen(false)}
                  />
                </Show>

                <ComposerAttachSlot
                  open={attachOpen()}
                  onToggle={() => setAttachOpen((v) => !v)}
                  copy="File attachments are not enabled on the embedded office web gateway yet."
                />

                <span
                  class="cq-chip is-readonly"
                  title="Colleague port configuration is read-only in h-mesh"
                >
                  <span>{props.agent.port_type}</span>
                  <Lock size={11} aria-hidden="true" />
                </span>

                <button
                  type="button"
                  class="cq-chip"
                  onClick={() => {
                    setAttachOpen(false);
                    props.onOpenBoard();
                  }}
                >
                  <span>Tickets ({ticketCount()})</span>
                </button>
              </>
            }
            trailingControls={
              <div class="cq-slot">
                <button
                  id="composer-history-btn"
                  type="button"
                  class={`cq-chip is-icon-only ${
                    !props.isMobile &&
                    props.inspectorOpen &&
                    inspTab() === "history"
                      ? "is-active-panel"
                      : ""
                  }`}
                  aria-label="Toggle colleague history"
                  title="History"
                  onClick={() => {
                    setAttachOpen(false);
                    if (props.isMobile) {
                      props.onReloadHistory();
                    } else if (props.inspectorOpen && inspTab() === "history") {
                      props.onToggleInspector();
                    } else {
                      setInspTab("history");
                      if (!props.inspectorOpen) props.onToggleInspector();
                    }
                  }}
                >
                  <Clock size={14} aria-hidden="true" />
                </button>
              </div>
            }
          />
        </div>

        <Show when={!props.isMobile && props.inspectorOpen}>
          <aside class="off-inspector-col">
            <div class="off-insp-tabs">
              <button
                type="button"
                class={"off-insp-tab " + (inspTab() === "agent" ? "is-active" : "")}
                onClick={() => setInspTab("agent")}
              >
                Agent
              </button>
              <button
                type="button"
                class={"off-insp-tab " + (inspTab() === "history" ? "is-active" : "")}
                onClick={() => setInspTab("history")}
              >
                History
              </button>
              <button
                type="button"
                class={"off-insp-tab " + (inspTab() === "tickets" ? "is-active" : "")}
                onClick={() => setInspTab("tickets")}
              >
                Tickets ({ticketCount()})
              </button>
            </div>

            <div class="off-insp-scroll">
              <Show when={inspTab() === "agent"}>
                <div class="off-insp-card">
                  <div class="off-insp-card-head">
                    <span>Activity Bottle</span>
                    <span class="off-mono">{props.activeTools.length}/12</span>
                  </div>
                  <ActivityBottle
                    steps={activeActivitySteps()}
                    settled={!isWorking()}
                    uncertain={props.activeTurn?.phase === "admission_unknown"}
                  />
                </div>

                <div class="off-insp-card">
                  <div class="off-insp-card-head">
                    <span>Colleague Info</span>
                    <span class="off-mpill is-neutral">read-only</span>
                  </div>
                  <div class="off-kv-list">
                    <div class="off-kv-row">
                      <span class="off-kv-k">Name</span>
                      <span class="off-kv-v">{props.agent.name}</span>
                    </div>
                    <div class="off-kv-row">
                      <span class="off-kv-k">Role</span>
                      <span class="off-kv-v">
                        {props.isLead ? "persistent lead" : "colleague"}
                      </span>
                    </div>
                    <div class="off-kv-row">
                      <span class="off-kv-k">Port type</span>
                      <span class="off-kv-v">{props.agent.port_type}</span>
                    </div>
                    <Show when={props.agent.cluster}>
                      {(cluster) => (
                        <div class="off-kv-row">
                          <span class="off-kv-k">Cluster</span>
                          <span class="off-kv-v">{cluster()}</span>
                        </div>
                      )}
                    </Show>
                    <div class="off-kv-row">
                      <span class="off-kv-k">Presence</span>
                      <span class="off-kv-v">{props.agent.presence.state}</span>
                    </div>
                    <div class="off-kv-row">
                      <span class="off-kv-k">Paused</span>
                      <span class="off-kv-v">{props.agent.paused ? "yes" : "no"}</span>
                    </div>
                    <div class="off-kv-row">
                      <span class="off-kv-k">History source</span>
                      <span class="off-kv-v">{props.historySource || "—"}</span>
                    </div>
                  </div>
                </div>
              </Show>

              <Show when={inspTab() === "history"}>
                <div class="off-insp-card">
                  <div class="off-insp-card-head">
                    <span>Session History</span>
                    <span class="off-mpill is-neutral">
                      {props.historySource || "private"}
                    </span>
                  </div>
                  <div class="off-muted-copy">
                    {props.agent.port_type === "tmux"
                      ? "Bounded to the last 50 gateway Web exchanges (cleared on restart)."
                      : "Paged from this pairing's private context. Never reads other clients."}
                  </div>
                  <div class="off-insp-actions">
                    <button
                      type="button"
                      class="off-btn"
                      onClick={() => props.onReloadHistory()}
                    >
                      Reload history
                    </button>
                    <Show when={props.historyHasMore}>
                      <button
                        type="button"
                        class="off-btn"
                        onClick={() => props.onLoadOlderHistory()}
                      >
                        Load older
                      </button>
                    </Show>
                  </div>
                </div>
              </Show>

              <Show when={inspTab() === "tickets"}>
                <div class="off-insp-card">
                  <div class="off-insp-card-head">
                    <span>{props.agent.name}’s Board</span>
                    <button
                      type="button"
                      class="off-btn off-btn-xs"
                      onClick={() => props.onOpenBoard()}
                    >
                      Open board →
                    </button>
                  </div>
                  <Show
                    when={props.agentBoard && ticketCount() > 0}
                    fallback={
                      <div class="off-muted-copy">
                        No active tickets in todo, doing, or hold.
                      </div>
                    }
                  >
                    <div class="off-mini-ticket-list">
                      <For each={props.agentBoard?.doing || []}>
                        {(t) => (
                          <div class="off-mini-ticket">
                            <span class="off-mpill is-doing">doing</span>
                            <span>{t.title}</span>
                          </div>
                        )}
                      </For>
                      <For each={props.agentBoard?.hold || []}>
                        {(t) => (
                          <div class="off-mini-ticket">
                            <span class="off-mpill is-hold">hold</span>
                            <span>{t.title}</span>
                          </div>
                        )}
                      </For>
                      <For each={props.agentBoard?.todo || []}>
                        {(t) => (
                          <div class="off-mini-ticket">
                            <span class="off-mpill is-todo">todo</span>
                            <span>{t.title}</span>
                          </div>
                        )}
                      </For>
                    </div>
                  </Show>
                </div>
              </Show>
            </div>
          </aside>
        </Show>
      </div>

      <ExpandedBlockModal
        block={expandedBlock()}
        onClose={() => setExpandedBlock(null)}
        onCopied={(ok) =>
          props.onToast?.(
            ok ? "Copied to clipboard" : "Copy failed",
            ok ? "ok" : "error",
          )
        }
      />
    </div>
  );
}
