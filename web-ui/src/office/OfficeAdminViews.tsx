/* Clean-room Capability-Gated Admin Views: Roster Lifecycle (Pause/Resume/Retire), Hire Sheet, Coops + Show-Once Secret */
import { For, Show, createEffect, createMemo, createSignal } from "solid-js";
import { Copy, KeyRound, Lock, Plus, RefreshCw } from "lucide-solid";
import { AgentAvatar } from "../components/AgentAvatar";
import { Pill } from "../shared/Pill";
import { copyText } from "../lib/clipboard";
import { agentMood, providerColorHint } from "./OfficeChatView";
import { ConfirmModal } from "./OfficeViews";
import type {
  CliKind,
  CoopCreateResponse,
  CoopItem,
  EffortKind,
  OfficeAgent,
  OfficeSnapshot,
  PortType,
} from "./types";

const CLIS: CliKind[] = ["claude", "codex", "agy", "grok"];
const PORTS: PortType[] = ["headless", "openshell", "tmux"];
const EFFORTS: EffortKind[] = ["low", "medium", "high"];
const NAME_RE = /^[a-z0-9][a-z0-9-]{0,62}$/;

/* ---- 1. Admin: Agents & Lifecycle (Pause / Resume / Retire + Hire) ---- */
export function AdminAgentsView(props: {
  snapshot: OfficeSnapshot;
  leadName: string | null;
  canHire: boolean;
  queuedHires: string[];
  onRefresh: () => void;
  onHire: (
    input: {
      agent: string;
      cli: CliKind;
      port_type: PortType;
      model?: string;
      effort?: EffortKind;
    },
    capturedRev: number,
  ) => Promise<boolean>;
  onPauseResume: (
    agent: string,
    action: "pause" | "resume",
    capturedRev: number,
  ) => Promise<boolean>;
  onRetire: (
    agent: string,
    typedName: string,
    capturedRev: number,
  ) => Promise<boolean>;
}) {
  const [showHire, setShowHire] = createSignal(false);
  const [hireName, setHireName] = createSignal("");
  const [hireCli, setHireCli] = createSignal<CliKind>("claude");
  const [hirePort, setHirePort] = createSignal<PortType>("headless");
  const [hireModel, setHireModel] = createSignal("");
  const [hireEffort, setHireEffort] = createSignal<EffortKind | "">("");
  const [hireRev, setHireRev] = createSignal(0);

  const [retireTarget, setRetireTarget] = createSignal<null | {
    agent: OfficeAgent;
    capturedRev: number;
  }>(null);
  const [typedRetire, setTypedRetire] = createSignal("");

  const [pauseTarget, setPauseTarget] = createSignal<null | {
    agent: OfficeAgent;
    action: "pause" | "resume";
    capturedRev: number;
  }>(null);

  const [busy, setBusy] = createSignal(false);

  const isLivePort = createMemo(
    () => hirePort() === "headless" || hirePort() === "openshell",
  );
  const advertisedModels = createMemo(
    () => (props.snapshot.hire_models && props.snapshot.hire_models[hireCli()]) || [],
  );

  createEffect(() => {
    const models = advertisedModels();
    if (!isLivePort() || !models.includes(hireModel())) {
      setHireModel("");
    }
    if (!isLivePort()) {
      setHireEffort("");
    }
  });

  const hireNameValid = createMemo(() => {
    const n = hireName().trim();
    return (
      NAME_RE.test(n) &&
      !/^\d+$/.test(n) &&
      !props.snapshot.agents.some((a) => a.name === n)
    );
  });

  function openHire() {
    setHireName("");
    setHireCli("claude");
    setHirePort("headless");
    setHireModel("");
    setHireEffort("");
    setHireRev(props.snapshot.revision);
    setShowHire(true);
  }

  async function submitHire() {
    setBusy(true);
    const ok = await props.onHire(
      {
        agent: hireName().trim(),
        cli: hireCli(),
        port_type: hirePort(),
        model: isLivePort() && hireModel() ? hireModel() : undefined,
        effort:
          isLivePort() && hireEffort()
            ? (hireEffort() as EffortKind)
            : undefined,
      },
      hireRev(),
    );
    setBusy(false);
    if (ok) setShowHire(false);
  }

  async function submitRetire() {
    const t = retireTarget();
    if (!t) return;
    setBusy(true);
    const ok = await props.onRetire(t.agent.name, typedRetire(), t.capturedRev);
    setBusy(false);
    if (ok) {
      setRetireTarget(null);
      setTypedRetire("");
    }
  }

  async function submitPauseResume() {
    const t = pauseTarget();
    if (!t) return;
    setBusy(true);
    const ok = await props.onPauseResume(t.agent.name, t.action, t.capturedRev);
    setBusy(false);
    if (ok) setPauseTarget(null);
  }

  return (
    <div class="off-stage-col">
      <header class="off-toolbar">
        <div class="off-tb-left">
          <div class="off-tb-title-wrap">
            <div class="off-tb-title">
              <span>Agents &amp; Lifecycle</span>
              <span class="off-mpill is-lead">Admin granted</span>
            </div>
            <div class="off-tb-subtitle">
              Pause / Resume / Retire (typed confirmation) · Lead &amp; infrastructure rows are protected
            </div>
          </div>
        </div>
        <div class="off-tb-right">
          <button type="button" class="off-btn" onClick={() => props.onRefresh()}>
            <RefreshCw size={13} />
            <span>Refresh roster</span>
          </button>
          <Show when={props.canHire}>
            <button type="button" class="off-btn is-primary" onClick={openHire}>
              <Plus size={13} />
              <span>Hire agent</span>
            </button>
          </Show>
        </div>
      </header>

      <div class="off-stage-body off-rel">
        <div class="off-stage-scroll">
          <div class="off-overview-wrap">
            <Show when={props.queuedHires.length > 0}>
              <For each={props.queuedHires}>
                {(pendingName) => (
                  <div class="off-queue-banner">
                    <div>
                      <strong>{pendingName}</strong> —{" "}
                      <span class="off-accent-txt">Queued: waiting for the host</span>
                      <div class="off-muted-sm">
                        Refresh roster or wait for SSE reset to confirm enrolment.
                      </div>
                    </div>
                    <span class="off-mpill is-queued">queued</span>
                  </div>
                )}
              </For>
            </Show>

            <div class="off-section-bar">
              <div class="off-section-h">Colleagues</div>
              <span class="off-muted-sm">
                Lifecycle actions return 202 queued and confirm via snapshot
              </span>
            </div>

            <div class="off-panel-card off-list-card">
              <For each={props.snapshot.agents}>
                {(ag) => {
                  const isLead = () => ag.name === props.leadName;
                  const canPause = () => !ag.switching && ag.actions.includes("pause");
                  const canResume = () => !ag.switching && ag.actions.includes("resume");
                  const canRetire = () => !ag.switching && ag.actions.includes("retire");
                  return (
                    <div class="off-admin-row">
                      <div class="off-inline-flex off-min-0">
                        <AgentAvatar
                          size="xs"
                          mood={agentMood(ag, null)}
                          provider={providerColorHint(ag.name)}
                        />
                        <div class="off-min-0">
                          <div class="off-mini-head">
                            <strong>{ag.name}</strong>
                            <Show when={isLead()}>
                              <Pill surface="matte" tone="vio" size="xs">
                                Lead
                              </Pill>
                            </Show>
                            <span
                              class={
                                "off-mpill " +
                                (ag.paused
                                  ? "is-paused"
                                  : ag.presence.state === "working"
                                    ? "is-working"
                                    : "is-idle")
                              }
                            >
                              {ag.paused ? "paused" : ag.presence.state}
                            </span>
                          </div>
                          <div class="off-mono off-dim-sm">
                            {ag.port_type} · actions: {ag.actions.join(", ")}
                          </div>
                          <Show when={ag.switching}>
                            {(sw) => <div class="off-mpill is-working">Switching {sw().from_port} → {sw().to_port}</div>}
                          </Show>
                        </div>
                      </div>
                      <div class="off-inline-flex">
                        <Show when={canPause()}>
                          <button
                            type="button"
                            class="off-btn"
                            onClick={() =>
                              setPauseTarget({
                                agent: ag,
                                action: "pause",
                                capturedRev: props.snapshot.revision,
                              })
                            }
                          >
                            Pause
                          </button>
                        </Show>
                        <Show when={canResume()}>
                          <button
                            type="button"
                            class="off-btn is-active"
                            onClick={() =>
                              setPauseTarget({
                                agent: ag,
                                action: "resume",
                                capturedRev: props.snapshot.revision,
                              })
                            }
                          >
                            Resume
                          </button>
                        </Show>
                        <Show
                          when={canRetire()}
                          fallback={
                            <span class="off-mpill is-neutral">
                              <Lock size={10} />
                              <span>Protected (no retire)</span>
                            </span>
                          }
                        >
                          <button
                            type="button"
                            class="off-btn off-btn-danger-soft"
                            onClick={() => {
                              setTypedRetire("");
                              setRetireTarget({
                                agent: ag,
                                capturedRev: props.snapshot.revision,
                              });
                            }}
                          >
                            Retire…
                          </button>
                        </Show>
                      </div>
                    </div>
                  );
                }}
              </For>
            </div>

            <div class="off-section-bar">
              <div class="off-section-h">Infrastructure Participants</div>
              <span class="off-muted-sm">
                System endpoints (api, host) are excluded from retirement
              </span>
            </div>
            <div class="off-panel-card off-list-card">
              <div class="off-admin-row">
                <div>
                  <strong>api</strong>{" "}
                  <span class="off-mpill is-neutral">infrastructure</span>
                  <div class="off-mono off-dim-sm">Gateway mailbox endpoint</div>
                </div>
                <span class="off-mpill is-neutral">
                  <Lock size={10} />
                  <span>No retire</span>
                </span>
              </div>
              <div class="off-admin-row">
                <div>
                  <strong>host</strong>{" "}
                  <span class="off-mpill is-neutral">infrastructure</span>
                  <div class="off-mono off-dim-sm">Office host supervisor</div>
                </div>
                <span class="off-mpill is-neutral">
                  <Lock size={10} />
                  <span>No retire</span>
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Hire Agent Sheet */}
        <Show when={showHire()}>
          <ConfirmModal
            title="Hire agent"
            badge={props.snapshot.office}
            revision={props.snapshot.revision}
            capturedRevision={hireRev()}
            summary="No cwd, provider, or account fields — governed by host policy. Returns Queued: waiting for the host until confirmed in the roster."
            confirmLabel="Queue hire"
            busy={busy()}
            confirmDisabled={!hireNameValid()}
            onCancel={() => setShowHire(false)}
            onConfirm={submitHire}
          >
            <div class="off-form-field">
              <label class="off-form-label">
                <span>Agent name</span>
                <span class="off-dim-sm">lowercase letters, digits, hyphens</span>
              </label>
              <input
                type="text"
                class="off-form-input off-mono"
                placeholder="qa-runner"
                value={hireName()}
                onInput={(e) => setHireName(e.currentTarget.value)}
              />
            </div>

            <div class="off-form-field">
              <label class="off-form-label">CLI</label>
              <div class="off-seg-row">
                <For each={CLIS}>
                  {(cli) => (
                    <button
                      type="button"
                      class={"off-seg-pill " + (hireCli() === cli ? "is-selected" : "")}
                      onClick={() => setHireCli(cli)}
                    >
                      {cli}
                    </button>
                  )}
                </For>
              </div>
            </div>

            <div class="off-form-field">
              <label class="off-form-label">
                <span>Port type</span>
                <span class="off-dim-sm">headless default</span>
              </label>
              <div class="off-seg-row">
                <For each={PORTS}>
                  {(port) => (
                    <button
                      type="button"
                      class={"off-seg-pill " + (hirePort() === port ? "is-selected" : "")}
                      onClick={() => setHirePort(port)}
                    >
                      {port === "headless" ? "headless (default)" : port}
                    </button>
                  )}
                </For>
              </div>
            </div>

            <Show when={isLivePort()}>
              <div class="off-form-grid-2">
                <div class="off-form-field">
                  <label class="off-form-label">
                    <span>Model</span>
                    <span class="off-dim-sm">Advertised only</span>
                  </label>
                  <select
                    class="off-form-input off-mono"
                    value={hireModel()}
                    onChange={(e) => setHireModel(e.currentTarget.value)}
                  >
                    <option value="">Host default</option>
                    <For each={advertisedModels()}>
                      {(m) => <option value={m}>{m}</option>}
                    </For>
                  </select>
                </div>
                <div class="off-form-field">
                  <label class="off-form-label">
                    <span>Effort</span>
                    <span class="off-dim-sm">Live ports</span>
                  </label>
                  <div class="off-seg-row">
                    <For each={EFFORTS}>
                      {(ef) => (
                        <button
                          type="button"
                          class={
                            "off-seg-pill off-seg-compact " +
                            (hireEffort() === ef ? "is-selected" : "")
                          }
                          onClick={() =>
                            setHireEffort((prev) => (prev === ef ? "" : ef))
                          }
                        >
                          {ef}
                        </button>
                      )}
                    </For>
                  </div>
                </div>
              </div>
            </Show>
          </ConfirmModal>
        </Show>

        {/* Retire Typed-Name Confirmation Modal */}
        <Show when={retireTarget()}>
          {(rt) => (
            <ConfirmModal
              title={`Retire agent “${rt().agent.name}”?`}
              badge="Destructive"
              badgeTone="danger"
              danger={true}
              revision={props.snapshot.revision}
              capturedRevision={rt().capturedRev}
              summary={`Retiring ${rt().agent.name} stops its runtime, archives its inbox, and removes it from the roster.`}
              confirmLabel={`Retire ${rt().agent.name}`}
              busy={busy()}
              confirmDisabled={typedRetire() !== rt().agent.name}
              onCancel={() => {
                setRetireTarget(null);
                setTypedRetire("");
              }}
              onConfirm={submitRetire}
            >
              <div class="off-form-field">
                <label class="off-form-label">
                  <span>
                    Type <code class="off-inline-code">{rt().agent.name}</code> to
                    confirm
                  </span>
                  <Show when={typedRetire() === rt().agent.name}>
                    <span class="off-ok-txt">Exact match</span>
                  </Show>
                </label>
                <input
                  type="text"
                  class="off-form-input off-mono"
                  placeholder={rt().agent.name}
                  value={typedRetire()}
                  onInput={(e) => setTypedRetire(e.currentTarget.value)}
                />
              </div>
            </ConfirmModal>
          )}
        </Show>

        {/* Pause / Resume Confirmation Modal */}
        <Show when={pauseTarget()}>
          {(pt) => (
            <ConfirmModal
              title={`${pt().action === "pause" ? "Pause" : "Resume"} “${pt().agent.name}”?`}
              badge="Queued"
              revision={props.snapshot.revision}
              capturedRevision={pt().capturedRev}
              summary={`Sends a ${pt().action} lifecycle request to the office host for ${pt().agent.name}. Refresh snapshot to verify.`}
              confirmLabel={pt().action === "pause" ? "Confirm pause" : "Confirm resume"}
              busy={busy()}
              onCancel={() => setPauseTarget(null)}
              onConfirm={submitPauseResume}
            />
          )}
        </Show>
      </div>
    </div>
  );
}

