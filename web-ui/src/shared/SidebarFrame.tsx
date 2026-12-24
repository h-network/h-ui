/* Shared Translucent SidebarFrame for both h-agent and h-mesh Office Web modes */
import { Show, type JSX } from "solid-js";
import { Command, PanelLeft, X } from "lucide-solid";
import { HNetworkDockGlyph, HNetworkPillLogo } from "../components/BrandMarks";
import type { ThemeMode } from "../lib/types";
import { ThemeCycleIcon, themeModeLabel } from "./UnifiedHeader";

export interface SidebarFrameProps {
  id?: string;
  class?: string;
  ariaLabel?: string;
  collapsed?: boolean;
  mobileOpen?: boolean;
  showGrabber?: boolean;
  themeMode?: ThemeMode;
  onCycleTheme?: () => void;
  onToggleCollapse?: () => void;
  onCloseMobile?: () => void;
  onOpenPalette: () => void;
  children: JSX.Element;
}

export function SidebarFrame(props: SidebarFrameProps) {
  return (
    <aside
      id={props.id}
      class={`hui-sidebar context-panel mac-left-sidebar ${props.mobileOpen ? "is-mobile-open" : ""} ${props.collapsed ? "is-collapsed" : ""} ${props.class || ""}`}
      aria-hidden={props.collapsed && !props.mobileOpen ? "true" : undefined}
      aria-label={props.ariaLabel || "Workspace navigation and controls"}
    >
      <Show when={props.showGrabber}>
        <div class="ios-sheet-grabber" aria-hidden="true" />
      </Show>

      {/* Unified Top Chrome: standalone H mark + Collapse toggle (no 'h-ui' text) */}
      <div class="sidebar-top-chrome">
        <div class="sidebar-brand-mini" aria-label="H-Network">
          <HNetworkDockGlyph />
        </div>
        <div class="sidebar-top-actions">
          <Show when={props.onToggleCollapse}>
            <button
              type="button"
              class="icon-btn icon-btn-xs desktop-sidebar-toggle"
              aria-label="Collapse sidebar"
              title="Collapse sidebar"
              onClick={() => props.onToggleCollapse?.()}
            >
              <PanelLeft size={15} />
            </button>
          </Show>
          <Show when={props.onCloseMobile}>
            <button
              type="button"
              class="icon-btn icon-btn-xs mobile-close-btn"
              aria-label="Close session panel"
              onClick={() => props.onCloseMobile?.()}
            >
              <X size={15} />
            </button>
          </Show>
        </div>
      </div>

      {/* Mode-Specific Scrollable Body */}
      <div class="panel-scroll">{props.children}</div>

      {/* Shared Footer: H-NETWORK Pill Wordmark + Commands + Compact Theme Cycle */}
      <div class="sidebar-bottom-bar">
        <HNetworkPillLogo class="sidebar-hnet-logo" />
        <div class="hui-sidebar-footer-actions">
          <button
            type="button"
            class="sidebar-cmd-btn"
            title="Command palette (Ctrl/Cmd+K)"
            onClick={() => props.onOpenPalette()}
          >
            <Command size={12} />
            <span>Commands</span>
          </button>
          <Show when={props.onCycleTheme && props.themeMode}>
            <button
              type="button"
              class="sidebar-theme-btn"
              aria-label={`Color theme: ${themeModeLabel(props.themeMode!)}. Click to cycle`}
              title={`Theme: ${themeModeLabel(props.themeMode!)}`}
              onClick={() => props.onCycleTheme?.()}
            >
              <ThemeCycleIcon mode={props.themeMode!} size={13} />
            </button>
          </Show>
        </div>
      </div>
    </aside>
  );
}
