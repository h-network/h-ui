/* Composer Integrated Bottom Toolbar (+ Attach / CLI / Effort / History / Send-Stop)
   Matte Soft-Touch Ceramic chips per docs/mockups/composer-chips/README.md */
import { For, Show, createMemo, createSignal, type JSX } from "solid-js";
import {
  Check,
  ChevronDown,
  Clock,
  Gauge,
  Plus,
  Search,
  X,
} from "lucide-solid";
import type { ChatSnapshot, ProviderInfo } from "../lib/types";

export type ComposerMenuKind = "attach" | "cli" | "effort" | null;

interface ComposerQuickRowProps {
  snapshot: ChatSnapshot | null;
  busy: boolean;
  sessionExpired: boolean;
  historyOpen: boolean;
  openMenu: ComposerMenuKind;
  onOpenMenuChange: (menu: ComposerMenuKind) => void;
  onApplyCli: (value: string) => void;
  onApplyEffort: (value: string | null) => void;
  onToggleHistory: () => void;
  trailingAction?: JSX.Element;
}

const FILTER_THRESHOLD = 6;

function formatCliName(name?: string | null): string {
  const n = (name || "").trim();
  if (!n) return "CLI";
  if (n.toLowerCase() === "agy") return "AGY";
  return n.charAt(0).toUpperCase() + n.slice(1);
}

function formatEffortLabel(eff?: string | null): string {
  if (eff === null || eff === undefined) return "Auto";
  if (eff === "") return "CLI";
  const lower = eff.toLowerCase();
  if (lower === "xhigh") return "XHigh";
  if (lower === "medium" || lower === "med") return "Med";
  return eff.charAt(0).toUpperCase() + eff.slice(1);
}

function formatEffortFull(eff: string): string {
  if (eff === "") return "CLI default";
  const lower = eff.toLowerCase();
  if (lower === "xhigh") return "XHigh";
  if (lower === "med") return "Medium";
  return eff.charAt(0).toUpperCase() + eff.slice(1);
}

function providerDotClass(name?: string | null): string {
  const n = (name || "").toLowerCase();
  if (n === "claude") return "dot-claude";
  if (n === "codex") return "dot-codex";
  if (n === "agy" || n === "gemini") return "dot-agy";
  if (n === "grok") return "dot-grok";
  return "dot-default";
}

function providerStatusText(p: ProviderInfo): string {
  if (p.installed && p.available) {
    const model = p.model_fixed || p.model_preferences?.[0] || null;
    return model ? `${model} · Available` : "Available";
  }
  if (!p.installed) return p.reason || "Not installed";
  return p.reason || "Unavailable";
}

