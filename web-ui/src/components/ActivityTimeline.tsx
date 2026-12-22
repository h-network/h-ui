/* Adapted from OpenBot (PolyForm Noncommercial 1.0.0), see NOTICE */
import { For, Show } from "solid-js";
import {
  Check,
  ChevronRight,
  FileSearch,
  LoaderCircle,
  Sparkles,
  Terminal,
  Wrench,
} from "lucide-solid";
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
  const total = () => props.steps.length;
  const startIdx = () => Math.max(0, total() - MAX_ACTIVITY_STEPS);
  const visibleSteps = () => props.steps.slice(startIdx());
  const runningCount = () =>
    props.steps.filter((s) => s.state !== "completed").length;

  const summaryText = () => {
    const count = total();
    const unit =
      props.mascotStyle === "pill"
        ? count === 1
          ? "capsule"
          : "capsules"
        : count === 1
          ? "step"
          : "steps";
    if (props.outcomeLabel) {
      return `Activity (${props.provider}) · ${props.outcomeLabel} · ${count} ${unit}`;
    }
    return `Activity (${props.provider}) · ${count} ${unit}`;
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
            when={!props.settled && runningCount() > 0}
            fallback={<span class="activity-dot-done" aria-hidden="true" />}
          >
            <span class="activity-dot-live" aria-hidden="true" />
          </Show>
          <span class="activity-summary-text">{summaryText()}</span>
        </span>
        <Show when={startIdx() > 0}>
          <span class="activity-rollover-pill">
            +{startIdx()} earlier
          </span>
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
                const done = () =>
                  step.state === "completed" ||
                  step.state === "received" ||
                  (step.kind === "input" && step.state !== "failed") ||
                  (props.settled && step.state !== "failed");
                const failed = () => step.state === "failed";
                const label = () =>
                  step.kind === "input"
                    ? "Input received"
                    : step.name || step.kind || "tool";
                const num = () => startIdx() + idx() + 1;
                const stateText = () => {
                  if (failed()) return "failed";
                  if (props.mascotStyle === "pill") {
                    return done() ? "settled" : "falling";
                  }
                  return done() ? "completed" : "running";
                };
                return (
                  <div
                    class={`activity-step-card ${done() ? "is-done" : failed() ? "is-failed" : "is-running"}`}
                    role="listitem"
                  >
                    <span class="step-glyph" aria-hidden="true">
                      <Show
                        when={done()}
                        fallback={
                          <LoaderCircle class="step-icon-spin" size={13} />
                        }
                      >
                        <Check size={12} />
                      </Show>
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
