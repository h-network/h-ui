/* Clean-room Direct Chat View for a single h-mesh colleague */
import { For, Show, createEffect, createMemo, createSignal, onCleanup } from "solid-js";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronDown,
  Clock,
  Copy,
  Lock,
  MoreHorizontal,
  PanelLeft,
  PanelRight,
  Pause,
  Play,
  RefreshCw,
  Shield,
  Square,
} from "lucide-solid";
import { AgentAvatar, type AvatarMood } from "../components/AgentAvatar";
import { AttachmentRows } from "../components/AttachmentRows";
import { formatStepCount } from "../lib/activity";
import { copyText } from "../lib/clipboard";
import type {
  ActivityStep,
  ConnectionItem,
  ExpandedBlockState,
} from "../lib/types";
import { ActivityBottle } from "../shared/ActivityBottle";
import { ActivityTimeline } from "../shared/ActivityTimeline";
import { ConnectionSwitcher } from "../shared/ConnectionSwitcher";
import { ExpandedBlockModal } from "../shared/ExpandedBlockModal";
import { OfficeHistoryList } from "../shared/HistoryList";
import { InspectorPanel } from "../shared/InspectorPanel";
import { Pill } from "../shared/Pill";
import { RichContent } from "../shared/RichContent";
import type { SharedToastItem } from "../shared/ToastStack";
import {
  ThemeCycleIcon,
  UnifiedHeader,
  themeModeLabel,
} from "../shared/UnifiedHeader";
import {
  ComposerAttachSlot,
  ComposerStagedTray,
  IntegratedComposer,
} from "../components/IntegratedComposer";
import type { StagedUpload } from "../components/IntegratedComposer";
import type {
  AgentBoard,
  DeliveryCustody,
  LocalChatMessage,
  AttachmentRef,
  OfficeAgent,
  OfficeTheme,
  OfficeTurn,
  ToolStepItem,
} from "./types";

