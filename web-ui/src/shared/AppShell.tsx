/* Shared Persistent AppShell for both h-agent and h-mesh Office Web modes */
import { Show, type JSX } from "solid-js";

export interface AppShellProps {
  id?: string;
  class?: string;
  dataProvider?: string;
  sidebarCollapsed?: boolean;
  inspectorOpen?: boolean;
  mobileBackdrop?: boolean;
  onCloseMobileBackdrop?: () => void;
  sidebar?: JSX.Element;
  stage: JSX.Element;
  inspector?: JSX.Element;
  overlays?: JSX.Element;
}

export function AppShell(props: AppShellProps) {
  return (
    <div
      id={props.id}
      class={`hui-app-shell ${props.sidebarCollapsed ? "is-sidebar-collapsed" : ""} ${props.inspectorOpen ? "is-inspector-open" : ""} ${props.class || ""}`}
      data-provider={props.dataProvider}
    >
      <Show when={props.mobileBackdrop}>
        <div
          class="overlay-backdrop mobile-panel-backdrop"
          onClick={() => props.onCloseMobileBackdrop?.()}
        />
      </Show>
      {props.sidebar}
      {props.stage}
      {props.inspector}
      {props.overlays}
    </div>
  );
}
