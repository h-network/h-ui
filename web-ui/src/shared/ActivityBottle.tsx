/* Shared Liquid Gel 12-Step Activity Bottle (used in both h-agent and Office inspector) */
import { For, Show, createMemo } from "solid-js";
import { classifyStep, stepDisplayName, summarizeSteps } from "../lib/activity";
import { MAX_ACTIVITY_STEPS } from "../lib/gateway";
import type { ActivityStep } from "../lib/types";

export interface ActivityBottleProps {
  steps: ActivityStep[];
  settled: boolean;
  uncertain?: boolean;
  showTally?: boolean;
  emptyText?: string;
}

export function ActivityBottle(props: ActivityBottleProps) {
  const windowData = createMemo(() => {
    const steps = props.steps || [];
    const settledTurn = props.settled;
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

  const showTally = () => props.showTally !== false;

  return (
    <>
      <Show when={showTally() && windowData().total > 0}>
        <div
          class="bottle-tally-row"
          aria-label={`${windowData().runningCount} falling, ${windowData().settledCount} settled, ${windowData().failedCount} failed`}
        >
          <span
            class={`bt-chip bt-run ${windowData().runningCount > 0 ? "is-nonzero" : ""}`}
          >
            <span class="bt-dot" aria-hidden="true" />
            {windowData().runningCount} falling
          </span>
          <span
            class={`bt-chip bt-ok ${windowData().settledCount > 0 ? "is-nonzero" : ""}`}
          >
            <span class="bt-dot" aria-hidden="true" />
            {windowData().settledCount} settled
          </span>
          <span
            class={`bt-chip bt-err ${windowData().failedCount > 0 ? "is-nonzero" : ""}`}
          >
            <span class="bt-dot" aria-hidden="true" />
            {windowData().failedCount} failed
          </span>
        </div>
      </Show>

      <div class="bottle-panel">
        <div class="bottle-neck" aria-hidden="true" />
        <div class="bottle-body">
          <Show
            when={windowData().items.length > 0 || props.uncertain}
            fallback={
              <div class="bottle-empty">
                {props.emptyText || "Ready · 12-step bottle"}
              </div>
            }
          >
            <Show when={windowData().running.length > 0}>
              <div class="falling-zone">
                <div class="fall-trails" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </div>
                <For each={windowData().running}>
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
              when={windowData().running.length === 0 && props.uncertain}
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

            <For each={windowData().failed}>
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

            <For each={windowData().settled}>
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
    </>
  );
}
