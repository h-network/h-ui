"""Real loopback HTTP tests for TelegramApi transport, polling, abort, and UTF-16 splitting."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from email.parser import BytesParser
from email.policy import default
import json
import socket
import threading
import time
import unittest

from h_ui.surfaces.telegram.api import (
    ALLOWED_UPDATE_TYPES,
    TelegramApi,
    TelegramError,
    chunks,
    fit_head,
    fit_tail,
    poll,
    sanitize_utf8,
    scrub_bot_token,
    utf16_len,
)

FAKE_TOKEN = "123456:TEST_BOT_TOKEN_SECRET"


class _LoopbackTelegramServer:
    """Real loopback HTTP server implementing Telegram Bot API JSON responses."""

    def __init__(self, handler_fn):
        self.calls: list[tuple[str, dict]] = []
        self._lock = threading.Lock()
        self._handler_fn = handler_fn

        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format, *_args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                if self.headers.get_content_maintype() == "multipart":
                    mail = b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + raw
                    body = {part.get_param("name", header="Content-Disposition"): part
                            for part in BytesParser(policy=default).parsebytes(mail).iter_parts()}
                else:
                    body = json.loads(raw.decode("utf-8"))
                prefix = f"/bot{FAKE_TOKEN}/"
                assert self.path.startswith(prefix), f"unexpected path {self.path}"
                method = self.path[len(prefix) :]
                with outer._lock:
                    outer.calls.append((method, body))
                status, payload = outer._handler_fn(method, body)
                if payload is None:
                    # Simulate abrupt socket drop (ambiguous network error).
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    self.connection.close()
                    return
                encoded = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                try:
                    self.wfile.write(encoded)
                except OSError:
                    pass

        class QuietServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                return

        self._server = QuietServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


class TelegramApiTests(unittest.TestCase):
    def test_send_voice_multipart_no_ambiguous_retry(self):
        server = _LoopbackTelegramServer(lambda *args: (500, None))
        self.addCleanup(server.close)
        api = TelegramApi(FAKE_TOKEN, threading.Event(), api_base=server.url)
        data = b"OggS---OpusHead\x00\xff"
        with self.assertRaises(TelegramError):
            api.send_voice(42, data)
        self.assertEqual(len(server.calls), 1)
        method, parts = server.calls[0]
        self.assertEqual(method, "sendVoice")
        self.assertEqual(parts["chat_id"].get_content(), "42")
        self.assertEqual(parts["voice"].get_content_type(), "audio/ogg")
        self.assertEqual(parts["voice"].get_payload(decode=True), data)


    def test_url_and_token_validation_and_redaction(self):
        stop = threading.Event()
        with self.assertRaises(ValueError):
            TelegramApi("bad-token", stop)
        with self.assertRaises(ValueError):
            TelegramApi(FAKE_TOKEN, stop, api_base="http://api.telegram.org")
        with self.assertRaises(ValueError):
            TelegramApi(FAKE_TOKEN, stop, api_base="https://user:pass@api.telegram.org")
        scrubbed = scrub_bot_token(f"https://api.telegram.org/bot{FAKE_TOKEN}/sendMessage {FAKE_TOKEN}", FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, scrubbed)
        self.assertIn("/bot<redacted>", scrubbed)
        # api_base=None falls back defensively to the Telegram HTTPS default without network I/O.
        default_api = TelegramApi(FAKE_TOKEN, stop, api_base=None)
        self.assertEqual(default_api.api_base, "https://api.telegram.org")
        self.assertEqual((default_api._scheme, default_api._host, default_api._port), ("https", "api.telegram.org", 443))

    def test_429_split_retry_policy_and_not_modified_and_no_ambiguous_retry(self):
        attempts = {"send": 0, "edit_live": 0, "drop": 0}

        def handle(method, body):
            if method == "sendMessage" and body["text"] == "final-429":
                attempts["send"] += 1
                if attempts["send"] == 1:
                    return 429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 1}}
                return 200, {"ok": True, "result": {"message_id": 7}}
            if method == "editMessageText" and body["text"] == "live-429":
                attempts["edit_live"] += 1
                return 429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 5}}
            if method == "editMessageText" and body["text"] == "same":
                return 400, {"ok": False, "error_code": 400, "description": "Bad Request: message is not modified"}
            if method == "editMessageText" and body["text"] == "other-400":
                return 400, {"ok": False, "error_code": 400, "description": "Bad Request: message can't be edited"}
            if method == "sendMessage" and body["text"] == "drop":
                attempts["drop"] += 1
                return 200, None
            return 200, {"ok": True, "result": True}

        srv = _LoopbackTelegramServer(handle)
        self.addCleanup(srv.close)
        stop = threading.Event()
        waits: list[float] = []
        stop.wait = lambda delay=None: (waits.append(delay) or False)
        api = TelegramApi(FAKE_TOKEN, stop, api_base=srv.url)

        # Final sendMessage retries explicit 429 once using stop.wait.
        res = api.send_message(11, "final-429", retry=True)
        self.assertEqual(res["message_id"], 7)
        self.assertEqual(attempts["send"], 2)
        self.assertEqual(waits, [1])

        # Live edit with retry=False raises 429 immediately without sleeping or replaying.
        waits.clear()
        with self.assertRaises(TelegramError) as ctx:
            api.edit_message_text(11, 7, "live-429", retry=False)
        self.assertEqual(ctx.exception.code, 429)
        self.assertEqual(ctx.exception.retry_after, 5)
        self.assertEqual(attempts["edit_live"], 1)
        self.assertEqual(waits, [])

        # "message is not modified" returns {} cleanly; other 400 raises.
        self.assertEqual(api.edit_message_text(11, 7, "same", retry=False), {})
        with self.assertRaises(TelegramError) as err400:
            api.edit_message_text(11, 7, "other-400", retry=False)
        self.assertEqual(err400.exception.code, 400)

        # Ambiguous network drop never retries and never leaks token in exception.
        with self.assertRaises(TelegramError) as drop_ctx:
            api.send_message(11, "drop", retry=True)
        self.assertEqual(attempts["drop"], 1)
        self.assertNotIn(FAKE_TOKEN, str(drop_ctx.exception))
        self.assertIsNone(drop_ctx.exception.__cause__)

    def test_abort_poll_interrupts_held_long_poll_quickly(self):
        in_poll = threading.Event()
        release = threading.Event()

        def handle(method, _body):
            if method == "getUpdates":
                in_poll.set()
                release.wait(timeout=10.0)
                return 200, {"ok": True, "result": []}
            return 200, {"ok": True, "result": True}

        srv = _LoopbackTelegramServer(handle)
        self.addCleanup(lambda: (release.set(), srv.close()))
        stop = threading.Event()
        api = TelegramApi(FAKE_TOKEN, stop, api_base=srv.url)
        done = threading.Event()

        def worker():
            try:
                api.get_updates(offset=0, timeout=25)
            finally:
                done.set()

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        self.assertTrue(in_poll.wait(timeout=2.0))
        t0 = time.monotonic()
        stop.set()
        api.abort_poll()
        self.assertTrue(done.wait(timeout=1.0))
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_poll_registers_commands_asserts_allowed_updates_and_advances_offset(self):
        batches = [
            [{"update_id": 10, "message": {"text": "a"}}, {"update_id": 11, "message": {"text": "b"}}],
            [{"update_id": 11, "message": {"text": "dup"}}, {"update_id": 12, "message": {"text": "c"}}],
        ]
        seen_updates: list[int] = []
        stop = threading.Event()

        def handle(method, body):
            if method == "setMyCommands":
                return 200, {"ok": True, "result": True}
            if method == "getUpdates":
                self.assertEqual(tuple(body["allowed_updates"]), ALLOWED_UPDATE_TYPES)
                if batches:
                    return 200, {"ok": True, "result": batches.pop(0)}
                stop.set()
                return 200, {"ok": True, "result": []}
            return 200, {"ok": True, "result": True}

        srv = _LoopbackTelegramServer(handle)
        self.addCleanup(srv.close)
        api = TelegramApi(FAKE_TOKEN, stop, api_base=srv.url)
        poll(api, lambda u: seen_updates.append(u["update_id"]), stop, commands=[{"command": "start", "description": "Start"}], poll_timeout=1)
        self.assertEqual(seen_updates, [10, 11, 12])
        self.assertEqual(srv.calls[0][0], "setMyCommands")

    def test_utf16_splitting_and_surrogate_sanitization(self):
        self.assertEqual(sanitize_utf8({"a": "ok\ud800end"}), {"a": "ok\ufffdend"})
        self.assertEqual(utf16_len("😀"), 2)
        self.assertEqual(fit_head("a😀b", 2), "a")
        self.assertEqual(fit_tail("a😀b", 2), "b")

        text = "para1 " * 100 + "\n\n" + "😀" * 2001 + "\nline2 word " * 50
        parts = list(chunks(text, limit=4000))
        self.assertEqual("".join(parts), text)
        for part in parts:
            self.assertLessEqual(utf16_len(part), 4000)

        with self.assertRaises(ValueError):
            list(chunks("hi", limit=1))

    def test_file_download_and_send_document_no_retry_and_redaction(self):
        from tools.demo_telegram_fixed import LoopbackBotApiServer

        bot = LoopbackBotApiServer(FAKE_TOKEN)
        self.addCleanup(bot.close)
        bot.files["f-ok"] = ("docs/hello.txt", b"hello-bytes")
        bot.files["f-big"] = ("docs/big.bin", b"X" * 2048)
        api = TelegramApi(FAKE_TOKEN, threading.Event(), api_base=bot.url)

        meta = api.get_file("f-ok")
        self.assertEqual(meta["file_path"], "docs/hello.txt")
        self.assertEqual(api.download_file(meta["file_path"], max_bytes=1024), b"hello-bytes")

        for length in ("invalid", "-1", "25"):
            bot.download_lengths["f-ok"] = length
            with self.subTest(length=length), self.assertRaises(TelegramError):
                api.download_file(meta["file_path"], max_bytes=1024)

        # Oversize file aborts cleanly without returning bytes.
        with self.assertRaises(ValueError):
            api.download_file("docs/big.bin", max_bytes=512)

        # Path traversal rejected locally.
        with self.assertRaises(ValueError):
            api.download_file("../secret", max_bytes=512)

        # Missing file raises redacted TelegramError without token.
        with self.assertRaises(TelegramError) as err:
            api.download_file("docs/missing.txt", max_bytes=512)
        self.assertNotIn(FAKE_TOKEN, str(err.exception))

        # send_document uploads once and never retries on 429 or 500.
        res = api.send_document(42, "hello.txt", b"hello-bytes", mime_type="text/plain", caption="from alice")
        self.assertIn("message_id", res)
        bot.fail_method["sendDocument"] = (429, "rate limited")
        before = sum(1 for c in bot.calls if c[0] == "sendDocument")
        with self.assertRaises(TelegramError):
            api.send_document(42, "hello.txt", b"hello-bytes")
        self.assertEqual(sum(1 for c in bot.calls if c[0] == "sendDocument"), before + 1)


if __name__ == "__main__":
    unittest.main()
