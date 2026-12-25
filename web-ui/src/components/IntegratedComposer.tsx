/* Shared Compact Integrated Composer (single container, slim toolbar inside).
   Used identically by both h-agent web chat and h-mesh office web chat. */
import { For, Show, type JSX } from "solid-js";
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
  sendDisabledReason?: string;
  stagedTray?: JSX.Element;
  onPasteFiles?: (files: File[]) => void;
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
  const showStop = () =>
    Boolean(props.working && props.canStop !== false && props.onStop);
  const canSubmit = () => Boolean(props.canSend && !props.disabled
    && (props.value.trim() || props.hasAttachments));
  const disabledReason = () => props.sendDisabledReason
    || (props.disabled ? "The session is unavailable."
      : !props.canSend ? "Wait for the connection or current run to finish."
        : "Enter a message or attach a file.");

  function handleSubmit(ev?: Event) {
    if (ev) ev.preventDefault();
    if (showStop()) return;
    if (!canSubmit()) return;
    props.onSubmit();
  }

  return (
    <footer class={`composer-dock is-integrated ${props.dockClass || ""}`.trim()}>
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
              class="composer-staged-slot"
              aria-live="polite"
            >
              {props.stagedTray}
            </div>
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
                onPaste={(event) => {
                  const files = Array.from(event.clipboardData?.files || []);
                  if (files.length && props.onPasteFiles) {
                    event.preventDefault();
                    props.onPasteFiles(files);
                  }
                }}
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
                      aria-label={canSubmit() ? "Send message" : `Send disabled. ${disabledReason()}`}
                      title={canSubmit() ? "Send message (Enter · Shift+Enter newline)" : disabledReason()}
                      aria-describedby={!canSubmit() ? "send-disabled-reason" : undefined}
                      disabled={
                        !canSubmit()
                      }
                    >
                      <ArrowUp size={17} aria-hidden="true" />
                    </button>
                  </Show>
                  <span id="send-disabled-reason" class="sr-only">{disabledReason()}</span>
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
  progress?: number;
  submitted?: boolean;
}

export function ComposerStagedTray(props: {
  staged: StagedUpload[];
  maxPerRun: number;
  onRemove: (id: string) => void;
  onRetry: (id: string) => void;
}) {
  const size = (n: number) => n < 1024 ? `${n} B` : n < 1024 * 1024
    ? `${(n / 1024).toFixed(1)} KiB` : `${(n / (1024 * 1024)).toFixed(1)} MiB`;
  return (
    <Show when={props.staged.length > 0}>
      <div class="composer-staged-tray">
        <div class="composer-staged-items">
          <For each={props.staged}>{(item) => <div class={`composer-staged-item is-${item.status}`}>
            <Show when={item.previewUrl} fallback={<span class="cq-attach-type" aria-hidden="true">{item.mimeType.includes("pdf") ? "PDF" : "FILE"}</span>}>
              <img class="cq-attach-thumb" src={item.previewUrl} alt="" />
            </Show>
            <span class="cq-attach-info"><strong>{item.filename}</strong><small>{size(item.sizeBytes)} · {item.status === "uploading" ? `Uploading ${Math.round(item.progress || 0)}%` : item.status === "error" ? item.error || "Upload failed" : "Ready"}</small>
              <Show when={item.status === "uploading"}><progress class="cq-upload-progress" max="100" value={item.progress || 0} aria-label={`Uploading ${item.filename}: ${Math.round(item.progress || 0)} percent`} /></Show>
            </span>
            <Show when={item.status === "error" && item.retryable}>
              <button type="button" class="cq-attach-retry" aria-label={`Retry uploading ${item.filename}`}
                onClick={() => props.onRetry(item.id)}>Retry</button>
            </Show>
            <button type="button" class="cq-attach-remove" aria-label={`Remove ${item.filename}`} title={`Remove ${item.filename}`} onClick={() => props.onRemove(item.id)}>×</button>
          </div>}</For>
        </div>
        <div class="composer-staged-status">
          <span>{props.staged.length} / {props.maxPerRun} files staged · Send unlocks once uploads finish</span>
          <span>Pending upload expires in 15 min</span>
        </div>
      </div>
    </Show>
  );
}

export function ComposerAttachSlot(props: ComposerAttachSlotProps) {
  let picker: HTMLInputElement | undefined;
  const staged = () => props.staged || [];
  const maxPerRun = () => props.maxPerRun || 4;
  const maxBytes = () => props.maxBytes || 10 * 1024 * 1024;
  const limitsLabel = `${maxPerRun()} files, ${Math.ceil(maxBytes() / (1024 * 1024))} MiB each`;
  return (
    <div class="cq-slot">
      <button
        id="composer-attach-btn"
        type="button"
        class={`cq-chip is-icon-only ${props.open ? "is-open" : !props.onPick ? "is-coming-soon" : ""}`}
        aria-expanded={props.open}
        aria-controls="composer-attach-popover"
        aria-label={props.onPick ? `Attach files, up to ${limitsLabel}` : "Attachments coming soon"}
        title={props.onPick ? `Attach files, up to ${limitsLabel}` : "Attachments coming soon"}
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
            <Show when={props.onPick}><span class="cq-soon-badge">max {maxPerRun()}</span></Show>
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
            }}><strong>Photos</strong><small>PNG, JPEG, WebP, GIF</small></button>
            <button type="button" class="cq-attach-pick" disabled={props.disabled || staged().length >= maxPerRun()} onClick={() => {
              if (picker) picker.accept = "";
              picker?.click();
            }}><strong>Files</strong><small>PDF, CSV, code, logs, archives</small></button>
          </div>
          <p class="cq-attach-copy">Max {maxPerRun()} · ≤{Math.ceil(maxBytes() / (1024 * 1024))} MiB</p>
          </>
          }>
            <p class="cq-attach-copy">{props.copy || "Attachments are not enabled for this connection."}</p>
          </Show>
        </div>
      </Show>
    </div>
  );
}
