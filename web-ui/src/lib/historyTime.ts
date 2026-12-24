import { historyExchangeKey, type HistoryExchange } from "./types";

export type HistoryDateBucket = "TODAY" | "YESTERDAY" | "EARLIER";

export interface HistoryDateGroup {
  label: HistoryDateBucket;
  items: HistoryExchange[];
}

const CLOCK_SKEW_MS = 15 * 60_000;

export function parseHistoryDate(raw?: string | Date | null): Date | null {
  if (!raw) return null;
  if (raw instanceof Date) {
    return Number.isNaN(raw.getTime()) ? null : new Date(raw.getTime());
  }
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const ms = Date.parse(trimmed);
  if (Number.isNaN(ms)) return null;
  return new Date(ms);
}

/**
 * Shared local human timestamp formatter used across h-agent and h-mesh office web:
 * - Today (including slight forward clock skew <= 15m): "01:25 PM" (locale hh:mm)
 * - Yesterday: "Yesterday 04:13 PM"
 * - Older in current year: "Dec 23, 04:13 PM"
 * - Different calendar year: "Dec 23, 2025, 04:13 PM"
 * - Missing / invalid input: "" (never raw ISO, never microseconds, never "Invalid Date")
 */
export function formatLocalTimestamp(
  raw?: string | Date | null,
  now = new Date(),
  locale?: string,
): string {
  const dt = parseHistoryDate(raw);
  if (!dt) return "";

  const timeStr = new Intl.DateTimeFormat(locale, {
    hour: "2-digit",
    minute: "2-digit",
  }).format(dt);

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

  // Small forward clock skew (e.g. server clock a few minutes ahead, even across midnight)
  const deltaFutureMs = dt.getTime() - now.getTime();
  if (dayDiff === 0 || (deltaFutureMs > 0 && deltaFutureMs <= CLOCK_SKEW_MS)) {
    return timeStr;
  }

  if (dayDiff === 1) {
    return `Yesterday ${timeStr}`;
  }

  const sameYear = dt.getFullYear() === now.getFullYear();
  const dateStr = new Intl.DateTimeFormat(
    locale,
    sameYear
      ? { month: "short", day: "numeric" }
      : { month: "short", day: "numeric", year: "numeric" },
  ).format(dt);

  return `${dateStr}, ${timeStr}`;
}

export function formatNowLocal(now = new Date(), locale?: string): string {
  return formatLocalTimestamp(now, now, locale);
}

/**
 * Full ISO/UTC string strictly for hover `title` attributes (never rendered inline).
 */
export function formatTooltipTimestamp(
  raw?: string | Date | null,
): string | undefined {
  const dt = parseHistoryDate(raw);
  if (!dt) return undefined;
  return dt.toISOString();
}

export function formatRelativeTime(
  raw?: string | null,
  now = new Date(),
  locale?: string,
): string {
  return formatLocalTimestamp(raw, now, locale);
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

export function exchangeTimestampMs(ex: HistoryExchange): number {
  const dt = parseHistoryDate(ex.completed_at);
  return dt ? dt.getTime() : Number.NEGATIVE_INFINITY;
}

/**
 * Sort history exchanges strictly oldest -> newest (for chronological chat timeline).
 */
export function sortHistoryChronological(
  rows: readonly HistoryExchange[],
): HistoryExchange[] {
  return rows
    .map((row, idx) => ({ row, idx, ms: exchangeTimestampMs(row) }))
    .sort((a, b) => (a.ms !== b.ms ? a.ms - b.ms : a.idx - b.idx))
    .map((x) => x.row);
}

/**
 * Sort history exchanges strictly newest -> oldest (for History inspector / list).
 */
export function sortHistoryNewestFirst(
  rows: readonly HistoryExchange[],
): HistoryExchange[] {
  return rows
    .map((row, idx) => ({ row, idx, ms: exchangeTimestampMs(row) }))
    .sort((a, b) => (a.ms !== b.ms ? b.ms - a.ms : b.idx - a.idx))
    .map((x) => x.row);
}

/**
 * Merge and deduplicate history pages by exchange identity, returning newest-first list.
 */
export function mergeHistoryNewestFirst(
  existing: readonly HistoryExchange[],
  incoming: readonly HistoryExchange[],
): HistoryExchange[] {
  const seen = new Set<string>();
  const combined: HistoryExchange[] = [];
  for (const row of [...existing, ...incoming]) {
    const key = historyExchangeKey(row);
    if (seen.has(key)) continue;
    seen.add(key);
    combined.push(row);
  }
  return sortHistoryNewestFirst(combined);
}

export function groupHistoryByDate(
  rows: readonly HistoryExchange[],
  now = new Date(),
): HistoryDateGroup[] {
  const sorted = sortHistoryNewestFirst(rows);
  const buckets: Record<HistoryDateBucket, HistoryExchange[]> = {
    TODAY: [],
    YESTERDAY: [],
    EARLIER: [],
  };
  for (const row of sorted) {
    buckets[historyDateBucket(row.completed_at, now)].push(row);
  }
  const order: HistoryDateBucket[] = ["TODAY", "YESTERDAY", "EARLIER"];
  return order
    .filter((label) => buckets[label].length > 0)
    .map((label) => ({ label, items: buckets[label] }));
}
