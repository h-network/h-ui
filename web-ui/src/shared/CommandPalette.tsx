import { For, Show, createEffect, createMemo, createSignal } from "solid-js";
import { Search } from "lucide-solid";

export interface PaletteCommand {
  id: string;
  group: string;
  label: string;
  hint?: string;
  active?: boolean;
  disabled?: boolean;
  run: () => void;
}

export interface CommandPaletteProps {
  open: boolean;
  commands: PaletteCommand[];
  placeholder?: string;
  ariaLabel?: string;
  onClose: () => void;
}

export function CommandPalette(props: CommandPaletteProps) {
  const [query, setQuery] = createSignal("");
  const [selectedIdx, setSelectedIdx] = createSignal(0);
  let inputRef: HTMLInputElement | undefined;

  const filtered = createMemo(() => {
    const q = query().trim().toLowerCase();
    if (!q) return props.commands;
    return props.commands.filter(
      (c) =>
        c.label.toLowerCase().includes(q) ||
        c.group.toLowerCase().includes(q) ||
        (c.hint || "").toLowerCase().includes(q),
    );
  });

  createEffect(() => {
    if (props.open) {
      setQuery("");
      setSelectedIdx(0);
      queueMicrotask(() => inputRef?.focus());
    }
  });

  createEffect(() => {
    const len = filtered().length;
    if (selectedIdx() >= len) setSelectedIdx(Math.max(0, len - 1));
  });

  function onKeyDown(ev: KeyboardEvent) {
    const list = filtered();
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      if (list.length > 0) setSelectedIdx((i) => (i + 1) % list.length);
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      if (list.length > 0) {
        setSelectedIdx((i) => (i - 1 + list.length) % list.length);
      }
    } else if (ev.key === "Enter") {
      ev.preventDefault();
      const cmd = list[selectedIdx()];
      if (cmd && !cmd.disabled) {
        props.onClose();
        cmd.run();
      }
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      props.onClose();
    }
  }

  return (
    <Show when={props.open}>
      <div class="overlay-backdrop" onClick={() => props.onClose()} />
      <div
        class="palette-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={props.ariaLabel || "Command palette"}
        onKeyDown={onKeyDown}
      >
        <div class="palette-search-row">
          <Search size={16} class="palette-search-icon" />
          <input
            ref={inputRef}
            type="text"
            class="palette-input"
            placeholder={
              props.placeholder || "Switch CLI, model, effort, memory, theme…"
            }
            aria-label="Filter commands"
            value={query()}
            onInput={(e) => {
              setQuery(e.currentTarget.value);
              setSelectedIdx(0);
            }}
          />
          <kbd class="kbd-chip">Esc</kbd>
        </div>

        <div class="palette-list" role="listbox">
          <Show
            when={filtered().length > 0}
            fallback={<div class="palette-empty">No matching commands.</div>}
          >
            <For each={filtered()}>
              {(cmd, idx) => (
                <button
                  type="button"
                  role="option"
                  aria-selected={idx() === selectedIdx()}
                  disabled={cmd.disabled}
                  class={`palette-item ${idx() === selectedIdx() ? "is-selected" : ""} ${cmd.active ? "is-active" : ""}`}
                  onMouseEnter={() => setSelectedIdx(idx())}
                  onClick={() => {
                    if (cmd.disabled) return;
                    props.onClose();
                    cmd.run();
                  }}
                >
                  <span class="palette-item-left">
                    <span class="palette-group">{cmd.group}</span>
                    <span class="palette-label">{cmd.label}</span>
                  </span>
                  <Show when={cmd.hint}>
                    <span class="palette-hint">{cmd.hint}</span>
                  </Show>
                </button>
              )}
            </For>
          </Show>
        </div>
      </div>
    </Show>
  );
}
