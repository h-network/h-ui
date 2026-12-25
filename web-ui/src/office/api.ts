/* Clean-room gateway API client for /api/connections/office/* */
import { randomHex32 } from "../lib/gateway";
import type {
  AlertsResponse,
  AttachmentRef,
  ApiErrorInfo,
  BoardResponse,
  BoardTicket,
  CliKind,
  ConversationsResponse,
  CoopCreateResponse,
  CoopsResponse,
  DeliveryCustody,
  EffortKind,
  OfficeHistoryResponse,
  OfficeSnapshot,
  PortType,
} from "./types";

export interface OfficeApiResult<T = unknown> {
  ok: boolean;
  status: number;
  data: T | null;
  error: ApiErrorInfo | null;
}

export function newDedupKey(): string {
  return randomHex32();
}

export function createOfficeApi(
  initialCsrf: string,
  onExpired: () => void,
  connectionId?: string | null,
) {
  const BASE = "/api/connections/" + encodeURIComponent(connectionId || "office");
  // Closure-scoped CSRF secret; never persisted to browser storage.
  let csrfToken: string | null = initialCsrf;

  async function req<T>(
    path: string,
    options?: {
      method?: string;
      body?: unknown;
      suppressExpired?: boolean;
    },
  ): Promise<OfficeApiResult<T>> {
    const method = (options?.method || "GET").toUpperCase();
    const headers: Record<string, string> = {};
    let rawBody: string | undefined;

    if (method !== "GET" && method !== "HEAD") {
      if (csrfToken) {
        headers["X-H-UI-CSRF"] = csrfToken;
      }
      if (options?.body !== undefined) {
        headers["Content-Type"] = "application/json";
        rawBody = JSON.stringify(options.body);
      }
    }

    try {
      const resp = await window.fetch(path, {
        credentials: "same-origin",
        method,
        headers,
        body: rawBody,
      });

      let parsed: unknown = null;
      if (resp.status !== 204) {
        const ct = resp.headers.get("Content-Type") || "";
        if (ct.includes("application/json")) {
          try {
            parsed = await resp.json();
          } catch {
            parsed = null;
          }
        }
      }

      if (resp.status === 401 && !options?.suppressExpired) {
        onExpired();
      }

      if (!resp.ok) {
        const maybeErr =
          parsed && typeof parsed === "object" && "error" in parsed
            ? (parsed as { error?: ApiErrorInfo }).error || null
            : null;
        return {
          ok: false,
          status: resp.status,
          data: null,
          error: maybeErr || {
            code: "http_" + resp.status,
            message: "Office request failed (HTTP " + resp.status + ").",
          },
        };
      }

      return {
        ok: true,
        status: resp.status,
        data: parsed as T,
        error: null,
      };
    } catch {
      return {
        ok: false,
        status: 0,
        data: null,
        error: {
          code: "network_error",
          message:
            "Connection interrupted. Check office state before repeating any write.",
        },
      };
    }
  }

  async function probeSession(): Promise<boolean> {
    const res = await req<{ csrf?: string }>("/api/session", {
      method: "GET",
      suppressExpired: true,
    });
    if (res.ok && res.data?.csrf) {
      csrfToken = res.data.csrf;
      return true;
    }
    return false;
  }

  async function signOut(): Promise<void> {
    await req("/api/session", { method: "DELETE", suppressExpired: true });
    csrfToken = null;
  }

  function getSnapshot() {
    return req<OfficeSnapshot>(BASE + "/snapshot");
  }

  function getHistory(agent: string, limit = 25, before?: string | null) {
    const params = new URLSearchParams();
    params.set("agent", agent);
    params.set("limit", String(limit));
    if (before) params.set("before", before);
    return req<OfficeHistoryResponse>(BASE + "/history?" + params.toString());
  }

  function getConversations(after?: string | null, limit = 25) {
    const params = new URLSearchParams();
    params.set("limit", String(limit));
    if (after) params.set("after", after);
    return req<ConversationsResponse>(
      BASE + "/conversations?" + params.toString(),
    );
  }

  function getDelivery(lookup: { turn_id: string } | { stream_id: string }) {
    const params = new URLSearchParams();
    if ("turn_id" in lookup) {
      params.set("turn_id", lookup.turn_id);
    } else {
      params.set("stream_id", lookup.stream_id);
    }
    return req<DeliveryCustody>(BASE + "/delivery?" + params.toString());
  }

  function getAlerts(limit = 50) {
    return req<AlertsResponse>(BASE + "/alerts?limit=" + String(limit));
  }

  function getBoard(agent?: string) {
    const q = agent ? "?agent=" + encodeURIComponent(agent) : "";
    return req<BoardResponse>(BASE + "/board" + q);
  }

  function getCoops() {
    return req<CoopsResponse>(BASE + "/coops");
  }

  function sendMessage(
    agent: string,
    text: string,
    dedupKey: string,
    revision: number,
  ) {
    return req<{ turn_id: string; phase: string }>(BASE + "/send", {
      method: "POST",
      body: { agent, text, dedup_key: dedupKey, revision },
    });
  }

  function sendAttachment(
    agent: string,
    attachmentId: string,
    dedupKey: string,
    revision: number,
  ) {
    return req<{ turn_id: string; phase: string; stream_id: string }>(BASE + "/attachment", {
      method: "POST",
      body: { agent, attachment_id: attachmentId, dedup_key: dedupKey, revision },
    });
  }

  function uploadAttachment(
    file: File,
    onProgress: (progress: number) => void,
  ): Promise<OfficeApiResult<AttachmentRef>> {
    return new Promise((resolve) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", BASE + "/attachments", true);
      xhr.withCredentials = true;
      xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
      xhr.setRequestHeader("X-H-UI-Filename", encodeURIComponent(file.name));
      if (csrfToken) xhr.setRequestHeader("X-H-UI-CSRF", csrfToken);
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && event.total > 0) {
          onProgress(Math.max(0, Math.min(100, Math.round(event.loaded * 100 / event.total))));
        }
      };
      xhr.onload = () => {
        let parsed: unknown = null;
        try { parsed = xhr.responseText ? JSON.parse(xhr.responseText) : null; } catch { parsed = null; }
        if (xhr.status === 401) onExpired();
        const error = parsed && typeof parsed === "object" && "error" in parsed
          ? (parsed as { error?: ApiErrorInfo }).error || null : null;
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve({ ok: true, status: xhr.status, data: parsed as AttachmentRef, error: null });
        } else {
          resolve({ ok: false, status: xhr.status, data: null, error: error || {
            code: "http_" + xhr.status,
            message: "Attachment upload failed (HTTP " + xhr.status + ").",
          } });
        }
      };
      xhr.onerror = () => resolve({ ok: false, status: 0, data: null, error: {
        code: "network_error", message: "Upload failed — retry is safe.",
      } });
      xhr.ontimeout = () => resolve({ ok: false, status: 0, data: null, error: {
        code: "network_error", message: "Upload failed — retry is safe.",
      } });
      xhr.timeout = 120000;
      xhr.send(file);
    });
  }

  async function discardAttachment(attachmentId: string): Promise<OfficeApiResult<{ deleted: string }>> {
    return req(BASE + "/attachments/" + encodeURIComponent(attachmentId), { method: "DELETE" });
  }

  async function downloadAttachment(attachmentId: string): Promise<OfficeApiResult<Blob>> {
    try {
      const resp = await window.fetch(BASE + "/attachments/" + encodeURIComponent(attachmentId), {
        credentials: "same-origin",
      });
      if (resp.status === 401) onExpired();
      if (!resp.ok) return { ok: false, status: resp.status, data: null, error: {
        code: "http_" + resp.status, message: "Attachment download failed (HTTP " + resp.status + ").",
      } };
      return { ok: true, status: resp.status, data: await resp.blob(), error: null };
    } catch {
      return { ok: false, status: 0, data: null, error: { code: "network_error", message: "Attachment download failed." } };
    }
  }

  function stopTurn(turnId: string) {
    return req<{ stopping: boolean }>(BASE + "/stop", {
      method: "POST",
      body: { turn_id: turnId },
    });
  }

  function createTicket(
    agent: string,
    title: string,
    description: string,
    priority: string,
    dedupKey: string,
    revision: number,
  ) {
    const body: Record<string, unknown> = {
      agent,
      action: "create",
      title: title.trim(),
      description: description.trim(),
      dedup_key: dedupKey,
      revision,
      confirmed: true,
    };
    const p = priority.trim();
    if (p) body.priority = p;
    return req<{ turn_id: string; ticket_id: string; phase: string }>(
      BASE + "/ticket",
      { method: "POST", body },
    );
  }

  function mutateTicket(
    agent: string,
    ticketId: string,
    action: "note" | "hold" | "cancel" | "reopen",
    extra: { text?: string; reason?: string; todo?: boolean },
    dedupKey: string,
    revision: number,
  ) {
    const body: Record<string, unknown> = {
      agent,
      ticket_id: ticketId,
      action,
      dedup_key: dedupKey,
      revision,
      confirmed: true,
    };
    if (action === "note" && extra.text !== undefined) {
      body.text = extra.text.trim();
    } else if ((action === "hold" || action === "cancel") && extra.reason?.trim()) {
      body.reason = extra.reason.trim();
    } else if (action === "reopen" && typeof extra.todo === "boolean") {
      body.todo = extra.todo;
    }
    return req<{ agent: string; state: string; ticket: BoardTicket }>(
      BASE + "/ticket",
      { method: "POST", body },
    );
  }

  function hireAgent(
    input: {
      agent: string;
      cli: CliKind;
      port_type: PortType;
      model?: string;
      effort?: EffortKind;
    },
    dedupKey: string,
    revision: number,
  ) {
    const isLive = input.port_type === "headless" || input.port_type === "openshell";
    const body: Record<string, unknown> = {
      action: "hire",
      agent: input.agent.trim(),
      cli: input.cli,
      port_type: input.port_type,
      dedup_key: dedupKey,
      revision,
      confirmed: true,
    };
    if (isLive && input.model) {
      body.model = input.model;
    }
    if (isLive && input.effort) {
      body.effort = input.effort;
    }
    return req<{ turn_id: string; phase: string }>(BASE + "/admin", {
      method: "POST",
      body,
    });
  }

  function pauseOrResumeAgent(
    agent: string,
    action: "pause" | "resume",
    dedupKey: string,
    revision: number,
  ) {
    return req<{ turn_id: string; phase: string }>(BASE + "/admin", {
      method: "POST",
      body: {
        action,
        agent,
        dedup_key: dedupKey,
        revision,
        confirmed: true,
      },
    });
  }

  function switchAgentPort(
    agent: string,
    portType: "headless" | "tmux",
    options: { model?: string; effort?: EffortKind },
    dedupKey: string,
    revision: number,
  ) {
    const body: Record<string, unknown> = {
      action: "switch_port",
      agent,
      port_type: portType,
      dedup_key: dedupKey,
      revision,
      confirmed: true,
    };
    if (portType === "headless" && options.model) body.model = options.model;
    if (portType === "headless" && options.effort) body.effort = options.effort;
    return req<{ turn_id: string; phase: string; stream_id: string; from_port_type: "headless" | "tmux"; port_type: "headless" | "tmux" }>(
      BASE + "/swap",
      { method: "POST", body },
    );
  }

  function retireAgent(
    agent: string,
    typedName: string,
    dedupKey: string,
    revision: number,
  ) {
    return req<{ turn_id: string; phase: string }>(BASE + "/admin", {
      method: "POST",
      body: {
        action: "retire",
        agent,
        typed_name: typedName,
        dedup_key: dedupKey,
        revision,
        confirmed: true,
      },
    });
  }

  function createCoop(
    participant: string,
    dedupKey: string,
    revision: number,
  ) {
    return req<CoopCreateResponse>(BASE + "/admin", {
      method: "POST",
      body: {
        action: "coop_create",
        participant: participant.trim(),
        dedup_key: dedupKey,
        revision,
        confirmed: true,
      },
    });
  }

  function revokeCoop(
    tokenId: string,
    dedupKey: string,
    revision: number,
  ) {
    return req<{ id: string; revoked: boolean }>(BASE + "/admin", {
      method: "POST",
      body: {
        action: "coop_revoke",
        token_id: tokenId,
        dedup_key: dedupKey,
        revision,
        confirmed: true,
      },
    });
  }

  function eventsUrl(afterCursor: string | null): string {
    return (
      BASE +
      "/events" +
      (afterCursor ? "?after=" + encodeURIComponent(afterCursor) : "")
    );
  }

  return {
    probeSession,
    signOut,
    getSnapshot,
    getHistory,
    getConversations,
    getDelivery,
    getAlerts,
    getBoard,
    getCoops,
    sendMessage,
    sendAttachment,
    uploadAttachment,
    discardAttachment,
    downloadAttachment,
    stopTurn,
    createTicket,
    mutateTicket,
    hireAgent,
    pauseOrResumeAgent,
    switchAgentPort,
    retireAgent,
    createCoop,
    revokeCoop,
    eventsUrl,
  };
}

export type OfficeApi = ReturnType<typeof createOfficeApi>;
