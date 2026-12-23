/* Adapted from OpenBot (PolyForm Noncommercial 1.0.0), see NOTICE */
import { For, Match, Show, Switch, createMemo, createSignal } from "solid-js";
import {
  Activity,
  BarChart3,
  Command,
  HelpCircle,
  LogOut,
  PanelLeft,
  RefreshCw,
  Search,
  Settings,
  X,
} from "lucide-solid";
import { AgentAvatar, type AvatarMood } from "./AgentAvatar";
import { HNetworkDockGlyph, HNetworkPillLogo } from "./BrandMarks";
import { classifyStep, stepDisplayName, summarizeSteps } from "../lib/activity";
import { MAX_ACTIVITY_STEPS } from "../lib/gateway";
import type {
  ActivityStep,
  ChatSnapshot,
  MascotStyle,
  ProviderInfo,
  ThemeMode,
  TurnStatusPhase,
  UsagePayload,
} from "../lib/types";

export type InspectorTab = "settings" | "help";

interface ContextPanelProps {
  snapshot: ChatSnapshot | null;
  connectionLabel: string;
  statusLabel: string;
  statusTone: "ready" | "connecting" | "expired";
  avatarMood: AvatarMood;
  mascotStyle: MascotStyle;
  onMascotChange: (style: MascotStyle) => void;
  themeMode: ThemeMode;
  onThemeChange: (mode: ThemeMode) => void;
  busy: boolean;
  externalBusy: boolean;
  sessionExpired: boolean;
  activeTab: InspectorTab;
  onTabChange: (tab: InspectorTab) => void;
  mobileOpen: boolean;
  desktopCollapsed?: boolean;
  onCloseMobile: () => void;
  onToggleDesktopSidebar: () => void;
  onOpenPalette: () => void;
  latestActivitySteps: ActivityStep[];
  latestActivityPhase: TurnStatusPhase | null;
  latestActivitySettled: boolean;
  usage: UsagePayload | null;
  usageLoading: boolean;
  usageError: string | null;
  onRefreshUsage: () => void;
  onApplyCli: (value: string) => void;
  onApplyModel: (value: string | null) => void;
  onApplyEffort: (value: string | null) => void;
  onApplyMemory: (value: number | null) => void;
  onToggleRecall: () => void;
  onToggleActivity: () => void;
  onSignOut: () => void;
}

const TEN_SLOTS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9];
const LIST_FILTER_THRESHOLD = 6;

function formatCounterLabel(key: string): string {
  switch (key) {
    case "input_tokens":
      return "Input";
    case "output_tokens":
      return "Output";
    case "cache_read_input_tokens":
      return "Cache read";
    case "cache_creation_input_tokens":
      return "Cache write";
    case "reasoning_tokens":
      return "Reasoning";
    case "total_tokens":
      return "Total";
    case "total_cost_usd":
    case "cost_usd":
      return "Cost USD";
    default:
      return key.replace(/_/g, " ");
  }
}

function PillChamber(props: {
  filled: number;
  tone: "ok" | "sky";
  label: string;
}) {
  const clamped = () => Math.max(0, Math.min(10, Math.round(props.filled)));
  return (
    <div class="pill-chamber" role="img" aria-label={props.label}>
      <For each={TEN_SLOTS}>
        {(slot) => (
          <span
            class={`pc-pill ${slot < clamped() ? `fill-${props.tone}` : ""}`}
          />
        )}
      </For>
    </div>
  );
}

