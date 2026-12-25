"""Stdlib HTTP/SSE for the office contract. Only fixed routes can carry the bearer."""
from __future__ import annotations

from contextlib import contextmanager, suppress
import http.client
import json
import math
import socket
import ssl
import threading
from urllib.parse import urlsplit

from . import contract
from .models import DeadLetter, Delivery, OfficeError, Provider, Status, Ticket, Turn, Usage
from .contract import invalid


def _http_error(status):
    code, message = {
        400: ("invalid", "Office refused this request."),
        401: ("unauthorized", "Office authentication failed."),
        403: ("forbidden", "Office access denied."),
        404: ("not_found", "Office resource unavailable."),
        409: ("conflict", "Send key conflict or unresolved admission. Check the office before sending again."),
        410: ("gone", "Office events have expired."),
        413: ("too_large", "Office size limit exceeded."),
        422: ("invalid", "Office rejected the envelope."),
    }.get(status, ("unavailable", "Office is unavailable."))
    return OfficeError(code, message, status)


def _number(value):
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return value
    return None


def _rows(data, name):
    rows = data.get(name)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise invalid()
    return rows


def _admission(data, name):
    sid = data.get("stream_id")
    if data.get("agent") != name or not isinstance(sid, str) or not contract.ID.fullmatch(sid):
        raise invalid()
    return sid


