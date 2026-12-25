"""Loopback HTTP with cookie jars and SSE readers. No real inference or browser."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
import http.client
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import select
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.request import Request
from urllib.parse import quote

from h_ui import core
from h_ui.surfaces.web.gateway import BASE
from h_ui.surfaces.web.policy import Config, Problem
from h_ui.surfaces.web.server import Handler, Server
from tests.test_telegram_surface import _ConfigurableExpandedServer, BACKEND_TOKEN
from tools.web_fixture import scripted_agent
from tools.web_demo_server import DemoServer

SESSION = "/api/session"
ROOT = Path(__file__).resolve().parents[1]


def bind(host="127.0.0.1"):
    with socket.socket(socket.AF_INET6 if host == "::1" else socket.AF_INET) as sock:
        sock.bind((host, 0))
        port = sock.getsockname()[1]
        return f"[::1]:{port}" if host == "::1" else f"{host}:{port}"


def environment(directory, backend, token, host="127.0.0.1"):
    return dict(XDG_STATE_HOME=directory, H_UI_WEB_BIND=bind(host), BACKEND_URL=backend,
                BACKEND_TOKEN=token, H_UI_WEB_LAUNCH_TOKEN=secrets.token_urlsafe(32))


def key():
    return secrets.token_hex(16)


class Browser:
    def __init__(self, address):
        self.address = address
        self.origin = "http://" + address
        self.jar = CookieJar()
        self.csrf = ""

    def open(self, path, body=None, *, method=None, headers=None):
        req = Request(self.origin + path)
        self.jar.add_cookie_header(req)
        h = dict(req.header_items())
        h["Origin"] = self.origin
        if self.csrf:
            h["X-H-UI-CSRF"] = self.csrf
        if body is not None:
            h["Content-Type"] = "application/json"
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
        h.update(headers or {})
        c = http.client.HTTPConnection(self.address, timeout=8)
        c.request(method or ("GET" if body is None else "POST"), path, body,
                  headers={k: v for k, v in h.items() if v is not None})
        response = c.getresponse()
        self.jar.extract_cookies(response, req)
        return response

    def call(self, path, body=None, *, status=200, **kwargs):
        with self.open(path, body, **kwargs) as r:
            raw = r.read()
            if r.status != status:
                raise AssertionError(f"expected HTTP {status}, got {r.status} for {path.split('?')[0]}")
            if raw:
                return json.loads(raw)

    def login(self, token):
        self.csrf = self.call(SESSION, {"launch_token": token})["csrf"]

    def snapshot(self):
        return self.call(BASE + "snapshot")

    def change(self, action, value, *, revision=None, claim=None, **kw):
        if revision is None:
            revision = self.snapshot()["snapshot"]["revision"]
        return self.call(BASE + action, dict(value=value, revision=revision, dedup_key=claim or key()), **kw)

    def send(self, text="hello", *, revision=None, claim=None, status=202):
        if revision is None:
            revision = self.snapshot()["snapshot"]["revision"]
        return self.call(BASE + "send", dict(text=text, revision=revision, dedup_key=claim or key()), status=status)

    def stream(self, after, headers=None):
        r = self.open(BASE + "events?after=" + after, headers=headers)
        if r.status != 200 or r.headers.get_content_type() != "text/event-stream":
            raise AssertionError(f"SSE failed: {r.status}")
        return r


def frame(stream):
    fields = {}
    while line := stream.readline():
        if line in (b"\n", b"\r\n"):
            if fields:
                return fields.get("id"), fields["event"], json.loads(fields["data"])
        elif not line.startswith(b":"):
            name, value = line.decode().rstrip().split(": ", 1)
            fields[name] = value
    raise AssertionError("stream ended early")


def until(stream, event="TurnTerminal"):
    items = []
    for _ in range(50):
        items.append(frame(stream))
        if items[-1][1] == event:
            return items
    raise AssertionError("missing event " + event)


@contextmanager
def serve(env):
    s = Server(Config.load(env))
    s.session.ready()
    worker = threading.Thread(target=s.serve_forever, args=(.03,), daemon=True)
    worker.start()
    try:
        yield s
    finally:
        s.shutdown()
        s.close()
        worker.join(timeout=2)


class Gateway(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = _ConfigurableExpandedServer()
        cls.addClassCleanup(cls.agent.close)

    def setUp(self):
        self.agent.mode = "ok"
        self.agent.recorded_posts.clear()
        self.agent.cancel_calls.clear()
        self.agent.attachments.clear()
        self.agent.history_pages = [
            {"run_id": f"{1:032x}", "prompt": "Old Q1", "response": "Old A1", "completed_at": "2026-12-21T09:00:00Z"},
            {"run_id": f"{2:032x}", "prompt": "Recent Q2", "response": "Recent A2", "completed_at": "2026-12-21T10:00:00Z"},
        ]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = environment(tmp.name, self.agent.url, BACKEND_TOKEN)
        self.token = self.env["H_UI_WEB_LAUNCH_TOKEN"]
        self.b = Browser(self.env["H_UI_WEB_BIND"])
        self.ctx = serve(self.env)
        self.s = self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__, None, None, None)

    def test_assets_and_auth_policy(self):
        for path, mime in (("/", "text/html"), ("/app.css", "text/css"), ("/app.js", "text/javascript")):
            with self.b.open(path, headers={"Origin": None}) as r:
                self.assertEqual((r.status, r.headers.get_content_type()), (200, mime))
                self.assertEqual(r.headers["Cache-Control"], "no-store")
                self.assertEqual(r.headers["Referrer-Policy"], "no-referrer")
                self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
                self.assertIn("frame-ancestors 'none'", r.headers["Content-Security-Policy"])
                self.assertIn("img-src 'self' blob:", r.headers["Content-Security-Policy"])
                self.assertNotIn("unsafe-inline", r.headers["Content-Security-Policy"])
                self.assertNotIn("Access-Control-Allow-Origin", r.headers)
                body = r.read()
                if path == "/":
                    self.assertEqual(body, (ROOT / "h_ui/surfaces/web/static/index.html").read_bytes())
                self.assertFalse(any(v.encode() in body for v in (BACKEND_TOKEN, self.token)))
        self.b.call(SESSION, status=401)
        self.b.call("/?launch=forbidden", status=400)
        for headers in ({"Origin": None}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:1"},
                        {"Sec-Fetch-Site": "cross-site"}, {"Host": "example.invalid"}, {"Forwarded": "for=x"},
                        {"X-Forwarded-Host": self.b.address}):
            self.b.call(SESSION, {"launch_token": self.token}, headers=headers, status=403)
        with self.b.open(SESSION, {"launch_token": self.token}, headers={"Cookie": "h_ui_web=fixation"}) as r:
            self.assertEqual(r.status, 200)
            cookie = r.headers["Set-Cookie"]
            self.assertTrue(all(x in cookie for x in ("HttpOnly", "SameSite=Strict", "Path=/api")))
            self.assertFalse(any(x in cookie for x in ("fixation", "Domain", "Max-Age", "Expires")))
            self.b.csrf = json.loads(r.read())["csrf"]
        self.b.call(SESSION, {"launch_token": self.token}, status=401)
        self.b.call(SESSION, headers={"Origin": None}, status=403)
        self.b.call(SESSION, headers={"Origin": None, "Sec-Fetch-Site": "same-origin"})
        self.b.call(SESSION, method="DELETE", headers={"X-H-UI-CSRF": None}, status=403)
        self.b.call(BASE + "send", {"text": "refused", "revision": 0, "dedup_key": key()},
                    headers={"X-H-UI-CSRF": "invalid"}, status=403)
        self.assertEqual(self.b.call("/api/connections")["connections"],
                         [{"id": "agent", "kind": "h-agent", "label": "h-agent"}])
        self.assertFalse(self.agent.recorded_posts)
        with self.b.stream(self.b.snapshot()["cursor"]) as stream:
            self.b.call(SESSION, method="DELETE", status=204)
            self.assertEqual(stream.read(), b"")
        self.b.call(SESSION, status=401)

    def test_exchange_atomic_limits_and_expiry(self):
        def attempt(_):
            with Browser(self.b.address).open(SESSION, {"launch_token": self.token}) as r:
                return r.status
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(attempt, range(2))), [200, 401])
        for _ in range(3):
            self.b.call(SESSION, {"launch_token": self.token}, status=401)
        with self.b.open(SESSION, {"launch_token": "invalid"}) as r:
            self.assertEqual((r.status, r.headers["Retry-After"]), (429, "60"))

    def test_launch_deadline(self):
        session = self.s.session
        session.clock = lambda: 10
        session.ready()
        self.assertEqual(session.deadline, 130)
        session.clock = lambda: 130
        self.b.call(SESSION, {"launch_token": self.token}, status=401)

    def test_demo_launch_window_is_longer_and_single_use(self):
        for elapsed in (1799, 1800):
            env = dict(self.env, H_UI_WEB_BIND=bind())
            demo = DemoServer(Config.load(env), tls=None)
            try:
                session = demo.session
                session.clock = lambda: 10
                session.ready()
                session.clock = lambda: 10 + elapsed
                if elapsed < 1800:
                    session.login(self.token)
                with self.assertRaises(Problem) as denied:
                    session.login(self.token)
                self.assertEqual(denied.exception.status, 401)
            finally:
                demo.close()

    def test_attachment_upload_file_only_send_download_and_discard(self):
        self.b.login(self.token)
        payload = b"X" * (10 * 1024 * 1024)
        response = self.b.open(BASE + "attachments", payload, method="POST", headers={
            "Content-Type": "application/octet-stream",
            "X-H-UI-Filename": quote("boundary.bin", safe=""),
        })
        self.assertEqual(response.status, 201)
        item = json.loads(response.read())
        self.assertEqual((item["filename"], item["size_bytes"], item["direction"]),
                         ("boundary.bin", 10 * 1024 * 1024, "in"))
        self.assertEqual(len(item["attachment_id"]), 32)
        self.assertIn("expires_at", item)
        download = self.b.open(BASE + "attachments/" + item["attachment_id"])
        self.assertEqual(download.status, 200)
        self.assertIn("attachment;", download.headers["Content-Disposition"])
        self.assertEqual(download.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(download.read(), payload)
        with self.b.open(BASE + "attachments", b"abc", method="POST", headers={
            "Content-Type": "image/svg+xml", "X-H-UI-Filename": quote("active.svg", safe=""),
        }) as upload:
            upload_raw = upload.read()
            self.assertEqual(upload.status, 201, upload_raw)
            unclaimed = json.loads(upload_raw)
        revision = self.b.snapshot()["snapshot"]["revision"]
        sent = self.b.call(BASE + "send", {
            "text": "", "attachment_ids": [item["attachment_id"]],
            "revision": revision, "dedup_key": key(),
        }, status=202)
        self.assertTrue(sent.get("turn_id"))
        deadline = time.monotonic() + 2
        while not self.agent.recorded_posts and time.monotonic() < deadline:
            time.sleep(0.01)
        post = self.agent.recorded_posts[-1]
        self.assertNotIn("prompt", post)
        self.assertEqual(post["attachment_ids"], [next(iter(self.agent.attachments))])
        self.assertTrue(post["return_attachments"])
        self.b.call(BASE + "attachments/" + item["attachment_id"], method="DELETE", status=409)
        backend_id = next(iter(self.agent.attachments))
        unsafe_name = 'report "Résumé\u202Egnp.svg'
        self.agent.attachments[backend_id] = (unsafe_name, "image/svg+xml", payload)
        self.agent.history_pages = [{"run_id": f"{98:032x}", "prompt": "older", "response": "older", "completed_at": "2026-12-24T00:00:00Z"}, {
            "run_id": f"{99:032x}", "prompt": "file prompt", "response": "file answer",
            "completed_at": "2026-12-25T01:00:00Z", "attachments": [{
                "attachment_id": backend_id, "filename": unsafe_name, "mime_type": "image/svg+xml",
                "size_bytes": 10 * 1024 * 1024, "direction": "out",
            }],
        }]
        history = self.b.call(BASE + "history?limit=5")
        history_attachment = history["exchanges"][0]["attachments"][0]
        self.assertEqual(history_attachment["direction"], "out")
        self.assertNotEqual(history_attachment["attachment_id"], backend_id)
        self.assertNotIn("\u202e", history_attachment["filename"].lower())
        downloaded = self.b.open(BASE + "attachments/" + history_attachment["attachment_id"])
        self.assertEqual(downloaded.headers.get_content_type(), "image/svg+xml")
        self.assertIn("attachment;", downloaded.headers["Content-Disposition"])
        self.assertNotIn("inline", downloaded.headers["Content-Disposition"].lower())
        self.assertNotIn("%E2%80%AE", downloaded.headers["Content-Disposition"].upper())
        self.assertIn("%22", downloaded.headers["Content-Disposition"])
        self.assertEqual(downloaded.read(), payload)
        self.b.call(BASE + "attachments/" + unclaimed["attachment_id"], method="DELETE", status=200)
        self.b.call(BASE + "attachments", method="POST", headers={
            "Content-Length": str(10 * 1024 * 1024 + 1), "Content-Type": "application/octet-stream",
            "X-H-UI-Filename": "too-big.bin",
        }, status=413)
        self.b.call(BASE + "attachments", b"x", method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": quote("../bad.bin", safe=""),
        }, status=400)
        self.assertEqual(self.s.connection.attachment_bytes, 10 * 1024 * 1024)
        self.assertEqual(list(Path(self.s.upload_dir).iterdir()), [])

    def _raw_upload(self, headers, body=b"", *, keep_open=False):
        sock = socket.create_connection(self.s.server_address, timeout=2)
        sock.settimeout(2)
        lines = ["POST /api/connections/agent/attachments HTTP/1.1",
                 f"Host: {self.s.authority}", f"Origin: {self.s.origin}",
                 f"Cookie: h_ui_web={self.s.session.sid}", f"X-H-UI-CSRF: {self.b.csrf}",
                 "X-H-UI-Filename: boundary.bin", "Content-Type: application/octet-stream", *headers,
                 "Connection: close", "", ""]
        sock.sendall("\r\n".join(lines).encode("ascii") + body)
        if not keep_open:
            sock.shutdown(socket.SHUT_WR)
        chunks = []
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        except (socket.timeout, OSError):
            pass
        finally:
            sock.close()
        raw = b"".join(chunks)
        status = int(raw.split(b" ", 2)[1])
        return status, raw.split(b"\r\n\r\n", 1)[-1]

    def test_attachment_content_length_preflight_and_body_cleanup(self):
        self.b.login(self.token)
        for headers, status in (([], 411), (["Content-Length: nope"], 411),
                                (["Content-Length: 1", "Content-Length: 1"], 400),
                                ([f"Content-Length: {10 * 1024 * 1024 + 1}"], 413)):
            with self.subTest(headers=headers):
                actual, body = self._raw_upload(headers)
                self.assertEqual(actual, status)
                self.assertNotIn(b"/uploads/", body)
                self.assertEqual(list(Path(self.s.upload_dir).iterdir()), [])

        actual, body = self._raw_upload(["Content-Length: 10"], b"abc")
        self.assertEqual(actual, 400)
        self.assertNotIn(b"abc", body)
        self.assertEqual(list(Path(self.s.upload_dir).iterdir()), [])

        self.s.upload_inactivity_s = .05
        actual, body = self._raw_upload(["Content-Length: 4"], keep_open=True)
        self.s.upload_inactivity_s = 30
        self.assertEqual(actual, 408)
        self.assertNotIn(b"/uploads/", body)
        self.assertEqual(list(Path(self.s.upload_dir).iterdir()), [])

    def test_attachment_validation_quotas_expiry_and_private_spool(self):
        self.b.login(self.token)
        root = Path(self.s.upload_dir)
        self.assertEqual(stat.S_IMODE(root.stat().st_mode), 0o700)
        observed = {}
        upload = self.s.connection.upload

        def inspect_spool(sid, filename, stream, size_bytes, mime_type):
            observed["path"] = stream.name
            observed["mode"] = stat.S_IMODE(os.stat(stream.name).st_mode)
            return upload(sid, filename, stream, size_bytes, mime_type)

        self.s.connection.upload = inspect_spool
        original_json = Handler._json
        def observe_success_before_response(handler, status, data, cookie=None):
            if status == 201:
                observed["removed_before_response"] = not Path(observed["path"]).exists()
            return original_json(handler, status, data, cookie)
        Handler._json = observe_success_before_response
        try:
            accepted = self.b.open(BASE + "attachments", b"x", method="POST", headers={
                "Content-Type": "application/octet-stream", "X-H-UI-Filename": "one.bin",
            })
        finally:
            Handler._json = original_json
        self.assertEqual(accepted.status, 201)
        accepted.read()
        self.assertEqual(observed["mode"], 0o600)
        self.assertTrue(observed["removed_before_response"])
        self.assertFalse(Path(observed["path"]).exists())
        self.assertEqual(list(root.iterdir()), [])
        self.s.connection.upload = upload

        for filename, mime, status in ((quote("../escape.bin", safe=""), "application/octet-stream", 400),
                                       ("good.bin", "not a mime", 415)):
            with self.subTest(filename=filename, mime=mime):
                self.b.call(BASE + "attachments", b"x", method="POST", headers={
                    "Content-Type": mime, "X-H-UI-Filename": filename,
                }, status=status)

        conn = self.s.connection
        conn.begin_upload(self.s.session.sid)
        conn.begin_upload(self.s.session.sid)
        self.b.call(BASE + "attachments", b"x", method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "busy.bin",
        }, status=429)
        conn.end_upload()
        conn.end_upload()

        for index in range(16):
            alias = f"{index + 1:032x}"
            ref = core.AttachmentRef(f"{index + 100:032x}", "x.bin", "application/octet-stream", 1, "in")
            conn.attachment_refs[alias] = {"backend_id": ref.attachment_id, "ref": ref,
                                           "owner": self.s.session.sid, "pending": True,
                                           "claimed": False, "expires": time.monotonic() + 300}
        conn.attachment_bytes = 16
        self.b.call(BASE + "attachments", b"x", method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "limit.bin",
        }, status=429)
        conn.attachment_refs.clear()
        conn.attachment_aliases.clear()
        conn.attachment_bytes = 32 * 1024 * 1024
        self.b.call(BASE + "attachments", b"x", method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "limit.bin",
        }, status=429)
        conn.attachment_bytes = 0

        for _ in range(4):
            self.s.uploads.acquire()
        try:
            self.b.call(BASE + "attachments", b"x", method="POST", headers={
                "Content-Type": "application/octet-stream", "X-H-UI-Filename": "limit.bin",
            }, status=429)
        finally:
            for _ in range(4):
                self.s.uploads.release()

        item = self.b.open(BASE + "attachments", b"x", method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "expired.bin",
        })
        upload_data = json.loads(item.read())
        alias = upload_data["attachment_id"]
        conn.attachment_refs[alias]["expires"] = 0
        with self.assertRaises(Problem) as missing:
            conn.download("different-session", alias)
        self.assertEqual(missing.exception.status, 404)
        with self.assertRaises(Problem) as unknown:
            conn.download(self.s.session.sid, "f" * 32)
        self.assertEqual(missing.exception.body, unknown.exception.body)
        with self.assertRaises(Problem) as foreign_delete:
            conn.discard("different-session", alias)
        self.assertEqual(foreign_delete.exception.status, 404)
        conn._expire_pending()
        self.assertNotIn(alias, conn.attachment_refs)

        original_upload = conn.upload
        failed_path = {}
        def fail_upload(sid, filename, stream, size_bytes, mime_type):
            failed_path["path"] = stream.name
            raise core.ControllerError("transport", "Backend unavailable.")
        conn.upload = fail_upload
        original_json = Handler._json
        def observe_error_before_response(handler, status, data, cookie=None):
            if status == 503:
                failed_path["removed_before_response"] = not Path(failed_path["path"]).exists()
            return original_json(handler, status, data, cookie)
        Handler._json = observe_error_before_response
        try:
            result = self.b.open(BASE + "attachments", b"private-body", method="POST", headers={
                "Content-Type": "application/octet-stream", "X-H-UI-Filename": "fail.bin",
            })
        finally:
            Handler._json = original_json
        self.assertEqual(result.status, 503)
        error_body = result.read()
        self.assertNotIn(b"private-body", error_body)
        self.assertNotIn(str(failed_path["path"]).encode(), error_body)
        self.assertTrue(failed_path["removed_before_response"])
        self.assertFalse(Path(failed_path["path"]).exists())
        conn.upload = original_upload

    def test_attachment_auth_capability_and_download_security_headers(self):
        unauthenticated = Browser(self.b.address)
        path = BASE + "attachments/" + "0" * 32
        unauthenticated.call(path, status=401)
        unauthenticated.call(BASE + "attachments", b"x", method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "x.bin",
        }, status=401)
        unauthenticated.call(path, method="DELETE", status=401)
        self.b.login(self.token)
        payload = b"<svg/onload=alert(1)>"
        created = self.b.call(BASE + "attachments", payload, method="POST", headers={
            "Content-Type": "image/svg+xml", "X-H-UI-Filename": "image.svg",
        }, status=201)
        alias = created["attachment_id"]
        response = self.b.open(BASE + "attachments/" + alias)
        for name, value in self.s.security.items():
            self.assertEqual(response.headers.get(name), value)
        self.assertIn("attachment;", response.headers["Content-Disposition"].lower())
        self.assertNotIn("inline", response.headers["Content-Disposition"].lower())
        self.assertEqual(response.read(), payload)

        for request_path, method, data in ((BASE + "attachments", "POST", b"x"),
                                           (BASE + "attachments/" + alias, "GET", None),
                                           (BASE + "attachments/" + alias, "DELETE", None)):
            with self.subTest(path=request_path, method=method):
                self.b.call(request_path, data, method=method,
                            headers={"Origin": "http://127.0.0.1:1"}, status=403)
        self.b.call(BASE + "attachments", b"x", method="POST",
                    headers={"X-H-UI-CSRF": None}, status=403)
        self.b.call(BASE + "attachments/" + alias, method="GET",
                    headers={"X-H-UI-CSRF": None}, status=403)
        self.b.call(BASE + "attachments/" + alias, method="DELETE",
                    headers={"X-H-UI-CSRF": None}, status=403)

        self.s.connection.controller.caps = replace(
            self.s.connection.controller.caps, attachment_limits=None)
        self.b.call(BASE + "attachments", b"x", method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "disabled.bin",
        }, status=409)

    def test_attachment_send_claim_only_released_for_definitive_refusal(self):
        self.b.login(self.token)
        uploaded = self.b.call(BASE + "attachments", b"x", method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "claimed.bin",
        }, status=201)
        alias = uploaded["attachment_id"]
        conn = self.s.connection
        snapshot = self.b.snapshot()["snapshot"]
        original = conn.controller.dispatch

        def uncertain(intent):
            if isinstance(intent, core.SubmitPrompt):
                raise core.ControllerError("transport", "Backend request unavailable.")
            return original(intent)

        conn.controller.dispatch = uncertain
        with self.assertRaises(core.ControllerError):
            conn.write("send", {"text": "", "attachment_ids": [alias],
                                "revision": snapshot["revision"], "dedup_key": key()})
        self.assertTrue(conn.attachment_refs[alias]["claimed"])
        with self.assertRaises(Problem) as refused:
            conn.write("send", {"text": "", "attachment_ids": [alias],
                                "revision": snapshot["revision"], "dedup_key": key()})
        self.assertEqual(refused.exception.body["error"]["code"], "attachment_claimed")

        conn.attachment_refs[alias]["claimed"] = False
        def definitive(intent):
            if isinstance(intent, core.SubmitPrompt):
                raise core.ControllerError("invalid_prompt", "Invalid prompt.", 400)
            return original(intent)
        conn.controller.dispatch = definitive
        with self.assertRaises(core.ControllerError):
            conn.write("send", {"text": "", "attachment_ids": [alias],
                                "revision": snapshot["revision"], "dedup_key": key()})
        self.assertFalse(conn.attachment_refs[alias]["claimed"])
        conn.controller.dispatch = original

    def test_attachment_discard_backend_io_does_not_hold_lock(self):
        self.b.login(self.token)
        uploaded = self.b.call(BASE + "attachments", b"x", method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "remove.bin",
        }, status=201)
        alias = uploaded["attachment_id"]
        conn = self.s.connection
        entered, release = threading.Event(), threading.Event()
        original = conn.controller.discard_attachment

        def slow_discard(attachment_id):
            entered.set()
            release.wait(2)
            return original(attachment_id)

        conn.controller.discard_attachment = slow_discard
        result = []
        worker = threading.Thread(target=lambda: result.append(conn.discard(self.s.session.sid, alias)))
        worker.start()
        self.assertTrue(entered.wait(1))
        acquired = conn.attachment_lock.acquire(timeout=.2)
        self.assertTrue(acquired)
        if acquired:
            conn.attachment_lock.release()
        release.set()
        worker.join(timeout=2)
        self.assertEqual(result, [{"deleted": alias}])
        conn.controller.discard_attachment = original

    def test_attachment_startup_spool_cleanup_is_selective(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = environment(temp.name, self.agent.url, BACKEND_TOKEN)
        directory = Path(Config.load(env).directory)
        directory.mkdir(parents=True, mode=0o700)
        directory.chmod(0o700)
        root = directory / "uploads"
        root.mkdir(parents=True, mode=0o700)
        eligible = root / "eligible"
        eligible.write_bytes(b"old")
        eligible.chmod(0o600)
        os.utime(eligible, (time.time() - 300, time.time() - 300))
        fresh = root / "fresh"
        fresh.write_bytes(b"new")
        fresh.chmod(0o600)
        unsafe = root / "unsafe"
        unsafe.write_bytes(b"wide")
        unsafe.chmod(0o644)
        os.utime(unsafe, (time.time() - 300, time.time() - 300))
        linked_file = root / "hardlinked"
        linked_file.write_bytes(b"shared")
        linked_file.chmod(0o600)
        os.link(linked_file, root / "hardlink-target")
        os.utime(linked_file, (time.time() - 300, time.time() - 300))
        linked = root / "linked"
        linked.symlink_to(fresh)
        old_dir = root / "directory"
        old_dir.mkdir()
        os.utime(old_dir, (time.time() - 300, time.time() - 300))
        server = Server(Config.load(env))
        try:
            self.assertFalse(eligible.exists())
            self.assertTrue(fresh.exists())
            self.assertTrue(unsafe.exists())
            self.assertTrue(linked_file.exists())
            self.assertTrue((root / "hardlink-target").exists())
            self.assertTrue(linked.is_symlink())
            self.assertTrue(old_dir.is_dir())
        finally:
            server.close()

    def test_idle_and_absolute_expiry_close_streams(self):
        self.b.login(self.token)
        with self.b.stream(self.b.snapshot()["cursor"]) as r:
            self.s.session.last -= 1801
            self.b.call(SESSION, status=401)
            self.s.connection.feed.incoming.put(core.TurnBusy("operator", key()))
            self.assertEqual(r.read(), b"")
        self.s.session.launch = self.token
        self.b.login(self.token)
        self.s.session.created -= 28801
        self.b.call(SESSION, status=401)

    def test_closed_routes_strict_json_and_cursors(self):
        self.b.login(self.token)
        for path in ("/api/connections/other/snapshot", BASE + "manage", "/api/v1/runs", BASE + "sessions"):
            self.b.call(path, status=404)
        for path in (BASE + "%2e%2e/send", BASE + "history?limit=1&limit=2", BASE + "history?before=",
                     BASE + "events?after=", BASE + "events?after=abc", BASE + "events?after=1&x=3",
                     BASE + "usage?url=localhost", BASE + "history?limit=0"):
            self.b.call(path, status=400)
        self.b.call(BASE + "send", method="GET", status=405)
        self.b.call(BASE + "send", method="OPTIONS", status=405)
        self.b.call(BASE + "usage", b"{}", method="GET", status=400)
        for body in (b'{"text":"a","text":"b"}', b'{"a":NaN}', b'{"a":1e999}', b'["x"]',
                     b'{"x":"\\ud800"}', b'\xff', {"endpoint": "remote"}, {"history": []},
                     dict(text="x", dedup_key=key(), revision=True),
                     dict(text="x", dedup_key=key(), revision=0, conversation_id="other")):
            self.b.call(BASE + "send", body, status=400)
        self.b.call(BASE + "send", {}, headers={"Content-Type": "text/plain"}, status=415)
        self.b.call(BASE + "send", {}, headers={"Content-Encoding": "gzip"}, status=400)
        self.b.call(BASE + "send", b" " * (160*1024+1), status=413)
        self.b.call(BASE + "model", b" " * 4097, status=413)
        self.b.send("x"*65537, status=413)
        self.assertEqual(self.agent.recorded_posts, [])

    def test_ambiguous_raw_http(self):
        authority = self.b.address
        for line, extra in (("GET /", f"Host: {authority}"), ("GET //app.js", ""),
                            ("GET http://example.invalid/", ""), ("GET /", "Transfer-Encoding: chunked"),
                            ("GET /", "Content-Length: 0\r\nContent-Length: 0"), ("GET /", "X: " + "x"*17000)):
            with socket.create_connection(self.s.server_address, timeout=2) as sock:
                sock.sendall(f"{line} HTTP/1.1\r\nHost: {authority}\r\n{extra}\r\n\r\n".encode())
                self.assertIn(int(sock.recv(256).split()[1]), (400, 431))

    def test_actions_dedup_validation_and_restart(self):
        self.b.login(self.token)
        self.b.change("cli", "agy", status=409)
        self.b.change("model", "a..b", status=400)
        self.b.change("memory", True, status=400)
        self.b.change("memory", 65, status=400)
        self.b.change("activity", 1, status=400)
        self.b.change("effort", "other", status=400)
        k = key()
        view = self.b.change("cli", "codex", claim=k)["snapshot"]
        self.b.change("cli", "codex", revision=0, claim=k, status=409)
        self.b.change("cli", "claude", revision=0, status=409)
        self.b.change("model", "other", revision=1, status=400)
        for action, value in (("model", "o4-mini"), ("effort", ""), ("memory", 0), ("activity", False)):
            view = self.b.change(action, value, revision=view["revision"])["snapshot"]
        self.assertNotIn("chat_id", view)
        start = self.b.snapshot()
        claim = key()
        tid = self.b.send(revision=view["revision"], claim=claim)["turn_id"]
        with self.b.stream(start["cursor"]) as stream:
            received = until(stream)
        self.assertEqual([x[1] for x in received].count("TurnAccepted"), 1)
        self.assertFalse(any("run_id" in x[2] or "chat_id" in x[2] for x in received))
        self.assertEqual(received[-1][2]["turn_id"], tid)
        self.assertEqual(self.agent.recorded_posts, [dict(prompt="hello", provider="codex", model="o4-mini",
                                                         effort="", history_turns=0)])
        self.b.send(claim=claim, status=409)
        self.assertEqual(self.b.call(BASE+"history?limit=1")["exchanges"][0].keys(),
                         {"prompt", "response", "completed_at"})
        env = dict(self.env, H_UI_WEB_BIND=bind(), H_UI_WEB_LAUNCH_TOKEN=secrets.token_urlsafe())
        with serve(env):
            tab = Browser(env["H_UI_WEB_BIND"])
            tab.login(env["H_UI_WEB_LAUNCH_TOKEN"])
            self.assertEqual(tab.snapshot()["snapshot"]["selected_provider"], "codex")
            tab.send(claim=claim, status=409)
        self.assertEqual(len(self.agent.recorded_posts), 1)

    def test_saturated_streams_do_not_block_stop_or_two_tab_busy(self):
        self.b.login(self.token)
        self.agent.mode = "stop_hold"
        cursor = self.b.snapshot()["cursor"]
        streams = [self.b.stream(cursor) for _ in range(4)]
        for stream in streams:
            self.addCleanup(stream.close)
        self.b.call(BASE + "events?after=" + cursor, status=503)
        tid = self.b.send()["turn_id"]
        until(streams[0], "TurnTextDelta")
        self.assertEqual(self.b.send(status=409)["error"]["scope"], "own")
        self.b.call(BASE + "stop", {"turn_id": key()}, status=409)
        self.s.session.hits["write"].extend([time.monotonic()]*30)
        self.b.send(status=429)
        self.b.call(BASE + "stop", {"turn_id": tid}, status=202)
        for r in streams:
            items = until(r)
            self.assertEqual(items[-1][2]["outcome"], "cancelled")
        self.assertEqual(len(self.agent.cancel_calls), 1)
        self.assertIn("Halfway", self.b.snapshot()["turn"]["draft"])

    def test_backend_fault_matrix_and_spent_check(self):
        self.b.login(self.token)
        with self.b.stream(self.b.snapshot()["cursor"]) as stream:
            for mode, name, outcome in (("busy_409", "TurnBusy", "external"),
                                        ("timeout_503", "TurnTerminal", "uncertain"),
                                        ("unauth_401", "TurnRejected", "unauthorized"),
                                        ("forbidden_403", "TurnRejected", "forbidden"),
                                        ("too_large_413", "TurnRejected", "prompt_too_large"),
                                        ("gap_410_ok", "TurnTerminal", "completed"),
                                        ("gap_410_storage", "TurnTerminal", "failed"),
                                        ("evicted_404", "TurnTerminal", "uncertain")):
                self.agent.mode = mode
                tid = self.b.send()["turn_id"]
                frames = until(stream, name)
                event = frames[-1][2]
                self.assertEqual(event["turn_id"], tid)
                self.assertEqual(event.get("scope") or event.get("outcome") or event.get("reason_code"), outcome)
                self.assertEqual(sum(f[1] == "TurnAccepted" for f in frames),
                                 int(mode in ("gap_410_ok", "gap_410_storage", "evicted_404")))
                if mode == "gap_410_storage":
                    self.assertTrue(event["storage_failed"])
                    self.assertIsNone(event["final_text"])
                if mode == "timeout_503":
                    self.assertFalse(event["can_check_status"])
                until(stream, "StateChanged")
        self.assertEqual(len(self.agent.recorded_posts), 8)
        self.assertEqual(self.b.snapshot()["checks"], [tid])
        result = self.b.call(BASE + "check", {"turn_id": tid})
        self.assertEqual(result["outcome"], "completed")
        self.b.call(BASE + "check", {"turn_id": tid}, status=409)
        self.assertFalse(self.b.snapshot()["checks"])

    def test_resume_precedence_reset_and_bounded_replay(self):
        self.b.login(self.token)
        s = self.s.connection.feed
        snapshot = self.b.snapshot()
        self.b.change("activity", False)
        self.b.change("activity", True, revision=1)
        with self.b.stream(snapshot["cursor"]) as stream:
            first, _, data = frame(stream)
            self.assertFalse(data["snapshot"]["activity_enabled"])
        with self.b.stream(snapshot["cursor"], {"Last-Event-ID": first}) as stream:
            _, name, data = frame(stream)
            self.assertEqual(name, "StateChanged")
            self.assertTrue(data["snapshot"]["activity_enabled"])
        s.MAX_FRAMES = 2
        self.b.change("memory", 2, revision=2)
        with s.condition:
            self.assertTrue(s.condition.wait_for(lambda: s.sequence >= 3, 2))
        for cursor in (snapshot["cursor"], s.epoch + ":9999", "a"*24 + ":0"):
            with self.b.stream(cursor) as stream:
                self.assertEqual(frame(stream), (None, "reset", {}))
                self.assertFalse(stream.read())

    def test_reducer_bounds_parallel_calls_segment_replacement_and_large_answer(self):
        self.b.login(self.token)
        f = self.s.connection.feed
        f.MAX_BYTES = 100000
        tid = key()
        base = ("operator", tid)
        f.incoming.put(core.TurnStarted(*base, "codex", True))
        for n in range(14):
            f.incoming.put(core.TurnProgress(*base, "tool", str(n), "Read", "started"))
        f.incoming.put(core.TurnProgress(*base, "tool", "6", "Read", "completed"))
        f.incoming.put(core.TurnTextDelta(*base, "1", "discard"))
        f.incoming.put(core.TurnTextDelta(*base, "2", "🙂"*20000))
        with f.condition:
            self.assertTrue(f.condition.wait_for(lambda: f.sequence == 18, 2))
        turn = self.b.snapshot()["turn"]
        self.assertTrue(turn["draft_truncated"])
        self.assertEqual(len(turn["draft"].encode()), 65536)
        self.assertEqual(len(turn["activity"]), 12)
        self.assertEqual([x["call_id"] for x in turn["activity"] if x["state"] == "completed"], ["6"])
        f.incoming.put(core.TurnTextReplace(*base, "3", "corrected"))
        with f.condition:
            self.assertTrue(f.condition.wait_for(lambda: f.sequence == 19, 2))
        v = self.b.snapshot()
        self.assertEqual(v["turn"]["draft"], "corrected")
        self.assertFalse(v["turn"]["draft_truncated"])
        answer = "a"*120000
        f.incoming.put(core.TurnTerminal(*base, "completed", final_text=answer))
        f.incoming.put(core.TurnTerminal(*base, "failed"))
        with self.b.stream(v["cursor"]) as stream:
            self.assertEqual(frame(stream)[1], "reset")
        self.assertTrue(self.b.snapshot()["turn"]["terminal"]["final_text"] == answer)
        self.assertEqual(f.sequence, 20)

    def test_simultaneous_send_and_cancel_finished_race(self):
        self.agent.mode = "cancel_409_finished"
        self.b.login(self.token)
        cursor = self.b.snapshot()["cursor"]
        claim = key()
        def click(_):
            with self.b.open(BASE+"send", dict(dedup_key=claim, text="one", revision=0)) as r:
                return r.status, json.loads(r.read())
        with ThreadPoolExecutor(2) as pool:
            result = dict(pool.map(click, range(2)))
        self.assertEqual(set(result), {202, 409})
        self.assertEqual(result[409]["error"]["code"], "duplicate")
        with self.b.stream(cursor) as stream:
            until(stream, "TurnTextDelta")
            self.b.call(BASE+"stop", result[202], status=202)
            self.assertEqual(until(stream)[-1][2]["outcome"], "completed")
        self.assertEqual(len(self.agent.recorded_posts), 1)
        self.assertEqual(len(self.agent.cancel_calls), 1)

    def test_lost_send_response_and_stop_while_admission_pending(self):
        self.b.login(self.token)
        self.agent.mode = "stop_hold"
        claim = key()
        with self.agent._lock:
            lost = http.client.HTTPConnection(self.b.address, timeout=2)
            req = Request(self.b.origin + BASE+"send")
            self.b.jar.add_cookie_header(req)
            lost.request("POST", BASE+"send", json.dumps(dict(text="blocked", dedup_key=claim, revision=0)),
                         {"Cookie": req.get_header("Cookie"), "Origin": self.b.origin,
                          "X-H-UI-CSRF": self.b.csrf, "Content-Type": "application/json"})
            lost.close()
            feed = self.s.connection.feed
            with feed.condition:
                self.assertTrue(feed.condition.wait_for(lambda: feed.snapshot["active_turn_id"], 2))
            v = self.b.snapshot()
            self.assertFalse(v["turn"]["accepted"])
            self.b.call(BASE+"stop", {"turn_id": v["turn"]["turn_id"]}, status=202)
        with self.b.stream(v["cursor"]) as stream:
            self.assertEqual(until(stream)[-1][2]["outcome"], "cancelled")
        self.assertLessEqual(len(self.agent.cancel_calls), 1)
        self.b.send(claim=claim, status=409)
        self.assertLessEqual(len(self.agent.recorded_posts), 1)

    def test_stop_before_admission_skips_backend(self):
        entered = threading.Event()
        release = threading.Event()
        def hold(_):
            entered.set()
            release.wait(5)
        self.s.connection.controller._before_submit = hold
        self.b.login(self.token)
        with self.b.stream(self.b.snapshot()["cursor"]) as stream:
            try:
                local = self.b.send()
                self.assertTrue(entered.wait(2))
                self.b.call(BASE+"stop", local, status=202)
                frames = until(stream)
                self.assertEqual(frames[-1][2]["outcome"], "cancelled")
                self.assertFalse(any(name == "TurnAccepted" for _, name, _ in frames))
            finally:
                release.set()
        self.assertFalse(self.agent.recorded_posts or self.agent.cancel_calls)

    def test_checkpoint_failure_never_admits(self):
        self.b.login(self.token)
        self.s.connection.controller._store.path.symlink_to("invalid")
        self.assertEqual(self.b.send(status=503)["error"]["code"], "state_failed")
        self.assertFalse(self.agent.recorded_posts)

    def test_startup_recovery_known_and_unknown_no_resubmission(self):
        self.b.login(self.token)
        self.b.change("activity", False)
        path = self.s.connection.controller._store.path
        saved = json.loads(path.read_text())
        for known in (True, False):
            tid = key()
            saved["pending"] = dict(turn_id=tid, provider="claude", run_id=key() if known else None)
            path.write_text(json.dumps(saved))
            env = dict(self.env, H_UI_WEB_BIND=bind(), H_UI_WEB_LAUNCH_TOKEN=secrets.token_urlsafe())
            with serve(env):
                tab = Browser(env["H_UI_WEB_BIND"])
                tab.login(env["H_UI_WEB_LAUNCH_TOKEN"])
                view = tab.snapshot()
                self.assertEqual(view["checks"], [tid] if known else [])
                self.assertEqual(view["turn"]["terminal"]["can_check_status"], known)
                if known:
                    self.assertEqual(tab.call(BASE+"check", {"turn_id": tid})["outcome"], "uncertain")
                tab.call(BASE+"check", {"turn_id": tid}, status=409)
        self.assertFalse(self.agent.recorded_posts)

    def test_fixed_model_and_disabled_choices(self):
        self.agent.fixed_model = "fixed"
        self.addCleanup(setattr, self.agent, "fixed_model", None)
        env = dict(self.env, H_UI_WEB_BIND=bind())
        with serve(env):
            tab = Browser(env["H_UI_WEB_BIND"])
            tab.login(self.token)
            self.assertNotIn("model", tab.snapshot()["snapshot"]["effective_actions"])
            tab.change("model", "different", status=409)

    def test_reject_invalid_configuration_and_conflicting_bind(self):
        for name, bad in (
            ("H_UI_WEB_BIND", ["localhost:1", "127.0.0.1:0", "[::]:42", "[::1%lo]:3", "127.0.0.1:01",
                               "0.0.0.0:80", "127.0.0.1:65536", "127.0.0.1:80 ", "127.0.0.2:1"]),
            ("BACKEND_URL", ["https://127.0.0.1:43", self.b.origin, "http://localhost:82", "http://127.0.0.1",
                             self.agent.url + "/v1", self.agent.url + "?", self.agent.url + "#fragment"]),
            ("BACKEND_TOKEN", ["", "a b", self.token]),
            ("H_UI_WEB_LAUNCH_TOKEN", ["bad", "A"*42 + "B"]),
        ):
            for value in bad:
                with self.assertRaises(ValueError):
                    Config.load(dict(self.env, **{name: value}))
        def child(env):
            code = ("import sys,runpy;sys.path.insert(0,sys.argv[1]);"
                    "runpy.run_module('h_ui.surfaces.web',run_name='__main__')")
            return subprocess.run([sys.executable, "-I", "-c", code, str(ROOT)], capture_output=True,
                                  cwd=self.env["XDG_STATE_HOME"], env=env, timeout=7)
        for env, status in (({}, 2), (dict(self.env, BACKEND_TOKEN="invalid"), 2), (self.env, 1)):
            proc = child(env)
            self.assertEqual(proc.returncode, status)
            self.assertFalse(proc.stdout)
            self.assertEqual(proc.stderr, b"Web UI port in use.\n" if status == 1 else b"")

    def test_restart_after_server_closes_first(self):
        env = dict(self.env, H_UI_WEB_BIND=bind())
        with serve(env) as first:
            self.assertTrue(first.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR))
            if hasattr(socket, "SO_REUSEPORT"):
                self.assertFalse(first.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT))
            # Read through EOF so TIME_WAIT belongs to the server port.
            with socket.create_connection(first.server_address, timeout=3) as client:
                client.sendall(f"GET / HTTP/1.1\r\nHost: {env['H_UI_WEB_BIND']}\r\n\r\n".encode())
                self.assertIn(b"200 OK", client.recv(4096))
                while client.recv(4096):
                    pass
        with serve(env):
            tab = Browser(env["H_UI_WEB_BIND"])
            tab.login(self.token)
            self.assertEqual(tab.snapshot()["snapshot"]["startup_session"], "research")

    def test_ipv6_literal_if_available(self):
        try:
            env = environment(self.env["XDG_STATE_HOME"], self.agent.url, BACKEND_TOKEN, "::1")
        except OSError:
            self.skipTest("IPv6 loopback unavailable")
        with serve(env) as server:
            tab = Browser(env["H_UI_WEB_BIND"])
            tab.login(env["H_UI_WEB_LAUNCH_TOKEN"])
            self.assertEqual(tab.snapshot()["snapshot"]["startup_session"], "research")
            self.assertTrue(server.socket.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY))


@unittest.skipUnless(os.environ.get("H_UI_AGENT_SOURCE"), "set H_UI_AGENT_SOURCE to the local 6507f4a checkout")
class ScriptedWeb(unittest.TestCase):
    def test_gateway_all_four_providers_history_recall_and_usage(self):
        with scripted_agent() as agent, tempfile.TemporaryDirectory() as work:
            env = environment(work, agent.url, agent.token)
            with serve(env):
                b = Browser(env["H_UI_WEB_BIND"])
                b.login(env["H_UI_WEB_LAUNCH_TOKEN"])
                with b.stream(b.snapshot()["cursor"]) as stream:
                    for i, provider in enumerate(("claude", "codex", "grok", "agy")):
                        snap = b.change("cli", provider)["snapshot"]
                        self.assertIsNone(snap["tuning"]["model"])
                        self.assertIsNone(snap["tuning"]["effort"])
                        self.assertEqual(snap["startup_session"], "research")
                        self.assertEqual(snap["tuning"]["history_turns"], 0 if i else None)
                        b.change("model", "qa-model")
                        b.change("effort", "" if not i else "low")
                        b.change("memory", 0)
                        tid = b.send(f"question {i}")["turn_id"]
                        events = until(stream)
                        self.assertEqual(sum(name == "TurnAccepted" for _, name, _ in events), 1)
                        self.assertEqual(events[-1][2]["turn_id"], tid)
                        self.assertEqual(events[-1][2]["final_text"], "answer-" + provider)
                        until(stream, "StateChanged")
                calls = [json.loads(row) for row in (agent.home / "calls").read_text().splitlines()]
                self.assertEqual(len(calls), 4)
                for i, (cli, argv, prompt) in enumerate(calls):
                    self.assertIn("qa-model", argv)
                    if i:
                        self.assertRegex(" ".join(argv), r"\blow\b")
                        self.assertNotIn(f"question {i-1}", prompt)
                    else:
                        self.assertNotRegex(" ".join(argv), r"\blow\b")
                usage = b.call(BASE+"usage")
                self.assertEqual(usage["session_totals_by_provider"]["codex"]["input_tokens"], 11)
                self.assertEqual(usage, b.call(BASE+"usage"))
                page = b.call(BASE+"history?limit=2")
                self.assertEqual([r["prompt"] for r in page["exchanges"]], ["question 2", "question 3"])
                from urllib.parse import quote
                older = b.call(BASE+"history?limit=2&before="+quote(page["next_cursor"], safe=""))
                self.assertEqual([r["prompt"] for r in older["exchanges"]], ["question 0", "question 1"])

    def test_product_shutdown_with_held_turn_and_stream(self):
        with scripted_agent() as agent, tempfile.TemporaryDirectory() as work:
            # The scripted recorder blocks opening its output until cancellation.
            os.mkfifo(agent.home / "calls", 0o600)
            env = environment(work, agent.url, agent.token)
            code = ("import sys,runpy;sys.path.insert(0,sys.argv[1]);"
                    "runpy.run_module('h_ui.surfaces.web',run_name='__main__')")
            with subprocess.Popen([sys.executable, "-I", "-c", code, str(ROOT)], cwd=work, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                try:
                    self.assertTrue(select.select([proc.stdout], [], [], 8)[0])
                    self.assertEqual(proc.stdout.readline(), b"READY\n")
                    b = Browser(env["H_UI_WEB_BIND"])
                    b.login(env["H_UI_WEB_LAUNCH_TOKEN"])
                    with b.stream(b.snapshot()["cursor"]) as stream:
                        b.send("private shutdown marker")
                        until(stream, "TurnAccepted")
                        self.assertTrue(b.snapshot()["snapshot"]["active_turn_id"])
                        state, = (Path(work) / "h-ui/web").glob("*.json")
                        ref = json.loads(state.read_bytes())["pending"]
                        proc.terminate()
                        self.assertEqual(proc.wait(timeout=5), 0)
                        stream.read()
                        self.assertFalse(proc.stderr.read() or proc.stdout.read())
                        adapter = core.Adapter(agent.url, agent.token)
                        event = adapter.lookup(ref["run_id"], ref["provider"])
                        self.assertEqual(event["type"], "run.cancelled")
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait(timeout=6)
