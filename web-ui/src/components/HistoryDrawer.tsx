import { For, Show, createEffect, createMemo, createSignal } from "solid-js";
import {
  ArrowUpRight,
  AlertTriangle,
  Check,
  Clock,
  Copy,
  ExternalLink,
  RefreshCw,
  Search,
  X,
} from "lucide-solid";
import { RichContent } from "../shared/RichContent";
import { InspectorPanel } from "../shared/InspectorPanel";
import { copyText } from "../lib/clipboard";
import { AttachmentRows } from "./AttachmentRows";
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

interface HistoryDrawerProps {
  open: boolean;
  sessionName: string;
  rows: HistoryExchange[];
  hasMore: boolean;
  loading: boolean;
  error: string | null;
  canReset: boolean;
  loadedChatKeys: Set<string>;
  onClose: () => void;
  onLoadOlder: () => void;
  onReloadPage1: () => void;
  onJumpToChat: (ex: HistoryExchange) => void;
  onOpenExchangeTab: (ex: HistoryExchange) => void;
  onOpenTimelineTab: () => void;
  onExpandBlock: (b: ExpandedBlockState) => void;
  onCopied: (ok: boolean) => void;
  onDownloadAttachment: (item: import("../lib/types").AttachmentRef) => void;
  unavailableAttachments?: Set<string>;
}

export function PillLoader(props: { label: string }) {
  return (
    <div class="pill-loader" role="status" aria-live="polite">
      <span class="pill-loader-dots" aria-hidden="true">
        <span class="pl-pill" />
        <span class="pl-pill" />
        <span class="pl-pill" />
      </span>
      <span class="pill-loader-label">{props.label}</span>
    </div>
  );
}

function previewSnippet(text?: string | null, max = 140): string {
  const clean = (text || "").replace(/\s+/g, " ").trim();
  if (!clean) return "—";
  return clean.length > max ? `${clean.slice(0, max - 1)}…` : clean;
}

