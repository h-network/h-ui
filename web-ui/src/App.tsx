import {
  For,
  Show,
  createEffect,
  createMemo,
  createSignal,
  onCleanup,
  onMount,
} from "solid-js";
import { createStore, produce } from "solid-js/store";
import {
  Activity,
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Check,
  ChevronDown,
  Clock,
  Command,
  Copy,
  Monitor,
  Moon,
  PanelLeft,
  RotateCw,
  Search,
  SlidersHorizontal,
  Square,
  Sun,
  X,
} from "lucide-solid";
import { ActivityTimeline } from "./shared/ActivityTimeline";
import { AppShell } from "./shared/AppShell";
import {
  AgentAvatar,
  SplitPillMascot,
  type AvatarMood,
} from "./components/AgentAvatar";
import { HNetworkPillLogo } from "./components/BrandMarks";
import {
  CommandPalette,
  type PaletteCommand,
} from "./shared/CommandPalette";
import {
  ConnectionSwitcher,
  connectionModeLabel,
} from "./shared/ConnectionSwitcher";
import { ExpandedBlockModal } from "./shared/ExpandedBlockModal";
import { RichContent } from "./shared/RichContent";
import { ToastStack } from "./shared/ToastStack";
import { UnifiedHeader } from "./shared/UnifiedHeader";
import {
  ComposerQuickRow,
  type ComposerMenuKind,
} from "./components/ComposerQuickRow";
import { ComposerStagedTray, IntegratedComposer } from "./components/IntegratedComposer";
import type { StagedUpload } from "./components/IntegratedComposer";
import { AttachmentRows } from "./components/AttachmentRows";
import { ContextPanel, type InspectorTab } from "./components/ContextPanel";
import { HistoryDrawer, PillLoader } from "./components/HistoryDrawer";
import {
  ExchangeStageTab,
  HistoryTimelineTab,
} from "./components/HistoryStageView";
import { copyText } from "./lib/clipboard";
import {
  classifyStep,
  formatStepCount,
  summarizeSteps,
} from "./lib/activity";
import {
  BUSY_EXTERNAL_TEXT,
  BUSY_OWN_TEXT,
  MAX_ACTIVITY_STEPS,
  SESSION_EXPIRED_TEXT,
  UNCERTAIN_TEXT,
  createGatewayClient,
  randomHex32,
} from "./lib/gateway";
import {
  formatLocalTimestamp,
  formatNowLocal,
  formatTooltipTimestamp,
  mergeHistoryNewestFirst,
  sortHistoryChronological,
} from "./lib/historyTime";
import {
  historyExchangeKey,
  type ActivityStep,
  type AttachmentRef,
  type AssistantTurnEntry,
  type BannerItem,
  type ChatSnapshot,
  type ConnectionItem,
  type ExpandedBlockState,
  type HistoryExchange,
  type SnapshotResponse,
  type StageTab,
  type StatusCheckResult,
  type ThemeMode,
  type TimelineEntry,
  type ToastItem,
  type TurnTerminalPayload,
  type UsagePayload,
} from "./lib/types";

const MAX_EXTRA_STAGE_TABS = 6;

const RECONNECT_BASE_MS = 1000;
const RECONNECT_MAX_MS = 30000;

const SUGGESTIONS = [
  {
    icon: "✦",
    tone: "sky",
    title: "Summarize workspace",
    desc: "Inspect active files, git status, and key structure",
    prompt: "Summarize the current workspace and recent changes.",
  },
  {
    icon: "✓",
    tone: "ok",
    title: "Status table & flow",
    desc: "Generate a structured readiness table and Mermaid flowchart",
    prompt:
      "Create a concise markdown status table and a mermaid flowchart of the current pipeline.",
  },
  {
    icon: "↗",
    tone: "warm",
    title: "Audit config & tests",
    desc: "Check runtime defaults and summarize verification checks",
    prompt: "Check the current runtime configuration and summarize test status.",
  },
  {
    icon: "⚙",
    tone: "vio",
    title: "Inspect host posture",
    desc: "Review startup profile, MCP injection, and history recall limits",
    prompt: "Inspect the current host settings and explain active limits.",
  },
];

function nowClock(): string {
  return formatNowLocal();
}

