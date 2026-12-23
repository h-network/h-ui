import type { HistoryExchange } from "./types";

export type HistoryDateBucket = "TODAY" | "YESTERDAY" | "EARLIER";

export interface HistoryDateGroup {
  label: HistoryDateBucket;
  items: HistoryExchange[];
}

export function parseHistoryDate(raw?: string | null): Date | null {
  if (!raw || typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const ms = Date.parse(trimmed);
  if (Number.isNaN(ms)) return null;
  return new Date(ms);
}

export function formatRelativeTime(
  raw?: string | null,
  now = new Date(),
): string {
  const dt = parseHistoryDate(raw);
  if (!dt) return raw?.trim() || "Saved";
  const diffMs = Math.max(0, now.getTime() - dt.getTime());
  const sec = Math.floor(diffMs / 1000);
  if (sec < 60) return "just now";
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min}m`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h`;
  const days = Math.floor(hr / 24);
  if (days < 7) return `${days}d`;
  const sameYear = dt.getFullYear() === now.getFullYear();
  return dt.toLocaleDateString(
    undefined,
    sameYear
      ? { month: "short", day: "numeric" }
      : { month: "short", day: "numeric", year: "numeric" },
  );
}

export function historyDateBucket(
  raw?: string | null,
  now = new Date(),
): HistoryDateBucket {
  const dt = parseHistoryDate(raw);
  if (!dt) return "EARLIER";
  const startToday = new Date(
    now.getFullYear(),
    now.getMonth(),
    now.getDate(),
  ).getTime();
  const startTarget = new Date(
    dt.getFullYear(),
    dt.getMonth(),
    dt.getDate(),
  ).getTime();
  const dayDiff = Math.round((startToday - startTarget) / 86_400_000);
  if (dayDiff <= 0) return "TODAY";
  if (dayDiff === 1) return "YESTERDAY";
  return "EARLIER";
}

export function groupHistoryByDate(
  rows: HistoryExchange[],
  now = new Date(),
): HistoryDateGroup[] {
  const buckets: Record<HistoryDateBucket, HistoryExchange[]> = {
    TODAY: [],
    YESTERDAY: [],
    EARLIER: [],
  };
  for (const row of rows) {
    buckets[historyDateBucket(row.completed_at, now)].push(row);
  }
  const order: HistoryDateBucket[] = ["TODAY", "YESTERDAY", "EARLIER"];
  return order
    .filter((label) => buckets[label].length > 0)
    .map((label) => ({ label, items: buckets[label] }));
}