class Adapter:
    mailbox_page_bytes = 24 * 1024 * 1024

    def __init__(self, url, token, ca_file=None, *, participant="api", expected_office=None):
        try:
            target = urlsplit(url)
            self.host, self.port = target.hostname, target.port
            self.tls = target.scheme == "https"
            if not self.tls and self.host == "localhost":
                self.host = "127.0.0.1"  # Never resolve a plaintext alias via DNS.
            if (not self.host or target.username is not None or target.query or target.fragment
                    or target.path not in ("", "/") or target.port == 0
                    or any(ch.isspace() for ch in url)
                    or not self.tls and (target.scheme != "http" or self.host not in ("127.0.0.1", "::1"))
                    or not token or not token.isascii() or not token.isprintable() or " " in token
                    or not isinstance(participant, str) or not contract.NAME.fullmatch(participant)
                    or participant.isdigit() or participant in contract.INFRA - {"api"} or (ca_file and not self.tls)
                    or expected_office is not None and (not isinstance(expected_office, str) or not expected_office)):
                raise ValueError
            self.context = ssl.create_default_context(cafile=ca_file) if self.tls else None
        except (ValueError, TypeError, AttributeError, OSError):
            raise OfficeError("configuration", "Invalid office connection configuration.") from None
        # Explicit participants must be enrolled API mailboxes in this office.
        self.participant = participant
        self.expected_office = expected_office
        self.mailbox = f"/agents/{participant}/messages"
        self._token = token
        self._lock = threading.Lock()
        self._sockets = {}
        self._closed = False

    def abort(self, path=None):
        with self._lock:
            if path is None:
                self._closed = True
            for sock, route in self._sockets.items():
                if path is None or path == route:
                    with suppress(OSError):
                        sock.shutdown(socket.SHUT_RDWR)

    @contextmanager
    def _open(self, path, *, raw=None, key=None, stream=False, method=None):
        timeout = 16 if stream or (raw is not None and len(raw) > 262144) else 4
        if self.tls:
            conn = http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=self.context)
        else:
            conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        headers = {"Authorization": "Bearer " + self._token,
                   "Accept": "text/event-stream" if stream else "application/json"}
        if stream and key is not None:
            contract.cursor(key)
            headers["Last-Event-ID"] = key
        method = method or ("GET" if raw is None else "POST")
        if method != "GET":
            if not key:
                raise invalid()
            headers.update({"Idempotency-Key": key, "Content-Type": "application/json"})
        sock = None
        try:
            conn.connect()
            sock = conn.sock
            with self._lock:
                if self._closed:
                    raise OfficeError("closed", "Office connection closed.")
                self._sockets[sock] = path
            conn.request(method, path, raw, headers)
            with conn.getresponse() as response:
                if response.status != (200 if method == "GET" else 202):
                    raise _http_error(response.status)
                yield response
        except ssl.SSLError:
            raise OfficeError("tls", "Office TLS verification failed.") from None
        except (OSError, http.client.HTTPException):
            raise OfficeError("transport", "Office connection interrupted.") from None
        except (ValueError, RecursionError):
            raise invalid() from None
        finally:
            with self._lock:
                self._sockets.pop(sock, None)
            conn.close()

    def _json(self, path, **options):
        with self._open(path, **options) as response:
            mailbox = path.partition("?")[0] == self.mailbox
            max_read = self.mailbox_page_bytes if mailbox else 8 * 1024 * 1024
            if response.length is not None and response.length > max_read:
                raise OfficeError("page_size", "Office response exceeds the page limit.")
            raw = response.read(max_read + 1)
            if len(raw) > max_read:
                raise OfficeError("page_size", "Office response exceeds the page limit.")
            if response.length:
                raise invalid()
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise invalid()
            return data

    def discover(self, *, startup=False):
        if startup and self._json("/health").get("status") != "ok":
            raise _http_error(503)
        identity = self._json("/whoami")
        caps = self._json("/capabilities")
        if identity.get("office") != caps.get("office"):
            raise invalid()
        if self.expected_office is not None and identity.get("office") != self.expected_office:
            raise OfficeError("scope_mismatch", "Office identity does not match H_UI_SCOPE.")
        caller = caps.get("caller")
        if not isinstance(caller, dict):
            raise invalid()
        role = caller.get("role")
        if (role not in ("operator", "device") or identity.get("kind", "operator") != role
                or caller.get("participant") is not None or role == "device" and self.participant != "api"
                or identity.get("participant") is not None or identity.get("kinds") != caller.get("kinds")):
            raise _http_error(403)
        data = self._json("/agents")
        info = contract.parse(data, kind="roster", caps=caps)
        if self.participant != "api" and not any(
                a.get("agent") == self.participant and a.get("port_type") == "api"
                for a in data["agent_details"]):
            raise _http_error(403)
        return info

    def agent(self, name):
        data = self._json(f"/agents/{name}")
        contract.watermark(data)
        if data.get("agent") != name:
            raise invalid()
        return data

    @staticmethod
    def encode(body, limit):
        # The server size check uses Python's default ASCII-escaped serialization.
        raw = json.dumps(body).encode()
        if len(raw) > limit:
            raise _http_error(413)
        return raw

    def envelope(self, body, limit):
        if self.participant != "api":
            body = {**body, "as": self.participant}
        return self.encode(body, limit)

    def submit(self, agent, raw, key):
        data = self._json(f"/agents/{agent}/envelopes", raw=raw, key=key)
        if not all(isinstance(data.get(k), str) and contract.ID.fullmatch(data[k])
                   for k in ("stream_id", "correlation_id")):
            raise invalid()
        return data["stream_id"], data["correlation_id"]

    def delivery(self, sid):
        data = self._json("/deliveries/" + sid)
        states = ("queued", "delivering", "delivered", "failed", "unresolved", "partial", "unknown")
        if data.get("stream_id") != sid or data.get("state") not in states:
            raise invalid()
        if not isinstance(data.get("locations"), list):
            raise invalid()
        locations = tuple((x["agent"], x["stage"]) for x in data.get("locations", [])
                          if isinstance(x, dict) and all(isinstance(x.get(k), str) for k in ("agent", "stage")))
        confirmation = data.get("confirmation")
        if confirmation not in (None, "pending", "unverified"):
            raise invalid()
        reason = data.get("reason")
        if reason not in (None, "drain_timeout", "invalid_state", "host_error"):
            reason = None
        return Delivery(sid, data["state"], confirmation, locations, reason)

    def providers(self):
        rows = _rows(self._json("/providers"), "providers")
        return tuple(Provider(row["name"], contract.safe_label(row.get("model")),
                              contract.safe_label(row.get("small_model")))
                     for row in rows if isinstance(row.get("name"), str)
                     and contract.NAME.fullmatch(row["name"]) and not row["name"].isdigit())

    def board(self, agent=None):
        data = self._json("/board" if agent is None else f"/agents/{agent}/board")
        boards = _rows(data, "agents") if agent is None else [data]
        tickets = []
        for board in boards:
            name = board.get("agent")
            if not isinstance(name, str) or not contract.NAME.fullmatch(name) or agent and name != agent:
                raise invalid()
            for state in ("todo", "doing", "hold", "done"):
                for item in _rows(board, state):
                    tid, title = item.get("id"), item.get("title")
                    if not isinstance(tid, str) or not contract.ID.fullmatch(tid) or not isinstance(title, str):
                        continue
                    description = item.get("description")
                    priority = item.get("priority")
                    status = "cancelled" if state == "done" and item.get("status") == "cancelled" else state
                    tickets.append(Ticket(name, tid, state, title, description if isinstance(description, str) else "",
                                          priority if isinstance(priority, str) else None, status))
        return tuple(tickets)

    def dead(self, agent, limit):
        data = self._json(f"/agents/{agent}/dead?limit={limit}")
        if data.get("agent") != agent:
            raise invalid()
        letters = []
        for row in _rows(data, "dead")[:limit]:
            if (type(row.get("position")) is not int or type(row.get("size_bytes")) is not int
                    or type(row.get("valid")) is not bool):
                raise invalid()
            sid = row.get("stream_id")
            letters.append(DeadLetter(row["position"], row["valid"],
                                      sid if isinstance(sid, str) and contract.ID.fullmatch(sid) else None,
                                      *(contract.safe_label(row.get(k)) for k in ("kind", "source", "destination")),
                                      row["size_bytes"]))
        return tuple(letters)

    def history(self, agent, context, limit):
        data = self._json(f"/agents/{agent}/contexts/{context}")
        if data.get("agent") != agent or data.get("context") != context:
            raise invalid()
        return tuple(Turn(row["role"], row["content"], row["ts"])
                     for row in _rows(data, "turns")[-limit:]
                     if row.get("role") in ("user", "assistant") and isinstance(row.get("content"), str)
                     and _number(row.get("ts")) is not None)

    def status(self, name):
        data = self.agent(name)
        depths = data.get("depths")
        if not isinstance(depths, dict) or any(type(depths.get(k)) is not int or depths[k] < 0
                                               for k in ("ingress", "egress", "dead")):
            raise invalid()
        return Status(name, depths["ingress"], depths["egress"], depths["dead"],
                      data.get("ingress_stalled") is not None, data.get("delivery_unverified") is not None)

    def hire(self, body, key):
        data = self._json("/agents", raw=self.encode(body, 65536), key=key)
        if data.get("cli") != body["cli"] or data.get("port_type") != body["port_type"]:
            raise invalid()
        return _admission(data, body["name"])

    def retire(self, agent, key):
        data = self._json(f"/agents/{agent}", method="DELETE", key=key)
        return _admission(data, agent)

    def add_ticket(self, agent, body, key):
        data = self._json(f"/agents/{agent}/board", raw=self.encode(body, 1048576), key=key)
        if data.get("id") != body["id"] or data.get("status") != "queued":
            raise invalid()
        return _admission(data, agent)

    def switch_port(self, agent, port_type, body, key):
        if (not contract.NAME.fullmatch(agent) or port_type not in ("headless", "tmux")
                or not isinstance(body, dict) or body.get("port_type") != port_type
                or body.keys() - {"port_type", "model", "effort"}):
            raise invalid()
        try:
            data = self._json(f"/agents/{agent}/port", raw=self.encode(body, 65536), key=key)
        except OfficeError as exc:
            if exc.status == 409:
                raise OfficeError("swap_in_progress", "A port switch is already running for this agent.", 409) from None
            raise
        from_port = data.get("from_port_type")
        target = data.get("port_type")
        sid = data.get("stream_id")
        if (data.get("agent") != agent or from_port not in ("headless", "tmux") or from_port == target
                or target != port_type or not isinstance(sid, str) or not contract.ID.fullmatch(sid)):
            raise invalid()
        return sid

    def cancel(self, agent, sid, key):
        data = self._json(f"/agents/{agent}/runs/{sid}/cancel", raw=b"", key=key)
        if (data.get("agent"), data.get("run_id"), data.get("status")) != (agent, sid, "cancel_requested"):
            raise invalid()

    def usage(self):
        data = self._json("/usage")
        def _counters(value):
            if not isinstance(value, dict):
                return {}
            return {k: v for k, v in value.items() if isinstance(k, str) and _number(v) is not None}
        def _row(row, *, allow_nested=False):
            clean = {"agent": row["agent"]}
            for k, v in row.items():
                if k == "agent":
                    continue
                if _number(v) is not None:
                    clean[k] = v
                elif k in ("unpriced", "collected", "usage_is_incomplete") and type(v) is bool:
                    clean[k] = v
                elif allow_nested and k == "usage" and isinstance(v, dict):
                    nested = _counters(v)
                    if nested:
                        clean["usage"] = nested
            return clean
        def rows(field, *, required=True, allow_nested=False):
            raw = data.get(field)
            if raw is None and not required:
                return ()
            if not isinstance(raw, list):
                raise invalid()
            return tuple(_row(row, allow_nested=allow_nested) for row in raw
                         if isinstance(row, dict) and isinstance(row.get("agent"), str))
        return Usage(
            _number(data.get("total_usd")),
            rows("by_agent"),
            rows("headless", allow_nested=True),
            rows("rows", required=False),
        )

    def pages(self, path, after=None):
        field = path.rsplit("/", 1)[1]
        limit = 8 if path == self.mailbox else 100
        remaining = 12800
        while remaining > 0:
            params = f"?limit={limit}"
            if after is not None:
                contract.cursor(after)
                params += "&after=" + after
            try:
                data = self._json(path + params)
            except OfficeError as error:
                # Two valid files can exceed the response cap. Shrink the read
                # at the same cursor before yielding anything from that page.
                if path != self.mailbox or limit == 1 or error.code != "page_size":
                    raise
                limit = 1
                continue
            if path == "/alerts":
                contract.watermark(data)
            if path.startswith("/agents/") and data.get("agent") != path.split("/")[2]:
                raise invalid()
            rows = data.get(field)
            if not isinstance(rows, list) or len(rows) > limit:
                raise invalid()
            if not rows:
                return
            remaining -= len(rows)
            for row in rows:
                if not isinstance(row, dict):
                    raise invalid()
                pos = contract.cursor(row.get("cursor"))
                if after and pos <= contract.cursor(after):
                    raise invalid()
                after = row["cursor"]
                yield row
            if data.get("next_cursor") != after:
                raise invalid()
        raise invalid()

    def stream(self, path, after, *, snapshot=False):
        # A snapshot cursor is an exclusive query parameter. Ordinary SSE
        # reconnects use the last consumed frame ID. Never send both.
        resume = after
        if snapshot and after is not None:
            contract.cursor(after)
            path += "?after=" + after
            resume = None
        with self._open(path, key=resume, stream=True) as response:
            if response.headers.get_content_type() != "text/event-stream":
                raise invalid()
            fields, payload, size = {}, [], 0
            while raw := response.readline(2**21 + 1):
                size += len(raw)
                if size > 2**21:
                    raise invalid()
                line = raw.decode().rstrip("\r\n")
                if line:
                    name, _, value = line.partition(":")
                    if name == "data":
                        payload.append(value.removeprefix(" "))
                    elif name in ("id", "event"):
                        fields[name] = value.strip()
                    continue
                if payload:
                    if fields.get("event") == "error":
                        raise _http_error(401)
                    row = json.loads("\n".join(payload))
                    mark = fields.get("id")
                    pos = contract.cursor(mark)
                    if not isinstance(row, dict) or row.get("cursor") != mark:
                        raise invalid()
                    if not after or pos > contract.cursor(after):
                        yield fields.get("event"), row
                        after = mark
                fields, payload, size = {}, [], 0
