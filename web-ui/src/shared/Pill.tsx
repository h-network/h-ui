import { Show, type JSX } from "solid-js";

export type PillSurface = "matte" | "gel";
export type PillTone = "neutral" | "accent" | "ok" | "warn" | "danger" | "vio";
export type PillSize = "xs" | "sm" | "md";

export interface PillProps {
  surface?: PillSurface;
  tone?: PillTone;
  size?: PillSize;
  dot?: boolean;
  class?: string;
  title?: string;
  children: JSX.Element;
}

export function Pill(props: PillProps) {
  const surface = () => props.surface || "matte";
  const tone = () => props.tone || "neutral";
  const size = () => props.size || "sm";

  return (
    <span
      class={`hui-pill is-${surface()} tone-${tone()} size-${size()}${props.class ? ` ${props.class}` : ""}`}
      title={props.title}
    >
      <Show when={props.dot}>
        <span class="hui-pill-dot" aria-hidden="true" />
      </Show>
      {props.children}
    </span>
  );
}
