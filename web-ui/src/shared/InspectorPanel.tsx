/* Shared Right InspectorPanel (328px desktop column / mobile sheet) */
import { For, Show, type JSX } from "solid-js";

export interface InspectorTabItem {
  id: string;
  label: string;
}

export interface InspectorPanelProps {
  id?: string;
  class?: string;
  open: boolean;
  ariaLabel?: string;
  mobileScrim?: boolean;
  showGrabber?: boolean;
  tabs?: InspectorTabItem[];
  activeTab?: string;
  onSelectTab?: (id: string) => void;
  headerLeft?: JSX.Element;
  headerRight?: JSX.Element;
  onClose?: () => void;
  children: JSX.Element;
  footer?: JSX.Element;
}

export function InspectorPanel(props: InspectorPanelProps) {
  return (
    <Show when={props.open}>
      <Show when={props.mobileScrim}>
        <div
          class="overlay-backdrop history-drawer-scrim"
          onClick={() => props.onClose?.()}
        />
      </Show>
      <aside
        id={props.id}
        class={`hui-inspector ${props.class || ""}`}
        role="complementary"
        aria-label={props.ariaLabel || "Context inspector"}
      >
        <Show when={props.showGrabber}>
          <div class="ios-sheet-grabber" aria-hidden="true" />
        </Show>

        <Show when={props.tabs || props.headerLeft || props.headerRight}>
          <header class="hui-inspector-head">
            <Show
              when={props.tabs && props.tabs.length > 0}
              fallback={props.headerLeft}
            >
              <div class="hui-insp-seg" role="tablist">
                <For each={props.tabs}>
                  {(tab) => (
                    <button
                      type="button"
                      role="tab"
                      class={`hui-insp-seg-btn ${props.activeTab === tab.id ? "is-active" : ""}`}
                      aria-selected={props.activeTab === tab.id}
                      onClick={() => props.onSelectTab?.(tab.id)}
                    >
                      {tab.label}
                    </button>
                  )}
                </For>
              </div>
            </Show>
            <Show when={props.headerRight}>
              <div class="hui-inspector-head-right">{props.headerRight}</div>
            </Show>
          </header>
        </Show>

        <div class="hui-inspector-body">{props.children}</div>

        <Show when={props.footer}>{props.footer}</Show>
      </aside>
    </Show>
  );
}
