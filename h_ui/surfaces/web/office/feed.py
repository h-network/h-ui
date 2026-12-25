"""One office subscription and a bounded, independently numbered Web replay window."""
from collections import deque
import re
import threading
import time

from ..events import Feed, encode
from ..policy import Problem
from .api import ID, LIVE, matches, text
from .reads import alert
from .roster import presence


class OfficeFeed(Feed):
    def publish(self, event, data):
        with self.condition:
            self.sequence += 1
            if event == "reset":
                self.frames.clear()
                self.size = 0
                frame = b"event: reset\ndata: {}\n\n"
            else:
                frame = f"id: {self.cursor}\nevent: {event}\ndata: ".encode() + encode(data) + b"\n\n"
            self.frames.append(frame)
            self.size += len(frame)
            while len(self.frames) > self.MAX_FRAMES or self.size > self.MAX_BYTES:
                self.size -= len(self.frames.popleft())
            self.condition.notify_all()

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()


class Subscription:
    def start(self):
        self.after = self.roster.mark
        self.recovering = any(r["op"] == "send" and r["phase"] in ("running", "admitted")
                              for r in self.journal.rows)
        self.mail_cursor = None
        self.seen = deque(maxlen=4096)
        self.reconcile = threading.Event()
        self.stopped = threading.Event()
        self.workers = [threading.Thread(target=self.worker, args=(job,), daemon=True)
                        for job in (self.listen, self.mailbox)]
        self.reconcile.set()
        for worker in self.workers:
            worker.start()

    def close(self):
        self.stopped.set()
        self.reconcile.set()
        self.feed.close()
        self.api.close()
        for worker in self.workers:
            worker.join(1)

    def worker(self, job):
        try:
            while not self.stopped.is_set():
                try:
                    job()
                except Problem as exc:
                    if exc.status != 503 or exc.body["error"]["code"] == "state_failed":
                        break
                self.stopped.wait(.15)
        finally:
            self.stopped.set()
            self.feed.close()

    def mailbox(self):
        self.reconcile.wait(2)
        self.reconcile.clear()
        if self.stopped.is_set() or "conversations" not in self.roster.actions:
            return
        for item in self.api.drain("/agents/api/messages", self.mail_cursor):
            with self.lock:
                if self.sending or "conversations" not in self.roster.actions:
                    return
                route, payload = item.get("l2"), item.get("payload")
                sid = item.get("stream_id")
                if (isinstance(route, dict) and isinstance(payload, dict)
                        and route.get("destination") == "api" and matches(ID, sid)):
                    row = self.owned(route.get("source"), item.get("in_reply_to"))
                    if item.get("kind") == "Attachment":
                        if self.attachment_owner is None:
                            return
                        if self.once(("mail", sid)):
                            if "attachments" in self.roster.actions:
                                ref, error = self.inbound_attachment(self.attachment_owner, sid, item,
                                                                     self.roster.attachment_limit)
                            else:
                                ref, error = None, "invalid_reply_file"
                            content = text(payload.get("caption"), 4096)
                            if row:
                                row["phase"] = "answered"
                                self.journal.save()
                                self.drafts.pop(row["turn_id"], None)
                            data = dict(agent=route["source"], stream_id=sid, text=content)
                            if row:
                                data["turn_id"] = row["turn_id"]
                            if ref:
                                data["attachments"] = [ref]
                            if error:
                                data["attachment_error"] = error
                            self.feed.publish("message", data)
                    elif (item.get("kind") == "Message" and isinstance(payload.get("text"), str)
                          and payload["text"].strip() and row and self.once(("mail", sid))):
                        content = text(payload["text"], 2**20)
                        if row["port"] == "tmux":
                            self.chats.setdefault(row["agent"], deque(maxlen=50)).append(
                                dict(role="assistant", content=content))
                        row["phase"] = "answered"
                        self.journal.save()
                        self.drafts.pop(row["turn_id"], None)
                        self.feed.publish("message", dict(agent=row["agent"], turn_id=row["turn_id"],
                                                          stream_id=sid, text=content))
                self.mail_cursor = item["cursor"]

    def once(self, identity):
        if identity in self.seen:
            return False
        self.seen.append(identity)
        return True

    def listen(self):
        if self.recovering:
            self.recover_runs()
            self.recovering = False
        try:
            for kind, item in self.api.stream("/events/stream", self.after):
                if self.stopped.is_set():
                    return
                if kind:
                    with self.lock:
                        self.event(kind, item)
                        self.after = item["cursor"]
                if (self.replaying and not kind) or time.monotonic() >= self.refresh_at:
                    self.refresh()
                    self.replaying = False
        except Problem as exc:
            if exc.status != 410:
                raise
            self.resync()
        finally:
            self.replaying = True

    def resync(self):
        # The first pre-snapshot watermark wins, even when it is null.
        roster = self.refresh()
        mark = roster.mark
        if "conversations" in roster.actions:
            for _ in self.api.drain("/messages"):
                pass
            self.reconcile.set()
        if "alerts" in roster.actions:
            for item in self.api.drain("/alerts"):
                with self.lock:
                    self.event("alert", item, source="/alerts")
        self.recover_runs()
        with self.lock:
            self.after = mark
            self.feed.publish("reset", {})

    def recover_runs(self):
        with self.lock:
            active = [r for r in self.journal.rows if r["op"] == "send" and r["phase"] in ("admitted", "running")
                      and r["agent"] in self.roster.agents]
        for row in active:
            if self.stopped.is_set():
                break
            if "delivery" in self.roster.actions:
                self.custody(row["stream"])
            if row["port"] not in LIVE or "conversations" not in self.roster.actions:
                continue
            path = f"/agents/{row['agent']}/runs/stream?stream_id={row['stream']}"
            try:
                for kind, item in self.api.stream(path):
                    if not kind or self.stopped.is_set():
                        break
                    with self.lock:
                        if kind == "run" and item.get("stream_id") == row["stream"]:
                            self.event(kind, item)
                        if row["phase"] not in ("admitted", "running"):
                            break
            except Problem as exc:
                # A retired colleague or lost run replay must not take down
                # unrelated conversations. Custody and mailbox remain usable.
                if exc.status not in (400, 404, 410):
                    raise
        self.refresh()

    def event(self, kind, item, source="/events"):
        agent = item.get("agent")
        actions = self.roster.actions
        if kind == "presence" and isinstance(agent, str) and agent in self.roster.agents:
            current = presence(item)
            switching = item.get("switching")
            has_switching = "switching" in item
            if has_switching and switching is not None:
                if (not isinstance(switching, dict) or switching.get("from") not in ("headless", "tmux")
                        or switching.get("to") not in ("headless", "tmux")
                        or not matches(ID, switching.get("stream_id"))):
                    return
                switching = dict(from_port=switching["from"], to_port=switching["to"],
                                 since=text(switching.get("since"), 64), stream_id=switching["stream_id"])
            if has_switching:
                self.roster.agents[agent]["switching"] = switching
            self.roster.agents[agent]["presence"] = current
            event = dict(agent=agent, presence=current)
            if has_switching:
                event["switching"] = switching
            self.feed.publish("presence", event)
        elif kind == "alert" and "alerts" in actions:
            info = alert(item)
            if info and self.once(("alert", info["alert_id"] or (source, item["cursor"]))):
                self.feed.publish("alert", info)
        elif kind == "message" and "conversations" in actions:
            sid, dest = item.get("stream_id"), item.get("destination")
            if matches(ID, sid) and isinstance(dest, str) and self.once(("wake", sid, dest)):
                self.feed.publish("message", {"refresh": "conversations"})
                self.reconcile.set()
        elif kind == "run":
            row = self.owned(agent, item.get("stream_id"))
            if row:
                self.run_event(row, item)
            elif self.sending and agent == self.sending:
                # The mixed feed may precede the HTTP 202. Only hold bounded
                # candidate frames in memory until the backend ID is known.
                self.early.append(item)

    def run_event(self, row, item):
        seq, kind = item.get("sequence"), item.get("type")
        if (row["port"] not in LIVE or row["phase"] not in ("admitted", "running")
                or type(seq) is not int or seq <= row.get("sequence", 0) or not isinstance(kind, str)):
            return
        tid = row["turn_id"]
        data = dict(agent=row["agent"], turn_id=tid, type=kind, sequence=seq)
        if kind in ("assistant.delta", "assistant.message"):
            content = text(item.get("text"), 2**20)
            old = self.drafts.get(tid, "") if kind == "assistant.delta" else ""
            self.drafts[tid] = (old + content).encode()[-65536:].decode(errors="ignore")
            data["text"] = content
        elif kind in ("tool.started", "tool.completed"):
            for field in ("tool", "call_id"):
                value = item.get(field)
                if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", value):
                    data[field] = value
        elif kind in ("run.completed", "run.cancelled", "run.failed"):
            if item.get("status") != kind[4:]:
                return
            row["phase"] = "reply_unavailable" if kind == "run.completed" else kind[4:]
            data["phase"] = row["phase"]
            self.drafts.pop(tid, None)
            self.journal.save()
            self.reconcile.set()
        elif kind != "run.started":
            return
        if row["phase"] == "admitted":
            row["phase"] = "running"
        row["sequence"] = seq
        self.feed.publish("run", data)
