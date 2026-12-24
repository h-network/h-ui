/* Shared 52px UnifiedHeader Toolbar for both h-agent and h-mesh Office Web modes */
import { Match, Show, Switch, type JSX } from "solid-js";
import { Monitor, Moon, Sun } from "lucide-solid";
import type { ThemeMode } from "../lib/types";

export function nextThemeMode(cur: ThemeMode): ThemeMode {
  return cur === "system" ? "dark" : cur === "dark" ? "light" : "system";
}

export function themeModeLabel(mode: ThemeMode): string {
  return mode === "system" ? "Auto" : mode === "dark" ? "Dark" : "Light";
}

export function ThemeCycleIcon(props: { mode: ThemeMode; size?: number }) {
  const sz = () => props.size || 14;
  return (
    <Switch>
      <Match when={props.mode === "dark"}>
        <Moon size={sz()} />
      </Match>
      <Match when={props.mode === "light"}>
        <Sun size={sz()} />
      </Match>
      <Match when={true}>
        <Monitor size={sz()} />
      </Match>
    </Switch>
  );
}

export interface UnifiedHeaderProps {
  class?: string;
  left: JSX.Element;
  right?: JSX.Element;
}

export function UnifiedHeader(props: UnifiedHeaderProps) {
  return (
    <header
      class={`hui-unified-header stage-header mac-unified-toolbar ${props.class || ""}`}
    >
      <div class="header-left hui-hdr-left">{props.left}</div>
      <Show when={props.right}>
        <div class="header-right hui-hdr-right">{props.right}</div>
      </Show>
    </header>
  );
}
