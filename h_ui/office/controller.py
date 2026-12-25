"""Office controller. A 202 is admission. Only a verified mailbox reply completes a wait."""
from __future__ import annotations

import base64
from collections import deque
from dataclasses import replace
import hashlib
import queue
import random
import re
import secrets
import threading
import time

from . import contract
from .models import ATTACHMENT_MAX_CAPTION_BYTES, Event, OfficeError, Snapshot
from .state import State
from .controls import OfficeControls, denied


def remember(items, value):
    items.append(value)
    del items[:-1024]


class Controller(OfficeControls):
    def __init__(self, adapter, *, chat_id, bot_id, state_dir, emit, timeout_s=120, before_submit=None):
        self.api = adapter
        self.emit = emit
        self.before_submit = before_submit
        self.timeout = timeout_s
        self.lock = threading.RLock()
        self.discovery_lock = threading.Lock()
        self.inbox = threading.Lock()
        self.stopped = threading.Event()
        self.wake = threading.Event()
        self.presence_refresh = threading.Event()
        self.jobs = queue.Queue(maxsize=32)
        self.threads = set()
        self.retiring = None
        self.active = None
        self.deadline = None
        self.next_check = None
        self.watcher = None
        self.retries = {}  # Exact bodies are memory-only. Restart invalidates recovery.
        self.info = adapter.discover(startup=True)
        scope = [adapter.host, adapter.port, adapter.tls, self.info.office,
                 adapter.participant, str(bot_id), str(chat_id)]
        # Preserve existing operator checkpoints while separating device access.
        if self.info.role == "device":
            scope.append("device")
        self.store = State(state_dir, scope)
        self.data = d = self.store.data
        self.first_snapshot = not d["revision"]
        if self.first_snapshot:
            d["events"] = self.info.watermark
            choices = [a.name for a in self.info.agents if a.can_send]
            if self.info.lead in choices:
                d["selected"] = self.info.lead
            elif len(choices) == 1:
                d["selected"] = choices[0]
        if not self._find(d["selected"]):
            d["selected"] = None
        for name in list(d["contexts"]):
            if not self._find(name):
                del d["contexts"][name]
        for row in d["sends"]:
            if row["phase"] == "pending":
                row["phase"] = "uncertain"
        for field, path, grant in self._feeds():
            if grant in self.info.grants and d[field] is None:
                d[field] = self._tail(path)
        d["revision"] += 1
        self.store.save()

    def _feeds(self):
        return (("messages", self.api.mailbox, "messages_feed"), ("alerts", "/alerts", "alerts"))

    def _tail(self, path):
        cursor = "0-0"
        for row in self.api.pages(path):
            cursor = row["cursor"]
        return cursor

    def _spawn(self, func, *args):
        def run():
            try:
                func(*args)
            except Exception:
                with self.lock:
                    if not self.stopped.is_set():
                        self.stopped.set()
                        self.emit(Event("fatal", code="office", text="Office client stopped safely. Check configuration."))
            finally:
                with self.lock:
                    self.threads.discard(threading.current_thread())
        with self.lock:
            if not self.stopped.is_set():
                worker = threading.Thread(target=run, daemon=True)
                self.threads.add(worker)
                worker.start()

    def start(self):
        with self.lock:
            if not self.threads:
                self._spawn(self._sender)
                self._spawn(self._events)
                self._spawn(self._reconcile)

    def shutdown(self, timeout_s=3):
        until = time.monotonic() + timeout_s
        self.stopped.set()
        self.wake.set()
        self.api.abort()
        with self.lock:
            workers = list(self.threads)
        for t in workers:
            if t != threading.current_thread():
                t.join(max(0, until - time.monotonic()))

    def _find(self, name):
        return next((a for a in self.info.agents if a.name == name), None)

    def _require(self, grant):
        if grant not in self.info.grants or self.stopped.is_set():
            raise denied()

    def _check(self, revision):
        if revision is not None and revision != self.data["revision"]:
            raise OfficeError("stale", "Menu expired. Open it again.")

    def _save(self, *, changed=False):
        if changed:
            self.data["revision"] += 1
        self.store.save()
        if changed:
            self.emit(Event("snapshot", snapshot=self.snapshot()))

    def _refresh(self):
        with self.discovery_lock:
            info = self.api.discover()
            with self.lock:
                if info.office != self.info.office or info.role != self.info.role:
                    raise OfficeError("identity", "Office identity changed.")
                changed = info.permissions() != self.info.permissions()
                self.info = info
                if changed:
                    for name in list(self.data["contexts"]):
                        if not self._find(name):
                            del self.data["contexts"][name]
                    if not self._find(self.data["selected"]):
                        self.data["selected"] = None
                    if self.active:
                        target = self._find(self.active["agent"])
                        if (not target or target.port_type != self.active.get("port") or not target.can_send
                                or target.port_type == "tmux" and not target.can_activity):
                            self._unwatch()
                    self._save(changed=True)
                return info

    def snapshot(self, refresh=False):
        if refresh:
            self._refresh()
        with self.lock:
            d = self.data
            active = self.active and self.active["agent"]
            cancel = bool(active and getattr(self._find(active), "can_cancel", False)
                          and not self.active.get("stop") and not self.active.get("terminal"))
            return Snapshot(self.info.office, d["revision"], self.info.agents, d["selected"],
                            self.info.grants, d["activity"], self.active and self.active["turn"],
                            d["sends"][-1]["turn"] if d["sends"] else None,
                            dict(self.info.accounts), self.info.can_broadcast, active, cancel, self._retirable(),
                            self.info.can_pause, self.info.lead, self.info.role, self.info.attachment_limit)

    def is_duplicate(self, dedup_key):
        with self.lock:
            return str(dedup_key) in self.data["seen"]

    def _claim(self, key):
        if not key or len(str(key)) > 128 or self.stopped.is_set():
            raise denied()
        remember(self.data["seen"], str(key))

    def select(self, agent, dedup_key, revision=None):
        with self.lock:
            if not self.is_duplicate(dedup_key):
                self._check(revision)
                if agent == self.retiring or not self._find(agent):
                    raise denied()
                self._claim(dedup_key)
                self.data["selected"] = agent
                self._save(changed=True)
            return self.snapshot()

    def set_activity(self, enabled, dedup_key):
        with self.lock:
            if not self.is_duplicate(dedup_key):
                self._claim(dedup_key)
                self.data["activity"] = bool(enabled)
                self._save(changed=True)
                if self.active and self.active.get("port") == "tmux":
                    self._unwatch()
                    if self.active.get("stream"):
                        self._watch(self.active, None)
            return self.snapshot()

    def usage(self):
        self._require("usage")
        return self.api.usage()

    def alerts(self, limit=10):
        self._require("alerts")
        rows = deque(maxlen=min(max(limit, 1), 100))
        for row in self.api.pages("/alerts"):
            alert = contract.parse(row, kind="alert")
            if alert and not any(a.dedup_key == alert.dedup_key for a in rows):
                rows.append(alert)
        return tuple(rows)

    def _turn(self, turn_id):
        return next((r for r in reversed(self.data["sends"]) if turn_id is None or r["turn"] == turn_id), None)

    def delivery_stream(self, stream_id):
        with self.lock:
            self._require("deliveries")
            if not isinstance(stream_id, str) or not contract.ID.fullmatch(stream_id):
                raise OfficeError("unknown", "No confirmed delivery ID. Do not resend automatically.")
        return self.api.delivery(stream_id)

    def delivery(self, turn_id=None):
        with self.lock:
            self._require("deliveries")
            row = self.data["control"] if turn_id is None and self.data["control"] else self._turn(turn_id)
            if not row or not row.get("stream"):
                raise OfficeError("unknown", "No confirmed delivery ID. Do not resend automatically.")
        return self.api.delivery(row["stream"])

    def _event(self, kind, row, **fields):
        self.emit(Event(kind, row["turn"], row["agent"], row["prompt"],
                        stream_id=row.get("stream"), **fields))

    def _finish(self, code, text):
        row = self.active
        self.active = self.deadline = None
        self._unwatch()
        if code:
            self._event("ended", row, code=code, text=text)

    def dismiss(self, turn_id=None):
        with self.lock:
            if not self.active or turn_id and turn_id != self.active["turn"]:
                return False
            if self.active.get("port") in contract.LIVE:
                return False
            self._finish("dismissed", "Stopped waiting locally. The agent may still reply.")
            return True

    def cancel(self, turn_id, dedup_key):
        """Signal Stop on this turn only. Never cancel a selected name or caller-supplied run ID."""
        with self.lock:
            row = self.active
            if (not row or row["turn"] != turn_id or self.is_duplicate(dedup_key)
                    or row.get("port") not in contract.LIVE or not self.snapshot().can_cancel):
                return False
            self._claim(dedup_key)
            row["stop"] = secrets.token_hex(16)
            self._save()
            if row.get("stream"):
                self._spawn(self._cancel_live, row)
            return True

    def _cancel_live(self, row):
        try:
            self._refresh()
            with self.lock:
                target = self._find(row["agent"])
                if self.active is not row or row.get("terminal"):
                    return
                if not target or target.port_type != row["port"] or not target.can_cancel:
                    raise denied()
            self.api.cancel(row["agent"], row["stream"], row["stop"])
        except OfficeError:
            with self.lock:
                if self.active is row:
                    self._event("message", row, text="Stop could not be verified. Still waiting for the outcome.")

    def _runs(self, row, watcher):
        """Resume the per-message feed. Only the paired mailbox can answer."""
        _, path = watcher
        after = None
        sequence = 0
        while not self.stopped.is_set() and self.watcher is watcher:
            try:
                for kind, item in self.api.stream(path, after):
                    after = item["cursor"]
                    with self.lock:
                        if self.watcher is not watcher or self.active is not row:
                            return
                        seq = item.get("sequence")
                        if (kind != "run" or item.get("agent") != row["agent"]
                                or item.get("stream_id") != row["stream"]
                                or type(seq) is not int or seq <= sequence):
                            continue
                        sequence = seq
                        event = item.get("type")
                        if event == "tool.started" and self.data["activity"]:
                            name = item.get("tool")
                            if (getattr(self._find(row["agent"]), "can_activity", False)
                                    and isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9._:-]{1,80}", name)):
                                self._event("activity", row, tool=name)
                        if event not in ("run.completed", "run.cancelled", "run.failed"):
                            continue
                        status = event[4:]
                        if item.get("status") != status:
                            continue
                        row["terminal"] = status
                        if status == "completed":
                            self.deadline = min(self.deadline, time.monotonic() + 2)
                            self.wake.set()
                        else:
                            row["phase"] = "failed"
                            self._finish(status, "Run cancelled." if status == "cancelled" else "Run failed.")
                        self._save()
                        return
            except OfficeError as exc:
                if exc.status == 410:
                    # Recover the specific turn, never with an office cursor.
                    after = None
                    try:
                        self._refresh()
                        if self.watcher is not watcher:
                            return
                        self.api.agent(row["agent"])
                        self._custody(row)
                        self.wake.set()
                    except OfficeError as recovery:
                        if not recovery.retryable:
                            raise
                elif exc.status == 401:
                    raise
                elif not exc.retryable:
                    return
            self.stopped.wait(.25)

    def _authorize(self, name, *, attachment=False):
        a = self._find(name)
        if (not a or not (a.can_attach if attachment else a.can_send) or a.switching is not None
                or (a.paused and a.port_type != "tmux")
                or self.stopped.is_set() or name == self.retiring):
            raise denied()
        return a

    def _enqueue(self, row, raw, key, retry):
        if self.active and (self.active.get("port") in contract.LIVE or row["port"] in contract.LIVE):
            raise OfficeError("busy", "A live turn is still active. Wait for its outcome.")
        if self.jobs.full():
            raise OfficeError("busy", "Send queue is full.")
        self._claim(key)
        if not retry:
            self.data["sends"].append(row)
            del self.data["sends"][:-256]
        self.data["control"] = None
        row["phase"] = "pending"
        self._save()
        if self.active:
            self._finish("superseded", "Superseded. Later replies will appear separately.")
        self.active = row
        self._event("thinking", row)
        self.jobs.put_nowait((row, raw, retry))

    def send(self, text, dedup_key, prompt_ref, *, agent=None):
        with self.lock:
            if self.is_duplicate(dedup_key):
                return None
            target = self._authorize(self.data["selected"] if agent is None else agent)
            if not isinstance(text, str) or not text.strip() or type(prompt_ref) is not int:
                raise denied()
            context = None
            body = {"text": text}
            if target.can_new:
                context = self.data["contexts"].setdefault(target.name, "hui-" + secrets.token_hex(16))
                body = {"kind": "Message", "payload": {"text": text, "context": context}}
            raw = self.api.envelope(body, self.info.limit)
            row = dict(turn=secrets.token_hex(16), agent=target.name, prompt=prompt_ref,
                       port=target.port_type, context=context,
                       created=time.time(), key=secrets.token_hex(16), digest=hashlib.sha256(raw).hexdigest())
            self._enqueue(row, raw, dedup_key, False)
            return row["turn"]

    def send_attachment(self, filename, mime_type, data, dedup_key, prompt_ref, *, caption="", agent=None):
        with self.lock:
            if self.is_duplicate(dedup_key):
                return None
            target = self._authorize(self.data["selected"] if agent is None else agent, attachment=True)
            if type(prompt_ref) is not int:
                raise denied()
            if not contract.valid_attachment_filename(filename):
                raise OfficeError("invalid", "Attachment filename is invalid.")
            if not contract.valid_attachment_mime_type(mime_type):
                raise OfficeError("invalid", "Attachment MIME type is invalid.")
            if not isinstance(data, (bytes, bytearray)) or not data:
                raise OfficeError("invalid", "Attachment is empty.")
            if len(data) > self.info.attachment_limit:
                raise OfficeError("too_large", "Attachment exceeds the office size limit.", 413)
            if caption is None:
                caption = ""
            if not isinstance(caption, str) or len(caption.encode("utf-8")) > ATTACHMENT_MAX_CAPTION_BYTES:
                raise OfficeError("invalid", "Attachment caption is too long.")
            payload = {
                "filename": filename,
                "mime_type": mime_type,
                "content_base64": base64.b64encode(bytes(data)).decode("ascii"),
            }
            if caption:
                payload["caption"] = caption
            body = {"kind": "Attachment", "payload": payload}
            wire_limit = (self.info.attachment_limit * 4 // 3) + 131072
            raw = self.api.envelope(body, wire_limit)
            row = dict(turn=secrets.token_hex(16), agent=target.name, prompt=prompt_ref,
                       port=target.port_type, context=None, attachment=True, no_retry=True,
                       created=time.time(), key=secrets.token_hex(16), digest=hashlib.sha256(raw).hexdigest())
            self._enqueue(row, raw, dedup_key, False)
            return row["turn"]

    def retry(self, turn_id, dedup_key):
        with self.lock:
            if self.is_duplicate(dedup_key) or turn_id not in self.retries:
                return False
            row = self._turn(turn_id)
            raw, until = self.retries[turn_id]
            if (not row or row["phase"] != "uncertain" or time.monotonic() >= until
                    or not 0 <= time.time() - row["created"] < 23*3600
                    or hashlib.sha256(raw).hexdigest() != row["digest"]):
                return False
            self._authorize(row["agent"])
            self._enqueue(row, raw, dedup_key, True)
            self.retries.pop(turn_id, None)
            return True

    def _sender(self):
        while not self.stopped.is_set():
            try:
                row, raw, retry = self.jobs.get(timeout=.1)
            except queue.Empty:
                continue
            if self.stopped.is_set():
                return
            try:
                self._submit(row, raw, retry)
            finally:
                del raw  # Never retain an admitted prompt on an idle worker.

    def _submit(self, row, raw, retry):
        if self.before_submit:
            self.before_submit(row["turn"])
        try:
            self._refresh()
            with self.lock:
                target = self._authorize(row["agent"], attachment=bool(row.get("attachment")))
                if target.port_type != row["port"] or (row["context"] and (
                        not target.can_new or self.data["contexts"].get(target.name) != row["context"])):
                    raise denied()
                watch = target.port_type == "tmux" and not target.paused and target.can_activity and self.data["activity"]
            tail = None
            if watch:
                try:
                    tail = self._tail(f"/agents/{target.name}/activity")
                except OfficeError:
                    pass  # Optional observation must not block chat.
        except OfficeError as e:
            with self.lock:
                self._failure(row, e, raw, uncertain=retry, recover=False)
            return
        # Serialize mailbox correlation with admission, never with the poll loop.
        with self.inbox:
            with self.lock:
                if self.stopped.is_set():
                    return
                if row.get("stop"):
                    row["phase"] = "uncertain" if retry else "rejected"
                    self._finish("cancelled", "Stopped before sending." if not retry else "Retry stopped. Admission unknown.")
                    self._save()
                    return
            try:
                sid, cid = self.api.submit(target.name, raw, row["key"])
            except OfficeError as e:
                # A 409 may be a pending or indeterminate reservation. The
                # operator must not be offered a fresh key or another retry.
                lost = e.status is None or e.status == 408 or e.status >= 500 or e.status < 400
                can_recover = lost and not retry and not row.get("no_retry")
                with self.lock:
                    self._failure(row, e, raw, uncertain=lost or e.status == 409, recover=can_recover)
                return
            with self.lock:
                row.update(stream=sid, correlation=cid, phase="admitted")
                self._save()
                self._event("accepted", row, code="paused" if target.paused else None)
                if row is self.active:
                    self.deadline = time.monotonic() + self.timeout
                    self.next_check = time.monotonic() + 2
                    if not target.paused:
                        self._watch(row, tail)
                    if row.get("stop"):
                        self._spawn(self._cancel_live, row)
            self.wake.set()

    def _failure(self, row, error, raw, *, uncertain, recover):
        row["phase"] = "uncertain" if uncertain else "rejected"
        if row is self.active:
            self._finish(None, "")
        if recover:
            if len(self.retries) >= 16:
                self.retries.pop(next(iter(self.retries)))
            self.retries[row["turn"]] = (raw, time.monotonic() + 23*3600)
        self._save()
        text = error.message
        if uncertain and error.status != 409:
            text = ("Attachment admission uncertain. Check the office before sending again."
                    if row.get("attachment")
                    else "Admission uncertain. Do not send again with a new key.")
        self._event(row["phase"], row, code=error.code, can_retry=recover, text=text)

    def _mail(self, item):
        # The multiplexed event is never authoritative. Read only the paired mailbox.
        kind = item.get("kind")
        route, payload = item.get("l2"), item.get("payload")
        sid = item.get("stream_id")
        if (kind not in ("Message", "Attachment") or not isinstance(route, dict) or not isinstance(payload, dict)
                or route.get("destination") != self.api.participant or not self._find(route.get("source"))
                or not isinstance(sid, str) or not contract.ID.fullmatch(sid)
                or sid in self.data["incoming"]):
            return None
        agent, ref = route["source"], item.get("in_reply_to")
        row = next((r for r in reversed(self.data["sends"])
                    if ref and r.get("stream") == ref and r["agent"] == agent), None)
        if kind == "Attachment":
            remember(self.data["incoming"], sid)
            att, reason = contract.parse_attachment_payload(payload, max_bytes=self.info.attachment_limit)
            if att is None:
                return Event("attachment_rejected", row and row["turn"], agent, row and row["prompt"],
                             code="invalid_attachment",
                             text=f"{agent} sent an attachment that was refused ({reason}).",
                             stream_id=sid)
            return Event("attachment", row and row["turn"], agent, row and row["prompt"],
                         stream_id=sid, attachment=att)
        if not isinstance(payload.get("text"), str) or not payload["text"].strip():
            return None
        remember(self.data["incoming"], sid)
        first = row is not None and row is self.active
        if row:
            row["phase"] = "answered"
        if first:
            self._finish(None, "")
        return Event("reply" if first else "message", row and row["turn"], agent,
                     row and row["prompt"], payload["text"], stream_id=sid)

    def _drain(self):
        for field, path, grant in self._feeds():
            if grant not in self.info.grants:
                continue
            with self.inbox:
                if self.data[field] is None:
                    mark = self._tail(path)
                    with self.lock:
                        self.data[field] = mark
                        self._save()
                    continue
                for item in self.api.pages(path, self.data[field]):
                    with self.lock:
                        if grant not in self.info.grants or self.stopped.is_set():
                            break
                        event = None
                        if field == "messages":
                            event = self._mail(item)
                        else:
                            alert = contract.parse(item, kind="alert")
                            if alert and alert.dedup_key not in self.data["notified"]:
                                remember(self.data["notified"], alert.dedup_key)
                                event = Event("alert", agent=alert.agent, alert=alert)
                        self.data[field] = item["cursor"]
                        self._save()
                        if event:
                            self.emit(event)

    def _custody(self, row, *, expired=False):
        status = "unknown"
        try:
            status = self.delivery(row["turn"]).state
        except OfficeError as error:
            if error.status in (401, 403):
                raise
        with self.lock:
            if row.get("terminal") == "completed":
                if expired and row is self.active:
                    self._finish("reply_unavailable", "Completed, reply unavailable. Later replies appear separately.")
            elif status == "failed" and row["phase"] == "admitted":
                row["phase"] = "failed"
                self._save()
                if row is self.active:
                    self._finish("failed", "Delivery failed.")
            elif expired and row is self.active:
                self._finish("timeout", f"Stopped waiting. Delivery: {status}. Later replies appear separately.")

    def _reconcile(self):
        while not self.stopped.is_set():
            self.wake.clear()
            try:
                if self.presence_refresh.is_set():
                    self.presence_refresh.clear()
                    try:
                        self._refresh()
                    except OfficeError as error:
                        if not error.retryable:
                            raise
                        self.presence_refresh.set()
                self._drain()
            except OfficeError as e:
                if not e.retryable:
                    raise
            with self.lock:
                now = time.monotonic()
                self.retries = {k: v for k, v in self.retries.items() if v[1] > now}
                row, deadline = self.active, self.deadline
                due = bool(deadline and now >= min(self.next_check, deadline))
                if due:
                    elapsed = now - (deadline - self.timeout)
                    self.next_check = now + min(30, max(2, elapsed))
            if due:
                self._custody(row, expired=now >= deadline)
            self.wake.wait(max(.01, min(2, deadline - time.monotonic())) if deadline else 2)

    def _resync(self, info):
        # Keep the first roster watermark, even when null. Later snapshots
        # can already include events that were absent from the roster.
        with self.lock:
            pending = [r for r in self.data["sends"] if r["phase"] == "admitted"]
            targets = {r["agent"] for r in pending} | {self.data["selected"]}
        for name in targets:
            if self._find(name):
                self.api.agent(name)
        if "deliveries" in info.grants:
            for row in pending:
                self._custody(row)
        if "messages_feed" in info.grants:
            # Rebuild feed coverage, but only the paired mailbox can supply text
            # or correlation. A single mailbox drain covers all wake-ups.
            for _ in self.api.pages("/messages"):
                pass
        self._drain()
        with self.lock:
            self.data["events"] = info.watermark
            self._save()
            self.emit(Event("snapshot", snapshot=self.snapshot(), code="resync"))

    def _events(self):
        refresh = stale = False
        snapshot = self.first_snapshot
        delay = .1
        while not self.stopped.is_set():
            try:
                if refresh:
                    info = self._refresh()
                    if stale:
                        self._resync(info)
                        stale = False
                        snapshot = True
                refresh = True
                if "events_stream" not in self.info.grants:
                    self.stopped.wait(5)
                    continue
                after = self.data["events"]
                for kind, row in self.api.stream("/events/stream", after, snapshot=snapshot):
                    snapshot = False
                    delay = .1
                    with self.lock:
                        if self.stopped.is_set() or "events_stream" not in self.info.grants:
                            break
                        if kind == "presence" and self._find(row.get("agent")):
                            name, state = row["agent"], row.get("state")
                            if state in ("idle", "working", "unknown"):
                                agents = tuple(replace(a, presence=state) if a.name == name else a
                                               for a in self.info.agents)
                                self.info = replace(self.info, agents=agents)
                                self.emit(Event("snapshot", snapshot=self.snapshot()))
                                if after is None:
                                    # No replay-end frame exists. Reconcile retained
                                    # transitions against the roster in the reader.
                                    self.presence_refresh.set()
                                    self.wake.set()
                        elif kind == "alert" or kind in ("message", "attachment") and row.get("destination") == self.api.participant:
                            self.wake.set()
                        self.data["events"] = row["cursor"]
                        self._save()
            except OfficeError as e:
                if e.status == 410:
                    stale = True
                elif not e.retryable:
                    raise
            self.stopped.wait(delay * random.uniform(.8, 1.2))
            delay = min(delay * 2, 5)

    def _unwatch(self):
        if self.watcher:
            _, path = self.watcher
            self.watcher = None
            self.api.abort(path)

    def _watch(self, row, tail):
        if row.get("port") in contract.LIVE:
            path = f"/agents/{row['agent']}/runs/stream?stream_id={row['stream']}"
            self.watcher = (object(), path)
            self._spawn(self._runs, row, self.watcher)
        elif self.data["activity"] and getattr(self._find(row["agent"]), "can_activity", False):
            path = f"/agents/{row['agent']}/activity/stream"
            self.watcher = (object(), path)
            self._spawn(self._activity, row, self.watcher, tail)

    def _activity(self, row, watcher, tail):
        # tmux tools are agent-level observations, never reply evidence.
        _, path = watcher
        while not self.stopped.is_set() and self.watcher is watcher:
            try:
                if tail is None:
                    tail = self._tail(path.removesuffix("/stream"))
                if self.watcher is not watcher:
                    return
                for kind, item in self.api.stream(path, tail):
                    tail = item["cursor"]
                    with self.lock:
                        if self.watcher is not watcher or self.active is not row:
                            return
                        name = item.get("tool")
                        if (kind == "activity" and item.get("agent") == row["agent"]
                                and item.get("kind") == "tool" and isinstance(name, str)
                                and re.fullmatch(r"[a-zA-Z0-9._:-]{1,80}", name)):
                            self._event("activity", row, tool=name)
            except OfficeError as e:
                if e.status == 410:
                    tail = None
                elif not e.retryable:
                    return
            self.stopped.wait(.25)
