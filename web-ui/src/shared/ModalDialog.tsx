import { Show, onCleanup, onMount, type JSX } from "solid-js";
import { Pill, type PillTone } from "./Pill";

export interface ModalDialogProps {
  title: string;
  badge?: string;
  badgeTone?: PillTone;
  ariaLabel?: string;
  onClose: () => void;
  footer?: JSX.Element;
  children: JSX.Element;
}

export function ModalDialog(props: ModalDialogProps) {
  let cardRef: HTMLDivElement | undefined;

  onMount(() => {
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        ev.stopPropagation();
        props.onClose();
      }
    };
    document.addEventListener("keydown", onKeyDown, true);
    queueMicrotask(() => cardRef?.focus());
    onCleanup(() => {
      document.removeEventListener("keydown", onKeyDown, true);
    });
  });

  return (
    <div
      class="hui-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={props.ariaLabel || props.title}
      onClick={(ev) => {
        if (ev.target === ev.currentTarget) props.onClose();
      }}
    >
      <div ref={cardRef} class="hui-modal-card" tabIndex={-1}>
        <div class="hui-modal-head">
          <div class="hui-modal-title">{props.title}</div>
          <Show when={props.badge}>
            <Pill surface="matte" tone={props.badgeTone || "neutral"} size="sm">
              {props.badge}
            </Pill>
          </Show>
        </div>
        <div class="hui-modal-body">{props.children}</div>
        <Show when={props.footer}>
          <div class="hui-modal-foot">{props.footer}</div>
        </Show>
      </div>
    </div>
  );
}
