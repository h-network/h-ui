/* Clean-room text-only Markdown + Code + Unified Diff renderer for Office chat */
import { For, Match, Show, Switch, createMemo, createSignal } from "solid-js";
import { copyText } from "../lib/clipboard";
import {
  parseMarkdown,
  tokenizeInline,
  parseUnifiedDiff,
  tokenizeCodeLine,
  type BlockNode,
  type DiffFileSection,
  type InlineToken,
} from "../lib/markdown";

function InlineRun(props: { text: string }) {
  const tokens = createMemo(() => tokenizeInline(props.text));
  return (
    <For each={tokens()}>
      {(tok: InlineToken) => (
        <Switch fallback={<span>{tok.type === "text" ? tok.value : ""}</span>}>
          <Match when={tok.type === "text"}>
            {tok.type === "text" ? tok.value : ""}
          </Match>
          <Match when={tok.type === "code"}>
            <code class="off-inline-code">{tok.type === "code" ? tok.value : ""}</code>
          </Match>
          <Match when={tok.type === "strong"}>
            <strong>{tok.type === "strong" ? tok.value : ""}</strong>
          </Match>
          <Match when={tok.type === "em"}>
            <em>{tok.type === "em" ? tok.value : ""}</em>
          </Match>
          <Match when={tok.type === "strike"}>
            <del>{tok.type === "strike" ? tok.value : ""}</del>
          </Match>
          <Match when={tok.type === "link"}>
            <a
              class="off-link"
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

function DiffFileCard(props: { file: DiffFileSection }) {
  const [copied, setCopied] = createSignal(false);

  async function onCopy() {
    const ok = await copyText(props.file.raw);
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    }
  }

  return (
    <div class="off-diff-card">
      <div class="off-diff-head">
        <div class="off-diff-file">
          <span>{props.file.path || "patch.diff"}</span>
          <span class="off-mpill is-neutral">diff</span>
        </div>
        <div class="off-diff-actions">
          <span class="off-mpill is-idle">+{props.file.added}</span>
          <span class="off-mpill is-failed">-{props.file.removed}</span>
          <button type="button" class="off-btn off-btn-xs" onClick={onCopy}>
            {copied() ? "Copied" : "Copy Patch"}
          </button>
        </div>
      </div>
      <div class="off-diff-lines">
        <For each={props.file.lines}>
          {(ln) => (
            <div
              class={
                "off-diff-line " +
                (ln.kind === "add"
                  ? "is-add"
                  : ln.kind === "del"
                    ? "is-del"
                    : ln.kind === "hunk"
                      ? "is-hunk"
                      : "is-ctx")
              }
            >
              <span class="off-diff-ln">{ln.oldLine ?? ""}</span>
              <span class="off-diff-ln">{ln.newLine ?? ""}</span>
              <span class="off-diff-sig">{ln.sign}</span>
              <span class="off-diff-txt">{ln.text}</span>
            </div>
          )}
        </For>
      </div>
    </div>
  );
}

function CodeCard(props: { lang: string; code: string }) {
  const [copied, setCopied] = createSignal(false);
  const diffParsed = createMemo(() =>
    props.lang.toLowerCase() === "diff" ? parseUnifiedDiff(props.code) : null,
  );
  const codeLines = createMemo(() => props.code.split("\n"));

  async function onCopy() {
    const ok = await copyText(props.code);
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    }
  }

  return (
    <Show
      when={diffParsed()}
      fallback={
        <div class="off-code-card">
          <div class="off-code-head">
            <span class="off-mono">{props.lang || "text"}</span>
            <button type="button" class="off-btn off-btn-xs" onClick={onCopy}>
              {copied() ? "Copied" : "Copy"}
            </button>
          </div>
          <pre class="off-code-pre">
            <code>
              <For each={codeLines()}>
                {(line, idx) => (
                  <>
                    <For each={tokenizeCodeLine(line, props.lang)}>
                      {(tok) => (
                        <span class={"off-tok-" + tok.kind}>{tok.text}</span>
                      )}
                    </For>
                    {idx() < codeLines().length - 1 ? "\n" : ""}
                  </>
                )}
              </For>
            </code>
          </pre>
        </div>
      }
    >
      {(parsed) => (
        <div class="off-diff-stack">
          <For each={parsed().files}>{(file) => <DiffFileCard file={file} />}</For>
        </div>
      )}
    </Show>
  );
}

export function OfficeMarkdown(props: { text: string }) {
  const blocks = createMemo(() => parseMarkdown(props.text || ""));

  return (
    <div class="off-md">
      <For each={blocks()}>
        {(block: BlockNode) => (
          <Switch>
            <Match when={block.type === "heading"}>
              <div class={"off-md-h off-md-h" + (block.type === "heading" ? block.level : 2)}>
                <InlineRun text={block.type === "heading" ? block.text : ""} />
              </div>
            </Match>
            <Match when={block.type === "paragraph"}>
              <p class="off-md-p">
                <For each={block.type === "paragraph" ? block.lines : []}>
                  {(ln, idx) => (
                    <>
                      {idx() > 0 ? <br /> : null}
                      <InlineRun text={ln} />
                    </>
                  )}
                </For>
              </p>
            </Match>
            <Match when={block.type === "blockquote"}>
              <blockquote class="off-md-quote">
                <For each={block.type === "blockquote" ? block.lines : []}>
                  {(ln) => (
                    <div>
                      <InlineRun text={ln} />
                    </div>
                  )}
                </For>
              </blockquote>
            </Match>
            <Match when={block.type === "list"}>
              <Show
                when={block.type === "list" && block.ordered}
                fallback={
                  <ul class="off-md-list">
                    <For each={block.type === "list" ? block.items : []}>
                      {(item) => (
                        <li>
                          <InlineRun text={item} />
                        </li>
                      )}
                    </For>
                  </ul>
                }
              >
                <ol class="off-md-list">
                  <For each={block.type === "list" ? block.items : []}>
                    {(item) => (
                      <li>
                        <InlineRun text={item} />
                      </li>
                    )}
                  </For>
                </ol>
              </Show>
            </Match>
            <Match when={block.type === "table"}>
              <div class="off-table-wrap">
                <table class="off-table">
                  <thead>
                    <tr>
                      <For each={block.type === "table" ? block.headers : []}>
                        {(h) => (
                          <th>
                            <InlineRun text={h} />
                          </th>
                        )}
                      </For>
                    </tr>
                  </thead>
                  <tbody>
                    <For each={block.type === "table" ? block.rows : []}>
                      {(row) => (
                        <tr>
                          <For each={row}>
                            {(cell) => (
                              <td>
                                <InlineRun text={cell} />
                              </td>
                            )}
                          </For>
                        </tr>
                      )}
                    </For>
                  </tbody>
                </table>
              </div>
            </Match>
            <Match when={block.type === "code"}>
              <CodeCard
                lang={block.type === "code" ? block.lang : ""}
                code={block.type === "code" ? block.code : ""}
              />
            </Match>
          </Switch>
        )}
      </For>
    </div>
  );
}
