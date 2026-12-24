import { Match, Show, Switch, createMemo, createSignal, onMount } from "solid-js";
import { render } from "solid-js/web";
import "./styles/tokens.css";
import "./styles/shared.css";
import "./styles/workspace.css";
import "./styles/office.css";
import "./styles/composer.css";
import { App } from "./App";
import type { ConnectionItem, ThemeMode } from "./lib/types";
import { OfficeApp } from "./office/OfficeApp";
import { isOfficeConnection } from "./shared/ConnectionSwitcher";

interface BootState {
  ready: boolean;
  csrf: string | null;
  connections: ConnectionItem[];
}

async function bootstrapRoot(): Promise<BootState> {
  let launchToken: string | null = null;
  const hash = window.location.hash || "";
  if (hash.startsWith("#launch=")) {
    window.history.replaceState(
      null,
      "",
      window.location.pathname + window.location.search,
    );
    try {
      launchToken = decodeURIComponent(hash.slice("#launch=".length));
    } catch {
      launchToken = null;
    }
  }

  let csrf: string | null = null;
  if (launchToken) {
    try {
      const r = await window.fetch("/api/session", {
        credentials: "same-origin",
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ launch_token: launchToken }),
      });
      if (r.ok) {
        const j = (await r.json()) as { csrf?: string };
        csrf = j.csrf || null;
      }
    } catch {
      csrf = null;
    }
  }

  if (!csrf) {
    try {
      const r = await window.fetch("/api/session", {
        credentials: "same-origin",
        method: "GET",
      });
      if (r.ok) {
        const j = (await r.json()) as { csrf?: string };
        csrf = j.csrf || null;
      }
    } catch {
      return { ready: true, csrf: null, connections: [] };
    }
  }

  if (!csrf) {
    return { ready: true, csrf: null, connections: [] };
  }

  try {
    const cr = await window.fetch("/api/connections", {
      credentials: "same-origin",
      method: "GET",
    });
    if (cr.ok) {
      const cj = (await cr.json()) as {
        connections?: Array<{ id?: string; kind?: string; label?: string }>;
      };
      const normalized: ConnectionItem[] = (cj.connections || [])
        .filter((c) => Boolean(c && typeof c.id === "string" && c.id.length > 0))
        .map((c) => ({
          id: c.id!,
          kind: c.kind || "h-agent",
          label: c.label || c.id!,
        }));
      return { ready: true, csrf, connections: normalized };
    }
  } catch {
    return { ready: true, csrf, connections: [] };
  }

  return { ready: true, csrf, connections: [] };
}

function RootRouter() {
  const [boot, setBoot] = createSignal<BootState>({
    ready: false,
    csrf: null,
    connections: [],
  });
  const [activeId, setActiveId] = createSignal<string | null>(null);
  const [theme, setTheme] = createSignal<ThemeMode>("system");

  onMount(() => {
    void bootstrapRoot().then((state) => {
      setBoot(state);
      if (state.connections.length > 0) {
        setActiveId(state.connections[0].id);
      }
    });
  });

  const activeConnection = createMemo<ConnectionItem | null>(() => {
    const list = boot().connections;
    if (list.length === 0) return null;
    const cur = activeId();
    return list.find((c) => c.id === cur) || list[0];
  });

  function handleSelectConnection(id: string) {
    if (!boot().connections.some((c) => c.id === id)) return;
    setActiveId(id);
  }

  return (
    <Switch
      fallback={
        <App
          theme={theme()}
          onThemeChange={setTheme}
        />
      }
    >
      <Match when={!boot().ready}>
        <div class="off-expired-screen" />
      </Match>
      <Match when={boot().csrf && activeConnection()}>
        <Show when={activeConnection()} keyed>
          {(conn) => (
            <Show
              when={isOfficeConnection(conn)}
              fallback={
                <App
                  initialCsrf={boot().csrf}
                  initialConnections={boot().connections}
                  activeConnectionId={conn.id}
                  onSelectConnection={handleSelectConnection}
                  theme={theme()}
                  onThemeChange={setTheme}
                />
              }
            >
              <OfficeApp
                initialCsrf={boot().csrf!}
                connectionId={conn.id}
                connectionLabel={conn.label}
                connections={boot().connections}
                onSelectConnection={handleSelectConnection}
                theme={theme()}
                onThemeChange={setTheme}
              />
            </Show>
          )}
        </Show>
      </Match>
    </Switch>
  );
}

const root = document.getElementById("root");
if (root) {
  render(() => <RootRouter />, root);
}
