/* Clean-room OfficeApp Shell for h-mesh (/api/connections/office/*) */
import {
  For,
  Match,
  Show,
  Switch,
  createEffect,
  createMemo,
  createSignal,
  onCleanup,
  onMount,
} from "solid-js";
import {
  AlertTriangle,
  KeyRound,
  LayoutGrid,
  ListTodo,
  MessageSquareText,
  PanelLeft,
  Settings,
  Shield,
} from "lucide-solid";
import { AgentAvatar } from "../components/AgentAvatar";
import { HNetworkPillLogo } from "../components/BrandMarks";
import { AppShell } from "../shared/AppShell";
import {
  CommandPalette,
  type PaletteCommand,
} from "../shared/CommandPalette";
import { connectionModeLabel } from "../shared/ConnectionSwitcher";
import { Pill } from "../shared/Pill";
import { SidebarFrame } from "../shared/SidebarFrame";
import { ToastStack, type SharedToastItem } from "../shared/ToastStack";
import { nextThemeMode } from "../shared/UnifiedHeader";
import { formatNowLocal } from "../lib/historyTime";
import type { ConnectionItem } from "../lib/types";
import { createOfficeApi, newDedupKey } from "./api";
import { AdminAgentsView, AdminCoopsView } from "./OfficeAdminViews";
import {
  OfficeChatView,
  agentMood,
  providerColorHint,
} from "./OfficeChatView";
import {
  AlertsView,
  BOARD_ALL_TAB,
  BoardView,
  ConfirmModal,
  ConversationsView,
  OverviewView,
  SettingsView,
  TicketsSummaryCard,
} from "./OfficeViews";
import type {
  AgentBoard,
  AttachmentRef,
  CliKind,
  ConversationMessage,
  CoopCreateResponse,
  CoopItem,
  DeliveryCustody,
  EffortKind,
  LocalChatMessage,
  OfficeAgent,
  OfficeAlert,
  OfficeSnapshot,
  OfficeTheme,
  OfficeTurn,
  OfficeView,
  PortType,
  ToolStepItem,
} from "./types";

export interface OfficeAppProps {
  initialCsrf: string;
  connectionId?: string;
  connectionLabel?: string;
  connections?: ConnectionItem[];
  onSelectConnection?: (id: string) => void;
  theme?: OfficeTheme;
  onThemeChange?: (t: OfficeTheme) => void;
}

function nowTime(): string {
  return formatNowLocal();
}

function detectLead(snap: OfficeSnapshot | null): string | null {
  if (!snap || snap.agents.length === 0) return null;
  // 1. Authoritative top-level lead from gateway snapshot (never match by colleague name "lead").
  if (snap.lead && snap.agents.some((a) => a.name === snap.lead)) {
    return snap.lead;
  }
  // 2. Authoritative per-agent lead flag from agent_details[].lead if projected.
  const flagged = snap.agents.find((a) => a.lead === true);
  if (flagged) return flagged.name;
  // 3. Authoritative retire-protection signal derived by gateway from GET /agents lead + host config.
  if (snap.actions.includes("hire")) {
    const retirable = snap.agents.filter((a) => a.actions.includes("retire"));
    const protectedAgents = snap.agents.filter((a) => !a.actions.includes("retire"));
    if (retirable.length > 0 && protectedAgents.length === 1) {
      return protectedAgents[0].name;
    }
  }
  // No lead reported: return null so no colleague falsely wears a Lead badge;
  // caller falls back to the first colleague for initial landing selection.
  return null;
}

