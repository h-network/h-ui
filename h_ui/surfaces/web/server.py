"""Small fixed-route server for trusted loopback hosts only."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.resources import files
import json
import os
import re
import select
import secrets
import socket
import stat
import time
import socketserver
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, unquote_to_bytes, quote

from h_ui import core
from h_ui.core import ControllerError
from .events import encode
from .gateway import connect, safe_attachment_filename, translate
from .policy import Problem, Session, require

SECURITY = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                                "img-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
    "Cross-Origin-Resource-Policy": "same-origin",
}
COOKIE = "h_ui_web={}; Path=/api; HttpOnly; SameSite=Strict"
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/app.css": ("app.css", "text/css")}


def assets():
    root = files(__package__).joinpath("static")
    return {path: (root.joinpath(name).read_bytes(), mime + "; charset=utf-8")
            for path, (name, mime) in ASSETS.items()}


def _object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def _invalid(_):
    raise Problem()


class _HeaderReader:
    def __init__(self, raw):
        self.raw = raw
        self.remaining = 16384

    def readline(self, limit):
        line = self.raw.readline(min(limit, self.remaining + 1))
        self.remaining -= len(line)
        if self.remaining < 0:
            raise Problem(431, "headers", "Headers too large.")
        require(line.endswith(b"\r\n") and not line.startswith((b" ", b"\t")))
        return line


class Handler(BaseHTTPRequestHandler):
    # Exactly one request per socket, including SSE. No default error pages,
    # stderr request logs, forwarded identity, redirects, CORS or URL routing.
    def log_message(self, *_):
        pass

    def send_error(self, code, *args, **kwargs):
        raise Problem(405 if code == 501 else code, "invalid_http", "Invalid HTTP request.")

    def handle(self):
        self.request.settimeout(5)
        self.request_version = "HTTP/1.1"
        self.requestline = ""
        self.command = None
        self.sent = False
        try:
            self.raw_requestline = self.rfile.readline(2112)
            if not self.raw_requestline:
                return
            require(re.fullmatch(rb"[A-Z]{1,16} /[!-~]{0,2047} HTTP/1\.[01]\r\n", self.raw_requestline))
            raw = self.rfile
            self.rfile = _HeaderReader(raw)
            try:
                require(self.parse_request())
            finally:
                self.rfile = raw
            require(not self.raw_requestline.split(b" ")[1].startswith(b"//"))
            self._route()
        except Problem as exc:
            self._error(exc)
        except ControllerError as exc:
            self._error(translate(exc))
        except (ValueError, RecursionError, UnicodeError):
            self._error(Problem())
        except OSError:
            pass
        except Exception:
            self._error(Problem(500, "internal", "Gateway error."))

    def _error(self, problem):
        if not self.sent:
            self._json(problem.status, problem.body)

    def _headers(self, status, content_type, size=None, cookie=None, extra=()):
        self.sent = True
        self.send_response_only(status)
        for k, v in self.server.security.items():
            self.send_header(k, v)
        if content_type:
            self.send_header("Content-Type", content_type)
        if size is not None and status != 204:
            self.send_header("Content-Length", str(size))
        if cookie:
            self.send_header("Set-Cookie", cookie)
        for key, value in extra:
            self.send_header(key, value)
        if status == 429:
            self.send_header("Retry-After", "60")
        self.send_header("Connection", "close")
        self.end_headers()

    def _json(self, status, data, cookie=None):
        raw = encode(data) if status != 204 else b""
        self._headers(status, "application/json" if raw else None, len(raw), cookie)
        self.wfile.write(raw)

    def _one(self, header):
        values = self.headers.get_all(header, [])
        require(len(values) <= 1)
        return values[0] if values else None

    def _origin(self, protected):
        host = self._one("Host")
        origin, site = self._one("Origin"), self._one("Sec-Fetch-Site")
        if (not self.server.allowed_peer(self.client_address[0]) or host != self.server.authority
                or any(k.lower() in ("forwarded", "x-real-ip") or k.lower().startswith("x-forwarded-")
                       for k in self.headers)
                or origin is not None and origin != self.server.origin
                or protected and (site not in (None, "same-origin")
                                  or not origin and (self.command != "GET" or not self.server.same_origin_read(site, self)))):
            raise Problem(403, "origin", "Request denied.")

    def _body(self, send):
        require(not self.headers.defects and "Transfer-Encoding" not in self.headers
                and "Content-Encoding" not in self.headers and "Expect" not in self.headers)
        length = self._one("Content-Length")
        if self.command != "POST":
            require(length in (None, "0"))
            return {}
        require(length and re.fullmatch(r"[1-9][0-9]{0,9}", length))
        if int(length) > (160 * 1024 if send else 4096):
            raise Problem(413, "too_large", "Request too large.")
        mime = self._one("Content-Type") or ""
        if not re.fullmatch(r"application/json(?:\s*;\s*charset=utf-8)?", mime, re.I):
            raise Problem(415, "media_type", "Send UTF-8 JSON.")
        raw = self.rfile.read(int(length))
        require(len(raw) == int(length))
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_constant=_invalid, parse_float=_invalid)
        require(isinstance(data, dict))
        encode(data)  # Reject unpaired UTF-16 escapes.
        return data

    def _cookie(self):
        values = [piece.strip()[len("h_ui_web="):] for piece in (self._one("Cookie") or "").split(";")
                  if piece.strip().startswith("h_ui_web=")]
        return values[0] if len(values) == 1 else None

    def _route(self):
        path, sep, raw = self.path.partition("?")
        require(re.fullmatch(r"/[a-zA-Z0-9/._-]*", path) and "//" not in path and ".." not in path)
        self._origin(path not in ASSETS or self.command != "GET")
        conn = self.server.connection
        action = path.removeprefix(conn.base) if path.startswith(conn.base) else None
        upload_path = conn.base.rstrip("/") + "/attachments" if hasattr(conn, "upload") else None
        attachment_match = re.fullmatch(re.escape(upload_path) + r"/([0-9a-f]{32})", path) if upload_path else None
        if path in ASSETS or path == "/api/connections" or action in conn.reads:
            methods = ("GET",)
        elif path == "/api/session":
            methods = ("POST", "GET", "DELETE")
        elif path == upload_path:
            methods = ("POST",)
        elif attachment_match:
            methods = ("GET", "DELETE")
        elif action in conn.writes:
            methods = ("POST",)
        else:
            raise Problem(404, "not_found", "Not found.")
        if self.command not in methods:
            raise Problem(405, "method", "Method unavailable.")
        require(not sep or (raw and action in conn.queries and "#" not in raw
                            and not re.search(r"%(?![a-fA-F0-9]{2})", raw)))
        query = _object(parse_qsl(raw, keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=conn.max_fields))
        is_upload = bool(upload_path and path == upload_path)
        data = {} if is_upload else self._body(action == "send")
        if (is_upload or attachment_match) and sep:
            raise Problem()
        if path in ASSETS:
            payload, mime = self.server.assets[path]
            self._headers(200, mime, len(payload))
            self.wfile.write(payload)
            return
        session = self.server.session
        if path == "/api/session" and self.command == "POST":
            require(data.keys() == {"launch_token"})
            sid, csrf = session.login(data["launch_token"])
            if hasattr(conn, "bind_session"):
                conn.bind_session(sid)
            return self._json(200, {"csrf": csrf}, self.server.cookie.format(sid))
        sid = self._cookie()
        csrf = session.authorize(sid, self._one("X-H-UI-CSRF"), write=self.command != "GET" or bool(attachment_match),
                                 urgent=action == "stop" or self.command == "DELETE", stream=action == "events")
        if path == "/api/session":
            if self.command == "DELETE":
                if hasattr(conn, "clear_session"):
                    conn.clear_session(sid)
                self.server.revoke()
                return self._json(204, None, self.server.cookie.format("") + "; Max-Age=0")
            return self._json(200, {"csrf": csrf})
        if path == "/api/connections":
            return self._json(200, {"connections": [conn.public]})
        if is_upload:
            return self._upload(conn, sid)
        if attachment_match:
            if self.command == "DELETE":
                result = conn.discard(sid, attachment_match[1])
                return self._json(200, result)
            return self._download(conn, sid, attachment_match[1])
        if action == "events":
            return self._events(sid, query)
        # Reserve capacity for cancellation even when slow history reads are pending.
        urgent = action == "stop"
        if not urgent and not self.server.actions.acquire(False):
            raise Problem(503, "busy", "Gateway busy.")
        try:
            if self.command == "GET":
                if hasattr(conn, "bind_session"):
                    result = conn.read(action, query, sid=sid)
                else:
                    result = conn.read(action, query)
                return self._json(200, result)
            if hasattr(conn, "write_with_session"):
                result = conn.write_with_session(action, data, sid)
            else:
                result = conn.write(action, data)
            return self._json(*result)
        finally:
            if not urgent:
                self.server.actions.release()

    def _upload(self, conn, sid):
        require(not self.headers.defects and "Transfer-Encoding" not in self.headers
                and "Content-Encoding" not in self.headers and "Expect" not in self.headers)
        length = self._one("Content-Length")
        if not length or not re.fullmatch(r"[1-9][0-9]{0,9}", length):
            raise Problem(411, "length_required", "A valid Content-Length is required.")
        size = int(length)
        if hasattr(conn, "upload_limits"):
            limits = conn.upload_limits(sid)
        else:
            snap = conn.controller.dispatch(core.GetSnapshot(conn.controller.chat))
            limits = snap.attachment_limits
        max_bytes = min(limits.max_bytes, 10 * 1024 * 1024) if limits else 0
        if not max_bytes:
            raise Problem(409, "disabled", "Attachments are unavailable.")
        if size > max_bytes:
            raise Problem(413, "too_large", "File exceeds the attachment size limit.")
        raw_name = self._one("X-H-UI-Filename")
        require(raw_name is not None and 1 <= len(raw_name) <= 900 and raw_name.isascii()
                and not re.search(r"%(?![0-9a-fA-F]{2})", raw_name))
        try:
            filename = unquote_to_bytes(raw_name).decode("utf-8", "strict")
        except (UnicodeError, ValueError):
            raise Problem() from None
        require(core.valid_attachment_filename(filename))
        mime_type = self._one("Content-Type") or "application/octet-stream"
        require(len(mime_type) <= 128)
        try:
            mime_type = core.normalize_attachment_mime(mime_type)
        except ControllerError:
            raise Problem(415, "media_type", "Invalid attachment media type.") from None
        if not self.server.uploads.acquire(False):
            raise Problem(429, "upload_busy", "Too many uploads are active.")
        path = None
        fd = None
        started = time.monotonic()
        began = False

        def remove_spool():
            nonlocal path
            if path is not None:
                try:
                    os.unlink(path)
                except OSError:
                    pass
                path = None

        try:
            conn.begin_upload(sid)
            began = True
            os.makedirs(self.server.upload_dir, mode=0o700, exist_ok=True)
            os.chmod(self.server.upload_dir, 0o700)
            path = os.path.join(self.server.upload_dir, secrets.token_hex(16))
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
            remaining = size
            while remaining:
                elapsed = time.monotonic() - started
                if elapsed >= self.server.upload_deadline_s:
                    raise Problem(408, "upload_timeout", "Upload timed out.")
                self.request.settimeout(min(self.server.upload_inactivity_s,
                                            self.server.upload_deadline_s - elapsed))
                chunk = self.rfile.read(min(64 * 1024, remaining))
                if not chunk:
                    raise Problem(400, "upload_length", "Upload ended before Content-Length.")
                view = memoryview(chunk)
                while view:
                    written = os.write(fd, view)
                    view = view[written:]
                remaining -= len(chunk)
            os.close(fd)
            fd = None
            try:
                with open(path, "rb", buffering=0) as source:
                    result = conn.upload(sid, filename, source, size, mime_type)
            finally:
                # Remove the request spool before any success or error response
                # can become visible to the client.
                remove_spool()
            result["expires_at"] = (datetime.now(timezone.utc) + timedelta(seconds=limits.ttl_seconds)).isoformat().replace("+00:00", "Z")
            return self._json(201, result)
        except socket.timeout:
            raise Problem(408, "upload_timeout", "Upload timed out.") from None
        finally:
            if fd is not None:
                os.close(fd)
            remove_spool()
            if began:
                conn.end_upload()
            self.server.uploads.release()
            self.request.settimeout(5)

    def _download(self, conn, sid, attachment_id):
        with conn.download(sid, attachment_id) as (meta, chunks):
            filename = safe_attachment_filename(meta.filename or "attachment.bin")
            fallback = filename.encode("ascii", "ignore").decode("ascii") or "attachment.bin"
            disposition = "attachment; filename=\"" + fallback.replace("\\", "_").replace('"', "_") + "\"; filename*=UTF-8''" + quote(filename, safe="")
            self._headers(200, meta.mime_type or "application/octet-stream", meta.size_bytes,
                          extra=(("Content-Disposition", disposition),))
            count = 0
            for chunk in chunks:
                count += len(chunk)
                if count > 10 * 1024 * 1024:
                    raise Problem(413, "too_large", "Attachment exceeds the download limit.")
                self.wfile.write(chunk)

    def _events(self, sid, query):
        require(query.keys() <= {"after"})
        feed = self.server.connection.feed
        last = self._one("Last-Event-ID")
        position = feed.position(last if last is not None else query.get("after", ""))
        if not self.server.streams.acquire(False):
            raise Problem(503, "stream_limit", "Too many streams.")
        try:
            self._headers(200, "text/event-stream; charset=utf-8")
            valid = lambda: self.server.session.valid(sid)
            heartbeat = time.monotonic() + 15
            while valid():
                frame = feed.next_frame(position, valid, timeout=.5)
                if frame is None or not valid():
                    break
                if frame.startswith(b":"):
                    # No more requests are permitted on a stream socket.
                    if select.select([self.request], [], [], 0)[0]:
                        break
                    if time.monotonic() < heartbeat:
                        continue
                self.wfile.write(frame)
                heartbeat = time.monotonic() + 15
                if frame.startswith(b"event: reset"):
                    break
                if frame.startswith(b"id:"):
                    position += 1
        finally:
            self.server.streams.release()


class Server(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    allow_reuse_port = False
    request_queue_size = 16

    scheme = "http"
    cookie = COOKIE
    security = SECURITY

    def allowed_peer(self, address):
        return address == self.server_address[0]

    def same_origin_read(self, site, handler):
        return site == "same-origin"

    def __init__(self, config, *, launch_window_s=Session.DEFAULT_LAUNCH_WINDOW_S):
        self.session = Session(config.launch, launch_window_s=launch_window_s)
        self.assets = assets()
        self.handlers = threading.BoundedSemaphore(16)
        self.streams = threading.BoundedSemaphore(4)
        self.actions = threading.BoundedSemaphore(10)
        self.uploads = threading.BoundedSemaphore(4)
        self.upload_inactivity_s = 30
        self.upload_deadline_s = 120
        host, port = config.bind
        self.workers = set()
        self.worker_lock = threading.Lock()
        self.upload_dir = os.path.join(str(config.directory), "uploads")
        self.address_family = socket.AF_INET6 if host == "::1" else socket.AF_INET
        self.authority = ("[::1]" if host == "::1" else host) + (f":{port}" if port != (443 if self.scheme == "https" else 80) else "")
        self.origin = self.scheme + "://" + self.authority
        self.connection = connect(config)
        try:
            if hasattr(self.connection, "upload"):
                os.makedirs(self.upload_dir, mode=0o700, exist_ok=True)
                os.chmod(self.upload_dir, 0o700)
                self._cleanup_upload_spool()
            super().__init__(config.bind, Handler)
        except Exception:
            self.connection.close()
            raise
        self.timeout = .15

    def _cleanup_upload_spool(self):
        for entry in os.scandir(self.upload_dir):
            try:
                info = entry.stat(follow_symlinks=False)
                if (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                        and info.st_nlink == 1 and not info.st_mode & 0o077
                        and time.time() - info.st_mtime > 120):
                    os.unlink(entry.path)
            except OSError:
                continue

    def server_bind(self):
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        socketserver.TCPServer.server_bind(self)

    def process_request(self, request, client_address):
        if not self.handlers.acquire(False):
            try:
                request.settimeout(.1)
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.handlers.release()
            raise

    def process_request_thread(self, request, client_address):
        worker = (threading.current_thread(), request)
        with self.worker_lock:
            self.workers.add(worker)
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self.worker_lock:
                self.workers.discard(worker)
            self.handlers.release()

    def handle_error(self, request, client_address):
        pass  # No request-derived log output.

    def revoke(self):
        self.session.revoke()
        cond = self.connection.feed.condition
        with cond:
            cond.notify_all()

    def close(self):
        self.server_close()
        self.revoke()
        with self.worker_lock:
            pending = list(self.workers)
        for _, request in pending:
            try:
                request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.connection.close()
        deadline = time.monotonic() + .5
        for worker, _ in pending:
            worker.join(max(0, deadline - time.monotonic()))
