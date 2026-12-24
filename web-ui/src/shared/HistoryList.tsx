/* Shared Searchable HistoryList for Office Inspector History Tab */
import { For, Show, createMemo, createSignal } from "solid-js";
import { Check, Clock, Copy, RefreshCw, Search, X } from "lucide-solid";
import { copyText } from "../lib/clipboard";
import type { ExpandedBlockState } from "../lib/types";
import type { LocalChatMessage } from "../office/types";
import { Pill } from "./Pill";
import { RichContent } from "./RichContent";

export interface OfficeHistoryListProps {
  agentName: string;
  portType: string;
  source: "context" | "gateway" | null;
  messages: LocalChatMessage[];
  hasMore: boolean;
  loading: boolean;
  stale: boolean;
  onReload: () => void;
  onLoadOlder: () => void;
  onExpandBlock?: (b: ExpandedBlockState) => void;
  onCopied?: (ok: boolean) => void;
}

interface PairedExchange {
  key: string;
  prompt: string;
  response: string;
  ts: string;
  isLive: boolean;
}

function snippet(text: string, max = 120): string {
  const clean = (text || "").replace(/\s+/g, " ").trim();
  if (!clean) return "—";
  return clean.length > max ? `${clean.slice(0, max - 1)}…` : clean;
}

