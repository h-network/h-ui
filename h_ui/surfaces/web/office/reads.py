"""Grant-gated views. The office feed is deliberately separate from private chat."""
from collections import deque
from datetime import datetime
import hashlib
import re
import secrets

from ..events import encode
from ..gateway import identifier
from ..policy import Problem, require
from .api import ID, TOKEN_ID, check, cursor, matches, name, permit, text
from h_ui import core


def rows(obj, key):
    items = obj.get(key)
    check(isinstance(items, list) and all(isinstance(item, dict) for item in items))
    return items


def limit(query):
    n = query.get("limit", "25")
    require(re.fullmatch(r"[1-9][0-9]?|100", n))
    return int(n)


def _age(value):
    return value if type(value) is int and 0 <= value < 2**53 else None


def _timestamp(value):
    if not isinstance(value, str) or not value or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    return value if parsed.tzinfo is not None else None


def alert(row):
    """Shared REST/SSE watchdog projection. Keep account alerts independent of the roster."""
    kind, aid = row.get("kind"), row.get("alert_id")
    if aid is not None and not matches(ID, aid):
        return None
    kind = kind if isinstance(kind, str) and re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", kind) else "unknown"
    data = dict(kind=kind, alert_id=aid, ts=text(row.get("ts"), 64))
    if kind == "credential":
        status = row.get("status")
        if status not in ("absent", "unknown", "expired", "expiring", "present"):
            return None
        return dict(data, account=text(row.get("account"), 128), cli=text(row.get("cli"), 32),
                    status=status, expires_ts=text(row.get("expires_ts"), 64) or None)
    if not name(row.get("agent")):
        return None
    data["agent"] = row["agent"]
    if kind == "blocked":
        return dict(data, since=text(row.get("since"), 64), unconsumed_s=_age(row.get("unconsumed_s")))
    if kind == "stalled":
        data["ticket"] = text(row.get("ticket"), 512)
        for field in ("doing_age_s", "no_activity_s", "no_output_s"):
            data[field] = _age(row.get(field))
        activity = row.get("last_activity_kind")
        if activity in ("input", "tool", "output"):
            data["last_activity_kind"] = activity
            tool = row.get("last_activity_tool")
            if activity == "tool" and isinstance(tool, str) and re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", tool):
                data["last_activity_tool"] = tool
        return data
    if kind == "sandbox":
        status = row.get("status")
        if status not in ("unreachable", "unready", "ready"):
            return dict(kind=kind, alert_id=aid, ts=data["ts"])
        data["status"] = status
        reason = row.get("reason")
        if reason in ("gateway_unavailable", "invalid_config", "missing", "not_ready"):
            data["reason"] = reason
        for field in ("agent", "cluster"):
            value = row.get(field)
            if value is not None and name(value):
                data[field] = value
        return data
    return dict(kind=kind, alert_id=aid, ts=data["ts"])


def recent_alerts(items, count):
    # Per read, independent of the SSE replay cache. Legacy IDs belong to /alerts only.
    seen, recent = set(), deque(maxlen=count)
    for row in items:
        info = alert(row)
        if info:
            identity = info["alert_id"] or ("/alerts", row["cursor"])
            if identity not in seen:
                seen.add(identity)
                recent.append(info)
    return list(recent)


def ticket(item):
    check(matches(ID, item.get("id")))
    result = {k: text(item.get(k)) for k in ("id", "status", "title", "description")}
    result["priority"] = text(item.get("priority")) or None
    outcome = item.get("outcome")
    result["outcome"] = outcome if outcome in ("completed", "passed", "failed", "cancelled") else None
    for field in ("created_ts", "started_ts", "held_ts", "done_ts"):
        result[field] = _timestamp(item.get(field))
    result["created_by"] = text(item.get("created_by"), 63) or None
    related = item.get("related")
    result["related"] = ([text(value, 120) for value in related[:8] if isinstance(value, str)]
                         if isinstance(related, list) else [])
    result["notes"] = [dict(text=text(n.get("text"), 2000), ts=text(n.get("ts"), 64))
                       for n in rows(item, "notes")] if item.get("notes") else []
    return result


def conversation(item, office=None, sid=None):
    check(matches(ID, item.get("stream_id")))
    kind = item.get("kind")
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    content = item.get("text")
    if kind == "Attachment":
        content = ""
    if kind == "Message" and isinstance(payload.get("text"), str):
        content = payload["text"]
    result = {"from": text(item.get("source"), 63), "to": text(item.get("destination"), 63),
              "ts": text(item.get("ts"), 64), "stream_id": item["stream_id"], "text": text(content),
              **{k: item[k] if matches(ID, item.get(k)) else None for k in ("correlation_id", "in_reply_to")}}
    if kind == "Attachment":
        result["kind"] = "Attachment"
        result["text"] = text(payload.get("caption"), 4096)
        if office is None or sid is None or "attachments" not in office.roster.actions:
            result["attachment_error"] = "invalid_reply_file"
        else:
            projected, error = office.inbound_attachment(sid, item["stream_id"], item,
                                                         office.roster.attachment_limit)
            if projected:
                result["attachments"] = [projected]
            if error:
                result["attachment_error"] = error
    else:
        attachment_error = item.get("attachment_error")
        if isinstance(attachment_error, str) and attachment_error in core.ATTACHMENT_ERRORS:
            result["attachment_error"] = attachment_error
    return result


