import { For } from "solid-js";

export interface SharedToastItem {
  id: string;
  text: string;
  tone: "info" | "ok" | "warn" | "error";
}

export interface ToastStackProps {
  items: readonly SharedToastItem[];
  id?: string;
}

export function ToastStack(props: ToastStackProps) {
  return (
    <div id={props.id} class="toast-stack hui-toast-stack" aria-live="polite" role="status">
      <For each={props.items}>
        {(t) => <div class={`toast-item toast-${t.tone}`}>{t.text}</div>}
      </For>
    </div>
  );
}
