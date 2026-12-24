/* Shared ConnectionSwitcher (static pill on single connection; dropdown menu on multi-connection) */
import { For, Show, createEffect, createMemo, createSignal, onCleanup } from "solid-js";
import { ChevronDown } from "lucide-solid";
import type { ConnectionItem } from "../lib/types";
import { Pill, type PillTone } from "./Pill";

export function isOfficeConnection(conn?: { kind?: string } | null): boolean {
  return conn?.kind === "h-mesh" || conn?.kind === "office";
}

export function connectionModeLabel(conn?: { kind?: string } | null): string {
  return isOfficeConnection(conn) ? "Office" : "Agent";
}

export function connectionModeTone(conn?: { kind?: string } | null): PillTone {
  return isOfficeConnection(conn) ? "vio" : "accent";
}

export interface ConnectionSwitcherProps {
  connections: ConnectionItem[];
  activeId: string;
  activeLabel?: string;
  activeKind?: string;
  badgeId?: string;
  dotTone?: "ok" | "warn" | "danger";
  onSelect?: (id: string) => void;
}

export function ConnectionSwitcher(props: ConnectionSwitcherProps) {
  const [open, setOpen] = createSignal(false);

  const activeConn = createMemo(
    () =>
      props.connections.find((c) => c.id === props.activeId) ||
      props.connections[0] ||
      null,
  );

  const isMulti = createMemo(() => props.connections.length > 1 && Boolean(props.onSelect));

  const resolvedLabel = createMemo(
    () => props.activeLabel || activeConn()?.label || "Connection",
  );

  const resolvedKind = createMemo(
    () => props.activeKind || activeConn()?.kind || "h-agent",
  );

  const modeTag = createMemo(() =>
    connectionModeLabel({ kind: resolvedKind() }),
  );
  const modeTone = createMemo(() =>
    connectionModeTone({ kind: resolvedKind() }),
  );

  createEffect(() => {
    if (!open()) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        setOpen(false);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    onCleanup(() => document.removeEventListener("keydown", onKeyDown));
  });

  return (
    <div class="hui-popover-anchor hui-conn-switcher">
      <Show
        when={isMulti()}
        fallback={
          <div
            class="hui-conn-pill"
            title={`${modeTag()} connection: ${resolvedLabel()}`}
          >
            <span
              class={`hui-conn-dot ${props.dotTone ? `is-${props.dotTone}` : ""}`}
              aria-hidden="true"
            />
            <span id={props.badgeId} class="hui-conn-label">
              {resolvedLabel()}
            </span>
            <Pill surface="matte" tone={modeTone()} size="xs">
              {modeTag()}
            </Pill>
          </div>
        }
      >
        <button
          id="connection-switcher-btn"
          type="button"
          class={`hui-conn-pill is-interactive ${open() ? "is-open" : ""}`}
          aria-haspopup="menu"
          aria-expanded={open()}
          aria-label={`Active connection: ${resolvedLabel()} (${modeTag()}). Switch connection`}
          onClick={() => setOpen((v) => !v)}
        >
          <span
            class={`hui-conn-dot ${props.dotTone ? `is-${props.dotTone}` : ""}`}
            aria-hidden="true"
          />
          <span id={props.badgeId} class="hui-conn-label">
            {resolvedLabel()}
          </span>
          <Pill surface="matte" tone={modeTone()} size="xs">
            {modeTag()}
          </Pill>
          <ChevronDown size={12} class="hui-conn-chev" aria-hidden="true" />
        </button>

        <Show when={open()}>
          <div class="cq-scrim" onClick={() => setOpen(false)} />
          <div
            id="connection-switcher-menu"
            class="hui-conn-popover"
            role="menu"
            aria-label="Authorized connections"
          >
            <div class="hui-conn-pop-head">Authorized connections</div>
            <div class="hui-conn-pop-list">
              <For each={props.connections}>
                {(conn) => {
                  const isAct = () => conn.id === (activeConn()?.id || props.activeId);
                  const isOff = () => isOfficeConnection(conn);
                  return (
                    <button
                      type="button"
                      role="menuitemradio"
                      aria-checked={isAct()}
                      class={`hui-conn-opt ${isAct() ? "is-active" : ""}`}
                      onClick={() => {
                        setOpen(false);
                        if (!isAct()) {
                          props.onSelect?.(conn.id);
                        }
                      }}
                    >
                      <div class="hui-conn-opt-copy">
                        <span class="hui-conn-opt-label">{conn.label}</span>
                        <span class="hui-conn-opt-sub">
                          {isOff() ? "Multi-agent office" : "Single served agent"}
                          {isAct() ? " · Connected" : ""}
                        </span>
                      </div>
                      <Pill
                        surface="matte"
                        tone={isOff() ? "vio" : "accent"}
                        size="xs"
                      >
                        {isOff() ? "Office" : "Agent"}
                      </Pill>
                    </button>
                  );
                }}
              </For>
            </div>
            <div class="hui-conn-pop-foot">
              One app, mode follows the connection: switching keeps the shared
              shell intact while closing the prior event stream.
            </div>
          </div>
        </Show>
      </Show>
    </div>
  );
}
