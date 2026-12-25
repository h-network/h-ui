"""The only upstream write builders. A spent claim is never dispatched twice."""
from collections import deque
from dataclasses import dataclass
import hashlib
import json
import re
import secrets

from ..gateway import identifier
from ..policy import Problem, require
from .api import CLIS, LIVE, ID, TOKEN_ID, check, matches, name, permit
from .reads import ticket

COMMON = {"action", "dedup_key", "confirmed", "revision"}


def fields(data, required, optional=()):
    required = COMMON | set(required)
    require(required <= data.keys() <= required.union(optional))


def nonempty(value, maximum=2**20):
    require(isinstance(value, str) and value.strip() and "\0" not in value and len(value.strip()) <= maximum)
    return value.strip()


@dataclass
class Request:
    path: str
    body: dict | None
    status: int = 202
    method: str = "POST"
    attachment: dict | None = None


def public_id(row):
    return {k: row[k] for k in ("turn_id", "ticket_id") if k in row}


class Actions:
    def write(self, route, data, sid=None):
        if route == "stop":
            return self.stop(data)
        key = identifier(data.get("dedup_key"))
        require(type(data.get("revision")) is int and data["revision"] >= 0)
        digest = hashlib.sha256(json.dumps([route, data], sort_keys=True).encode()).hexdigest()
        with self.mutations:
            self.refresh()
            with self.lock:
                permit(not self.stopped.is_set())
                journal = self.journal
                agent = data.get("agent")
                op = ("send" if route == "send" else "attachment" if route == "attachment" else
                      "switch_port" if route == "swap" else data.get("action"))
                require(isinstance(op, str))
                if route == "ticket":
                    permit("ticket" in self.roster.actions)
                    require(op in ("note", "hold", "cancel", "reopen", "create"))
                elif route == "swap":
                    permit("switch_port" in self.roster.actions)
                    require(op == "switch_port")
                    self.target(agent, "switch_port")
                elif route == "admin":
                    require(op in ("pause", "resume", "retire", "hire", "coop_create", "coop_revoke"))
                    if op in ("pause", "resume", "retire"):
                        self.target(agent, op)
                    else:
                        permit(op in self.roster.actions)
                if route not in ("send", "attachment"):
                    require(data.get("confirmed") is True)
                previous = next((r for r in journal.rows if r["key"] == key), None)
                if previous:
                    if previous["digest"] != digest or route != "send":
                        if route not in ("attachment", "swap") or previous["digest"] != digest:
                            raise Problem(409, "duplicate", "Action already claimed.")
                    action = "attachments" if route == "attachment" else "switch_port" if route == "swap" else "send"
                    self.target(agent, action)
                    if previous.get("stream"):
                        return 202, dict(turn_id=previous["turn_id"], phase="admitted",
                                          **({"stream_id": previous["stream"]} if route in ("attachment", "swap") else {}))
                    raise Problem(409, previous["phase"], "Already processed.", **public_id(previous))
                if data["revision"] != journal.revision:
                    raise Problem(409, "stale_revision", "Refresh the office snapshot.")
                row = dict(key=key, turn_id=secrets.token_hex(16), digest=digest, op=op, phase="pending")
                if agent is not None:
                    permit(name(agent))
                    row["agent"] = agent
                if route == "send":
                    request = self.message(data, row)
                elif route == "attachment":
                    request = self.attachment(data, row, sid)
                elif route == "ticket":
                    request = self.change_ticket(data, row)
                elif route == "swap":
                    request = self.switch_port(data, row)
                else:
                    request = self.admin(data, row)
                if len(journal.rows) >= 512:
                    victim = next((r for r in journal.rows if r["phase"] != "pending" and not (
                        r.get("port") in LIVE and r["phase"] in ("admitted", "running"))), None)
                    if not victim:
                        raise Problem(503, "busy", "Too many pending messages.")
                    journal.rows.remove(victim)
                journal.rows.append(row)
                try:
                    journal.save(changed=True)
                except Exception:
                    journal.rows.remove(row)
                    if request.attachment:
                        with self.attachment_lock:
                            request.attachment["item"]["claimed"] = False
                    raise
                if route == "send":
                    self.sending = agent
            try:
                if route == "attachment":
                    info = request.attachment
                    with open(info["item"]["path"], "rb", buffering=0) as source:
                        reply = self.api.send_attachment(request.path, info["filename"], info["mime_type"],
                                                         source, info["size_bytes"], key=row["backend_key"],
                                                         status=request.status)
                else:
                    reply = self.api.json(request.path, method=request.method, body=request.body,
                                          status=request.status, key=row.get("backend_key"))
                with self.lock:
                    result = self.accept(reply, data, row, request.status)
                    journal.save()
                    if route == "attachment":
                        self.finish_attachment(request.attachment["item"], admitted=True, stream_id=row["stream"])
                    return request.status, result
            except Problem as exc:
                unknown = exc.status == 503 or (exc.status == 409 and "backend_key" in row)
                with self.lock:
                    row["phase"] = "admission_unknown" if unknown else "rejected"
                    journal.save()
                    if route == "attachment":
                        if unknown:
                            self.finish_attachment(request.attachment["item"], admitted=True)
                        else:
                            with self.attachment_lock:
                                request.attachment["item"]["claimed"] = False
                if unknown:
                    raise Problem(exc.status, "admission_unknown", "Check office state before acting again.",
                                  **public_id(row)) from None
                raise
            finally:
                if route == "send":
                    with self.lock:
                        self.sending = None
                        self.early.clear()
                        self.reconcile.set()

    def attachment(self, data, row, sid):
        require(data.keys() == {"agent", "attachment_id", "revision", "dedup_key"})
        agent = row.get("agent")
        permit(sid is not None)
        item, target = self.claim_attachment(sid, identifier(data["attachment_id"]), agent)
        row.update(attachment_id=item["alias"], backend_key=secrets.token_hex(16), port=target["port_type"])
        body_size = self.api.attachment_body_size(item["ref"].filename, item["ref"].mime_type,
                                                  item["ref"].size_bytes)
        if body_size > self.roster.envelope_limit:
            item["claimed"] = False
            raise Problem(413, "too_large", "Attachment exceeds the office envelope limit.")
        return Request(f"/agents/{agent}/envelopes", None,
                       attachment={"item": item, "filename": item["ref"].filename,
                                   "mime_type": item["ref"].mime_type, "size_bytes": item["ref"].size_bytes})

    def message(self, data, row):
        require(data.keys() == {"agent", "text", "revision", "dedup_key"})
        agent = row.get("agent")
        target = self.target(agent, "send")
        nonempty(data["text"])
        payload = {"text": data["text"]}
        if agent in self.roster.contexts:
            payload["context"] = self.journal.contexts.setdefault(agent, secrets.token_hex(16))
        body = dict(kind="Message", payload=payload)
        if len(json.dumps(body).encode()) > self.roster.limit:
            raise Problem(413, "too_large", "Office envelope too large.")
        row.update(backend_key=secrets.token_hex(16), port=target["port_type"])
        return Request(f"/agents/{agent}/envelopes", body)

    def change_ticket(self, data, row):
        op, agent = row["op"], row.get("agent")
        self.target(agent)
        path = f"/agents/{agent}/board"
        if op == "create":
            fields(data, {"agent", "title", "description"}, {"priority"})
            row["ticket_id"] = secrets.token_hex(16)
            body = dict(id=row["ticket_id"], title=nonempty(data["title"]), description=nonempty(data["description"]))
            if "priority" in data:
                body["priority"] = nonempty(data["priority"])
                require(len(body["priority"].splitlines()) == 1)
            return Request(path, body)
        required = {"agent", "ticket_id"}
        row["ticket_id"] = identifier(data.get("ticket_id"))
        body = {"action": op}
        if op == "note":
            fields(data, required | {"text"})
            body["text"] = nonempty(data["text"], 2000)
        elif op in ("cancel", "hold"):
            fields(data, required, {"reason"})
            if "reason" in data:
                body["reason"] = nonempty(data["reason"], 2000)
        else:
            fields(data, required, {"todo"})
            if "todo" in data:
                require(type(data["todo"]) is bool)
                body["todo"] = data["todo"]
        return Request(path + "/" + row["ticket_id"], body, 200, "PATCH")

    def admin(self, data, row):
        op, agent = row["op"], row.get("agent")
        if op == "hire":
            fields(data, {"agent", "cli"}, {"port_type", "model", "effort"})
            port, cli = data.get("port_type", "headless"), data["cli"]
            require(cli in CLIS and port in (*LIVE, "tmux"))
            permit(name(agent) and agent not in self.roster.registry)
            body = dict(name=agent, port_type=port, cli=cli)
            if "model" in data:
                require(port in LIVE and data["model"] in self.roster.models.get(cli, []))
                body["model"] = data["model"]
            if "effort" in data:
                require(port in LIVE and data["effort"] in ("low", "medium", "high"))
                body["effort"] = data["effort"]
            return Request("/agents", body)
        if op == "retire":
            fields(data, {"agent", "typed_name"})
            require(data["typed_name"] == agent)
            return Request(f"/agents/{agent}", None, 202, "DELETE")
        if op in ("pause", "resume"):
            fields(data, {"agent"})
            row["backend_key"] = secrets.token_hex(16)
            kind = "PauseAgent" if op == "pause" else "ResumeAgent"
            return Request("/agents/host/envelopes", dict(kind=kind, payload={"agent": agent}))
        if op == "coop_create":
            fields(data, {"participant"})
            require(name(data["participant"]))
            row["participant"] = data["participant"]
            return Request("/coops", dict(participant=row["participant"], kinds=["Message"]), 201)
        fields(data, {"token_id"})
        require(matches(TOKEN_ID, data["token_id"]))
        row["token_id"] = data["token_id"]
        return Request("/coops/" + data["token_id"], None, 200, "DELETE")

    def switch_port(self, data, row):
        fields(data, {"agent", "port_type"}, {"model", "effort"})
        agent = row["agent"]
        target = self.target(agent, "switch_port")
        destination = data["port_type"]
        require(destination in ("headless", "tmux") and destination != target["port_type"])
        body = {"port_type": destination}
        if destination == "headless":
            choices = target.get("switch_models", [])
            if "model" in data:
                require(data["model"] in choices)
                body["model"] = data["model"]
            if "effort" in data:
                require(data["effort"] in target.get("switch_efforts", []))
                body["effort"] = data["effort"]
        else:
            require("model" not in data and "effort" not in data)
        row.update(backend_key=secrets.token_hex(16), from_port=target["port_type"], to_port=destination)
        return Request(f"/agents/{agent}/port", body)

    def accept(self, result, data, row, status):
        op = row["op"]
        if op == "coop_create":
            token_id, token = result.get("id"), result.get("token")
            check(matches(TOKEN_ID, token_id) and result.get("participant") == row["participant"]
                  and result.get("kinds") == ["Message"] and isinstance(token, str)
                  and re.fullmatch(r"coop\." + token_id + r"\.[a-zA-Z0-9_-]{43}", token))
            row.update(token_id=token_id, phase="created")
            return dict(id=token_id, participant=row["participant"], kinds=["Message"], token=token)
        if op == "coop_revoke":
            check(result.get("id") == row["token_id"] and result.get("revoked") is True)
            row["phase"] = "revoked"
            return dict(id=row["token_id"], revoked=True)
        agent = row["agent"]
        if op not in ("send", "attachment", "pause", "resume"):
            check(result.get("agent") == agent)
        if op == "switch_port":
            check(result.get("from_port_type") == row["from_port"]
                  and result.get("port_type") == row["to_port"])
        if status == 200:
            check(isinstance(result.get("ticket"), dict) and result["ticket"].get("id") == row["ticket_id"]
                  and result.get("state") in ("todo", "doing", "hold", "done"))
            item = ticket(result["ticket"])
            row["phase"] = "applied"
            return dict(agent=agent, state=result["state"], ticket=item)
        check(matches(ID, result.get("stream_id")))
        if op == "create":
            check(result.get("id") == row["ticket_id"] and result.get("status") == "queued")
        if op in ("send", "attachment"):
            check(matches(ID, result.get("correlation_id")))
        row.update(stream=result["stream_id"], phase="admitted" if op in ("send", "attachment") else "queued")
        if op == "switch_port":
            row["phase"] = "admitted"
            return dict(turn_id=row["turn_id"], phase="admitted", stream_id=row["stream"],
                        from_port_type=row["from_port"], port_type=row["to_port"])
        if op == "send":
            if row["port"] == "tmux":
                self.chats.setdefault(agent, deque(maxlen=50)).append(dict(role="user", content=data["text"]))
        if op == "attachment":
            return dict(**public_id(row), phase="admitted", stream_id=row["stream"])
        if op == "send":
            for event in self.early:
                if event.get("stream_id") == row["stream"]:
                    self.run_event(row, event)
            return dict(**public_id(row), phase="admitted")
        return dict(**public_id(row), phase=row["phase"])

    def stop(self, data):
        require(data.keys() == {"turn_id"})
        self.refresh()
        with self.lock:
            row = self.turn(identifier(data["turn_id"]))
            permit(row and row["op"] == "send" and row["port"] in LIVE)
            target = self.target(row["agent"], "stop")
            permit(target["port_type"] == row["port"])
            if row["phase"] not in ("admitted", "running") or row.get("stopping"):
                raise Problem(409, "stale", "Run is no longer cancellable.")
            row["stopping"] = True
            self.journal.save()
        result = self.api.json(f"/agents/{row['agent']}/runs/{row['stream']}/cancel", method="POST", status=202)
        check(result.get("agent") == row["agent"] and result.get("run_id") == row["stream"]
              and result.get("status") == "cancel_requested")
        return 202, {"stopping": True}
