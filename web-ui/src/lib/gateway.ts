import type {
  ConnectionItem,
  AttachmentRef,
  HistoryPayload,
  SnapshotResponse,
  StatusCheckResult,
  UsagePayload,
} from "./types";

export const MAX_ACTIVITY_STEPS = 12;
export const BUSY_OWN_TEXT = "Still working. Use Stop before starting another run.";
export const BUSY_EXTERNAL_TEXT =
  "The agent is busy with a run started from another client. Wait for it to finish, or stop it in the client that started it.";
export const UNCERTAIN_TEXT =
  "Run outcome unknown. Check history or workspace before repeating the request.";
export const SESSION_EXPIRED_TEXT =
  "Session expired. Re-open the Web UI from h-agent for a fresh launch link.";

export interface ApiResult<T = unknown> {
  ok: boolean;
  status: number;
  data: T | null;
}

export function randomHex32(): string {
  const bytes = new Uint8Array(16);
  if (window.crypto && typeof window.crypto.getRandomValues === "function") {
    window.crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i += 1) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  let out = "";
  for (let i = 0; i < bytes.length; i += 1) {
    out += bytes[i].toString(16).padStart(2, "0");
  }
  return out;
}

export function createGatewayClient(onExpired: () => void) {
  // Closure-scoped CSRF secret; never written to browser storage.
  let csrfToken: string | null = null;

  function clearCsrf(): void {
    csrfToken = null;
  }

  function setCsrf(token: string | null): void {
    csrfToken = token;
  }

  function connBase(connId: string): string {
    return "/api/connections/" + encodeURIComponent(connId || "agent");
  }

  async function apiFetch<T = unknown>(
    path: string,
    options?: {
      method?: string;
      body?: string;
      headers?: Record<string, string>;
      suppressExpired?: boolean;
    },
  ): Promise<ApiResult<T>> {
    const method = (options?.method || "GET").toUpperCase();
    const headers: Record<string, string> = { ...(options?.headers || {}) };
    if (method !== "GET" && method !== "HEAD") {
      if (csrfToken && !(path === "/api/session" && method === "POST")) {
        headers["X-H-UI-CSRF"] = csrfToken;
      }
      if (options?.body !== undefined && !headers["Content-Type"]) {
        headers["Content-Type"] = "application/json";
      }
    }
    const resp = await window.fetch(path, {
      credentials: "same-origin",
      method,
      headers,
      body: options?.body,
    });
    let data: T | null = null;
    if (resp.status !== 204) {
      const ct = resp.headers.get("Content-Type") || "";
      if (ct.includes("application/json")) {
        try {
          data = (await resp.json()) as T;
        } catch {
          data = null;
        }
      }
    }
    if (resp.status === 401 && !options?.suppressExpired) {
      onExpired();
    }
    return { ok: resp.ok, status: resp.status, data };
  }

  async function bootstrapAuth(): Promise<
    { ok: true } | { ok: false; offline: boolean }
  > {
    // Strip #launch=<token> from URL BEFORE decoding or exchanging it with POST /api/session.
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

    let authRes: ApiResult<{ csrf?: string }> | null = null;
    if (launchToken) {
      try {
        authRes = await apiFetch<{ csrf?: string }>("/api/session", {
          method: "POST",
          body: JSON.stringify({ launch_token: launchToken }),
          suppressExpired: true,
        });
      } catch {
        // Exchange reply may have been lost after cookie issuance; recover via GET only, never retry POST.
        authRes = null;
      }
    }

    if (!authRes || !authRes.ok || !authRes.data?.csrf) {
      try {
        authRes = await apiFetch<{ csrf?: string }>("/api/session", {
          method: "GET",
          suppressExpired: true,
        });
      } catch {
        return { ok: false, offline: true };
      }
    }

    if (!authRes.ok || !authRes.data?.csrf) {
      return { ok: false, offline: false };
    }
    csrfToken = authRes.data.csrf;
    return { ok: true };
  }

  async function probeSession(): Promise<boolean> {
    const probe = await apiFetch<{ csrf?: string }>("/api/session", {
      method: "GET",
    });
    if (probe.ok && probe.data?.csrf) {
      csrfToken = probe.data.csrf;
      return true;
    }
    return false;
  }

  async function signOut(): Promise<void> {
    try {
      await apiFetch("/api/session", { method: "DELETE" });
    } catch {
      // Clear local session regardless.
    }
    csrfToken = null;
  }

  async function getConnections(): Promise<ApiResult<{ connections: ConnectionItem[] }>> {
    return apiFetch<{ connections: ConnectionItem[] }>("/api/connections", {
      method: "GET",
    });
  }

  async function getSnapshot(connId: string): Promise<ApiResult<SnapshotResponse>> {
    return apiFetch<SnapshotResponse>(connBase(connId) + "/snapshot", {
      method: "GET",
    });
  }

  async function sendPrompt(
    connId: string,
    text: string,
    dedupKey: string,
    revision: number,
    attachmentIds: string[] = [],
  ): Promise<ApiResult<{ turn_id?: string; error?: { code?: string; message?: string; scope?: string } }>> {
    return apiFetch(connBase(connId) + "/send", {
      method: "POST",
      body: JSON.stringify({ text, dedup_key: dedupKey, revision, ...(attachmentIds.length ? { attachment_ids: attachmentIds } : {}) }),
    });
  }

  async function uploadAttachment(
    connId: string,
    file: File,
    onProgress?: (percent: number) => void,
  ): Promise<ApiResult<AttachmentRef & { error?: { code?: string; message?: string } }>> {
    const path = connBase(connId) + "/attachments";
    return new Promise((resolve) => {
      const request = new XMLHttpRequest();
      request.open("POST", path, true);
      request.withCredentials = true;
      request.timeout = 125000;
      if (csrfToken) request.setRequestHeader("X-H-UI-CSRF", csrfToken);
      request.setRequestHeader("X-H-UI-Filename", encodeURIComponent(file.name));
      request.setRequestHeader("Content-Type", file.type || "application/octet-stream");
      request.upload.onprogress = (event) => {
        if (event.lengthComputable) onProgress?.(Math.min(100, Math.round(event.loaded * 100 / event.total)));
      };
      const finish = () => {
        let data: (AttachmentRef & { error?: { code?: string; message?: string } }) | null = null;
        try { data = JSON.parse(request.responseText); } catch { data = null; }
        if (request.status === 401) onExpired();
        resolve({ ok: request.status >= 200 && request.status < 300,
          status: request.status || 0, data });
      };
      request.onload = finish;
      request.onerror = finish;
      request.ontimeout = finish;
      request.onabort = finish;
      request.send(file);
    });
  }

  async function discardAttachment(connId: string, attachmentId: string): Promise<ApiResult> {
    return apiFetch(connBase(connId) + "/attachments/" + encodeURIComponent(attachmentId), { method: "DELETE" });
  }

  async function downloadAttachment(connId: string, attachmentId: string): Promise<ApiResult<Blob>> {
    const path = connBase(connId) + "/attachments/" + encodeURIComponent(attachmentId);
    const resp = await window.fetch(path, { credentials: "same-origin", method: "GET",
      headers: csrfToken ? { "X-H-UI-CSRF": csrfToken } : {} });
    if (resp.status === 401) { onExpired(); return { ok: false, status: resp.status, data: null }; }
    if (!resp.ok) return { ok: false, status: resp.status, data: null };
    return { ok: true, status: resp.status, data: await resp.blob() };
  }

  async function stopTurn(connId: string, turnId: string): Promise<ApiResult> {
    return apiFetch(connBase(connId) + "/stop", {
      method: "POST",
      body: JSON.stringify({ turn_id: turnId }),
    });
  }

  async function applySetting(
    connId: string,
    endpoint: "cli" | "model" | "effort" | "memory" | "activity",
    value: string | number | boolean | null,
    revision: number,
  ): Promise<ApiResult<{ snapshot?: SnapshotResponse["snapshot"]; error?: { code?: string; message?: string } }>> {
    return apiFetch(connBase(connId) + "/" + endpoint, {
      method: "POST",
      body: JSON.stringify({
        value,
        dedup_key: randomHex32(),
        revision,
      }),
    });
  }

  async function getUsage(connId: string): Promise<ApiResult<UsagePayload>> {
    return apiFetch<UsagePayload>(connBase(connId) + "/usage", {
      method: "GET",
    });
  }

  async function getHistory(
    connId: string,
    beforeCursor?: string | null,
  ): Promise<ApiResult<HistoryPayload & { error?: { code?: string; message?: string } }>> {
    const q = "?limit=5" + (beforeCursor ? "&before=" + encodeURIComponent(beforeCursor) : "");
    return apiFetch(connBase(connId) + "/history" + q, { method: "GET" });
  }

  async function checkStatus(
    connId: string,
    turnId: string,
  ): Promise<ApiResult<StatusCheckResult & { error?: { code?: string; message?: string } }>> {
    return apiFetch(connBase(connId) + "/check", {
      method: "POST",
      body: JSON.stringify({ turn_id: turnId }),
    });
  }

  function eventsUrl(connId: string, cursor: string | null): string {
    return (
      connBase(connId) +
      "/events" +
      (cursor ? "?after=" + encodeURIComponent(cursor) : "")
    );
  }

  return {
    clearCsrf,
    setCsrf,
    bootstrapAuth,
    probeSession,
    signOut,
    getConnections,
    getSnapshot,
    sendPrompt,
    uploadAttachment,
    discardAttachment,
    downloadAttachment,
    stopTurn,
    applySetting,
    getUsage,
    getHistory,
    checkStatus,
    eventsUrl,
  };
}
