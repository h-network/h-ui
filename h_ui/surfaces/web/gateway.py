"""One fixed embedded connection. Only named intents reach the controller."""
from dataclasses import asdict
from contextlib import contextmanager
from pathlib import Path
import re
import secrets
import threading
import time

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
_BIDI_FORMATS = frozenset((0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x2070)))


def safe_attachment_filename(raw):
    name = core.sanitize_attachment_filename(raw)
    cleaned = "".join("_" if ord(char) in _BIDI_FORMATS else char for char in name)
    return core.sanitize_attachment_filename(cleaned)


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
        self.attachment_lock = threading.RLock()
        self.attachment_owner = None
        self.attachment_refs = {}
        self.attachment_aliases = {}
        self.attachment_bytes = 0
        self.reserved_attachment_bytes = 0
        self.active_uploads = 0
        self.controller = core.Controller(adapter or core.Adapter(config.backend, config.token), chat_id=CHAT,
                                          bot_id="embedded-web", state_dir=config.directory,
                                          emit=self.feed.incoming.put, before_submit=before_submit)
        initial = self.controller.dispatch(core.GetSnapshot(CHAT))
        if not initial.providers or initial.default_provider not in {p.name for p in initial.providers}:
            raise ValueError
        self.feed.start(initial, self.controller.recovery)
        self.feed.projector = self._project_event

    def close(self):
        with self.attachment_lock:
            refs = [(alias, item["backend_id"]) for alias, item in self.attachment_refs.items()
                    if item.get("pending") and not item.get("claimed")]
            self.attachment_refs.clear()
            self.attachment_aliases.clear()
            self.attachment_bytes = 0
        for _alias, backend_id in refs:
            try:
                self.controller.discard_attachment(backend_id)
            except Exception:
                pass
        self.controller.dispatch(core.Shutdown(timeout_s=3))
        self.feed.close()

    def bind_session(self, sid):
        with self.attachment_lock:
            if self.attachment_owner != sid:
                self.attachment_owner = sid
                self.attachment_refs.clear()
                self.attachment_aliases.clear()
                self.attachment_bytes = 0
                self.reserved_attachment_bytes = 0

    def clear_session(self, sid):
        with self.attachment_lock:
            if sid != self.attachment_owner:
                return
            pending = [item["backend_id"] for item in self.attachment_refs.values()
                       if item.get("pending") and not item.get("claimed")]
            self.attachment_refs.clear()
            self.attachment_aliases.clear()
            self.attachment_bytes = 0
            self.reserved_attachment_bytes = 0
            self.attachment_owner = None
        for backend_id in pending:
            try:
                self.controller.discard_attachment(backend_id)
            except Exception:
                pass

    def begin_upload(self, sid):
        self.bind_session(sid)
        with self.attachment_lock:
            if self.active_uploads >= 2:
                raise Problem(429, "upload_busy", "Too many uploads are active.")
            self.active_uploads += 1

    def end_upload(self):
        with self.attachment_lock:
            self.active_uploads = max(0, self.active_uploads - 1)

    def _expose(self, ref, sid):
        if sid is None or sid != self.attachment_owner:
            return None
        backend_id = ref.attachment_id
        key = (sid, backend_id)
        with self.attachment_lock:
            alias = self.attachment_aliases.get(key)
            if alias is None:
                if len(self.attachment_refs) >= 256:
                    evict = next((old for old, old_item in self.attachment_refs.items()
                                  if not old_item.get("pending")), None)
                    if evict is not None:
                        old_item = self.attachment_refs.pop(evict)
                        self.attachment_aliases.pop((old_item["owner"], old_item["backend_id"]), None)
                alias = secrets.token_hex(16)
                self.attachment_aliases[key] = alias
                self.attachment_refs[alias] = {
                    "backend_id": backend_id, "ref": ref, "owner": sid,
                    "pending": False, "claimed": True, "expires": time.monotonic() + 1800,
                }
            else:
                self.attachment_refs[alias]["expires"] = time.monotonic() + 1800
            data = asdict(ref)
            data["attachment_id"] = alias
            data["filename"] = safe_attachment_filename(ref.filename)
            return data

    def _project_event(self, event, data):
        attachments = data.get("attachments")
        if isinstance(attachments, (list, tuple)):
            data["attachments"] = [x for item in attachments
                                    if (x := self._expose(core.AttachmentRef(**item), self.attachment_owner))]
            if not data["attachments"]:
                data.pop("attachments", None)
        return data

    def upload(self, sid, filename, stream, size_bytes, mime_type):
        self.bind_session(sid)
        snap = self.controller.dispatch(core.GetSnapshot(CHAT))
        limits = snap.attachment_limits
        if limits is None or "attachments" not in snap.effective_actions:
            raise Problem(409, "disabled", "Attachments are unavailable.")
        with self.attachment_lock:
            self._expire_pending()
            pending = [x for x in self.attachment_refs.values()
                       if x["owner"] == sid and x.get("pending")]
            if len(pending) + self.active_uploads > limits.max_pending or self.attachment_bytes + self.reserved_attachment_bytes + size_bytes > 32 * 1024 * 1024:
                raise Problem(429, "attachment_quota", "Pending attachment limit reached.")
            self.reserved_attachment_bytes += size_bytes
        try:
            ref = self.controller.upload_attachment(filename, stream, size_bytes, mime_type=mime_type)
        except Exception:
            with self.attachment_lock:
                self.reserved_attachment_bytes -= size_bytes
            raise
        with self.attachment_lock:
            self.reserved_attachment_bytes -= size_bytes
            alias = secrets.token_hex(16)
            self.attachment_aliases[(sid, ref.attachment_id)] = alias
            self.attachment_refs[alias] = {
                "backend_id": ref.attachment_id, "ref": ref, "owner": sid,
                "pending": True, "claimed": False,
                "expires": time.monotonic() + limits.ttl_seconds,
            }
            self.attachment_bytes += ref.size_bytes
        result = asdict(ref)
        result["attachment_id"] = alias
        result["filename"] = safe_attachment_filename(ref.filename)
        return result

    def _expire_pending(self):
        now = time.monotonic()
        expired = [alias for alias, item in self.attachment_refs.items()
                   if item.get("pending") and not item.get("discarding") and item["expires"] <= now]
        for alias in expired:
            item = self.attachment_refs.pop(alias)
            self.attachment_aliases.pop((item["owner"], item["backend_id"]), None)
            self.attachment_bytes -= item["ref"].size_bytes

    def discard(self, sid, alias):
        with self.attachment_lock:
            self._expire_pending()
            item = self.attachment_refs.get(alias)
            if not item or item["owner"] != sid or not item.get("pending"):
                raise Problem(404, "not_found", "Attachment not found.")
            if item.get("claimed"):
                raise Problem(409, "attachment_claimed", "Attachment is already in a run.")
            if item.get("discarding"):
                raise Problem(409, "attachment_busy", "Attachment removal is already in progress.")
            item["discarding"] = True
            backend_id = item["backend_id"]
        try:
            self.controller.discard_attachment(backend_id)
        except Exception:
            with self.attachment_lock:
                if self.attachment_refs.get(alias) is item:
                    item["discarding"] = False
            raise
        with self.attachment_lock:
            if self.attachment_refs.get(alias) is item:
                self.attachment_refs.pop(alias, None)
                self.attachment_aliases.pop((sid, backend_id), None)
                self.attachment_bytes -= item["ref"].size_bytes
        return {"deleted": alias}

    def download(self, sid, alias):
        with self.attachment_lock:
            item = self.attachment_refs.get(alias)
            if not item or item["owner"] != sid or item["expires"] <= time.monotonic():
                raise Problem(404, "not_found", "Attachment not found.")
            if item.get("discarding"):
                raise Problem(409, "attachment_busy", "Attachment removal is in progress.")
            backend_id = item["backend_id"]
        @contextmanager
        def result():
            try:
                with self.controller.download_attachment(backend_id, max_bytes=10 * 1024 * 1024) as downloaded:
                    yield downloaded
            except core.ControllerError as exc:
                if exc.status == 404:
                    raise Problem(404, "not_found", "Attachment not found.") from None
                raise
        return result()

    def read(self, action, query, sid=None):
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
        return dict(exchanges=[self._project_history(item, sid) for item in result.exchanges],
                    has_more=result.has_more, next_cursor=result.next_cursor)

    def _project_history(self, item, sid):
        data = project(item)
        attachments = data.get("attachments")
        if isinstance(attachments, (list, tuple)):
            data["attachments"] = [x for raw in attachments
                                    if (x := self._expose(core.AttachmentRef(**raw), sid))]
            if not data["attachments"]:
                data.pop("attachments", None)
        return data

    def write(self, action, data):
        if action in ("stop", "check"):
            require(data.keys() == {"turn_id"})
            tid = identifier(data["turn_id"])
            if action == "stop":
                if not self.controller.dispatch(core.CancelTurn(CHAT, tid)):
                    raise Problem(409, "stale", "This turn is no longer active.")
                return 202, {"stopping": True}
            self.feed.claim_check(tid)
            check = self.controller.dispatch(core.CheckRunStatus(CHAT, tid))
            result = asdict(check)
            self._project_event(check, result)
            self.feed.checked(tid, result)
            return 200, result

        send = action == "send"
        expected = {"dedup_key", "revision", "text"} if send else {"dedup_key", "revision", "value"}
        require(data.keys() == expected | ({"attachment_ids"} if send and "attachment_ids" in data else set()))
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
                raw_ids = data.get("attachment_ids", [])
                require(isinstance(raw_ids, list) and len(raw_ids) <= 4
                        and all(isinstance(x, str) and re.fullmatch("[0-9a-f]{32}", x) for x in raw_ids)
                        and len(set(raw_ids)) == len(raw_ids))
                require(isinstance(text, str) and "\0" not in text and (text.strip() or raw_ids))
                backend_ids = []
                with self.attachment_lock:
                    self._expire_pending()
                    for alias in raw_ids:
                        item = self.attachment_refs.get(alias)
                        if not item or item["owner"] != self.attachment_owner or not item.get("pending"):
                            raise Problem(409, "attachment_unavailable", "A staged attachment expired or is unavailable.")
                        if item.get("claimed") or item.get("discarding"):
                            raise Problem(409, "attachment_claimed", "A staged attachment is already in a run.")
                        backend_ids.append(item["backend_id"])
                    self.controller.caps.encode(
                        snap.selected_provider, snap.tuning, text,
                        attachment_ids=tuple(backend_ids), return_attachments=bool(backend_ids),
                    )
                    for alias in raw_ids:
                        self.attachment_refs[alias]["claimed"] = True
                try:
                    tid = self.controller.dispatch(core.SubmitPrompt(
                        CHAT, text, key, attachment_ids=tuple(backend_ids), return_attachments=bool(backend_ids)))
                except core.ControllerError as exc:
                    definitely_not_admitted = (
                        exc.status is not None and 400 <= exc.status < 500
                    ) or exc.code in {"invalid_key", "state_failed", "closed", "denied", "busy"}
                    if definitely_not_admitted:
                        with self.attachment_lock:
                            for alias in raw_ids:
                                if alias in self.attachment_refs:
                                    self.attachment_refs[alias]["claimed"] = False
                    raise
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