export interface OfficeChatViewProps {
  officeName: string;
  connections: ConnectionItem[];
  activeConnectionId: string;
  onSelectConnection?: (id: string) => void;
  agent: OfficeAgent;
  isLead: boolean;
  isMobile: boolean;
  hasAdmin: boolean;
  theme: OfficeTheme;
  sidebarCollapsed: boolean;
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
  onToggleSidebar: () => void;
  onCycleTheme: () => void;
  onToggleInspector: () => void;
  onMobileBack: () => void;
  onLoadOlderHistory: () => void;
  onReloadHistory: () => void;
  onSend: (text: string, agentName: string) => void;
  onSendAttachment: (agentName: string, attachment: AttachmentRef) => Promise<"accepted" | "rejected" | "uncertain">;
  onUploadAttachment: (file: File, onProgress: (progress: number) => void) => Promise<AttachmentRef>;
  onDiscardAttachment: (attachmentId: string) => Promise<boolean>;
  onDownloadAttachment: (item: AttachmentRef) => Promise<"downloaded" | "missing" | "failed">;
  onStop: (turnId: string) => void;
  onCheckDelivery: (turnId: string) => void;
  onOpenBoard: () => void;
  onOpenAdmin: () => void;
  onRequestPauseResume: (action: "pause" | "resume") => void;
  onRequestPortSwap?: (port: "headless" | "tmux") => void;
  swapFailure?: { from: "headless" | "tmux"; to: "headless" | "tmux"; reason: "drain_timeout" | "invalid_state" | "host_error" } | null;
  onRetryPortSwap?: () => void;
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

function presenceTitle(state: string): string {
  if (!state) return "Unknown";
  return state.charAt(0).toUpperCase() + state.slice(1);
}

function switchElapsed(since: string, now: number): number {
  const start = Date.parse(since);
  return Number.isFinite(start) ? Math.max(0, Math.floor((now - start) / 1000)) : 0;
}

export function OfficeChatView(props: OfficeChatViewProps) {
  const [draftsByAgent, setDraftsByAgent] = createSignal<Record<string, string>>({});
  const [inspTab, setInspTab] = createSignal<"agent" | "history" | "tickets">("agent");
  const [switchTick, setSwitchTick] = createSignal(Date.now());

  createEffect(() => {
    if (!props.agent.switching) return;
    const timer = window.setInterval(() => setSwitchTick(Date.now()), 1000);
    onCleanup(() => window.clearInterval(timer));
  });
  const [attachOpen, setAttachOpen] = createSignal(false);
  const [stagedByAgent, setStagedByAgent] = createSignal<Record<string, StagedUpload[]>>({});
  const [sendingFilesByAgent, setSendingFilesByAgent] = createSignal<Record<string, boolean>>({});
  const [dropOverlay, setDropOverlay] = createSignal(false);
  const [unavailableFiles, setUnavailableFiles] = createSignal<Set<string>>(new Set());
  const uploadFiles = new Map<string, File>();
  const [colleagueMenuOpen, setColleagueMenuOpen] = createSignal(false);
  const [scrolledUp, setScrolledUp] = createSignal(false);
  const [unseenCount, setUnseenCount] = createSignal(0);
  const [expandedBlock, setExpandedBlock] =
    createSignal<ExpandedBlockState | null>(null);
  const [openToolsMap, setOpenToolsMap] = createSignal<Record<string, boolean>>({});
  const [copiedMsgId, setCopiedMsgId] = createSignal<string | null>(null);
  let scrollEl: HTMLDivElement | undefined;

  createEffect(() => {
    if (!colleagueMenuOpen()) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        setColleagueMenuOpen(false);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    onCleanup(() => document.removeEventListener("keydown", onKeyDown));
  });

  const canSend = createMemo(
    () => !props.agent.paused && !props.agent.switching && props.agent.actions.includes("send"),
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
  const canPause = createMemo(() => !props.agent.switching && props.agent.actions.includes("pause"));
  const canResume = createMemo(() => !props.agent.switching && props.agent.actions.includes("resume"));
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

  const maxBytes = () => Math.min(props.agent.attachment_max_bytes || 0, 10 * 1024 * 1024);
  const maxFileMiB = () => Math.ceil(maxBytes() / (1024 * 1024));
  const canAttach = createMemo(() => props.agent.actions.includes("attachments") && maxBytes() > 0);
  const draft = () => draftsByAgent()[props.agent.name] || "";
  const staged = () => stagedByAgent()[props.agent.name] || [];
  const sendingFiles = () => Boolean(sendingFilesByAgent()[props.agent.name]);

  function setDraftFor(agentName: string, value: string) {
    setDraftsByAgent((current) => ({ ...current, [agentName]: value }));
  }

  function updateStaged(agentName: string, update: (items: StagedUpload[]) => StagedUpload[]) {
    setStagedByAgent((current) => ({ ...current, [agentName]: update(current[agentName] || []) }));
  }

  function setSendingFilesFor(agentName: string, value: boolean) {
    setSendingFilesByAgent((current) => ({ ...current, [agentName]: value }));
  }

  function chooseFiles(files: File[]) {
    const agentName = props.agent.name;
    const max = maxBytes();
    for (const file of files) {
      if ((stagedByAgent()[agentName] || []).length >= 4) {
        props.onToast?.("Up to 4 files can be attached.", "warn");
        break;
      }
      const badName = !file.name || file.name.startsWith(".") || file.name.startsWith("-")
        || /[\\/\u0000-\u001f]/.test(file.name) || file.name.trim() !== file.name
        || new TextEncoder().encode(file.name).length > 200;
      const error = badName ? "Filename is invalid" : file.size === 0 ? "File is empty"
        : file.size > max ? "File exceeds the attachment size limit" : undefined;
      const id = `office-upload-${Date.now()}-${Math.random().toString(16).slice(2)}`;
      const previewUrl = ["image/png", "image/jpeg", "image/webp", "image/gif"].includes(file.type.toLowerCase())
        ? URL.createObjectURL(file) : undefined;
      const row: StagedUpload = { id, filename: file.name || "attachment.bin", mimeType: file.type || "application/octet-stream",
        sizeBytes: file.size, status: error ? "error" : "uploading", progress: 0, previewUrl,
        error, retryable: Boolean(error && !badName && file.size > 0 && file.size <= max) };
      updateStaged(agentName, (cur) => [...cur, row]);
      uploadFiles.set(id, file);
      if (error) {
        props.onToast?.(error, "error");
        continue;
      }
      void uploadOne(agentName, id, file);
    }
  }

  async function uploadOne(agentName: string, id: string, file: File) {
    try {
      const ref = await props.onUploadAttachment(file, (progress) => updateStaged(agentName, (cur) => cur.map((item) =>
        item.id === id ? { ...item, progress } : item)));
      updateStaged(agentName, (cur) => cur.map((item) => item.id === id
        ? { ...item, status: "ready", attachmentId: ref.attachment_id, progress: 100, error: undefined } : item));
    } catch (error) {
      const message = error instanceof Error ? error.message : "Upload failed — retry is safe.";
      const retryable = Boolean(error && typeof error === "object" && "retryable" in error
        && (error as { retryable?: boolean }).retryable);
      updateStaged(agentName, (cur) => cur.map((item) => item.id === id
        ? { ...item, status: "error", error: retryable ? "Upload failed — retry is safe" : message, retryable } : item));
      props.onToast?.(retryable ? "Upload failed — retry is safe" : message, "error");
    }
  }

  async function removeStaged(id: string) {
    const agentName = props.agent.name;
    const item = (stagedByAgent()[agentName] || []).find((row) => row.id === id);
    if (!item) return;
    if (item.attachmentId && !item.submitted && !(await props.onDiscardAttachment(item.attachmentId))) {
      props.onToast?.("Could not remove this staged file.", "warn");
      return;
    }
    if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
    uploadFiles.delete(id);
    updateStaged(agentName, (cur) => cur.filter((row) => row.id !== id));
  }

  function retryUpload(id: string) {
    const agentName = props.agent.name;
    const item = (stagedByAgent()[agentName] || []).find((row) => row.id === id);
    if (!item || item.status !== "error" || !item.retryable) return;
    const file = uploadFiles.get(id);
    if (file) {
      updateStaged(agentName, (cur) => cur.map((row) => row.id === id ? { ...row, status: "uploading", progress: 0 } : row));
      void uploadOne(agentName, id, file);
    }
  }

  async function downloadFile(item: AttachmentRef) {
    const result = await props.onDownloadAttachment(item);
    if (result === "missing") setUnavailableFiles((old) => new Set(old).add(item.attachment_id));
  }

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
    const agentName = props.agent.name;
    const text = (draftsByAgent()[agentName] || "").trim();
    const files = stagedByAgent()[agentName] || [];
    if ((!text && files.length === 0) || !canSend() || props.sending || sendingFilesByAgent()[agentName]
      || files.some((item) => item.status !== "ready" || !item.attachmentId)) return;
    setDraftFor(agentName, "");
    setAttachOpen(false);
    if (files.length === 0) props.onSend(text, agentName);
    else void (async () => {
      setSendingFilesFor(agentName, true);
      let uncertain = false;
      for (const item of files) {
        const status = await props.onSendAttachment(agentName, { attachment_id: item.attachmentId!, filename: item.filename,
          mime_type: item.mimeType, size_bytes: item.sizeBytes, direction: "in" });
        if (status === "accepted") {
          if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
          uploadFiles.delete(item.id);
          updateStaged(agentName, (cur) => cur.filter((row) => row.id !== item.id));
        } else {
          updateStaged(agentName, (cur) => cur.map((row) => row.id === item.id
            ? { ...row, status: "error", retryable: false, submitted: status === "uncertain",
                error: status === "uncertain" ? "Admission outcome unknown — check Conversations before repeating." : "Office refused this file." }
            : row));
          if (status === "uncertain") { uncertain = true; break; }
        }
      }
      if (!uncertain && text) props.onSend(text, agentName);
      else if (uncertain && text) setDraftFor(agentName, text);
      setSendingFilesFor(agentName, false);
    })();
    queueMicrotask(scrollToBottom);
  }

  return (
    <div class="off-stage-col office-attachment-stage"
      onDragOver={(event) => {
        if (event.dataTransfer?.types.includes("Files")) { event.preventDefault(); if (canAttach()) setDropOverlay(true); }
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDropOverlay(false);
      }}
      onDrop={(event) => {
        event.preventDefault(); setDropOverlay(false);
        if (!canAttach()) return;
        const files = Array.from(event.dataTransfer?.files || []);
        if (files.length) chooseFiles(files);
      }}>
      <Show when={dropOverlay()}>
        <div class="attachment-dropzone office-drop-overlay" role="status">
          <div class="attachment-drop-card"><strong>Drop files to attach to this prompt</strong>
            <span>Up to 4 files per message · Max {maxFileMiB()} MiB each</span><span>Drag &amp; drop · Paste</span>
          </div>
        </div>
      </Show>
      <UnifiedHeader
        left={
          <>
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
            <Show when={!props.isMobile && props.sidebarCollapsed}>
              <button
                type="button"
                class="icon-btn toolbar-sidebar-btn is-desktop-visible"
                aria-label="Expand sidebar"
                title="Expand sidebar"
                onClick={() => props.onToggleSidebar()}
              >
                <PanelLeft size={15} />
              </button>
            </Show>
            <Show when={!props.isMobile}>
              <ConnectionSwitcher
                connections={props.connections}
                activeId={props.activeConnectionId}
                activeLabel={props.officeName}
                activeKind="h-mesh"
                onSelect={props.onSelectConnection}
              />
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
                  <Pill surface="gel" dot={true} size="sm">
                    Working
                    {props.activeTools.length > 0
                      ? ` · ${formatStepCount(props.activeTools.length)}`
                      : ""}
                  </Pill>
                </Show>
                <Show when={props.agent.paused}>
                  <Pill surface="matte" tone="warn" size="xs">
                    Paused
                  </Pill>
                </Show>
                <Show when={props.agent.switching}>
                  {(sw) => <Pill surface="gel" dot={true} size="sm" class="off-switch-header-pill">
                    {props.isMobile
                      ? `${sw().from_port}→${sw().to_port} ${switchElapsed(sw().since, switchTick())}s`
                      : `Switching ${sw().from_port} → ${sw().to_port} · ${switchElapsed(sw().since, switchTick())}s`}
                  </Pill>}
                </Show>
                <Show when={props.agent.delivery_unverified}>
                  <Pill surface="matte" tone="warn" size="xs">
                    Delivery unverified
                  </Pill>
                </Show>
              </div>
              <Show when={!props.isMobile}>
                <div class="off-tb-subtitle">
                  Direct chat · {props.agent.port_type} ·{" "}
                  {presenceTitle(props.agent.presence.state)}
                </div>
              </Show>
            </div>
          </>
        }
        right={
          <>
            <Show when={canStop()}>
              <button
                type="button"
                class="hui-tb-stop-btn"
                disabled={Boolean(props.activeTurn?.stopping)}
                onClick={() => {
                  if (props.activeTurn) props.onStop(props.activeTurn.turn_id);
                }}
              >
                <Square size={10} />
                <span>{props.activeTurn?.stopping ? "Stopping…" : "Stop"}</span>
              </button>
            </Show>

            <div class="hui-popover-anchor">
              <div class="hui-tb-pill-group">
                <button
                  type="button"
                  class={`hui-tb-pill-btn ${colleagueMenuOpen() ? "is-active" : ""}`}
                  aria-haspopup="menu"
                  aria-expanded={colleagueMenuOpen()}
                  aria-label="Colleague actions"
                  onClick={() => setColleagueMenuOpen((v) => !v)}
                >
                  <MoreHorizontal size={14} />
                  <Show when={!props.isMobile}>
                    <span>Colleague</span>
                    <ChevronDown size={12} />
                  </Show>
                </button>

                <button
                  type="button"
                  class="hui-tb-pill-btn is-icon"
                  aria-label={`Color theme: ${themeModeLabel(props.theme)}. Click to cycle`}
                  title={`Theme: ${themeModeLabel(props.theme)}`}
                  onClick={() => props.onCycleTheme()}
                >
                  <ThemeCycleIcon mode={props.theme} size={14} />
                </button>

                <Show when={!props.isMobile}>
                  <button
                    type="button"
                    class={`hui-tb-pill-btn is-icon ${props.inspectorOpen ? "is-active" : ""}`}
                    title="Toggle Agent Inspector"
                    aria-label="Toggle Agent Inspector"
                    aria-pressed={props.inspectorOpen}
                    onClick={() => props.onToggleInspector()}
                  >
                    <PanelRight size={14} />
                  </button>
                </Show>
              </div>

              <Show when={colleagueMenuOpen()}>
                <div
                  class="cq-scrim"
                  onClick={() => setColleagueMenuOpen(false)}
                />
                <div
                  class="hui-colleague-popover"
                  role="menu"
                  aria-label={`Actions for ${props.agent.name}`}
                >
                  <Show when={canPause()}>
                    <button
                      type="button"
                      role="menuitem"
                      class="hui-menu-item is-primary"
                      onClick={() => {
                        setColleagueMenuOpen(false);
                        props.onRequestPauseResume("pause");
                      }}
                    >
                      <span>Pause colleague…</span>
                      <Pause size={13} />
                    </button>
                  </Show>
                  <Show when={canResume()}>
                    <button
                      type="button"
                      role="menuitem"
                      class="hui-menu-item is-primary"
                      onClick={() => {
                        setColleagueMenuOpen(false);
                        props.onRequestPauseResume("resume");
                      }}
                    >
                      <span>Resume colleague…</span>
                      <Play size={13} />
                    </button>
                  </Show>
                  <Show when={props.agent.actions.includes("switch_port") && !props.agent.switching}>
                    <button
                      type="button"
                      role="menuitem"
                      class="hui-menu-item is-primary"
                      onClick={() => {
                        setColleagueMenuOpen(false);
                        props.onRequestPortSwap?.(props.agent.port_type === "tmux" ? "headless" : "tmux");
                      }}
                    >
                      <span>Switch to {props.agent.port_type === "tmux" ? "headless" : "tmux"}…</span>
                      <RefreshCw size={13} />
                    </button>
                  </Show>
                  <button
                    type="button"
                    role="menuitem"
                    class="hui-menu-item"
                    onClick={() => {
                      setColleagueMenuOpen(false);
                      props.onOpenBoard();
                    }}
                  >
                    <span>Open {props.agent.name}’s Ticket Board</span>
                    <ArrowRight size={13} />
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    class="hui-menu-item"
                    onClick={() => {
                      setColleagueMenuOpen(false);
                      props.onReloadHistory();
                    }}
                  >
                    <span>Reload private history</span>
                    <RefreshCw size={12} />
                  </button>
                  <Show when={props.hasAdmin}>
                    <div class="hui-menu-divider" />
                    <button
                      type="button"
                      role="menuitem"
                      class="hui-menu-item"
                      onClick={() => {
                        setColleagueMenuOpen(false);
                        props.onOpenAdmin();
                      }}
                    >
                      <span>Manage colleague in Admin…</span>
                      <Shield size={13} />
                    </button>
                  </Show>
                </div>
              </Show>
            </div>
          </>
        }
      />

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

              <Show when={props.swapFailure}>
                {(failure) => <div class="off-callout-warn off-port-swap-failure" role="status">
                  <div><strong>Port switch stopped · {failure().reason}</strong><br />{props.agent.name} remains on {failure().from}.</div>
                  <button type="button" class="off-btn" onClick={() => props.onRetryPortSwap?.()}>
                    Retry {failure().from} → {failure().to}
                  </button>
                </div>}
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

                            <AttachmentRows items={msg.attachments} direction="out"
                              unavailableIds={unavailableFiles()} onDownload={(item) => void downloadFile(item)} />
                            <Show when={msg.attachment_error}>
                              <div class="turn-callout attachment-error-callout"><span aria-hidden="true">⚠</span>
                                <strong>attachment_error:</strong><span>{msg.attachment_error}</span></div>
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
                        <div class="off-msg-user-content">
                          <AttachmentRows items={msg.attachments} direction="in"
                            unavailableIds={unavailableFiles()} onDownload={(item) => void downloadFile(item)} />
                          <Show when={msg.text}><div class="off-msg-user-bubble">{msg.text}</div></Show>
                        </div>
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

          <Show when={props.agent.switching}>
            {(sw) => <div class="off-port-transition-inline" role="status">
              <span class="off-port-transition-label">Port transition</span>
              <strong>Switching {sw().from_port} → {sw().to_port}</strong>
              <span>{switchElapsed(sw().since, switchTick())}s · sending locked</span>
            </div>}
          </Show>
          <IntegratedComposer
            shellId="office-composer-shell"
            formId="office-composer-form"
            inputId="office-prompt-input"
            value={draft()}
            onInput={(v) => setDraftFor(props.agent.name, v)}
            onSubmit={submit}
            placeholder={
              props.agent.paused
                ? `${props.agent.name} is paused — resume before messaging`
                : props.agent.switching
                  ? `Switching ${props.agent.switching.from_port} → ${props.agent.switching.to_port} (${switchElapsed(props.agent.switching.since, switchTick())}s) — sending locked`
                  : canSend()
                    ? `Message ${props.agent.name}…`
                    : "Sending is unavailable with this token"
            }
            ariaLabel={`Message ${props.agent.name}`}
            disabled={!canSend() || props.sending}
            working={Boolean(isWorking() && props.activeTurn)}
            stopping={Boolean(props.activeTurn?.stopping)}
            canSend={canSend() && !props.sending && !sendingFiles()
              && staged().every((item) => item.status === "ready" && Boolean(item.attachmentId))}
            hasAttachments={staged().length > 0}
            sendDisabledReason={staged().some((item) => item.status !== "ready")
              ? "Upload or remove each staged file before sending."
              : sendingFiles() ? "Files are being sent in order." : undefined}
            stagedTray={<ComposerStagedTray staged={staged()} maxPerRun={4}
              onRemove={(id) => void removeStaged(id)} onRetry={retryUpload} />}
            onPasteFiles={canAttach() ? chooseFiles : undefined}
            canStop={canStop()}
            onStop={() => {
              if (props.activeTurn) props.onStop(props.activeTurn.turn_id);
            }}
            hasProgressStrip={Boolean(props.agent.switching || (isWorking() && props.activeTurn))}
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
                    {props.agent.switching
                      ? `Switching ${props.agent.switching.from_port} → ${props.agent.switching.to_port}`
                      : props.activeTurn?.stopping
                        ? `${props.agent.name} is stopping…`
                        : props.activeTools.length > 0
                          ? props.activeTools[props.activeTools.length - 1].tool
                          : `${props.agent.name} is working…`}
                  </span>
                  <span class="cps-count">
                    {props.agent.switching ? "locked" : formatStepCount(props.activeTools.length)}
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
                  disabled={!canAttach() || Boolean(props.agent.switching) || props.sending || sendingFiles()}
                  maxBytes={maxBytes()}
                  maxPerRun={4}
                  staged={staged()}
                  onPick={chooseFiles}
                  onRemove={(id) => void removeStaged(id)}
                  onRetry={retryUpload}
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

        <InspectorPanel
          open={!props.isMobile && props.inspectorOpen}
          class="off-inspector-col"
          ariaLabel="Colleague inspector"
          tabs={[
            { id: "agent", label: "Agent" },
            { id: "history", label: "History" },
            { id: "tickets", label: `Tickets (${ticketCount()})` },
          ]}
          activeTab={inspTab()}
          onSelectTab={(id) =>
            setInspTab(id as "agent" | "history" | "tickets")
          }
          headerRight={
            <button
              type="button"
              class="off-btn off-btn-xs"
              onClick={() => props.onReloadHistory()}
            >
              Refresh
            </button>
          }
        >
          <div class="off-insp-scroll">
            <Show when={inspTab() === "agent"}>
              <Show when={(props.agent.port_type === "headless" || props.agent.port_type === "tmux") && !props.agent.actions.includes("switch_port")}>
                <div class="off-insp-card">
                  <div class="off-insp-card-head"><span>Port &amp; Access</span><Pill surface="matte" tone="neutral" size="xs">Read-only</Pill></div>
                  <p class="off-muted-copy">Port switching is unavailable with this token.</p>
                </div>
              </Show>
              <Show when={props.agent.switching}>
                {(sw) => <div class="off-insp-card off-port-switch-card" role="status">
                  <div class="off-insp-card-head"><span>Port transition</span><Pill surface="gel" dot={true} size="xs">In progress</Pill></div>
                  <strong>Switching {sw().from_port} → {sw().to_port}</strong>
                  <p class="off-muted-copy">Send, pause and retire are locked while the transition is checked.</p>
                </div>}
              </Show>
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
                  <Pill surface="matte" tone="neutral" size="xs">
                    Read-only
                  </Pill>
                </div>
                <div class="off-kv-list">
                  <div class="off-kv-row">
                    <span class="off-kv-k">Name</span>
                    <span class="off-kv-v">{props.agent.name}</span>
                  </div>
                  <div class="off-kv-row">
                    <span class="off-kv-k">Role</span>
                    <span class="off-kv-v">
                      {props.isLead ? "Persistent lead" : "Colleague"}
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
                    <span class="off-kv-v">
                      {presenceTitle(props.agent.presence.state)}
                    </span>
                  </div>
                  <div class="off-kv-row">
                    <span class="off-kv-k">Paused</span>
                    <span class="off-kv-v">{props.agent.paused ? "Yes" : "No"}</span>
                  </div>
                  <div class="off-kv-row">
                    <span class="off-kv-k">History source</span>
                    <span class="off-kv-v">
                      {props.historySource === "context"
                        ? "Private context"
                        : props.historySource === "gateway"
                          ? "Gateway memory"
                          : "—"}
                    </span>
                  </div>
                </div>
              </div>
            </Show>

            <Show when={inspTab() === "history"}>
              <OfficeHistoryList
                agentName={props.agent.name}
                portType={props.agent.port_type}
                source={props.historySource}
                messages={props.messages}
                hasMore={props.historyHasMore}
                loading={props.historyLoading}
                stale={props.historyStale}
                onReload={props.onReloadHistory}
                onLoadOlder={props.onLoadOlderHistory}
                onExpandBlock={(b) => setExpandedBlock(b)}
                onCopied={(ok) =>
                  props.onToast?.(
                    ok ? "Copied to clipboard" : "Copy failed",
                    ok ? "ok" : "error",
                  )
                }
              />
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
        </InspectorPanel>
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
