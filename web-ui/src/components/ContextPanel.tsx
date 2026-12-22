/* Adapted from OpenBot (PolyForm Noncommercial 1.0.0), see NOTICE */
import { For, Match, Show, Switch, createMemo, createSignal } from "solid-js";
import {
  Activity,
  BarChart3,
  Clock,
  HelpCircle,
  LogOut,
  RefreshCw,
  Settings,
  X,
} from "lucide-solid";
import { AgentAvatar, type AvatarMood } from "./AgentAvatar";
import { RichContent } from "./RichContent";
import type {
  ChatSnapshot,
  ExpandedBlockState,
  HistoryExchange,
  ProviderInfo,
  UsagePayload,
} from "../lib/types";

export type InspectorTab = "settings" | "history" | "help";

interface ContextPanelProps {
  snapshot: ChatSnapshot | null;
  connectionLabel: string;
  statusLabel: string;
  statusTone: "ready" | "connecting" | "expired";
  avatarMood: AvatarMood;
  busy: boolean;
  sessionExpired: boolean;
  activeTab: InspectorTab;
  onTabChange: (tab: InspectorTab) => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  usage: UsagePayload | null;
  usageLoading: boolean;
  usageError: string | null;
  onRefreshUsage: () => void;
  historyRows: HistoryExchange[];
  historyHasMore: boolean;
  historyLoading: boolean;
  historyError: string | null;
  historyCanReset: boolean;
  onLoadHistory: (append: boolean) => void;
  onApplyCli: (value: string) => void;
  onApplyModel: (value: string | null) => void;
  onApplyEffort: (value: string | null) => void;
  onApplyMemory: (value: number | null) => void;
  onToggleRecall: () => void;
  onToggleActivity: () => void;
  onSignOut: () => void;
  onExpandBlock: (b: ExpandedBlockState) => void;
  onCopied: (ok: boolean) => void;
}

