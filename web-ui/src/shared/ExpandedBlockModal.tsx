/* Shared Expanded Rich Block Lightbox (Mermaid, Table, Unified Diff, Code) */
import { Show, createEffect, createSignal, onCleanup } from "solid-js";
import { Copy, X } from "lucide-solid";
import { copyText } from "../lib/clipboard";
import { parseMermaidFlowchart, parseUnifiedDiff } from "../lib/markdown";
import type { ExpandedBlockState } from "../lib/types";
import {
  HighlightedCode,
  MermaidSvgView,
  TablePreview,
  UnifiedDiffPreview,
} from "./RichContent";

export interface ExpandedBlockModalProps {
  block: ExpandedBlockState | null;
  onClose: () => void;
  onCopied?: (ok: boolean) => void;
}

export function ExpandedBlockModal(props: ExpandedBlockModalProps) {
  const [mode, setMode] = createSignal<"preview" | "code">("preview");

  createEffect(() => {
    const blk = props.block;
    if (!blk) return;
    setMode(
      blk.kind === "code" && blk.lang !== "diff" && blk.lang !== "patch"
        ? "code"
        : "preview",
    );
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        props.onClose();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    onCleanup(() => document.removeEventListener("keydown", onKeyDown));
  });

  return (
    <Show when={props.block}>
      {(blk) => {
        const graph = () =>
          blk().kind === "mermaid" ? parseMermaidFlowchart(blk().raw) : null;
        const diffObj = () =>
          blk().lang === "diff" || blk().lang === "patch"
            ? parseUnifiedDiff(blk().raw)
            : null;
        return (
          <>
            <div class="overlay-backdrop" onClick={() => props.onClose()} />
            <div
              class="expand-dialog"
              role="dialog"
              aria-modal="true"
              aria-label={`${blk().title} expanded view`}
            >
              <div class="expand-dialog-head">
                <div class="expand-dialog-title-group">
                  <span class="rich-badge">{blk().title}</span>
                  <div class="seg-toggle" role="group">
                    <button
                      type="button"
                      class={`seg-btn ${mode() === "preview" ? "is-active" : ""}`}
                      onClick={() => setMode("preview")}
                    >
                      Preview
                    </button>
                    <button
                      type="button"
                      class={`seg-btn ${mode() === "code" ? "is-active" : ""}`}
                      onClick={() => setMode("code")}
                    >
                      Code
                    </button>
                  </div>
                </div>
                <div class="expand-dialog-actions">
                  <button
                    type="button"
                    class="btn btn-sm"
                    onClick={async () => {
                      const ok = await copyText(blk().raw);
                      props.onCopied?.(ok);
                    }}
                  >
                    <Copy size={13} />
                    <span>Copy</span>
                  </button>
                  <button
                    type="button"
                    class="icon-btn"
                    aria-label="Close expanded view"
                    onClick={() => props.onClose()}
                  >
                    <X size={16} />
                  </button>
                </div>
              </div>
              <div class="expand-dialog-body">
                <Show
                  when={mode() === "preview"}
                  fallback={
                    <HighlightedCode
                      code={blk().raw}
                      lang={blk().lang}
                      wrapped={true}
                    />
                  }
                >
                  <Show
                    when={blk().kind === "table" && blk().tableHeaders}
                    fallback={
                      <Show
                        when={graph()}
                        fallback={
                          <Show
                            when={diffObj()}
                            fallback={
                              <HighlightedCode
                                code={blk().raw}
                                lang={blk().lang}
                                wrapped={true}
                              />
                            }
                          >
                            {(d) => <UnifiedDiffPreview diff={d()} />}
                          </Show>
                        }
                      >
                        {(g) => <MermaidSvgView graph={g()} />}
                      </Show>
                    }
                  >
                    <TablePreview
                      headers={blk().tableHeaders!}
                      rows={blk().tableRows || []}
                    />
                  </Show>
                </Show>
              </div>
            </div>
          </>
        );
      }}
    </Show>
  );
}
