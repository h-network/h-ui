"""Office turns. A live AG-UI POST and a queued envelope have different lifetimes."""

from dataclasses import dataclass, field
import hashlib
import json
import re
import secrets
import threading
import time
from urllib.parse import urlencode

from ..core.backend import Accepted, Progress, Rejected, Result, Text, Uncertain
from ..core.models import BackendSummary, OfficeUsage, TargetUsage, UiError
from ..core.usage import counters, numeric
from ..core.office import confirmed_action
from ._http import BeforeSend, HTTPError, Transport, reference, sse
from ._mesh_discovery import discover_office, discover_targets
from . import _mesh_membership, _mesh_reads


_MAILBOX = "/agents/api/messages"
_ID = re.compile(r"[a-f0-9]{32}")


def context_name(thread):
    return "agui-" + hashlib.sha256(thread.encode()).hexdigest()[:24]


def _office_usage(report):
    """Keep priced rows separate from unpriced native headless counters."""
    try:
        by_name = {}
        partial = set()
        priced = set()
        for row in report["rows"]:
            name = row["agent"]
            values = by_name.setdefault(name, {})
            if numeric(row.get("usd")):
                priced.add(name)
            for key in ("input", "cache_read", "cache_write", "output"):
                if numeric(row.get(key)):
                    values[key] = values.get(key, 0) + row[key]
        for row in report["headless"]:
            name = row["agent"]
            values = by_name.setdefault(name, {})
            if row.get("usage_is_incomplete"):
                partial.add(name)
            for key, value in counters(row.get("usage")).items():
                values[key] = values.get(key, 0) + value
        targets = []
        for row in report["by_agent"]:
            name, runs = row["agent"], row["headless_runs"]
            if not isinstance(name, str) or type(runs) is not int or runs < 0:
                raise ValueError
            usd = row.get("usd") if name in priced and numeric(row.get("usd")) else None
            targets.append(TargetUsage(name, usd, runs, by_name.get(name, {}), name in partial))
        total = report.get("total_usd")
        return OfficeUsage(total if numeric(total) else None, tuple(targets))
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise UiError("Invalid office usage report.") from None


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
    observe_activity: bool = True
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
    summary = BackendSummary("mesh", "2", False, "target", has_office_adapter=True)

    def __init__(self, config, *, scope="default"):
        if config.kind != "mesh":
            raise UiError("Expected an office backend.")
        self.http = Transport(config)
        self.instance_id = reference("mesh", config.url, scope)

    def list_targets(self):
        office = discover_office(self.http)
        targets = discover_targets(self.http, self.instance_id, office)
        self.summary = office.summary
        return targets

    def overview(self):
        if "overview" not in self.summary.office_grants:
            raise UiError("Office overview unavailable.")
        return _mesh_reads.overview(self.http)

    def board(self, targets, *, single=False):
        if "board_read" not in self.summary.office_grants or (single and len(targets) != 1):
            raise UiError("Office board unavailable.")
        return _mesh_reads.board_entries(self.http, targets, single)

    def alerts(self, limit):
        if "alerts" not in self.summary.office_grants:
            raise UiError("Office alerts unavailable.")
        return _mesh_reads.alert_tail(self.http, limit)

    def stream_alerts(self, after, signal):
        if "alerts" not in self.summary.office_grants:
            raise UiError("Office alerts unavailable.")
        yield from _mesh_reads.stream_alerts(self.http, after, signal)

    def usage(self):
        if "usage" not in self.summary.office_grants:
            raise UiError("Office usage unavailable.")
        return _office_usage(self.http.json("GET", "/usage"))

    def list_providers(self):
        if not {"providers", "agents_admin"} <= self.summary.office_grants:
            raise UiError("Office providers unavailable.")
        return _mesh_membership.provider_choices(self.http.json("GET", "/providers"))

    def hire(self, intent):
        if not {"providers", "agents_admin"} <= self.summary.office_grants:
            raise UiError("Office hire unavailable.")
        _mesh_membership.hire(self.http, intent)

    def retire(self, target, intent):
        if "agents_admin" not in self.summary.office_grants:
            raise UiError("Agent retirement unavailable.")
        _mesh_membership.retire(self.http, self.instance_id, target, intent)

    def broadcast(self, targets, intent):
        action, grant = confirmed_action(intent)
        if action != "broadcast" or grant not in self.summary.office_grants:
            raise UiError("Broadcast unavailable.")
        office = discover_office(self.http)
        if grant not in office.summary.office_grants:
            raise UiError("Broadcast no longer granted.")
        live = discover_targets(self.http, self.instance_id, office)
        if not live or {t.id for t in live} != {t.id for t in targets}:
            raise UiError("Office roster changed. Confirm the broadcast again.")
        body = {"kind": "Message", "payload": {"text": intent.text}}
        limit = office.limits.envelope_bytes
        if not limit or len(json.dumps(body).encode()) > limit:
            raise UiError("Broadcast exceeds the office envelope limit.")
        return self._post_write("/agents/all/envelopes", body)

    def write(self, target, intent):
        """Revalidate the frozen destination and grant. Return a private delivery reference."""
        action, grant = confirmed_action(intent)
        if intent.target_id != target.id or grant not in self.summary.office_grants:
            raise UiError("Office action unavailable.")
        office = discover_office(self.http)
        if grant not in office.summary.office_grants:
            raise UiError("Office action no longer granted.")
        matches = discover_targets(self.http, self.instance_id, office, only=target.label)
        if len(matches) != 1 or matches[0].id != target.id or matches[0].cli != target.cli:
            raise UiError("Office target changed. Open the menu again.")
        if action == "add_ticket":
            path = f"/agents/{target.label}/board"
            title = intent.title.strip()
            body = {"id": secrets.token_hex(16), "title": title, "priority": intent.priority,
                    "description": (intent.description or "").strip() or title}
        else:
            path = "/agents/host/envelopes"
            kind = {"pause": "PauseAgent", "resume": "ResumeAgent"}[action]
            body = {"kind": kind, "payload": {"agent": target.label}}
        return self._post_write(path, body, ticket_agent=target.label if action == "add_ticket" else None)

    def _post_write(self, path, body, *, ticket_agent=None):
        try:
            reply = self.http.json("POST", path, body, expected_status=202)
            sid = reply.get("stream_id")
            if (isinstance(sid, str) and _ID.fullmatch(sid)
                    and (ticket_agent is None or (
                        reply.get("status") == "queued" and reply.get("id") == body["id"]
                        and reply.get("agent") == ticket_agent and reply.get("title") == body["title"]))):
                return sid
        except HTTPError as exc:
            if 400 <= exc.status < 500:
                raise UiError("The office rejected this request.") from None
        except UiError:
            pass
        raise UiError("Office request outcome unknown. Check the office before trying again.")

    def forget(self, target, session):
        if "contexts" not in target.grants or not target.caps.supports_new_session:
            raise UiError("Office context access unavailable.")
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
        path = next((p for p in target.caps.paths if p.path_id == path_id), None)
        if (opts or not path or "submit" not in target.grants
                or (session and "contexts" not in target.grants)):
            return Rejected("invalid_request", "Unsupported turn options.")
        base = "/agents/" + target.label
        try:
            # Recheck the frozen destination before the POST. A roster refresh
            # can revoke access, but must never redirect an in-flight turn.
            office = discover_office(self.http)
            matches = discover_targets(self.http, self.instance_id, office, only=target.label)
            if (len(matches) != 1 or matches[0].id != target.id
                    or matches[0].grants != target.grants or matches[0].caps != target.caps):
                return Rejected("target_unavailable", "Target permissions or capabilities changed.")

            # On newer offices both run feeds and tmux mailboxes use "envelope".
            if path_id == "ag_ui":
                path_id = "agui"
            elif path_id == "envelope" and target.port_type == "tmux":
                path_id = "tmux"
            if path_id != "agui":
                mailbox = self._tail(_MAILBOX, cancel_signal)
                observe = path.supports_activity and "activity_stream" in target.grants
                activity = self._tail(base + "/activity", cancel_signal) if path_id == "tmux" and observe else None
        except UiError:
            return Rejected("target_unavailable", "Cannot verify the selected target.")
        if cancel_signal.stopped.is_set():
            return Rejected("cancelled", "Stopped before submission.")
        try:
            if path_id == "agui":
                run = secrets.token_hex(16)
                body = {"threadId": session or secrets.token_hex(16), "runId": run, "protocolVersion": "1.0",
                        "messages": [{"id": secrets.token_hex(16), "role": "user", "content": text}]}
                reader = self.http.request("POST", base + "/ag-ui", body, stream=True, pending=cancel_signal)
                sid = reader.response.getheader("X-H-Mesh-Stream-Id", "")
                if not _ID.fullmatch(sid):
                    reader.close()
                    return Uncertain()
                return Accepted(OfficeTurn(target.label, path_id, sid, reader, run, body["threadId"]))
            payload = {"text": text}
            if session and path_id == "envelope":
                payload["context"] = context_name(session)
            reply = self.http.json("POST", base + "/envelopes", {"kind": "Message", "payload": payload})
            sid = reply.get("stream_id")
            if isinstance(sid, str) and _ID.fullmatch(sid):
                return Accepted(OfficeTurn(target.label, path_id, sid, mailbox=mailbox, activity=activity,
                                           observe_activity=observe))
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
                if turn.path == "tmux" and turn.observe_activity:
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
