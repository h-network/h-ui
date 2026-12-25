"""Embedded office connection, selected only by authenticated discovery."""
from collections import deque
import threading
import time

from ..policy import Problem
from .actions import Actions
from .attachments import Attachments
from .api import API, ID, matches, name, permit
from .feed import OfficeFeed, Subscription
from .journal import Journal
from .reads import Views
from .roster import discover


class Office(Attachments, Actions, Views, Subscription):
    base = "/api/connections/office/"
    reads = {"snapshot", "events", "history", "board", "conversations", "alerts", "delivery", "coops"}
    queries = reads - {"snapshot", "coops"}
    writes = {"send", "attachment", "stop", "ticket", "admin", "swap"}
    max_fields = 3

    def __init__(self, config):
        self.api, self.lead = API(config), config.office_lead
        self.roster = discover(self.api, self.lead)
        self.public = dict(id="office", kind="h-mesh", label=self.roster.office)
        self.journal = Journal(config, self.roster.office)
        self.init_attachments(config)
        self.lock = threading.RLock()
        self.discovery = threading.Lock()
        self.mutations = threading.Lock()
        self.feed = OfficeFeed()
        self.chats, self.pages, self.drafts = {}, {}, {}
        self.visible = deque(maxlen=2048)
        self.sending = None
        self.early = deque(maxlen=128)
        self.refresh_at = time.monotonic() + 15
        self.replaying = True
        self.start()

    def close(self):
        self.clear_session(self.attachment_owner)
        super().close()

    def write_with_session(self, route, data, sid):
        return self.write(route, data, sid=sid)

    def target(self, agent, action=None):
        permit(name(agent))
        target = self.roster.agents.get(agent)
        permit(target and (not action or action in target["actions"]))
        return target

    def turn(self, tid):
        return next((r for r in self.journal.rows if r["turn_id"] == tid), None)

    def owned(self, agent, stream):
        if not name(agent) or not matches(ID, stream) or "conversations" not in self.roster.actions:
            return None
        current = self.roster.agents.get(agent)
        return next((row for row in reversed(self.journal.rows) if row["op"] == "send"
                     and row.get("stream") == stream and row["agent"] == agent
                     and current and current["port_type"] == row["port"]), None)

    def refresh(self):
        with self.discovery:
            permit(not self.stopped.is_set())
            try:
                new = discover(self.api, self.lead)
                permit(new.office == self.roster.office)
            except Problem as exc:
                if exc.status in (403, 502):
                    self.stopped.set()
                    self.feed.close()
                raise
            with self.lock:
                old = self.roster
                self.roster = new
                self.refresh_at = time.monotonic() + 15
                if old.permissions() != new.permissions():
                    self.pages.clear()
                    self.visible.clear()
                    for n, previous in old.agents.items():
                        if previous["port_type"] != new.agents.get(n, {}).get("port_type"):
                            self.journal.contexts.pop(n, None)
                            self.chats.pop(n, None)
                    self.journal.save(changed=True)
                    self.feed.publish("reset", {})
                else:
                    for n, target in new.agents.items():
                        previous = old.agents[n]
                        if previous["presence"] != target["presence"] or previous.get("switching") != target.get("switching"):
                            self.feed.publish("presence", dict(agent=n, presence=target["presence"],
                                                                 switching=target.get("switching")))
                return new

    def snapshot(self):
        with self.lock:
            turns = []
            for row in self.journal.rows:
                if row["op"] == "send" and ("conversations" not in self.roster.actions
                        or row["agent"] not in self.roster.agents):
                    continue
                if row["op"] != "send" and row["phase"] != "admission_unknown" and row["op"] not in ("create", "switch_port"):
                    continue
                view = {k: row[k] for k in ("turn_id", "agent", "phase", "op", "ticket_id", "stopping", "stream", "from_port", "to_port") if k in row}
                if row["turn_id"] in self.drafts:
                    view["draft"] = self.drafts[row["turn_id"]]
                turns.append(view)
            return dict(office=self.roster.office, revision=self.journal.revision, actions=sorted(self.roster.actions),
                        agents=[dict(a) for a in self.roster.agents.values()], turns=turns, cursor=self.feed.cursor,
                        **({"hire_models": self.roster.models} if "hire" in self.roster.actions else {}))