export function ComposerQuickRow(props: ComposerQuickRowProps) {
  const [cliQuery, setCliQuery] = createSignal("");
  const [effortQuery, setEffortQuery] = createSignal("");

  const actions = createMemo(
    () => new Set(props.snapshot?.effective_actions || []),
  );

  const providers = createMemo(() => props.snapshot?.providers || []);

  const activeProvider = createMemo<ProviderInfo | null>(() => {
    const snap = props.snapshot;
    if (!snap) return null;
    return (
      snap.providers.find((p) => p.name === snap.selected_provider) || null
    );
  });

  const efforts = createMemo(() => activeProvider()?.efforts || []);

  const filteredProviders = createMemo(() => {
    const all = providers();
    const q = cliQuery().trim().toLowerCase();
    if (!q || all.length < FILTER_THRESHOLD) return all;
    return all.filter(
      (p) =>
        p.name.toLowerCase().includes(q) ||
        formatCliName(p.name).toLowerCase().includes(q),
    );
  });

  const filteredEfforts = createMemo(() => {
    const all = efforts();
    const q = effortQuery().trim().toLowerCase();
    if (!q || all.length < FILTER_THRESHOLD) return all;
    return all.filter((e) => formatEffortFull(e).toLowerCase().includes(q));
  });

  function toggleMenu(kind: Exclude<ComposerMenuKind, null>) {
    if (props.openMenu === kind) {
      props.onOpenMenuChange(null);
    } else {
      setCliQuery("");
      setEffortQuery("");
      props.onOpenMenuChange(kind);
    }
  }

  const canChangeCli = () =>
    !props.sessionExpired && !props.busy && actions().has("cli");
  const canChangeEffort = () =>
    !props.sessionExpired && !props.busy && actions().has("effort");

  return (
    <div
      id="composer-quick-row"
      class="composer-quick-row"
      role="toolbar"
      aria-label="Composer quick controls"
    >
      <Show when={props.openMenu !== null}>
        <div
          class="cq-scrim"
          onClick={() => props.onOpenMenuChange(null)}
        />
      </Show>

      {/* 1. Reserved '+' Attach Slot ('Attachments coming soon') */}
      <div class="cq-slot">
        <button
          id="composer-attach-btn"
          type="button"
          class={`cq-chip is-icon-only ${props.openMenu === "attach" ? "is-open" : "is-coming-soon"}`}
          aria-expanded={props.openMenu === "attach"}
          aria-controls="composer-attach-popover"
          aria-label="Attach file (coming soon)"
          title="Attachments coming soon"
          onClick={() => toggleMenu("attach")}
        >
          <Plus size={15} aria-hidden="true" />
        </button>

        <Show when={props.openMenu === "attach"}>
          <div
            id="composer-attach-popover"
            class="cq-popover cq-attach-popover"
            role="dialog"
            aria-label="Attachments coming soon"
          >
            <div class="cq-attach-head">
              <span class="cq-soon-badge">Coming soon</span>
              <strong>Attachments</strong>
            </div>
            <p class="cq-attach-copy">
              Attach files, screenshots, or logs right from this reserved slot
              once gateway uploads land.
            </p>
          </div>
        </Show>
      </div>

      {/* 2. CLI Switch Menu */}
      <Show when={providers().length > 0}>
        <div class="cq-slot">
          <button
            id="composer-cli-btn"
            type="button"
            class={`cq-chip ${props.openMenu === "cli" ? "is-open" : ""}`}
            aria-expanded={props.openMenu === "cli"}
            aria-controls="composer-cli-menu"
            aria-label={`CLI: ${formatCliName(props.snapshot?.selected_provider)}. Open CLI menu`}
            disabled={props.sessionExpired}
            onClick={() => toggleMenu("cli")}
          >
            <span
              class={`cq-cli-dot ${providerDotClass(props.snapshot?.selected_provider)}`}
              aria-hidden="true"
            />
            <span class="cq-label">
              {formatCliName(props.snapshot?.selected_provider)}
            </span>
            <ChevronDown size={12} class="cq-chev" aria-hidden="true" />
          </button>

          <Show when={props.openMenu === "cli"}>
            <div
              id="composer-cli-menu"
              class="cq-popover cq-menu"
              role="menu"
              aria-label="Switch CLI"
            >
              <div class="cq-menu-head">
                <span class="cq-menu-title">Switch CLI</span>
                <span class="cq-menu-hint">
                  {props.busy
                    ? "Locked while working"
                    : "Applies on next prompt"}
                </span>
              </div>

              <Show when={providers().length >= FILTER_THRESHOLD}>
                <div class="cq-menu-filter">
                  <Search size={11} class="ctrl-filter-ico" />
                  <input
                    type="text"
                    class="ctrl-filter-input"
                    placeholder={`Filter CLIs (${providers().length})…`}
                    aria-label="Filter CLI options"
                    value={cliQuery()}
                    onInput={(e) => setCliQuery(e.currentTarget.value)}
                  />
                  <Show when={cliQuery().length > 0}>
                    <button
                      type="button"
                      class="ctrl-filter-clear"
                      aria-label="Clear filter"
                      onClick={() => setCliQuery("")}
                    >
                      <X size={11} />
                    </button>
                  </Show>
                </div>
              </Show>

              <div class="cq-menu-list">
                <For each={filteredProviders()}>
                  {(prov) => {
                    const isSelected = () =>
                      props.snapshot?.selected_provider === prov.name;
                    const usable = () => prov.installed && prov.available;
                    const rowDisabled = () => !usable() || !canChangeCli();
                    return (
                      <button
                        type="button"
                        role="menuitemradio"
                        aria-checked={isSelected()}
                        class={`cq-menu-row ${!usable() ? "is-unavailable" : ""} ${isSelected() ? "is-selected" : ""}`}
                        disabled={rowDisabled()}
                        onClick={() => {
                          if (!isSelected()) {
                            props.onApplyCli(prov.name);
                          }
                          props.onOpenMenuChange(null);
                        }}
                      >
                        <span class="cq-row-check" aria-hidden="true">
                          <Show when={isSelected()}>
                            <Check size={13} />
                          </Show>
                        </span>
                        <span class="cq-row-copy">
                          <span class="cq-row-name">
                            {formatCliName(prov.name)}
                          </span>
                          <span class="cq-row-sub">
                            {providerStatusText(prov)}
                          </span>
                        </span>
                        <span
                          class={`cq-cli-dot ${providerDotClass(prov.name)}`}
                          aria-hidden="true"
                        />
                      </button>
                    );
                  }}
                </For>
              </div>
            </div>
          </Show>
        </div>
      </Show>

      {/* 3. Effort Switch Menu */}
      <Show when={efforts().length > 0}>
        <div class="cq-slot">
          <button
            id="composer-effort-btn"
            type="button"
            class={`cq-chip ${props.openMenu === "effort" ? "is-open" : ""}`}
            aria-expanded={props.openMenu === "effort"}
            aria-controls="composer-effort-menu"
            aria-label={`Effort: ${formatEffortLabel(props.snapshot?.tuning?.effort)}. Open effort menu`}
            disabled={props.sessionExpired}
            onClick={() => toggleMenu("effort")}
          >
            <Gauge size={13} aria-hidden="true" />
            <span class="cq-label">
              {formatEffortLabel(props.snapshot?.tuning?.effort)}
            </span>
            <ChevronDown size={12} class="cq-chev" aria-hidden="true" />
          </button>

          <Show when={props.openMenu === "effort"}>
            <div
              id="composer-effort-menu"
              class="cq-popover cq-menu cq-effort-menu"
              role="menu"
              aria-label="Reasoning effort"
            >
              <div class="cq-menu-head">
                <span class="cq-menu-title">Effort</span>
                <span class="cq-menu-hint">
                  {props.busy
                    ? "Locked while working"
                    : "Applies on next prompt"}
                </span>
              </div>

              <Show when={efforts().length >= FILTER_THRESHOLD}>
                <div class="cq-menu-filter">
                  <Search size={11} class="ctrl-filter-ico" />
                  <input
                    type="text"
                    class="ctrl-filter-input"
                    placeholder={`Filter effort (${efforts().length})…`}
                    aria-label="Filter effort options"
                    value={effortQuery()}
                    onInput={(e) => setEffortQuery(e.currentTarget.value)}
                  />
                  <Show when={effortQuery().length > 0}>
                    <button
                      type="button"
                      class="ctrl-filter-clear"
                      aria-label="Clear filter"
                      onClick={() => setEffortQuery("")}
                    >
                      <X size={11} />
                    </button>
                  </Show>
                </div>
              </Show>

              <div class="cq-menu-list">
                <Show
                  when={
                    !effortQuery().trim() ||
                    "auto".includes(effortQuery().trim().toLowerCase()) ||
                    "default".includes(effortQuery().trim().toLowerCase())
                  }
                >
                  <button
                    type="button"
                    role="menuitemradio"
                    aria-checked={
                      props.snapshot?.tuning?.effort === null ||
                      props.snapshot?.tuning?.effort === undefined
                    }
                    class={`cq-menu-row ${props.snapshot?.tuning?.effort === null || props.snapshot?.tuning?.effort === undefined ? "is-selected" : ""}`}
                    disabled={!canChangeEffort()}
                    onClick={() => {
                      props.onApplyEffort(null);
                      props.onOpenMenuChange(null);
                    }}
                  >
                    <span class="cq-row-check" aria-hidden="true">
                      <Show
                        when={
                          props.snapshot?.tuning?.effort === null ||
                          props.snapshot?.tuning?.effort === undefined
                        }
                      >
                        <Check size={13} />
                      </Show>
                    </span>
                    <span class="cq-row-copy">
                      <span class="cq-row-name">Auto</span>
                      <span class="cq-row-sub">Service default</span>
                    </span>
                  </button>
                </Show>

                <For each={filteredEfforts()}>
                  {(eff) => {
                    const isSelected = () =>
                      props.snapshot?.tuning?.effort === eff;
                    return (
                      <button
                        type="button"
                        role="menuitemradio"
                        aria-checked={isSelected()}
                        class={`cq-menu-row ${isSelected() ? "is-selected" : ""}`}
                        disabled={!canChangeEffort()}
                        onClick={() => {
                          props.onApplyEffort(eff);
                          props.onOpenMenuChange(null);
                        }}
                      >
                        <span class="cq-row-check" aria-hidden="true">
                          <Show when={isSelected()}>
                            <Check size={13} />
                          </Show>
                        </span>
                        <span class="cq-row-copy">
                          <span class="cq-row-name">
                            {formatEffortFull(eff)}
                          </span>
                        </span>
                      </button>
                    );
                  }}
                </For>
              </div>
            </div>
          </Show>
        </div>
      </Show>

      <div class="cq-spacer" />

      <div class="cq-trailing-group">
        {/* 4. History Icon-Only Button (always usable even while working) */}
        <Show when={actions().has("history")}>
          <div class="cq-slot">
            <button
              id="composer-history-btn"
              type="button"
              class={`cq-chip is-icon-only ${props.historyOpen ? "is-active-panel" : ""}`}
              aria-expanded={props.historyOpen}
              aria-controls="history-drawer"
              aria-label="Toggle conversation history"
              title="History (Ctrl/Cmd+H)"
              onClick={() => {
                props.onOpenMenuChange(null);
                props.onToggleHistory();
              }}
            >
              <Clock size={14} aria-hidden="true" />
            </button>
          </div>
        </Show>

        {/* 5. Round Send / Stop Action Button */}
        {props.trailingAction}
      </div>
    </div>
  );
}
