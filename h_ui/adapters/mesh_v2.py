"""Office turns. A live AG-UI POST and a queued envelope have different lifetimes."""

from dataclasses import dataclass, field
import hashlib
import re
import secrets
import threading
import time
from urllib.parse import urlencode

from ..core.backend import Accepted, Progress, Rejected, Result, Text, Uncertain
from ..core.models import BackendSummary, Limits, PathCaps, TargetCaps, TargetSummary, UiError
from ._http import BeforeSend, HTTPError, Transport, reference, sse


_AGUI = PathCaps("agui", True, "delta", True, True, False, False, "delivery")
_ENVELOPE = PathCaps("envelope", True, "both", True, True, False, True, "delivery")
_TMUX = PathCaps("tmux", False, "none", True, False, False, True, "delivery")
_MAILBOX = "/agents/api/messages"
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_ID = re.compile(r"[a-f0-9]{32}")


def context_name(thread):
    return "agui-" + hashlib.sha256(thread.encode()).hexdigest()[:24]


@dataclass
class OfficeTurn:
    agent: str
    path: str
    stream_id: str
    reader: object = None
    run: str | None = None
    thread: str | None = None
    mailbox: str | None = None
    activity: str | None = None
    closed: threading.Event = field(default_factory=threading.Event)

    @property
    def base(self):
        return "/agents/" + self.agent


def _agui(turn, records):
    """Keep only the latest assistant message and local tool/segment IDs."""
    current = None
    segment = 0
    pieces = []
    calls = {}
    for _, _, event in records:
        kind = event.get("type")
        if kind in {"RUN_STARTED", "RUN_FINISHED"}:
            if event.get("runId") != turn.run or event.get("threadId") != turn.thread:
                raise UiError("Unexpected office run.")
        if kind == "RUN_STARTED":
            yield Progress("input")
        elif kind == "TEXT_MESSAGE_START" and event.get("role") == "assistant":
            current = event["messageId"]
            segment += 1
            pieces.clear()
        elif kind == "TEXT_MESSAGE_CONTENT":
            if current is None or event.get("messageId") != current or not isinstance(event.get("delta"), str):
                raise UiError("Unexpected office message.")
            pieces.append(event["delta"])
            yield Text(str(segment), event["delta"])
        elif kind == "TEXT_MESSAGE_END":
            current = None
        elif kind == "TOOL_CALL_START":
            local = str(len(calls))
            name = event["toolCallName"]
            calls[event["toolCallId"]] = (local, name)
            pieces.clear()
            current = None
            yield Progress("tool", local, name, "started")
        elif kind == "TOOL_CALL_RESULT":
            call = calls.get(event.get("toolCallId"))
            if call:
                state = "completed" if event.get("content") == "completed" else "interrupted"
                yield Progress("tool", *call, state)
        elif kind == "RUN_FINISHED":
            outcome = event.get("outcome", {}).get("type")
            if outcome == "cancelled":
                yield Result("cancelled")
            elif outcome == "success" and pieces:
                yield Result("completed", "".join(pieces))
            else:
                yield Result("uncertain")
            return
        elif kind == "RUN_ERROR":
            code = event.get("code")
            if code == "reply_unavailable":
                yield Result("completed", warnings=("reply_unavailable",))
            elif code in {"run_timeout", "stream_read_error", "delivery_unresolved"}:
                yield Result("uncertain", error_code=code)
            else:
                reason = "delivery_failed" if code == "delivery_failed" else "run_failed"
                yield Result("failed", error_code=reason, error_text="Office run failed.")
            return
    yield Result("uncertain", error_code="reader_lost")


