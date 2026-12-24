import { Match, Switch, createSignal, onMount } from "solid-js";
import { render } from "solid-js/web";
import "./styles/tokens.css";
import "./styles/shared.css";
import "./styles/workspace.css";
import "./styles/office.css";
import "./styles/composer.css";
import { App } from "./App";
import { OfficeApp } from "./office/OfficeApp";

type BootMode =
  | { kind: "loading" }
  | { kind: "agent" }
  | { kind: "office"; csrf: string; label?: string };

async function detectMode(): Promise<BootMode> {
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
      return { kind: "agent" };
    }
  }

  if (!csrf) {
    return { kind: "agent" };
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
      const first = cj.connections?.[0];
      if (first && (first.kind === "h-mesh" || first.kind === "office")) {
        return { kind: "office", csrf, label: first.label };
      }
    }
  } catch {
    return { kind: "agent" };
  }

  return { kind: "agent" };
}

function RootRouter() {
  const [mode, setMode] = createSignal<BootMode>({ kind: "loading" });

  onMount(() => {
    void detectMode().then(setMode);
  });

  return (
    <Switch fallback={<App />}>
      <Match when={mode().kind === "loading"}>
        <div class="off-expired-screen" />
      </Match>
      <Match when={mode().kind === "office"}>
        <OfficeApp
          initialCsrf={(mode() as Extract<BootMode, { kind: "office" }>).csrf}
          connectionLabel={(mode() as Extract<BootMode, { kind: "office" }>).label}
        />
      </Match>
    </Switch>
  );
}

const root = document.getElementById("root");
if (root) {
  render(() => <RootRouter />, root);
}
