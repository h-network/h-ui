"""Loopback-only, scripted h-mesh contract fixture. No office or vendor access."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from collections import defaultdict
import base64
import json
import re
import secrets
import threading
import time
from urllib.parse import parse_qs, urlsplit


TS = "2026-12-21T00:00:00Z"


def _id():
    return secrets.token_hex(16)


class FakeOffice:
    """Scripted operator office with an implicit api mailbox and two colleagues."""

    def __init__(self, *, attachment_demo=False, swap_demo=False):
        self.token = secrets.token_hex(24)
        self.office = "demo/private"
        self.grants = {"overview", "agents_read", "agents_admin", "providers", "board_read",
                       "board_write", "documents", "usage", "alerts", "messages_feed", "events_stream",
                       "deliveries", "broadcast", "offices", "coops", "terminal_watch"}
        self.grants.add("attachments")
        if swap_demo:
            self.grants.add("agents_switch_port")
        self.target_grants = {port: ["submit", "cancel", "contexts", "attachments"]
                              for port in ("headless", "openshell")}
        self.target_grants["tmux"] = ["submit", "attachments", "activity_stream", "terminal_watch"]
        self.accounts = {"claude": ["default", "private-account"]}
        self.agents, self.boards, self.coops = {}, {}, {}
        self.lead = None
        self._enrol("alice", "tmux", "claude", None, None, None)
        self._enrol("bob", "tmux", "claude", None, None, None)
        if swap_demo:
            self._enrol("bob", "headless", "claude", "local", "local-model", None)
            self._enrol("eve", "tmux", "claude", None, None, None)
            self.lead = "alice"
            self.agents["alice"]["lead"] = True
        for name in ("api", "host"):
            self.agents[name] = dict(agent=name, port_type=name, cli=None, provider=None, model=None,
                                     effort=None, presence=dict(state="unknown", since="", last_activity=""),
                                     paused=False, delivery_unverified=False, capabilities=None)
        self.kinds = ["*"]
        self.histories = defaultdict(list)
        self.writes = []
        self.pending_tickets = []
        self.reserved = {}
        self.stream_requests = []
        self.on_resync = None
        self.resync_pending = False
        self.null_watermark = False
        self.calls = []
        self.posts = []
        self.switch_posts = []
        self.attachment_posts = []
        self.faults = []
        self.admissions = {}
        self.deliveries = {}
        self.delivery_reasons = {}
        self.swap_pending = {}
        self.frames = {"/events": [], "/messages": [], "/alerts": [], "/agents/api/messages": []}
        self.streams = []
        self.active_streams = {}
        self.condition = threading.Condition()
        self.stopped = False
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.office = self
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, args=(.03,), daemon=True)
        self.thread.start()
        if attachment_demo:
            self.seed_attachment_demo()
        if swap_demo:
            self.seed_swap_demo()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        with self.condition:
            self.stopped = True
            self.condition.notify_all()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(1)

    def cursor(self, path="/events"):
        rows = self.frames.get(path, [])
        return rows[-1]["cursor"] if rows else None

    def publish(self, path, **row):
        with self.condition:
            rows = self.frames.setdefault(path, [])
            rows.append(dict(row, cursor=f"{len(rows) + 1}-0"))
            self.condition.notify_all()
            return rows[-1]

    def reply(self, agent, text, in_reply_to=None, *, stream_id=None, feed_only=False):
        sid = stream_id or _id()
        verified = in_reply_to and any(target in (agent, "all") and ids["stream_id"] == in_reply_to
                                       for target, _, ids in list(self.admissions.values()))
        if not feed_only:
            self.publish("/agents/api/messages", kind="Message", stream_id=sid,
                         l2={"source": agent, "destination": "api"}, payload={"text": text},
                         **({"in_reply_to": in_reply_to} if verified else {}))
        feed = dict(ts=TS, stream_id=sid, correlation_id=_id(), source=agent, destination="api",
                    context=None, text=text[:16384], in_reply_to=in_reply_to)
        self.publish("/messages", **feed)
        self.publish("/events", event="message", **feed)
        return sid

    def reply_attachment(self, agent, filename, data, mime_type="application/octet-stream", caption="", *, stream_id=None):
        sid = stream_id or _id()
        payload = {"filename": filename, "mime_type": mime_type,
                   "content_base64": base64.b64encode(data).decode("ascii")}
        if caption:
            payload["caption"] = caption
        row = dict(kind="Attachment", stream_id=sid, cursor="", ts=TS, source=agent, destination="api",
                   correlation_id=_id(), in_reply_to=None, payload=payload)
        self.publish("/agents/api/messages", **row)
        self.publish("/messages", **row)
        self.deliveries[sid] = "delivered"
        self.publish("/events", event="message", stream_id=sid, source=agent, destination="api")
        return sid

    def seed_attachment_demo(self):
        self.lead = "alice"
        self.reply_attachment("alice", "office-summary.csv", b"name,total\nalice,3\nbob,5\n",
                              "text/csv", "Here is the office summary.")
        self.reply_attachment("bob", "diagram.svg", b"<svg><script>hidden</script></svg>",
                              "image/svg+xml", "This file stays download-only.")
        bad = dict(kind="Attachment", stream_id=_id(), cursor="", ts=TS, source="bob", destination="api",
                   correlation_id=_id(), in_reply_to=None,
                   payload={"filename": "invalid.bin", "mime_type": "application/octet-stream",
                            "content_base64": "not-base64", "extra": "never projected"})
        self.publish("/messages", **bad)

    def alert(self, agent, kind="blocked", *, alert_id=None, legacy=False):
        row = dict(v=1, agent=agent, kind=kind, ts=TS, writer="watchdog")
        if not legacy:
            row["alert_id"] = alert_id or _id()
        self.publish("/alerts", **row)
        self.publish("/events", event="alert", **row)
        return row.get("alert_id")

    def add_live(self, name, port_type="headless"):
        self._enrol(name, port_type, "claude", "local", "local-model", None)

    def seed_swap_demo(self):
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 18))
        for agent, from_port, to_port, reason in (
            ("alice", "tmux", "headless", "drain_timeout"),
            ("bob", "headless", "tmux", "invalid_state"),
            ("eve", "tmux", "headless", "host_error"),
        ):
            stream_id = _id()
            self.agents[agent]["switching"] = {"from": from_port, "to": to_port, "since": since, "stream_id": stream_id}
            self.deliveries[stream_id] = "delivering"
            self.delivery_reasons[stream_id] = reason
            self.swap_pending[stream_id] = (agent, to_port)

    def set_port(self, name, port):
        row = self.agents[name]
        row["port_type"] = port
        live = port in ("headless", "openshell")
        envelope = dict(path_id="envelope", status_lookup="delivery", supports_feed_resume=True,
                        supports_activity=True, supports_streaming=live, supports_reattach=False,
                        text_granularity="both" if live else "none", supports_cancel=live)
        paths = [envelope]
        if live:
            paths.insert(0, dict(envelope, path_id="ag_ui", supports_feed_resume=False))
        caps = row.get("capabilities") or {}
        caps["paths"] = paths
        caps["selected_path"] = paths[0]["path_id"]
        caps["supports_new_session"] = live
        caps["supports_history"] = live
        tuning = caps.setdefault("tuning", {})
        tuning["efforts"] = ["low", "medium", "high"] if live else []
        row["capabilities"] = caps
        if port == "headless":
            row["model"] = "local-model"
            row["effort"] = None
            tuning["model"] = dict(mode="fixed", fixed="local-model", choices=[])
        elif port == "tmux":
            tuning["model"] = dict(mode="none", fixed=None, choices=[])

    def _enrol(self, name, port, cli, provider, model, effort):
        live = port in ("headless", "openshell")
        envelope = dict(path_id="envelope", status_lookup="delivery", supports_feed_resume=True,
                        supports_activity=True, supports_streaming=live, supports_reattach=False,
                        text_granularity="both" if live else "none", supports_cancel=live)
        paths = [envelope]
        if live:
            paths.insert(0, dict(envelope, path_id="ag_ui", supports_feed_resume=False))
        tuning = dict(accounts=self.accounts.get(cli, []), efforts=["low", "medium", "high"] if live else [], profile_fixed=True, profiles=[],
                      model=dict(mode="fixed" if live and model else "none", fixed=model if live else None, choices=[]))
        caps = dict(paths=paths, selected_path=paths[0]["path_id"], supports_new_session=live,
                    supports_attachments=True, supports_attachment_context=False, supports_history=live,
                    supports_named_sessions=False, tuning=tuning)
        self.agents[name] = dict(agent=name, cli=cli, port_type=port, provider=provider, model=model, effort=effort,
                                 paused=False, presence=dict(state="idle", since=TS, last_activity=""),
                                 delivery_unverified=False, capabilities=caps)
        self.boards[name] = dict(agent=name, todo=[], doing=[], hold=[], done=[])

    def run(self, agent, stream_id, event_type, sequence, **fields):
        row = dict(agent=agent, stream_id=stream_id, type=event_type, sequence=sequence,
                   ts=TS, run_id="vendor-run", correlation_id=_id(), context=None)
        if event_type in ("run.completed", "run.cancelled", "run.failed"):
            row["status"] = event_type[4:]
        row.update(fields)
        self.publish(f"/agents/{agent}/runs", event="run", **row)
        self.publish("/events", event="run", **row)

    def add_history(self, agent, context, role, content, ts=1):
        self.histories[agent, context].append(dict(role=role, content=content, ts=ts))

    def presence(self, agent, state):
        previous = self.agents[agent]["presence"]["state"]
        if previous == state:
            return
        current = dict(state=state, since=TS, last_activity=TS if state == "working" else "")
        self.agents[agent]["presence"] = current
        self.publish("/events", event="presence", agent=agent, previous_state=previous, ts=TS, **current)

    def materialize_tickets(self):
        for ticket in self.pending_tickets:
            self.boards[ticket["agent"]]["todo"].append(ticket)
        self.pending_tickets.clear()

    def disconnect(self, *, stale=False):
        with self.condition:
            if stale:
                self.faults.append("410")
            self.faults.insert(0, "drop")
            self.condition.notify_all()

    def fault(self, *names):
        with self.condition:
            if self.faults and self.faults[0] in names:
                return self.faults.pop(0)
        return None


class _Handler(BaseHTTPRequestHandler):
    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            # SIGTERM interrupts held readers, including concurrent REST reads.
            return

    def log_message(self, *_):
        pass

    def respond(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorize(self):
        self.office = self.server.office
        if self.headers.get("Authorization") != "Bearer " + self.office.token:
            self.respond(401, {"detail": "unauthorized"})
            return False
        self.office.calls.append((self.command, self.path))
        return True

    def do_GET(self):
        if not self._authorize():
            return
        o = self.office
        path = urlsplit(self.path).path
        query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        after = query.get("after", [self.headers.get("Last-Event-ID")])[0]
        if path.endswith("/stream"):
            o.stream_requests.append((path, query.get("after", [None])[0], self.headers.get("Last-Event-ID")))
            return self.stream(path[:-7], after)
        # Capture before reading the snapshot, including on each /alerts page.
        mark = None if o.null_watermark else o.cursor()
        if path == "/health":
            if o.fault("503"):
                return self.respond(503, {})
            data = {"status": "ok"}
        elif path == "/whoami":
            data = {"office": o.office, "participant": None, "kinds": o.kinds, "api": 1}
        elif path == "/capabilities":
            data = {"office": o.office, "instance_id": o.office, "backend": "mesh", "api_version": "2.0",
                    "caller": {"role": "operator", "participant": None, "kinds": o.kinds},
                    "grants": {"office_grants": sorted(o.grants), "target_grants_by_port_type": o.target_grants},
                    "session_scope": "target",
                    "accounts": o.accounts,
                    "limits": {"envelope_bytes": 1048576, "prompt_bytes": 1048576,
                               "attachment_bytes": 10485760, "document_bytes": 10485760,
                               "history_turns": {"default": 10, "max": 10},
                               "history_age_seconds": {"default": 86400, "max": 86400},
                               "history_budget_bytes": None}}
        elif path == "/agents":
            if o.resync_pending:
                o.resync_pending = False
                if o.on_resync:
                    o.on_resync(o)
            data = {"events_cursor": mark, "agents": list(o.agents), "agent_details": list(o.agents.values())}
            if o.lead is not None:
                data["lead"] = o.lead
        elif path == "/coops":
            data = {"coops": list(o.coops.values())}
        elif path == "/board":
            data = {"agents": list(o.boards.values())}
        elif match := re.fullmatch(r"/agents/([a-z0-9-]+)/contexts/([a-z0-9-]+)", path):
            data = dict(agent=match[1], context=match[2], turns=o.histories[match[1], match[2]])
        elif path.startswith("/deliveries/"):
            sid = path.split("/")[-1]
            if sid in o.swap_pending:
                agent_name, destination = o.swap_pending.pop(sid)
                reason = o.delivery_reasons.get(sid)
                if reason:
                    o.deliveries[sid] = "failed"
                else:
                    o.set_port(agent_name, destination)
                    o.deliveries[sid] = "delivered"
                o.agents[agent_name]["switching"] = None
                o.publish("/events", event="presence", agent=agent_name,
                          previous_state=o.agents[agent_name]["presence"]["state"],
                          **o.agents[agent_name]["presence"], switching=None)
            data = {"stream_id": sid, "state": o.deliveries.get(sid, "unknown"),
                    "locations": [], "confirmation": None}
            if sid in o.delivery_reasons:
                data["reason"] = o.delivery_reasons[sid]
        elif path in ("/alerts", "/agents/api/messages", "/messages") or path.endswith("/activity"):
            start = int((after or "0-0").split("-")[0])
            rows = o.frames.get(path, [])[start:start + int(query.get("limit", ["100"])[0])]
            data = {path.split("/")[-1]: rows,
                    "next_cursor": rows[-1]["cursor"] if rows else after}
            if path == "/alerts":
                data["events_cursor"] = mark
        elif path.startswith("/agents/") and path[8:] in o.agents:
            agent = o.agents[path[8:]]
            data = {key: agent[key] for key in ("agent", "port_type", "presence", "paused", "delivery_unverified")}
            if "cluster" in agent:
                data["cluster"] = agent["cluster"]
            data["delivery_unverified"] = (dict(since=TS, stream_id="a"*32)
                                           if agent["delivery_unverified"] else None)
            data.update(events_cursor=mark, depths=dict(ingress=0, egress=0, dead=0), ingress_stalled=None)
        elif path.endswith("/board") and path.split("/")[2] in o.boards:
            data = o.boards[path.split("/")[2]]
        else:
            return self.respond(404, {})
        if path.startswith("/agents/") and path.endswith(("/messages", "/activity")):
            data["agent"] = path.split("/")[2]
        self.respond(200, data)

    def _write(self):
        if not self._authorize():
            return False
        o = self.office
        o.writes.append((self.command, self.path, self.headers.get("Idempotency-Key")))
        if o.fault("403"):
            self.respond(403, {})
            return False
        if not self.path.endswith("/envelopes") and o.fault("409"):
            self.respond(409, {})
            return False
        return True

    def _queued(self, **body):
        self.office.deliveries[body["stream_id"]] = "queued"
        if not self.office.fault("lost_202"):
            self.respond(202, body)

    def do_POST(self):
        if not self._write():
            return
        match = re.fullmatch(r"/agents/([a-z0-9-]+)/runs/([0-9a-f]{32})/cancel", self.path)
        if match:
            if self.office.agents.get(match[1], {}).get("port_type") not in ("headless", "openshell"):
                return self.respond(400, {})
            if self.office.fault("lost_202"):
                return
            return self.respond(202, dict(agent=match[1], run_id=match[2], status="cancel_requested"))
        swap = re.fullmatch(r"/agents/([a-z0-9-]+)/port", self.path)
        if swap:
            agent_name = swap[1]
            o = self.office
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            agent = o.agents.get(agent_name)
            destination = body.get("port_type") if isinstance(body, dict) else None
            keys = self.headers.get_all("Idempotency-Key", [])
            if "agents_switch_port" not in o.grants:
                return self.respond(403, {})
            if (not isinstance(body, dict) or not agent or agent.get("port_type") not in ("headless", "tmux")
                    or destination not in ("headless", "tmux") or destination == agent.get("port_type")
                    or body.keys() - {"port_type", "model", "effort"}
                    or destination == "tmux" and ("model" in body or "effort" in body)
                    or "model" in body and body["model"] != "local-model"
                    or "effort" in body and body["effort"] not in ("low", "medium", "high")
                    or len(keys) != 1 or not re.fullmatch("[!-~]{1,128}", keys[0])):
                return self.respond(400, {})
            o.switch_posts.append((agent_name, dict(body), keys[0]))
            if agent.get("switching"):
                return self.respond(409, {})
            stream_id = _id()
            source = agent["port_type"]
            agent["switching"] = {"from": source, "to": destination, "since": TS, "stream_id": stream_id}
            o.deliveries[stream_id] = "delivering"
            reason = next((name for name in ("drain_timeout", "invalid_state", "host_error")
                           if o.fault("swap_" + name)), None)
            if reason:
                o.delivery_reasons[stream_id] = reason
            o.swap_pending[stream_id] = (agent_name, destination)
            o.publish("/events", event="presence", agent=agent_name,
                      previous_state=agent["presence"]["state"], **agent["presence"], switching=agent["switching"])
            if o.fault("lost_202"):
                return
            return self.respond(202, {"agent": agent_name, "from_port_type": source,
                                      "port_type": destination, "stream_id": stream_id})
        if self.path == "/coops":
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            tid = secrets.token_hex(8)
            row = self.office.coops[tid] = dict(id=tid, participant=body["participant"], kinds=["Message"])
            if self.office.fault("lost_201"):
                return
            return self.respond(201, dict(row, token=f"coop.{tid}." + secrets.token_urlsafe(32)))
        if self.path == "/agents":
            return self.queue_hire(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        match = re.fullmatch(r"/agents/([a-z0-9-]+)/(envelopes|board)", self.path)
        if not match:
            return self.respond(404, {})
        o, name = self.office, match[1]
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if match[2] == "board":
            return self.queue_ticket(name, body)
        keys = self.headers.get_all("Idempotency-Key", [])
        if len(keys) > 1 or keys and not re.fullmatch("[!-~]{1,128}", keys[0]):
            return self.respond(400, {})
        key = keys[0] if keys else None
        o.posts.append((name, key, body))
        if len(json.dumps(body).encode()) > 1048576 or "as" in body:
            return self.respond(422, {})
        if set(body) == {"text"}:
            kind, payload = "Message", body
        else:
            kind, payload = body.get("kind"), body.get("payload")
        if not isinstance(payload, dict) or not kind:
            return self.respond(422, {})
        if kind == "Attachment":
            if (set(payload) - {"filename", "mime_type", "content_base64", "caption"}
                    or not {"filename", "mime_type", "content_base64"} <= payload.keys()
                    or not isinstance(payload.get("content_base64"), str)):
                return self.respond(422, {})
            try:
                raw_file = base64.b64decode(payload["content_base64"], validate=True)
            except Exception:
                return self.respond(422, {})
            if not raw_file or len(raw_file) > 10 * 1024 * 1024:
                return self.respond(422, {})
            o.attachment_posts.append((name, key, payload["filename"], payload["mime_type"], raw_file,
                                       payload.get("caption")))
        if name == "host":
            if "agents_admin" not in o.grants:
                return self.respond(403, {})
            if kind not in ("PauseAgent", "ResumeAgent") or payload.get("agent") not in o.boards:
                return self.respond(422, {})
        if name == "all" and "broadcast" not in o.grants:
            return self.respond(403, {})
        # Single operator, implicit api scope. Canonical comparison distinguishes
        # 1 and 1.0, while ignoring key order and Message shorthand.
        fp = json.dumps([name, kind, payload], sort_keys=True, separators=(",", ":"))
        with o.condition:
            if key and key in o.reserved and time.monotonic() >= o.reserved[key][1]:
                del o.reserved[key]
                o.admissions.pop(key, None)
            if o.fault("409") or key in o.reserved and o.reserved[key][0] != fp:
                return self.respond(409, {"detail": "idempotency key conflict: different request"})
            if key in o.reserved:
                if not o.condition.wait_for(lambda: key in o.admissions, timeout=.5):
                    return self.respond(409, {"detail": "idempotency key conflict: still in progress"})
                return self.respond(202, o.admissions[key][2])
            if key:
                o.reserved[key] = (fp, time.monotonic() + 86400)
                if o.fault("unknown_outcome"):
                    return self.respond(503, {})
                if o.fault("in_progress"):
                    return  # The first client lost the response while work was pending.
                if o.fault("refused"):
                    del o.reserved[key]
                    return self.respond(422, {})
            result = {"stream_id": _id(), "correlation_id": _id()}
            if key:
                o.admissions[key] = (name, body, result)
                o.condition.notify_all()
            o.deliveries[result["stream_id"]] = "delivered"
            if name == "host":
                o.agents[payload["agent"]]["paused"] = kind == "PauseAgent"
            elif kind == "Attachment":
                o.publish("/messages", kind="Attachment", stream_id=result["stream_id"],
                          source="api", destination=name, correlation_id=result["correlation_id"],
                          in_reply_to=None, payload=payload, ts=TS)
            elif o.fault("early_run"):
                o.run(name, result["stream_id"], "assistant.delta", 1, text="early")
        if o.fault("early_reply"):
            o.reply(name, "early", result["stream_id"])
        if o.fault("lost_202"):
            return
        self.respond(202, result)

    def queue_hire(self, body):
        if "agents_admin" not in self.office.grants:
            return self.respond(403, {})
        name = body.get("name")
        port, cli = body.get("port_type", "headless"), body.get("cli", "claude")
        if (not isinstance(name, str) or not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", name)
                or name.isdigit() or name in {"host", "api", "relay", "all", "switch", "watchdog", "office"}
                or port not in ("tmux", "headless", "openshell") or cli not in ("claude", "codex", "agy", "grok")
                or port == "tmux" and ("model" in body or "effort" in body)
                or "effort" in body and body["effort"] not in ("low", "medium", "high")
                or "cwd" in body and port != "headless"
                or body.keys() - {"name", "cli", "port_type", "provider", "profile", "model", "effort", "cwd"}):
            return self.respond(400, {})
        if name in self.office.agents:
            return self.respond(409, {})
        if not self.office.fault("queued"):
            self.office._enrol(name, port, cli, body.get("provider"), body.get("model"), body.get("effort"))
        self._queued(agent=name, port_type=port, cli=cli, stream_id=_id())

    def do_DELETE(self):
        if not self._write():
            return
        if self.path.startswith("/coops/"):
            tid = self.path.split("/")[-1]
            return self.respond(200, dict(id=tid, revoked=self.office.coops.pop(tid, None) is not None))
        match = re.fullmatch(r"/agents/([a-z0-9-]+)", self.path)
        if not match or match[1] not in self.office.agents:
            return self.respond(404, {})
        if "agents_admin" not in self.office.grants or match[1] in ("host", "api", "relay"):
            return self.respond(403, {})
        if not self.office.fault("queued"):
            del self.office.agents[match[1]]
            self.office.boards.pop(match[1], None)
        self._queued(agent=match[1], stream_id=_id())

    def do_PATCH(self):
        if not self._write():
            return
        _, _, agent, _, tid = self.path.split("/")
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        board = self.office.boards[agent]
        op = data["action"]
        for lane in ("todo", "doing", "hold", "done"):
            for t in board[lane]:
                if t["id"] != tid:
                    continue
                notes = t.setdefault("notes", [])
                if op == "note":
                    if len(notes) >= 50:
                        return self.respond(409, {})
                    notes.append(dict(text=data["text"], ts=TS))
                    dest = lane
                else:
                    dest = {"hold": "hold", "cancel": "done", "reopen": "todo" if data.get("todo") else "doing"}[op]
                    if lane == dest:
                        return self.respond(409, {})
                    board[lane].remove(t)
                    t["status"] = "cancelled" if op == "cancel" else dest
                    board[dest].append(t)
                return self.respond(200, dict(agent=agent, state=dest, ticket=t))
        self.respond(404, {})

    def queue_ticket(self, agent, body):
        o = self.office
        if agent not in o.boards:
            return self.respond(404, {})
        if "board_write" not in o.grants:
            return self.respond(403, {})
        tid = body.get("id", _id())
        priority = body.get("priority")
        if (not re.fullmatch("[a-f0-9]{32}", tid)
                or any(not isinstance(body.get(k), str) or not body[k].strip() for k in ("title", "description"))
                or "priority" in body and (not isinstance(priority, str) or len(priority.strip().splitlines()) != 1)):
            return self.respond(400, {})
        if any(t["id"] == tid for t in o.boards[agent]["todo"]):
            return self.respond(409, {})
        ticket = dict(id=tid, agent=agent, title=body["title"].strip(), description=body["description"].strip(),
                      priority=priority.strip() if priority else None, status="todo", created_by="api",
                      created_ts=TS, started_ts=None, held_ts=None, done_ts=None)
        o.pending_tickets.append(ticket)
        self._queued(id=tid, agent=agent, title=ticket["title"], status="queued",
                     stream_id=_id(), correlation_id=_id())

    def stream(self, path, after):
        o = self.office
        o.streams.append((path + "/stream", after))
        if path.endswith("/runs") and o.fault("run_410"):
            return self.respond(410, {})
        if path == "/events" and o.fault("410"):
            o.resync_pending = True
            return self.respond(410, {"detail": "stale cursor"})
        if after is not None and (not re.fullmatch(r"[0-9]{1,20}-[0-9]{1,20}", after)
                or max(map(int, after.split("-"))) >= 2**64 or after == "18446744073709551615-18446744073709551615"):
            return self.respond(400, {})
        index = int((after or "0-0").split("-")[0])
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        with o.condition:
            o.active_streams[path] = o.active_streams.get(path, 0) + 1
        try:
            while not o.stopped:
                with o.condition:
                    if path == "/events" and o.fault("drop"):
                        return
                    if path.endswith("/runs") and o.fault("run_drop"):
                        return
                    rows = o.frames.get(path, [])[index:]
                    if not rows:
                        o.condition.wait(.08)
                if not rows:
                    self.wfile.write(b": keepalive\n\n")
                for row in rows:
                    kind = row.get("event", {"/alerts": "alert", "/messages": "message"}.get(path, "activity"))
                    self.wfile.write(f"id: {row['cursor']}\nevent: {kind}\ndata: {json.dumps(row)}\n\n".encode())
                    index += 1
        except OSError:
            pass
        finally:
            with o.condition:
                o.active_streams[path] -= 1
