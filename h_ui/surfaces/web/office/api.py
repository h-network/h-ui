"""Private loopback transport. Only the gateway constructs paths and headers."""
from contextlib import contextmanager
import http.client
import json
import re
import socket
import threading
from urllib.parse import urlsplit

from ..policy import Problem

ID = re.compile(r"[a-f0-9]{32}")
TOKEN_ID = re.compile(r"[a-f0-9]{16}")
INFRA = {"api", "host", "relay", "all", "switch", "watchdog", "office", "pod", "tenant", "agent"}
LIVE = ("headless", "openshell")
CLIS = ("claude", "codex", "agy", "grok")


def name(value):
    return (isinstance(value, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", value)
            and not value.isdigit() and value not in INFRA)


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def cursor(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9]{1,20}-[0-9]{1,20}", value):
        return None
    parts = tuple(map(int, value.split("-")))
    maximum = 2**64 - 1
    if max(parts) <= maximum and parts != (maximum, maximum):
        return parts


def check(ok):
    if not ok:
        raise Problem(503, "invalid_response", "Office response unavailable.")


def permit(ok):
    if not ok:
        raise Problem(403, "forbidden", "Office action unavailable.")


def text(value, limit=16384):
    if not isinstance(value, str):
        return ""
    return re.sub(r"coop\.[0-9a-f]{16}\.[A-Za-z0-9_-]{43}", "[redacted]", value)[:limit]


class API:
    def __init__(self, config):
        endpoint = urlsplit(config.backend)
        self.host, self.port, self.token = endpoint.hostname, endpoint.port, config.token
        self.lock = threading.Lock()
        self.pending = {}
        self.closed = False

    def close(self):
        with self.lock:
            self.closed = True
            for conn, sock in self.pending.items():
                try:
                    if sock or conn.sock:
                        (sock or conn.sock).shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    @contextmanager
    def open(self, path, *, method="GET", body=None, key=None, status=200, stream=False):
        headers = {"Authorization": "Bearer " + self.token,
                   "Accept": "text/event-stream" if stream else "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        if body is not None:
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10 if stream else 5)
        with self.lock:
            check(not self.closed)
            self.pending[conn] = None
        try:
            conn.request(method, path, body, headers)
            # HTTP/1.0 detaches conn.sock on getresponse. Keep the socket
            # reference for bounded shutdown of quiet streams.
            with self.lock:
                check(not self.closed)
                self.pending[conn] = conn.sock
            with conn.getresponse() as response:
                if response.status != status:
                    code = response.status
                    if code in (401, 403):
                        raise Problem(502, "backend_access", "Office access denied.")
                    if code in (400, 404, 409, 410, 413, 422):
                        raise Problem(code, "office_conflict" if code == 409 else "refused", "Office refused request.")
                    raise Problem(503, "unavailable", "Office unavailable.")
                yield response
        except (ValueError, RecursionError, OSError, http.client.HTTPException):
            raise Problem(503, "unavailable", "Office response interrupted.") from None
        finally:
            conn.close()
            with self.lock:
                self.pending.pop(conn, None)

    def json(self, path, **options):
        with self.open(path, **options) as response:
            raw = response.read(8 * 1024**2 + 1)
            check(len(raw) <= 8 * 1024**2 and not response.length)
            data = json.loads(raw)
            check(isinstance(data, dict))
            return data

    def page(self, path, after=None, limit=100):
        query = "?limit=" + str(limit)
        if after is not None:
            check(cursor(after))
            query += "&after=" + after
        data = self.json(path + query)
        if path == "/agents/api/messages":
            check(data.get("agent") == "api")
        rows = data.get(path.rsplit("/", 1)[-1])
        check(isinstance(rows, list) and len(rows) <= limit)
        pos = cursor(after) or (0, 0)
        for row in rows:
            mark = cursor(row.get("cursor")) if isinstance(row, dict) else None
            check(mark and mark > pos)
            pos = mark
        check(not rows or data.get("next_cursor") == rows[-1]["cursor"])
        return rows

    def drain(self, path, after=None):
        for _ in range(128):
            rows = self.page(path, after)
            if not rows:
                return
            yield from rows
            after = rows[-1]["cursor"]
        check(False)

    def stream(self, path, after=None):
        if after is not None:
            check(cursor(after))
            path += "?after=" + after
        with self.open(path, stream=True) as response:
            check(response.headers.get_content_type() == "text/event-stream")
            fields, payload, size = {}, [], 0
            while raw := response.readline(2**21 + 1):
                size += len(raw)
                check(size <= 2**21)
                line = raw.decode().rstrip("\r\n")
                if line:
                    k, _, v = line.partition(":")
                    if k == "data":
                        payload.append(v.removeprefix(" "))
                    elif k in ("id", "event"):
                        fields[k] = v.strip()
                    continue
                if fields.get("event") == "error":
                    raise Problem(502, "backend_access", "Office stream closed.")
                if not payload:
                    yield None, {}  # idle heartbeat
                else:
                    item = json.loads("\n".join(payload))
                    mark = fields.get("id")
                    check(cursor(mark) and isinstance(item, dict) and mark == item.get("cursor"))
                    if not after or cursor(mark) > cursor(after):
                        yield fields.get("event"), item
                        after = mark
                fields, payload, size = {}, [], 0
