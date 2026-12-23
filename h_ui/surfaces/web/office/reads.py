"""Grant-gated views. The office feed is deliberately separate from private chat."""
from collections import deque
import hashlib
import re
import secrets

from ..events import encode
from ..gateway import identifier
from ..policy import Problem, require
from .api import ID, TOKEN_ID, check, cursor, matches, name, permit, text


def rows(obj, key):
    items = obj.get(key)
    check(isinstance(items, list) and all(isinstance(item, dict) for item in items))
    return items


def limit(query):
    n = query.get("limit", "25")
    require(re.fullmatch(r"[1-9][0-9]?|100", n))
    return int(n)


def alert(row):
    kind = row.get("kind")
    if kind in ("stalled", "blocked", "credential"):
        aid = row.get("alert_id")
        return dict(kind=kind, alert_id=aid if matches(ID, aid) else None,
                    agent=row.get("agent") if name(row.get("agent")) else None, ts=text(row.get("ts"), 64))


def ticket(item):
    check(matches(ID, item.get("id")))
    result = {k: text(item.get(k)) for k in ("id", "status", "title", "description")}
    result["priority"] = text(item.get("priority")) or None
    result["notes"] = [dict(text=text(n.get("text"), 2000), ts=text(n.get("ts"), 64))
                       for n in rows(item, "notes")] if item.get("notes") else []
    return result


def conversation(item):
    check(matches(ID, item.get("stream_id")))
    return {"from": text(item.get("source"), 63), "to": text(item.get("destination"), 63),
            "ts": text(item.get("ts"), 64), "stream_id": item["stream_id"], "text": text(item.get("text")),
            **{k: item[k] if matches(ID, item.get(k)) else None for k in ("correlation_id", "in_reply_to")}}


class Views:
    def read(self, action, query):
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
            return dict(alerts=list(deque((a for item in self.api.drain("/alerts") if (a := alert(item))),
                                          maxlen=limit(query))))
        if action == "board":
            require(query.keys() <= {"agent"})
            return dict(agents=self.board(query.get("agent")))
        if action == "conversations":
            require(query.keys() <= {"after", "limit"})
            after = query.get("after")
            require(after is None or cursor(after))
            page = self.api.page("/messages", after, limit(query))
            messages = [conversation(item) for item in page]
            with self.lock:
                self.visible.extend(item["stream_id"] for item in messages)
            return dict(messages=messages, next_cursor=page[-1]["cursor"] if page else after)
        require(action == "delivery")
        with self.lock:
            if query.keys() == {"turn_id"}:
                row = self.turn(identifier(query["turn_id"]))
                permit(row and row.get("stream"))
                sid = row["stream"]
            else:
                require(query.keys() == {"stream_id"})
                sid = identifier(query["stream_id"])
                permit("conversations" in self.roster.actions and sid in self.visible)
        return self.custody(sid)

    def custody(self, sid):
        data = self.api.json("/deliveries/" + sid)
        states = ("queued", "delivering", "delivered", "failed", "unresolved", "partial", "unknown")
        check(data.get("stream_id") == sid and data.get("state") in states
              and data.get("confirmation") in (None, "pending", "unverified"))
        return dict(state=data["state"], confirmation=data.get("confirmation"))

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