class MeshV2:
    summary = BackendSummary("mesh", "2", True, "target", has_office_adapter=True,
                             office_grants=frozenset({"agents_read", "overview"}))

    def __init__(self, config, *, scope="default"):
        if config.kind != "mesh":
            raise UiError("Expected an office backend.")
        self.http = Transport(config)
        self.instance_id = reference("mesh", config.url, scope)

    def list_targets(self):
        who = self.http.json("GET", "/whoami")
        if who.get("participant", False) is not None or who.get("kinds") != ["*"]:
            raise UiError("Office operator access required.")
        rows = self.http.json("GET", "/agents").get("agent_details", [])
        targets = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            name, port = row.get("agent"), row.get("port_type")
            if (not isinstance(name, str) or not _NAME.fullmatch(name) or name in {"api", "host", "relay"}
                    or port not in ("headless", "openshell", "tmux")):
                continue
            try:
                status = self.http.json("GET", "/agents/" + name)
            except HTTPError as exc:
                if exc.status == 404:
                    continue
                raise
            if status.get("port_type") != port or status.get("agent") != name:
                continue
            presence = (status.get("presence") or {}).get("state")
            if presence not in ("working", "idle", "offline"):
                presence = "unknown"
            memory = port != "tmux"
            paths = (_AGUI, _ENVELOPE) if memory else (_TMUX,)
            grants = {"submit", "attachments", "activity_stream"}
            if memory:
                grants.update(("cancel", "contexts"))
            caps = TargetCaps(paths, paths[0], memory, False, memory, True,
                              limits=Limits(prompt_bytes=1048576))
            targets.append(TargetSummary(reference(self.instance_id, name, port), name, port, presence,
                                         row.get("cli"), bool(status.get("delivery_unverified")),
                                         caps, frozenset(grants)))
        return tuple(targets)

    def overview(self):
        board = self.http.json("GET", "/board")
        return {row["agent"]: row["doing"][0]["title"] for row in board["agents"] if row.get("doing")}

    def forget(self, target, session):
        self.http.json("DELETE", f"/agents/{target.label}/contexts/{context_name(session)}")

    def _page(self, path, cursor):
        query = {"limit": 500}
        if cursor:
            query["after"] = cursor
        page = self.http.json("GET", path + "?" + urlencode(query))
        return page[path.rsplit("/", 1)[1]], page.get("next_cursor") or cursor

    def _tail(self, path, signal):
        cursor = None
        while not signal.stopped.is_set():
            _, next_cursor = self._page(path, cursor)
            if next_cursor == cursor:
                return cursor
            cursor = next_cursor
        return cursor

    def submit(self, target, path_id, session, text, opts, cancel_signal):
        if opts or path_id not in {p.path_id for p in target.caps.paths}:
            return Rejected("invalid_request", "Unsupported turn options.")
        base = "/agents/" + target.label
        try:
            live = self.http.json("GET", base)
            if live.get("port_type") != target.port_type or live.get("agent") != target.label:
                return Rejected("target_unavailable", "The target has changed.")
            if path_id != "agui":
                mailbox = self._tail(_MAILBOX, cancel_signal)
                activity = self._tail(base + "/activity", cancel_signal) if path_id == "tmux" else None
        except UiError:
            return Rejected("target_unavailable", "Cannot verify the selected target.")
        if cancel_signal.stopped.is_set():
            return Rejected("cancelled", "Stopped before submission.")
        try:
            if path_id == "agui":
                run = secrets.token_hex(16)
                body = {"threadId": session, "runId": run, "protocolVersion": "1.0",
                        "messages": [{"id": secrets.token_hex(16), "role": "user", "content": text}]}
                reader = self.http.request("POST", base + "/ag-ui", body, stream=True, pending=cancel_signal)
                sid = reader.response.getheader("X-H-Mesh-Stream-Id", "")
                if not _ID.fullmatch(sid):
                    reader.close()
                    return Uncertain()
                return Accepted(OfficeTurn(target.label, path_id, sid, reader, run, session))
            payload = {"text": text}
            if session and path_id == "envelope":
                payload["context"] = context_name(session)
            reply = self.http.json("POST", base + "/envelopes", {"kind": "Message", "payload": payload})
            sid = reply.get("stream_id")
            if isinstance(sid, str) and _ID.fullmatch(sid):
                return Accepted(OfficeTurn(target.label, path_id, sid, mailbox=mailbox, activity=activity))
        except BeforeSend:
            return Rejected("cancelled", "Stopped before submission.")
        except HTTPError as exc:
            if 400 <= exc.status < 500:
                return Rejected("busy" if exc.status == 429 else "rejected", str(exc))
        except UiError:
            pass
        return Uncertain()

    def cancel(self, turn):
        if turn.path == "tmux":
            return "unsupported"
        try:
            self.http.json("POST", f"{turn.base}/runs/{turn.stream_id}/cancel")
            return "requested"
        except UiError:
            reader = turn.reader
            if turn.path == "agui" and reader:
                reader.abort()
            raise

    def close(self, turn):
        turn.closed.set()
        if turn.reader:
            turn.reader.close()
            turn.reader = None

    def _reply(self, turn):
        while True:
            entries, after = self._page(_MAILBOX, turn.mailbox)
            for record in entries:
                if (record.get("l2", {}).get("source") == turn.agent and
                        record.get("in_reply_to") == turn.stream_id and record.get("kind") == "Message"):
                    text = record.get("payload", {}).get("text")
                    if isinstance(text, str) and text.strip():
                        return Result("completed", text)
            if after == turn.mailbox:
                return None
            turn.mailbox = after
            if len(entries) < 500:
                return None

    def status(self, turn):
        answer = self._reply(turn)
        if answer:
            return answer
        state = self.http.json("GET", "/deliveries/" + turn.stream_id).get("state")
        if state == "failed":
            return Result("failed", error_code="delivery_failed", error_text="Delivery failed.")
        return Result("uncertain", error_text="No confirmed reply yet.")

    def _run_feed(self, turn, deadline):
        cursor = None
        calls = {}
        segment = 0
        for attempt in range(5):
            query = {"stream_id": turn.stream_id}
            if cursor:
                query["after"] = cursor
            try:
                with self.http.request("GET", turn.base + "/runs/stream?" + urlencode(query), stream=True) as reader:
                    for current, name, event in sse(reader.response, notify_idle=True):
                        if turn.closed.is_set() or time.monotonic() >= deadline:
                            return
                        if name == "heartbeat":
                            # A delivery can fail before the agent publishes run events.
                            check = self.status(turn)
                            if check.outcome != "uncertain":
                                yield check
                                return
                            continue
                        if not current or event.get("stream_id") != turn.stream_id:
                            break
                        cursor = current
                        kind = event.get("type")
                        if kind in ("assistant.delta", "assistant.message"):
                            yield Text(str(segment), event.get("text", ""), kind == "assistant.message")
                        elif kind in ("tool.started", "tool.completed"):
                            started = kind == "tool.started"
                            if started:
                                segment += 1
                            key = event.get("call_id")
                            local = calls.setdefault(key, str(len(calls))) if key else None
                            yield Progress("tool", local, event.get("tool"), "started" if started else "completed")
                        elif kind == "run.completed":
                            return
                        elif kind in ("run.cancelled", "run.failed"):
                            yield Result(kind.split(".")[1])
                            return
            except UiError:
                pass
            if turn.closed.wait(0.25 * 2**attempt):
                return

    def events(self, turn):
        if turn.path == "agui":
            try:
                yield from _agui(turn, sse(turn.reader.response))
            finally:
                self.close(turn)
            return
        deadline = time.monotonic() + 90
        if turn.path == "envelope":
            for event in self._run_feed(turn, deadline):
                yield event
                if isinstance(event, Result):
                    return
        while time.monotonic() < deadline and not turn.closed.is_set():
            try:
                if turn.path == "tmux":
                    items, turn.activity = self._page(turn.base + "/activity", turn.activity)
                    for item in items:
                        if item.get("kind") in ("input", "output"):
                            yield Progress(item["kind"])
                        elif item.get("kind") == "tool":
                            yield Progress("tool", name=item.get("tool"), state="started")
                answer = self._reply(turn)
                if answer:
                    yield answer
                    return
            except UiError:
                pass  # Resume GETs at their independent, last processed cursors.
            turn.closed.wait(0.5)
        yield Result("uncertain", error_code="reply_missing")
