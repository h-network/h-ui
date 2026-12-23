"""One fixed embedded connection. Only named intents reach the controller."""
from dataclasses import asdict
import re
import threading

from h_ui import core
from .events import Feed, project
from .policy import Problem, require

CHAT = "operator"
BASE = "/api/connections/agent/"
PUBLIC = {"id": "agent", "kind": "h-agent", "label": "h-agent"}
CHOICES = {"cli": core.SelectProvider, "model": core.SetModel, "effort": core.SetEffort,
           "memory": core.SetMemory, "activity": core.SetActivity}
READS = {"snapshot", "usage", "history", "events"}
WRITES = {"send", "stop", "check", *CHOICES}


def identifier(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value))
    return value


def translate(exc):
    if exc.status in (401, 403):
        return Problem(502, "backend_access", "Backend access denied.")
    if exc.code == "invalid_response":
        return Problem(503, "unavailable", "Backend response unavailable.")
    if exc.code in ("state_failed", "closed"):
        return Problem(503, "state_failed", "Private state is unavailable.")
    if exc.status in (400, 409, 413, 422) or exc.code.startswith("invalid_") or exc.code in ("stale", "busy"):
        status = exc.status if exc.status in (409, 413) else 400
        if exc.code in ("stale", "busy"):
            status = 409
        return Problem(status, exc.code, exc.message)
    return Problem(503, "unavailable", "Backend request unavailable.")


class Connection:
    base, public, reads, writes = BASE, PUBLIC, READS, WRITES
    queries = {"events", "history"}
    max_fields = 2

    def __init__(self, config, *, before_submit=None, adapter=None):
        self.feed = Feed()
        self.mutations = threading.Lock()
        self.controller = core.Controller(adapter or core.Adapter(config.backend, config.token), chat_id=CHAT,
                                          bot_id="embedded-web", state_dir=config.directory,
                                          emit=self.feed.incoming.put, before_submit=before_submit)
        initial = self.controller.dispatch(core.GetSnapshot(CHAT))
        if not initial.providers or initial.default_provider not in {p.name for p in initial.providers}:
            raise ValueError
        self.feed.start(initial, self.controller.recovery)

    def close(self):
        self.controller.dispatch(core.Shutdown(timeout_s=3))
        self.feed.close()

    def read(self, action, query):
        if action == "snapshot":
            return self.feed.view()
        if action == "usage":
            return asdict(self.controller.dispatch(core.GetUsage(CHAT)))
        require(action == "history" and query.keys() <= {"limit", "before"})
        limit = query.get("limit", "5")
        before = query.get("before")
        require(re.fullmatch(r"[1-9][0-9]?|100", limit))
        require(before is None or 0 < len(before) <= 1024 and before.isprintable())
        result = self.controller.dispatch(core.GetHistory(CHAT, limit=int(limit), before=before))
        return dict(exchanges=[project(item) for item in result.exchanges],
                    has_more=result.has_more, next_cursor=result.next_cursor)

    def write(self, action, data):
        if action in ("stop", "check"):
            require(data.keys() == {"turn_id"})
            tid = identifier(data["turn_id"])
            if action == "stop":
                if not self.controller.dispatch(core.CancelTurn(CHAT, tid)):
                    raise Problem(409, "stale", "This turn is no longer active.")
                return 202, {"stopping": True}
            self.feed.claim_check(tid)
            result = asdict(self.controller.dispatch(core.CheckRunStatus(CHAT, tid)))
            self.feed.checked(tid, result)
            return 200, result

        send = action == "send"
        require(data.keys() == {"dedup_key", "revision", "text" if send else "value"})
        key = identifier(data["dedup_key"])
        require(type(data["revision"]) is int and data["revision"] >= 0)
        with self.mutations:
            snap = self.controller.dispatch(core.GetSnapshot(CHAT))
            if self.controller.is_duplicate(key):
                raise Problem(409, "duplicate", "Already processed.")
            if send and snap.active_turn_id:
                raise Problem(409, "busy", "A Web turn is active.", scope="own")
            if snap.revision != data["revision"]:
                raise Problem(409, "stale_revision", "State changed. Refresh the snapshot.")
            if ("submit" if send else action) not in snap.effective_actions:
                raise Problem(409, "disabled", "This action is unavailable.")
            if send:
                text = data["text"]
                require(isinstance(text, str) and text.strip() and "\0" not in text)
                self.controller.caps.encode(snap.selected_provider, snap.tuning, text)
                tid = self.controller.dispatch(core.SubmitPrompt(CHAT, text, key))
                if not tid:
                    raise Problem(409, "duplicate", "Already processed.")
                return 202, {"turn_id": tid}
            value = data["value"]
            if action == "cli":
                require(isinstance(value, str))
                if not any(p.name == value and p.installed and p.available for p in snap.providers):
                    raise Problem(409, "disabled", "CLI unavailable.")
            elif action in ("effort", "model"):
                require(value is None or isinstance(value, str))
            elif action == "memory":
                require(value is None or type(value) is int)
            elif action == "activity":
                require(type(value) is bool)
            result = self.controller.dispatch(CHOICES[action](CHAT, value, key))
            return 200, {"snapshot": project(result)}


class _OfficeProbe(Exception):
    pass


class _DiscoveryAdapter(core.Adapter):
    probing = True

    def _json(self, path, *args, **kwargs):
        try:
            return super()._json(path, *args, **kwargs)
        except core.ControllerError as exc:
            if self.probing and path == "/capabilities" and exc.status == 404:
                raise _OfficeProbe from None
            raise


def connect(config):
    # No extra requests on h-agent. A 404 on an optional discovery subresource,
    # an auth failure or a malformed reply must never switch backend modes.
    try:
        adapter = _DiscoveryAdapter(config.backend, config.token)
        connection = Connection(config, adapter=adapter)
        adapter.probing = False
        return connection
    except _OfficeProbe:
        from .office import Office
        try:
            return Office(config)
        except Problem:
            raise ValueError("Office discovery failed.") from None
