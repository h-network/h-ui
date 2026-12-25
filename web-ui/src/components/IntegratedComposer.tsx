/* Shared Compact Integrated Composer (single container, slim toolbar inside).
   Used identically by both h-agent web chat and h-mesh office web chat. */
import { For, Show, createSignal, type JSX } from "solid-js";
import { ArrowUp, Plus, Square } from "lucide-solid";

export interface IntegratedComposerProps {
  value: string;
  onInput: (value: string) => void;
  onSubmit: () => void;
  textareaRef?: (el: HTMLTextAreaElement) => void;
  placeholder: string;
  ariaLabel?: string;
  shellId?: string;
  formId?: string;
  inputId?: string;
  disabled?: boolean;
  working?: boolean;
  stopping?: boolean;
  canSend: boolean;
  hasAttachments?: boolean;
  onDropFiles?: (files: File[]) => void;
  canStop?: boolean;
  onStop?: () => void;
  hasProgressStrip?: boolean;
  progressStrip?: JSX.Element;
  leadingControls?: JSX.Element;
  trailingControls?: JSX.Element;
  dockClass?: string;
  measureClass?: string;
}

export function IntegratedComposer(props: IntegratedComposerProps) {
  const [dragOver, setDragOver] = createSignal(false);
  const showStop = () =>
    Boolean(props.working && props.canStop !== false && props.onStop);

  function handleSubmit(ev?: Event) {
    if (ev) ev.preventDefault();
    if (showStop()) return;
    if (!props.canSend || props.disabled || (!props.value.trim() && !props.hasAttachments)) return;
    props.onSubmit();
  }

  return (
    <footer
      class={`composer-dock is-integrated ${props.dockClass || ""}`.trim()}
      onDragOver={(event) => {
        if (!props.onDropFiles || props.disabled || !event.dataTransfer?.types.includes("Files")) return;
        event.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={(event) => {
        if (event.currentTarget === event.target) setDragOver(false);
      }}
      onDrop={(event) => {
        if (!props.onDropFiles || props.disabled) return;
        event.preventDefault();
        setDragOver(false);
        const files = Array.from(event.dataTransfer?.files || []);
        if (files.length) props.onDropFiles(files);
      }}
    >
      <Show when={dragOver()}><div class="attachment-dropzone" aria-live="polite">Drop files to attach</div></Show>
      <div class={`composer-measure ${props.measureClass || ""}`.trim()}>
        <div
          id={props.shellId}
          class={`composer-integrated-shell ${
            props.hasProgressStrip ? "has-progress-strip" : ""
          }`.trim()}
        >
          <Show when={props.hasProgressStrip}>{props.progressStrip}</Show>

          <form
            id={props.formId}
            class="composer-capsule"
            onSubmit={handleSubmit}
          >
            <div
              class="composer-input-grow"
              data-replicated-value={props.value}
            >
              <textarea
                id={props.inputId}
                ref={props.textareaRef}
                class="composer-input"
                rows={1}
                placeholder={props.placeholder}
                aria-label={props.ariaLabel || "Message prompt"}
                disabled={props.disabled}
                value={props.value}
                onInput={(e) => props.onInput(e.currentTarget.value)}
                onKeyDown={(ev) => {
                  const isCoarse =
                    window.matchMedia &&
                    window.matchMedia("(pointer: coarse)").matches;
                  if (ev.key === "Enter" && !ev.shiftKey && !isCoarse) {
                    ev.preventDefault();
                    handleSubmit();
                  }
                }}
              />
            </div>

            <div class="composer-toolbar-row">
              <div
                id="composer-quick-row"
                class="composer-quick-row"
                role="toolbar"
                aria-label="Composer controls"
              >
                {props.leadingControls}

                <div class="cq-spacer" />

                <div class="cq-trailing-group">
                  {props.trailingControls}

                  <Show
                    when={!showStop()}
                    fallback={
                      <button
                        id="stop-btn"
                        type="button"
                        class="composer-stop-btn"
                        aria-label={
                          props.stopping
                            ? "Stopping current run"
                            : "Stop current run"
                        }
                        title={
                          props.stopping
                            ? "Stopping…"
                            : "Stop current run (Esc)"
                        }
                        disabled={Boolean(props.stopping)}
                        onClick={() => props.onStop?.()}
                      >
                        <Square size={13} aria-hidden="true" />
                      </button>
                    }
                  >
                    <button
                      id="send-btn"
                      type="submit"
                      class="composer-send-btn"
                      aria-label="Send message"
                      title="Send message (Enter · Shift+Enter newline)"
                      disabled={
                        !props.canSend ||
                        Boolean(props.disabled) ||
                        (!props.value.trim() && !props.hasAttachments)
                      }
                    >
                      <ArrowUp size={17} aria-hidden="true" />
                    </button>
                  </Show>
                </div>
              </div>
            </div>
          </form>
        </div>
      </div>
    </footer>
  );
}

export interface ComposerAttachSlotProps {
  open: boolean;
  onToggle: () => void;
  staged?: StagedUpload[];
  maxBytes?: number;
  maxPerRun?: number;
  copy?: string;
  disabled?: boolean;
  onPick?: (files: File[]) => void;
  onRemove?: (id: string) => void;
  onRetry?: (id: string) => void;
}

export interface StagedUpload {
  id: string;
  filename: string;
  mimeType: string;
  sizeBytes: number;
  status: "uploading" | "ready" | "error";
  attachmentId?: string;
  previewUrl?: string;
  error?: string;
  retryable?: boolean;
}

export function ComposerAttachSlot(props: ComposerAttachSlotProps) {
  let picker: HTMLInputElement | undefined;
  const staged = () => props.staged || [];
  const ready = () => staged().filter((item) => item.status === "ready").length;
  const maxPerRun = () => props.maxPerRun || 4;
  const maxBytes = () => props.maxBytes || 10 * 1024 * 1024;
  const pending = () => staged().some((item) => item.status === "uploading");
  return (
    <div class="cq-slot">
      <button
        id="composer-attach-btn"
        type="button"
        class={`cq-chip is-icon-only ${props.open ? "is-open" : !props.onPick ? "is-coming-soon" : ""}`}
        aria-expanded={props.open}
        aria-controls="composer-attach-popover"
        aria-label={props.onPick ? "Attach files" : "Attachments coming soon"}
        title={props.onPick ? "Attach files" : "Attachments coming soon"}
        disabled={props.disabled}
        onClick={() => props.onToggle()}
      >
        <Plus size={15} aria-hidden="true" />
      </button>

      <Show when={props.open}>
        <div
          id="composer-attach-popover"
          class="cq-popover cq-attach-popover"
          role="dialog"
          aria-label="Attachments"
        >
          <div class="cq-attach-head">
            <strong>Attachments</strong>
            <Show when={props.onPick}><span class="cq-soon-badge">{ready()} / {maxPerRun()}</span></Show>
          </div>
          <Show when={!props.onPick} fallback={
          <>
          <input ref={picker} class="sr-only" type="file" multiple onChange={(event) => {
            const files = Array.from(event.currentTarget.files || []);
            event.currentTarget.value = "";
            if (files.length) props.onPick?.(files);
          }} />
          <div class="cq-attach-actions">
            <button type="button" class="cq-attach-pick" disabled={props.disabled || staged().length >= maxPerRun()} onClick={() => {
              if (picker) picker.accept = "image/png,image/jpeg,image/webp,image/gif";
              picker?.click();
            }}>Photos</button>
            <button type="button" class="cq-attach-pick" disabled={props.disabled || staged().length >= maxPerRun()} onClick={() => {
              if (picker) picker.accept = "";
              picker?.click();
            }}>Files</button>
          </div>
          <p class="cq-attach-copy">Up to {maxPerRun()} files · {Math.ceil(maxBytes() / (1024 * 1024))} MiB each</p>
          <Show when={staged().length > 0}>
            <div class="cq-attach-list" aria-live="polite">
              <For each={staged()}>{(item) => <div class={`cq-attach-item is-${item.status}`}>
                <Show when={item.previewUrl} fallback={<span class="cq-attach-type" aria-hidden="true">{item.mimeType.includes("pdf") ? "PDF" : "FILE"}</span>}>
                  <img class="cq-attach-thumb" src={item.previewUrl} alt="" />
                </Show>
                <span class="cq-attach-info"><strong>{item.filename}</strong><small>{(item.sizeBytes / (1024 * 1024)).toFixed(2)} MiB · {item.status === "uploading" ? "Uploading…" : item.status === "error" ? item.error || "Upload failed" : "Ready"}</small></span>
                <Show when={item.status === "error" && item.retryable}>
                  <button type="button" class="cq-attach-retry" onClick={() => props.onRetry?.(item.id)}>Retry</button>
                </Show>
                <button type="button" class="cq-attach-remove" aria-label={`Remove ${item.filename}`} onClick={() => props.onRemove?.(item.id)}>×</button>
              </div>}</For>
            </div>
          </Show>
          <div class="cq-attach-foot">{pending() ? "Send unlocks when uploads finish" : "Uploads expire in 15 minutes"}</div>
          </>
          }>
            <p class="cq-attach-copy">{props.copy || "Attachments are not enabled for this connection."}</p>
          </Show>
        </div>
      </Show>
    </div>
  );
}
