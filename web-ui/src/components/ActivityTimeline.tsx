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

  const summaryText = () => {
    const unit = formatStepCount(summary().total, props.mascotStyle);
    if (props.outcomeLabel) {
      return `Activity (${props.provider}) · ${props.outcomeLabel} · ${unit}`;
    }
    return `Activity (${props.provider}) · ${unit}`;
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
        onClick={() => props.onToggle()}
      >
        <span class="activity-header-left">
          <ChevronRight class="activity-chevron" size={14} />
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
          <span class="activity-summary-text">{summaryText()}</span>
        </span>
        <Show when={startIdx() > 0}>
          <span class="activity-rollover-pill">+{startIdx()} earlier</span>
        </Show>
      </button>

      <div class="activity-panel" data-open={props.open ? "true" : undefined}>
        <div class="activity-panel-inner">
          <Show when={startIdx() > 0}>
            <div class="activity-earlier-note">
              … +{startIdx()} earlier outside the 12-step rolling window
            </div>
          </Show>
          <div class="activity-grid" role="list">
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
                    class={`activity-step-card ${bucket() === "settled" ? "is-done" : bucket() === "failed" ? "is-failed" : "is-running"}`}
                    role="listitem"
                  >
                    <span class="step-glyph" aria-hidden="true">
                      <Switch>
                        <Match when={bucket() === "settled"}>
                          <Check size={12} />
                        </Match>
                        <Match when={bucket() === "failed"}>
                          <X size={12} />
                        </Match>
                        <Match when={true}>
                          <LoaderCircle class="step-icon-spin" size={13} />
                        </Match>
                      </Switch>
                    </span>
                    <div class="step-card-copy">
                      <div class="step-card-top">
                        <span class="step-card-num">#{num()}</span>
                        <span class="step-card-ico" aria-hidden="true">
                          <StepIcon kind={step.kind} name={step.name} />
                        </span>
                        <span class="step-card-name">{label()}</span>
                      </div>
                      <span class="step-card-state">{stateText()}</span>
                    </div>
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