export function ContextPanel(props: ContextPanelProps) {
  const [customModel, setCustomModel] = createSignal("");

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
        list.push({ label: `${n} ${n === 1 ? "turn" : "turns"}`, val: String(n) });
      }
    }
    if (!list.some((p) => p.val === String(turnsMax))) {
      list.push({ label: `${turnsMax} turns (max)`, val: String(turnsMax) });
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

  function submitCustomModel(ev: Event) {
    ev.preventDefault();
    const raw = customModel().trim();
    props.onApplyModel(raw || null);
  }

  return (
    <aside
      id="context-panel"
      class={`context-panel ${props.mobileOpen ? "is-mobile-open" : ""}`}
      aria-label="Agent identity, session controls, usage and read-only settings"
    >
      <div class="panel-scroll">
        {/* Hero Identity Card */}
        <section class="panel-card hero-card">
          <div class="hero-row">
            <AgentAvatar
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
              </div>
            </div>
          </div>
        </section>

        {/* Session Controls Card */}
        <section class="panel-card" id="controls-bar">
          <div class="card-head-row">
            <h3 class="card-heading">Session Controls</h3>
            <span class="card-sub">
              {props.busy ? "Locked during turn" : "Applied on next prompt"}
            </span>
          </div>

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

              return (
                <div class="controls-stack">
                  <Show when={usableProviders().length > 0}>
                    <label class="ctrl-row" id="cli-wrap">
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
                        onChange={(e) => props.onApplyCli(e.currentTarget.value)}
                      >
                        <For each={usableProviders()}>
                          {(p) => <option value={p.name}>{p.name}</option>}
                        </For>
                      </select>
                    </label>
                  </Show>

                  <Show when={fixedModel() || canEditModel()}>
                    <div class="ctrl-block" id="model-wrap">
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
                            <option value="">Service default</option>
                            <For each={modelChoices()}>
                              {(m) => <option value={m}>{m}</option>}
                            </For>
                          </select>
                        </Show>
                      </div>

                      <Show when={canEditModel() && prov()?.model_allowed === null}>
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
                            onInput={(e) => setCustomModel(e.currentTarget.value)}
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
                          <option value="__service_default__">
                            Service default
                          </option>
                          <For each={efforts()}>
                            {(eff) => (
                              <option value={eff}>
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
                            {(p) => <option value={p.val}>{p.label}</option>}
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
                            ? "Activity: On"
                            : "Activity: Off"}
                        </span>
                      </button>
                    </Show>
                  </div>
                </div>
              );
            }}
          </Show>
        </section>

        {/* Usage Meters Card */}
        <Show when={actions().has("usage")}>
          <section class="panel-card" id="usage-panel">
            <div class="card-head-row">
              <h3 class="card-heading">
                <BarChart3 size={13} />
                <span>Usage</span>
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
                            <Show
                              when={
                                typeof last().history_turns_included ===
                                "number"
                              }
                            >
                              <div class="stat-tile">
                                <span class="stat-k">Recall turns</span>
                                <span class="stat-v">
                                  {last().history_turns_included}
                                  {last().history_truncated ? " (trunc)" : ""}
                                </span>
                              </div>
                            </Show>
                            <For each={counterEntries()}>
                              {(c) => (
                                <div class="stat-tile">
                                  <span class="stat-k">{c.k}</span>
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
                                <span>History recall depth</span>
                                <span class="mono-num">
                                  {last().history_turns_included} / {turnsMax()}
                                </span>
                              </div>
                              <progress
                                class="meter-progress"
                                value={last().history_turns_included || 0}
                                max={turnsMax()}
                              />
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
                        {(entry) => (
                          <div class="meter-row">
                            <div class="meter-label-row">
                              <span class="usage-prov-name">
                                {entry.provider}
                              </span>
                              <span class="mono-num">
                                {entry.pairs
                                  .map((p) => `${p.key}=${p.val}`)
                                  .join(", ") || "0"}
                              </span>
                            </div>
                            <progress
                              class="meter-progress meter-accent"
                              value={entry.sum}
                              max={totalProviderSums().maxSum}
                            />
                          </div>
                        )}
                      </For>
                    </div>
                  </Show>
                </Show>
              </Show>
            </Show>
          </section>
        </Show>

        {/* Tabbed Read-Only Settings / History / Help */}
        <section class="panel-card">
          <div class="inspector-tabs" role="tablist">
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
            <Show when={actions().has("history")}>
              <button
                id="history-btn"
                type="button"
                role="tab"
                class={`ins-tab ${props.activeTab === "history" ? "is-active" : ""}`}
                aria-selected={props.activeTab === "history"}
                onClick={() => props.onTabChange("history")}
              >
                <Clock size={13} />
                <span>History</span>
              </button>
            </Show>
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
                          <dd>{host().local_endpoint ? "Yes" : "No"}</dd>
                        </div>
                        <div>
                          <dt>MCP injection</dt>
                          <dd>{host().mcp_injection ? "On" : "Off"}</dd>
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

            <Match when={props.activeTab === "history"}>
              <div class="tab-body">
                <Show when={props.historyLoading && props.historyRows.length === 0}>
                  <div class="skeleton-stack" aria-hidden="true">
                    <div class="skeleton-line" />
                    <div class="skeleton-line" />
                    <div class="skeleton-line short" />
                  </div>
                </Show>
                <Show when={props.historyError}>
                  <p class="muted-note">{props.historyError}</p>
                  <Show when={props.historyCanReset}>
                    <button
                      type="button"
                      class="btn btn-sm"
                      onClick={() => props.onLoadHistory(false)}
                    >
                      Reload from page 1
                    </button>
                  </Show>
                </Show>
                <Show
                  when={
                    !props.historyLoading &&
                    !props.historyError &&
                    props.historyRows.length === 0
                  }
                >
                  <p class="muted-note">
                    No saved exchanges yet in{" "}
                    {props.snapshot?.startup_session || "session"}.
                  </p>
                </Show>
                <div class="history-list">
                  <For each={props.historyRows}>
                    {(row) => (
                      <div class="history-card">
                        <div class="history-ts">{row.completed_at || ""}</div>
                        <div class="history-prompt">
                          You: {row.prompt || ""}
                        </div>
                        <div class="history-reply">
                          <RichContent
                            text={row.response || ""}
                            onExpand={props.onExpandBlock}
                            onCopied={props.onCopied}
                          />
                        </div>
                      </div>
                    )}
                  </For>
                </div>
                <Show when={props.historyHasMore}>
                  <button
                    type="button"
                    class="btn btn-sm full-btn"
                    disabled={props.historyLoading}
                    onClick={() => props.onLoadHistory(true)}
                  >
                    {props.historyLoading ? "Loading…" : "Load older"}
                  </button>
                </Show>
              </div>
            </Match>

            <Match when={props.activeTab === "help"}>
              <div class="tab-body">
                <ul class="help-list">
                  <li>
                    <kbd>⌘/Ctrl K</kbd> Open command palette for CLI, model,
                    effort, memory, and theme.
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
                    Single agent, single served startup session. Manage sessions
                    and host settings on the CLI.
                  </li>
                </ul>
              </div>
            </Match>
          </Switch>
        </section>

        {/* Sign Out Footer */}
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
    </aside>
  );
}
