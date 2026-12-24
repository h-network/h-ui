import { For, Show, createMemo, createSignal } from "solid-js";
import {
  ArrowLeft,
  ArrowUpRight,
  Check,
  Clock,
  Copy,
  Search,
  X,
} from "lucide-solid";
import { PillLoader } from "./HistoryDrawer";
import { RichContent } from "./RichContent";
import { copyText } from "../lib/clipboard";
import {
  formatLocalTimestamp,
  formatTooltipTimestamp,
  groupHistoryByDate,
} from "../lib/historyTime";
import {
  historyExchangeKey,
  type ExpandedBlockState,
  type HistoryExchange,
} from "../lib/types";

interface HistoryTimelineTabProps {
  sessionName: string;
  provider?: string;
  rows: HistoryExchange[];
  hasMore: boolean;
  loading: boolean;
  error: string | null;
  canReset: boolean;
  onLoadOlder: () => void;
  onReloadPage1: () => void;
  onOpenExchangeTab: (ex: HistoryExchange) => void;
  onShowInChat?: (ex: HistoryExchange) => void;
  onBackToChat: () => void;
  onExpandBlock: (b: ExpandedBlockState) => void;
  onCopied: (ok: boolean) => void;
}

export function HistoryTimelineTab(props: HistoryTimelineTabProps) {
  const [query, setQuery] = createSignal("");
  const [copiedKey, setCopiedKey] = createSignal<string | null>(null);

  const filtered = createMemo(() => {
    const q = query().trim().toLowerCase();
    if (!q) return props.rows;
    return props.rows.filter(
      (r) =>
        (r.prompt || "").toLowerCase().includes(q) ||
        (r.response || "").toLowerCase().includes(q) ||
        (r.completed_at || "").toLowerCase().includes(q),
    );
  });

  const grouped = createMemo(() => groupHistoryByDate(filtered()));

  async function handleCopy(key: string, text: string) {
    const ok = await copyText(text);
    props.onCopied(ok);
    if (ok) {
      setCopiedKey(key);
      window.setTimeout(() => {
        if (copiedKey() === key) setCopiedKey(null);
      }, 1500);
    }
  }

  return (
    <main
      id="history-timeline-stage"
      class="chat-stage"
      aria-label="Session history timeline"
    >
      <div class="chat-measure history-tab-measure">
        <header class="ht-header-card">
          <div class="ht-header-top">
            <div class="ht-title-wrap">
              <span class="ht-icon-pill" aria-hidden="true">
                <Clock size={15} />
              </span>
              <div>
                <h1 class="ht-h1">Session History</h1>
                <p class="ht-sub">
                  Single session <code>{props.sessionName}</code> · newest first
                </p>
              </div>
            </div>
            <button
              type="button"
              class="btn btn-sm"
              onClick={() => props.onBackToChat()}
            >
              <ArrowLeft size={13} />
              <span>Back to Chat</span>
            </button>
          </div>

          <div class="ht-search-wrap">
            <Search size={15} class="ht-search-ico" />
            <input
              id="history-search-input"
              type="text"
              class="ht-search-input"
              placeholder="Filter loaded exchanges by prompt, answer, or timestamp…"
              aria-label="Search loaded history pages"
              value={query()}
              onInput={(e) => setQuery(e.currentTarget.value)}
            />
            <Show when={query().length > 0}>
              <button
                type="button"
                class="icon-btn icon-btn-xs"
                aria-label="Clear search"
                onClick={() => setQuery("")}
              >
                <X size={13} />
              </button>
            </Show>
          </div>
          <p class="ht-search-scope">
            Search covers loaded pages only ({props.rows.length}{" "}
            {props.rows.length === 1 ? "exchange" : "exchanges"} loaded).
            {props.hasMore
              ? " Use Load older below to search further back."
              : ""}
          </p>
        </header>

        <Show when={props.loading && props.rows.length === 0}>
          <div class="ht-state-card">
            <PillLoader label="Loading session history…" />
          </div>
        </Show>

        <Show when={props.error}>
          <div class="ht-state-card ht-err-card" role="alert">
            <p>{props.error}</p>
            <Show when={props.canReset}>
              <button
                type="button"
                class="btn btn-sm"
                onClick={() => props.onReloadPage1()}
              >
                Reload from page 1
              </button>
            </Show>
          </div>
        </Show>

        <Show
          when={!props.loading && !props.error && props.rows.length === 0}
        >
          <div class="ht-state-card">
            <p class="hd-state-title">No saved exchanges yet</p>
            <p class="hd-state-msg">
              Send a message in Chat to start building history for{" "}
              <code>{props.sessionName}</code>.
            </p>
          </div>
        </Show>

        <Show
          when={
            !props.error &&
            props.rows.length > 0 &&
            filtered().length === 0
          }
        >
          <div class="ht-state-card">
            <p class="hd-state-title">No matches in loaded pages</p>
            <p class="hd-state-msg">
              Nothing in the {props.rows.length} loaded exchanges matched &ldquo;
              {query().trim()}&rdquo;.
            </p>
            <Show when={props.hasMore}>
              <button
                type="button"
                class="btn btn-sm"
                disabled={props.loading}
                onClick={() => props.onLoadOlder()}
              >
                Load older pages
              </button>
            </Show>
          </div>
        </Show>

        <div class="ht-cards">
          <For each={grouped()}>
            {(group) => (
              <section class="ht-date-group" aria-label={group.label}>
                <div class="ht-date-group-head">
                  <span>{group.label}</span>
                  <span class="hd-date-count">{group.items.length}</span>
                </div>
                <For each={group.items}>
                  {(row) => {
                    const key = () => historyExchangeKey(row);
                    const localTime = () => formatLocalTimestamp(row.completed_at);
                    const isoTitle = () => formatTooltipTimestamp(row.completed_at);
                    return (
                      <article class="ht-exchange-card">
                        <div class="ht-card-head">
                          <span class="assistant-who">
                            <span class="mini-pill-dot" aria-hidden="true">
                              <span class="mp-l" />
                              <span class="mp-r is-ok" />
                            </span>
                            <span class="assistant-prov">
                              {props.provider || "Assistant"}
                            </span>
                            <Show when={localTime()}>
                              <span class="hd-item-ts" title={isoTitle()}>
                                {localTime()}
                              </span>
                            </Show>
                          </span>
                          <div class="ht-card-actions">
                            <Show when={props.onShowInChat}>
                              <button
                                type="button"
                                class="ghost-mini-btn"
                                onClick={() => props.onShowInChat?.(row)}
                              >
                                <span>Show in chat</span>
                              </button>
                            </Show>
                            <button
                              type="button"
                              class="ghost-mini-btn"
                              onClick={() =>
                                void handleCopy(key(), row.response || "")
                              }
                            >
                              <Show
                                when={copiedKey() === key()}
                                fallback={<Copy size={12} />}
                              >
                                <Check size={12} />
                              </Show>
                              <span>
                                {copiedKey() === key() ? "Copied" : "Copy"}
                              </span>
                            </button>
                            <button
                              type="button"
                              class="ghost-mini-btn"
                              onClick={() => props.onOpenExchangeTab(row)}
                            >
                              <ArrowUpRight size={12} />
                              <span>Open tab</span>
                            </button>
                          </div>
                        </div>
                        <div class="ht-prompt-pill">{row.prompt || ""}</div>
                        <div class="ht-answer-body">
                          <RichContent
                            text={row.response || ""}
                            onExpand={props.onExpandBlock}
                            onCopied={props.onCopied}
                          />
                        </div>
                      </article>
                    );
                  }}
                </For>
              </section>
            )}
          </For>
        </div>

        <Show when={props.hasMore}>
          <div class="ht-load-more-row">
            <Show
              when={!props.loading}
              fallback={<PillLoader label="Loading older exchanges…" />}
            >
              <button
                type="button"
                class="btn btn-sm"
                onClick={() => props.onLoadOlder()}
              >
                Load older
              </button>
            </Show>
          </div>
        </Show>
      </div>
    </main>
  );
}

