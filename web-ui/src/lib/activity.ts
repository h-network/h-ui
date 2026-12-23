import type { ActivityStep, MascotStyle } from "./types";

export type StepBucket = "running" | "settled" | "failed";

export function stepDisplayName(step: ActivityStep): string {
  return step.kind === "input"
    ? "Input received"
    : step.name || step.kind || "tool";
}

export function classifyStep(
  step: ActivityStep,
  turnSettled = false,
): StepBucket {
  const st = (step.state || "").toLowerCase();
  if (st === "failed" || st === "error" || st === "rejected") {
    return "failed";
  }
  if (
    st === "completed" ||
    st === "done" ||
    st === "received" ||
    (step.kind === "input" && st !== "failed") ||
    turnSettled
  ) {
    return "settled";
  }
  return "running";
}

export function formatStepCount(count: number, style: MascotStyle): string {
  if (style === "pill") {
    return `${count} ${count === 1 ? "pill" : "pills"}`;
  }
  return `${count} ${count === 1 ? "step" : "steps"}`;
}

export interface ActivitySummary {
  total: number;
  running: number;
  settled: number;
  failed: number;
  currentStepName: string | null;
}

export function summarizeSteps(
  steps: ActivityStep[],
  turnSettled = false,
): ActivitySummary {
  let running = 0;
  let settled = 0;
  let failed = 0;
  let latestRunning: string | null = null;
  let latestAny: string | null = null;

  for (const step of steps) {
    const bucket = classifyStep(step, turnSettled);
    const label = stepDisplayName(step);
    latestAny = label;
    if (bucket === "failed") {
      failed += 1;
    } else if (bucket === "settled") {
      settled += 1;
    } else {
      running += 1;
      latestRunning = label;
    }
  }

  return {
    total: steps.length,
    running,
    settled,
    failed,
    currentStepName: latestRunning || latestAny,
  };
}
