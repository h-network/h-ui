/* Adapted from OpenBot (PolyForm Noncommercial 1.0.0), see NOTICE */
import { For, Match, Show, Switch } from "solid-js";
import {
  Check,
  ChevronRight,
  FileSearch,
  LoaderCircle,
  Sparkles,
  Terminal,
  Wrench,
  X,
} from "lucide-solid";
import {
  classifyStep,
  formatStepCount,
  stepDisplayName,
  summarizeSteps,
} from "../lib/activity";
import { MAX_ACTIVITY_STEPS } from "../lib/gateway";
import type { ActivityStep, MascotStyle } from "../lib/types";

interface ActivityTimelineProps {
  turnId: string;
  provider: string;
  mascotStyle: MascotStyle;
  steps: ActivityStep[];
  open: boolean;
  settled: boolean;
  outcomeLabel: string | null;
  onToggle: () => void;
}

function StepIcon(props: { kind: string; name?: string | null }) {
  const lower = (props.name || props.kind || "").toLowerCase();
  if (lower.includes("bash") || lower.includes("shell") || lower.includes("exec")) {
    return <Terminal size={12} />;
  }
  if (
    lower.includes("read") ||
    lower.includes("grep") ||
    lower.includes("glob") ||
    lower.includes("search")
  ) {
    return <FileSearch size={12} />;
  }
  if (lower.includes("input")) {
    return <Sparkles size={12} />;
  }
  return <Wrench size={12} />;
}

export function ActivityTimeline(props: ActivityTimelineProps) {
  const summary = () => summarizeSteps(props.steps, props.settled);
  const startIdx = () => Math.max(0, props.steps.length - MAX_ACTIVITY_STEPS);
  const visibleSteps = () => props.steps.slice(startIdx());
  const panelId = () => `activity-panel-${props.turnId}`;

  const unitCount = () => formatStepCount(summary().total, props.mascotStyle);

  const collapsedLabel = () => {
    const s = summary();
    if (!props.settled && s.running > 0) {
      return s.failed > 0
        ? `${unitCount()} · ${s.failed} failed`
        : unitCount();
    }
    if (s.failed > 0) {
      return `${unitCount()} · ${s.failed} failed`;
    }
    if (props.outcomeLabel && props.outcomeLabel !== "completed") {
      return `${unitCount()} · ${props.outcomeLabel}`;
    }
    return unitCount();
  };

  const toggleAriaLabel = () => {
    const s = summary();
    const parts = [unitCount()];
    if (s.settled > 0) parts.push(`${s.settled} settled`);
    if (s.failed > 0) parts.push(`${s.failed} failed`);
    if (s.running > 0) parts.push(`${s.running} running`);
    const action = props.open
      ? "Collapse activity steps"
      : "Expand activity steps";
    return `${parts.join(", ")}. ${action}`;
  };

  return (
    <div
      class={`activity-deck is-style-${props.mascotStyle}`}
      data-open={props.open ? "true" : undefined}
    >
      <button
        type="button"
        class="activity-header"
        aria-expanded={props.open}
        aria-controls={panelId()}
        aria-label={toggleAriaLabel()}
        onClick={() => props.onToggle()}
      >
        <span class="activity-header-left">
          <Show
            when={!props.settled && summary().running > 0}
            fallback={
              <span
                class={
                  summary().failed > 0
                    ? "activity-dot-failed"
                    : "activity-dot-done"
                }
                aria-hidden="true"
              />
            }
          >
            <span class="activity-dot-live" aria-hidden="true" />
          </Show>

          <Show
            when={props.open}
            fallback={
              <span class="activity-summary-text">{collapsedLabel()}</span>
            }
          >
            <span class="activity-summary-text">
              Activity · {unitCount()}
            </span>
            <span class="activity-counts-row" aria-hidden="true">
              <Show when={summary().settled > 0}>
                <span class="act-count-chip is-settled">
                  {summary().settled} settled
                </span>
              </Show>
              <Show when={summary().failed > 0}>
                <span class="act-count-chip is-failed">
                  {summary().failed} failed
                </span>
              </Show>
              <Show when={summary().running > 0}>
                <span class="act-count-chip is-running">
                  {summary().running}{" "}
                  {props.mascotStyle === "pill" ? "falling" : "running"}
                </span>
              </Show>
            </span>
          </Show>
        </span>

        <span class="activity-header-right">
          <Show when={startIdx() > 0}>
            <span class="activity-rollover-pill">+{startIdx()} earlier</span>
          </Show>
          <Show when={props.open}>
            <span class="activity-collapse-hint" aria-hidden="true">
              Collapse
            </span>
          </Show>
          <ChevronRight
            class="activity-chevron"
            size={13}
            aria-hidden="true"
          />
        </span>
      </button>

      <div
        id={panelId()}
        class="activity-panel"
        role="region"
        aria-label={`Activity steps for ${props.provider}`}
        data-open={props.open ? "true" : undefined}
        hidden={!props.open}
      >
        <div class="activity-panel-inner">
          <Show when={startIdx() > 0}>
            <div class="activity-earlier-note">
              … +{startIdx()} earlier outside the {MAX_ACTIVITY_STEPS}-step
              rolling window
            </div>
          </Show>
          <div class="activity-list" role="list">
            <For each={visibleSteps()}>
              {(step, idx) => {
                const bucket = () => classifyStep(step, props.settled);
                const label = () => stepDisplayName(step);
                const num = () => startIdx() + idx() + 1;
                const stateText = () => {
                  if (bucket() === "failed") return "failed";
                  if (props.mascotStyle === "pill") {
                    return bucket() === "settled" ? "settled" : "falling";
                  }
                  return bucket() === "settled" ? "completed" : "running";
                };
                return (
                  <div
                    class={`activity-step-row ${bucket() === "settled" ? "is-done" : bucket() === "failed" ? "is-failed" : "is-running"}`}
                    role="listitem"
                    aria-label={`Step ${num()}: ${label()}, ${stateText()}${step.updatedAt ? `, at ${step.updatedAt}` : ""}`}
                  >
                    <span class="step-glyph" aria-hidden="true">
                      <Switch>
                        <Match when={bucket() === "settled"}>
                          <Check size={11} />
                        </Match>
                        <Match when={bucket() === "failed"}>
                          <X size={11} />
                        </Match>
                        <Match when={true}>
                          <LoaderCircle class="step-icon-spin" size={12} />
                        </Match>
                      </Switch>
                    </span>
                    <span class="step-row-num" aria-hidden="true">
                      #{num()}
                    </span>
                    <span class="step-row-ico" aria-hidden="true">
                      <StepIcon kind={step.kind} name={step.name} />
                    </span>
                    <span class="step-row-name">{label()}</span>
                    <span class="step-row-meta">
                      <span class="step-row-state">{stateText()}</span>
                      <Show when={step.updatedAt}>
                        <span class="step-row-time">{step.updatedAt}</span>
                      </Show>
                    </span>
                  </div>
                );
              }}
            </For>
          </div>
        </div>
      </div>
    </div>
  );
}