export function OfficeApp(props: OfficeAppProps) {
  const [expired, setExpired] = createSignal(false);
  const [banner, setBanner] = createSignal<null | { tone: "error" | "warn" | "info"; text: string }>(null);
  const [toasts, setToasts] = createSignal<SharedToastItem[]>([]);
  let toastUid = 0;

  function pushToast(
    text: string,
    tone: SharedToastItem["tone"] = "ok",
    ms = 2400,
  ) {
    toastUid += 1;
    const id = `off-toast-${toastUid}`;
    setToasts((prev) => [...prev.slice(-1), { id, text, tone }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, ms);
  }
  const [snapshot, setSnapshot] = createSignal<OfficeSnapshot | null>(null);
  const [loading, setLoading] = createSignal(true);
  const [view, setView] = createSignal<OfficeView>("chat");
  const [selectedAgent, setSelectedAgent] = createSignal<string>("");
  const [boardAgent, setBoardAgent] = createSignal<string>(BOARD_ALL_TAB);
  const [boardTicketRef, setBoardTicketRef] = createSignal<{ agent: string; id: string } | null>(null);
  const [localTheme, setLocalTheme] = createSignal<OfficeTheme>(
    props.theme || "system",
  );
  const theme = () => props.theme ?? localTheme();
  function setTheme(next: OfficeTheme | ((cur: OfficeTheme) => OfficeTheme)) {
    const val = typeof next === "function" ? next(theme()) : next;
    setLocalTheme(val);
    props.onThemeChange?.(val);
  }
  const [sidebarCollapsed, setSidebarCollapsed] = createSignal(false);
  const [paletteOpen, setPaletteOpen] = createSignal(false);
  const [winWidth, setWinWidth] = createSignal(window.innerWidth);
  const [inspectorOpen, setInspectorOpen] = createSignal(window.innerWidth > 1080);

  function cycleTheme() {
    setTheme((t) => nextThemeMode(t));
  }

  function handleSelectConnection(id: string) {
    if (id === (props.connectionId || "office")) return;
    closeStream();
    props.onSelectConnection?.(id);
  }

  // Per-agent direct chat messages, history cursors, and live tools (in memory only)
  const [chats, setChats] = createSignal<Record<string, LocalChatMessage[]>>({});
  const [historyMeta, setHistoryMeta] = createSignal<
    Record<
      string,
      {
        loaded: boolean;
        loading: boolean;
        hasMore: boolean;
        nextCursor: string | null;
        source: "context" | "gateway" | null;
        stale: boolean;
      }
    >
  >({});
  const [toolsByTurn, setToolsByTurn] = createSignal<Record<string, ToolStepItem[]>>({});
  const [sending, setSending] = createSignal(false);

  // Office-wide views (in memory only)
  const [boards, setBoards] = createSignal<AgentBoard[]>([]);
  const [boardPolledAt, setBoardPolledAt] = createSignal<number>(0);
  const [boardRefreshing, setBoardRefreshing] = createSignal(false);
  const [tickNow, setTickNow] = createSignal(Date.now());

  const [conversations, setConversations] = createSignal<ConversationMessage[]>([]);
  const [convCursor, setConvCursor] = createSignal<string | null>(null);
  const [convHasMore, setConvHasMore] = createSignal(true);
  const [convLoading, setConvLoading] = createSignal(false);

  const [alerts, setAlerts] = createSignal<OfficeAlert[]>([]);
  const [coops, setCoops] = createSignal<CoopItem[]>([]);
  const [deliveryCache, setDeliveryCache] = createSignal<Record<string, DeliveryCustody>>({});
  const [queuedHires, setQueuedHires] = createSignal<string[]>([]);

  // Quick pause/resume modal triggered from chat toolbar
  const [chatPauseModal, setChatPauseModal] = createSignal<null | {
    agent: string;
    action: "pause" | "resume";
    capturedRev: number;
  }>(null);
  const [chatPauseBusy, setChatPauseBusy] = createSignal(false);
  const [portSwapModal, setPortSwapModal] = createSignal<null | { agent: string; to: "headless" | "tmux"; capturedRev: number }>(null);
  const [portSwapModel, setPortSwapModel] = createSignal("");
  const [portSwapEffort, setPortSwapEffort] = createSignal<EffortKind | "">("");
  const [portSwapBusy, setPortSwapBusy] = createSignal(false);
  const [swapFailures, setSwapFailures] = createSignal<Record<string, { from: "headless" | "tmux"; to: "headless" | "tmux"; reason: "drain_timeout" | "invalid_state" | "host_error" }>>({});
  const [swapDeliveryResults, setSwapDeliveryResults] = createSignal<Record<string, DeliveryCustody>>({});
  const handledSwapStreams = new Set<string>();
  const watchedSwapTargets = new Map<string, { agent: string; from: "headless" | "tmux"; to: "headless" | "tmux" }>();
  let swapRecoverySeeded = false;

  const api = createOfficeApi(
    props.initialCsrf,
    () => {
      closeStream();
      setExpired(true);
    },
    props.connectionId,
  );

  let eventSource: EventSource | null = null;
  let initialLandingDone = false;

  const isMobile = createMemo(() => winWidth() <= 768);
  const isCompactDesktop = createMemo(() => winWidth() > 768 && winWidth() <= 1080);

  const leadName = createMemo(() => detectLead(snapshot()));

  const hasAction = (act: OfficeSnapshot["actions"][number]) =>
    Boolean(snapshot()?.actions.includes(act));

  const hasAdmin = createMemo(() => {
    const s = snapshot();
    if (!s) return false;
    return (
      s.actions.includes("hire") ||
      s.actions.includes("coops") ||
      s.actions.includes("coop_create") ||
      s.actions.includes("coop_revoke") ||
      s.actions.includes("switch_port") ||
      s.agents.some(
        (a) =>
          a.actions.includes("pause") ||
          a.actions.includes("resume") ||
          a.actions.includes("retire"),
      )
    );
  });

  const activeAgentObj = createMemo<OfficeAgent | null>(() => {
    const s = snapshot();
    if (!s || s.agents.length === 0) return null;
    return (
      s.agents.find((a) => a.name === selectedAgent()) ||
      s.agents.find((a) => a.name === leadName()) ||
      s.agents[0]
    );
  });

  const activeTurnForAgent = createMemo<OfficeTurn | null>(() => {
    const s = snapshot();
    const ag = activeAgentObj();
    if (!s || !ag) return null;
    const owned = [...s.turns]
      .reverse()
      .find(
        (t) =>
          t.op === "send" &&
          t.agent === ag.name &&
          (t.phase === "pending" ||
            t.phase === "admitted" ||
            t.phase === "running"),
      );
    return owned || null;
  });

  const boardPolledAgo = createMemo(() => {
    const ts = boardPolledAt();
    if (!ts) return "Not polled yet";
    const sec = Math.max(0, Math.floor((tickNow() - ts) / 1000));
    if (sec < 2) return "Polled just now";
    if (sec < 60) return `Polled ${sec}s ago`;
    return `Polled ${Math.floor(sec / 60)}m ago`;
  });

  // Theme application (zero browser storage)
  createEffect(() => {
    const t = theme();
    if (t === "system") {
      document.documentElement.removeAttribute("data-theme");
    } else {
      document.documentElement.setAttribute("data-theme", t);
    }
  });

  // Document title prefix (CSP-safe live indicator)
  createEffect(() => {
    const s = snapshot();
    if (!s) {
      document.title = "H-Network";
      return;
    }
    const alertCount = alerts().length;
    const anyWorking = s.agents.some((a) => a.presence.state === "working");
    const prefix =
      alertCount > 0
        ? `(${alertCount}) `
        : anyWorking
          ? "● "
          : "";
    document.title = `${prefix}${s.office} — H-Network`;
  });

  function closeStream() {
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
  }

  function mergeTurnsIntoChats(snap: OfficeSnapshot) {
    setChats((prev) => {
      const next = { ...prev };
      for (const t of snap.turns) {
        if (t.op !== "send" || !t.agent) continue;
        const list = [...(next[t.agent] || [])];
        const idx = list.findIndex((m) => m.turnId === t.turn_id);
        const tools = toolsByTurn()[t.turn_id] || [];
        if (idx >= 0) {
          const cur = list[idx];
          list[idx] = {
            ...cur,
            text: t.draft ? t.draft : cur.text,
            phase: t.phase,
            stopping: t.stopping,
            tools: tools.length > 0 ? tools : cur.tools,
            uncertain: t.phase === "admission_unknown",
          };
        } else if (
          t.draft ||
          t.phase === "admitted" ||
          t.phase === "running" ||
          t.phase === "reply_unavailable" ||
          t.phase === "admission_unknown"
        ) {
          list.push({
            id: "turn-" + t.turn_id,
            role: "assistant",
            text: t.draft || "",
            ts: nowTime(),
            turnId: t.turn_id,
            phase: t.phase,
            stopping: t.stopping,
            tools,
            uncertain: t.phase === "admission_unknown",
          });
        }
        next[t.agent] = list;
      }
      return next;
    });
  }

  async function refreshSnapshot(reopenStream = false): Promise<OfficeSnapshot | null> {
    const res = await api.getSnapshot();
    if (!res.ok || !res.data) {
      if (res.error) {
        setBanner({ tone: "error", text: res.error.message });
      }
      setLoading(false);
      return null;
    }
    const snap = res.data;
    setSnapshot(snap);
    setLoading(false);
    // Prune any queued hires that have now confirmed in the roster!
    setQueuedHires((prev) =>
      prev.filter((name) => !snap.agents.some((a) => a.name === name)),
    );
    mergeTurnsIntoChats(snap);

    const lead = detectLead(snap);
    if (!selectedAgent() || !snap.agents.some((a) => a.name === selectedAgent())) {
      setSelectedAgent(lead || snap.agents[0]?.name || "");
    }
    if (
      boardAgent() !== BOARD_ALL_TAB &&
      (!boardAgent() || !snap.agents.some((a) => a.name === boardAgent()))
    ) {
      setBoardAgent(BOARD_ALL_TAB);
    }
    if (!initialLandingDone) {
      initialLandingDone = true;
      // Desktop lands directly in lead chat (never empty); mobile lands on Office tab so bottom tabs are immediately clear.
      setView(window.innerWidth <= 768 ? "overview" : "chat");
    }
    if (reopenStream) {
      openStream(snap.cursor);
    }
    return snap;
  }

  async function loadHistory(agentName: string, before?: string | null) {
    const ag = snapshot()?.agents.find((a) => a.name === agentName);
    if (!ag || !ag.actions.includes("history")) return;
    setHistoryMeta((prev) => ({
      ...prev,
      [agentName]: {
        ...(prev[agentName] || {
          loaded: false,
          hasMore: false,
          nextCursor: null,
          source: null,
          stale: false,
        }),
        loading: true,
        stale: false,
      },
    }));

    const res = await api.getHistory(agentName, 25, before);
    if (!res.ok || !res.data) {
      if (res.error?.code === "stale_page") {
        setHistoryMeta((prev) => ({
          ...prev,
          [agentName]: {
            ...(prev[agentName] || {
              loaded: true,
              hasMore: false,
              nextCursor: null,
              source: null,
            }),
            loading: false,
            stale: true,
          },
        }));
      } else {
        setHistoryMeta((prev) => ({
          ...prev,
          [agentName]: {
            ...(prev[agentName] || {
              loaded: true,
              hasMore: false,
              nextCursor: null,
              source: null,
              stale: false,
            }),
            loading: false,
          },
        }));
      }
      return;
    }

    const mapped: LocalChatMessage[] = res.data.turns.map((t, i) => ({
      id: `hist-${agentName}-${before || "head"}-${i}`,
      role: t.role,
      text: t.content,
      ts: "",
    }));

    setChats((prev) => {
      const existing = prev[agentName] || [];
      const liveOwned = existing.filter((m) => Boolean(m.turnId));
      if (before) {
        return { ...prev, [agentName]: [...mapped, ...existing] };
      }
      return { ...prev, [agentName]: [...mapped, ...liveOwned] };
    });

    setHistoryMeta((prev) => ({
      ...prev,
      [agentName]: {
        loaded: true,
        loading: false,
        hasMore: res.data!.has_more,
        nextCursor: res.data!.next_cursor,
        source: res.data!.source,
        stale: false,
      },
    }));
  }

  async function refreshBoards() {
    if (!hasAction("board")) return;
    setBoardRefreshing(true);
    const res = await api.getBoard();
    setBoardRefreshing(false);
    if (res.ok && res.data) {
      setBoards(res.data.agents);
      setBoardPolledAt(Date.now());
    }
  }

  async function loadConversations(reset = false) {
    if (!hasAction("conversations")) return;
    setConvLoading(true);
    const cursor = reset ? null : convCursor();
    const res = await api.getConversations(cursor, 25);
    setConvLoading(false);
    if (res.ok && res.data) {
      const incoming = res.data.messages;
      setConversations((prev) => {
        if (reset) return incoming;
        const seen = new Set(prev.map((m) => m.stream_id));
        const deduped = incoming.filter((m) => !seen.has(m.stream_id));
        return [...prev, ...deduped];
      });
      setConvCursor(res.data.next_cursor);
      setConvHasMore(Boolean(res.data.has_more));
    }
  }

  async function uploadOfficeAttachment(file: File, onProgress: (progress: number) => void): Promise<AttachmentRef> {
    const res = await api.uploadAttachment(file, onProgress);
    if (res.ok && res.data) return res.data;
    const error = new Error(res.error?.message || "Upload failed — retry is safe.") as Error & { retryable?: boolean };
    error.retryable = res.status === 0 || res.status === 429 || res.status >= 500;
    throw error;
  }

  async function discardOfficeAttachment(id: string): Promise<boolean> {
    const res = await api.discardAttachment(id);
    if (res.ok || res.status === 404) return true;
    pushToast(res.error?.message || "Could not remove this staged file.", "warn");
    return false;
  }

  async function downloadOfficeAttachment(item: AttachmentRef): Promise<"downloaded" | "missing" | "failed"> {
    const res = await api.downloadAttachment(item.attachment_id);
    if (!res.ok || !res.data) {
      if (res.status === 404) return "missing";
      pushToast("Attachment download failed.", "error");
      return "failed";
    }
    const url = URL.createObjectURL(res.data);
    const link = document.createElement("a");
    link.href = url;
    link.download = item.filename;
    link.rel = "noopener";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    return "downloaded";
  }

  async function handleSendAttachment(agent: string, ref: AttachmentRef): Promise<"accepted" | "rejected" | "uncertain"> {
    const snap = snapshot();
    if (!snap) return "rejected";
    const res = await api.sendAttachment(agent, ref.attachment_id, newDedupKey(), snap.revision);
    if (res.ok && res.data) {
      setChats((prev) => ({ ...prev, [agent]: [...(prev[agent] || []), {
        id: "file-" + res.data!.stream_id, role: "user", text: "", ts: nowTime(), streamId: res.data!.stream_id,
        attachments: [{ ...ref, direction: "in" }],
      }] }));
      await refreshSnapshot(false);
      return "accepted";
    }
    if (res.error?.code === "admission_unknown" || res.status === 0) {
      pushToast("File admission outcome unknown — check Conversations before repeating.", "warn", 5000);
      void refreshSnapshot(false);
      return "uncertain";
    }
    if (res.error?.code === "stale_revision") await refreshSnapshot(false);
    pushToast(res.error?.message || "Office refused this file.", "error");
    return "rejected";
  }

  async function refreshAlerts() {
    if (!hasAction("alerts")) return;
    const res = await api.getAlerts(50);
    if (res.ok && res.data) {
      setAlerts(res.data.alerts);
    }
  }

  async function refreshCoops() {
    if (!hasAction("coops")) return;
    const res = await api.getCoops();
    if (res.ok && res.data) {
      setCoops(res.data.coops);
    }
  }

  async function checkDelivery(lookup: { turn_id: string } | { stream_id: string }) {
    if (!hasAction("delivery")) return;
    const key = "turn_id" in lookup ? lookup.turn_id : lookup.stream_id;
    const res = await api.getDelivery(lookup);
    if (res.ok && res.data) {
      setDeliveryCache((prev) => ({ ...prev, [key]: res.data! }));
    } else if (res.error) {
      setBanner({ tone: "warn", text: res.error.message });
    }
  }

  function openStream(afterCursor: string | null) {
    closeStream();
    const es = new EventSource(api.eventsUrl(afterCursor));
    eventSource = es;

    es.addEventListener("presence", (ev: MessageEvent) => {
      try {
        const data = JSON.parse(ev.data) as {
          agent: string;
          presence: OfficeAgent["presence"];
          switching?: OfficeAgent["switching"];
        };
        setSnapshot((prev) => {
          if (!prev) return prev;
          return {
            ...prev,
            agents: prev.agents.map((a) =>
              a.name === data.agent ? { ...a, presence: data.presence, ...(Object.prototype.hasOwnProperty.call(data, "switching") ? { switching: data.switching ?? null } : {}) } : a,
            ),
          };
        });
      } catch {
        // ignore malformed event
      }
    });

    es.addEventListener("alert", (ev: MessageEvent) => {
      try {
        const info = JSON.parse(ev.data) as OfficeAlert;
        setAlerts((prev) => {
          if (info.alert_id && prev.some((a) => a.alert_id === info.alert_id)) {
            return prev;
          }
          if (
            !info.alert_id &&
            prev.some(
              (a) =>
                !a.alert_id &&
                a.kind === info.kind &&
                a.agent === info.agent &&
                a.ts === info.ts,
            )
          ) {
            return prev;
          }
          return [info, ...prev].slice(0, 100);
        });
      } catch {
        // ignore
      }
    });

    es.addEventListener("message", (ev: MessageEvent) => {
      try {
        const data = JSON.parse(ev.data) as {
          refresh?: string;
          agent?: string;
          turn_id?: string;
          stream_id?: string;
          text?: string;
          attachments?: AttachmentRef[];
          attachment_error?: string;
        };
        if (data.refresh === "conversations") {
          if (view() === "conversations" || view() === "overview") {
            void loadConversations(false);
          }
          return;
        }
        if (data.agent && (typeof data.text === "string" || data.attachments?.length || data.attachment_error)) {
          const agentName = data.agent;
          const turnId = data.turn_id;
          const finalText = typeof data.text === "string" ? data.text : "";
          const sid = data.stream_id;
          if (turnId) setSnapshot((prev) => {
            if (!prev) return prev;
            return { ...prev, turns: prev.turns.map((t) =>
              t.turn_id === turnId ? { ...t, phase: "answered", draft: undefined } : t) };
          });
          setChats((prev) => {
            const list = [...(prev[agentName] || [])];
            const idx = turnId ? list.findIndex((m) => m.turnId === turnId) : -1;
            if (idx >= 0) {
              list[idx] = {
                ...list[idx],
                text: finalText || list[idx].text,
                phase: "answered",
                streamId: sid,
                uncertain: false,
                attachments: data.attachments || list[idx].attachments,
                attachment_error: data.attachment_error,
              };
            } else {
              list.push({
                id: "mail-" + (sid || newDedupKey()),
                role: "assistant",
                text: finalText,
                ts: nowTime(),
                turnId,
                streamId: sid,
                phase: "answered",
                attachments: data.attachments,
                attachment_error: data.attachment_error,
              });
            }
            return { ...prev, [agentName]: list };
          });
        }
      } catch {
        // ignore
      }
    });

    es.addEventListener("run", (ev: MessageEvent) => {
      try {
        const data = JSON.parse(ev.data) as {
          agent: string;
          turn_id: string;
          type: string;
          text?: string;
          tool?: string;
          call_id?: string;
          phase?: string;
        };
        const { agent, turn_id: turnId, type } = data;

        if (type === "tool.started" || type === "tool.completed") {
          const stepId = data.call_id || data.tool || "step";
          const toolName = data.tool || "tool";
          setToolsByTurn((prev) => {
            const cur = [...(prev[turnId] || [])];
            const idx = cur.findIndex((s) => s.id === stepId);
            const nextState: "running" | "done" =
              type === "tool.completed" ? "done" : "running";
            if (idx >= 0) {
              cur[idx] = { ...cur[idx], state: nextState };
            } else {
              cur.push({ id: stepId, tool: toolName, state: nextState, ts: nowTime() });
            }
            const bounded = cur.slice(-12);
            setChats((cprev) => {
              const list = [...(cprev[agent] || [])];
              const midx = list.findIndex((m) => m.turnId === turnId);
              if (midx >= 0) {
                list[midx] = { ...list[midx], tools: bounded, phase: "running" };
              } else {
                list.push({
                  id: "turn-" + turnId,
                  role: "assistant",
                  text: "",
                  ts: nowTime(),
                  turnId,
                  phase: "running",
                  tools: bounded,
                });
              }
              return { ...cprev, [agent]: list };
            });
            return { ...prev, [turnId]: bounded };
          });
          return;
        }

        if (type === "assistant.delta" || type === "assistant.message") {
          const chunk = data.text || "";
          setChats((prev) => {
            const list = [...(prev[agent] || [])];
            const idx = list.findIndex((m) => m.turnId === turnId);
            if (idx >= 0) {
              list[idx] = {
                ...list[idx],
                text: type === "assistant.delta" ? list[idx].text + chunk : chunk,
                phase: "running",
              };
            } else {
              list.push({
                id: "turn-" + turnId,
                role: "assistant",
                text: chunk,
                ts: nowTime(),
                turnId,
                phase: "running",
                tools: toolsByTurn()[turnId] || [],
              });
            }
            return { ...prev, [agent]: list };
          });
          return;
        }

        if (
          type === "run.completed" ||
          type === "run.failed" ||
          type === "run.cancelled"
        ) {
          const nextPhase = data.phase || type.slice(4);
          setSnapshot((prev) => {
            if (!prev) return prev;
            return {
              ...prev,
              turns: prev.turns.map((t) =>
                t.turn_id === turnId ? { ...t, phase: nextPhase, stopping: false } : t,
              ),
            };
          });
          setChats((prev) => {
            const list = [...(prev[agent] || [])];
            const idx = list.findIndex((m) => m.turnId === turnId);
            if (idx >= 0 && list[idx].phase !== "answered") {
              list[idx] = { ...list[idx], phase: nextPhase, stopping: false };
            }
            return { ...prev, [agent]: list };
          });
        }
      } catch {
        // ignore
      }
    });

    es.addEventListener("reset", () => {
      closeStream();
      void (async () => {
        const snap = await refreshSnapshot(true);
        if (snap) {
          void refreshAlerts();
          void refreshBoards();
          if (hasAction("conversations")) void loadConversations(true);
          if (hasAction("coops")) void refreshCoops();
        }
      })();
    });
  }

  // Load selected colleague history lazily when entering direct chat
  createEffect(() => {
    const ag = activeAgentObj();
    if (!ag || view() !== "chat") return;
    const meta = historyMeta()[ag.name];
    if (!meta || (!meta.loaded && !meta.loading)) {
      void loadHistory(ag.name);
    }
  });

  // Load secondary views lazily when opened
  createEffect(() => {
    const v = view();
    if (!snapshot()) return;
    if (v === "board" && boards().length === 0) void refreshBoards();
    if (v === "conversations" && conversations().length === 0) void loadConversations(true);
    if (v === "alerts") void refreshAlerts();
    if (v === "admin-coops") void refreshCoops();
  });

  async function handleSend(text: string, agentName: string) {
    const snap = snapshot();
    const ag = snap?.agents.find((agent) => agent.name === agentName);
    if (!snap || !ag) return;
    setSending(true);
    setBanner(null);

    // Append user bubble immediately
    const localId = "u-" + newDedupKey().slice(0, 8);
    setChats((prev) => ({
      ...prev,
      [ag.name]: [
        ...(prev[ag.name] || []),
        { id: localId, role: "user", text, ts: nowTime() },
      ],
    }));

    const key = newDedupKey();
    const res = await api.sendMessage(ag.name, text, key, snap.revision);
    setSending(false);

    if (res.ok && res.data) {
      const tid = res.data.turn_id;
      setSnapshot((prev) =>
        prev
          ? {
              ...prev,
              turns: [
                ...prev.turns,
                { turn_id: tid, op: "send", agent: ag.name, phase: res.data!.phase },
              ],
            }
          : prev,
      );
      setChats((prev) => {
        const list = [...(prev[ag.name] || [])];
        if (!list.some((m) => m.turnId === tid)) {
          list.push({
            id: "turn-" + tid,
            role: "assistant",
            text: "",
            ts: nowTime(),
            turnId: tid,
            phase: res.data!.phase,
            tools: [],
          });
        }
        return { ...prev, [ag.name]: list };
      });
      void refreshSnapshot(false);
      return;
    }

    const err = res.error;
    if (err?.code === "admission_unknown") {
      const tid = err.turn_id;
      setBanner({
        tone: "warn",
        text: "Submission outcome unknown — check delivery, conversations, or history before repeating.",
      });
      if (tid) {
        setChats((prev) => ({
          ...prev,
          [ag.name]: [
            ...(prev[ag.name] || []),
            {
              id: "unk-" + tid,
              role: "assistant",
              text: "",
              ts: nowTime(),
              turnId: tid,
              phase: "admission_unknown",
              uncertain: true,
            },
          ],
        }));
      }
      return;
    }

    if (err?.code === "stale_revision") {
      setBanner({
        tone: "warn",
        text: "Office state changed before send. Snapshot refreshed — review and try again.",
      });
      void refreshSnapshot(false);
      return;
    }

    setBanner({
      tone: "error",
      text: err?.message || "Send failed.",
    });
  }

  async function handleStop(turnId: string) {
    const res = await api.stopTurn(turnId);
    if (res.ok) {
      setSnapshot((prev) =>
        prev
          ? {
              ...prev,
              turns: prev.turns.map((t) =>
                t.turn_id === turnId ? { ...t, stopping: true } : t,
              ),
            }
          : prev,
      );
    } else if (res.error) {
      setBanner({ tone: "warn", text: res.error.message });
    }
  }

  function handleMutationError(err: { code: string; message: string; ticket_id?: string } | null) {
    if (!err) return;
    if (err.code === "stale_revision" || err.code === "office_conflict") {
      setBanner({
        tone: "warn",
        text: `${err.message} Refreshed snapshot — review before acting again.`,
      });
      void refreshSnapshot(false);
      void refreshBoards();
      return;
    }
    if (err.code === "admission_unknown") {
      setBanner({
        tone: "warn",
        text:
          "Write outcome unknown" +
          (err.ticket_id ? ` (ticket ${err.ticket_id.slice(0, 8)})` : "") +
          ". Inspect board/roster before acting again — never auto-retried.",
      });
      void refreshSnapshot(false);
      void refreshBoards();
      return;
    }
    setBanner({ tone: "error", text: err.message });
  }

  async function handleCreateTicket(
    agent: string,
    title: string,
    description: string,
    priority: string,
    capturedRev: number,
  ): Promise<boolean> {
    const res = await api.createTicket(
      agent,
      title,
      description,
      priority,
      newDedupKey(),
      capturedRev,
    );
    if (res.ok && res.data) {
      setBanner({
        tone: "info",
        text: `Ticket #${res.data.ticket_id.slice(0, 8)} queued on ${agent}’s board. Refresh to verify.`,
      });
      void refreshSnapshot(false);
      void refreshBoards();
      return true;
    }
    handleMutationError(res.error);
    return false;
  }

  async function handleMutateTicket(
    agent: string,
    ticketId: string,
    action: "note" | "hold" | "cancel" | "reopen",
    extra: { text?: string; reason?: string; todo?: boolean },
    capturedRev: number,
  ): Promise<boolean> {
    const res = await api.mutateTicket(
      agent,
      ticketId,
      action,
      extra,
      newDedupKey(),
      capturedRev,
    );
    if (res.ok) {
      pushToast(`Applied ${action} to #${ticketId.slice(0, 8)} on ${agent}’s board.`, "ok");
      void refreshSnapshot(false);
      void refreshBoards();
      return true;
    }
    handleMutationError(res.error);
    return false;
  }

  async function handleHire(
    input: {
      agent: string;
      cli: CliKind;
      port_type: PortType;
      model?: string;
      effort?: EffortKind;
    },
    capturedRev: number,
  ): Promise<boolean> {
    const res = await api.hireAgent(input, newDedupKey(), capturedRev);
    if (res.ok) {
      setQueuedHires((prev) =>
        prev.includes(input.agent) ? prev : [...prev, input.agent],
      );
      pushToast(`Hire queued for ${input.agent}: waiting for the host.`, "info");
      void refreshSnapshot(false);
      return true;
    }
    handleMutationError(res.error);
    return false;
  }

  async function handlePauseResume(
    agent: string,
    action: "pause" | "resume",
    capturedRev: number,
  ): Promise<boolean> {
    const res = await api.pauseOrResumeAgent(agent, action, newDedupKey(), capturedRev);
    if (res.ok) {
      pushToast(
        `${action === "pause" ? "Pause" : "Resume"} queued for ${agent}.`,
        "info",
      );
      void refreshSnapshot(false);
      return true;
    }
    handleMutationError(res.error);
    return false;
  }

  async function handlePortSwap(agent: string, to: "headless" | "tmux", model: string, effort: EffortKind | "", capturedRev: number): Promise<boolean> {
    const res = await api.switchAgentPort(agent, to, { ...(to === "headless" && model ? { model } : {}), ...(to === "headless" && effort ? { effort } : {}) }, newDedupKey(), capturedRev);
    if (res.ok && res.data) {
      watchedSwapTargets.set(res.data.stream_id, { agent, from: res.data.from_port_type, to: res.data.port_type });
      setSwapFailures((prev) => { const next = { ...prev }; delete next[agent]; return next; });
      pushToast(`Port switch queued: ${res.data.from_port_type} → ${res.data.port_type}.`, "info", 3500);
      void refreshSnapshot(false);
      return true;
    }
    if (res.status === 409 && res.error?.code !== "stale_revision") {
      setPortSwapModal(null);
      setBanner({ tone: "warn", text: "Port switch conflict. Refresh the roster to check whether a switch is already running before trying again." });
      void refreshSnapshot(false);
      return false;
    }
    handleMutationError(res.error);
    return false;
  }

  createEffect(() => {
    const currentSnapshot = snapshot();
    if (!currentSnapshot) return;
    if (!swapRecoverySeeded) {
      for (const turn of currentSnapshot.turns) {
        if (turn.op !== "switch_port" || !turn.stream || !turn.agent) continue;
        if (currentSnapshot.agents.find((agent) => agent.name === turn.agent)?.switching?.stream_id === turn.stream) {
          if (turn.from_port && turn.to_port) watchedSwapTargets.set(turn.stream, { agent: turn.agent, from: turn.from_port, to: turn.to_port });
        } else {
          handledSwapStreams.add(turn.stream);
        }
      }
      swapRecoverySeeded = true;
    }
    for (const agent of currentSnapshot.agents) {
      if (agent.switching?.stream_id) watchedSwapTargets.set(agent.switching.stream_id, {
        agent: agent.name, from: agent.switching.from_port, to: agent.switching.to_port,
      });
    }
    const active = [...watchedSwapTargets.entries()].map(([stream, target]) => ({ stream, ...target }));
    if (!active.length) return;
    let checking = false;
    const timer = window.setInterval(async () => {
      if (checking) return;
      checking = true;
      try {
        for (const turn of active) {
          const streamId = turn.stream;
          if (handledSwapStreams.has(streamId)) continue;
          let custody = swapDeliveryResults()[streamId];
          if (!custody) {
            const result = await api.getDelivery({ stream_id: streamId });
            if (!result.ok || !result.data || ["queued", "delivering", "unresolved", "unknown"].includes(result.data.state)) continue;
            custody = result.data;
            setSwapDeliveryResults((prev) => ({ ...prev, [streamId]: custody! }));
            void refreshSnapshot(false);
            continue;
          }
          const currentAgent = snapshot()?.agents.find((agent) => agent.name === turn.agent);
          if (!currentAgent || currentAgent.switching) {
            void refreshSnapshot(false);
            continue;
          }
          handledSwapStreams.add(streamId);
          if (custody.state === "delivered" && currentAgent.port_type === turn.to) {
            setSwapFailures((prev) => { const next = { ...prev }; delete next[turn.agent]; return next; });
            pushToast(`Port switch complete: ${turn.agent} is now ${turn.to}.`, "ok", 4200);
          } else if (custody.state === "failed" && custody.reason && currentAgent.port_type === turn.from) {
            setSwapFailures((prev) => ({ ...prev, [turn.agent]: { from: turn.from, to: turn.to, reason: custody!.reason! } }));
            pushToast(`Port switch stopped (${custody.reason}). ${turn.agent} remains on ${turn.from}.`, "error", 6500);
          } else {
            pushToast(`Port switch outcome reconciled: ${turn.agent} is on ${currentAgent.port_type}. No switch was resubmitted.`, "warn", 6500);
          }
        }
      } finally { checking = false; }
    }, 1400);
    onCleanup(() => window.clearInterval(timer));
  });

  async function handleRetire(
    agent: string,
    typedName: string,
    capturedRev: number,
  ): Promise<boolean> {
    const res = await api.retireAgent(agent, typedName, newDedupKey(), capturedRev);
    if (res.ok) {
      pushToast(`Retirement queued for ${agent}.`, "info");
      void refreshSnapshot(false);
      return true;
    }
    handleMutationError(res.error);
    return false;
  }

  async function handleCreateCoop(
    participant: string,
    capturedRev: number,
  ): Promise<CoopCreateResponse | null> {
    const res = await api.createCoop(participant, newDedupKey(), capturedRev);
    if (res.ok && res.data) {
      void refreshSnapshot(false);
      void refreshCoops();
      return res.data;
    }
    handleMutationError(res.error);
    return null;
  }

  async function handleRevokeCoop(
    tokenId: string,
    capturedRev: number,
  ): Promise<boolean> {
    const res = await api.revokeCoop(tokenId, newDedupKey(), capturedRev);
    if (res.ok) {
      pushToast(`Revoked coop token ${tokenId}.`, "ok");
      void refreshSnapshot(false);
      void refreshCoops();
      return true;
    }
    handleMutationError(res.error);
    return false;
  }

  async function handleSignOut() {
    closeStream();
    await api.signOut();
    setExpired(true);
  }

  const paletteCommands = createMemo<PaletteCommand[]>(() => {
    const s = snapshot();
    const list: PaletteCommand[] = [];
    const conns = props.connections || [];
    const curId = props.connectionId || "office";

    if (conns.length > 1) {
      for (const c of conns) {
        const isAct = c.id === curId;
        const mode = connectionModeLabel(c);
        list.push({
          id: `conn-${c.id}`,
          group: "Connections",
          label: isAct ? c.label : `Switch to ${c.label}`,
          hint: isAct ? `Active · ${mode}` : mode,
          active: isAct,
          run: () => handleSelectConnection(c.id),
        });
      }
    }

    list.push(
      {
        id: "v-overview",
        group: "Office",
        label: "Overview",
        hint: "Colleague cards & KPIs",
        active: view() === "overview",
        run: () => setView("overview"),
      },
      {
        id: "v-conv",
        group: "Office",
        label: "Conversations",
        hint: "Loaded messages only",
        active: view() === "conversations",
        run: () => setView("conversations"),
      },
      {
        id: "v-board",
        group: "Office",
        label: "Ticket Board",
        hint: "Per-agent boards (R)",
        active: view() === "board",
        run: () => setView("board"),
      },
      {
        id: "v-alerts",
        group: "Office",
        label: "Alerts & Deliveries",
        hint: "Watchdog & custody",
        active: view() === "alerts",
        run: () => setView("alerts"),
      },
      {
        id: "v-settings",
        group: "Office",
        label: "Settings",
        hint: "Capabilities & theme",
        active: view() === "settings",
        run: () => setView("settings"),
      },
    );

    if (s) {
      for (const ag of s.agents) {
        list.push({
          id: "ag-" + ag.name,
          group: "Colleagues",
          label: `Chat with ${ag.name}`,
          hint: `${ag.port_type} · ${ag.paused ? "paused" : ag.presence.state}`,
          active: view() === "chat" && activeAgentObj()?.name === ag.name,
          run: () => {
            setSelectedAgent(ag.name);
            setView("chat");
          },
        });
      }
    }

    if (hasAdmin()) {
      list.push({
        id: "adm-agents",
        group: "Admin",
        label: "Agents & Hire",
        hint: "Pause, resume, retire, hire",
        active: view() === "admin-agents",
        run: () => setView("admin-agents"),
      });
      if (hasAction("coops")) {
        list.push({
          id: "adm-coops",
          group: "Admin",
          label: "Coops",
          hint: "Message-only coop tokens",
          active: view() === "admin-coops",
          run: () => setView("admin-coops"),
        });
      }
    }

    list.push(
      {
        id: "theme-dark",
        group: "Theme",
        label: "Theme: Dark",
        active: theme() === "dark",
        run: () => setTheme("dark"),
      },
      {
        id: "theme-light",
        group: "Theme",
        label: "Theme: Light",
        active: theme() === "light",
        run: () => setTheme("light"),
      },
      {
        id: "theme-system",
        group: "Theme",
        label: "Theme: Auto (System)",
        active: theme() === "system",
        run: () => setTheme("system"),
      },
    );

    return list;
  });

  onMount(() => {
    const onResize = () => {
      const w = window.innerWidth;
      setWinWidth(w);
      if (w <= 1080) setInspectorOpen(false);
    };
    window.addEventListener("resize", onResize);

    const onVisibility = () => {
      if (document.visibilityState === "visible" && !expired()) {
        void (async () => {
          const ok = await api.probeSession();
          if (!ok) {
            closeStream();
            setExpired(true);
            return;
          }
          await refreshSnapshot(false);
          if (view() === "board") void refreshBoards();
          if (view() === "alerts") void refreshAlerts();
        })();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("online", onVisibility);

    // Keyboard shortcuts: plain 'R' refreshes Ticket Board (NEVER Cmd/Ctrl+R!); Cmd/Ctrl+K opens palette.
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase();
      const inInput =
        tag === "input" ||
        tag === "textarea" ||
        tag === "select" ||
        Boolean((e.target as HTMLElement | null)?.isContentEditable);

      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
        return;
      }

      if (e.key === "Escape") {
        if (paletteOpen()) {
          e.preventDefault();
          setPaletteOpen(false);
          return;
        }
        if (chatPauseModal()) {
          e.preventDefault();
          setChatPauseModal(null);
          return;
        }
      }

      if (
        !inInput &&
        !e.metaKey &&
        !e.ctrlKey &&
        !e.altKey &&
        e.key.toLowerCase() === "r" &&
        view() === "board"
      ) {
        e.preventDefault();
        void refreshBoards();
      }
    };
    document.addEventListener("keydown", onKeyDown);

    const ticker = window.setInterval(() => setTickNow(Date.now()), 5000);
    // Gentle 20s foreground polling only while Board view is active and visible.
    const boardPoll = window.setInterval(() => {
      if (
        document.visibilityState === "visible" &&
        view() === "board" &&
        !expired()
      ) {
        void refreshBoards();
      }
    }, 20000);

    onCleanup(() => {
      window.removeEventListener("resize", onResize);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("online", onVisibility);
      document.removeEventListener("keydown", onKeyDown);
      window.clearInterval(ticker);
      window.clearInterval(boardPoll);
      closeStream();
    });

    void (async () => {
      const snap = await refreshSnapshot(true);
      if (snap) {
        if (snap.actions.includes("board")) void refreshBoards();
        if (snap.actions.includes("alerts")) void refreshAlerts();
        if (snap.actions.includes("conversations")) void loadConversations(true);
      }
    })();
  });

  const showMobileTabBar = createMemo(
    () =>
      isMobile() &&
      (view() === "overview" ||
        view() === "conversations" ||
        view() === "board" ||
        view() === "alerts"),
  );

  return (
    <Show
      when={!expired()}
      fallback={
        <div class="off-expired-screen">
          <div class="off-expired-card">
            <div class="off-brand-lockup" aria-label="H-Network">
              <HNetworkPillLogo class="off-brand-logo" />
              <Pill surface="matte" tone="neutral" size="xs">
                office
              </Pill>
            </div>
            <h1 class="off-expired-title">Session expired</h1>
            <p class="off-expired-copy">
              Your office browser session ended. Request a fresh one-time launch
              link from the h-mesh host to reconnect.
            </p>
          </div>
        </div>
      }
    >
      <Show
        when={!loading() && snapshot()}
        fallback={
          <div class="off-expired-screen">
            <div class="off-expired-card">
              <div class="off-brand-lockup" aria-label="H-Network">
                <HNetworkPillLogo class="off-brand-logo" />
                <Pill surface="matte" tone="neutral" size="xs">
                  office
                </Pill>
              </div>
              <p class="off-expired-copy">Connecting to office gateway…</p>
            </div>
          </div>
        }
      >
        {(snap) => {
          const activeCount = () =>
            snap().agents.filter((a) => a.presence.state === "working").length;
          return (
          <AppShell
            class={
              "off-shell " +
              (isMobile()
                ? "is-mobile "
                : isCompactDesktop()
                  ? "is-compact-1024 "
                  : "")
            }
            sidebarCollapsed={!isMobile() && sidebarCollapsed()}
            inspectorOpen={!isMobile() && inspectorOpen()}
            sidebar={
              <Show when={!isMobile()}>
                <SidebarFrame
                  class="off-sidebar"
                  ariaLabel="Office navigation and colleagues"
                  collapsed={sidebarCollapsed()}
                  themeMode={theme()}
                  onCycleTheme={cycleTheme}
                  onToggleCollapse={() => setSidebarCollapsed((v) => !v)}
                  onOpenPalette={() => setPaletteOpen(true)}
                >
                  {/* Shared Office Identity Card (mirrors v2.1 approved target) */}
                  <section class="hui-office-id-card">
                    <div class="hui-office-id-kicker">
                      <span>Connection</span>
                      <Pill surface="matte" tone="vio" size="xs">
                        OFFICE
                      </Pill>
                    </div>
                    <div class="hui-office-id-main">
                      <AgentAvatar
                        size="sm"
                        mood={activeCount() > 0 ? "working" : "idle"}
                        provider="claude"
                      />
                      <div class="off-min-0">
                        <div class="off-office-name">{snap().office}</div>
                        <div class="off-office-sub">
                          SSE live · {snap().agents.length}{" "}
                          {snap().agents.length === 1 ? "colleague" : "colleagues"}
                        </div>
                      </div>
                    </div>
                    <div class="hui-office-id-pills">
                      <Pill surface="matte" tone="ok" size="xs" dot={true}>
                        Live
                      </Pill>
                      <Pill
                        surface="matte"
                        tone={activeCount() > 0 ? "accent" : "neutral"}
                        size="xs"
                      >
                        {activeCount()} active
                      </Pill>
                    </div>
                  </section>

                  <div>
                    <div class="off-nav-section-label">
                      <span>Office</span>
                    </div>
                    <div class="off-nav-list">
                      <button
                        type="button"
                        class={"off-nav-item " + (view() === "overview" ? "is-active" : "")}
                        onClick={() => setView("overview")}
                      >
                        <LayoutGrid size={15} />
                        <span>Overview</span>
                      </button>
                      <Show when={hasAction("conversations")}>
                        <button
                          type="button"
                          class={
                            "off-nav-item " +
                            (view() === "conversations" ? "is-active" : "")
                          }
                          onClick={() => setView("conversations")}
                        >
                          <MessageSquareText size={15} />
                          <span>Conversations</span>
                          <span class="off-nav-count">{conversations().length}</span>
                        </button>
                      </Show>
                      <Show when={hasAction("board")}>
                        <button
                          type="button"
                          class={"off-nav-item " + (view() === "board" ? "is-active" : "")}
                          onClick={() => setView("board")}
                        >
                          <ListTodo size={15} />
                          <span>Ticket Board</span>
                          <span class="off-nav-count">
                            {boards().reduce(
                              (n, b) => n + b.todo.length + b.doing.length + b.hold.length,
                              0,
                            )}
                          </span>
                        </button>
                      </Show>
                      <Show when={hasAction("alerts")}>
                        <button
                          type="button"
                          class={"off-nav-item " + (view() === "alerts" ? "is-active" : "")}
                          onClick={() => setView("alerts")}
                        >
                          <AlertTriangle size={15} />
                          <span>Alerts</span>
                          <Show when={alerts().length > 0}>
                            <span class="off-nav-count is-danger">{alerts().length}</span>
                          </Show>
                        </button>
                      </Show>
                    </div>
                  </div>

                  <div>
                    <div class="off-nav-section-label">
                      <span>Colleagues</span>
                      <Show
                        when={hasAction("hire")}
                        fallback={<span>{snap().agents.length}</span>}
                      >
                        <button
                          type="button"
                          class="off-inline-hire-btn"
                          onClick={() => setView("admin-agents")}
                        >
                          + Hire
                        </button>
                      </Show>
                    </div>
                    <div class="off-nav-list">
                      <For each={snap().agents}>
                        {(ag) => {
                          const isSelected = () =>
                            view() === "chat" && activeAgentObj()?.name === ag.name;
                          const isLead = () => ag.name === leadName();
                          const stateTxt = () =>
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
                            <div class="off-roster-action-row">
                            <button
                              type="button"
                              class={"off-roster-item " + (isSelected() ? "is-active" : "")}
                              onClick={() => {
                                setSelectedAgent(ag.name);
                                setView("chat");
                              }}
                            >
                              <AgentAvatar
                                size="xs"
                                mood={agentMood(ag, null)}
                                provider={providerColorHint(ag.name)}
                              />
                              <div class="off-roster-meta">
                                <div class="off-roster-head">
                                  <span class="off-roster-name">{ag.name}</span>
                                  <Show when={isLead()}>
                                    <Pill surface="matte" tone="vio" size="xs">
                                      Lead
                                    </Pill>
                                  </Show>
                                </div>
                                <div class="off-roster-sub">{ag.port_type}</div>
                              </div>
                              <span class={"off-mpill " + pillTone()}>{stateTxt()}</span>
                            </button>
                            <Show when={ag.actions.includes("switch_port") && !ag.switching}>
                              <button type="button" class="off-btn off-btn-xs off-roster-swap"
                                aria-label={`Switch ${ag.name} to ${ag.port_type === "tmux" ? "headless" : "tmux"}`}
                                title={`Switch to ${ag.port_type === "tmux" ? "headless" : "tmux"}`}
                                onClick={() => {
                                  setPortSwapModel("");
                                  setPortSwapEffort("");
                                  setPortSwapModal({ agent: ag.name, to: ag.port_type === "tmux" ? "headless" : "tmux", capturedRev: snap().revision });
                                }}>⇄</button>
                            </Show>
                            <Show when={ag.switching}>
                              <span class="off-mpill is-working off-roster-switching">Switching</span>
                            </Show>
                            </div>
                          );
                        }}
                      </For>
                      <For each={queuedHires()}>
                        {(qName) => (
                          <div class="off-roster-item is-queued-row">
                            <div class="off-roster-meta">
                              <div class="off-roster-head">
                                <span class="off-roster-name">{qName}</span>
                              </div>
                              <div class="off-roster-sub">Queued: waiting for host…</div>
                            </div>
                            <span class="off-mpill is-queued">queued</span>
                          </div>
                        )}
                      </For>
                    </div>
                  </div>

                  {/* Capability-Gated ADMIN Section: completely absent when no admin grants */}
                  <Show when={hasAdmin()}>
                    <div>
                      <div class="off-nav-section-label">
                        <span>Admin</span>
                        <span class="off-mpill is-neutral">granted</span>
                      </div>
                      <div class="off-nav-list">
                        <button
                          type="button"
                          class={
                            "off-nav-item " +
                            (view() === "admin-agents" ? "is-active" : "")
                          }
                          onClick={() => setView("admin-agents")}
                        >
                          <Shield size={15} />
                          <span>Agents &amp; Hire</span>
                        </button>
                        <Show when={hasAction("coops")}>
                          <button
                            type="button"
                            class={
                              "off-nav-item " +
                              (view() === "admin-coops" ? "is-active" : "")
                            }
                            onClick={() => setView("admin-coops")}
                          >
                            <KeyRound size={15} />
                            <span>Coops</span>
                            <span class="off-nav-count">{coops().length}</span>
                          </button>
                        </Show>
                      </div>
                    </div>
                  </Show>

                  <div class="off-mt-auto">
                    <div class="off-nav-list">
                      <button
                        type="button"
                        class={
                          "off-nav-item " + (view() === "settings" ? "is-active" : "")
                        }
                        onClick={() => setView("settings")}
                      >
                        <Settings size={15} />
                        <span>Settings</span>
                      </button>
                    </div>
                  </div>
                </SidebarFrame>
              </Show>
            }
            stage={
            <main class="off-main-col">
              <Show when={!isMobile() && sidebarCollapsed() && view() !== "chat"}>
                <div class="off-sidebar-restore-bar">
                  <button
                    type="button"
                    class="off-btn off-btn-xs"
                    aria-label="Expand sidebar"
                    onClick={() => setSidebarCollapsed(false)}
                  >
                    <PanelLeft size={13} />
                    <span>Show sidebar</span>
                  </button>
                </div>
              </Show>
              <Show when={banner()}>
                {(b) => (
                  <div class={"off-top-banner is-" + b().tone}>
                    <span>{b().text}</span>
                    <button
                      type="button"
                      class="off-btn off-btn-xs"
                      onClick={() => setBanner(null)}
                    >
                      Dismiss
                    </button>
                  </div>
                )}
              </Show>

              <Switch>
                <Match when={view() === "overview"}>
                  <Show
                    when={isMobile()}
                    fallback={
                      <OverviewView
                        snapshot={snap()}
                        leadName={leadName()}
                        boards={boards()}
                        conversations={conversations()}
                        alerts={alerts()}
                        boardPolledAgo={boardPolledAgo()}
                        onOpenChat={(ag) => {
                          setSelectedAgent(ag);
                          setView("chat");
                        }}
                        onOpenBoard={(agentTab, ticketRef) => {
                          setBoardAgent(agentTab);
                          setBoardTicketRef(ticketRef || null);
                          setView("board");
                        }}
                        onOpenAlerts={() => setView("alerts")}
                        onOpenConversations={() => setView("conversations")}
                      />
                    }
                  >
                    {/* Mobile Office Tab Home */}
                    <div class="off-stage-col">
                      <header class="off-toolbar">
                        <div class="off-brand-lockup" aria-label="H-Network">
                          <HNetworkPillLogo class="off-brand-logo-sm" />
                          <Pill surface="matte" tone="neutral" size="xs">
                            {snap().office}
                          </Pill>
                        </div>
                        <div class="off-inline-flex">
                          <Show when={hasAdmin()}>
                            <button
                              type="button"
                              class="off-btn off-btn-xs"
                              onClick={() => setView("admin-agents")}
                            >
                              Admin
                            </button>
                          </Show>
                          <button
                            type="button"
                            class="off-btn off-btn-xs"
                            onClick={() => setView("settings")}
                          >
                            Settings
                          </button>
                        </div>
                      </header>
                      <div class="off-stage-body">
                        <div class="off-stage-scroll">
                          <div class="off-mob-home-stack">
                            <div class="off-mob-kpi-row">
                              <div class="off-kpi-card">
                                <div class="off-kpi-label">Active</div>
                                <div class="off-kpi-val">
                                  {
                                    snap().agents.filter(
                                      (a) => a.presence.state === "working",
                                    ).length
                                  }{" "}
                                  / {snap().agents.length}
                                </div>
                              </div>
                              <div class="off-kpi-card">
                                <div class="off-kpi-label">Alerts</div>
                                <div class="off-kpi-val">{alerts().length}</div>
                              </div>
                            </div>

                            <Show when={hasAction("board")}>
                              <TicketsSummaryCard
                                snapshot={snap()}
                                leadName={leadName()}
                                boards={boards()}
                                boardPolledAgo={boardPolledAgo()}
                                isMobile={true}
                                onOpenBoard={(agentTab, ticketRef) => {
                                  setBoardAgent(agentTab);
                                  setBoardTicketRef(ticketRef || null);
                                  setView("board");
                                }}
                              />
                            </Show>

                            <div class="off-section-bar">
                              <div class="off-section-h">Colleagues</div>
                              <span class="off-muted-sm">Tap to open chat</span>
                            </div>

                            <For each={snap().agents}>
                              {(ag) => (
                                <button
                                  type="button"
                                  class="off-agent-card off-mob-agent-btn"
                                  onClick={() => {
                                    setSelectedAgent(ag.name);
                                    setView("chat");
                                  }}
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
                                        <Show when={ag.name === leadName()}>
                                          <Pill surface="matte" tone="vio" size="xs">
                                            Lead
                                          </Pill>
                                        </Show>
                                      </div>
                                      <div class="off-mono off-agent-card-sub">
                                        {ag.port_type}
                                      </div>
                                    </div>
                                    <span
                                      class={
                                        "off-mpill off-ml-auto " +
                                        (ag.paused
                                          ? "is-paused"
                                          : ag.presence.state === "working"
                                            ? "is-working"
                                            : "is-idle")
                                      }
                                    >
                                      {ag.paused ? "paused" : ag.presence.state}
                                    </span>
                                  </div>
                                </button>
                              )}
                            </For>
                          </div>
                        </div>
                      </div>
                    </div>
                  </Show>
                </Match>

                <Match when={view() === "chat" && activeAgentObj()}>
                  {(ag) => {
                    const meta = () => historyMeta()[ag().name];
                    const actTurn = () => activeTurnForAgent();
                    const actTools = () =>
                      actTurn() ? toolsByTurn()[actTurn()!.turn_id] || [] : [];
                    return (
                      <OfficeChatView
                        officeName={snap().office}
                        connections={
                          props.connections && props.connections.length > 0
                            ? props.connections
                            : [
                                {
                                  id: props.connectionId || "office",
                                  kind: "h-mesh",
                                  label: snap().office,
                                },
                              ]
                        }
                        activeConnectionId={props.connectionId || "office"}
                        onSelectConnection={
                          props.onSelectConnection
                            ? handleSelectConnection
                            : undefined
                        }
                        agent={ag()}
                        isLead={ag().name === leadName()}
                        isMobile={isMobile()}
                        hasAdmin={hasAdmin()}
                        theme={theme()}
                        sidebarCollapsed={sidebarCollapsed()}
                        messages={chats()[ag().name] || []}
                        activeTurn={actTurn()}
                        activeTools={actTools()}
                        historyHasMore={Boolean(meta()?.hasMore)}
                        historyLoading={Boolean(meta()?.loading)}
                        historySource={meta()?.source || null}
                        historyStale={Boolean(meta()?.stale)}
                        canDelivery={hasAction("delivery")}
                        deliveryCache={deliveryCache()}
                        agentBoard={
                          boards().find((b) => b.agent === ag().name) || null
                        }
                        inspectorOpen={inspectorOpen()}
                        sending={sending()}
                        onToggleSidebar={() => setSidebarCollapsed((v) => !v)}
                        onCycleTheme={cycleTheme}
                        onToggleInspector={() => setInspectorOpen((v) => !v)}
                        onMobileBack={() => setView("overview")}
                        onLoadOlderHistory={() =>
                          void loadHistory(ag().name, meta()?.nextCursor)
                        }
                        onReloadHistory={() => void loadHistory(ag().name, null)}
                        onSend={(txt, agentName) => void handleSend(txt, agentName)}
                        onSendAttachment={(agentName, ref) => handleSendAttachment(agentName, ref)}
                        onUploadAttachment={uploadOfficeAttachment}
                        onDiscardAttachment={discardOfficeAttachment}
                        onDownloadAttachment={downloadOfficeAttachment}
                        onStop={(tid) => void handleStop(tid)}
                        onCheckDelivery={(tid) =>
                          void checkDelivery({ turn_id: tid })
                        }
                        onOpenBoard={() => {
                          setBoardAgent(ag().name);
                          setView("board");
                        }}
                        onOpenAdmin={() => setView("admin-agents")}
                        onRequestPauseResume={(act) =>
                          setChatPauseModal({
                            agent: ag().name,
                            action: act,
                            capturedRev: snap().revision,
                          })
                        }
                        onRequestPortSwap={(to) => {
                          setPortSwapModel("");
                          setPortSwapEffort("");
                          setPortSwapModal({ agent: ag().name, to, capturedRev: snap().revision });
                        }}
                        swapFailure={swapFailures()[ag().name] || null}
                        onRetryPortSwap={() => {
                          const failure = swapFailures()[ag().name];
                          if (!failure) return;
                          setPortSwapModel("");
                          setPortSwapEffort("");
                          setPortSwapModal({ agent: ag().name, to: failure.to, capturedRev: snap().revision });
                        }}
                        onToast={(text, tone) => pushToast(text, tone)}
                      />
                    );
                  }}
                </Match>

                <Match when={view() === "conversations"}>
                  <ConversationsView
                    messages={conversations()}
                    loading={convLoading()}
                    hasMore={convHasMore()}
                    canDelivery={hasAction("delivery")}
                    deliveryCache={deliveryCache()}
                    isMobile={isMobile()}
                    onLoadOlder={() => void loadConversations(false)}
                    onLookupStream={(sid) =>
                      void checkDelivery({ stream_id: sid })
                    }
                    onDownloadAttachment={downloadOfficeAttachment}
                    onOpenChat={(ag) => {
                      setSelectedAgent(ag);
                      setView("chat");
                    }}
                  />
                </Match>

                <Match when={view() === "board"}>
                  <BoardView
                    snapshot={snap()}
                    boards={boards()}
                    selectedAgent={boardAgent() || BOARD_ALL_TAB}
                    initialTicketRef={boardTicketRef()}
                    polledAgo={boardPolledAgo()}
                    refreshing={boardRefreshing()}
                    canWrite={hasAction("ticket")}
                    isMobile={isMobile()}
                    onSelectAgent={(ag) => setBoardAgent(ag)}
                    onClearInitialTicketRef={() => setBoardTicketRef(null)}
                    onRefresh={() => void refreshBoards()}
                    onCreateTicket={handleCreateTicket}
                    onMutateTicket={handleMutateTicket}
                  />
                </Match>

                <Match when={view() === "alerts"}>
                  <AlertsView
                    alerts={alerts()}
                    agents={snap().agents}
                    turns={snap().turns}
                    canDelivery={hasAction("delivery")}
                    deliveryCache={deliveryCache()}
                    onRefresh={() => {
                      void refreshAlerts();
                      void refreshSnapshot(false);
                    }}
                    onOpenChat={(ag) => {
                      setSelectedAgent(ag);
                      setView("chat");
                    }}
                    onCheckTurnDelivery={(tid) =>
                      void checkDelivery({ turn_id: tid })
                    }
                  />
                </Match>

                <Match when={view() === "admin-agents" && hasAdmin()}>
                  <AdminAgentsView
                    snapshot={snap()}
                    leadName={leadName()}
                    canHire={hasAction("hire")}
                    queuedHires={queuedHires()}
                    onRefresh={() => void refreshSnapshot(false)}
                    onHire={handleHire}
                    onPauseResume={handlePauseResume}
                    onRetire={handleRetire}
                  />
                </Match>

                <Match when={view() === "admin-coops" && hasAdmin() && hasAction("coops")}>
                  <AdminCoopsView
                    snapshot={snap()}
                    coops={coops()}
                    canCreate={hasAction("coop_create")}
                    canRevoke={hasAction("coop_revoke")}
                    onRefresh={() => void refreshCoops()}
                    onCreate={handleCreateCoop}
                    onRevoke={handleRevokeCoop}
                  />
                </Match>

                <Match when={view() === "settings"}>
                  <SettingsView
                    snapshot={snap()}
                    hasAdmin={hasAdmin()}
                    theme={theme()}
                    onSetTheme={setTheme}
                    onSignOut={() => void handleSignOut()}
                  />
                </Match>
              </Switch>

              {/* Mobile Bottom Tab Bar (Office / Feed / Board / Alerts) */}
              <Show when={showMobileTabBar()}>
                <nav class="off-mob-tabbar" aria-label="Office Navigation">
                  <button
                    type="button"
                    class={"off-mob-tab " + (view() === "overview" ? "is-active" : "")}
                    onClick={() => setView("overview")}
                  >
                    <LayoutGrid size={18} />
                    <span>Office</span>
                  </button>
                  <button
                    type="button"
                    class={
                      "off-mob-tab " + (view() === "conversations" ? "is-active" : "")
                    }
                    onClick={() => setView("conversations")}
                  >
                    <MessageSquareText size={18} />
                    <span>Feed</span>
                  </button>
                  <button
                    type="button"
                    class={"off-mob-tab " + (view() === "board" ? "is-active" : "")}
                    onClick={() => setView("board")}
                  >
                    <ListTodo size={18} />
                    <span>Board</span>
                  </button>
                  <button
                    type="button"
                    class={"off-mob-tab " + (view() === "alerts" ? "is-active" : "")}
                    onClick={() => setView("alerts")}
                  >
                    <AlertTriangle size={18} />
                    <Show when={alerts().length > 0}>
                      <span class="off-mob-badge">{alerts().length}</span>
                    </Show>
                    <span>Alerts</span>
                  </button>
                </nav>
              </Show>
            </main>
            }
            overlays={
              <>
                {/* Quick Pause / Resume Confirmation Modal from Chat Toolbar */}
                <Show when={chatPauseModal()}>
                  {(pm) => (
                    <ConfirmModal
                      title={`${pm().action === "pause" ? "Pause" : "Resume"} “${pm().agent}”?`}
                      badge="Queued"
                      revision={snap().revision}
                      capturedRevision={pm().capturedRev}
                      summary={`Queues a ${pm().action} lifecycle request for ${pm().agent}. Refresh snapshot to verify.`}
                      confirmLabel={pm().action === "pause" ? "Confirm pause" : "Confirm resume"}
                      busy={chatPauseBusy()}
                      onCancel={() => setChatPauseModal(null)}
                      onConfirm={async () => {
                        setChatPauseBusy(true);
                        const ok = await handlePauseResume(
                          pm().agent,
                          pm().action,
                          pm().capturedRev,
                        );
                        setChatPauseBusy(false);
                        if (ok) setChatPauseModal(null);
                      }}
                    />
                  )}
                </Show>

                <Show when={portSwapModal()}>
                  {(sm) => {
                    const target = () => snap().agents.find((agent) => agent.name === sm().agent);
                    const from = () => target()?.port_type || "headless";
                    const headlessTarget = () => sm().to === "headless";
                    return <ConfirmModal
                      title={`Switch ${sm().agent}: ${from()} → ${sm().to}?`}
                      badge="Port change"
                      badgeTone="warn"
                      revision={snap().revision}
                      capturedRevision={sm().capturedRev}
                      summary={headlessTarget() ? "The current port will be replaced. The switch waits up to 60 seconds for the running turn to finish. Any omitted model or effort is cleared to the provider default." : "The current port will be replaced. The switch waits up to 60 seconds for the running turn to finish."}
                      confirmLabel={`Confirm ${from()} → ${sm().to}`}
                      busy={portSwapBusy()}
                      onCancel={() => setPortSwapModal(null)}
                      onConfirm={async () => {
                        setPortSwapBusy(true);
                        const ok = await handlePortSwap(sm().agent, sm().to, portSwapModel(), portSwapEffort(), sm().capturedRev);
                        setPortSwapBusy(false);
                        if (ok) setPortSwapModal(null);
                      }}
                    >
                      <Show when={target()?.lead || leadName() === sm().agent}>
                        <div class="off-callout-warn">This colleague is the office lead. The lead role stays after the switch.</div>
                      </Show>
                      <Show when={from() === "tmux" && headlessTarget()}>
                        <div class="off-callout-warn">Keystrokes typed but not sent and any pending permission prompt will be lost.</div>
                      </Show>
                      <Show when={headlessTarget()}>
                        <div class="off-port-swap-pickers">
                          <Show when={(target()?.switch_models || []).length > 0}>
                            <label>Model
                              <select class="off-select" value={portSwapModel()} onChange={(event) => setPortSwapModel(event.currentTarget.value)}>
                                <option value="">Default model</option>
                                <For each={target()?.switch_models || []}>{(model) => <option value={model}>{model}</option>}</For>
                              </select>
                            </label>
                          </Show>
                          <Show when={(target()?.switch_efforts || []).length > 0}>
                            <label>Effort
                              <select class="off-select" value={portSwapEffort()} onChange={(event) => setPortSwapEffort(event.currentTarget.value as EffortKind | "")}>
                                <option value="">Default effort</option>
                                <For each={target()?.switch_efforts || []}>{(effort) => <option value={effort}>{effort}</option>}</For>
                              </select>
                            </label>
                          </Show>
                        </div>
                      </Show>
                    </ConfirmModal>;
                  }}
                </Show>

                <CommandPalette
                  open={paletteOpen()}
                  placeholder={
                    (props.connections?.length || 0) > 1
                      ? "Search connections, colleagues, views, commands…"
                      : "Search colleagues, views, admin, theme…"
                  }
                  onClose={() => setPaletteOpen(false)}
                  commands={paletteCommands()}
                />

                <ToastStack items={toasts()} />
              </>
            }
          />
          );
        }}
      </Show>
    </Show>
  );
}
