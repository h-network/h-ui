/* Shared Compact Integrated Composer (single container, slim toolbar inside).
   Used identically by both h-agent web chat and h-mesh office web chat. */
import { Show, type JSX } from "solid-js";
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

  function handleSubmit(ev?: Event) {
    if (ev) ev.preventDefault();
    if (showStop()) return;
    if (!props.canSend || props.disabled || !props.value.trim()) return;
    props.onSubmit();
  }

  return (
    <footer
      class={`composer-dock is-integrated ${props.dockClass || ""}`.trim()}
    >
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
                        !props.value.trim()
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
  copy?: string;
}

export function ComposerAttachSlot(props: ComposerAttachSlotProps) {
  return (
    <div class="cq-slot">
      <button
        id="composer-attach-btn"
        type="button"
        class={`cq-chip is-icon-only ${
          props.open ? "is-open" : "is-coming-soon"
        }`}
        aria-expanded={props.open}
        aria-controls="composer-attach-popover"
        aria-label="Attach file (coming soon)"
        title="Attachments coming soon"
        onClick={() => props.onToggle()}
      >
        <Plus size={15} aria-hidden="true" />
      </button>

      <Show when={props.open}>
        <div
          id="composer-attach-popover"
          class="cq-popover cq-attach-popover"
          role="dialog"
          aria-label="Attachments coming soon"
        >
          <div class="cq-attach-head">
            <span class="cq-soon-badge">Coming soon</span>
            <strong>Attachments</strong>
          </div>
          <p class="cq-attach-copy">
            {props.copy ||
              "Attach files, screenshots, or logs right from this reserved slot once gateway uploads land."}
          </p>
        </div>
      </Show>
    </div>
  );
}
