"""One connection per operation. Redirects, credentials in URLs and retries are disabled."""

import hashlib
import http.client
import json
import socket
import ssl
from urllib.parse import urlsplit

from ..config import BackendConfig, _backend_url
from ..core.models import UiError


class HTTPError(UiError):
    def __init__(self, status):
        super().__init__(f"Backend returned HTTP {status}.")
        self.status = status


class BeforeSend(UiError):
    """Local Stop won the race before any request bytes were sent."""


class Response:
    def __init__(self, connection, sock, response):
        self.connection = connection
        self.sock = sock
        self.response = response

    def abort(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self):
        self.response.close()
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Transport:
    def __init__(self, config: BackendConfig):
        self.base = urlsplit(_backend_url(config.url))
        self._token = config.token
        self.tls = None
        if self.base.scheme == "https":
            self.tls = ssl.create_default_context(cafile=config.ca_file)

    def request(self, method, path, body=None, *, stream=False, pending=None):
        host, port = self.base.hostname, self.base.port
        timeout = 30 if stream else 10
        if self.tls:
            conn = http.client.HTTPSConnection(host, port, context=self.tls, timeout=timeout)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
        headers = {"Authorization": "Bearer " + self._token, "Connection": "close"}
        if stream:
            headers["Accept"] = "text/event-stream"
        payload = None
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode()
            headers["Content-Type"] = "application/json"
        try:
            conn.connect()
            sock = conn.sock  # getresponse may detach a Connection: close socket
            if pending:
                def interrupt():
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                pending.bind(interrupt)
                if pending.stopped.is_set():
                    raise BeforeSend("Submission stopped.")
            conn.request(method, self.base.path + path, payload, headers)
            response = conn.getresponse()
            if response.status not in (200, 202):
                response.close()
                raise HTTPError(response.status)
            if stream and response.getheader("Content-Type", "").split(";")[0] != "text/event-stream":
                response.close()
                raise UiError("Invalid response stream.")
            return Response(conn, sock, response)
        except (OSError, http.client.HTTPException, ValueError):
            conn.close()
            raise UiError("Backend connection interrupted.") from None
        except UiError:
            conn.close()
            raise
        finally:
            if pending:
                pending.bind(None)

    def json(self, method, path, body=None, *, expected_status=None):
        with self.request(method, path, body) as opened:
            if expected_status is not None and opened.response.status != expected_status:
                raise UiError("Unexpected backend status.")
            try:
                value = json.loads(opened.response.read())
            except (OSError, http.client.HTTPException, ValueError, RecursionError):
                raise UiError("Invalid backend response.") from None
        if not isinstance(value, dict):
            raise UiError("Invalid backend response.")
        return value


def reference(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:24]


def sse(lines, *, notify_idle=False):
    """Decode only complete UTF-8 SSE records. Heartbeats never advance a cursor."""
    fields = {}
    data = []
    try:
        for raw in lines:
            line = raw.decode("utf-8").rstrip("\r\n")
            if line:
                key, _, value = line.partition(":")
                if notify_idle and line.startswith(":") and not data:
                    yield None, "heartbeat", {}
                elif key == "data":
                    data.append(value.removeprefix(" "))
                elif key in ("id", "event"):
                    fields[key] = value.strip()
                continue
            if data:
                value = json.loads("\n".join(data))
                if not isinstance(value, dict):
                    raise ValueError
                yield fields.get("id"), fields.get("event"), value
            fields.clear()
            data.clear()
    except (ValueError, RecursionError, OSError, http.client.HTTPException):
        raise UiError("Backend stream interrupted.") from None
