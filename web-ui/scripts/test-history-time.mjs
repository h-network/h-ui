import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import ts from "typescript";

function loadTsModule(relPath) {
  const abs = resolve(import.meta.dirname, "..", relPath);
  const src = readFileSync(abs, "utf-8");
  const { outputText } = ts.transpileModule(src, {
    compilerOptions: {
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
    },
  });
  return outputText;
}

// Inline-bundle types.ts + historyTime.ts into a data URL for zero-dependency Node execution
const typesJs = loadTsModule("src/lib/types.ts");
const histJs = loadTsModule("src/lib/historyTime.ts").replace(
  /import\s+\{[^}]*\}\s+from\s+["']\.\/types["'];?/,
  "",
);
const dataUrl =
  "data:text/javascript;base64," +
  Buffer.from(typesJs + "\n" + histJs, "utf-8").toString("base64");
const mod = await import(dataUrl);

const {
  formatLocalTimestamp,
  formatTooltipTimestamp,
  sortHistoryChronological,
  sortHistoryNewestFirst,
  mergeHistoryNewestFirst,
  groupHistoryByDate,
  historyExchangeKey,
} = mod;

// Fixed local "now": 2026-12-24 14:30:00 local time
const now = new Date(2026, 11, 24, 14, 30, 0);

// 1. Today -> just hour:minute (no ISO, no microseconds, no date prefix)
const todayDt = new Date(2026, 11, 24, 13, 25, 45, 832);
const todayOut = formatLocalTimestamp(todayDt, now, "en-US");
assert.equal(todayOut, "01:25 PM", `today expected 01:25 PM, got ${todayOut}`);

// Microsecond ISO string from h-agent ("2026-12-24T12:25:45.832270Z")
const isoMicro = "2026-12-24T12:25:45.832270Z";
const isoOut = formatLocalTimestamp(isoMicro, now, "en-US");
assert.ok(!isoOut.includes("T") && !isoOut.includes("Z") && !isoOut.includes("832270"),
  `must not leak raw ISO/microseconds: ${isoOut}`);
assert.equal(formatTooltipTimestamp(isoMicro), "2026-12-24T12:25:45.832Z");

// 2. Yesterday -> "Yesterday hh:mm"
const yestDt = new Date(2026, 11, 23, 16, 13, 47);
const yestOut = formatLocalTimestamp(yestDt, now, "en-US");
assert.equal(yestOut, "Yesterday 04:13 PM", `yesterday got ${yestOut}`);

// 3. Older (same year) -> "Dec 20, 09:05 AM" (no year)
const olderDt = new Date(2026, 11, 20, 9, 5, 0);
const olderOut = formatLocalTimestamp(olderDt, now, "en-US");
assert.equal(olderOut, "Dec 20, 09:05 AM", `older same-year got ${olderOut}`);
assert.ok(!olderOut.includes("2026"), `same year must omit year: ${olderOut}`);

// 4. Other year -> includes year ("Dec 23, 2025, 04:13 PM")
const prevYearDt = new Date(2025, 11, 23, 16, 13, 0);
const prevYearOut = formatLocalTimestamp(prevYearDt, now, "en-US");
assert.equal(prevYearOut, "Dec 23, 2025, 04:13 PM", `other year got ${prevYearOut}`);

// 5. Missing & invalid -> empty string (never throws, never "Invalid Date")
assert.equal(formatLocalTimestamp(null, now, "en-US"), "");
assert.equal(formatLocalTimestamp(undefined, now, "en-US"), "");
assert.equal(formatLocalTimestamp("", now, "en-US"), "");
assert.equal(formatLocalTimestamp("   ", now, "en-US"), "");
assert.equal(formatLocalTimestamp("not-a-timestamp", now, "en-US"), "");
assert.equal(formatTooltipTimestamp("not-a-timestamp"), undefined);

// 6. Clock skew: timestamp 4 minutes ahead of local clock (same day AND across midnight!)
const skewSameDay = new Date(now.getTime() + 4 * 60_000);
assert.equal(formatLocalTimestamp(skewSameDay, now, "en-US"), "02:34 PM");

const lateNight = new Date(2026, 11, 24, 23, 58, 0);
const skewPastMidnight = new Date(2026, 11, 25, 0, 2, 0);
assert.equal(
  formatLocalTimestamp(skewPastMidnight, lateNight, "en-US"),
  "12:02 AM",
  "small forward clock skew across midnight should stay hh:mm",
);

// 7. History ordering & identity dedupe (reproducing lab fresh0153 bug!)
const ex1 = { prompt: "hi", response: "hello!", completed_at: "2026-12-23T04:13:37.100000Z" };
const ex2 = { prompt: "not much and you", response: "all good", completed_at: "2026-12-23T04:13:47.200000Z" };
const ex3 = { prompt: "Summarize the current workspace", response: "Summary ready", completed_at: "2026-12-24T12:25:45.832270Z" };

// Chronological (Chat): oldest at top, newest at bottom
const chrono = sortHistoryChronological([ex3, ex1, ex2]);
assert.deepEqual(chrono.map((e) => e.prompt), ["hi", "not much and you", "Summarize the current workspace"]);

// Newest-first (History list / inspector): newest at top, oldest at bottom
const newest = sortHistoryNewestFirst([ex1, ex2, ex3]);
assert.deepEqual(newest.map((e) => e.prompt), ["Summarize the current workspace", "not much and you", "hi"]);

// Merge pages + dedupe by identity (even with microsecond vs millisecond ISO format)
const ex3DupFormat = { prompt: "Summarize the current workspace", response: "Summary ready", completed_at: "2026-12-24T12:25:45.832Z" };
assert.equal(historyExchangeKey(ex3), historyExchangeKey(ex3DupFormat));
const merged = mergeHistoryNewestFirst([ex2, ex3], [ex1, ex3DupFormat]);
assert.equal(merged.length, 3);
assert.deepEqual(merged.map((e) => e.prompt), ["Summarize the current workspace", "not much and you", "hi"]);

// Date grouping preserves newest-first inside each bucket
const groups = groupHistoryByDate([ex1, ex2, ex3], new Date("2026-12-24T14:30:00Z"));
assert.deepEqual(groups.map((g) => g.label), ["TODAY", "YESTERDAY"]);
assert.deepEqual(groups[1].items.map((e) => e.prompt), ["not much and you", "hi"]);

console.log("PASS: all historyTime formatter, clock-skew, ordering, and dedupe unit tests passed.");
