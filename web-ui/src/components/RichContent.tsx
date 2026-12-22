/* Adapted from OpenBot (PolyForm Noncommercial 1.0.0), see NOTICE */
import { For, Match, Show, Switch, createMemo, createSignal } from "solid-js";
import { Check, Copy, Maximize2 } from "lucide-solid";
import { copyText } from "../lib/clipboard";
import {
  parseMarkdown,
  parseMermaidFlowchart,
  tokenizeCodeLine,
  tokenizeInline,
  tryFormatJson,
  type BlockNode,
  type MermaidGraph,
} from "../lib/markdown";
import type { ExpandedBlockState } from "../lib/types";

interface RichContentProps {
  text: string;
  onExpand?: (block: ExpandedBlockState) => void;
  onCopied?: (ok: boolean) => void;
}

function InlineText(props: { text: string }) {
  const tokens = createMemo(() => tokenizeInline(props.text));
  return (
    <For each={tokens()}>
      {(tok) => (
        <Switch fallback={tok.type === "text" ? tok.value : ""}>
          <Match when={tok.type === "code"}>
            <code class="inline-code">{tok.type === "code" ? tok.value : ""}</code>
          </Match>
          <Match when={tok.type === "strong"}>
            <strong>{tok.type === "strong" ? tok.value : ""}</strong>
          </Match>
          <Match when={tok.type === "em"}>
            <em>{tok.type === "em" ? tok.value : ""}</em>
          </Match>
          <Match when={tok.type === "strike"}>
            <s>{tok.type === "strike" ? tok.value : ""}</s>
          </Match>
          <Match when={tok.type === "link"}>
            <a
              class="md-link"
              href={tok.type === "link" ? tok.href : "#"}
              target="_blank"
              rel="noopener noreferrer"
            >
              {tok.type === "link" ? tok.label : ""}
            </a>
          </Match>
        </Switch>
      )}
    </For>
  );
}

export function MermaidSvgView(props: { graph: MermaidGraph }) {
  const layout = createMemo(() => {
    const g = props.graph;
    const isLR = g.direction === "LR";
    const nodeW = 160;
    const nodeH = 44;
    const gap = 58;
    const pad = 22;

    const coords = new Map<string, { x: number; y: number }>();
    g.nodes.forEach((n, idx) => {
      if (isLR) {
        coords.set(n.id, { x: pad + idx * (nodeW + gap), y: pad + 18 });
      } else {
        coords.set(n.id, { x: pad + 40, y: pad + idx * (nodeH + 42) });
      }
    });

    const width = isLR
      ? pad * 2 + g.nodes.length * nodeW + Math.max(0, g.nodes.length - 1) * gap
      : pad * 2 + nodeW + 80;
    const height = isLR
      ? pad * 2 + nodeH + 36
      : pad * 2 + g.nodes.length * nodeH + Math.max(0, g.nodes.length - 1) * 42;

    return { coords, width, height, nodeW, nodeH, isLR };
  });

  return (
    <div class="mermaid-stage">
      <svg
        class="mermaid-svg"
        viewBox={`0 0 ${layout().width} ${layout().height}`}
        role="img"
        aria-label="Flowchart diagram"
      >
        <defs>
          <marker
            id="h-mermaid-arrow"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 1 1 L 9 5 L 1 9 z" class="mermaid-arrow" />
          </marker>
        </defs>
        <For each={props.graph.edges}>
          {(edge) => {
            const from = () => layout().coords.get(edge.from);
            const to = () => layout().coords.get(edge.to);
            const pathD = () => {
              const a = from();
              const b = to();
              if (!a || !b) return "";
              const { nodeW, nodeH, isLR } = layout();
              if (isLR) {
                return `M ${a.x + nodeW} ${a.y + nodeH / 2} L ${b.x - 4} ${b.y + nodeH / 2}`;
              }
              return `M ${a.x + nodeW / 2} ${a.y + nodeH} L ${b.x + nodeW / 2} ${b.y - 4}`;
            };
            return (
              <path
                d={pathD()}
                class="mermaid-edge"
                marker-end="url(#h-mermaid-arrow)"
              />
            );
          }}
        </For>
        <For each={props.graph.nodes}>
          {(node) => {
            const pos = () => layout().coords.get(node.id) || { x: 0, y: 0 };
            const { nodeW, nodeH } = layout();
            return (
              <g>
                <Show
                  when={node.shape === "circle"}
                  fallback={
                    <rect
                      x={pos().x}
                      y={pos().y}
                      width={nodeW}
                      height={nodeH}
                      rx={node.shape === "round" ? 22 : 10}
                      class="mermaid-node-box"
                    />
                  }
                >
                  <rect
                    x={pos().x}
                    y={pos().y - 4}
                    width={nodeW}
                    height={nodeH + 8}
                    rx={26}
                    class="mermaid-node-milestone"
                  />
                </Show>
                <text
                  x={pos().x + nodeW / 2}
                  y={pos().y + nodeH / 2 + 4}
                  text-anchor="middle"
                  class="mermaid-node-text"
                >
                  {node.label}
                </text>
              </g>
            );
          }}
        </For>
      </svg>
    </div>
  );
}

