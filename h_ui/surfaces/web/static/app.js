"use strict";

/*
 * Embedded h-agent Web UI (static vanilla JS, zero build step, strict CSP).
 * Security invariants:
 * - Zero browser storage (CSRF token kept in closure memory only).
 * - Zero innerHTML / outerHTML / insertAdjacentHTML / document.write / eval.
 * - All untrusted strings rendered exclusively via DOM textContent.
 */

(function () {
  const MAX_ACTIVITY_STEPS = 12;
  const BUSY_OWN_TEXT = "Still working. Use Stop before starting another run.";
  const BUSY_EXTERNAL_TEXT =
    "The agent is busy with a run started from another client. Wait for it to finish, or stop it in the client that started it.";
  const UNCERTAIN_TEXT =
    "Run outcome unknown. Check history or workspace before repeating the request.";
  const SESSION_EXPIRED_TEXT =
    "Session expired. Re-open the Web UI from h-agent for a fresh launch link.";

  const el = {
    connBadge: document.getElementById("conn-badge"),
    connSelect: document.getElementById("conn-select"),
    connStatus: document.getElementById("conn-status"),
    mobileControlsBtn: document.getElementById("mobile-controls-btn"),
    controlsBar: document.getElementById("controls-bar"),
    usageBtn: document.getElementById("usage-btn"),
    settingsBtn: document.getElementById("settings-btn"),
    historyBtn: document.getElementById("history-btn"),
    helpBtn: document.getElementById("help-btn"),
    signoutBtn: document.getElementById("signout-btn"),
    cliWrap: document.getElementById("cli-wrap"),
    cliSelect: document.getElementById("cli-select"),
    modelWrap: document.getElementById("model-wrap"),
    modelFixed: document.getElementById("model-fixed"),
    modelSelect: document.getElementById("model-select"),
    modelCustomForm: document.getElementById("model-custom-form"),
    modelCustomInput: document.getElementById("model-custom-input"),
    effortWrap: document.getElementById("effort-wrap"),
    effortSelect: document.getElementById("effort-select"),
    memoryWrap: document.getElementById("memory-wrap"),
    memorySelect: document.getElementById("memory-select"),
    recallBtn: document.getElementById("recall-btn"),
    activityWrap: document.getElementById("activity-wrap"),
    activityBtn: document.getElementById("activity-btn"),
    bannerRegion: document.getElementById("banner-region"),
    chat: document.getElementById("chat"),
    timeline: document.getElementById("timeline"),
    emptyState: document.getElementById("empty-state"),
    emptyTitle: document.getElementById("empty-title"),
    jumpLatest: document.getElementById("jump-latest"),
    composerForm: document.getElementById("composer-form"),
    promptInput: document.getElementById("prompt-input"),
    sendBtn: document.getElementById("send-btn"),
    stopBtn: document.getElementById("stop-btn"),
    drawerBackdrop: document.getElementById("drawer-backdrop"),
    drawer: document.getElementById("drawer"),
    drawerTitle: document.getElementById("drawer-title"),
    drawerClose: document.getElementById("drawer-close"),
    drawerBody: document.getElementById("drawer-body"),
  };

  let csrfToken = null;
  let connections = [];
  let activeConnId = null;
  let snapshot = null;
  let streamCursor = null;
  let eventSource = null;
  let reconnectTimer = null;
  let reconnectAttempt = 0;
  let sessionExpired = false;
  let streamConnected = false;
  const RECONNECT_BASE_MS = 1000;
  const RECONNECT_MAX_MS = 30000;
  let pendingDraftKey = null;
  let pendingUserPromptEl = null;
  let activeTurnId = null;
  let lastFocusedBeforeDrawer = null;
  let pinnedToBottom = true;
  let renderScheduled = false;

  // Map<turn_id, TurnCardState>
  const turnCards = new Map();
  // Map<turn_id, HTMLElement> for user prompt bubbles awaiting TurnAccepted receipt
  const promptBubbles = new Map();

  function randomHex32() {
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

  function connBase() {
    return "/api/connections/" + encodeURIComponent(activeConnId || "agent");
  }

  function clearChildren(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function makeEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (typeof text === "string") node.textContent = text;
    return node;
  }

  function setStatusPill(text, cls) {
    el.connStatus.textContent = text;
    el.connStatus.className = "status-pill " + cls;
  }

  function showBanner(kind, text, actionLabel, onAction) {
    const box = makeEl("div", "banner banner-" + kind);
    box.appendChild(makeEl("span", "", text));
    if (actionLabel && typeof onAction === "function") {
      const btn = makeEl("button", "btn btn-sm", actionLabel);
      btn.type = "button";
      btn.addEventListener("click", function () {
        btn.disabled = true;
        onAction(box, btn);
      });
      box.appendChild(btn);
    }
    el.bannerRegion.appendChild(box);
    return box;
  }

  function clearBanners() {
    clearChildren(el.bannerRegion);
  }

  function appendNotice(text) {
    el.emptyState.hidden = true;
    el.timeline.appendChild(makeEl("div", "msg msg-notice", text));
    maybeAutoScroll();
  }

  function isNearBottom() {
    return el.chat.scrollHeight - el.chat.scrollTop - el.chat.clientHeight < 48;
  }

  function maybeAutoScroll() {
    if (pinnedToBottom) {
      el.chat.scrollTop = el.chat.scrollHeight;
      el.jumpLatest.hidden = true;
    } else {
      el.jumpLatest.hidden = false;
    }
  }

  // ---- Safe text-only Markdown DOM renderer (zero innerHTML) ----

  function appendInlineNodes(parent, text) {
    // Matches inline code `...`, **bold**, *italic*, or http(s):// URLs.
    const tokenRe = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;
    let last = 0;
    let m;
    while ((m = tokenRe.exec(text)) !== null) {
      if (m.index > last) {
        parent.appendChild(document.createTextNode(text.slice(last, m.index)));
      }
      const tok = m[0];
      if (tok.startsWith("`") && tok.endsWith("`")) {
        parent.appendChild(makeEl("code", "inline-code", tok.slice(1, -1)));
      } else if (tok.startsWith("**") && tok.endsWith("**")) {
        parent.appendChild(makeEl("strong", "", tok.slice(2, -2)));
      } else if (tok.startsWith("*") && tok.endsWith("*")) {
        parent.appendChild(makeEl("em", "", tok.slice(1, -1)));
      } else if (tok.startsWith("http://") || tok.startsWith("https://")) {
        const a = document.createElement("a");
        a.href = tok;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = tok;
        parent.appendChild(a);
      } else {
        parent.appendChild(document.createTextNode(tok));
      }
      last = tokenRe.lastIndex;
    }
    if (last < text.length) {
      parent.appendChild(document.createTextNode(text.slice(last)));
    }
  }

  function copyTextFallback(text) {
    const prevFocus = document.activeElement;
    const ta = document.createElement("textarea");
    ta.className = "sr-copy-buf";
    ta.setAttribute("readonly", "");
    ta.setAttribute("aria-hidden", "true");
    ta.tabIndex = -1;
    ta.value = text;
    document.body.appendChild(ta);
    let copied = false;
    try {
      ta.focus();
      ta.select();
      if (typeof ta.setSelectionRange === "function") {
        ta.setSelectionRange(0, text.length);
      }
      copied = Boolean(document.execCommand && document.execCommand("copy"));
    } catch (_e) {
      copied = false;
    } finally {
      ta.remove();
      if (prevFocus && typeof prevFocus.focus === "function") {
        prevFocus.focus();
      }
    }
    return copied;
  }

  function copyText(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      return navigator.clipboard.writeText(text).then(
        function () { return true; },
        function () { return copyTextFallback(text); }
      );
    }
    return Promise.resolve(copyTextFallback(text));
  }

  function buildCodeBlock(lang, codeText) {
    const wrap = makeEl("div", "code-block");
    const hdr = makeEl("div", "code-header");
    hdr.appendChild(makeEl("span", "", lang || "code"));
    const copyBtn = makeEl("button", "btn btn-sm", "Copy");
    copyBtn.type = "button";
    copyBtn.addEventListener("click", function () {
      copyText(codeText).then(function (ok) {
        copyBtn.textContent = ok ? "Copied" : "Copy failed";
        window.setTimeout(function () {
          copyBtn.textContent = "Copy";
        }, 1500);
      });
    });
    hdr.appendChild(copyBtn);
    wrap.appendChild(hdr);
    const pre = document.createElement("pre");
    const code = document.createElement("code");
    code.textContent = codeText;
    pre.appendChild(code);
    wrap.appendChild(pre);
    return wrap;
  }

  function renderMarkdown(container, rawText) {
    clearChildren(container);
    const text = typeof rawText === "string" ? rawText : "";
    if (!text) return;

    const lines = text.replace(/\r\n/g, "\n").split("\n");
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      const fenceMatch = /^```([A-Za-z0-9_.+-]{0,32})?\s*$/.exec(line);
      if (fenceMatch) {
        const lang = fenceMatch[1] || "";
        const buf = [];
        i += 1;
        while (i < lines.length && !/^```\s*$/.test(lines[i])) {
          buf.push(lines[i]);
          i += 1;
        }
        if (i < lines.length && /^```\s*$/.test(lines[i])) {
          i += 1;
        }
        container.appendChild(buildCodeBlock(lang, buf.join("\n")));
        continue;
      }

      if (!line.trim()) {
        i += 1;
        continue;
      }

      if (line.startsWith("> ") || line === ">") {
        const qLines = [];
        while (i < lines.length && (lines[i].startsWith("> ") || lines[i] === ">")) {
          qLines.push(lines[i].replace(/^>\s?/, ""));
          i += 1;
        }
        const bq = document.createElement("blockquote");
        appendInlineNodes(bq, qLines.join("\n"));
        container.appendChild(bq);
        continue;
      }

      if (/^[-*]\s+/.test(line)) {
        const ul = document.createElement("ul");
        while (i < lines.length && /^[-*]\s+/.test(lines[i])) {
          const li = document.createElement("li");
          appendInlineNodes(li, lines[i].replace(/^[-*]\s+/, ""));
          ul.appendChild(li);
          i += 1;
        }
        container.appendChild(ul);
        continue;
      }

      if (/^\d+\.\s+/.test(line)) {
        const ol = document.createElement("ol");
        while (i < lines.length && /^\d+\.\s+/.test(lines[i])) {
          const li = document.createElement("li");
          appendInlineNodes(li, lines[i].replace(/^\d+\.\s+/, ""));
          ol.appendChild(li);
          i += 1;
        }
        container.appendChild(ol);
        continue;
      }

      const pLines = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !/^```/.test(lines[i]) &&
        !lines[i].startsWith("> ") &&
        !/^[-*]\s+/.test(lines[i]) &&
        !/^\d+\.\s+/.test(lines[i])
      ) {
        pLines.push(lines[i]);
        i += 1;
      }
      const p = document.createElement("p");
      for (let j = 0; j < pLines.length; j += 1) {
        if (j > 0) p.appendChild(document.createElement("br"));
        appendInlineNodes(p, pLines[j]);
      }
      container.appendChild(p);
    }
  }

  // ---- HTTP helper ----

  async function apiFetch(path, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    const suppressExpired = Boolean(opts.suppressExpired);
    delete opts.suppressExpired;
    const headers = Object.assign({}, opts.headers || {});
    const method = (opts.method || "GET").toUpperCase();
    if (method !== "GET" && method !== "HEAD") {
      if (csrfToken && !(path === "/api/session" && method === "POST")) {
        headers["X-H-UI-CSRF"] = csrfToken;
      }
      if (opts.body !== undefined && !headers["Content-Type"]) {
        headers["Content-Type"] = "application/json";
      }
    }
    opts.headers = headers;
    const resp = await window.fetch(path, opts);
    let data = null;
    if (resp.status !== 204) {
      const ct = resp.headers.get("Content-Type") || "";
      if (ct.includes("application/json")) {
        try {
          data = await resp.json();
        } catch (_e) {
          data = null;
        }
      }
    }
    if (resp.status === 401 && !suppressExpired) {
      handleSessionExpired();
    }
    return { ok: resp.ok, status: resp.status, data: data };
  }

  function handleSessionExpired() {
    if (sessionExpired) return;
    sessionExpired = true;
    csrfToken = null;
    closeEventSource();
    setStatusPill("Expired", "status-expired");
    updateComposerState();
    clearBanners();
    showBanner("error", SESSION_EXPIRED_TEXT);
  }

  // ---- Header & controls rendering ----

  function activeProviderObj(snap) {
    if (!snap || !Array.isArray(snap.providers)) return null;
    return snap.providers.find(function (p) { return p.name === snap.selected_provider; }) || null;
  }

  function updateComposerState() {
    const isBusy = Boolean(activeTurnId);
    const canSend =
      !sessionExpired &&
      streamConnected &&
      Boolean(snapshot) &&
      !isBusy &&
      Array.isArray(snapshot.effective_actions) &&
      snapshot.effective_actions.includes("submit");

    el.promptInput.disabled = sessionExpired || !snapshot;
    el.sendBtn.hidden = isBusy;
    el.sendBtn.disabled = !canSend;
    el.stopBtn.hidden = !isBusy;
    if (!isBusy) {
      el.stopBtn.disabled = false;
      el.stopBtn.textContent = "Stop";
    }
    el.signoutBtn.disabled = sessionExpired;
  }

  function renderSnapshot(snap) {
    snapshot = snap;
    const actions = new Set(Array.isArray(snap.effective_actions) ? snap.effective_actions : []);
    const isBusy = Boolean(snap.active_turn_id);
    if (snap.active_turn_id) {
      activeTurnId = snap.active_turn_id;
    }

    const activeConn = connections.find(function (c) { return c.id === activeConnId; });
    const label = activeConn ? activeConn.label : "h-agent";
    el.connBadge.textContent = label + " · " + snap.startup_session;
    el.emptyTitle.textContent =
      "Connected to " + (snap.selected_provider || "h-agent") + " (session: " + snap.startup_session + ")";

    // Utility buttons
    el.usageBtn.hidden = !actions.has("usage");
    el.historyBtn.hidden = !actions.has("history");

    // CLI selector
    const usable = (snap.providers || []).filter(function (p) { return p.installed && p.available; });
    el.cliWrap.hidden = usable.length === 0;
    clearChildren(el.cliSelect);
    usable.forEach(function (p) {
      const opt = document.createElement("option");
      opt.value = p.name;
      opt.textContent = p.name;
      opt.selected = p.name === snap.selected_provider;
      el.cliSelect.appendChild(opt);
    });
    el.cliSelect.disabled = sessionExpired || isBusy || !actions.has("cli");

    // Model control
    const prov = activeProviderObj(snap);
    const fixed = prov && prov.model_fixed ? prov.model_fixed : null;
    const canModel = actions.has("model") && prov && !fixed;
    el.modelWrap.hidden = !fixed && !canModel;
    el.modelFixed.hidden = !fixed;
    el.modelSelect.hidden = !canModel;
    el.modelCustomForm.hidden = !(canModel && prov.model_allowed === null);
    if (fixed) {
      el.modelFixed.textContent = fixed + " (fixed)";
    } else if (canModel) {
      const curModel = snap.tuning ? snap.tuning.model : null;
      clearChildren(el.modelSelect);
      const defOpt = document.createElement("option");
      defOpt.value = "";
      defOpt.textContent = "Service default";
      defOpt.selected = curModel === null;
      el.modelSelect.appendChild(defOpt);
      const list = Array.isArray(prov.model_allowed) ? prov.model_allowed : (prov.model_preferences || []);
      const seen = new Set();
      list.forEach(function (m) {
        seen.add(m);
        const opt = document.createElement("option");
        opt.value = m;
        opt.textContent = m;
        opt.selected = curModel === m;
        el.modelSelect.appendChild(opt);
      });
      if (curModel && !seen.has(curModel)) {
        const opt = document.createElement("option");
        opt.value = curModel;
        opt.textContent = curModel;
        opt.selected = true;
        el.modelSelect.appendChild(opt);
      }
      el.modelSelect.disabled = sessionExpired || isBusy;
      el.modelCustomInput.disabled = sessionExpired || isBusy;
      el.modelCustomInput.value = curModel || "";
    }

    // Effort selector
    const efforts = prov && Array.isArray(prov.efforts) ? prov.efforts : [];
    el.effortWrap.hidden = efforts.length === 0;
    if (efforts.length > 0) {
      const curEff = snap.tuning ? snap.tuning.effort : null;
      clearChildren(el.effortSelect);
      const defOpt = document.createElement("option");
      defOpt.value = "__service_default__";
      defOpt.textContent = "Service default";
      defOpt.selected = curEff === null;
      el.effortSelect.appendChild(defOpt);
      efforts.forEach(function (eff) {
        const opt = document.createElement("option");
        opt.value = eff;
        opt.textContent = eff === "" ? "CLI default" : eff;
        opt.selected = curEff === eff;
        el.effortSelect.appendChild(opt);
      });
      el.effortSelect.disabled = sessionExpired || isBusy || !actions.has("effort");
    }

    // Memory & Recall controls
    const limits = snap.history_limits || {};
    const turnsMax = typeof limits.turns_max === "number" ? limits.turns_max : 0;
    el.memoryWrap.hidden = turnsMax <= 0;
    if (turnsMax > 0) {
      const curTurns = snap.tuning ? snap.tuning.history_turns : null;
      clearChildren(el.memorySelect);
      const defTurns = typeof limits.turns_default === "number" ? limits.turns_default : null;
      const presets = [
        { label: defTurns !== null ? "Service default (" + defTurns + "t)" : "Service default", val: "__default__" },
        { label: "Off (0 — still saves)", val: "0" },
      ];
      [1, 3, 5, 10, 20, 40, 64].forEach(function (n) {
        if (n <= turnsMax) presets.push({ label: n + (n === 1 ? " turn" : " turns"), val: String(n) });
      });
      if (presets.every(function (p) { return p.val !== String(turnsMax); })) {
        presets.push({ label: turnsMax + " turns (max)", val: String(turnsMax) });
      }
      presets.forEach(function (p) {
        const opt = document.createElement("option");
        opt.value = p.val;
        opt.textContent = p.label;
        opt.selected = (p.val === "__default__" && curTurns === null) || (curTurns !== null && p.val === String(curTurns));
        el.memorySelect.appendChild(opt);
      });
      el.memorySelect.disabled = sessionExpired || isBusy || !actions.has("memory");
      const recallOn = curTurns !== 0;
      el.recallBtn.textContent = recallOn ? "Recall: On" : "Recall: Off";
      el.recallBtn.setAttribute("aria-pressed", recallOn ? "true" : "false");
      el.recallBtn.disabled = sessionExpired || isBusy || !actions.has("memory");
    }

    // Activity toggle (allowed while active)
    el.activityWrap.hidden = !actions.has("activity");
    const actOn = Boolean(snap.activity_enabled);
    el.activityBtn.textContent = actOn ? "Activity: On" : "Activity: Off";
    el.activityBtn.setAttribute("aria-pressed", actOn ? "true" : "false");
    el.activityBtn.disabled = sessionExpired;

    updateComposerState();
  }

  // ---- Turn card management ----

  function getOrCreateTurnCard(turnId, provider) {
    let card = turnCards.get(turnId);
    if (card) return card;

    el.emptyState.hidden = true;
    const root = makeEl("article", "msg msg-assistant");
    const meta = makeEl("div", "msg-meta");
    const title = makeEl("span", "", (provider || "agent") + " · thinking…");
    const cardStop = makeEl("button", "btn btn-sm btn-danger", "Stop");
    cardStop.type = "button";
    cardStop.addEventListener("click", function () {
      requestStop(turnId);
    });
    meta.appendChild(title);
    meta.appendChild(cardStop);

    const activityDetails = makeEl("details", "activity-card");
    activityDetails.hidden = true;
    activityDetails.open = true;
    const activitySummary = makeEl("summary", "", "Activity");
    const activityList = makeEl("ul", "activity-list");
    activityDetails.appendChild(activitySummary);
    activityDetails.appendChild(activityList);

    const body = makeEl("div", "msg-body");
    const footer = makeEl("div", "turn-footer");

    root.appendChild(meta);
    root.appendChild(activityDetails);
    root.appendChild(body);
    root.appendChild(footer);
    el.timeline.appendChild(root);

    card = {
      turnId: turnId,
      provider: provider || "agent",
      root: root,
      title: title,
      cardStop: cardStop,
      activityDetails: activityDetails,
      activitySummary: activitySummary,
      activityList: activityList,
      body: body,
      footer: footer,
      steps: [],
      stepIndexByCallId: new Map(),
      segmentId: null,
      draft: "",
      dirty: false,
      settled: false,
    };
    turnCards.set(turnId, card);
    maybeAutoScroll();
    return card;
  }

  function renderActivity(card, terminalLabel) {
    if (!snapshot || !snapshot.activity_enabled || card.steps.length === 0) {
      card.activityDetails.hidden = true;
      return;
    }
    card.activityDetails.hidden = false;
    const total = card.steps.length;
    const prefix = "Activity (" + card.provider + ")";
    card.activitySummary.textContent = terminalLabel
      ? prefix + " · " + terminalLabel + " · " + total + (total === 1 ? " step" : " steps")
      : prefix + " · " + total + (total === 1 ? " step" : " steps");
    clearChildren(card.activityList);
    const start = Math.max(0, total - MAX_ACTIVITY_STEPS);
    if (start > 0) {
      card.activityList.appendChild(makeEl("li", "", "… +" + start + " earlier steps"));
    }
    for (let i = start; i < total; i += 1) {
      const st = card.steps[i];
      const glyph = st.state === "completed" ? "✓" : "⏳";
      const label = st.kind === "input" ? "input received" : (st.name || st.kind || "tool");
      card.activityList.appendChild(makeEl("li", "", (i + 1) + ". " + glyph + " " + label));
    }
  }

  function addActivityStep(card, step) {
    // Names and states only; ignore step.outcome per design §6.3.
    const callId = step.call_id || null;
    if (callId && card.stepIndexByCallId.has(callId)) {
      const idx = card.stepIndexByCallId.get(callId);
      card.steps[idx] = {
        kind: step.kind || card.steps[idx].kind,
        name: step.name || card.steps[idx].name,
        state: step.state || "completed",
      };
    } else {
      const idx = card.steps.length;
      card.steps.push({
        kind: step.kind || "tool",
        name: step.name || null,
        state: step.state || "started",
      });
      if (callId) card.stepIndexByCallId.set(callId, idx);
    }
    renderActivity(card, null);
  }

  function scheduleDraftFlush() {
    if (renderScheduled) return;
    renderScheduled = true;
    window.requestAnimationFrame(function () {
      renderScheduled = false;
      turnCards.forEach(function (card) {
        if (card.dirty && !card.settled) {
          card.dirty = false;
          renderMarkdown(card.body, card.draft);
        }
      });
      maybeAutoScroll();
    });
  }

  function markReceipt(turnId) {
    const bubble = promptBubbles.get(turnId);
    if (!bubble || bubble.dataset.receipt === "1") return;
    bubble.dataset.receipt = "1";
    const meta = bubble.querySelector(".msg-meta");
    if (meta) {
      meta.appendChild(makeEl("span", "receipt-badge", "👀"));
    }
  }

  function attachCheckStatusButton(container, turnId, targetCard) {
    const btn = makeEl("button", "btn btn-sm", "Check status");
    btn.type = "button";
    btn.addEventListener("click", async function () {
      btn.disabled = true;
      btn.textContent = "Checking…";
      try {
        const res = await apiFetch(connBase() + "/check", {
          method: "POST",
          body: JSON.stringify({ turn_id: turnId }),
        });
        if (!res.ok) {
          const msg = res.data && res.data.error ? res.data.error.message : "Status check unavailable.";
          container.appendChild(makeEl("div", "turn-warning", msg));
          btn.remove();
          return;
        }
        renderStatusCheckResult(res.data, container, targetCard);
        btn.remove();
      } catch (_e) {
        container.appendChild(makeEl("div", "turn-warning", "Could not reach gateway to check status."));
        btn.remove();
      }
    });
    container.appendChild(btn);
  }

  function renderStatusCheckResult(result, container, targetCard) {
    if (!result) return;
    if (result.outcome === "running") {
      container.appendChild(makeEl("div", "turn-warning", "Run is still in progress."));
      return;
    }
    if (result.outcome === "completed") {
      const text = result.final_text && result.final_text.trim() ? result.final_text : "Completed without text.";
      if (targetCard) {
        renderMarkdown(targetCard.body, text);
        targetCard.title.textContent = targetCard.provider + " · completed (recovered)";
      } else {
        const box = makeEl("div", "msg-body");
        renderMarkdown(box, text);
        container.appendChild(box);
      }
      return;
    }
    if (result.outcome === "cancelled") {
      container.appendChild(makeEl("div", "turn-warning", "⏹ Stopped."));
      return;
    }
    if (result.outcome === "failed") {
      if (result.storage_failed) {
        container.appendChild(makeEl("div", "turn-warning", "Could not save this exchange."));
        if (result.final_text && result.final_text.trim()) {
          const box = makeEl("div", "msg-body");
          renderMarkdown(box, result.final_text);
          container.appendChild(box);
        }
        return;
      }
      const msg = result.error_message || ("Run failed · " + (result.error_code || "run_failed"));
      container.appendChild(makeEl("div", "turn-error", msg));
      return;
    }
    container.appendChild(makeEl("div", "turn-warning", UNCERTAIN_TEXT));
  }

  function settleTurn(card, terminal) {
    card.settled = true;
    card.cardStop.hidden = true;
    if (activeTurnId === card.turnId) {
      activeTurnId = null;
    }
    clearChildren(card.footer);

    const outcome = terminal.outcome || "uncertain";
    renderActivity(card, outcome);
    card.activityDetails.open = false;

    if (outcome === "completed") {
      card.title.textContent = card.provider;
      const text = terminal.final_text && terminal.final_text.trim() ? terminal.final_text : "Completed without text.";
      renderMarkdown(card.body, text);
    } else if (outcome === "cancelled") {
      card.title.textContent = card.provider + " · stopped";
      if (card.draft && card.draft.trim()) {
        renderMarkdown(card.body, card.draft + "\n\n⏹ Stopped.");
      } else {
        renderMarkdown(card.body, "⏹ Stopped.");
      }
    } else if (outcome === "failed") {
      card.title.textContent = card.provider + " · failed";
      if (terminal.storage_failed) {
        card.footer.appendChild(makeEl("div", "turn-warning", "Could not save this exchange."));
        if (terminal.final_text && terminal.final_text.trim()) {
          renderMarkdown(card.body, terminal.final_text);
        } else {
          clearChildren(card.body);
          const msg = terminal.error_message || "Run failed · storage_failed";
          card.footer.appendChild(makeEl("div", "turn-error", msg));
        }
      } else {
        clearChildren(card.body);
        const msg = terminal.error_message || ("Run failed · " + (terminal.error_code || "run_failed"));
        card.footer.appendChild(makeEl("div", "turn-error", msg));
      }
    } else {
      card.title.textContent = card.provider + " · outcome unknown";
      clearChildren(card.body);
      card.footer.appendChild(makeEl("div", "turn-warning", UNCERTAIN_TEXT));
      if (terminal.can_check_status) {
        attachCheckStatusButton(card.footer, card.turnId, card);
      }
    }
    updateComposerState();
    maybeAutoScroll();
  }

  function hydrateFromSnapshotPayload(payload) {
    if (!payload || !payload.snapshot) return;
    renderSnapshot(payload.snapshot);
    streamCursor = payload.cursor || null;

    if (!sessionExpired) {
      clearBanners();
    }

    const turn = payload.turn || null;
    if (!turn && !payload.snapshot.active_turn_id) {
      activeTurnId = null;
      updateComposerState();
    }
    if (turn && turn.turn_id) {
      const card = getOrCreateTurnCard(turn.turn_id, turn.provider);
      if (Array.isArray(turn.activity)) {
        card.steps = [];
        card.stepIndexByCallId.clear();
        turn.activity.forEach(function (step) { addActivityStep(card, step); });
      }
      if (turn.draft) {
        card.segmentId = turn.segment_id || "0";
        card.draft = turn.draft;
        renderMarkdown(card.body, turn.draft);
      }
      if (turn.terminal) {
        settleTurn(card, turn.terminal);
      } else if (turn.phase === "uncertain") {
        settleTurn(card, { outcome: "uncertain", can_check_status: false });
      } else if (turn.phase === "busy") {
        card.settled = true;
        card.cardStop.hidden = true;
        if (activeTurnId === card.turnId) activeTurnId = null;
        card.title.textContent = card.provider + " · busy";
        clearChildren(card.footer);
        card.footer.appendChild(makeEl("div", "turn-warning", BUSY_EXTERNAL_TEXT));
        renderActivity(card, "busy");
        card.activityDetails.open = false;
        updateComposerState();
      } else if (turn.phase === "rejected") {
        card.settled = true;
        card.cardStop.hidden = true;
        if (activeTurnId === card.turnId) activeTurnId = null;
        card.title.textContent = card.provider + " · rejected";
        clearChildren(card.footer);
        card.footer.appendChild(makeEl("div", "turn-error", "Request rejected."));
        renderActivity(card, "rejected");
        card.activityDetails.open = false;
        updateComposerState();
      } else if (turn.phase === "thinking" || turn.phase === "accepted" || turn.phase === "stopping") {
        activeTurnId = turn.turn_id;
        card.cardStop.hidden = false;
        if (turn.phase === "stopping") {
          card.cardStop.disabled = true;
          card.cardStop.textContent = "Stopping…";
          el.stopBtn.disabled = true;
          el.stopBtn.textContent = "Stopping…";
        }
        updateComposerState();
      } else {
        card.settled = true;
        card.cardStop.hidden = true;
        if (activeTurnId === card.turnId) activeTurnId = null;
        updateComposerState();
      }
    }

    const checks = Array.isArray(payload.checks) ? payload.checks : [];
    checks.forEach(function (tid) {
      if (turnCards.has(tid)) return;
      showBanner(
        "warn",
        "A previous run was interrupted before finishing. Check status before repeating.",
        "Check status",
        async function (bannerBox) {
          try {
            const res = await apiFetch(connBase() + "/check", {
              method: "POST",
              body: JSON.stringify({ turn_id: tid }),
            });
            if (res.ok) {
              renderStatusCheckResult(res.data, bannerBox, null);
            } else {
              const msg = res.data && res.data.error ? res.data.error.message : "Status check unavailable.";
              bannerBox.appendChild(makeEl("span", "", msg));
            }
          } catch (_e) {
            bannerBox.appendChild(makeEl("span", "", "Status check failed."));
          }
        }
      );
    });
  }

  // ---- SSE stream ----

  function clearReconnectTimer() {
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  }

  function closeEventSource() {
    clearReconnectTimer();
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
    streamConnected = false;
  }

  function scheduleStreamReconnect() {
    if (sessionExpired || !activeConnId || reconnectTimer !== null) return;
    const exp = Math.min(RECONNECT_MAX_MS, RECONNECT_BASE_MS * Math.pow(2, Math.min(reconnectAttempt, 6)));
    reconnectAttempt += 1;
    // Bounded exponential backoff + jitter; read-only GET resync only, never POST retry.
    const delayMs = Math.round(exp * (0.5 + Math.random() * 0.5));
    setStatusPill("Reconnecting…", "status-reconnecting");
    updateComposerState();
    reconnectTimer = window.setTimeout(function () {
      reconnectTimer = null;
      if (sessionExpired || !activeConnId) return;
      loadSnapshotAndStream();
    }, delayMs);
  }

  function openEventSource() {
    closeEventSource();
    if (sessionExpired || !activeConnId) return;
    const url = connBase() + "/events" + (streamCursor ? "?after=" + encodeURIComponent(streamCursor) : "");
    const es = new EventSource(url);
    eventSource = es;

    es.onopen = function () {
      if (eventSource !== es) return;
      reconnectAttempt = 0;
      clearReconnectTimer();
      streamConnected = true;
      setStatusPill("Connected", "status-ready");
      updateComposerState();
    };

    es.onerror = async function () {
      if (eventSource !== es) return;
      streamConnected = false;
      if (sessionExpired) return;
      setStatusPill("Reconnecting…", "status-reconnecting");
      updateComposerState();
      try {
        const probe = await apiFetch("/api/session", { method: "GET" });
        if (probe.ok && probe.data && probe.data.csrf) {
          csrfToken = probe.data.csrf;
        }
      } catch (_e) {
        // Transient network disconnect; reopen below if EventSource closed permanently.
      }
      if (sessionExpired || eventSource !== es) return;
      if (es.readyState === EventSource.CLOSED) {
        closeEventSource();
        scheduleStreamReconnect();
      }
    };

    function bind(name, handler) {
      es.addEventListener(name, function (ev) {
        if (ev.lastEventId) streamCursor = ev.lastEventId;
        let data = {};
        if (ev.data) {
          try {
            data = JSON.parse(ev.data);
          } catch (_e) {
            return;
          }
        }
        handler(data);
      });
    }

    bind("StateChanged", function (ev) {
      if (ev.snapshot) renderSnapshot(ev.snapshot);
    });

    bind("TurnStarted", function (ev) {
      activeTurnId = ev.turn_id;
      if (pendingUserPromptEl && !promptBubbles.has(ev.turn_id)) {
        promptBubbles.set(ev.turn_id, pendingUserPromptEl);
        pendingUserPromptEl = null;
      }
      const card = getOrCreateTurnCard(ev.turn_id, ev.provider);
      card.cardStop.hidden = ev.cancellable === false;
      updateComposerState();
    });

    bind("TurnAccepted", function (ev) {
      markReceipt(ev.turn_id);
      const card = turnCards.get(ev.turn_id);
      if (card && !card.settled) {
        card.title.textContent = card.provider + " · working…";
      }
    });

    bind("TurnBusy", function (ev) {
      if (ev.scope === "external") {
        const card = turnCards.get(ev.turn_id);
        if (card) {
          card.settled = true;
          card.cardStop.hidden = true;
          card.title.textContent = card.provider + " · busy";
          card.footer.appendChild(makeEl("div", "turn-warning", BUSY_EXTERNAL_TEXT));
        } else {
          appendNotice(BUSY_EXTERNAL_TEXT);
        }
        if (activeTurnId === ev.turn_id) activeTurnId = null;
        updateComposerState();
      } else {
        appendNotice(BUSY_OWN_TEXT);
      }
    });

    bind("TurnRejected", function (ev) {
      const msg = ev.message || ("Request rejected · " + (ev.reason_code || "rejected"));
      const card = turnCards.get(ev.turn_id);
      if (card) {
        card.settled = true;
        card.cardStop.hidden = true;
        card.title.textContent = card.provider + " · rejected";
        card.footer.appendChild(makeEl("div", "turn-error", msg));
      } else {
        appendNotice(msg);
      }
      if (activeTurnId === ev.turn_id) activeTurnId = null;
      updateComposerState();
    });

    bind("TurnStopping", function (ev) {
      const card = turnCards.get(ev.turn_id);
      if (card) {
        card.cardStop.disabled = true;
        card.cardStop.textContent = "Stopping…";
      }
      if (activeTurnId === ev.turn_id) {
        el.stopBtn.disabled = true;
        el.stopBtn.textContent = "Stopping…";
      }
    });

    bind("TurnProgress", function (ev) {
      const card = turnCards.get(ev.turn_id);
      if (card && !card.settled) {
        addActivityStep(card, ev);
        maybeAutoScroll();
      }
    });

    bind("TurnTextDelta", function (ev) {
      const card = turnCards.get(ev.turn_id);
      if (!card || card.settled) return;
      if (card.segmentId !== ev.segment_id) {
        card.segmentId = ev.segment_id;
        card.draft = "";
      }
      card.draft += typeof ev.delta === "string" ? ev.delta : "";
      card.dirty = true;
      scheduleDraftFlush();
    });

    bind("TurnTextReplace", function (ev) {
      const card = turnCards.get(ev.turn_id);
      if (!card || card.settled) return;
      card.segmentId = ev.segment_id;
      card.draft = typeof ev.text === "string" ? ev.text : "";
      card.dirty = true;
      scheduleDraftFlush();
    });

    bind("TurnTerminal", function (ev) {
      const card = getOrCreateTurnCard(ev.turn_id, snapshot ? snapshot.selected_provider : "agent");
      settleTurn(card, ev);
    });

    bind("reset", async function () {
      closeEventSource();
      setStatusPill("Resyncing…", "status-reconnecting");
      updateComposerState();
      await loadSnapshotAndStream();
    });
  }

  // ---- User actions ----

  async function requestStop(turnId) {
    const tid = turnId || activeTurnId;
    if (!tid || sessionExpired) return;
    el.stopBtn.disabled = true;
    el.stopBtn.textContent = "Stopping…";
    const card = turnCards.get(tid);
    if (card) {
      card.cardStop.disabled = true;
      card.cardStop.textContent = "Stopping…";
    }
    try {
      await apiFetch(connBase() + "/stop", {
        method: "POST",
        body: JSON.stringify({ turn_id: tid }),
      });
    } catch (_e) {
      // Stream or snapshot will reflect authoritative state.
    }
  }

  async function submitPrompt() {
    if (sessionExpired || !snapshot || !streamConnected || activeTurnId) return;
    const text = el.promptInput.value;
    if (!text.trim()) return;

    if (!pendingDraftKey) {
      pendingDraftKey = randomHex32();
    }
    const dedupKey = pendingDraftKey;
    const revision = snapshot.revision;

    el.emptyState.hidden = true;
    const userBubble = makeEl("article", "msg msg-user");
    const meta = makeEl("div", "msg-meta");
    meta.appendChild(makeEl("span", "", "You"));
    const body = makeEl("div", "msg-body");
    renderMarkdown(body, text);
    userBubble.appendChild(meta);
    userBubble.appendChild(body);
    el.timeline.appendChild(userBubble);
    pendingUserPromptEl = userBubble;
    el.promptInput.value = "";
    pinnedToBottom = true;
    maybeAutoScroll();

    try {
      const res = await apiFetch(connBase() + "/send", {
        method: "POST",
        body: JSON.stringify({ text: text, dedup_key: dedupKey, revision: revision }),
      });
      if (res.ok && res.data && res.data.turn_id) {
        pendingDraftKey = null;
        if (!promptBubbles.has(res.data.turn_id)) {
          promptBubbles.set(res.data.turn_id, userBubble);
          if (pendingUserPromptEl === userBubble) pendingUserPromptEl = null;
        }
        return;
      }
      pendingUserPromptEl = null;
      const err = res.data && res.data.error ? res.data.error : null;
      if (res.status === 409 && err && err.code === "busy") {
        userBubble.remove();
        el.promptInput.value = text;
        appendNotice(err.scope === "external" ? BUSY_EXTERNAL_TEXT : BUSY_OWN_TEXT);
        return;
      }
      if (res.status === 409 && err && err.code === "stale_revision") {
        userBubble.remove();
        el.promptInput.value = text;
        pendingDraftKey = null;
        appendNotice("Settings changed in another tab; refreshed state.");
        await refreshSnapshotOnly();
        return;
      }
      if (res.status >= 400 && res.status < 500) {
        userBubble.remove();
        el.promptInput.value = text;
        pendingDraftKey = null;
        appendNotice((err && err.message) || "Request rejected.");
        return;
      }
      pendingDraftKey = null;
      appendNotice(UNCERTAIN_TEXT);
    } catch (_e) {
      pendingUserPromptEl = null;
      pendingDraftKey = null;
      appendNotice(UNCERTAIN_TEXT);
    }
  }

  async function applySetting(endpoint, value, successNotice) {
    if (sessionExpired || !snapshot) return;
    try {
      const res = await apiFetch(connBase() + "/" + endpoint, {
        method: "POST",
        body: JSON.stringify({
          value: value,
          dedup_key: randomHex32(),
          revision: snapshot.revision,
        }),
      });
      if (res.ok && res.data && res.data.snapshot) {
        renderSnapshot(res.data.snapshot);
        if (successNotice) appendNotice(successNotice(res.data.snapshot));
        return;
      }
      const err = res.data && res.data.error ? res.data.error : null;
      if (res.status === 409 && err && err.code === "stale_revision") {
        await refreshSnapshotOnly();
        appendNotice("State refreshed; please repeat the change.");
        return;
      }
      appendNotice((err && err.message) || "Setting update failed.");
      renderSnapshot(snapshot);
    } catch (_e) {
      appendNotice("Could not update setting.");
      renderSnapshot(snapshot);
    }
  }

  // ---- Drawers ----

  function openDrawer(title, triggerEl) {
    lastFocusedBeforeDrawer = triggerEl || document.activeElement;
    el.drawerTitle.textContent = title;
    clearChildren(el.drawerBody);
    el.drawerBackdrop.hidden = false;
    el.drawer.hidden = false;
    el.drawerClose.focus();
  }

  function closeDrawer() {
    if (el.drawer.hidden) return;
    el.drawer.hidden = true;
    el.drawerBackdrop.hidden = true;
    if (lastFocusedBeforeDrawer && typeof lastFocusedBeforeDrawer.focus === "function") {
      lastFocusedBeforeDrawer.focus();
    }
    lastFocusedBeforeDrawer = null;
  }

  async function openUsageDrawer() {
    openDrawer("Usage", el.usageBtn);
    el.drawerBody.appendChild(makeEl("p", "", "Loading usage…"));
    try {
      const res = await apiFetch(connBase() + "/usage", { method: "GET" });
      clearChildren(el.drawerBody);
      if (!res.ok || !res.data) {
        el.drawerBody.appendChild(makeEl("p", "", "Usage unavailable."));
        return;
      }
      const last = res.data.last_run;
      const totals = res.data.session_totals_by_provider || {};
      if (!last && Object.keys(totals).length === 0) {
        el.drawerBody.appendChild(makeEl("p", "", "No usage recorded since this client started."));
        return;
      }
      if (last) {
        const sec = makeEl("div", "kv-section");
        const hdr = "Last run · " + last.provider + (last.usage_is_incomplete ? " (partial)" : "");
        sec.appendChild(makeEl("h3", "", hdr));
        const ul = makeEl("ul", "kv-list");
        if (last.model) ul.appendChild(makeEl("li", "", "Model: " + last.model));
        if (typeof last.duration_ms === "number") ul.appendChild(makeEl("li", "", "Duration: " + last.duration_ms + " ms"));
        if (typeof last.history_turns_included === "number") {
          ul.appendChild(makeEl("li", "", "History turns: " + last.history_turns_included + (last.history_truncated ? " (truncated)" : "")));
        }
        const counters = last.counters || {};
        Object.keys(counters).sort().forEach(function (k) {
          ul.appendChild(makeEl("li", "", k + ": " + counters[k]));
        });
        sec.appendChild(ul);
        el.drawerBody.appendChild(sec);
      }
      const provKeys = Object.keys(totals).sort();
      if (provKeys.length > 0) {
        const sec2 = makeEl("div", "kv-section");
        sec2.appendChild(makeEl("h3", "", "Session totals (since web start)"));
        const ul2 = makeEl("ul", "kv-list");
        provKeys.forEach(function (p) {
          const kv = Object.keys(totals[p] || {}).sort().map(function (k) { return k + "=" + totals[p][k]; }).join(", ");
          ul2.appendChild(makeEl("li", "", p + ": " + (kv || "0")));
        });
        sec2.appendChild(ul2);
        el.drawerBody.appendChild(sec2);
      }
    } catch (_e) {
      clearChildren(el.drawerBody);
      el.drawerBody.appendChild(makeEl("p", "", "Could not load usage."));
    }
  }

  function openSettingsDrawer() {
    openDrawer("Settings (read-only)", el.settingsBtn);
    if (!snapshot) {
      el.drawerBody.appendChild(makeEl("p", "", "Not connected."));
      return;
    }
    const sec1 = makeEl("div", "kv-section");
    sec1.appendChild(makeEl("h3", "", "Current state"));
    const ul1 = makeEl("ul", "kv-list");
    const tuning = snapshot.tuning || {};
    ul1.appendChild(makeEl("li", "", "Session: " + snapshot.startup_session));
    ul1.appendChild(makeEl("li", "", "Selected CLI: " + (snapshot.selected_provider || "none")));
    ul1.appendChild(makeEl("li", "", "Model: " + (tuning.model || "Service default")));
    ul1.appendChild(makeEl("li", "", "Effort: " + (tuning.effort === "" ? "CLI default" : (tuning.effort || "Service default"))));
    ul1.appendChild(makeEl("li", "", "Memory turns: " + (tuning.history_turns === null || tuning.history_turns === undefined ? "Service default" : String(tuning.history_turns))));
    ul1.appendChild(makeEl("li", "", "Activity: " + (snapshot.activity_enabled ? "On" : "Off")));
    sec1.appendChild(ul1);
    el.drawerBody.appendChild(sec1);

    const unavailable = (snapshot.providers || []).filter(function (p) { return !(p.installed && p.available); });
    if (unavailable.length > 0) {
      const secU = makeEl("div", "kv-section");
      secU.appendChild(makeEl("h3", "", "Unavailable CLIs"));
      const ulU = makeEl("ul", "kv-list");
      unavailable.forEach(function (p) {
        ulU.appendChild(makeEl("li", "", p.name + " (" + (p.reason || "unavailable") + ")"));
      });
      secU.appendChild(ulU);
      el.drawerBody.appendChild(secU);
    }

    const host = snapshot.settings || {};
    const sec2 = makeEl("div", "kv-section");
    sec2.appendChild(makeEl("h3", "", "Host settings (read-only)"));
    const ul2 = makeEl("ul", "kv-list");
    ul2.appendChild(makeEl("li", "", "Startup profile: " + (host.startup_profile || "default")));
    ul2.appendChild(makeEl("li", "", "Skip permissions: " + (host.skip_permissions ? "Yes" : "No")));
    ul2.appendChild(makeEl("li", "", "Local endpoint: " + (host.local_endpoint ? "Yes" : "No")));
    ul2.appendChild(makeEl("li", "", "MCP injection: " + (host.mcp_injection ? "On" : "Off")));
    ul2.appendChild(makeEl("li", "", "Capture: " + (host.capture ? "On" : "Off")));
    ul2.appendChild(makeEl("li", "", "Idle compaction: " + (host.idle_compaction ? "On" : "Off")));
    ul2.appendChild(makeEl("li", "", "Management groups: " + ((host.management_groups || []).join(", ") || "none")));
    sec2.appendChild(ul2);
    el.drawerBody.appendChild(sec2);

    const prov = activeProviderObj(snapshot);
    if (prov && ((prov.profiles || []).length > 0 || (prov.accounts || []).length > 0)) {
      const sec3 = makeEl("div", "kv-section");
      sec3.appendChild(makeEl("h3", "", "Discovered profiles & accounts (read-only)"));
      const ul3 = makeEl("ul", "kv-list");
      (prov.profiles || []).forEach(function (pr) {
        ul3.appendChild(makeEl("li", "", "Profile: " + pr.name + (pr.local ? " (local)" : "")));
      });
      (prov.accounts || []).forEach(function (ac) {
        ul3.appendChild(makeEl("li", "", "Account: " + ac.name + " [" + ac.state + "]"));
      });
      sec3.appendChild(ul3);
      el.drawerBody.appendChild(sec3);
    }

    el.drawerBody.appendChild(
      makeEl("p", "", "Read-only. Manage sessions, accounts, profiles, and host settings on the CLI.")
    );
  }

  async function loadHistoryPage(beforeCursor, appendMode) {
    const q = "?limit=5" + (beforeCursor ? "&before=" + encodeURIComponent(beforeCursor) : "");
    const res = await apiFetch(connBase() + "/history" + q, { method: "GET" });
    if (!appendMode) clearChildren(el.drawerBody);
    if (!res.ok || !res.data) {
      const msg = res.data && res.data.error ? res.data.error.message : "History unavailable.";
      el.drawerBody.appendChild(makeEl("p", "", msg));
      if (beforeCursor) {
        const reloadBtn = makeEl("button", "btn btn-sm", "Reload from page 1");
        reloadBtn.type = "button";
        reloadBtn.addEventListener("click", function () { loadHistoryPage(null, false); });
        el.drawerBody.appendChild(reloadBtn);
      }
      return;
    }
    const rows = Array.isArray(res.data.exchanges) ? res.data.exchanges : [];
    if (!appendMode && rows.length === 0) {
      const sess = snapshot ? snapshot.startup_session : "session";
      el.drawerBody.appendChild(makeEl("p", "", "No saved exchanges yet in " + sess + "."));
      return;
    }
    rows.forEach(function (row) {
      const card = makeEl("div", "history-item");
      card.appendChild(makeEl("div", "history-ts", row.completed_at || ""));
      card.appendChild(makeEl("strong", "", "You: " + (row.prompt || "")));
      const ans = makeEl("div", "msg-body");
      renderMarkdown(ans, row.response || "");
      card.appendChild(ans);
      el.drawerBody.appendChild(card);
    });
    if (res.data.has_more && res.data.next_cursor) {
      const olderBtn = makeEl("button", "btn btn-sm", "Load older");
      olderBtn.type = "button";
      olderBtn.addEventListener("click", function () {
        olderBtn.remove();
        loadHistoryPage(res.data.next_cursor, true);
      });
      el.drawerBody.appendChild(olderBtn);
    }
  }

  function openHistoryDrawer() {
    openDrawer("History (read-only)", el.historyBtn);
    el.drawerBody.appendChild(makeEl("p", "", "Loading history…"));
    loadHistoryPage(null, false);
  }

  function openHelpDrawer() {
    openDrawer("Help", el.helpBtn);
    const sec = makeEl("div", "kv-section");
    sec.appendChild(makeEl("h3", "", "Keyboard & session model"));
    const ul = makeEl("ul", "kv-list");
    ul.appendChild(makeEl("li", "", "Enter sends on desktop; Shift+Enter inserts a newline."));
    ul.appendChild(makeEl("li", "", "Esc closes an open drawer, or stops an active run."));
    ul.appendChild(makeEl("li", "", "One agent, one served startup session. Manage sessions and host settings on the CLI."));
    sec.appendChild(ul);
    el.drawerBody.appendChild(sec);
  }

  // ---- Bootstrap ----

  async function refreshSnapshotOnly() {
    const res = await apiFetch(connBase() + "/snapshot", { method: "GET" });
    if (res.ok && res.data && res.data.snapshot) {
      renderSnapshot(res.data.snapshot);
    }
  }

  async function loadSnapshotAndStream() {
    let res;
    try {
      res = await apiFetch(connBase() + "/snapshot", { method: "GET" });
    } catch (_e) {
      if (!sessionExpired) {
        scheduleStreamReconnect();
      }
      return;
    }
    if (!res.ok || !res.data) {
      if (!sessionExpired) {
        if (res.status >= 500 || res.status === 429) {
          scheduleStreamReconnect();
        } else {
          setStatusPill("Unavailable", "status-expired");
          showBanner("error", "Could not load snapshot from gateway.");
        }
      }
      return;
    }
    hydrateFromSnapshotPayload(res.data);
    openEventSource();
  }

  async function bootstrap() {
    // Strip #launch=<token> from URL BEFORE decoding or exchanging it with POST /api/session.
    let launchToken = null;
    const hash = window.location.hash || "";
    if (hash.startsWith("#launch=")) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      try {
        launchToken = decodeURIComponent(hash.slice("#launch=".length));
      } catch (_e) {
        launchToken = null;
      }
    }

    let authRes = null;
    if (launchToken) {
      try {
        authRes = await apiFetch("/api/session", {
          method: "POST",
          body: JSON.stringify({ launch_token: launchToken }),
          suppressExpired: true,
        });
      } catch (_e) {
        // Exchange response may have been lost after cookie issuance; recover via GET below, never retry POST.
        authRes = null;
      }
    }

    if (!authRes || !authRes.ok || !authRes.data || !authRes.data.csrf) {
      try {
        authRes = await apiFetch("/api/session", {
          method: "GET",
          suppressExpired: true,
        });
      } catch (_e) {
        setStatusPill("Offline", "status-expired");
        showBanner("error", "Could not reach local Web UI gateway.");
        return;
      }
    }

    if (!authRes.ok || !authRes.data || !authRes.data.csrf) {
      handleSessionExpired();
      return;
    }
    csrfToken = authRes.data.csrf;

    const connRes = await apiFetch("/api/connections", { method: "GET" });
    if (!connRes.ok || !connRes.data || !Array.isArray(connRes.data.connections) || connRes.data.connections.length === 0) {
      showBanner("error", "No authorized backend connections available.");
      return;
    }
    connections = connRes.data.connections;
    activeConnId = connections[0].id;
    if (connections.length > 1) {
      el.connSelect.hidden = false;
      clearChildren(el.connSelect);
      connections.forEach(function (c) {
        const opt = document.createElement("option");
        opt.value = c.id;
        opt.textContent = c.label;
        opt.selected = c.id === activeConnId;
        el.connSelect.appendChild(opt);
      });
    } else {
      el.connSelect.hidden = true;
    }

    await loadSnapshotAndStream();
  }

  // ---- Event wiring ----

  el.composerForm.addEventListener("submit", function (ev) {
    ev.preventDefault();
    submitPrompt();
  });

  el.promptInput.addEventListener("keydown", function (ev) {
    const isCoarse = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
    if (ev.key === "Enter" && !ev.shiftKey && !isCoarse) {
      ev.preventDefault();
      submitPrompt();
    }
  });

  el.stopBtn.addEventListener("click", function () {
    requestStop(activeTurnId);
  });

  el.cliSelect.addEventListener("change", function () {
    const chosen = el.cliSelect.value;
    applySetting("cli", chosen, function (snap) {
      return "Switched CLI to " + snap.selected_provider + " — session " + snap.startup_session + " kept; recalled text can reach this provider.";
    });
  });

  el.modelSelect.addEventListener("change", function () {
    const val = el.modelSelect.value === "" ? null : el.modelSelect.value;
    applySetting("model", val);
  });

  el.modelCustomForm.addEventListener("submit", function (ev) {
    ev.preventDefault();
    const raw = el.modelCustomInput.value.trim();
    applySetting("model", raw || null);
  });

  el.effortSelect.addEventListener("change", function () {
    const raw = el.effortSelect.value;
    applySetting("effort", raw === "__service_default__" ? null : raw);
  });

  el.memorySelect.addEventListener("change", function () {
    const raw = el.memorySelect.value;
    applySetting("memory", raw === "__default__" ? null : Number(raw));
  });

  el.recallBtn.addEventListener("click", function () {
    if (!snapshot) return;
    const curTurns = snapshot.tuning ? snapshot.tuning.history_turns : null;
    applySetting("memory", curTurns === 0 ? null : 0);
  });

  el.activityBtn.addEventListener("click", function () {
    if (!snapshot) return;
    applySetting("activity", !snapshot.activity_enabled);
  });

  el.usageBtn.addEventListener("click", openUsageDrawer);
  el.settingsBtn.addEventListener("click", openSettingsDrawer);
  el.historyBtn.addEventListener("click", openHistoryDrawer);
  el.helpBtn.addEventListener("click", openHelpDrawer);

  el.signoutBtn.addEventListener("click", async function () {
    closeEventSource();
    try {
      await apiFetch("/api/session", { method: "DELETE" });
    } catch (_e) {
      // Clear client state regardless.
    }
    handleSessionExpired();
  });

  el.mobileControlsBtn.addEventListener("click", function () {
    const open = el.controlsBar.classList.toggle("open");
    el.mobileControlsBtn.setAttribute("aria-expanded", open ? "true" : "false");
  });

  el.drawerClose.addEventListener("click", closeDrawer);
  el.drawerBackdrop.addEventListener("click", closeDrawer);

  el.chat.addEventListener("scroll", function () {
    pinnedToBottom = isNearBottom();
    if (pinnedToBottom) el.jumpLatest.hidden = true;
  });

  el.jumpLatest.addEventListener("click", function () {
    pinnedToBottom = true;
    maybeAutoScroll();
  });

  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") {
      if (!el.drawer.hidden) {
        ev.preventDefault();
        closeDrawer();
      } else if (activeTurnId) {
        ev.preventDefault();
        requestStop(activeTurnId);
      }
    }
  });

  bootstrap();
})();