interface ExchangeStageTabProps {
  sessionName: string;
  provider?: string;
  exchange: HistoryExchange;
  inChat: boolean;
  onJumpToChat: () => void;
  onBackToChat: () => void;
  onExpandBlock: (b: ExpandedBlockState) => void;
  onCopied: (ok: boolean) => void;
}

export function ExchangeStageTab(props: ExchangeStageTabProps) {
  const [copied, setCopied] = createSignal(false);
  const localTime = createMemo(() =>
    formatLocalTimestamp(props.exchange.completed_at),
  );
  const isoTitle = createMemo(() =>
    formatTooltipTimestamp(props.exchange.completed_at),
  );

  async function handleCopy() {
    const ok = await copyText(props.exchange.response || "");
    props.onCopied(ok);
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    }
  }

  return (
    <main
      id="exchange-reader-stage"
      class="chat-stage"
      aria-label="Saved exchange"
    >
      <div class="chat-measure exchange-tab-measure">
        <div class="ex-tab-bar">
          <div class="ex-tab-meta">
            <span class="session-pill">{props.sessionName}</span>
            <span class="hd-item-ts">Saved exchange</span>
          </div>
          <div class="ex-tab-actions">
            <button
              type="button"
              class="btn btn-sm"
              onClick={() => props.onJumpToChat()}
            >
              {props.inChat ? "Jump to Chat" : "Show in Chat"}
            </button>
            <button
              type="button"
              class="btn btn-sm"
              onClick={() => void handleCopy()}
            >
              <Show when={copied()} fallback={<Copy size={12} />}>
                <Check size={12} />
              </Show>
              <span>{copied() ? "Copied" : "Copy answer"}</span>
            </button>
          </div>
        </div>

        <article class="turn-user-wrap">
          <div class="turn-user-bubble-box">
            <div class="turn-user-pill">
              <span class="sr-only">You: </span>
              <RichContent text={props.exchange.prompt || ""} />
            </div>
          </div>
        </article>

        <article class="turn-assistant-card">
          <div class="assistant-head">
            <div class="assistant-who">
              <span class="mini-pill-dot" aria-hidden="true">
                <span class="mp-l" />
                <span class="mp-r is-ok" />
              </span>
              <span class="assistant-prov">
                {props.provider || "Assistant"}
              </span>
              <Show when={localTime()}>
                <span class="turn-ts" title={isoTitle()}>
                  {localTime()}
                </span>
              </Show>
            </div>
            <button
              type="button"
              class="ghost-mini-btn"
              onClick={() => void handleCopy()}
            >
              <Show when={copied()} fallback={<Copy size={12} />}>
                <Check size={12} />
              </Show>
              <span>{copied() ? "Copied" : "Copy"}</span>
            </button>
          </div>
          <div class="assistant-body">
            <RichContent
              text={props.exchange.response || ""}
              onExpand={props.onExpandBlock}
              onCopied={props.onCopied}
            />
          </div>
        </article>
      </div>
    </main>
  );
}