export function OfficeHistoryList(props: OfficeHistoryListProps) {
  const [query, setQuery] = createSignal("");
  const [expandedKey, setExpandedKey] = createSignal<string | null>(null);
  const [copiedKey, setCopiedKey] = createSignal<string | null>(null);

  const exchanges = createMemo<PairedExchange[]>(() => {
    const out: PairedExchange[] = [];
    const msgs = props.messages || [];
    let i = 0;
    while (i < msgs.length) {
      const m = msgs[i];
      if (m.role === "user") {
        const next = msgs[i + 1];
        if (next && next.role === "assistant") {
          out.push({
            key: next.id || m.id,
            prompt: m.text,
            response: next.text,
            ts: next.ts || m.ts || "",
            isLive: Boolean(next.turnId),
          });
          i += 2;
          continue;
        }
        out.push({
          key: m.id,
          prompt: m.text,
          response: "",
          ts: m.ts || "",
          isLive: true,
        });
        i += 1;
        continue;
      }
      if (m.role === "assistant") {
        out.push({
          key: m.id,
          prompt: "",
          response: m.text,
          ts: m.ts || "",
          isLive: Boolean(m.turnId),
        });
      }
      i += 1;
    }
    return out.reverse();
  });

  const filtered = createMemo(() => {
    const q = query().trim().toLowerCase();
    if (!q) return exchanges();
    return exchanges().filter(
      (ex) =>
        ex.prompt.toLowerCase().includes(q) ||
        ex.response.toLowerCase().includes(q),
    );
  });

  async function handleCopy(key: string, text: string) {
    const ok = await copyText(text);
    props.onCopied?.(ok);
    if (ok) {
      setCopiedKey(key);
      window.setTimeout(() => {
        if (copiedKey() === key) setCopiedKey(null);
      }, 1500);
    }
  }

  return (
    <div class="hui-office-history">
      <div class="hd-search-bar hui-off-hist-search">
        <Search size={13} class="hd-search-ico" />
        <input
          type="text"
          class="hd-search-input"
          placeholder="Search loaded history"
          aria-label={`Search loaded history for ${props.agentName}`}
          value={query()}
          onInput={(e) => setQuery(e.currentTarget.value)}
        />
        <Show when={query().length > 0}>
          <button
            type="button"
            class="icon-btn icon-btn-xs"
            aria-label="Clear filter"
            onClick={() => setQuery("")}
          >
            <X size={12} />
          </button>
        </Show>
      </div>

      <div class="hui-off-hist-meta">
        <span>
          {props.portType === "tmux"
            ? "Gateway memory (last 50 turns)"
            : props.source === "context"
              ? "Private pairing context"
              : "Private session history"}
        </span>
        <button
          type="button"
          class="hd-refresh-btn"
          disabled={props.loading}
          onClick={() => props.onReload()}
        >
          <RefreshCw
            size={11}
            class={props.loading ? "step-icon-spin" : undefined}
          />
          <span>Refresh</span>
        </button>
      </div>

      <Show when={props.stale}>
        <div class="off-callout-warn off-row-between">
          <span>History page shifted on server.</span>
          <button
            type="button"
            class="off-btn off-btn-xs"
            onClick={() => props.onReload()}
          >
            Reload
          </button>
        </div>
      </Show>

      <Show
        when={filtered().length > 0}
        fallback={
          <div class="hd-state-box">
            <span class="hd-empty-pill" aria-hidden="true">
              <Clock size={15} />
            </span>
            <p class="hd-state-title">
              {query().trim() ? "No matching turns" : "No history loaded yet"}
            </p>
            <p class="hd-state-msg">
              {query().trim()
                ? `No loaded exchanges with ${props.agentName} match your search.`
                : `Private exchanges with ${props.agentName} will appear here newest first.`}
            </p>
          </div>
        }
      >
        <section class="hd-date-group" aria-label="Loaded exchanges">
          <div class="hd-date-group-head">
            <span>RECENT</span>
            <span class="hd-date-count">{filtered().length}</span>
          </div>
          <div class="hd-list" role="list">
            <For each={filtered()}>
              {(ex) => {
                const isExpanded = () => expandedKey() === ex.key;
                return (
                  <article
                    class={`hd-item ${isExpanded() ? "is-expanded" : ""}`}
                    role="listitem"
                  >
                    <button
                      type="button"
                      class="hd-item-main"
                      aria-expanded={isExpanded()}
                      onClick={() =>
                        setExpandedKey(isExpanded() ? null : ex.key)
                      }
                    >
                      <div class="hd-item-meta">
                        <span class="hd-item-ts">{ex.ts || "Loaded"}</span>
                        <Pill surface="matte" tone="ok" size="xs">
                          In chat
                        </Pill>
                      </div>
                      <Show when={ex.prompt}>
                        <div class="hd-item-prompt">
                          {snippet(ex.prompt, 110)}
                        </div>
                      </Show>
                      <Show when={!isExpanded() && ex.response}>
                        <div class="hd-item-answer">
                          {snippet(ex.response, 120)}
                        </div>
                      </Show>
                    </button>

                    <Show when={isExpanded()}>
                      <div class="hd-inline-detail">
                        <Show when={ex.prompt}>
                          <div class="hd-inline-label">Prompt</div>
                          <div class="hd-inline-prompt">{ex.prompt}</div>
                        </Show>
                        <Show when={ex.response}>
                          <div class="hd-inline-label">Reply</div>
                          <div class="hd-inline-answer">
                            <RichContent
                              text={ex.response}
                              onExpand={props.onExpandBlock}
                              onCopied={props.onCopied}
                            />
                          </div>
                          <div class="hd-item-actions">
                            <button
                              type="button"
                              class="hd-act-btn"
                              onClick={() => void handleCopy(ex.key, ex.response)}
                            >
                              <Show
                                when={copiedKey() === ex.key}
                                fallback={<Copy size={11} />}
                              >
                                <Check size={11} />
                              </Show>
                              <span>
                                {copiedKey() === ex.key ? "Copied" : "Copy reply"}
                              </span>
                            </button>
                          </div>
                        </Show>
                      </div>
                    </Show>
                  </article>
                );
              }}
            </For>
          </div>
        </section>
      </Show>

      <Show when={props.hasMore}>
        <button
          type="button"
          class="btn btn-sm full-btn hd-load-btn"
          disabled={props.loading}
          onClick={() => props.onLoadOlder()}
        >
          {props.loading ? "Loading older…" : "Load older turns"}
        </button>
      </Show>
    </div>
  );
}