export function HighlightedCode(props: { code: string; lang: string; wrapped?: boolean }) {
  const lines = createMemo(() => props.code.split("\n"));
  return (
    <pre class={`rich-pre ${props.wrapped ? "is-wrapped" : ""}`}>
      <code>
        <For each={lines()}>
          {(line, idx) => (
            <span class="code-line">
              <Show when={props.wrapped}>
                <span class="code-ln" aria-hidden="true">
                  {idx() + 1}
                </span>
              </Show>
              <span class="code-line-body">
                <For each={tokenizeCodeLine(line, props.lang)}>
                  {(t) =>
                    t.kind === "plain" ? (
                      t.text
                    ) : (
                      <span class={`tok-${t.kind}`}>{t.text}</span>
                    )
                  }
                </For>
                {"\n"}
              </span>
            </span>
          )}
        </For>
      </code>
    </pre>
  );
}

export function TablePreview(props: { headers: string[]; rows: string[][] }) {
  return (
    <div class="table-scroll">
      <table class="md-table">
        <thead>
          <tr>
            <For each={props.headers}>
              {(h) => (
                <th>
                  <InlineText text={h} />
                </th>
              )}
            </For>
          </tr>
        </thead>
        <tbody>
          <For each={props.rows}>
            {(row) => (
              <tr>
                <For each={row}>
                  {(cell) => {
                    const trimmed = cell.trim();
                    const isOk = trimmed === "✓" || trimmed.toLowerCase() === "pass" || trimmed.toLowerCase() === "ready";
                    return (
                      <td class={isOk ? "cell-ok" : undefined}>
                        <InlineText text={cell} />
                      </td>
                    );
                  }}
                </For>
              </tr>
            )}
          </For>
        </tbody>
      </table>
    </div>
  );
}

function RichTableBlock(props: {
  headers: string[];
  rows: string[][];
  raw: string;
  onExpand?: (b: ExpandedBlockState) => void;
  onCopied?: (ok: boolean) => void;
}) {
  const [mode, setMode] = createSignal<"preview" | "code">("preview");
  const [copied, setCopied] = createSignal(false);

  async function handleCopy() {
    const ok = await copyText(props.raw);
    setCopied(ok);
    props.onCopied?.(ok);
    window.setTimeout(() => setCopied(false), 1500);
  }

  return (
    <section class="rich-block" data-kind="table">
      <div class="rich-toolbar">
        <div class="rich-toolbar-left">
          <span class="rich-badge">table</span>
          <span class="rich-meta">
            {props.rows.length} {props.rows.length === 1 ? "row" : "rows"}
          </span>
        </div>
        <div class="rich-toolbar-right">
          <div class="seg-toggle" role="group" aria-label="Table view mode">
            <button
              type="button"
              class={`seg-btn ${mode() === "preview" ? "is-active" : ""}`}
              aria-pressed={mode() === "preview"}
              onClick={() => setMode("preview")}
            >
              Preview
            </button>
            <button
              type="button"
              class={`seg-btn ${mode() === "code" ? "is-active" : ""}`}
              aria-pressed={mode() === "code"}
              onClick={() => setMode("code")}
            >
              Code
            </button>
          </div>
          <button type="button" class="rich-tool-btn" onClick={handleCopy}>
            <Show when={copied()} fallback={<Copy size={13} />}>
              <Check size={13} />
            </Show>
            <span>{copied() ? "Copied" : "Copy"}</span>
          </button>
          <Show when={props.onExpand}>
            <button
              type="button"
              class="rich-tool-btn"
              onClick={() =>
                props.onExpand?.({
                  kind: "table",
                  title: "Table",
                  lang: "markdown",
                  raw: props.raw,
                  tableHeaders: props.headers,
                  tableRows: props.rows,
                })
              }
            >
              <Maximize2 size={13} />
              <span>Expand</span>
            </button>
          </Show>
        </div>
      </div>

      <Show
        when={mode() === "preview"}
        fallback={<HighlightedCode code={props.raw} lang="markdown" />}
      >
        <TablePreview headers={props.headers} rows={props.rows} />
      </Show>
    </section>
  );
}