class Views:
    def read(self, action, query, sid=None):
        if sid is not None:
            self.bind_session(sid)
        self.refresh()
        if action == "snapshot":
            require(not query)
            return self.snapshot()
        if action == "history":
            require(query.keys() <= {"agent", "limit", "before"})
            return self.history(query.get("agent"), limit(query), query.get("before"))
        permit(action in self.roster.actions)
        if action == "coops":
            require(not query)
            return dict(coops=self.coops())
        if action == "alerts":
            require(query.keys() <= {"limit"})
            return dict(alerts=recent_alerts(self.api.drain("/alerts"), limit(query)))
        if action == "board":
            require(query.keys() <= {"agent"})
            return dict(agents=self.board(query.get("agent")))
        if action == "conversations":
            require(query.keys() <= {"after", "limit"})
            after = query.get("after")
            require(after is None or cursor(after))
            count = limit(query)
            page_limit = min(count, 1) if "attachments" in self.roster.actions else count
            page = self.api.page("/messages", after, page_limit)
            messages = [conversation(item, self, sid) for item in page]
            with self.lock:
                self.visible.extend(item["stream_id"] for item in messages)
            return dict(messages=messages, next_cursor=page[-1]["cursor"] if page else after,
                        has_more=len(page) >= page_limit)
        require(action == "delivery")
        with self.lock:
            if query.keys() == {"turn_id"}:
                row = self.turn(identifier(query["turn_id"]))
                permit(row and row.get("stream"))
                sid = row["stream"]
            else:
                require(query.keys() == {"stream_id"})
                sid = identifier(query["stream_id"])
                swap_owned = any(row.get("op") == "switch_port" and row.get("stream") == sid
                                  for row in self.journal.rows)
                switching = any((agent.get("switching") or {}).get("stream_id") == sid
                                for agent in self.roster.agents.values())
                permit(("conversations" in self.roster.actions and sid in self.visible) or swap_owned or switching)
        return self.custody(sid)

    def custody(self, sid):
        data = self.api.json("/deliveries/" + sid)
        states = ("queued", "delivering", "delivered", "failed", "unresolved", "partial", "unknown")
        reason = data.get("reason")
        check(data.get("stream_id") == sid and data.get("state") in states
              and data.get("confirmation") in (None, "pending", "unverified")
              and reason in (None, "drain_timeout", "invalid_state", "host_error"))
        return dict(state=data["state"], confirmation=data.get("confirmation"), reason=reason)

    def coops(self):
        return [dict(id=c["id"], participant=c["participant"], kinds=["Message"])
                for c in rows(self.api.json("/coops"), "coops") if matches(TOKEN_ID, c.get("id"))
                and name(c.get("participant")) and c.get("kinds") == ["Message"]]

    def board(self, agent):
        if agent is None:
            data = rows(self.api.json("/board"), "agents")
        else:
            self.target(agent)
            data = [self.api.json(f"/agents/{agent}/board")]
            check(data[0].get("agent") == agent)
        return [dict(agent=b["agent"], **{lane: [ticket(t) for t in rows(b, lane)]
                     for lane in ("todo", "doing", "hold", "done")})
                for b in data if name(b.get("agent")) and b["agent"] in self.roster.agents]

    def history(self, agent, count, before):
        target = self.target(agent, "history")
        with self.lock:
            context = self.journal.contexts.get(agent)
            turns = list(self.chats.get(agent, ()))
        if target["port_type"] != "tmux" and context:
            data = self.api.json(f"/agents/{agent}/contexts/{context}")
            check(data.get("context") == context and data.get("agent") == agent)
            turns = [dict(role=t["role"], content=text(t.get("content"), 2**20))
                     for t in rows(data, "turns") if t.get("role") in ("user", "assistant")]
        fingerprint = hashlib.sha256(encode(turns)).digest()
        with self.lock:
            self.target(agent, "history")
            permit(context == self.journal.contexts.get(agent))
            end = len(turns)
            if before is not None:
                saved = self.pages.get(identifier(before))
                if not saved or saved[0] != agent or saved[1] != fingerprint:
                    raise Problem(409, "stale_page", "Conversation changed. Reload history.")
                end = saved[2]
            start = max(0, end - count)
            token = None
            if start:
                token = secrets.token_hex(16)
                if len(self.pages) >= 16:
                    self.pages.pop(next(iter(self.pages)))
                self.pages[token] = (agent, fingerprint, start)
            return dict(turns=turns[start:end], has_more=bool(start), next_cursor=token,
                        source="gateway" if target["port_type"] == "tmux" else "context")