export function ContextPanel(props: ContextPanelProps) {
  const [customModel, setCustomModel] = createSignal("");
  const [cliFilter, setCliFilter] = createSignal("");
  const [modelFilter, setModelFilter] = createSignal("");
  const [effortFilter, setEffortFilter] = createSignal("");

  const actions = createMemo(
    () => new Set(props.snapshot?.effective_actions || []),
  );
  const activeProvider = createMemo<ProviderInfo | null>(() => {
    const snap = props.snapshot;
    if (!snap) return null;
    return (
      snap.providers.find((p) => p.name === snap.selected_provider) || null
    );
  });
  const usableProviders = createMemo(() =>
    (props.snapshot?.providers || []).filter((p) => p.installed && p.available),
  );
  const unavailableProviders = createMemo(() =>
    (props.snapshot?.providers || []).filter(
      (p) => !(p.installed && p.available),
    ),
  );

  const modelChoices = createMemo(() => {
    const prov = activeProvider();
    if (!prov) return [];
    const base = Array.isArray(prov.model_allowed)
      ? prov.model_allowed
      : prov.model_preferences || [];
    const cur = props.snapshot?.tuning?.model || null;
    if (cur && !base.includes(cur)) {
      return [...base, cur];
    }
    return base;
  });

  const memoryPresets = createMemo(() => {
    const limits = props.snapshot?.history_limits || {};
    const turnsMax = typeof limits.turns_max === "number" ? limits.turns_max : 0;
    if (turnsMax <= 0) return [];
    const defTurns =
      typeof limits.turns_default === "number" ? limits.turns_default : null;
    const list: { label: string; val: string }[] = [
      {
        label:
          defTurns !== null
            ? `Service default (${defTurns}t)`
            : "Service default",
        val: "__default__",
      },
      { label: "Off (0 — still saves)", val: "0" },
    ];
    for (const n of [1, 3, 5, 10, 20, 40, 64]) {
      if (n <= turnsMax) {
        list.push({
          label: `${n} ${n === 1 ? "turn" : "turns"}`,
          val: String(n),
        });
      }
    }
    if (!list.some((p) => p.val === String(turnsMax))) {
      list.push({ label: `${turnsMax} turns (max)`, val: String(turnsMax) });
    }
    const cur = props.snapshot?.tuning?.history_turns;
    if (
      typeof cur === "number" &&
      cur > 0 &&
      !list.some((p) => p.val === String(cur))
    ) {
      list.push({
        label: `${cur} ${cur === 1 ? "turn" : "turns"}`,
        val: String(cur),
      });
    }
    return list;
  });

  const currentMemoryValue = () => {
    const cur = props.snapshot?.tuning?.history_turns;
    return cur === null || cur === undefined ? "__default__" : String(cur);
  };

  const recallOn = () => props.snapshot?.tuning?.history_turns !== 0;

  const totalProviderSums = createMemo(() => {
    const totals = props.usage?.session_totals_by_provider || {};
    const entries = Object.keys(totals)
      .sort()
      .map((provider) => {
        const counters = totals[provider] || {};
        const pairs = Object.keys(counters)
          .sort()
          .map((k) => ({ key: k, val: counters[k] }));
        const sum = pairs.reduce((acc, p) => acc + (Number(p.val) || 0), 0);
        return { provider, pairs, sum };
      });
    const maxSum = Math.max(1, ...entries.map((e) => e.sum));
    return { entries, maxSum };
  });

  const liveActivityWindow = createMemo(() => {
    const steps = props.latestActivitySteps || [];
    const settledTurn = props.latestActivitySettled;
    const summary = summarizeSteps(steps, settledTurn);
    const startIdx = Math.max(0, steps.length - MAX_ACTIVITY_STEPS);
    const items = steps.slice(startIdx).map((s, i) => ({
      num: startIdx + i + 1,
      label: stepDisplayName(s),
      bucket: classifyStep(s, settledTurn),
    }));
    const running = items.filter((x) => x.bucket === "running");
    const failed = items.filter((x) => x.bucket === "failed").slice().reverse();
    const settled = items
      .filter((x) => x.bucket === "settled")
      .slice()
      .reverse();
    return {
      total: summary.total,
      runningCount: summary.running,
      settledCount: summary.settled,
      failedCount: summary.failed,
      earlier: startIdx,
      items,
      running,
      failed,
      settled,
    };
  });

  function submitCustomModel(ev: Event) {
    ev.preventDefault();
    const raw = customModel().trim();
    props.onApplyModel(raw || null);
  }

  return (
    <aside
      id="context-panel"
      class={`context-panel mac-left-sidebar ${props.mobileOpen ? "is-mobile-open" : ""}`}
      aria-hidden={props.desktopCollapsed && !props.mobileOpen ? "true" : undefined}
      aria-label="Agent identity, activity bottle, usage and session settings"
    >
      <div class="ios-sheet-grabber" aria-hidden="true" />
      {/* Native macOS Sidebar Top Chrome (mirrors macos-main.png) */}
      <div class="sidebar-top-chrome">
        <div class="sidebar-brand-mini">
          <HNetworkDockGlyph />
          <span class="sidebar-app-name">h-ui</span>
        </div>
        <div class="sidebar-top-actions">
          <button
            type="button"
            class="icon-btn icon-btn-xs desktop-sidebar-toggle"
            aria-label="Collapse sidebar"
            title="Collapse sidebar"
            onClick={() => props.onToggleDesktopSidebar()}
          >
            <PanelLeft size={15} />
          </button>
          <button
            type="button"
            class="icon-btn icon-btn-xs mobile-close-btn"
            aria-label="Close session panel"
            onClick={() => props.onCloseMobile()}
          >
            <X size={15} />
          </button>
        </div>
      </div>

      <div class="panel-scroll">
        {/* Hero Identity Card */}
        <section class="panel-card hero-card">
          <div class="hero-row">
            <AgentAvatar
              style={props.mascotStyle}
              size="lg"
              mood={props.avatarMood}
              provider={props.snapshot?.selected_provider}
            />
            <div class="hero-copy">
              <div class="hero-name-row">
                <h2 class="hero-name">{props.connectionLabel}</h2>
                <button
                  type="button"
                  class="icon-btn mobile-close-btn"
                  aria-label="Close context panel"
                  onClick={() => props.onCloseMobile()}
                >
                  <X size={16} />
                </button>
              </div>
              <p class="hero-sub">
                Single session ·{" "}
                <code>{props.snapshot?.startup_session || "connecting…"}</code>
              </p>
              <div class="hero-chips">
                <span class={`chip-status chip-${props.statusTone}`}>
                  <span class="chip-dot" aria-hidden="true" />
                  {props.statusLabel}
                </span>
                <Show when={props.busy}>
                  <span class="chip-accent">Active turn</span>
                </Show>
                <Show when={props.externalBusy}>
                  <span class="chip-warn">External busy</span>
                </Show>
              </div>
            </div>
          </div>
        </section>

        {/* Live 12-Step Activity Bottle (pill mode) / Activity Ledger (round mode) */}
        <Show when={props.snapshot?.activity_enabled}>
          <section class="panel-card" id="activity-inspector-panel">
            <div class="card-head-row">
              <h3 class="card-heading">
                {props.mascotStyle === "pill"
                  ? "Activity Bottle"
                  : "Live Activity"}
              </h3>
              <span class="mono-num">
                {liveActivityWindow().total}/12
                {liveActivityWindow().earlier > 0
                  ? ` · +${liveActivityWindow().earlier}`
                  : ""}
              </span>
            </div>

            {/* Explicit running / settled / failed tally */}
            <Show when={liveActivityWindow().total > 0}>
              <div
                class="bottle-tally-row"
                aria-label={`${liveActivityWindow().runningCount} running, ${liveActivityWindow().settledCount} settled, ${liveActivityWindow().failedCount} failed`}
              >
                <span
                  class={`bt-chip bt-run ${liveActivityWindow().runningCount > 0 ? "is-nonzero" : ""}`}
                >
                  <span class="bt-dot" aria-hidden="true" />
                  {liveActivityWindow().runningCount}{" "}
                  {props.mascotStyle === "pill" ? "falling" : "running"}
                </span>
                <span
                  class={`bt-chip bt-ok ${liveActivityWindow().settledCount > 0 ? "is-nonzero" : ""}`}
                >
                  <span class="bt-dot" aria-hidden="true" />
                  {liveActivityWindow().settledCount} settled
                </span>
                <span
                  class={`bt-chip bt-err ${liveActivityWindow().failedCount > 0 ? "is-nonzero" : ""}`}
                >
                  <span class="bt-dot" aria-hidden="true" />
                  {liveActivityWindow().failedCount} failed
                </span>
              </div>
            </Show>

            <Show
              when={props.mascotStyle === "pill"}
              fallback={
                <Show
                  when={liveActivityWindow().items.length > 0}
                  fallback={
                    <p class="muted-note">
                      Steps stream here (12-step rolling window) while the agent
                      works.
                    </p>
                  }
                >
                  <ol class="ledger-list">
                    <For each={liveActivityWindow().items}>
                      {(item) => {
                        const isDone = () => item.bucket === "settled";
                        const isFail = () => item.bucket === "failed";
                        return (
                          <li
                            class={`led-row ${isDone() ? "" : isFail() ? "is-err" : "is-live"}`}
                          >
                            <span class="led-i">
                              {String(item.num).padStart(2, "0")}
                            </span>
                            <span
                              class={
                                isDone()
                                  ? "led-ok"
                                  : isFail()
                                    ? "led-err"
                                    : "led-live"
                              }
                            >
                              {isDone() ? "✓" : isFail() ? "✕" : "●"}
                            </span>
                            <span class="led-n">{item.label}</span>
                            <span
                              class={`led-s ${isDone() ? "" : isFail() ? "err-s" : "live-s"}`}
                            >
                              {isDone()
                                ? "done"
                                : isFail()
                                  ? "failed"
                                  : "running"}
                            </span>
                          </li>
                        );
                      }}
                    </For>
                  </ol>
                </Show>
              }
            >
              <div class="bottle-panel">
                <div class="bottle-neck" aria-hidden="true" />
                <div class="bottle-body">
                  <Show
                    when={
                      liveActivityWindow().items.length > 0 ||
                      props.latestActivityPhase === "uncertain"
                    }
                    fallback={
                      <div class="bottle-empty">Ready · 12-step bottle</div>
                    }
                  >
                    <Show when={liveActivityWindow().running.length > 0}>
                      <div class="falling-zone">
                        <div class="fall-trails" aria-hidden="true">
                          <span />
                          <span />
                          <span />
                        </div>
                        <For each={liveActivityWindow().running}>
                          {(item) => (
                            <div class="bottle-pill is-falling">
                              <span class="bp-left">
                                <span class="bp-idx">
                                  {String(item.num).padStart(2, "0")}
                                </span>
                                <span class="bp-dot">●</span>
                                <span class="bp-name">{item.label}</span>
                              </span>
                              <span class="bp-tag live">falling</span>
                            </div>
                          )}
                        </For>
                      </div>
                    </Show>

                    <Show
                      when={
                        liveActivityWindow().running.length === 0 &&
                        props.latestActivityPhase === "uncertain"
                      }
                    >
                      <div class="falling-zone">
                        <div class="fall-trails is-warn" aria-hidden="true">
                          <span />
                          <span />
                          <span />
                        </div>
                        <div class="bottle-pill is-uncertain-capsule">
                          <span class="bp-left">
                            <span class="bp-idx">??</span>
                            <span class="bp-warn">?</span>
                            <span class="bp-name">Awaiting status</span>
                          </span>
                          <span class="bp-tag warn">check</span>
                        </div>
                      </div>
                    </Show>

                    {/* Distinct red failed capsules */}
                    <For each={liveActivityWindow().failed}>
                      {(item) => (
                        <div class="bottle-pill is-failed-capsule">
                          <span class="bp-left">
                            <span class="bp-idx">
                              {String(item.num).padStart(2, "0")}
                            </span>
                            <span class="bp-err">✕</span>
                            <span class="bp-name">{item.label}</span>
                          </span>
                          <span class="bp-tag err">failed</span>
                        </div>
                      )}
                    </For>

                    {/* Settled ticked capsules */}
                    <For each={liveActivityWindow().settled}>
                      {(item) => (
                        <div class="bottle-pill is-settled">
                          <span class="bp-left">
                            <span class="bp-idx">
                              {String(item.num).padStart(2, "0")}
                            </span>
                            <span class="bp-tick">✓</span>
                            <span class="bp-name">{item.label}</span>
                          </span>
                          <span class="bp-tag">settled</span>
                        </div>
                      )}
                    </For>
                  </Show>
                </div>
              </div>
            </Show>
          </section>
        </Show>

        {/* Usage Bottle Fill / Meters Card */}
        <Show when={actions().has("usage")}>
          <section class="panel-card" id="usage-panel">
            <div class="card-head-row">
              <h3 class="card-heading">
                <BarChart3 size={13} />
                <span>
                  {props.mascotStyle === "pill"
                    ? "Usage Bottle Fill"
                    : "Usage Meters"}
                </span>
              </h3>
              <button
                type="button"
                class="icon-btn icon-btn-xs"
                aria-label="Refresh usage"
                disabled={props.sessionExpired || props.usageLoading}
                onClick={() => props.onRefreshUsage()}
              >
                <RefreshCw
                  size={13}
                  class={props.usageLoading ? "step-icon-spin" : undefined}
                />
              </button>
            </div>

            <Show
              when={!props.usageLoading}
              fallback={
                <div class="skeleton-stack" aria-hidden="true">
                  <div class="skeleton-line" />
                  <div class="skeleton-line short" />
                </div>
              }
            >
              <Show
                when={!props.usageError}
                fallback={<p class="muted-note">{props.usageError}</p>}
              >
                <Show
                  when={
                    props.usage?.last_run ||
                    totalProviderSums().entries.length > 0
                  }
                  fallback={
                    <p class="muted-note">
                      No usage recorded since this client started.
                    </p>
                  }
                >
                  <Show when={props.usage?.last_run}>
                    {(last) => {
                      const counterEntries = () =>
                        Object.keys(last().counters || {})
                          .sort()
                          .map((k) => ({ k, v: last().counters![k] }));
                      const turnsMax = () =>
                        props.snapshot?.history_limits?.turns_max || 10;
                      const recallRatio = () =>
                        turnsMax() > 0
                          ? ((last().history_turns_included || 0) / turnsMax()) *
                            10
                          : 0;

                      return (
                        <div class="usage-section">
                          <div class="usage-last-head">
                            <span class="usage-prov-name">
                              Last run · {last().provider}
                            </span>
                            <Show when={last().usage_is_incomplete}>
                              <span class="chip-warn">(partial)</span>
                            </Show>
                          </div>
                          <div class="stat-grid">
                            <Show when={last().model}>
                              <div class="stat-tile">
                                <span class="stat-k">Model</span>
                                <span class="stat-v">{last().model}</span>
                              </div>
                            </Show>
                            <Show when={typeof last().duration_ms === "number"}>
                              <div class="stat-tile">
                                <span class="stat-k">Duration</span>
                                <span class="stat-v">
                                  {last().duration_ms} ms
                                </span>
                              </div>
                            </Show>
                            <For each={counterEntries()}>
                              {(c) => (
                                <div class="stat-tile" title={c.k}>
                                  <span class="stat-k">
                                    {formatCounterLabel(c.k)}
                                  </span>
                                  <span class="stat-v">
                                    {c.v.toLocaleString()}
                                  </span>
                                </div>
                              )}
                            </For>
                          </div>
                          <Show
                            when={
                              typeof last().history_turns_included ===
                                "number" && turnsMax() > 0
                            }
                          >
                            <div class="meter-row">
                              <div class="meter-label-row">
                                <span>Recall depth</span>
                                <span class="mono-num">
                                  {last().history_turns_included} / {turnsMax()}
                                  {props.mascotStyle === "pill" ? " pills" : "t"}
                                </span>
                              </div>
                              <Show
                                when={props.mascotStyle === "pill"}
                                fallback={
                                  <progress
                                    class="meter-progress"
                                    value={last().history_turns_included || 0}
                                    max={turnsMax()}
                                  />
                                }
                              >
                                <PillChamber
                                  filled={recallRatio()}
                                  tone="ok"
                                  label={`Recall depth ${last().history_turns_included} of ${turnsMax()}`}
                                />
                              </Show>
                            </div>
                          </Show>
                        </div>
                      );
                    }}
                  </Show>

                  <Show when={totalProviderSums().entries.length > 0}>
                    <div class="usage-totals">
                      <div class="card-sub">Session totals (since web start)</div>
                      <For each={totalProviderSums().entries}>
                        {(entry) => {
                          const fillSlots = () =>
                            Math.max(
                              1,
                              Math.round(
                                (entry.sum / totalProviderSums().maxSum) * 10,
                              ),
                            );
                          return (
                            <div class="meter-row">
                              <div class="meter-label-row">
                                <span class="usage-prov-name">
                                  {entry.provider}
                                </span>
                                <span class="mono-num">
                                  {entry.sum.toLocaleString()}
                                </span>
                              </div>
                              <Show when={entry.pairs.length > 0}>
                                <div class="usage-kv-chips">
                                  <For each={entry.pairs}>
                                    {(p) => (
                                      <span class="usage-kv-chip" title={p.key}>
                                        <span class="ukv-k">
                                          {formatCounterLabel(p.key)}
                                        </span>
                                        <span class="ukv-v">
                                          {Number(p.val).toLocaleString()}
                                        </span>
                                      </span>
                                    )}
                                  </For>
                                </div>
                              </Show>
                              <Show
                                when={props.mascotStyle === "pill"}
                                fallback={
                                  <progress
                                    class="meter-progress meter-accent"
                                    value={entry.sum}
                                    max={totalProviderSums().maxSum}
                                  />
                                }
                              >
                                <PillChamber
                                  filled={fillSlots()}
                                  tone="sky"
                                  label={`${entry.provider} totals ${entry.sum}`}
                                />
                              </Show>
                            </div>
                          );
                        }}
                      </For>
                    </div>
                  </Show>
                </Show>
              </Show>
            </Show>
          </section>
        </Show>

        {/* Session Controls Card */}
        <section class="panel-card" id="controls-bar">
          <div class="card-head-row">
            <h3 class="card-heading">Session Controls</h3>
            <span class="card-sub">
              {props.busy ? "Locked" : "Next prompt"}
            </span>
          </div>
          <p class="ctrl-next-hint">
            {props.busy
              ? "Controls unlock when the active turn finishes · applies on next prompt."
              : "CLI, Model, Effort, and Memory changes apply on your next prompt."}
          </p>

          <Show
            when={props.snapshot}
            fallback={
              <div class="skeleton-stack" aria-hidden="true">
                <div class="skeleton-line" />
                <div class="skeleton-line" />
                <div class="skeleton-line short" />
              </div>
            }
          >
            {(snap) => {
              const prov = () => activeProvider();
              const fixedModel = () => prov()?.model_fixed || null;
              const canEditModel = () =>
                actions().has("model") && Boolean(prov()) && !fixedModel();
              const efforts = () => prov()?.efforts || [];
              const turnsMax = () => snap().history_limits?.turns_max || 0;

              const filteredProviders = () => {
                const all = usableProviders();
                const q = cliFilter().trim().toLowerCase();
                if (!q || all.length < LIST_FILTER_THRESHOLD) return all;
                const cur = snap().selected_provider;
                return all.filter(
                  (p) => p.name.toLowerCase().includes(q) || p.name === cur,
                );
              };

              const filteredModels = () => {
                const all = modelChoices();
                const q = modelFilter().trim().toLowerCase();
                if (!q || all.length < LIST_FILTER_THRESHOLD) return all;
                const cur = snap().tuning?.model || null;
                return all.filter(
                  (m) => m.toLowerCase().includes(q) || m === cur,
                );
              };

              const filteredEfforts = () => {
                const all = efforts();
                const q = effortFilter().trim().toLowerCase();
                if (!q || all.length < LIST_FILTER_THRESHOLD) return all;
                const cur = snap().tuning?.effort;
                return all.filter((eff) => {
                  const lbl = eff === "" ? "cli default" : eff.toLowerCase();
                  return lbl.includes(q) || eff === cur;
                });
              };

              return (
                <div class="controls-stack">
                  <Show when={usableProviders().length > 0}>
                    <div class="ctrl-block" id="cli-wrap">
                      <Show
                        when={usableProviders().length >= LIST_FILTER_THRESHOLD}
                      >
                        <div class="ctrl-filter-wrap">
                          <Search size={11} class="ctrl-filter-ico" />
                          <input
                            type="text"
                            class="ctrl-filter-input"
                            placeholder={`Filter CLIs (${usableProviders().length})…`}
                            aria-label="Filter CLI list"
                            value={cliFilter()}
                            onInput={(e) => setCliFilter(e.currentTarget.value)}
                          />
                          <Show when={cliFilter().length > 0}>
                            <button
                              type="button"
                              class="ctrl-filter-clear"
                              aria-label="Clear CLI filter"
                              onClick={() => setCliFilter("")}
                            >
                              <X size={11} />
                            </button>
                          </Show>
                        </div>
                      </Show>
                      <label class="ctrl-row">
                        <span class="ctrl-label">CLI</span>
                        <select
                          id="cli-select"
                          class="ctrl-select"
                          aria-label="CLI provider"
                          disabled={
                            props.sessionExpired ||
                            props.busy ||
                            !actions().has("cli")
                          }
                          value={snap().selected_provider || ""}
                          onChange={(e) =>
                            props.onApplyCli(e.currentTarget.value)
                          }
                        >
                          <For each={filteredProviders()}>
                            {(p) => (
                              <option
                                value={p.name}
                                selected={p.name === snap().selected_provider}
                              >
                                {p.name}
                              </option>
                            )}
                          </For>
                        </select>
                      </label>
                    </div>
                  </Show>

                  <Show when={fixedModel() || canEditModel()}>
                    <div class="ctrl-block" id="model-wrap">
                      <Show
                        when={
                          canEditModel() &&
                          modelChoices().length >= LIST_FILTER_THRESHOLD
                        }
                      >
                        <div class="ctrl-filter-wrap">
                          <Search size={11} class="ctrl-filter-ico" />
                          <input
                            id="model-filter-input"
                            type="text"
                            class="ctrl-filter-input"
                            placeholder={`Filter models (${modelChoices().length})…`}
                            aria-label="Filter model list"
                            value={modelFilter()}
                            onInput={(e) =>
                              setModelFilter(e.currentTarget.value)
                            }
                          />
                          <Show when={modelFilter().length > 0}>
                            <button
                              type="button"
                              class="ctrl-filter-clear"
                              aria-label="Clear model filter"
                              onClick={() => setModelFilter("")}
                            >
                              <X size={11} />
                            </button>
                          </Show>
                        </div>
                      </Show>
                      <div class="ctrl-row">
                        <span class="ctrl-label">Model</span>
                        <Show when={fixedModel()}>
                          <span id="model-fixed" class="readonly-pill">
                            {fixedModel()} (fixed)
                          </span>
                        </Show>
                        <Show when={canEditModel()}>
                          <select
                            id="model-select"
                            class="ctrl-select"
                            aria-label="Model"
                            disabled={props.sessionExpired || props.busy}
                            value={snap().tuning?.model || ""}
                            onChange={(e) =>
                              props.onApplyModel(e.currentTarget.value || null)
                            }
                          >
                            <option value="" selected={!snap().tuning?.model}>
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
                        </Show>
                      </div>

                      <Show
                        when={canEditModel() && prov()?.model_allowed === null}
                      >
                        <form
                          id="model-custom-form"
                          class="custom-model-form"
                          onSubmit={submitCustomModel}
                        >
                          <input
                            id="model-custom-input"
                            type="text"
                            class="ctrl-input"
                            maxLength={200}
                            placeholder={
                              snap().tuning?.model || "Custom model name…"
                            }
                            aria-label="Custom model name"
                            disabled={props.sessionExpired || props.busy}
                            value={customModel()}
                            onInput={(e) =>
                              setCustomModel(e.currentTarget.value)
                            }
                          />
                          <button
                            id="model-custom-apply"
                            type="submit"
                            class="btn btn-sm"
                            disabled={props.sessionExpired || props.busy}
                          >
                            Set
                          </button>
                        </form>
                      </Show>
                    </div>
                  </Show>

                  <Show when={efforts().length > 0}>
                    <div class="ctrl-block" id="effort-wrap">
                      <Show
                        when={efforts().length >= LIST_FILTER_THRESHOLD}
                      >
                        <div class="ctrl-filter-wrap">
                          <Search size={11} class="ctrl-filter-ico" />
                          <input
                            type="text"
                            class="ctrl-filter-input"
                            placeholder={`Filter effort (${efforts().length})…`}
                            aria-label="Filter effort list"
                            value={effortFilter()}
                            onInput={(e) =>
                              setEffortFilter(e.currentTarget.value)
                            }
                          />
                          <Show when={effortFilter().length > 0}>
                            <button
                              type="button"
                              class="ctrl-filter-clear"
                              aria-label="Clear effort filter"
                              onClick={() => setEffortFilter("")}
                            >
                              <X size={11} />
                            </button>
                          </Show>
                        </div>
                      </Show>
                      <div class="ctrl-row">
                        <span class="ctrl-label">Effort</span>
                        <select
                          id="effort-select"
                          class="ctrl-select"
                          aria-label="Reasoning effort"
                          disabled={
                            props.sessionExpired ||
                            props.busy ||
                            !actions().has("effort")
                          }
                          value={
                            snap().tuning?.effort === null ||
                            snap().tuning?.effort === undefined
                              ? "__service_default__"
                              : snap().tuning?.effort || ""
                          }
                          onChange={(e) => {
                            const raw = e.currentTarget.value;
                            props.onApplyEffort(
                              raw === "__service_default__" ? null : raw,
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
                      </div>
                    </div>
                  </Show>

                  <Show when={turnsMax() > 0}>
                    <div class="ctrl-block" id="memory-wrap">
                      <label class="ctrl-row">
                        <span class="ctrl-label">Memory</span>
                        <select
                          id="memory-select"
                          class="ctrl-select"
                          aria-label="Memory depth"
                          disabled={
                            props.sessionExpired ||
                            props.busy ||
                            !actions().has("memory")
                          }
                          value={currentMemoryValue()}
                          onChange={(e) => {
                            const raw = e.currentTarget.value;
                            props.onApplyMemory(
                              raw === "__default__" ? null : Number(raw),
                            );
                          }}
                        >
                          <For each={memoryPresets()}>
                            {(p) => (
                              <option
                                value={p.val}
                                selected={p.val === currentMemoryValue()}
                              >
                                {p.label}
                              </option>
                            )}
                          </For>
                        </select>
                      </label>
                    </div>
                  </Show>

                  <div class="toggle-grid">
                    <Show when={turnsMax() > 0}>
                      <button
                        id="recall-btn"
                        type="button"
                        class={`toggle-pill ${recallOn() ? "is-on" : ""}`}
                        aria-pressed={recallOn()}
                        disabled={
                          props.sessionExpired ||
                          props.busy ||
                          !actions().has("memory")
                        }
                        onClick={() => props.onToggleRecall()}
                      >
                        <span class="toggle-dot" aria-hidden="true" />
                        <span>{recallOn() ? "Recall: On" : "Recall: Off"}</span>
                      </button>
                    </Show>

                    <Show when={actions().has("activity")}>
                      <button
                        id="activity-btn"
                        type="button"
                        class={`toggle-pill ${snap().activity_enabled ? "is-on" : ""}`}
                        aria-pressed={snap().activity_enabled}
                        disabled={props.sessionExpired}
                        onClick={() => props.onToggleActivity()}
                      >
                        <Activity size={13} />
                        <span>
                          {snap().activity_enabled
                            ? props.mascotStyle === "pill"
                              ? "Bottle: On"
                              : "Activity: On"
                            : props.mascotStyle === "pill"
                              ? "Bottle: Off"
                              : "Activity: Off"}
                        </span>
                      </button>
                    </Show>
                  </div>

                  {/* Appearance: Swappable Mascot (Pill | Round) + Theme */}
                  <div class="appearance-divider" />
                  <div class="ctrl-row">
                    <span class="ctrl-label">Mascot</span>
                    <div class="seg-pills-2" role="group" aria-label="Mascot style">
                      <button
                        id="mascot-pill-btn"
                        type="button"
                        class={`seg-pill-btn ${props.mascotStyle === "pill" ? "is-active" : ""}`}
                        aria-pressed={props.mascotStyle === "pill"}
                        onClick={() => props.onMascotChange("pill")}
                      >
                        Pill
                      </button>
                      <button
                        id="mascot-round-btn"
                        type="button"
                        class={`seg-pill-btn ${props.mascotStyle === "round" ? "is-active" : ""}`}
                        aria-pressed={props.mascotStyle === "round"}
                        onClick={() => props.onMascotChange("round")}
                      >
                        Round
                      </button>
                    </div>
                  </div>
                  <div class="ctrl-row">
                    <span class="ctrl-label">Theme</span>
                    <div class="seg-pills-3" role="group" aria-label="Color theme">
                      <button
                        type="button"
                        class={`seg-pill-btn ${props.themeMode === "dark" ? "is-active" : ""}`}
                        aria-pressed={props.themeMode === "dark"}
                        onClick={() => props.onThemeChange("dark")}
                      >
                        Dark
                      </button>
                      <button
                        type="button"
                        class={`seg-pill-btn ${props.themeMode === "light" ? "is-active" : ""}`}
                        aria-pressed={props.themeMode === "light"}
                        onClick={() => props.onThemeChange("light")}
                      >
                        Light
                      </button>
                      <button
                        type="button"
                        class={`seg-pill-btn ${props.themeMode === "system" ? "is-active" : ""}`}
                        aria-pressed={props.themeMode === "system"}
                        onClick={() => props.onThemeChange("system")}
                      >
                        Auto
                      </button>
                    </div>
                  </div>
                </div>
              );
            }}
          </Show>
        </section>

        {/* Tabbed Read-Only Settings / Help (History moved to left dock slide-over) */}
        <section class="panel-card">
          <div class="inspector-tabs inspector-tabs-2" role="tablist">
            <button
              id="settings-btn"
              type="button"
              role="tab"
              class={`ins-tab ${props.activeTab === "settings" ? "is-active" : ""}`}
              aria-selected={props.activeTab === "settings"}
              onClick={() => props.onTabChange("settings")}
            >
              <Settings size={13} />
              <span>Settings</span>
            </button>
            <button
              id="help-btn"
              type="button"
              role="tab"
              class={`ins-tab ${props.activeTab === "help" ? "is-active" : ""}`}
              aria-selected={props.activeTab === "help"}
              onClick={() => props.onTabChange("help")}
            >
              <HelpCircle size={13} />
              <span>Help</span>
            </button>
          </div>

          <Switch>
            <Match when={props.activeTab === "settings"}>
              <Show
                when={props.snapshot}
                fallback={<p class="muted-note">Not connected.</p>}
              >
                {(snap) => {
                  const host = () => snap().settings || {};
                  const prov = () => activeProvider();
                  return (
                    <div class="tab-body">
                      <dl class="ro-grid">
                        <div>
                          <dt>Session</dt>
                          <dd>{snap().startup_session}</dd>
                        </div>
                        <div>
                          <dt>Profile</dt>
                          <dd>{host().startup_profile || "default"}</dd>
                        </div>
                        <div>
                          <dt>Local endpoint</dt>
                          <dd class={host().local_endpoint ? "v-ok" : undefined}>
                            {host().local_endpoint ? "Yes" : "No"}
                          </dd>
                        </div>
                        <div>
                          <dt>MCP injection</dt>
                          <dd class={host().mcp_injection ? "v-ok" : undefined}>
                            {host().mcp_injection ? "On" : "Off"}
                          </dd>
                        </div>
                        <div>
                          <dt>Skip perms</dt>
                          <dd>{host().skip_permissions ? "Yes" : "No"}</dd>
                        </div>
                        <div>
                          <dt>Capture</dt>
                          <dd>{host().capture ? "On" : "Off"}</dd>
                        </div>
                        <div>
                          <dt>Compaction</dt>
                          <dd>{host().idle_compaction ? "On" : "Off"}</dd>
                        </div>
                        <div>
                          <dt>Mgmt groups</dt>
                          <dd>
                            {(host().management_groups || []).join(", ") ||
                              "none"}
                          </dd>
                        </div>
                      </dl>

                      <Show when={unavailableProviders().length > 0}>
                        <div class="ro-subblock">
                          <div class="card-sub">Unavailable CLIs</div>
                          <ul class="ro-list">
                            <For each={unavailableProviders()}>
                              {(p) => (
                                <li>
                                  {p.name} ({p.reason || "unavailable"})
                                </li>
                              )}
                            </For>
                          </ul>
                        </div>
                      </Show>

                      <Show
                        when={
                          (prov()?.profiles?.length || 0) > 0 ||
                          (prov()?.accounts?.length || 0) > 0
                        }
                      >
                        <div class="ro-subblock">
                          <div class="card-sub">
                            Discovered profiles &amp; accounts
                          </div>
                          <ul class="ro-list">
                            <For each={prov()?.profiles || []}>
                              {(pr) => (
                                <li>
                                  Profile: {pr.name}
                                  {pr.local ? " (local)" : ""}
                                </li>
                              )}
                            </For>
                            <For each={prov()?.accounts || []}>
                              {(ac) => (
                                <li>
                                  Account: {ac.name} [{ac.state}]
                                </li>
                              )}
                            </For>
                          </ul>
                        </div>
                      </Show>

                      <p class="ro-footnote">
                        Read-only. Manage sessions, accounts, profiles, and host
                        settings on the CLI.
                      </p>
                    </div>
                  );
                }}
              </Show>
            </Match>

            <Match when={props.activeTab === "help"}>
              <div class="tab-body">
                <ul class="help-list">
                  <li>
                    <kbd>⌘/Ctrl K</kbd> Open command palette for CLI, model,
                    effort, memory, mascot, and theme.
                  </li>
                  <li>
                    <kbd>Enter</kbd> Sends on desktop; <kbd>Shift+Enter</kbd>{" "}
                    inserts a newline.
                  </li>
                  <li>
                    <kbd>Esc</kbd> Closes overlays first, or stops an active
                    run.
                  </li>
                  <li>
                    <strong>Single session:</strong> Served from startup; switch
                    sessions or host config on the CLI.
                  </li>
                  <li>
                    <strong>Uncertain outcome:</strong> Use Check status
                    before resending so a turn is never duplicated.
                  </li>
                </ul>
              </div>
            </Match>
          </Switch>
        </section>

        {/* Sign Out Action */}
        <div class="panel-footer">
          <button
            id="signout-btn"
            type="button"
            class="btn btn-ghost full-btn"
            disabled={props.sessionExpired}
            onClick={() => props.onSignOut()}
          >
            <LogOut size={14} />
            <span>Sign out</span>
          </button>
        </div>
      </div>

      {/* Native Sidebar Footer Watermark (mirrors macos-main.png bottom-left) */}
      <div class="sidebar-bottom-bar">
        <HNetworkPillLogo class="sidebar-hnet-logo" />
        <button
          type="button"
          class="sidebar-cmd-btn"
          title="Command palette (Ctrl/Cmd+K)"
          onClick={() => props.onOpenPalette()}
        >
          <Command size={12} />
          <span>Commands</span>
        </button>
      </div>
    </aside>
  );
}