function nowStepClock(): string {
  const d = new Date();
  return d.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export interface AppProps {
  initialCsrf?: string | null;
  initialConnections?: ConnectionItem[];
  activeConnectionId?: string | null;
  onSelectConnection?: (id: string) => void;
  theme?: ThemeMode;
  onThemeChange?: (mode: ThemeMode) => void;
}

export function App(props: AppProps = {}) {
  const [connections, setConnections] = createSignal<ConnectionItem[]>(
    props.initialConnections || [],
  );
  const [activeConnId, setActiveConnId] = createSignal<string | null>(
    props.activeConnectionId || props.initialConnections?.[0]?.id || null,
  );
  const [snapshot, setSnapshot] = createSignal<ChatSnapshot | null>(null);
  const [statusLabel, setStatusLabel] = createSignal("Connecting…");
  const [statusTone, setStatusTone] = createSignal<
    "ready" | "connecting" | "expired"
  >("connecting");
  const [streamConnected, setStreamConnected] = createSignal(false);
  const [sessionExpired, setSessionExpired] = createSignal(false);
  const [activeTurnId, setActiveTurnId] = createSignal<string | null>(null);

  const [entries, setEntries] = createStore<TimelineEntry[]>([]);
  const [banners, setBanners] = createStore<BannerItem[]>([]);
  const [toasts, setToasts] = createStore<ToastItem[]>([]);

  const [draft, setDraft] = createSignal("");
  const [stagedUploads, setStagedUploads] = createSignal<StagedUpload[]>([]);
  const [unavailableAttachments, setUnavailableAttachments] = createSignal<Set<string>>(new Set());
  const [dropOverlay, setDropOverlay] = createSignal(false);
  const cancelledUploads = new Set<string>();
  const [pinnedToBottom, setPinnedToBottom] = createSignal(true);
  const [unreadStreamCount, setUnreadStreamCount] = createSignal(0);
  const [localThemeMode, setLocalThemeMode] = createSignal<ThemeMode>(
    props.theme || "system",
  );
  const themeMode = () => props.theme ?? localThemeMode();
  function setThemeMode(m: ThemeMode) {
    setLocalThemeMode(m);
    props.onThemeChange?.(m);
  }
  const [recentSuccess, setRecentSuccess] = createSignal(false);
  const [popoverOpen, setPopoverOpen] = createSignal(false);
  const [composerMenu, setComposerMenu] = createSignal<ComposerMenuKind>(null);
  const [popCliFilter, setPopCliFilter] = createSignal("");
  const [popModelFilter, setPopModelFilter] = createSignal("");
  const [popEffortFilter, setPopEffortFilter] = createSignal("");

  const [panelCollapsed, setPanelCollapsed] = createSignal(false);
  const [panelSize, setPanelSize] = createSignal<"sm" | "md" | "lg">("md");
  const [mobilePanelOpen, setMobilePanelOpen] = createSignal(false);
  const [inspectorTab, setInspectorTab] = createSignal<InspectorTab>("settings");
  const [paletteOpen, setPaletteOpen] = createSignal(false);
  const [expandedBlock, setExpandedBlock] =
    createSignal<ExpandedBlockState | null>(null);

  // Usage & History panel state
  const [usage, setUsage] = createSignal<UsagePayload | null>(null);
  const [usageLoading, setUsageLoading] = createSignal(false);
  const [usageError, setUsageError] = createSignal<string | null>(null);

  const [historyRows, setHistoryRows] = createSignal<HistoryExchange[]>([]);
  const [historyNextCursor, setHistoryNextCursor] = createSignal<string | null>(
    null,
  );
  const [historyHasMore, setHistoryHasMore] = createSignal(false);
  const [historyLoading, setHistoryLoading] = createSignal(false);
  const [historyError, setHistoryError] = createSignal<string | null>(null);
  const [historyCanReset, setHistoryCanReset] = createSignal(false);
  const [historyLoadedOnce, setHistoryLoadedOnce] = createSignal(false);
  const [historyDrawerOpen, setHistoryDrawerOpen] = createSignal(false);
  const [loadingOlderInChat, setLoadingOlderInChat] = createSignal(false);

  const [stageTabs, setStageTabs] = createSignal<StageTab[]>([
    { id: "chat", kind: "chat", title: "Chat" },
  ]);
  const [activeStageTabId, setActiveStageTabId] = createSignal<string>("chat");
  const [highlightedKey, setHighlightedKey] = createSignal<string | null>(null);

  const [copiedTurnId, setCopiedTurnId] = createSignal<string | null>(null);

  let streamCursor: string | null = null;
  let eventSource: EventSource | null = null;
  let reconnectTimer: number | null = null;
  let successTimer: number | null = null;
  let reconnectAttempt = 0;
  let pendingDraftKey: string | null = null;
  let pendingUserEntryId: string | null = null;
  let scrollEl: HTMLElement | undefined;
  let promptEl: HTMLTextAreaElement | undefined;
  let uidCounter = 0;

  const stepIndexByTurn = new Map<string, Map<string, number>>();
  const pendingDraftBuffers = new Map<string, { segmentId: string | null; text: string }>();
  let rafScheduled = false;

  function nextId(prefix: string): string {
    uidCounter += 1;
    return `${prefix}-${uidCounter}`;
  }

  function pushToast(
    text: string,
    tone: ToastItem["tone"] = "info",
    ms = 2200,
  ): void {
    const id = nextId("toast");
    setToasts(
      produce((list) => {
        list.push({ id, text, tone });
        while (list.length > 2) list.shift();
      }),
    );
    window.setTimeout(() => {
      setToasts(
        produce((list) => {
          const idx = list.findIndex((t) => t.id === id);
          if (idx >= 0) list.splice(idx, 1);
        }),
      );
    }, ms);
  }

  function addBanner(banner: Omit<BannerItem, "id">): void {
    setBanners(produce((list) => list.push({ ...banner, id: nextId("ban") })));
  }

  function clearBanners(): void {
    setBanners([]);
  }

  function appendNotice(text: string, tone: "info" | "warn" | "error" = "info"): void {
    setEntries(
      produce((list) => {
        list.push({
          id: nextId("notice"),
          kind: "notice",
          text,
          tone,
          timestamp: nowClock(),
        });
      }),
    );
    noteStreamedItem();
    maybeAutoScroll();
  }

  function noteStreamedItem(): void {
    if (!pinnedToBottom() && activeStageTabId() === "chat") {
      setUnreadStreamCount((n) => n + 1);
    }
  }

  function scrollToBottom(instant = false): void {
    if (!scrollEl) return;
    const reduced =
      instant ||
      (typeof window.matchMedia === "function" &&
        window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    if (typeof scrollEl.scrollTo === "function") {
      scrollEl.scrollTo({
        top: scrollEl.scrollHeight,
        behavior: reduced ? "auto" : "smooth",
      });
    } else {
      scrollEl.scrollTop = scrollEl.scrollHeight;
    }
  }

  function jumpToBottomAndFollow(): void {
    setPinnedToBottom(true);
    setUnreadStreamCount(0);
    queueMicrotask(() => {
      scrollToBottom(false);
    });
  }

  function maybeAutoScroll(): void {
    if (!scrollEl) return;
    if (pinnedToBottom()) {
      queueMicrotask(() => {
        if (scrollEl) scrollEl.scrollTop = scrollEl.scrollHeight;
      });
    }
  }

  function handleSessionExpired(): void {
    if (sessionExpired()) return;
    setSessionExpired(true);
    gateway.clearCsrf();
    closeEventSource();
    setStatusLabel("Expired");
    setStatusTone("expired");
    clearBanners();
    addBanner({ kind: "error", text: SESSION_EXPIRED_TEXT });
  }

  const gateway = createGatewayClient(handleSessionExpired);

  function activeConnLabel(): string {
    const id = activeConnId();
    const match = connections().find((c) => c.id === id);
    return match ? match.label : "h-agent";
  }

  const canSend = createMemo(() => {
    const snap = snapshot();
    return (
      !sessionExpired() &&
      streamConnected() &&
      Boolean(snap) &&
      !activeTurnId() &&
      Boolean(snap?.effective_actions.includes("submit"))
    );
  });

  const latestAssistantEntry = createMemo<AssistantTurnEntry | null>(() => {
    for (let i = entries.length - 1; i >= 0; i -= 1) {
      const e = entries[i];
      if (e.kind === "assistant") return e;
    }
    return null;
  });

  const hasExternalBusy = createMemo(
    () =>
      latestAssistantEntry()?.phase === "busy" ||
      banners.some((b) => b.text.includes("another client")),
  );

  const avatarMood = createMemo<AvatarMood>(() => {
    if (
      sessionExpired() ||
      statusTone() === "expired" ||
      banners.some((b) => b.kind === "error") ||
      latestAssistantEntry()?.phase === "failed" ||
      latestAssistantEntry()?.phase === "rejected"
    ) {
      return "error";
    }
    if (activeTurnId()) return "working";
    if (
      statusTone() === "connecting" ||
      banners.some((b) => b.kind === "warn") ||
      latestAssistantEntry()?.phase === "uncertain" ||
      latestAssistantEntry()?.phase === "busy"
    ) {
      return "waiting";
    }
    if (recentSuccess()) return "success";
    return "idle";
  });

  const modelEffortSummary = createMemo(() => {
    const snap = snapshot();
    if (!snap) return { primary: "Connecting…", effort: "" };
    const prov = snap.providers.find((p) => p.name === snap.selected_provider);
    const model = prov?.model_fixed || snap.tuning?.model || null;
    const primary = model || snap.selected_provider || "h-agent";
    const eff = snap.tuning?.effort;
    const effort =
      eff === "" ? "CLI default" : eff ? eff : prov?.efforts?.length ? "Default" : "";
    return { primary, effort };
  });

  const recallRingText = createMemo(() => {
    const snap = snapshot();
    if (!snap) return "—";
    const t = snap.tuning?.history_turns;
    if (t === 0) return "0t";
    if (typeof t === "number") return `${t}t`;
    const def = snap.history_limits?.turns_default;
    return typeof def === "number" ? `${def}t` : "on";
  });

  // Apply explicit theme override (in memory only, no browser storage)
  createEffect(() => {
    const mode = themeMode();
    const root = document.documentElement;
    if (mode === "system") {
      root.removeAttribute("data-theme");
    } else {
      root.setAttribute("data-theme", mode);
    }
  });

  const activeTurnEntry = createMemo(() => {
    const tid = activeTurnId();
    if (!tid) return null;
    const found = entries.find(
      (e) => e.kind === "assistant" && e.turnId === tid,
    );
    return found?.kind === "assistant" ? found : null;
  });

  const activeTurnSummary = createMemo(() => {
    const entry = activeTurnEntry();
    if (!entry) return null;
    return summarizeSteps(entry.steps, entry.settled);
  });

  const workingChipLabel = createMemo(() => {
    if (!activeTurnId()) return statusLabel();
    const sum = activeTurnSummary();
    const count = sum?.total || 0;
    if (count > 0) {
      return `Working · ${formatStepCount(count)}`;
    }
    return "Working…";
  });

  // Live tab title while working: "Working · N pills — H-Network" (restores cleanly on settle)
  createEffect(() => {
    if (activeTurnId()) {
      document.title = `${workingChipLabel()} — H-Network`;
    } else {
      document.title = "H-Network";
    }
  });

  // ---- Turn state helpers ----

  function findAssistantIndex(turnId: string): number {
    return entries.findIndex(
      (e) => e.kind === "assistant" && e.turnId === turnId,
    );
  }

  function ensureAssistantTurn(
    turnId: string,
    provider?: string | null,
  ): number {
    const existing = findAssistantIndex(turnId);
    if (existing >= 0) return existing;
    const provName = provider || snapshot()?.selected_provider || "agent";
    const card: AssistantTurnEntry = {
      id: nextId("asst"),
      kind: "assistant",
      turnId,
      provider: provName,
      phase: "thinking",
      cancellable: true,
      stopping: false,
      settled: false,
      timestamp: nowClock(),
      completedAtIso: new Date().toISOString(),
      segmentId: null,
      bodyText: "",
      steps: [],
      activityOpen: false,
      warningText: null,
      errorText: null,
      canCheckStatus: false,
      checkInFlight: false,
      recoveredNote: null,
    };
    setEntries(produce((list) => list.push(card)));
    maybeAutoScroll();
    return entries.length - 1;
  }

  function addActivityStep(
    turnId: string,
    step: ActivityStep,
    fromLiveEvent = false,
  ): void {
    const idx = findAssistantIndex(turnId);
    if (idx < 0) return;
    let map = stepIndexByTurn.get(turnId);
    if (!map) {
      map = new Map<string, number>();
      stepIndexByTurn.set(turnId, map);
    }
    const callId = step.call_id || null;
    const ts = fromLiveEvent ? nowStepClock() : step.updatedAt || null;
    setEntries(
      idx,
      produce((entry) => {
        if (entry.kind !== "assistant") return;
        if (callId && map!.has(callId)) {
          const sIdx = map!.get(callId)!;
          const prev = entry.steps[sIdx];
          if (prev) {
            entry.steps[sIdx] = {
              call_id: callId,
              kind: step.kind || prev.kind,
              name: step.name || prev.name,
              state: step.state || "completed",
              updatedAt: ts || prev.updatedAt || null,
            };
            return;
          }
        }
        const newIdx = entry.steps.length;
        entry.steps.push({
          call_id: callId,
          kind: step.kind || "tool",
          name: step.name || null,
          state: step.state || "started",
          updatedAt: ts,
        });
        if (callId) map!.set(callId, newIdx);
      }),
    );
    if (fromLiveEvent) noteStreamedItem();
    maybeAutoScroll();
  }

  function markReceipt(turnId: string): void {
    const idx = entries.findIndex(
      (e) => e.kind === "user" && e.turnId === turnId,
    );
    if (idx >= 0) {
      setEntries(
        idx,
        produce((e) => {
          if (e.kind === "user") e.accepted = true;
        }),
      );
    }
  }

  function scheduleDraftFlush(): void {
    if (rafScheduled) return;
    rafScheduled = true;
    window.requestAnimationFrame(() => {
      rafScheduled = false;
      let changed = false;
      pendingDraftBuffers.forEach((buf, tid) => {
        const idx = findAssistantIndex(tid);
        if (idx >= 0) {
          const prevEntry = entries[idx];
          if (
            prevEntry &&
            prevEntry.kind === "assistant" &&
            !prevEntry.settled &&
            prevEntry.bodyText !== buf.text
          ) {
            changed = true;
          }
          setEntries(
            idx,
            produce((e) => {
              if (e.kind === "assistant" && !e.settled) {
                e.segmentId = buf.segmentId;
                e.bodyText = buf.text;
              }
            }),
          );
        }
      });
      if (changed) noteStreamedItem();
      maybeAutoScroll();
    });
  }

  function settleTurn(
    turnId: string,
    terminal: TurnTerminalPayload,
    fromLiveEvent = false,
  ): void {
    const idx = ensureAssistantTurn(turnId, snapshot()?.selected_provider);
    pendingDraftBuffers.delete(turnId);
    if (activeTurnId() === turnId) {
      setActiveTurnId(null);
    }

    const outcome = terminal.outcome || "uncertain";
    setEntries(
      idx,
      produce((e) => {
        if (e.kind !== "assistant") return;
        e.settled = true;
        e.stopping = false;
        e.warningText = null;
        e.errorText = null;
        e.canCheckStatus = false;
        e.attachments = terminal.attachments || [];
        e.attachmentError = terminal.attachment_error || null;
        e.steps.forEach((step) => {
          if (step.state !== "completed" && step.state !== "failed") {
            step.state =
              outcome === "failed"
                ? "failed"
                : outcome === "completed"
                  ? "completed"
                  : step.kind === "input"
                    ? "completed"
                    : step.state;
          }
        });

        if (outcome === "completed") {
          const settledAt = new Date();
          e.phase = "completed";
          e.timestamp = formatLocalTimestamp(settledAt);
          e.completedAtIso = settledAt.toISOString();
          e.bodyText =
            terminal.final_text && terminal.final_text.trim()
              ? terminal.final_text
              : "Completed without text.";
          if (successTimer !== null) window.clearTimeout(successTimer);
          setRecentSuccess(true);
          successTimer = window.setTimeout(() => {
            setRecentSuccess(false);
            successTimer = null;
          }, 3600);
        } else if (outcome === "cancelled") {
          e.phase = "cancelled";
          e.bodyText =
            e.bodyText && e.bodyText.trim()
              ? `${e.bodyText}\n\n⏹ Stopped.`
              : "⏹ Stopped.";
        } else if (outcome === "failed") {
          e.phase = "failed";
          if (terminal.storage_failed) {
            e.warningText = "Could not save this exchange.";
            if (terminal.final_text && terminal.final_text.trim()) {
              e.bodyText = terminal.final_text;
            } else {
              e.bodyText = "";
              e.errorText =
                terminal.error_message || "Run failed · storage_failed";
            }
          } else {
            e.bodyText = "";
            e.errorText =
              terminal.error_message ||
              `Run failed · ${terminal.error_code || "run_failed"}`;
          }
        } else {
          e.phase = "uncertain";
          e.bodyText = "";
          e.warningText = UNCERTAIN_TEXT;
          e.canCheckStatus = Boolean(terminal.can_check_status);
        }
      }),
    );
    if (fromLiveEvent) noteStreamedItem();
    maybeAutoScroll();
    if (snapshot()?.effective_actions.includes("usage")) {
      void loadUsage();
    }
  }

  function applyStatusCheckToCard(turnId: string, result: StatusCheckResult): void {
    const idx = findAssistantIndex(turnId);
    if (idx < 0) return;
    setEntries(
      idx,
      produce((e) => {
        if (e.kind !== "assistant") return;
        e.canCheckStatus = false;
        e.checkInFlight = false;
        if (result.outcome === "running") {
          e.warningText = "Run is still in progress.";
          return;
        }
        if (result.outcome === "completed") {
          e.phase = "completed";
          e.warningText = null;
          e.errorText = null;
          e.recoveredNote = "Recovered";
          e.bodyText =
            result.final_text && result.final_text.trim()
              ? result.final_text
              : "Completed without text.";
          return;
        }
        if (result.outcome === "cancelled") {
          e.phase = "cancelled";
          e.warningText = "⏹ Stopped.";
          return;
        }
        if (result.outcome === "failed") {
          e.phase = "failed";
          if (result.storage_failed) {
            e.warningText = "Could not save this exchange.";
            if (result.final_text && result.final_text.trim()) {
              e.bodyText = result.final_text;
            }
          } else {
            e.warningText = null;
            e.errorText =
              result.error_message ||
              `Run failed · ${result.error_code || "run_failed"}`;
          }
          return;
        }
        e.warningText = UNCERTAIN_TEXT;
      }),
    );
  }

  async function runTurnCheck(turnId: string): Promise<void> {
    const connId = activeConnId();
    if (!connId) return;
    const idx = findAssistantIndex(turnId);
    if (idx >= 0) {
      setEntries(
        idx,
        produce((e) => {
          if (e.kind === "assistant") e.checkInFlight = true;
        }),
      );
    }
    try {
      const res = await gateway.checkStatus(connId, turnId);
      if (!res.ok || !res.data) {
        const msg = res.data?.error?.message || "Status check unavailable.";
        if (idx >= 0) {
          setEntries(
            idx,
            produce((e) => {
              if (e.kind === "assistant") {
                e.canCheckStatus = false;
                e.checkInFlight = false;
                e.warningText = msg;
              }
            }),
          );
        }
        return;
      }
      applyStatusCheckToCard(turnId, res.data);
    } catch {
      if (idx >= 0) {
        setEntries(
          idx,
          produce((e) => {
            if (e.kind === "assistant") {
              e.canCheckStatus = false;
              e.checkInFlight = false;
              e.warningText = "Could not reach gateway to check status.";
            }
          }),
        );
      }
    }
  }

  async function runBannerCheck(bannerId: string, turnId: string): Promise<void> {
    const connId = activeConnId();
    if (!connId) return;
    const bIdx = banners.findIndex((b) => b.id === bannerId);
    if (bIdx < 0) return;
    setBanners(bIdx, "checking", true);
    try {
      const res = await gateway.checkStatus(connId, turnId);
      if (!res.ok || !res.data) {
        setBanners(
          bIdx,
          "resolvedText",
          res.data?.error?.message || "Status check unavailable.",
        );
        return;
      }
      const r = res.data;
      if (r.outcome === "completed") {
        setBanners(bIdx, "resolvedText", "Recovered completed reply.");
        const tid = ensureAssistantTurn(turnId, snapshot()?.selected_provider);
        setEntries(
          tid,
          produce((e) => {
            if (e.kind === "assistant") {
              e.settled = true;
              e.phase = "completed";
              e.recoveredNote = "Recovered";
              e.bodyText =
                r.final_text && r.final_text.trim()
                  ? r.final_text
                  : "Completed without text.";
            }
          }),
        );
      } else if (r.outcome === "running") {
        setBanners(bIdx, "resolvedText", "Run is still in progress.");
      } else if (r.outcome === "cancelled") {
        setBanners(bIdx, "resolvedText", "⏹ Stopped.");
      } else if (r.outcome === "failed") {
        setBanners(
          bIdx,
          "resolvedText",
          r.storage_failed
            ? "Could not save this exchange."
            : r.error_message || `Run failed · ${r.error_code || "run_failed"}`,
        );
      } else {
        setBanners(bIdx, "resolvedText", UNCERTAIN_TEXT);
      }
    } catch {
      setBanners(bIdx, "resolvedText", "Status check failed.");
    }
  }

  // ---- Snapshot hydration & SSE ----

  function applySnapshot(snap: ChatSnapshot): void {
    setSnapshot(snap);
    if (snap.active_turn_id) {
      setActiveTurnId(snap.active_turn_id);
    }
  }

  function hydrateFromSnapshotPayload(payload: SnapshotResponse): void {
    if (!payload?.snapshot) return;
    applySnapshot(payload.snapshot);
    streamCursor = payload.cursor || null;

    if (!sessionExpired()) {
      clearBanners();
    }

    const turn = payload.turn || null;
    if (!turn && !payload.snapshot.active_turn_id) {
      setActiveTurnId(null);
    }

    if (turn?.turn_id) {
      const idx = ensureAssistantTurn(turn.turn_id, turn.provider);
      stepIndexByTurn.set(turn.turn_id, new Map());
      setEntries(
        idx,
        produce((e) => {
          if (e.kind !== "assistant") return;
          e.steps = [];
          if (turn.draft) {
            e.segmentId = turn.segment_id || "0";
            e.bodyText = turn.draft;
          }
        }),
      );
      if (Array.isArray(turn.activity)) {
        turn.activity.forEach((step) => addActivityStep(turn.turn_id, step));
      }

      if (turn.terminal) {
        settleTurn(turn.turn_id, turn.terminal);
      } else if (turn.phase === "uncertain") {
        settleTurn(turn.turn_id, { outcome: "uncertain", can_check_status: false });
      } else if (turn.phase === "busy") {
        if (activeTurnId() === turn.turn_id) setActiveTurnId(null);
        setEntries(
          idx,
          produce((e) => {
            if (e.kind !== "assistant") return;
            e.settled = true;
            e.phase = "busy";
            e.activityOpen = false;
            e.warningText = BUSY_EXTERNAL_TEXT;
          }),
        );
      } else if (turn.phase === "rejected") {
        if (activeTurnId() === turn.turn_id) setActiveTurnId(null);
        setEntries(
          idx,
          produce((e) => {
            if (e.kind !== "assistant") return;
            e.settled = true;
            e.phase = "rejected";
            e.activityOpen = false;
            e.errorText = "Request rejected.";
          }),
        );
      } else if (
        turn.phase === "thinking" ||
        turn.phase === "accepted" ||
        turn.phase === "stopping"
      ) {
        setActiveTurnId(turn.turn_id);
        setEntries(
          idx,
          produce((e) => {
            if (e.kind !== "assistant") return;
            e.phase =
              turn.phase === "stopping"
                ? "stopping"
                : turn.phase === "accepted"
                  ? "working"
                  : "thinking";
            e.stopping = turn.phase === "stopping";
          }),
        );
      } else {
        if (activeTurnId() === turn.turn_id) setActiveTurnId(null);
        setEntries(
          idx,
          produce((e) => {
            if (e.kind === "assistant") e.settled = true;
          }),
        );
      }
    }

    const checks = Array.isArray(payload.checks) ? payload.checks : [];
    checks.forEach((tid) => {
      if (findAssistantIndex(tid) >= 0) return;
      addBanner({
        kind: "warn",
        text: "A previous run was interrupted before finishing. Check status before repeating.",
        checkTurnId: tid,
      });
    });
  }

  function clearReconnectTimer(): void {
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  }

  function closeEventSource(): void {
    clearReconnectTimer();
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
    setStreamConnected(false);
  }

  function scheduleStreamReconnect(): void {
    if (sessionExpired() || !activeConnId() || reconnectTimer !== null) return;
    const exp = Math.min(
      RECONNECT_MAX_MS,
      RECONNECT_BASE_MS * Math.pow(2, Math.min(reconnectAttempt, 6)),
    );
    reconnectAttempt += 1;
    const delayMs = Math.round(exp * (0.5 + Math.random() * 0.5));
    setStatusLabel("Reconnecting…");
    setStatusTone("connecting");
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null;
      if (sessionExpired() || !activeConnId()) return;
      void loadSnapshotAndStream();
    }, delayMs);
  }

  function openEventSource(): void {
    closeEventSource();
    const connId = activeConnId();
    if (sessionExpired() || !connId) return;
    const es = new EventSource(gateway.eventsUrl(connId, streamCursor));
    eventSource = es;

    es.onopen = () => {
      if (eventSource !== es) return;
      reconnectAttempt = 0;
      clearReconnectTimer();
      setStreamConnected(true);
      setStatusLabel("Connected");
      setStatusTone("ready");
    };

    es.onerror = async () => {
      if (eventSource !== es) return;
      setStreamConnected(false);
      if (sessionExpired()) return;
      setStatusLabel("Reconnecting…");
      setStatusTone("connecting");
      try {
        await gateway.probeSession();
      } catch {
        // Transient disconnect; reconnect below if EventSource closed.
      }
      if (sessionExpired() || eventSource !== es) return;
      if (es.readyState === EventSource.CLOSED) {
        closeEventSource();
        scheduleStreamReconnect();
      }
    };

    function bind<T>(name: string, handler: (data: T) => void): void {
      es.addEventListener(name, (ev) => {
        const mev = ev as MessageEvent;
        if (mev.lastEventId) streamCursor = mev.lastEventId;
        let data = {} as T;
        if (mev.data) {
          try {
            data = JSON.parse(mev.data) as T;
          } catch {
            return;
          }
        }
        handler(data);
      });
    }

    bind<{ snapshot?: ChatSnapshot }>("StateChanged", (ev) => {
      if (ev.snapshot) applySnapshot(ev.snapshot);
    });

    bind<{ turn_id: string; provider?: string; cancellable?: boolean }>(
      "TurnStarted",
      (ev) => {
        setActiveTurnId(ev.turn_id);
        if (pendingUserEntryId) {
          const uIdx = entries.findIndex((e) => e.id === pendingUserEntryId);
          if (uIdx >= 0) {
            setEntries(
              uIdx,
              produce((e) => {
                if (e.kind === "user" && !e.turnId) e.turnId = ev.turn_id;
              }),
            );
          }
          pendingUserEntryId = null;
        }
        const idx = ensureAssistantTurn(ev.turn_id, ev.provider);
        setEntries(
          idx,
          produce((e) => {
            if (e.kind === "assistant") {
              e.cancellable = ev.cancellable !== false;
            }
          }),
        );
        noteStreamedItem();
      },
    );

    bind<{ turn_id: string }>("TurnAccepted", (ev) => {
      markReceipt(ev.turn_id);
      const idx = findAssistantIndex(ev.turn_id);
      if (idx >= 0) {
        setEntries(
          idx,
          produce((e) => {
            if (e.kind === "assistant" && !e.settled) e.phase = "working";
          }),
        );
      }
    });

    bind<{ turn_id: string; scope?: string }>("TurnBusy", (ev) => {
      if (ev.scope === "external") {
        const idx = findAssistantIndex(ev.turn_id);
        if (idx >= 0) {
          setEntries(
            idx,
            produce((e) => {
              if (e.kind !== "assistant") return;
              e.settled = true;
              e.phase = "busy";
              e.warningText = BUSY_EXTERNAL_TEXT;
            }),
          );
        } else {
          appendNotice(BUSY_EXTERNAL_TEXT, "warn");
        }
        if (activeTurnId() === ev.turn_id) setActiveTurnId(null);
      } else {
        appendNotice(BUSY_OWN_TEXT, "warn");
      }
    });

    bind<{ turn_id: string; message?: string; reason_code?: string }>(
      "TurnRejected",
      (ev) => {
        const msg =
          ev.message || `Request rejected · ${ev.reason_code || "rejected"}`;
        const idx = findAssistantIndex(ev.turn_id);
        if (idx >= 0) {
          setEntries(
            idx,
            produce((e) => {
              if (e.kind !== "assistant") return;
              e.settled = true;
              e.phase = "rejected";
              e.errorText = msg;
            }),
          );
        } else {
          appendNotice(msg, "error");
        }
        if (activeTurnId() === ev.turn_id) setActiveTurnId(null);
      },
    );

    bind<{ turn_id: string }>("TurnStopping", (ev) => {
      const idx = findAssistantIndex(ev.turn_id);
      if (idx >= 0) {
        setEntries(
          idx,
          produce((e) => {
            if (e.kind === "assistant") {
              e.stopping = true;
              e.phase = "stopping";
            }
          }),
        );
      }
    });

    bind<ActivityStep & { turn_id: string }>("TurnProgress", (ev) => {
      addActivityStep(ev.turn_id, ev, true);
    });

    bind<{ turn_id: string; segment_id?: string; delta?: string }>(
      "TurnTextDelta",
      (ev) => {
        const idx = findAssistantIndex(ev.turn_id);
        if (idx < 0) return;
        const current = entries[idx];
        if (current.kind !== "assistant" || current.settled) return;
        const seg = ev.segment_id ?? null;
        let buf = pendingDraftBuffers.get(ev.turn_id);
        if (!buf) {
          buf = { segmentId: current.segmentId, text: current.bodyText };
          pendingDraftBuffers.set(ev.turn_id, buf);
        }
        if (buf.segmentId !== seg) {
          buf.segmentId = seg;
          buf.text = "";
        }
        buf.text += typeof ev.delta === "string" ? ev.delta : "";
        scheduleDraftFlush();
      },
    );

    bind<{ turn_id: string; segment_id?: string; text?: string }>(
      "TurnTextReplace",
      (ev) => {
        const idx = findAssistantIndex(ev.turn_id);
        if (idx < 0) return;
        const current = entries[idx];
        if (current.kind !== "assistant" || current.settled) return;
        pendingDraftBuffers.set(ev.turn_id, {
          segmentId: ev.segment_id ?? null,
          text: typeof ev.text === "string" ? ev.text : "",
        });
        scheduleDraftFlush();
      },
    );

    bind<TurnTerminalPayload & { turn_id: string }>("TurnTerminal", (ev) => {
      settleTurn(ev.turn_id, ev, true);
    });

    bind("reset", async () => {
      closeEventSource();
      setStatusLabel("Resyncing…");
      setStatusTone("connecting");
      await loadSnapshotAndStream();
    });
  }

  async function refreshSnapshotOnly(): Promise<void> {
    const connId = activeConnId();
    if (!connId) return;
    const res = await gateway.getSnapshot(connId);
    if (res.ok && res.data?.snapshot) {
      applySnapshot(res.data.snapshot);
    }
  }

  async function loadUsage(): Promise<void> {
    const connId = activeConnId();
    if (!connId || sessionExpired()) return;
    setUsageLoading(true);
    setUsageError(null);
    try {
      const res = await gateway.getUsage(connId);
      if (res.ok && res.data) {
        setUsage(res.data);
      } else {
        setUsageError("Usage unavailable.");
      }
    } catch {
      setUsageError("Could not load usage.");
    } finally {
      setUsageLoading(false);
    }
  }

  // Stamp live completed entries with canonical history exchange identity so
  // loading history never duplicates the active/hydrated exchange.
  function reconcileLiveEntriesWithHistory(rows: readonly HistoryExchange[]): void {
    if (rows.length === 0 || entries.length === 0) return;
    const newestFirst = mergeHistoryNewestFirst([], rows);
    setEntries(
      produce((list) => {
        for (let i = 0; i < list.length; i += 1) {
          const e = list[i];
          if (e.kind !== "assistant" || !e.settled || e.historyKey) continue;
          const resp = e.bodyText.trim();
          if (!resp) continue;
          const prevUser = i > 0 && list[i - 1]?.kind === "user" ? list[i - 1] : null;
          const prevPrompt =
            prevUser && prevUser.kind === "user" ? prevUser.text.trim() : null;

          // Match by exact (prompt, response) if user bubble exists, or by newest
          // matching response when hydrated from snapshot.turn without a user bubble.
          const match = newestFirst.find((ex) => {
            const exResp = (ex.response || "").trim();
            if (exResp !== resp) return false;
            if (prevPrompt !== null) {
              return (ex.prompt || "").trim() === prevPrompt;
            }
            return true;
          });
          if (!match) continue;
          const key = historyExchangeKey(match);
          e.historyKey = key;
          if (match.completed_at) {
            e.completedAtIso = match.completed_at;
            const formatted = formatLocalTimestamp(match.completed_at);
            if (formatted) e.timestamp = formatted;
          }
          if (prevUser && prevUser.kind === "user") {
            prevUser.historyKey = key;
            if (match.completed_at) {
              prevUser.completedAtIso = match.completed_at;
            }
          } else if (match.prompt && match.prompt.trim()) {
            // Backfill the missing prompt bubble directly above a hydrated snapshot.turn
            // assistant message without duplicating the assistant card.
            list.splice(i, 0, {
              id: nextId("huser"),
              kind: "user",
              turnId: null,
              historyKey: key,
              text: match.prompt,
              timestamp: "",
              completedAtIso: match.completed_at || null,
              accepted: false,
            });
            i += 1;
          }
        }
      }),
    );
  }

  async function loadHistory(append: boolean): Promise<HistoryExchange[]> {
    const connId = activeConnId();
    if (!connId || sessionExpired()) return [];
    if (historyLoading()) return [];
    const cursor = append ? historyNextCursor() : null;
    setHistoryLoading(true);
    setHistoryError(null);
    setHistoryCanReset(false);
    try {
      const res = await gateway.getHistory(connId, cursor);
      if (!res.ok || !res.data) {
        setHistoryError(
          res.data?.error?.message || "History unavailable.",
        );
        setHistoryCanReset(Boolean(cursor));
        return [];
      }
      const incoming = Array.isArray(res.data.exchanges)
        ? res.data.exchanges
        : [];
      setHistoryLoadedOnce(true);
      const prevKeys = new Set(historyRows().map((r) => historyExchangeKey(r)));
      const merged = append
        ? mergeHistoryNewestFirst(historyRows(), incoming)
        : mergeHistoryNewestFirst([], incoming);
      setHistoryRows(merged);
      setHistoryHasMore(Boolean(res.data.has_more && res.data.next_cursor));
      setHistoryNextCursor(res.data.next_cursor || null);
      reconcileLiveEntriesWithHistory(merged);
      if (append) {
        return incoming.filter((r) => !prevKeys.has(historyExchangeKey(r)));
      }
      return merged;
    } catch {
      setHistoryError("Could not load history.");
      return [];
    } finally {
      setHistoryLoading(false);
    }
  }

  // Track which history exchanges are already rendered in the live Chat timeline by exchange identity.
  const loadedChatKeys = createMemo(() => {
    const set = new Set<string>();
    for (const e of entries) {
      if ((e.kind === "user" || e.kind === "assistant") && e.historyKey) {
        set.add(e.historyKey);
      }
    }
    return set;
  });

  function buildHistoryEntries(
    exchanges: readonly HistoryExchange[],
    providerLabel: string,
    existingKeys: Set<string>,
  ): TimelineEntry[] {
    const out: TimelineEntry[] = [];
    for (const ex of sortHistoryChronological(exchanges)) {
      const key = historyExchangeKey(ex);
      if (existingKeys.has(key)) continue;
      existingKeys.add(key);
      const localTs = formatLocalTimestamp(ex.completed_at);
      out.push(
        {
          id: nextId("huser"),
          kind: "user",
          turnId: null,
          historyKey: key,
          text: ex.prompt || "",
          timestamp: "",
          completedAtIso: ex.completed_at || null,
          accepted: false,
          attachments: (ex.attachments || []).filter((item) => item.direction === "in"),
        },
        {
          id: nextId("hasst"),
          kind: "assistant",
          turnId: nextId("hturn"),
          historyKey: key,
          provider: providerLabel,
          phase: "completed",
          cancellable: false,
          stopping: false,
          settled: true,
          timestamp: localTs,
          completedAtIso: ex.completed_at || null,
          segmentId: null,
          bodyText: ex.response || "",
          steps: [],
          activityOpen: false,
          warningText: null,
          errorText: null,
          canCheckStatus: false,
          checkInFlight: false,
          recoveredNote: null,
          attachments: (ex.attachments || []).filter((item) => item.direction === "out"),
          attachmentError: ex.attachment_error || null,
        },
      );
    }
    return out;
  }

  // Insert history exchanges strictly ABOVE any live entries, maintaining full
  // chronological order (oldest at top, newest at bottom).
  function insertHistoryChronologically(exchanges: readonly HistoryExchange[]): number {
    const snap = snapshot();
    const providerLabel = snap?.selected_provider || "Assistant";
    reconcileLiveEntriesWithHistory(exchanges);
    const existingKeys = new Set(loadedChatKeys());
    const toInsert = buildHistoryEntries(exchanges, providerLabel, existingKeys);
    if (toInsert.length === 0) return 0;

    setEntries(
      produce((list) => {
        // Keep all already-prepended history entries and new ones strictly ordered
        // chronologically above any live (non-history) turns.
        const firstLiveIdx = list.findIndex(
          (e) =>
            (e.kind === "user" || e.kind === "assistant") &&
            !e.id.startsWith("huser-") &&
            !e.id.startsWith("hasst-"),
        );
        const splitAt = firstLiveIdx >= 0 ? firstLiveIdx : list.length;
        const histPrefix = list.slice(0, splitAt);
        const liveSuffix = list.slice(splitAt);

        // Pair prefix + newly built entries into exchange chunks and sort ascending by completedAtIso
        const chunks: Array<{ ms: number; items: TimelineEntry[]; seq: number }> = [];
        let seq = 0;
        const collectChunks = (arr: TimelineEntry[]) => {
          let i = 0;
          while (i < arr.length) {
            const cur = arr[i];
            const next = i + 1 < arr.length ? arr[i + 1] : null;
            if (
              cur.kind === "user" &&
              next &&
              next.kind === "assistant" &&
              cur.historyKey &&
              next.historyKey === cur.historyKey
            ) {
              const iso = next.completedAtIso || "";
              const ms = iso ? Date.parse(iso) : Number.NaN;
              chunks.push({
                ms: Number.isNaN(ms) ? Number.NEGATIVE_INFINITY : ms,
                items: [cur, next],
                seq: seq++,
              });
              i += 2;
            } else {
              const iso =
                cur.kind === "user" || cur.kind === "assistant"
                  ? cur.completedAtIso || ""
                  : "";
              const ms = iso ? Date.parse(iso) : Number.NaN;
              chunks.push({
                ms: Number.isNaN(ms) ? Number.NEGATIVE_INFINITY : ms,
                items: [cur],
                seq: seq++,
              });
              i += 1;
            }
          }
        };
        collectChunks(histPrefix);
        collectChunks(toInsert);
        chunks.sort((a, b) => (a.ms !== b.ms ? a.ms - b.ms : a.seq - b.seq));

        list.splice(0, list.length, ...chunks.flatMap((c) => c.items), ...liveSuffix);
      }),
    );
    return toInsert.length;
  }

  async function prependOlderIntoChat(): Promise<void> {
    const snap = snapshot();
    if (
      !snap?.effective_actions.includes("history") ||
      sessionExpired() ||
      loadingOlderInChat() ||
      historyLoading()
    ) {
      return;
    }

    setLoadingOlderInChat(true);
    const prevHeight = scrollEl ? scrollEl.scrollHeight : 0;
    const prevTop = scrollEl ? scrollEl.scrollTop : 0;
    try {
      reconcileLiveEntriesWithHistory(historyRows());
      const alreadyLoadedUnshown = historyRows().filter(
        (ex) => !loadedChatKeys().has(historyExchangeKey(ex)),
      );

      let batch: HistoryExchange[] = [];
      if (alreadyLoadedUnshown.length > 0) {
        batch = alreadyLoadedUnshown;
      } else if (!historyLoadedOnce() || historyHasMore()) {
        batch = await loadHistory(historyLoadedOnce());
      }
      if (batch.length === 0) return;

      const inserted = insertHistoryChronologically(batch);
      if (inserted > 0) {
        window.requestAnimationFrame(() => {
          if (!scrollEl) return;
          const delta = scrollEl.scrollHeight - prevHeight;
          if (delta > 0) {
            scrollEl.scrollTop = prevTop + delta;
          }
        });
      }
    } finally {
      setLoadingOlderInChat(false);
    }
  }

  function openHistoryDrawer(): void {
    setPopoverOpen(false);
    setHistoryDrawerOpen(true);
    if (!historyLoadedOnce() && !historyLoading()) {
      void loadHistory(false);
    }
  }

  function addOrFocusStageTab(newTab: StageTab): void {
    const existing = stageTabs().find((t) => {
      if (t.id === newTab.id) return true;
      if (
        t.kind === "exchange" &&
        newTab.kind === "exchange" &&
        t.exchangeKey === newTab.exchangeKey
      ) {
        return true;
      }
      return false;
    });
    if (existing) {
      setActiveStageTabId(existing.id);
      return;
    }
    const current = stageTabs();
    const chatTab = current[0];
    const extras = current.slice(1);
    if (extras.length >= MAX_EXTRA_STAGE_TABS) {
      extras.shift();
      pushToast(`Tab limit (${MAX_EXTRA_STAGE_TABS}) reached; replaced oldest tab.`, "info", 2000);
    }
    setStageTabs([chatTab, ...extras, newTab]);
    setActiveStageTabId(newTab.id);
  }

  function closeStageTab(tabId: string): void {
    if (tabId === "chat") return;
    const current = stageTabs();
    const idx = current.findIndex((t) => t.id === tabId);
    if (idx < 0) return;
    const next = current.filter((t) => t.id !== tabId);
    setStageTabs(next);
    if (activeStageTabId() === tabId) {
      const fallback = next[Math.max(0, idx - 1)] || next[0];
      setActiveStageTabId(fallback.id);
    }
  }

  function openHistoryTimelineTab(): void {
    setHistoryDrawerOpen(false);
    if (!historyLoadedOnce() && !historyLoading()) {
      void loadHistory(false);
    }
    addOrFocusStageTab({
      id: "history-all",
      kind: "history-all",
      title: "History",
    });
  }

  function openExchangeAsTab(ex: HistoryExchange): void {
    setHistoryDrawerOpen(false);
    const key = historyExchangeKey(ex);
    const rawTitle = (ex.prompt || "Saved exchange").replace(/\s+/g, " ").trim();
    const title =
      rawTitle.length > 26 ? `${rawTitle.slice(0, 25)}…` : rawTitle || "Saved exchange";
    addOrFocusStageTab({
      id: nextId("extab"),
      kind: "exchange",
      title,
      exchangeKey: key,
      exchange: ex,
    });
  }

  function jumpToExchangeInChat(ex: HistoryExchange): void {
    const key = historyExchangeKey(ex);
    if (!loadedChatKeys().has(key)) {
      const chrono = sortHistoryChronological(historyRows());
      const targetIdx = chrono.findIndex((r) => historyExchangeKey(r) === key);
      const slice = targetIdx >= 0 ? chrono.slice(targetIdx) : [ex];
      insertHistoryChronologically(slice);
    }
    setActiveStageTabId("chat");
    setHistoryDrawerOpen(false);
    setHighlightedKey(key);
    queueMicrotask(() => {
      const target = scrollEl?.querySelector(`[data-history-key="${CSS.escape(key)}"]`);
      if (target && "scrollIntoView" in target) {
        (target as HTMLElement).scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });
    window.setTimeout(() => {
      if (highlightedKey() === key) setHighlightedKey(null);
    }, 2200);
  }

  function onStageTabKeyDown(ev: KeyboardEvent, idx: number): void {
    const tabs = stageTabs();
    if (ev.key === "ArrowRight") {
      ev.preventDefault();
      setActiveStageTabId(tabs[(idx + 1) % tabs.length].id);
    } else if (ev.key === "ArrowLeft") {
      ev.preventDefault();
      setActiveStageTabId(tabs[(idx - 1 + tabs.length) % tabs.length].id);
    } else if (ev.key === "Home") {
      ev.preventDefault();
      setActiveStageTabId(tabs[0].id);
    } else if (ev.key === "End") {
      ev.preventDefault();
      setActiveStageTabId(tabs[tabs.length - 1].id);
    }
  }

  async function loadSnapshotAndStream(): Promise<void> {
    const connId = activeConnId();
    if (!connId) return;
    let res;
    try {
      res = await gateway.getSnapshot(connId);
    } catch {
      if (!sessionExpired()) scheduleStreamReconnect();
      return;
    }
    if (!res.ok || !res.data) {
      if (!sessionExpired()) {
        if (res.status >= 500 || res.status === 429) {
          scheduleStreamReconnect();
        } else {
          setStatusLabel("Unavailable");
          setStatusTone("expired");
          addBanner({
            kind: "error",
            text: "Could not load snapshot from gateway.",
          });
        }
      }
      return;
    }
    hydrateFromSnapshotPayload(res.data);
    openEventSource();
    if (res.data.snapshot.effective_actions.includes("usage")) {
      void loadUsage();
    }
  }

  // ---- User actions ----

  async function requestStop(turnId?: string | null): Promise<void> {
    const tid = turnId || activeTurnId();
    const connId = activeConnId();
    if (!tid || !connId || sessionExpired()) return;
    const idx = findAssistantIndex(tid);
    if (idx >= 0) {
      setEntries(
        idx,
        produce((e) => {
          if (e.kind === "assistant") {
            e.stopping = true;
            e.phase = "stopping";
          }
        }),
      );
    }
    try {
      await gateway.stopTurn(connId, tid);
    } catch {
      // Authoritative state arrives over SSE or snapshot.
    }
  }

  const uploadFilesById = new Map<string, File>();
  let uploadQueue = Promise.resolve();
  function enqueueUpload(id: string): void {
    uploadQueue = uploadQueue.then(() => uploadOne(id), () => uploadOne(id));
  }
  function isRasterPreview(file: File): boolean {
    return ["image/png", "image/jpeg", "image/webp", "image/gif"].includes(file.type.toLowerCase());
  }

  async function uploadOne(id: string): Promise<void> {
    const item = stagedUploads().find((x) => x.id === id);
    const file = uploadFilesById.get(id);
    const connId = activeConnId();
    if (!item || !file || !connId) {
      uploadFilesById.delete(id);
      cancelledUploads.delete(id);
      return;
    }
    setStagedUploads((rows) => rows.map((row) => row.id === id ? { ...row, status: "uploading", progress: 0, error: undefined, retryable: false } : row));
    try {
      const result = await gateway.uploadAttachment(connId, file, (progress) => {
        setStagedUploads((rows) => rows.map((row) => row.id === id ? { ...row, progress } : row));
      });
      if (cancelledUploads.has(id)) {
        if (result.ok && result.data?.attachment_id) await gateway.discardAttachment(connId, result.data.attachment_id);
        uploadFilesById.delete(id);
        cancelledUploads.delete(id);
        return;
      }
      if (!result.ok || !result.data?.attachment_id) {
        const retryable = result.status === 0 || result.status === 429 || result.status >= 500;
        const error = retryable ? "Upload failed — retry is safe" : result.data?.error?.message || "Upload failed";
        setStagedUploads((rows) => rows.map((row) => row.id === id ? { ...row, status: "error", retryable, error } : row));
        pushToast(error, "error", 4200);
        return;
      }
      setStagedUploads((rows) => rows.map((row) => row.id === id ? { ...row, status: "ready", progress: 100, attachmentId: result.data!.attachment_id } : row));
    } catch {
      if (cancelledUploads.has(id)) {
        uploadFilesById.delete(id);
        cancelledUploads.delete(id);
        return;
      }
      const error = "Upload failed — retry is safe";
      setStagedUploads((rows) => rows.map((row) => row.id === id ? { ...row, status: "error", retryable: true, error } : row));
      pushToast(error, "error", 4200);
    }
  }

  function pickAttachments(files: File[]): void {
    const snap = snapshot();
    const limits = snap?.attachment_limits;
    const maxBytes = Math.min(limits?.max_bytes || 10 * 1024 * 1024, 10 * 1024 * 1024);
    const maxPerRun = Math.min(limits?.max_per_run || 4, 4);
    for (const file of files) {
      if (stagedUploads().length >= maxPerRun) {
        pushToast(`Up to ${maxPerRun} files can be attached.`, "warn", 4200);
        break;
      }
      const id = nextId("upload");
      const previewUrl = isRasterPreview(file) ? URL.createObjectURL(file) : undefined;
      const badName = !file.name || file.name.startsWith(".") || file.name.startsWith("-") || /[\\/\u0000-\u001f]/.test(file.name) || file.name.trim() !== file.name || new TextEncoder().encode(file.name).length > 200;
      const empty = file.size === 0;
      const tooLarge = file.size > maxBytes;
      const initial: StagedUpload = { id, filename: file.name || "attachment.bin", mimeType: file.type || "application/octet-stream", sizeBytes: file.size,
        status: badName || empty || tooLarge ? "error" : "uploading", progress: 0, previewUrl,
        error: badName ? "Filename is invalid" : empty ? "File is empty" : tooLarge ? "File exceeds 10 MiB" : undefined };
      setStagedUploads((rows) => [...rows, initial]);
      uploadFilesById.set(id, file);
      if (badName || empty || tooLarge) pushToast(initial.error || "File cannot be attached.", "error", 4200);
      else enqueueUpload(id);
    }
  }

  function onStageDragOver(event: DragEvent): void {
    if (sessionExpired() || !snapshot()?.effective_actions.includes("attachments")
        || !event.dataTransfer?.types.includes("Files")) return;
    event.preventDefault();
    setDropOverlay(true);
  }

  function onStageDrop(event: DragEvent): void {
    if (!snapshot()?.effective_actions.includes("attachments")) return;
    event.preventDefault();
    setDropOverlay(false);
    const files = Array.from(event.dataTransfer?.files || []);
    if (files.length) pickAttachments(files);
  }

  async function removeAttachment(id: string): Promise<void> {
    const item = stagedUploads().find((x) => x.id === id);
    if (!item) return;
    if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
    if (item.status === "uploading") cancelledUploads.add(id);
    if (item.attachmentId) {
      const connId = activeConnId();
      if (connId) {
        const result = await gateway.discardAttachment(connId, item.attachmentId);
        if (!result.ok) {
          pushToast("Could not remove this staged file.", "warn", 4200);
          return;
        }
      }
    }
    uploadFilesById.delete(id);
    setStagedUploads((rows) => rows.filter((row) => row.id !== id));
  }

  async function downloadFile(item: AttachmentRef): Promise<void> {
    const connId = activeConnId();
    if (!connId) return;
    const result = await gateway.downloadAttachment(connId, item.attachment_id);
    if (!result.ok || !result.data) {
      if (result.status === 404) {
        setUnavailableAttachments((prior) => new Set(prior).add(item.attachment_id));
      } else {
        pushToast("Download failed.", "error", 4200);
      }
      return;
    }
    const url = URL.createObjectURL(result.data);
    const link = document.createElement("a");
    link.href = url;
    link.download = item.filename;
    link.rel = "noopener";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function submitPrompt(): Promise<void> {
    const snap = snapshot();
    const connId = activeConnId();
    if (sessionExpired() || !snap || !connId || !streamConnected() || activeTurnId()) {
      return;
    }
    const text = draft();
    const staged = stagedUploads();
    if (!text.trim() && staged.length === 0) return;
    if (staged.some((item) => item.status !== "ready" || !item.attachmentId)) return;
    const attachmentIds = staged.map((item) => item.attachmentId!);

    if (!pendingDraftKey) {
      pendingDraftKey = randomHex32();
    }
    const dedupKey = pendingDraftKey;
    const revision = snap.revision;

    const userId = nextId("user");
    const sentAt = new Date();
    setEntries(
      produce((list) => {
        list.push({
          id: userId,
          kind: "user",
          turnId: null,
          text,
          timestamp: formatLocalTimestamp(sentAt),
          completedAtIso: sentAt.toISOString(),
          accepted: false,
          attachments: staged.map((item) => ({ attachment_id: item.attachmentId!, filename: item.filename,
            mime_type: item.mimeType, size_bytes: item.sizeBytes, direction: "in" as const })),
        });
      }),
    );
    pendingUserEntryId = userId;
    setDraft("");
    setPinnedToBottom(true);
    setUnreadStreamCount(0);
    maybeAutoScroll();

    const removePendingUser = () => {
      setEntries(
        produce((list) => {
          const i = list.findIndex((e) => e.id === userId);
          if (i >= 0) list.splice(i, 1);
        }),
      );
    };

    try {
      const res = await gateway.sendPrompt(connId, text, dedupKey, revision, attachmentIds);
      if (res.ok && res.data?.turn_id) {
        pendingDraftKey = null;
        const tid = res.data.turn_id;
        const uIdx = entries.findIndex((e) => e.id === userId);
        if (uIdx >= 0) {
          setEntries(
            uIdx,
            produce((e) => {
              if (e.kind === "user" && !e.turnId) e.turnId = tid;
            }),
          );
        }
        if (pendingUserEntryId === userId) pendingUserEntryId = null;
        for (const item of staged) if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
        staged.forEach((item) => uploadFilesById.delete(item.id));
        setStagedUploads([]);
        return;
      }

      pendingUserEntryId = null;
      const err = res.data?.error;
      if (res.status === 409 && err?.code === "busy") {
        removePendingUser();
        setDraft(text);
        appendNotice(
          err.scope === "external" ? BUSY_EXTERNAL_TEXT : BUSY_OWN_TEXT,
          "warn",
        );
        return;
      }
      if (res.status === 409 && err?.code === "stale_revision") {
        removePendingUser();
        setDraft(text);
        pendingDraftKey = null;
        appendNotice("Settings changed in another tab; refreshed state.");
        await refreshSnapshotOnly();
        return;
      }
      if (res.status >= 400 && res.status < 500) {
        removePendingUser();
        setDraft(text);
        pendingDraftKey = null;
        appendNotice(err?.message || "Request rejected.", "error");
        return;
      }
      pendingDraftKey = null;
      appendNotice(UNCERTAIN_TEXT, "warn");
    } catch {
      pendingUserEntryId = null;
      pendingDraftKey = null;
      appendNotice(UNCERTAIN_TEXT, "warn");
    }
  }

  async function applySetting(
    endpoint: "cli" | "model" | "effort" | "memory" | "activity",
    value: string | number | boolean | null,
    noticeFn?: (next: ChatSnapshot) => string,
  ): Promise<void> {
    const snap = snapshot();
    const connId = activeConnId();
    if (sessionExpired() || !snap || !connId) return;
    try {
      const res = await gateway.applySetting(
        connId,
        endpoint,
        value,
        snap.revision,
      );
      if (res.ok && res.data?.snapshot) {
        applySnapshot(res.data.snapshot);
        if (noticeFn) {
          const msg = noticeFn(res.data.snapshot);
          appendNotice(msg);
          pushToast(msg, "ok");
        } else {
          pushToast(`Updated ${endpoint}`, "ok");
        }
        return;
      }
      const err = res.data?.error;
      if (res.status === 409 && err?.code === "stale_revision") {
        await refreshSnapshotOnly();
        pushToast("State refreshed; repeat the change.", "warn");
        return;
      }
      pushToast(err?.message || "Setting update failed.", "error");
    } catch {
      pushToast("Could not update setting.", "error");
    }
  }

  function handleTabChange(tab: InspectorTab): void {
    setInspectorTab(tab);
  }

  function openPanelTo(tab?: InspectorTab): void {
    if (window.matchMedia("(max-width: 1024px)").matches) {
      setMobilePanelOpen(true);
    } else {
      setPanelCollapsed(false);
    }
    if (tab) handleTabChange(tab);
  }

  function cycleTheme(): void {
    const order: ThemeMode[] = ["system", "dark", "light"];
    const next = order[(order.indexOf(themeMode()) + 1) % order.length];
    setThemeMode(next);
    pushToast(`Theme: ${next}`, "info", 1800);
  }

  function cyclePanelWidth(): void {
    const order: ("sm" | "md" | "lg")[] = ["md", "lg", "sm"];
    setPanelSize(order[(order.indexOf(panelSize()) + 1) % order.length]);
  }

  async function handleSignOut(): Promise<void> {
    closeEventSource();
    await gateway.signOut();
    handleSessionExpired();
  }

  function handleSwitchConnection(id: string) {
    if (id === activeConnId()) return;
    if (props.onSelectConnection) {
      closeEventSource();
      props.onSelectConnection(id);
      return;
    }
    setActiveConnId(id);
    void loadSnapshotAndStream();
  }

  const paletteCommands = createMemo<PaletteCommand[]>(() => {
    const snap = snapshot();
    const cmds: PaletteCommand[] = [];
    const busy = Boolean(activeTurnId());
    const actions = new Set(snap?.effective_actions || []);

    if (connections().length > 1) {
      connections().forEach((c) => {
        const isAct = c.id === activeConnId();
        const mode = connectionModeLabel(c);
        cmds.push({
          id: `conn-${c.id}`,
          group: "Connections",
          label: isAct ? c.label : `Switch to ${c.label}`,
          hint: isAct ? `Active · ${mode}` : mode,
          active: isAct,
          run: () => handleSwitchConnection(c.id),
        });
      });
    }

    if (snap && actions.has("cli")) {
      snap.providers
        .filter((p) => p.installed && p.available)
        .forEach((p) => {
          cmds.push({
            id: `cli-${p.name}`,
            group: "CLI",
            label: `Switch CLI to ${p.name}`,
            hint: p.name === snap.selected_provider ? "Current" : undefined,
            active: p.name === snap.selected_provider,
            disabled: busy || sessionExpired(),
            run: () =>
              void applySetting(
                "cli",
                p.name,
                (s) =>
                  `Switched CLI to ${s.selected_provider} — session ${s.startup_session} kept; recalled text can reach this provider.`,
              ),
          });
        });
    }

    const activeProv = snap?.providers.find(
      (p) => p.name === snap.selected_provider,
    );
    if (snap && activeProv && actions.has("model") && !activeProv.model_fixed) {
      cmds.push({
        id: "model-default",
        group: "Model",
        label: "Model: Service default",
        active: !snap.tuning?.model,
        disabled: busy || sessionExpired(),
        run: () => void applySetting("model", null),
      });
      const models = Array.isArray(activeProv.model_allowed)
        ? activeProv.model_allowed
        : activeProv.model_preferences || [];
      models.forEach((m) => {
        cmds.push({
          id: `model-${m}`,
          group: "Model",
          label: `Model: ${m}`,
          active: snap.tuning?.model === m,
          disabled: busy || sessionExpired(),
          run: () => void applySetting("model", m),
        });
      });
    }

    if (snap && activeProv && (activeProv.efforts?.length || 0) > 0 && actions.has("effort")) {
      cmds.push({
        id: "effort-default",
        group: "Effort",
        label: "Effort: Service default",
        active: snap.tuning?.effort === null || snap.tuning?.effort === undefined,
        disabled: busy || sessionExpired(),
        run: () => void applySetting("effort", null),
      });
      activeProv.efforts!.forEach((eff) => {
        cmds.push({
          id: `effort-${eff || "cli"}`,
          group: "Effort",
          label: `Effort: ${eff === "" ? "CLI default" : eff}`,
          active: snap.tuning?.effort === eff,
          disabled: busy || sessionExpired(),
          run: () => void applySetting("effort", eff),
        });
      });
    }

    if (snap && (snap.history_limits?.turns_max || 0) > 0 && actions.has("memory")) {
      cmds.push({
        id: "recall-toggle",
        group: "Memory",
        label:
          snap.tuning?.history_turns === 0
            ? "Turn Recall On (Service default)"
            : "Turn Recall Off (0 turns)",
        disabled: busy || sessionExpired(),
        run: () =>
          void applySetting(
            "memory",
            snap.tuning?.history_turns === 0 ? null : 0,
          ),
      });
    }

    if (snap && actions.has("activity")) {
      cmds.push({
        id: "activity-toggle",
        group: "View",
        label: snap.activity_enabled
          ? "Hide Activity Timeline"
          : "Show Activity Timeline",
        disabled: sessionExpired(),
        run: () => void applySetting("activity", !snap.activity_enabled),
      });
    }

    cmds.push(
      {
        id: "theme-dark",
        group: "Theme",
        label: "Theme: Dark",
        active: themeMode() === "dark",
        run: () => setThemeMode("dark"),
      },
      {
        id: "theme-light",
        group: "Theme",
        label: "Theme: Light",
        active: themeMode() === "light",
        run: () => setThemeMode("light"),
      },
      {
        id: "theme-system",
        group: "Theme",
        label: "Theme: Follow system",
        active: themeMode() === "system",
        run: () => setThemeMode("system"),
      },
      {
        id: "open-usage",
        group: "Inspect",
        label: "Refresh & view Usage",
        run: () => {
          openPanelTo();
          void loadUsage();
        },
      },
      {
        id: "open-settings",
        group: "Inspect",
        label: "Open Read-Only Settings",
        run: () => openPanelTo("settings"),
      },
      {
        id: "open-history",
        group: "History",
        label: "Open History (trailing inspector)",
        hint: "Inspector",
        disabled: !actions.has("history"),
        run: () => openHistoryDrawer(),
      },
      {
        id: "open-history-tab",
        group: "History",
        label: "Open History as tab (with search)",
        hint: "Stage tab",
        disabled: !actions.has("history"),
        run: () => openHistoryTimelineTab(),
      },
      {
        id: "sign-out",
        group: "Session",
        label: "Sign out",
        disabled: sessionExpired(),
        run: () => void handleSignOut(),
      },
    );

    return cmds;
  });

  // ---- Lifecycle ----

  onMount(() => {
    const onKeyDown = (ev: KeyboardEvent) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "k") {
        ev.preventDefault();
        setPaletteOpen((v) => !v);
        return;
      }
      if (ev.key === "Escape") {
        if (expandedBlock()) {
          ev.preventDefault();
          setExpandedBlock(null);
        } else if (paletteOpen()) {
          ev.preventDefault();
          setPaletteOpen(false);
        } else if (popoverOpen()) {
          ev.preventDefault();
          setPopoverOpen(false);
        } else if (composerMenu()) {
          ev.preventDefault();
          setComposerMenu(null);
        } else if (historyDrawerOpen()) {
          ev.preventDefault();
          setHistoryDrawerOpen(false);
        } else if (mobilePanelOpen()) {
          ev.preventDefault();
          setMobilePanelOpen(false);
        } else if (activeTurnId()) {
          ev.preventDefault();
          void requestStop(activeTurnId());
        }
      }
    };
    document.addEventListener("keydown", onKeyDown);
    onCleanup(() => {
      document.removeEventListener("keydown", onKeyDown);
      if (successTimer !== null) window.clearTimeout(successTimer);
      document.title = "H-Network";
      closeEventSource();
    });

    void (async () => {
      if (
        props.initialCsrf &&
        props.initialConnections &&
        props.initialConnections.length > 0
      ) {
        gateway.setCsrf(props.initialCsrf);
        setConnections(props.initialConnections);
        setActiveConnId(
          props.activeConnectionId || props.initialConnections[0].id,
        );
        await loadSnapshotAndStream();
        return;
      }

      const auth = await gateway.bootstrapAuth();
      if (!auth.ok) {
        if (auth.offline) {
          setStatusLabel("Offline");
          setStatusTone("expired");
          addBanner({
            kind: "error",
            text: "Could not reach local Web UI gateway.",
          });
        } else {
          handleSessionExpired();
        }
        return;
      }

      const connRes = await gateway.getConnections();
      if (
        !connRes.ok ||
        !connRes.data?.connections ||
        connRes.data.connections.length === 0
      ) {
        addBanner({
          kind: "error",
          text: "No authorized backend connections available.",
        });
        return;
      }
      setConnections(connRes.data.connections);
      setActiveConnId(connRes.data.connections[0].id);
      await loadSnapshotAndStream();
    })();
  });

  const handleCopyReply = async (turnId: string, text: string) => {
    const ok = await copyText(text);
    setCopiedTurnId(turnId);
    pushToast(ok ? "Copied reply" : "Copy failed", ok ? "ok" : "error", 1600);
    window.setTimeout(() => {
      if (copiedTurnId() === turnId) setCopiedTurnId(null);
    }, 1500);
  };

  return (
    <AppShell
      id="app"
      class={`workspace-shell native-mac-shell panel-w-${panelSize()} ${panelCollapsed() ? "is-panel-collapsed" : ""} ${historyDrawerOpen() ? "is-history-open" : ""}`}
      dataProvider={snapshot()?.selected_provider || "default"}
      sidebarCollapsed={panelCollapsed()}
      inspectorOpen={historyDrawerOpen()}
      mobileBackdrop={mobilePanelOpen()}
      onCloseMobileBackdrop={() => setMobilePanelOpen(false)}
      sidebar={
        <>
          {/* Shared Left Translucent Vibrancy Sidebar */}
          <ContextPanel
            snapshot={snapshot()}
            connectionLabel={activeConnLabel()}
            statusLabel={statusLabel()}
            statusTone={statusTone()}
            avatarMood={avatarMood()}
            themeMode={themeMode()}
            onThemeChange={(m) => setThemeMode(m)}
            busy={Boolean(activeTurnId())}
            externalBusy={hasExternalBusy()}
            sessionExpired={sessionExpired()}
            activeTab={inspectorTab()}
            onTabChange={handleTabChange}
            mobileOpen={mobilePanelOpen()}
            desktopCollapsed={panelCollapsed()}
            onCloseMobile={() => setMobilePanelOpen(false)}
            onToggleDesktopSidebar={() => setPanelCollapsed((v) => !v)}
            onOpenPalette={() => setPaletteOpen(true)}
            latestActivitySteps={latestAssistantEntry()?.steps || []}
            latestActivityPhase={latestAssistantEntry()?.phase || null}
            latestActivitySettled={Boolean(latestAssistantEntry()?.settled)}
            usage={usage()}
            usageLoading={usageLoading()}
            usageError={usageError()}
            onRefreshUsage={() => void loadUsage()}
            onApplyCli={(val) =>
              void applySetting(
                "cli",
                val,
                (s) =>
                  `Switched CLI to ${s.selected_provider} — session ${s.startup_session} kept; recalled text can reach this provider.`,
              )
            }
            onApplyModel={(val) => void applySetting("model", val)}
            onApplyEffort={(val) => void applySetting("effort", val)}
            onApplyMemory={(val) => void applySetting("memory", val)}
            onToggleRecall={() => {
              const cur = snapshot()?.tuning?.history_turns;
              void applySetting("memory", cur === 0 ? null : 0);
            }}
            onToggleActivity={() =>
              void applySetting("activity", !snapshot()?.activity_enabled)
            }
            onSignOut={() => void handleSignOut()}
          />

          {/* Desktop Sidebar Resize Handle */}
          <Show when={!panelCollapsed()}>
            <button
              type="button"
              class="panel-resizer"
              aria-label="Cycle sidebar width"
              title="Click to cycle sidebar width"
              onClick={cyclePanelWidth}
            />
          </Show>
        </>
      }
      stage={
      <div class="stage-column">
        <UnifiedHeader
          class="stage-header mac-unified-toolbar"
          left={
            <>
            <button
              id="mobile-controls-btn"
              type="button"
              class={`icon-btn toolbar-sidebar-btn ${panelCollapsed() ? "is-desktop-visible" : ""}`}
              aria-expanded={!panelCollapsed() || mobilePanelOpen()}
              aria-controls="context-panel"
              aria-label="Toggle sidebar"
              title="Toggle sidebar"
              onClick={() => {
                if (window.matchMedia("(max-width: 1024px)").matches) {
                  setMobilePanelOpen((v) => !v);
                } else {
                  setPanelCollapsed((v) => !v);
                }
              }}
            >
              <PanelLeft size={16} />
            </button>

            <Show when={connections().length > 1}>
              <ConnectionSwitcher
                connections={connections()}
                activeId={activeConnId() || ""}
                activeLabel={
                  snapshot()?.startup_session
                    ? `${activeConnLabel()} · ${snapshot()!.startup_session}`
                    : activeConnLabel()
                }
                activeKind="h-agent"
                badgeId="conn-badge"
                dotTone={
                  statusTone() === "ready"
                    ? "ok"
                    : statusTone() === "expired"
                      ? "danger"
                      : "warn"
                }
                onSelect={handleSwitchConnection}
              />
            </Show>

            <div class="toolbar-title-stack">
              <div class="toolbar-title-row">
                <span class="mobile-nav-mascot" aria-hidden="true">
                  <AgentAvatar
                    size="xs"
                    mood={avatarMood()}
                    provider={snapshot()?.selected_provider}
                  />
                </span>
                <Show
                  when={connections().length <= 1}
                  fallback={<span class="conn-badge">Chat</span>}
                >
                  <span id="conn-badge" class="conn-badge">
                    {activeConnLabel()}
                  </span>
                  <Show when={snapshot()?.startup_session}>
                    <span class="session-pill">
                      {snapshot()!.startup_session}
                    </span>
                  </Show>
                </Show>
              </div>
              <div class="toolbar-subtitle-row">
                <button
                  id="conn-status"
                  type="button"
                  class={`status-pill status-${statusTone()} ${activeTurnId() ? "is-working-pill" : ""}`}
                  aria-live="polite"
                  title={
                    activeTurnId()
                      ? "Open Activity Bottle"
                      : `Connection: ${statusLabel()}`
                  }
                  onClick={() => openPanelTo()}
                >
                  <span
                    class={`status-dot ${activeTurnId() ? "is-pulsing" : ""}`}
                    aria-hidden="true"
                  />
                  <span>{workingChipLabel()}</span>
                </button>
                <span class="tb-sub-meta">
                  <span aria-hidden="true">·</span>
                  <span>{modelEffortSummary().primary}</span>
                  <Show when={modelEffortSummary().effort}>
                    <span aria-hidden="true">·</span>
                    <span>{modelEffortSummary().effort} effort</span>
                  </Show>
                </span>
              </div>
            </div>
            </>
          }
          right={
            <>
            <div class="popover-anchor">
              {/* Compact Toolbar Pill (Quick Controls + Theme) — CLI, Effort & History live in ComposerQuickRow */}
              <div class="mac-tb-pill-group">
                <button
                  id="quick-controls-btn"
                  type="button"
                  class={`mac-tb-icon-btn ${popoverOpen() ? "is-active" : ""}`}
                  aria-expanded={popoverOpen()}
                  aria-controls="quick-popover"
                  aria-label="Open quick session controls"
                  title="Quick session controls (Model, Memory, Activity)"
                  onClick={() => {
                    setComposerMenu(null);
                    setPopoverOpen((v) => !v);
                  }}
                >
                  <SlidersHorizontal size={14} />
                </button>

                <button
                  type="button"
                  class="mac-tb-icon-btn theme-header-btn"
                  aria-label={`Theme: ${themeMode()}`}
                  title={`Theme: ${themeMode()}`}
                  onClick={cycleTheme}
                >
                  <Show
                    when={themeMode() === "dark"}
                    fallback={
                      <Show when={themeMode() === "light"} fallback={<Monitor size={14} />}>
                        <Sun size={14} />
                      </Show>
                    }
                  >
                    <Moon size={14} />
                  </Show>
                </button>
              </div>

              {/* Frosted Quick Controls Popover anchored directly beneath the quick-controls pill */}
              <Show when={popoverOpen()}>
                <div
                  class="popover-scrim"
                  onClick={() => setPopoverOpen(false)}
                />
                <section
                  id="quick-popover"
                  class="frosted-popover"
                  role="dialog"
                  aria-label="Quick session controls"
                >
                  <div class="pop-head">
                    <div>
                      <div class="pop-title">
                        Quick Controls · {snapshot()?.startup_session || "session"}
                      </div>
                      <div class="pop-sub-hint">Applies on next prompt</div>
                    </div>
                    <span class={`chip-status chip-${statusTone()}`}>
                      <span class="chip-dot" aria-hidden="true" />
                      {statusLabel()}
                    </span>
                  </div>

                  <Show when={snapshot()}>
                    {(snap) => {
                      const actions = new Set(snap().effective_actions || []);
                      const usable = snap().providers.filter(
                        (p) => p.installed && p.available,
                      );
                      const prov = snap().providers.find(
                        (p) => p.name === snap().selected_provider,
                      );
                      const models = prov
                        ? Array.isArray(prov.model_allowed)
                          ? prov.model_allowed
                          : prov.model_preferences || []
                        : [];
                      const efforts = prov?.efforts || [];
                      const recallOn = snap().tuning?.history_turns !== 0;

                      const filteredUsable = () => {
                        const q = popCliFilter().trim().toLowerCase();
                        if (!q || usable.length < 6) return usable;
                        return usable.filter(
                          (p) =>
                            p.name.toLowerCase().includes(q) ||
                            p.name === snap().selected_provider,
                        );
                      };
                      const filteredModels = () => {
                        const q = popModelFilter().trim().toLowerCase();
                        if (!q || models.length < 6) return models;
                        return models.filter(
                          (m) =>
                            m.toLowerCase().includes(q) ||
                            m === snap().tuning?.model,
                        );
                      };
                      const filteredEfforts = () => {
                        const q = popEffortFilter().trim().toLowerCase();
                        if (!q || efforts.length < 6) return efforts;
                        return efforts.filter((eff) => {
                          const lbl =
                            eff === "" ? "cli default" : eff.toLowerCase();
                          return lbl.includes(q) || eff === snap().tuning?.effort;
                        });
                      };

                      return (
                        <div class="controls-stack">
                          <Show when={usable.length > 0 && actions.has("cli")}>
                            <div class="ctrl-block">
                              <Show when={usable.length >= 6}>
                                <div class="ctrl-filter-wrap">
                                  <Search size={11} class="ctrl-filter-ico" />
                                  <input
                                    type="text"
                                    class="ctrl-filter-input"
                                    placeholder={`Filter CLIs (${usable.length})…`}
                                    aria-label="Filter quick CLI list"
                                    value={popCliFilter()}
                                    onInput={(e) =>
                                      setPopCliFilter(e.currentTarget.value)
                                    }
                                  />
                                  <Show when={popCliFilter().length > 0}>
                                    <button
                                      type="button"
                                      class="ctrl-filter-clear"
                                      aria-label="Clear quick CLI filter"
                                      onClick={() => setPopCliFilter("")}
                                    >
                                      <X size={11} />
                                    </button>
                                  </Show>
                                </div>
                              </Show>
                              <label class="ctrl-row">
                                <span class="ctrl-label">CLI</span>
                                <select
                                  class="ctrl-select"
                                  aria-label="Quick CLI"
                                  disabled={
                                    sessionExpired() || Boolean(activeTurnId())
                                  }
                                  value={snap().selected_provider || ""}
                                  onChange={(e) =>
                                    void applySetting(
                                      "cli",
                                      e.currentTarget.value,
                                      (s) =>
                                        `Switched CLI to ${s.selected_provider} — session ${s.startup_session} kept; recalled text can reach this provider.`,
                                    )
                                  }
                                >
                                  <For each={filteredUsable()}>
                                    {(p) => (
                                      <option
                                        value={p.name}
                                        selected={
                                          p.name === snap().selected_provider
                                        }
                                      >
                                        {p.name}
                                      </option>
                                    )}
                                  </For>
                                </select>
                              </label>
                            </div>
                          </Show>

                          <Show
                            when={prov && actions.has("model") && !prov.model_fixed}
                          >
                            <div class="ctrl-block">
                              <Show when={models.length >= 6}>
                                <div class="ctrl-filter-wrap">
                                  <Search size={11} class="ctrl-filter-ico" />
                                  <input
                                    id="quick-model-filter"
                                    type="text"
                                    class="ctrl-filter-input"
                                    placeholder={`Filter models (${models.length})…`}
                                    aria-label="Filter quick model list"
                                    value={popModelFilter()}
                                    onInput={(e) =>
                                      setPopModelFilter(e.currentTarget.value)
                                    }
                                  />
                                  <Show when={popModelFilter().length > 0}>
                                    <button
                                      type="button"
                                      class="ctrl-filter-clear"
                                      aria-label="Clear quick model filter"
                                      onClick={() => setPopModelFilter("")}
                                    >
                                      <X size={11} />
                                    </button>
                                  </Show>
                                </div>
                              </Show>
                              <label class="ctrl-row">
                                <span class="ctrl-label">Model</span>
                                <select
                                  class="ctrl-select"
                                  aria-label="Quick model"
                                  disabled={
                                    sessionExpired() || Boolean(activeTurnId())
                                  }
                                  value={snap().tuning?.model || ""}
                                  onChange={(e) =>
                                    void applySetting(
                                      "model",
                                      e.currentTarget.value || null,
                                    )
                                  }
                                >
                                  <option
                                    value=""
                                    selected={!snap().tuning?.model}
                                  >
                                    Service default
                                  </option>
                                  <For each={filteredModels()}>
                                    {(m) => (
                                      <option
                                        value={m}
                                        selected={snap().tuning?.model === m}
                                      >
                                        {m}
                                      </option>
                                    )}
                                  </For>
                                </select>
                              </label>
                            </div>
                          </Show>

                          <Show when={efforts.length > 0 && actions.has("effort")}>
                            <Show
                              when={efforts.length >= 6}
                              fallback={
                                <div class="ctrl-row">
                                  <span class="ctrl-label">Effort</span>
                                  <div class="seg-pills-3" role="group">
                                    <For each={efforts.slice(0, 3)}>
                                      {(eff) => (
                                        <button
                                          type="button"
                                          class={`seg-pill-btn ${snap().tuning?.effort === eff ? "is-active" : ""}`}
                                          disabled={
                                            sessionExpired() ||
                                            Boolean(activeTurnId())
                                          }
                                          onClick={() =>
                                            void applySetting("effort", eff)
                                          }
                                        >
                                          {eff || "CLI"}
                                        </button>
                                      )}
                                    </For>
                                  </div>
                                </div>
                              }
                            >
                              <div class="ctrl-block">
                                <div class="ctrl-filter-wrap">
                                  <Search size={11} class="ctrl-filter-ico" />
                                  <input
                                    type="text"
                                    class="ctrl-filter-input"
                                    placeholder={`Filter effort (${efforts.length})…`}
                                    aria-label="Filter quick effort list"
                                    value={popEffortFilter()}
                                    onInput={(e) =>
                                      setPopEffortFilter(e.currentTarget.value)
                                    }
                                  />
                                  <Show when={popEffortFilter().length > 0}>
                                    <button
                                      type="button"
                                      class="ctrl-filter-clear"
                                      aria-label="Clear quick effort filter"
                                      onClick={() => setPopEffortFilter("")}
                                    >
                                      <X size={11} />
                                    </button>
                                  </Show>
                                </div>
                                <label class="ctrl-row">
                                  <span class="ctrl-label">Effort</span>
                                  <select
                                    class="ctrl-select"
                                    aria-label="Quick effort"
                                    disabled={
                                      sessionExpired() || Boolean(activeTurnId())
                                    }
                                    value={
                                      snap().tuning?.effort === null ||
                                      snap().tuning?.effort === undefined
                                        ? "__service_default__"
                                        : snap().tuning?.effort || ""
                                    }
                                    onChange={(e) => {
                                      const raw = e.currentTarget.value;
                                      void applySetting(
                                        "effort",
                                        raw === "__service_default__"
                                          ? null
                                          : raw,
                                      );
                                    }}
                                  >
                                    <option
                                      value="__service_default__"
                                      selected={
                                        snap().tuning?.effort === null ||
                                        snap().tuning?.effort === undefined
                                      }
                                    >
                                      Service default
                                    </option>
                                    <For each={filteredEfforts()}>
                                      {(eff) => (
                                        <option
                                          value={eff}
                                          selected={snap().tuning?.effort === eff}
                                        >
                                          {eff === "" ? "CLI default" : eff}
                                        </option>
                                      )}
                                    </For>
                                  </select>
                                </label>
                              </div>
                            </Show>
                          </Show>

                          <div class="toggle-grid">
                            <Show
                              when={
                                (snap().history_limits?.turns_max || 0) > 0 &&
                                actions.has("memory")
                              }
                            >
                              <button
                                type="button"
                                class={`toggle-pill ${recallOn ? "is-on" : ""}`}
                                disabled={
                                  sessionExpired() || Boolean(activeTurnId())
                                }
                                onClick={() =>
                                  void applySetting("memory", recallOn ? 0 : null)
                                }
                              >
                                <span class="toggle-dot" aria-hidden="true" />
                                <span>
                                  {recallOn ? "Recall: On" : "Recall: Off"}
                                </span>
                              </button>
                            </Show>
                            <Show when={actions.has("activity")}>
                              <button
                                type="button"
                                class={`toggle-pill ${snap().activity_enabled ? "is-on" : ""}`}
                                disabled={sessionExpired()}
                                onClick={() =>
                                  void applySetting(
                                    "activity",
                                    !snap().activity_enabled,
                                  )
                                }
                              >
                                <Activity size={13} />
                                <span>
                                  {snap().activity_enabled
                                    ? "Bottle: On"
                                    : "Bottle: Off"}
                                </span>
                              </button>
                            </Show>
                          </div>
                        </div>
                      );
                    }}
                  </Show>

                  <div class="pop-foot">
                    <span>Applies on next prompt</span>
                    <button
                      type="button"
                      class="pop-kbd-btn"
                      onClick={() => {
                        setPopoverOpen(false);
                        setPaletteOpen(true);
                      }}
                    >
                      ⌘K all actions
                    </button>
                  </div>
                </section>
              </Show>
            </div>

            <Show when={activeTurnId() && activeTurnEntry()?.cancellable !== false}>
              <button
                type="button"
                class="mac-tb-stop-btn"
                disabled={Boolean(activeTurnEntry()?.stopping)}
                onClick={() => void requestStop(activeTurnId())}
              >
                <Square size={10} />
                <span>{activeTurnEntry()?.stopping ? "Stopping…" : "Stop"}</span>
              </button>
            </Show>
            </>
          }
        />

        {/* Main-Stage Tabs (Chat | History / saved exchange tabs, up to 6 closable) */}
        <Show when={stageTabs().length > 1}>
          <div
            id="stage-tab-bar"
            class="stage-tab-bar"
            role="tablist"
            aria-label="Workspace stage tabs"
          >
            <For each={stageTabs()}>
              {(tab, idx) => {
                const isActive = () => activeStageTabId() === tab.id;
                return (
                  <div class={`stage-tab-wrap ${isActive() ? "is-active" : ""}`}>
                    <button
                      type="button"
                      role="tab"
                      class="stage-tab-btn"
                      aria-selected={isActive()}
                      tabIndex={isActive() ? 0 : -1}
                      onKeyDown={(ev) => onStageTabKeyDown(ev, idx())}
                      onClick={() => setActiveStageTabId(tab.id)}
                    >
                      <Show when={tab.kind === "chat" && activeTurnId()}>
                        <span class="st-live-dot" aria-hidden="true" />
                      </Show>
                      <Show when={tab.kind === "history-all"}>
                        <Clock size={12} />
                      </Show>
                      <span class="st-label">{tab.title}</span>
                    </button>
                    <Show when={tab.kind !== "chat"}>
                      <button
                        type="button"
                        class="stage-tab-close"
                        aria-label={`Close ${tab.title} tab`}
                        onClick={() => closeStageTab(tab.id)}
                      >
                        <X size={11} />
                      </button>
                    </Show>
                  </div>
                );
              }}
            </For>
          </div>
        </Show>

        {/* Top Banner Region */}
        <div id="banner-region" class="banner-region" aria-live="polite">
          <For each={banners}>
            {(b) => (
              <div class={`banner banner-${b.kind}`}>
                <span class="banner-text">
                  {b.resolvedText || b.text}
                </span>
                <Show when={b.checkTurnId && !b.resolvedText}>
                  <button
                    type="button"
                    class="btn btn-sm"
                    disabled={b.checking}
                    onClick={() => void runBannerCheck(b.id, b.checkTurnId!)}
                  >
                    {b.checking ? "Checking…" : "Check status"}
                  </button>
                </Show>
              </div>
            )}
          </For>
        </div>

        {/* Main Stage Body: Chat OR Open History Timeline Tab OR Saved Exchange Tab */}
        <Show
          when={activeStageTabId() === "chat"}
          fallback={
            <Show
              when={stageTabs().find((t) => t.id === activeStageTabId())}
              keyed
            >
              {(current) =>
                current.kind === "history-all" ? (
                  <HistoryTimelineTab
                    sessionName={snapshot()?.startup_session || "session"}
                    provider={snapshot()?.selected_provider || "Assistant"}
                    rows={historyRows()}
                    hasMore={historyHasMore()}
                    loading={historyLoading()}
                    error={historyError()}
                    canReset={historyCanReset()}
                    onLoadOlder={() => void loadHistory(true)}
                    onReloadPage1={() => void loadHistory(false)}
                    onOpenExchangeTab={(ex) => openExchangeAsTab(ex)}
                    onShowInChat={(ex) => jumpToExchangeInChat(ex)}
                    onBackToChat={() => setActiveStageTabId("chat")}
                    onExpandBlock={(b) => setExpandedBlock(b)}
                    onCopied={(ok) =>
                      pushToast(
                        ok ? "Copied to clipboard" : "Copy failed",
                        ok ? "ok" : "error",
                        1600,
                      )
                    }
                  />
                ) : current.kind === "exchange" ? (
                  <ExchangeStageTab
                    sessionName={snapshot()?.startup_session || "session"}
                    provider={snapshot()?.selected_provider || "Assistant"}
                    exchange={current.exchange}
                    inChat={loadedChatKeys().has(current.exchangeKey)}
                    onJumpToChat={() => jumpToExchangeInChat(current.exchange)}
                    onBackToChat={() => setActiveStageTabId("chat")}
                    onExpandBlock={(b) => setExpandedBlock(b)}
                    onCopied={(ok) =>
                      pushToast(
                        ok ? "Copied to clipboard" : "Copy failed",
                        ok ? "ok" : "error",
                        1600,
                      )
                    }
                  />
                ) : null
              }
            </Show>
          }
        >
        {/* Conversation Timeline + Floating Jump-to-Bottom Pill */}
        <div class="chat-stage-wrap" onDragOver={onStageDragOver} onDrop={onStageDrop}
          onDragLeave={(event) => {
            if (!event.relatedTarget || !event.currentTarget.contains(event.relatedTarget as Node)) setDropOverlay(false);
          }}>
        <Show when={dropOverlay()}>
          <div class="attachment-dropzone" aria-live="polite" role="status">
            <div class="attachment-drop-card">
              <strong>Drop files to attach to this prompt</strong>
              <span>Up to 4 files per message · Max 10 MiB each</span>
              <small>Drag &amp; drop / Paste</small>
            </div>
          </div>
        </Show>
        <main
          id="chat"
          class="chat-stage"
          aria-label="Conversation"
          ref={scrollEl}
          onScroll={() => {
            if (!scrollEl) return;
            const near =
              scrollEl.scrollHeight -
                scrollEl.scrollTop -
                scrollEl.clientHeight <
              52;
            setPinnedToBottom(near);
            if (near && unreadStreamCount() > 0) {
              setUnreadStreamCount(0);
            }
            // Infinite scroll at top of chat: load older exchanges above while keeping stable scroll position
            if (
              scrollEl.scrollTop <= 18 &&
              scrollEl.scrollHeight > scrollEl.clientHeight + 24 &&
              snapshot()?.effective_actions.includes("history") &&
              !loadingOlderInChat() &&
              !historyLoading() &&
              (!historyLoadedOnce() || historyHasMore())
            ) {
              void prependOlderIntoChat();
            }
          }}
        >
          <div class="chat-measure">
            <Show
              when={
                entries.length > 0 &&
                snapshot()?.effective_actions.includes("history") &&
                (loadingOlderInChat() || historyHasMore() || !historyLoadedOnce())
              }
            >
              <div id="chat-top-history" class="chat-top-history">
                <Show
                  when={!loadingOlderInChat()}
                  fallback={<PillLoader label="Loading older exchanges…" />}
                >
                  <button
                    id="chat-load-older-btn"
                    type="button"
                    class="chat-older-pill-btn"
                    onClick={() => void prependOlderIntoChat()}
                  >
                    <Clock size={12} />
                    <span>Load older exchanges above</span>
                  </button>
                </Show>
              </div>
            </Show>
            <Show
              when={entries.length > 0}
              fallback={
                <section id="empty-state" class="empty-state">
                  <div class="empty-brand-lockup" aria-label="H-Network">
                    <HNetworkPillLogo class="hnet-pill-logo logo-hero" />
                  </div>

                  <div class="empty-hero-halo">
                    <AgentAvatar
                      size="xl"
                      mood={avatarMood()}
                      provider={snapshot()?.selected_provider}
                      heroTilt={true}
                    />
                  </div>
                  <h1 id="empty-title" class="empty-title">
                    <Show
                      when={snapshot()}
                      fallback="Connecting to h-agent…"
                    >
                      {(snap) => (
                        <>
                          Ready in session{" "}
                          <span>{snap().startup_session}</span>
                        </>
                      )}
                    </Show>
                  </h1>
                  <p class="empty-sub">
                    {snapshot()
                      ? `Connected to ${snapshot()!.selected_provider || "h-agent"} · Single served workspace · Manage sessions, accounts, and host settings on the CLI.`
                      : "Establishing authenticated loopback session…"}
                  </p>

                  <Show when={snapshot()}>
                    {(snap) => (
                      <div class="empty-meta-pills">
                        <span class="meta-pill is-sky">
                          ✦ {modelEffortSummary().primary}
                        </span>
                        <Show when={modelEffortSummary().effort}>
                          <span class="meta-pill">
                            Effort: {modelEffortSummary().effort}
                          </span>
                        </Show>
                        <span class="meta-pill">
                          Recall: {recallRingText()}
                        </span>
                        <Show when={snap().activity_enabled}>
                          <span class="meta-pill is-ok">
                            Activity Bottle: On
                          </span>
                        </Show>
                      </div>
                    )}
                  </Show>

                  <Show when={snapshot() && !sessionExpired()}>
                    <div class="suggestion-grid">
                      <For each={SUGGESTIONS}>
                        {(item) => (
                          <button
                            type="button"
                            class="suggestion-card"
                            onClick={() => {
                              setDraft(item.prompt);
                              promptEl?.focus();
                            }}
                          >
                            <span
                              class={`sug-ico ico-${item.tone}`}
                              aria-hidden="true"
                            >
                              {item.icon}
                            </span>
                            <span class="sug-title">{item.title}</span>
                            <span class="sug-desc">{item.desc}</span>
                          </button>
                        )}
                      </For>
                    </div>
                  </Show>
                </section>
              }
            >
              <div id="timeline" class="timeline">
                <For each={entries}>
                  {(entry) => {
                    if (entry.kind === "notice") {
                      return (
                        <div
                          class={`msg-notice notice-${entry.tone}`}
                          role="status"
                        >
                          {entry.text}
                        </div>
                      );
                    }

                    if (entry.kind === "user") {
                      const isHl = () =>
                        Boolean(
                          entry.historyKey &&
                            highlightedKey() === entry.historyKey,
                        );
                      return (
                        <article
                          data-history-key={entry.historyKey}
                          class={`turn-user-wrap ${entry.accepted ? "has-receipt" : ""} ${isHl() ? "is-jump-highlight" : ""}`}
                        >
                          <AttachmentRows items={entry.attachments} direction="in" unavailableIds={unavailableAttachments()} onDownload={(item) => void downloadFile(item)} />
                          <div class="turn-user-bubble-box">
                            <div class="turn-user-pill">
                              <span class="sr-only">You: </span>
                              <RichContent text={entry.text} />
                            </div>
                            <Show when={entry.accepted}>
                              <span
                                class="receipt-float"
                                title="Accepted by agent"
                                aria-label="Accepted"
                              >
                                👀
                              </span>
                            </Show>
                          </div>
                          <Show when={entry.timestamp}>
                            <span
                              class="turn-ts"
                              title={formatTooltipTimestamp(entry.completedAtIso)}
                            >
                              {entry.timestamp}
                            </span>
                          </Show>
                        </article>
                      );
                    }

                    const isRunning = () => !entry.settled;
                    const phaseText = () => {
                      switch (entry.phase) {
                        case "thinking":
                          return "thinking…";
                        case "working":
                          return "working…";
                        case "stopping":
                          return "stopping…";
                        case "cancelled":
                          return "stopped";
                        case "failed":
                          return "failed";
                        case "uncertain":
                          return "outcome unknown";
                        case "busy":
                          return "busy";
                        case "rejected":
                          return "rejected";
                        default:
                          return entry.recoveredNote || "";
                      }
                    };

                    if (entry.phase === "uncertain" && !entry.bodyText.trim()) {
                      return (
                        <article class="recovery-card">
                          <div class="recovery-top">
                            <SplitPillMascot provider={entry.provider} />
                            <div class="recovery-copy">
                              <div class="recovery-meta">
                                {entry.provider} · {entry.timestamp} · Submission
                                uncertain
                              </div>
                              <h2 class="recovery-title">
                                We couldn&apos;t confirm whether this prompt
                                started
                              </h2>
                              <p class="recovery-body">
                                {entry.warningText || UNCERTAIN_TEXT}
                              </p>
                              <div class="recovery-actions">
                                <Show when={entry.canCheckStatus}>
                                  <button
                                    type="button"
                                    class="btn-matching-half"
                                    disabled={entry.checkInFlight}
                                    onClick={() =>
                                      void runTurnCheck(entry.turnId)
                                    }
                                  >
                                    <RotateCw
                                      size={13}
                                      class={`half-cap-icon ${entry.checkInFlight ? "step-icon-spin" : ""}`}
                                    />
                                    <span>
                                      {entry.checkInFlight
                                        ? "Checking…"
                                        : "Check status"}
                                    </span>
                                  </button>
                                </Show>
                              </div>
                            </div>
                          </div>
                          <div class="recovery-foot">
                            POST /check · No automatic retry · Read-only host
                            probe
                          </div>
                        </article>
                      );
                    }

                    return (
                      <article
                        data-history-key={entry.historyKey}
                        class={`turn-assistant-card ${entry.phase === "failed" && !entry.bodyText.trim() ? "is-error-card" : ""} ${entry.historyKey && highlightedKey() === entry.historyKey ? "is-jump-highlight" : ""}`}
                      >
                        <div class="assistant-head">
                          <div class="assistant-who">
                            <span class="mini-pill-dot" aria-hidden="true">
                              <span class="mp-l" />
                              <span
                                class={`mp-r ${entry.phase === "completed" ? "is-ok" : entry.phase === "failed" ? "is-err" : ""}`}
                              />
                            </span>
                            <span class="assistant-prov">{entry.provider}</span>
                            <Show when={phaseText()}>
                              <span class="assistant-sep">·</span>
                              <span
                                class={`assistant-phase ${entry.phase === "cancelled" ? "is-warn" : entry.phase === "failed" ? "is-err" : ""}`}
                              >
                                {phaseText()}
                              </span>
                            </Show>
                            <Show when={entry.timestamp}>
                              <span
                                class="turn-ts"
                                title={formatTooltipTimestamp(entry.completedAtIso)}
                              >
                                {entry.timestamp}
                              </span>
                            </Show>
                          </div>

                          <div class="assistant-head-actions">
                            <Show when={entry.settled && entry.bodyText.trim()}>
                              <button
                                type="button"
                                class="ghost-mini-btn"
                                aria-label="Copy reply"
                                onClick={() =>
                                  void handleCopyReply(
                                    entry.turnId,
                                    entry.bodyText,
                                  )
                                }
                              >
                                <Show
                                  when={copiedTurnId() === entry.turnId}
                                  fallback={<Copy size={13} />}
                                >
                                  <Check size={13} />
                                </Show>
                                <span>
                                  {copiedTurnId() === entry.turnId
                                    ? "Copied"
                                    : "Copy"}
                                </span>
                              </button>
                            </Show>

                            <Show when={isRunning() && entry.cancellable}>
                              <button
                                type="button"
                                class="stop-mini-btn"
                                disabled={entry.stopping}
                                onClick={() => void requestStop(entry.turnId)}
                              >
                                <Square size={10} />
                                <span>
                                  {entry.stopping ? "Stopping…" : "Stop"}
                                </span>
                              </button>
                            </Show>
                          </div>
                        </div>

                        <Show
                          when={
                            snapshot()?.activity_enabled &&
                            entry.steps.length > 0
                          }
                        >
                          <ActivityTimeline
                            turnId={entry.turnId}
                            provider={entry.provider}
                            steps={entry.steps}
                            open={entry.activityOpen}
                            settled={entry.settled}
                            outcomeLabel={
                              entry.settled ? entry.phase : null
                            }
                            onToggle={() => {
                              const i = findAssistantIndex(entry.turnId);
                              if (i >= 0) {
                                setEntries(
                                  i,
                                  produce((e) => {
                                    if (e.kind === "assistant") {
                                      e.activityOpen = !e.activityOpen;
                                    }
                                  }),
                                );
                              }
                            }}
                          />
                        </Show>

                        <div class="assistant-body">
                          <Show
                            when={entry.bodyText.trim()}
                            fallback={
                              <Show when={isRunning()}>
                                <div
                                  class="streaming-dots"
                                  aria-label="Waiting for reply"
                                >
                                  <span />
                                  <span />
                                  <span />
                                </div>
                              </Show>
                            }
                          >
                            <RichContent
                              text={entry.bodyText}
                              onExpand={(b) => setExpandedBlock(b)}
                              onCopied={(ok) =>
                                pushToast(
                                  ok ? "Copied to clipboard" : "Copy failed",
                                  ok ? "ok" : "error",
                                  1600,
                                )
                              }
                            />
                          </Show>
                        </div>

                        <AttachmentRows items={entry.attachments} direction="out" unavailableIds={unavailableAttachments()} onDownload={(item) => void downloadFile(item)} />
                        <Show when={entry.attachmentError}>
                          <div class="turn-callout callout-warn attachment-error-callout"><AlertTriangle size={15} aria-hidden="true" /><strong>attachment_error:</strong><span>{entry.attachmentError}</span></div>
                        </Show>

                        <Show
                          when={
                            entry.warningText ||
                            entry.errorText ||
                            entry.canCheckStatus
                          }
                        >
                          <div class="turn-footer">
                            <Show when={entry.warningText}>
                              <div class="turn-callout callout-warn">
                                <span>{entry.warningText}</span>
                                <Show when={entry.canCheckStatus}>
                                  <button
                                    type="button"
                                    class="btn btn-sm"
                                    disabled={entry.checkInFlight}
                                    onClick={() =>
                                      void runTurnCheck(entry.turnId)
                                    }
                                  >
                                    {entry.checkInFlight
                                      ? "Checking…"
                                      : "Check status"}
                                  </button>
                                </Show>
                              </div>
                            </Show>
                            <Show when={entry.errorText}>
                              <div class="turn-callout callout-err">
                                <AgentAvatar
                                  size="xs"
                                  mood="error"
                                  provider={entry.provider}
                                />
                                <span>{entry.errorText}</span>
                              </div>
                            </Show>
                          </div>
                        </Show>
                      </article>
                    );
                  }}
                </For>
              </div>
            </Show>
          </div>
        </main>

        {/* Floating Jump-to-Bottom Pill (only when scrolled up while new content streams) */}
        <div class="jump-latest-anchor" role="status" aria-live="polite">
          <Show
            when={
              !pinnedToBottom() &&
              unreadStreamCount() > 0 &&
              entries.length > 0
            }
          >
            <button
              id="jump-latest"
              type="button"
              class="jump-latest-btn"
              aria-label={`${unreadStreamCount()} new streamed ${unreadStreamCount() === 1 ? "item" : "items"}. Jump to bottom and resume following`}
              onClick={() => jumpToBottomAndFollow()}
            >
              <ArrowDown size={14} aria-hidden="true" />
              <span class="jump-unread-badge" aria-hidden="true">
                {unreadStreamCount()}
              </span>
              <span>new · Jump to bottom</span>
            </button>
          </Show>
        </div>
        </div>
        </Show>

        {/* Shared Compact Integrated Composer (Single Container, Attached Gel Strip & Internal Toolbar) */}
        <IntegratedComposer
          shellId="composer-shell"
          formId="composer-form"
          inputId="prompt-input"
          textareaRef={(el) => {
            promptEl = el;
          }}
          value={draft()}
          onInput={(v) => setDraft(v)}
          onSubmit={() => void submitPrompt()}
          placeholder={
            snapshot()?.selected_provider
              ? `Ask ${activeConnLabel()} in ${snapshot()!.startup_session}…`
              : "Send a message…"
          }
          disabled={sessionExpired() || !snapshot()}
          working={Boolean(activeTurnId())}
          stopping={Boolean(activeTurnEntry()?.stopping)}
          canSend={canSend() && stagedUploads().every((item) => item.status === "ready" && Boolean(item.attachmentId))}
          hasAttachments={stagedUploads().length > 0 && stagedUploads().every((item) => item.status === "ready")}
          sendDisabledReason={stagedUploads().some((item) => item.status === "uploading")
            ? "Wait for uploads to finish before sending."
            : stagedUploads().some((item) => item.status === "error")
              ? "Retry or remove failed attachments before sending."
              : undefined}
          stagedTray={<ComposerStagedTray staged={stagedUploads()} maxPerRun={Math.min(snapshot()?.attachment_limits?.max_per_run || 4, 4)} onRemove={(id) => void removeAttachment(id)} onRetry={enqueueUpload} />}
          onPasteFiles={pickAttachments}
          canStop={true}
          onStop={() => void requestStop(activeTurnId())}
          hasProgressStrip={Boolean(
            activeTurnId() && snapshot()?.activity_enabled !== false,
          )}
          progressStrip={
            (() => {
              const entry = () => activeTurnEntry();
              const steps = () => entry()?.steps || [];
              const windowSteps = () => steps().slice(-MAX_ACTIVITY_STEPS);
              const sum = () => activeTurnSummary();
              return (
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
                    onClick={() => openPanelTo()}
                  >
                    <span class="cps-pills" aria-hidden="true">
                      <Show
                        when={windowSteps().length > 0}
                        fallback={<span class="cps-dot is-running" />}
                      >
                        <For each={windowSteps()}>
                          {(st) => {
                            const b = () => classifyStep(st, false);
                            return (
                              <span
                                class={`cps-dot is-${b()}`}
                                title={`${st.name || st.kind}: ${b()}`}
                              />
                            );
                          }}
                        </For>
                      </Show>
                    </span>
                    <span class="cps-step-name">
                      {sum()?.currentStepName || "Thinking…"}
                    </span>
                    <span class="cps-count">
                      {formatStepCount(sum()?.total || 0)}
                    </span>
                  </button>
                </div>
              );
            })()
          }
          leadingControls={
            <Show when={snapshot()}>
              <ComposerQuickRow
                snapshot={snapshot()}
                busy={Boolean(activeTurnId())}
                sessionExpired={sessionExpired()}
                openMenu={composerMenu()}
                onOpenMenuChange={(m) => {
                  if (m) setPopoverOpen(false);
                  setComposerMenu(m);
                }}
                onApplyCli={(val) =>
                  void applySetting(
                    "cli",
                    val,
                    (s) =>
                      `Switched CLI to ${s.selected_provider} — session ${s.startup_session} kept; recalled text can reach this provider.`,
                  )
                }
                onApplyEffort={(val) => void applySetting("effort", val)}
                stagedUploads={stagedUploads()}
                onPickAttachments={pickAttachments}
                onRemoveAttachment={(id) => void removeAttachment(id)}
                onRetryAttachment={enqueueUpload}
              />
            </Show>
          }
          trailingControls={
            <Show
              when={snapshot()?.effective_actions.includes("history")}
            >
              <div class="cq-slot">
                <button
                  id="composer-history-btn"
                  type="button"
                  class={`cq-chip is-icon-only ${
                    historyDrawerOpen() || activeStageTabId() === "history-all"
                      ? "is-active-panel"
                      : ""
                  }`}
                  aria-expanded={
                    historyDrawerOpen() || activeStageTabId() === "history-all"
                  }
                  aria-controls="history-drawer"
                  aria-label="Toggle conversation history"
                  title="History (Ctrl/Cmd+H)"
                  onClick={() => {
                    setComposerMenu(null);
                    if (historyDrawerOpen()) {
                      setHistoryDrawerOpen(false);
                    } else {
                      openHistoryDrawer();
                    }
                  }}
                >
                  <Clock size={14} aria-hidden="true" />
                </button>
              </div>
            </Show>
          }
        />
      </div>
      }
      inspector={
        <HistoryDrawer
          open={historyDrawerOpen()}
          sessionName={snapshot()?.startup_session || "session"}
          rows={historyRows()}
          hasMore={historyHasMore()}
          loading={historyLoading()}
          error={historyError()}
          canReset={historyCanReset()}
          loadedChatKeys={loadedChatKeys()}
          onClose={() => setHistoryDrawerOpen(false)}
          onLoadOlder={() => void loadHistory(true)}
          onReloadPage1={() => void loadHistory(false)}
          onJumpToChat={(ex) => jumpToExchangeInChat(ex)}
          onOpenExchangeTab={(ex) => openExchangeAsTab(ex)}
          onOpenTimelineTab={() => openHistoryTimelineTab()}
          onExpandBlock={(b) => setExpandedBlock(b)}
          onDownloadAttachment={(item) => void downloadFile(item)}
          unavailableAttachments={unavailableAttachments()}
          onCopied={(ok) =>
            pushToast(
              ok ? "Copied to clipboard" : "Copy failed",
              ok ? "ok" : "error",
              1600,
            )
          }
        />
      }
      overlays={
        <>
          {/* Command Palette (Ctrl/Cmd-K) */}
          <CommandPalette
            open={paletteOpen()}
            commands={paletteCommands()}
            onClose={() => setPaletteOpen(false)}
          />

          {/* Shared Expanded Rich Block Lightbox */}
          <ExpandedBlockModal
            block={expandedBlock()}
            onClose={() => setExpandedBlock(null)}
            onCopied={(ok) =>
              pushToast(
                ok ? "Copied to clipboard" : "Copy failed",
                ok ? "ok" : "error",
                1600,
              )
            }
          />

          {/* Shared Animated Toast Stack */}
          <ToastStack items={toasts} />
        </>
      }
    />
  );
}