export function HistoryDrawer(props: HistoryDrawerProps) {
  const [expandedKey, setExpandedKey] = createSignal<string | null>(null);
  const [copiedKey, setCopiedKey] = createSignal<string | null>(null);
  const [filterQuery, setFilterQuery] = createSignal("");
  let closeBtnRef: HTMLButtonElement | undefined;

  const filteredRows = createMemo(() => {
    const q = filterQuery().trim().toLowerCase();
    if (!q) return props.rows;
    return props.rows.filter(
      (r) =>
        (r.prompt || "").toLowerCase().includes(q) ||
        (r.response || "").toLowerCase().includes(q) ||
        (r.completed_at || "").toLowerCase().includes(q),
    );
  });

  const groupedRows = createMemo(() => groupHistoryByDate(filteredRows()));

  createEffect(() => {
    if (props.open) {
      queueMicrotask(() => closeBtnRef?.focus());
    }
  });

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
    <InspectorPanel
      id="history-drawer"
      class="history-drawer history-inspector"
      open={props.open}
      ariaLabel="Conversation history inspector"
      mobileScrim={true}
      showGrabber={true}
      onClose={props.onClose}
      headerLeft={
        <div class="hd-title-row">
          <span class="hd-title">
            <Clock size={14} />
            <span>History</span>
          </span>
          <span class="session-pill">{props.sessionName}</span>
        </div>
      }
      headerRight={
        <div class="hd-head-actions">
          <button
            id="open-history-tab-btn"
            type="button"
            class="hd-tab-all-btn"
            title="Open full history timeline with search in a stage tab"
            onClick={() => props.onOpenTimelineTab()}
          >
            <ExternalLink size={12} />
            <span>Open as tab</span>
          </button>
          <button
            ref={closeBtnRef}
            id="close-history-drawer-btn"
            type="button"
            class="icon-btn icon-btn-xs"
            aria-label="Close history inspector"
            onClick={() => props.onClose()}
          >
            <X size={15} />
          </button>
        </div>
      }
      footer={
        <footer class="hd-foot">
          <Show
            when={props.hasMore}
            fallback={
              <Show when={props.rows.length > 0}>
                <span class="hd-foot-note">
                  {props.rows.length}{" "}
                  {props.rows.length === 1 ? "exchange" : "exchanges"} loaded ·
                  end of session history
                </span>
              </Show>
            }
          >
            <Show
              when={!props.loading}
              fallback={<PillLoader label="Loading older…" />}
            >
              <button
                id="history-load-older-btn"
                type="button"
                class="btn btn-sm full-btn hd-load-btn"
                onClick={() => props.onLoadOlder()}
              >
                Load older
              </button>
            </Show>
          </Show>
        </footer>
      }
    >

        <div class="hd-search-bar">
          <Search size={13} class="hd-search-ico" />
          <input
            type="text"
            class="hd-search-input"
            placeholder="Search loaded history"
            aria-label="Search loaded history"
            value={filterQuery()}
            onInput={(e) => setFilterQuery(e.currentTarget.value)}
          />
          <Show when={filterQuery().length > 0}>
            <button
              type="button"
              class="icon-btn icon-btn-xs"
              aria-label="Clear filter"
              onClick={() => setFilterQuery("")}
            >
              <X size={12} />
            </button>
          </Show>
        </div>

        <div class="hd-subbar">
          <span>
            {filterQuery().trim()
              ? `${filteredRows().length} of ${props.rows.length} loaded`
              : "Past exchanges · newest first"}
          </span>
          <span class="attachment-retained-pill">last 4 jobs retained</span>
          <button
            type="button"
            class="hd-refresh-btn"
            aria-label="Refresh history"
            disabled={props.loading}
            onClick={() => props.onReloadPage1()}
          >
            <RefreshCw
              size={12}
              class={props.loading ? "step-icon-spin" : undefined}
            />
            <span>Refresh</span>
          </button>
        </div>

        <div class="hd-scroll">
          <Show when={props.loading && props.rows.length === 0}>
            <div class="hd-state-box">
              <PillLoader label="Loading saved exchanges…" />
            </div>
          </Show>

          <Show when={props.error}>
            <div class="hd-state-box hd-error-box" role="alert">
              <p class="hd-state-msg">{props.error}</p>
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
            <div class="hd-state-box">
              <span class="hd-empty-pill" aria-hidden="true">
                <Clock size={16} />
              </span>
              <p class="hd-state-title">No saved exchanges yet</p>
              <p class="hd-state-msg">
                Completed turns in <code>{props.sessionName}</code> will appear
                here newest first.
              </p>
            </div>
          </Show>

          <div class="hd-list" role="list">
            <For each={groupedRows()}>
              {(group) => (
                <section class="hd-date-group" aria-label={group.label}>
                  <div class="hd-date-group-head">
                    <span>{group.label}</span>
                    <span class="hd-date-count">{group.items.length}</span>
                  </div>
                  <For each={group.items}>
                    {(row) => {
                      const key = () => historyExchangeKey(row);
                      const inChat = () => props.loadedChatKeys.has(key());
                      const isExpanded = () => expandedKey() === key();
                      const localTime = () => formatLocalTimestamp(row.completed_at);
                      const isoTitle = () => formatTooltipTimestamp(row.completed_at);

                      return (
                        <article
                          class={`hd-item ${isExpanded() ? "is-expanded" : ""}`}
                          role="listitem"
                        >
                          <button
                            type="button"
                            class="hd-item-main"
                            aria-expanded={inChat() ? undefined : isExpanded()}
                            onClick={() => {
                              if (inChat()) {
                                props.onJumpToChat(row);
                              } else {
                                setExpandedKey(isExpanded() ? null : key());
                              }
                            }}
                          >
                            <div class="hd-item-meta">
                              <span
                                class="hd-item-ts"
                                title={isoTitle()}
                              >
                                {localTime()}
                              </span>
                              <Show when={inChat()}>
                                <span class="hd-inchat-pill">In chat</span>
                              </Show>
                            </div>
                            <div class="hd-item-prompt">
                              {previewSnippet(row.prompt, 120)}
                            </div>
                            <Show when={!isExpanded()}>
                              <div class="hd-item-answer">
                                {previewSnippet(row.response, 130)}
                              </div>
                            </Show>
                          </button>

                          <AttachmentRows items={row.attachments} unavailableIds={props.unavailableAttachments} onDownload={props.onDownloadAttachment} />
                          <Show when={row.attachment_error}>
                            <div class="turn-callout callout-warn attachment-error-callout">
                              <AlertTriangle size={15} aria-hidden="true" />
                              <strong>attachment_error:</strong>
                              <span>{row.attachment_error}</span>
                            </div>
                          </Show>

                          <div class="hd-item-actions">
                            <button
                              type="button"
                              class="hd-act-btn"
                              onClick={() => props.onJumpToChat(row)}
                            >
                              <span>{inChat() ? "Jump to chat" : "Show in chat"}</span>
                            </button>
                            <button
                              type="button"
                              class="hd-act-btn"
                              onClick={() => props.onOpenExchangeTab(row)}
                            >
                              <ArrowUpRight size={12} />
                              <span>Open as tab</span>
                            </button>
                            <Show when={isExpanded()}>
                              <button
                                type="button"
                                class="hd-act-btn"
                                onClick={() =>
                                  void handleCopy(key(), row.response || "")
                                }
                              >
                                <Show
                                  when={copiedKey() === key()}
                                  fallback={<Copy size={11} />}
                                >
                                  <Check size={11} />
                                </Show>
                                <span>
                                  {copiedKey() === key() ? "Copied" : "Copy"}
                                </span>
                              </button>
                            </Show>
                          </div>

                          <Show when={isExpanded()}>
                            <div class="hd-inline-detail">
                              <div class="hd-inline-label">Prompt</div>
                              <div class="hd-inline-prompt">
                                {row.prompt || ""}
                              </div>
                              <div class="hd-inline-label">Answer</div>
                              <div class="hd-inline-answer">
                                <RichContent
                                  text={row.response || ""}
                                  onExpand={props.onExpandBlock}
                                  onCopied={props.onCopied}
                                />
                              </div>
                            </div>
                          </Show>
                        </article>
                      );
                    }}
                  </For>
                </section>
              )}
            </For>
          </div>
        </div>
    </InspectorPanel>
  );
}
