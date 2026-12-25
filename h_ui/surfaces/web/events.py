"""One ordered reducer and bounded replay window for all browser tabs."""
from collections import deque
from copy import deepcopy
from dataclasses import asdict
import json
import queue
import re
import secrets
import threading

from h_ui import core
from .policy import Problem, require


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def project(value):
    data = asdict(value)
    data.pop("chat_id", None)
    data.pop("run_id", None)
    if isinstance(value, core.Exchange):
        if not data.get("attachments"):
            data.pop("attachments", None)
        if data.get("attachment_error") is None:
            data.pop("attachment_error", None)
    if isinstance(value, core.ChatSnapshot):
        data["effective_actions"] = sorted(value.effective_actions)
        for provider in data["providers"]:
            reason = provider["reason"]
            if reason is not None and (not isinstance(reason, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", reason)):
                provider["reason"] = "unavailable"
    return data


def new_turn(tid, provider):
    return dict(turn_id=tid, provider=provider, phase="thinking", accepted=False,
                segment_id=None, draft="", draft_truncated=False, activity=[], terminal=None)


class Feed:
    MAX_FRAMES = 512
    MAX_BYTES = 4 * 1024 * 1024
    DRAFT_BYTES = 64 * 1024

    def __init__(self):
        self.condition = threading.Condition()
        self.incoming = queue.SimpleQueue()
        self.epoch = secrets.token_hex(12)
        self.sequence = self.size = 0
        self.frames = deque()
        self.checks = []
        self.turn = None
        self.closed = False
        self.projector = None

    def start(self, snapshot, recovery):
        self.snapshot = project(snapshot)
        if recovery:
            tid = recovery.turn_id
            known = bool(recovery.run_id)
            self.turn = new_turn(tid, recovery.provider)
            self.turn.update(phase="uncertain", accepted=known, terminal=project(core.TurnTerminal(
                "", tid, "uncertain", can_check_status=known,
                error_message="Outcome unknown before restart. Check history or workspace.")))
            if known:
                self.checks.append(tid)
        self.worker = threading.Thread(target=self._consume, daemon=True)
        self.worker.start()

    def _consume(self):
        try:
            while (event := self.incoming.get()) is not None:
                if isinstance(event, threading.Event):
                    event.set()
                    continue
                with self.condition:
                    self._reduce(event)
                    self.condition.notify_all()
        except Exception:
            # A broken reducer is fatal. Close the feed without logging payloads.
            return
        finally:
            with self.condition:
                self.closed = True
                self.condition.notify_all()

    def close(self):
        self.incoming.put(None)
        self.worker.join(1)

    def _reduce(self, event):
        tid = getattr(event, "turn_id", None)
        current = self.turn and tid == self.turn["turn_id"]
        data = project(event)
        if self.projector is not None:
            data = self.projector(event, data)
        if isinstance(event, core.StateChanged):
            self.snapshot = project(event.snapshot)
            data = {"snapshot": self.snapshot}
        elif isinstance(event, core.TurnStarted):
            self.turn = new_turn(tid, event.provider)
        elif isinstance(event, core.TurnBusy):
            data["scope"] = "external" if current else "own"
            if current:
                self.turn.update(phase="busy", terminal=None)
        elif isinstance(event, core.TurnRejected):
            if not current:
                self.turn = new_turn(tid, self.snapshot["selected_provider"])
            self.turn.update(phase="rejected", terminal=None)
        elif not current or self.turn["terminal"]:
            return
        elif isinstance(event, core.TurnAccepted):
            if self.turn["accepted"]:
                return
            self.turn["accepted"] = True
            if self.turn["phase"] != "stopping":
                self.turn["phase"] = "accepted"
        elif isinstance(event, core.TurnStopping):
            self.turn["phase"] = "stopping"
        elif isinstance(event, core.TurnProgress):
            for name in ("call_id", "name", "state", "outcome"):
                v = data[name]
                if not isinstance(v, str) or not re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,160}", v):
                    data[name] = None
            steps = self.turn["activity"]
            step = {k: v for k, v in data.items() if k != "turn_id"}
            match = next((i for i, old in enumerate(steps) if step["call_id"]
                          and old["call_id"] == step["call_id"]), None)
            if match is None:
                steps.append(step)
                del steps[:-12]
            else:
                step["name"] = step["name"] or steps[match]["name"]
                steps[match] = step
        elif isinstance(event, (core.TurnTextDelta, core.TurnTextReplace)):
            append = isinstance(event, core.TurnTextDelta) and event.segment_id == self.turn["segment_id"]
            text = event.delta if isinstance(event, core.TurnTextDelta) else event.text
            raw = ((self.turn["draft"] if append else "") + text).encode()
            self.turn.update(segment_id=event.segment_id,
                             draft=raw[-self.DRAFT_BYTES:].decode(errors="ignore"),
                             draft_truncated=len(raw) > self.DRAFT_BYTES or append and self.turn["draft_truncated"])
        elif isinstance(event, core.TurnTerminal):
            self.turn.update(phase=event.outcome, terminal=data)
            if event.outcome != "cancelled":
                self.turn.update(draft="", draft_truncated=False)
            if event.can_check_status:
                self.checks.append(tid)
                del self.checks[:-16]
        else:
            return
        self.sequence += 1
        frame = (f"id: {self.cursor}\nevent: {type(event).__name__}\ndata: ".encode() + encode(data) + b"\n\n")
        self.frames.append(frame)
        self.size += len(frame)
        while len(self.frames) > self.MAX_FRAMES or self.size > self.MAX_BYTES:
            self.size -= len(self.frames.popleft())

    @property
    def cursor(self):
        return f"{self.epoch}:{self.sequence}"

    def view(self):
        # Wait for events already enqueued by a completed action. The core
        # producer never waits for the reducer or for any browser socket.
        fence = threading.Event()
        self.incoming.put(fence)
        if not fence.wait(2):
            raise Problem(503, "unavailable", "Snapshot unavailable.")
        with self.condition:
            return {"snapshot": self.snapshot, "turn": deepcopy(self.turn),
                    "checks": self.checks.copy(), "cursor": self.cursor}

    def claim_check(self, tid):
        with self.condition:
            if tid not in self.checks:
                raise Problem(409, "stale", "This status check is unavailable.")
            self.checks.remove(tid)
            if self.turn and tid == self.turn["turn_id"]:
                self.turn["terminal"]["can_check_status"] = False

    def checked(self, tid, result):
        with self.condition:
            if self.turn and tid == self.turn["turn_id"] and result["outcome"] != "running":
                self.turn.update(phase=result["outcome"], terminal=dict(result, turn_id=tid, can_check_status=False))

    def position(self, cursor):
        match = re.fullmatch(r"([0-9a-f]{24}):(0|[1-9][0-9]{0,18})", cursor)
        require(match)
        return int(match[2]) if match[1] == self.epoch else -1

    def next_frame(self, position, valid, timeout=15):
        with self.condition:
            self.condition.wait_for(lambda: self.closed or position != self.sequence or not valid(), timeout)
            if self.closed or not valid():
                return None
            offset = position - (self.sequence - len(self.frames))
            if offset < 0 or position > self.sequence:
                return b"event: reset\ndata: {}\n\n"
            if position == self.sequence:
                return b": keepalive\n\n"
            return self.frames[offset]