/* ---- 2. Admin: Coops List + Create + SHOW-ONCE Secret + Revoke ---- */
export function AdminCoopsView(props: {
  snapshot: OfficeSnapshot;
  coops: CoopItem[];
  canCreate: boolean;
  canRevoke: boolean;
  onRefresh: () => void;
  onCreate: (
    participant: string,
    capturedRev: number,
  ) => Promise<CoopCreateResponse | null>;
  onRevoke: (tokenId: string, capturedRev: number) => Promise<boolean>;
}) {
  const [showCreate, setShowCreate] = createSignal(false);
  const [participant, setParticipant] = createSignal("");
  const [createRev, setCreateRev] = createSignal(0);

  // SHOW-ONCE secret held strictly in memory; cleared to null on dismissal.
  const [createdSecret, setCreatedSecret] = createSignal<CoopCreateResponse | null>(
    null,
  );
  const [copiedSecret, setCopiedSecret] = createSignal(false);
  const [ackCopied, setAckCopied] = createSignal(false);

  const [revokeTarget, setRevokeTarget] = createSignal<null | {
    coop: CoopItem;
    capturedRev: number;
  }>(null);
  const [busy, setBusy] = createSignal(false);

  const validParticipant = createMemo(() => {
    const p = participant().trim();
    return NAME_RE.test(p) && !/^\d+$/.test(p);
  });

  function openCreate() {
    setParticipant("");
    setCreateRev(props.snapshot.revision);
    setShowCreate(true);
  }

  async function submitCreate() {
    setBusy(true);
    const created = await props.onCreate(participant().trim(), createRev());
    setBusy(false);
    if (created) {
      setShowCreate(false);
      setCopiedSecret(false);
      setAckCopied(false);
      setCreatedSecret(created);
    }
  }

  async function onCopySecret() {
    const s = createdSecret();
    if (!s) return;
    const ok = await copyText(s.token);
    if (ok) setCopiedSecret(true);
  }

  function closeSecretModal() {
    if (!ackCopied()) return;
    setCreatedSecret(null);
    setCopiedSecret(false);
    setAckCopied(false);
  }

  async function submitRevoke() {
    const rt = revokeTarget();
    if (!rt) return;
    setBusy(true);
    const ok = await props.onRevoke(rt.coop.id, rt.capturedRev);
    setBusy(false);
    if (ok) setRevokeTarget(null);
  }

  return (
    <div class="off-stage-col">
      <header class="off-toolbar">
        <div class="off-tb-left">
          <div class="off-tb-title-wrap">
            <div class="off-tb-title">
              <span>Coops</span>
              <span class="off-mpill is-lead">Admin granted</span>
            </div>
            <div class="off-tb-subtitle">
              Scoped external cooperation tokens (Message only) · Metadata only after creation
            </div>
          </div>
        </div>
        <div class="off-tb-right">
          <button type="button" class="off-btn" onClick={() => props.onRefresh()}>
            <RefreshCw size={13} />
            <span>Refresh</span>
          </button>
          <Show when={props.canCreate}>
            <button type="button" class="off-btn is-primary" onClick={openCreate}>
              <Plus size={13} />
              <span>Create coop</span>
            </button>
          </Show>
        </div>
      </header>

      <div class="off-stage-body off-rel">
        <div class="off-stage-scroll">
          <div class="off-overview-wrap">
            <div class="off-panel-card off-table-card">
              <Show
                when={props.coops.length > 0}
                fallback={
                  <div class="off-muted-copy off-pad-12">
                    No coop tokens granted in this office.
                  </div>
                }
              >
                <table class="off-delivery-table">
                  <thead>
                    <tr>
                      <th>Participant</th>
                      <th>Token ID</th>
                      <th>Kinds</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    <For each={props.coops}>
                      {(c) => (
                        <tr>
                          <td>
                            <strong>{c.participant}</strong>
                          </td>
                          <td class="off-mono">{c.id}</td>
                          <td>
                            <For each={c.kinds}>
                              {(k) => <span class="off-mpill is-neutral">{k}</span>}
                            </For>
                          </td>
                          <td>
                            <Show when={props.canRevoke}>
                              <button
                                type="button"
                                class="off-btn off-btn-danger-soft"
                                onClick={() =>
                                  setRevokeTarget({
                                    coop: c,
                                    capturedRev: props.snapshot.revision,
                                  })
                                }
                              >
                                Revoke
                              </button>
                            </Show>
                          </td>
                        </tr>
                      )}
                    </For>
                  </tbody>
                </table>
              </Show>
            </div>
          </div>
        </div>

        {/* Create Coop Confirmation Dialog */}
        <Show when={showCreate()}>
          <ConfirmModal
            title="Create coop token"
            badge="Message only"
            revision={props.snapshot.revision}
            capturedRevision={createRev()}
            summary="Creates a Message-only cooperation token. The secret will be displayed exactly once immediately after creation and discarded on close."
            confirmLabel="Create token"
            busy={busy()}
            confirmDisabled={!validParticipant()}
            onCancel={() => setShowCreate(false)}
            onConfirm={submitCreate}
          >
            <div class="off-form-field">
              <label class="off-form-label">
                <span>Participant name</span>
                <span class="off-dim-sm">lowercase letters, digits, hyphens</span>
              </label>
              <input
                type="text"
                class="off-form-input off-mono"
                placeholder="ci-bridge"
                value={participant()}
                onInput={(e) => setParticipant(e.currentTarget.value)}
              />
            </div>
          </ConfirmModal>
        </Show>

        {/* SHOW-ONCE Secret Screen (mandatory acknowledge checkbox before close) */}
        <Show when={createdSecret()}>
          {(sec) => (
            <div class="off-modal-backdrop" role="dialog" aria-modal="true">
              <div class="off-modal-card off-modal-wide">
                <div class="off-modal-head">
                  <div class="off-modal-title off-inline-flex">
                    <KeyRound size={15} />
                    <span>Coop token created: {sec().participant}</span>
                  </div>
                  <span class="off-mpill is-hold">Show once</span>
                </div>
                <div class="off-modal-body">
                  <div class="off-callout-warn">
                    <strong>Copy now, it cannot be shown again.</strong> This secret
                    is held in memory only and discarded immediately when you close
                    this screen.
                  </div>
                  <div class="off-token-secret-box">
                    <code class="off-token-secret-val">{sec().token}</code>
                    <button
                      type="button"
                      class="off-btn is-primary"
                      onClick={onCopySecret}
                    >
                      <Copy size={13} />
                      <span>{copiedSecret() ? "Copied" : "Copy token"}</span>
                    </button>
                  </div>
                  <div class="off-kv-list">
                    <div class="off-kv-row">
                      <span class="off-kv-k">Token ID</span>
                      <span class="off-kv-v">{sec().id}</span>
                    </div>
                    <div class="off-kv-row">
                      <span class="off-kv-k">Kinds</span>
                      <span class="off-kv-v">{sec().kinds.join(", ")}</span>
                    </div>
                  </div>
                  <label class="off-ack-row">
                    <input
                      type="checkbox"
                      checked={ackCopied()}
                      onChange={(e) => setAckCopied(e.currentTarget.checked)}
                    />
                    <span>
                      I have copied this token and understand it cannot be shown
                      again.
                    </span>
                  </label>
                </div>
                <div class="off-modal-foot">
                  <span class="off-dim-sm off-mr-auto">
                    Acknowledge above to enable close
                  </span>
                  <button
                    type="button"
                    class="off-btn is-primary"
                    disabled={!ackCopied()}
                    onClick={closeSecretModal}
                  >
                    Done &amp; close
                  </button>
                </div>
              </div>
            </div>
          )}
        </Show>

        {/* Revoke Coop Confirmation Dialog */}
        <Show when={revokeTarget()}>
          {(rt) => (
            <ConfirmModal
              title={`Revoke coop “${rt().coop.participant}”?`}
              badge="Immediate"
              badgeTone="danger"
              danger={true}
              revision={props.snapshot.revision}
              capturedRevision={rt().capturedRev}
              summary={`Revoking token ${rt().coop.id} invalidates access immediately. Any external partner using it will be rejected.`}
              confirmLabel="Revoke token"
              busy={busy()}
              onCancel={() => setRevokeTarget(null)}
              onConfirm={submitRevoke}
            />
          )}
        </Show>
      </div>
    </div>
  );
}