function RichCodeBlock(props: {
  lang: string;
  code: string;
  onExpand?: (b: ExpandedBlockState) => void;
  onCopied?: (ok: boolean) => void;
}) {
  const mermaidGraph = createMemo(() =>
    props.lang === "mermaid" ? parseMermaidFlowchart(props.code) : null,
  );
  const formattedJson = createMemo(() =>
    props.lang === "json" ? tryFormatJson(props.code) : null,
  );
  const [mode, setMode] = createSignal<"preview" | "code">(
    props.lang === "mermaid" ? "preview" : "code",
  );
  const [copied, setCopied] = createSignal(false);

  async function handleCopy() {
    const ok = await copyText(props.code);
    setCopied(ok);
    props.onCopied?.(ok);
    window.setTimeout(() => setCopied(false), 1500);
  }

  return (
    <section class="rich-block" data-kind={mermaidGraph() ? "mermaid" : "code"}>
      <div class="rich-toolbar">
        <div class="rich-toolbar-left">
          <span class="rich-badge">{props.lang || "code"}</span>
        </div>
        <div class="rich-toolbar-right">
          <div class="seg-toggle" role="group" aria-label="Code view mode">
            <button
              type="button"
              class={`seg-btn ${mode() === "preview" ? "is-active" : ""}`}
              aria-pressed={mode() === "preview"}
              onClick={() => setMode("preview")}
            >
              Preview
            </button>
            <button
              type="button"
              class={`seg-btn ${mode() === "code" ? "is-active" : ""}`}
              aria-pressed={mode() === "code"}
              onClick={() => setMode("code")}
            >
              Code
            </button>
          </div>
          <button type="button" class="rich-tool-btn" onClick={handleCopy}>
            <Show when={copied()} fallback={<Copy size={13} />}>
              <Check size={13} />
            </Show>
            <span>{copied() ? "Copied" : "Copy"}</span>
          </button>
          <Show when={props.onExpand}>
            <button
              type="button"
              class="rich-tool-btn"
              onClick={() =>
                props.onExpand?.({
                  kind: mermaidGraph() ? "mermaid" : "code",
                  title: props.lang || "Code",
                  lang: props.lang || "code",
                  raw: props.code,
                })
              }
            >
              <Maximize2 size={13} />
              <span>Expand</span>
            </button>
          </Show>
        </div>
      </div>

      <Show
        when={mode() === "preview"}
        fallback={<HighlightedCode code={props.code} lang={props.lang} />}
      >
        <Show
          when={mermaidGraph()}
          fallback={
            <Show
              when={props.lang === "md" || props.lang === "markdown"}
              fallback={
                <HighlightedCode
                  code={formattedJson() || props.code}
                  lang={props.lang}
                  wrapped={true}
                />
              }
            >
              <div class="md-nested-preview">
                <RichContent text={props.code} />
              </div>
            </Show>
          }
        >
          {(g) => <MermaidSvgView graph={g()} />}
        </Show>
      </Show>
    </section>
  );
}

export function RichContent(props: RichContentProps) {
  const blocks = createMemo<BlockNode[]>(() => parseMarkdown(props.text));

  return (
    <div class="md-content">
      <For each={blocks()}>
        {(block) => (
          <Switch>
            <Match when={block.type === "heading"}>
              {(() => {
                if (block.type !== "heading") return null;
                if (block.level === 1) {
                  return (
                    <h2 class="md-h1">
                      <InlineText text={block.text} />
                    </h2>
                  );
                }
                if (block.level === 2) {
                  return (
                    <h3 class="md-h2">
                      <InlineText text={block.text} />
                    </h3>
                  );
                }
                return (
                  <h4 class="md-h3">
                    <InlineText text={block.text} />
                  </h4>
                );
              })()}
            </Match>

            <Match when={block.type === "paragraph"}>
              <p class="md-p">
                <For each={block.type === "paragraph" ? block.lines : []}>
                  {(line, idx) => (
                    <>
                      <Show when={idx() > 0}>
                        <br />
                      </Show>
                      <InlineText text={line} />
                    </>
                  )}
                </For>
              </p>
            </Match>

            <Match when={block.type === "blockquote"}>
              <blockquote class="md-quote">
                <For each={block.type === "blockquote" ? block.lines : []}>
                  {(line, idx) => (
                    <>
                      <Show when={idx() > 0}>
                        <br />
                      </Show>
                      <InlineText text={line} />
                    </>
                  )}
                </For>
              </blockquote>
            </Match>

            <Match when={block.type === "list"}>
              <Show
                when={block.type === "list" && block.ordered}
                fallback={
                  <ul class="md-list">
                    <For each={block.type === "list" ? block.items : []}>
                      {(item) => (
                        <li>
                          <InlineText text={item} />
                        </li>
                      )}
                    </For>
                  </ul>
                }
              >
                <ol class="md-list">
                  <For each={block.type === "list" ? block.items : []}>
                    {(item) => (
                      <li>
                        <InlineText text={item} />
                      </li>
                    )}
                  </For>
                </ol>
              </Show>
            </Match>

            <Match when={block.type === "table"}>
              {block.type === "table" && (
                <RichTableBlock
                  headers={block.headers}
                  rows={block.rows}
                  raw={block.raw}
                  onExpand={props.onExpand}
                  onCopied={props.onCopied}
                />
              )}
            </Match>

            <Match when={block.type === "code"}>
              {block.type === "code" && (
                <RichCodeBlock
                  lang={block.lang}
                  code={block.code}
                  onExpand={props.onExpand}
                  onCopied={props.onCopied}
                />
              )}
            </Match>
          </Switch>
        )}
      </For>
    </div>
  );
}
