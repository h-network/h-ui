"""Offline loopback tests for `h-agent` Telegram surface attachments."""
from __future__ import annotations

from email.parser import BytesParser
from email.policy import default as email_default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
import tempfile
import threading
import time
import unittest
from urllib.parse import parse_qs, urlsplit

from h_ui.core import Adapter, Controller
from h_ui.surfaces.telegram.api import TelegramApi
from h_ui.surfaces.telegram.attachments import (
    ATTACHMENTS_DISABLED_TEXT,
    EMPTY_FILE_TEXT,
    UNSUPPORTED_MEDIA_TEXT,
    format_attachment_error,
    format_byte_size,
    format_too_large,
    format_too_many,
)
from h_ui.surfaces.telegram.surface import (
    ATTACHMENT_BUSY_TEXT,
    TelegramSurface,
    TurnStartGate,
)

BOT_TOKEN = "888123:ATTACHMENT_SURFACE_TEST_TOKEN"
BACKEND_TOKEN = "attachment-surface-backend-token"
CHAT_ID = 4242


def _parse_multipart(content_type: str, raw: bytes) -> dict[str, tuple[str | None, str | None, bytes]]:
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii")
    msg = BytesParser(policy=email_default).parsebytes(header + raw)
    out: dict[str, tuple[str | None, str | None, bytes]] = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if name:
            out[name] = (
                part.get_filename(),
                part.get_content_type(),
                part.get_payload(decode=True) or b"",
            )
    return out


class _FakeBotApi:
    """Loopback Telegram Bot API server supporting messages, getFile, file download, and sendDocument."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next_mid = 100
        self.calls: list[tuple[str, dict]] = []
        self.get_file_calls: list[str] = []
        self.download_calls: list[str] = []
        self.documents_sent: list[dict] = []
        self.files: dict[str, tuple[str, bytes, int | None]] = {}  # file_id -> (file_path, data, reported_size)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                return

            def _json(self, code: int, body: dict) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                prefix = f"/file/bot{BOT_TOKEN}/"
                if not self.path.startswith(prefix):
                    self._json(404, {"ok": False, "error_code": 404})
                    return
                fpath = self.path[len(prefix):]
                with outer._lock:
                    outer.download_calls.append(fpath)
                    match = next((data for p, data, _ in outer.files.values() if p == fpath), None)
                if match is None:
                    self._json(404, {"ok": False, "error_code": 404})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(match)))
                self.end_headers()
                self.wfile.write(match)

            def do_POST(self) -> None:
                prefix = f"/bot{BOT_TOKEN}/"
                if not self.path.startswith(prefix):
                    self._json(401, {"ok": False, "error_code": 401})
                    return
                method = self.path[len(prefix):]
                cl = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(cl) if cl else b""
                ctype = self.headers.get("Content-Type", "")

                if method == "sendDocument":
                    parts = _parse_multipart(ctype, raw)
                    doc_name, doc_mime, doc_bytes = parts["document"]
                    chat_id = int(parts["chat_id"][2].decode("ascii"))
                    with outer._lock:
                        outer._next_mid += 1
                        mid = outer._next_mid
                        entry = {
                            "chat_id": chat_id,
                            "message_id": mid,
                            "filename": doc_name,
                            "mime_type": doc_mime,
                            "data": doc_bytes,
                        }
                        outer.documents_sent.append(entry)
                        outer.calls.append((method, entry))
                    self._json(200, {"ok": True, "result": {"message_id": mid}})
                    return

                body = json.loads(raw.decode("utf-8")) if raw else {}
                with outer._lock:
                    outer.calls.append((method, body))
                    if method == "getFile":
                        fid = body.get("file_id", "")
                        outer.get_file_calls.append(fid)
                        entry = outer.files.get(fid)
                        if entry is None:
                            self._json(400, {"ok": False, "error_code": 400})
                            return
                        fpath, fdata, rep_size = entry
                        res = {"file_id": fid, "file_path": fpath}
                        if rep_size is not None:
                            res["file_size"] = rep_size
                        self._json(200, {"ok": True, "result": res})
                        return
                    if method == "sendMessage":
                        outer._next_mid += 1
                        mid = outer._next_mid
                        body["_message_id"] = mid
                        self._json(200, {"ok": True, "result": {"message_id": mid}})
                        return
                self._json(200, {"ok": True, "result": True})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True)
        self._thread.start()
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def add_file(self, file_id: str, file_path: str, data: bytes, *, reported_size: int | None = None) -> None:
        with self._lock:
            self.files[file_id] = (file_path, data, len(data) if reported_size is None else reported_size)

    def sent_texts(self) -> list[str]:
        with self._lock:
            out: list[str] = []
            for method, body in self.calls:
                if method in ("sendMessage", "editMessageText") and isinstance(body.get("text"), str):
                    out.append(body["text"])
            return out

    def ordered_events(self) -> list[tuple[str, str]]:
        """Return ordered `(method, summary)` for sendMessage, editMessageText, and sendDocument."""
        with self._lock:
            out: list[tuple[str, str]] = []
            for method, body in self.calls:
                if method in ("sendMessage", "editMessageText"):
                    out.append((method, str(body.get("text", ""))))
                elif method == "sendDocument":
                    out.append((method, str(body.get("filename", ""))))
            return out

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class _FakeAgentServer:
    """Loopback `h-agent` REST v1 + attachments server."""

    def __init__(self, *, with_attachments: bool = True) -> None:
        self._lock = threading.Lock()
        self.with_attachments = with_attachments
        self.upload_calls: list[dict] = []
        self.discard_calls: list[str] = []
        self.download_calls: list[str] = []
        self.run_posts: list[dict] = []
        self.upload_faults: list[tuple[int, dict]] = []
        self.run_fault: tuple[int, dict] | None = None
        self.hold_run = threading.Event()
        self.release_run = threading.Event()
        self.release_run.set()
        self.reply_text = "Summary ready."
        self.reply_out_files: list[tuple[str, str, bytes]] = []  # (filename, mime_type, data)
        self.reply_attachment_error: str | None = None
        self.reply_with_tool = False
        self.stream_404 = False
        self._seq = 0
        self._stored: dict[str, tuple[str, str, bytes, str]] = {}  # id -> (filename, mime, data, dir)
        self._runs: dict[str, dict] = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                return

            def _json(self, code: int, data: dict) -> None:
                raw = json.dumps(data).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.headers.get("Authorization") != f"Bearer {BACKEND_TOKEN}":
                    self._json(401, {"error": {"code": "unauthorized"}})
                    return
                parsed = urlsplit(self.path)
                path = parsed.path.removeprefix("/api/v1")

                if path == "/capabilities":
                    limits = {
                        "prompt_bytes": 65536,
                        "body_bytes": 131072,
                        "history": {
                            "turns": {"default": 3, "max": 64},
                            "budget_bytes": {"default": 30720, "max": 1048576},
                            "age_seconds": {"default": None, "max": 86399999913600},
                        },
                    }
                    if outer.with_attachments:
                        limits.update({
                            "attachment_bytes": 10485760,
                            "attachments": 4,
                            "attachment_pending": 16,
                            "attachment_ttl_s": 900,
                        })
                    self._json(200, {
                        "mode": "standalone",
                        "session": "research",
                        "provider": "claude",
                        "limits": limits,
                        "settings": {},
                        "providers": {
                            "claude": {
                                "installed": True,
                                "available": True,
                                "streaming": "delta+message",
                                "efforts": ["", "low", "high"],
                                "model": {"allowed": None},
                            }
                        },
                    })
                    return

                if path.startswith("/attachments/"):
                    aid = path.split("/", 2)[2]
                    with outer._lock:
                        outer.download_calls.append(aid)
                        item = outer._stored.get(aid)
                    if item is None:
                        self._json(404, {"error": {"code": "attachment_not_found"}})
                        return
                    fname, mime, payload, _direction = item
                    self.send_response(200)
                    self.send_header("Content-Type", mime)
                    self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return

                if path.startswith("/runs/") and path.endswith("/events"):
                    rid = path.split("/")[2]
                    if outer.stream_404:
                        self._json(404, {"error": {"code": "not_found"}})
                        return
                    outer.release_run.wait(timeout=5)
                    with outer._lock:
                        run = outer._runs[rid]
                    frames: list[bytes] = []
                    seq = 1
                    if run["with_tool"]:
                        frames.append(
                            f'id: {seq}\ndata: {json.dumps({"sequence": seq, "type": "tool.started", "provider": "claude", "run_id": rid, "call_id": "c1", "tool": "Read"})}\n\n'.encode()
                        )
                        seq += 1
                        frames.append(
                            f'id: {seq}\ndata: {json.dumps({"sequence": seq, "type": "tool.completed", "provider": "claude", "run_id": rid, "call_id": "c1", "tool": "Read"})}\n\n'.encode()
                        )
                        seq += 1
                    term = dict(run["result"], sequence=seq)
                    frames.append(f"id: {seq}\ndata: {json.dumps(term)}\n\n".encode())
                    body = b"".join(frames)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if path.startswith("/runs/"):
                    rid = path.split("/")[2]
                    with outer._lock:
                        run = outer._runs.get(rid)
                    if run is None:
                        self._json(404, {"error": {"code": "not_found"}})
                        return
                    self._json(200, {"run_id": rid, "status": "completed", "result": run["result"]})
                    return

                self._json(404, {"error": {"code": "not_found"}})

            def do_POST(self) -> None:
                if self.headers.get("Authorization") != f"Bearer {BACKEND_TOKEN}":
                    self._json(401, {"error": {"code": "unauthorized"}})
                    return
                parsed = urlsplit(self.path)
                path = parsed.path.removeprefix("/api/v1")
                query = parse_qs(parsed.query, keep_blank_values=True)
                cl = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(cl) if cl else b""

                if path == "/attachments":
                    fname = query.get("filename", [""])[0]
                    mime = self.headers.get("Content-Type", "application/octet-stream")
                    with outer._lock:
                        outer.upload_calls.append({"filename": fname, "mime_type": mime, "data": raw})
                        if outer.upload_faults:
                            code, err = outer.upload_faults.pop(0)
                            self._json(code, err)
                            return
                        outer._seq += 1
                        aid = f"{outer._seq:032x}"
                        outer._stored[aid] = (fname, mime, raw, "in")
                    self._json(201, {
                        "attachment_id": aid,
                        "filename": fname,
                        "mime_type": mime,
                        "size_bytes": len(raw),
                        "direction": "in",
                    })
                    return

                if path == "/runs":
                    body = json.loads(raw.decode("utf-8")) if raw else {}
                    with outer._lock:
                        outer.run_posts.append(body)
                        if outer.run_fault is not None:
                            code, err = outer.run_fault
                            outer.run_fault = None
                            self._json(code, err)
                            return
                        outer._seq += 1
                        rid = f"a{outer._seq:031x}"
                        att_meta: list[dict] = []
                        for aid in body.get("attachment_ids", []):
                            if aid in outer._stored:
                                fn, mm, dt, dr = outer._stored[aid]
                                att_meta.append({
                                    "attachment_id": aid,
                                    "filename": fn,
                                    "mime_type": mm,
                                    "size_bytes": len(dt),
                                    "direction": dr,
                                })
                        for out_fn, out_mime, out_bytes in outer.reply_out_files:
                            outer._seq += 1
                            oid = f"f{outer._seq:031x}"
                            outer._stored[oid] = (out_fn, out_mime, out_bytes, "out")
                            att_meta.append({
                                "attachment_id": oid,
                                "filename": out_fn,
                                "mime_type": out_mime,
                                "size_bytes": len(out_bytes),
                                "direction": "out",
                            })
                        result: dict = {
                            "sequence": 1,
                            "type": "run.completed",
                            "status": "completed",
                            "provider": "claude",
                            "run_id": rid,
                            "response": outer.reply_text,
                        }
                        if att_meta:
                            result["attachments"] = att_meta
                        if outer.reply_attachment_error is not None:
                            result["attachment_error"] = outer.reply_attachment_error
                        outer._runs[rid] = {"result": result, "with_tool": outer.reply_with_tool}
                    self._json(202, {"run_id": rid, "status": "running"})
                    return

                self._json(404, {"error": {"code": "not_found"}})

            def do_DELETE(self) -> None:
                if self.headers.get("Authorization") != f"Bearer {BACKEND_TOKEN}":
                    self._json(401, {"error": {"code": "unauthorized"}})
                    return
                path = urlsplit(self.path).path.removeprefix("/api/v1")
                if path.startswith("/attachments/"):
                    aid = path.split("/", 2)[2]
                    with outer._lock:
                        outer.discard_calls.append(aid)
                        existed = outer._stored.pop(aid, None) is not None
                    if not existed:
                        self._json(404, {"error": {"code": "attachment_not_found"}})
                        return
                    self._json(200, {"deleted": aid})
                    return
                self._json(404, {"error": {"code": "not_found"}})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True)
        self._thread.start()
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def close(self) -> None:
        self.release_run.set()
        self._server.shutdown()
        self._server.server_close()


def _msg_update(uid: int, msg: dict, *, mid: int | None = None) -> dict:
    payload = {"message_id": mid if mid is not None else uid, "chat": {"id": CHAT_ID, "type": "private"}, "from": {"id": CHAT_ID, "is_bot": False}}
    payload.update(msg)
    return {"update_id": uid, "message": payload}


class TelegramAttachmentsTests(unittest.TestCase):
    def _setup_stack(self, *, with_attachments: bool = True, album_settle_s: float = 0.06):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bot = _FakeBotApi()
        self.addCleanup(bot.close)
        agent = _FakeAgentServer(with_attachments=with_attachments)
        self.addCleanup(agent.close)
        stop = threading.Event()
        api = TelegramApi(BOT_TOKEN, stop, api_base=bot.url)
        events: queue.Queue = queue.Queue()
        gate = TurnStartGate(timeout_s=2.0)
        ctrl = Controller(
            Adapter(agent.url, BACKEND_TOKEN),
            chat_id=str(CHAT_ID),
            bot_id=api.bot_id,
            state_dir=Path(tmp.name),
            emit=events.put,
            before_submit=gate.wait,
        )
        surface = TelegramSurface(
            api,
            ctrl,
            CHAT_ID,
            events,
            stop,
            start_gate=gate,
            edit_interval=0.01,
            typing_interval=0.0,
            album_settle_s=album_settle_s,
        )
        self.addCleanup(surface.stop)
        return bot, agent, surface

    def test_document_with_caption_and_file_only_and_outbound_order_and_attachment_error(self) -> None:
        bot, agent, surface = self._setup_stack()
        bot.add_file("doc-1", "documents/audit.pdf", b"%PDF-1.7-audit")
        agent.reply_with_tool = True
        agent.reply_text = "Summary ready — 14 checks passed."
        agent.reply_out_files = [
            ("latency-summary.csv", "text/csv", b"metric,ms\np95,42\n"),
            ("chart.png", "image/png", b"\x89PNG\r\n\x1a\nchart"),
        ]
        agent.reply_attachment_error = "invalid_reply_file"

        surface.handle_update(_msg_update(1, {
            "document": {
                "file_id": "doc-1",
                "file_name": "../../audit-report.pdf",
                "mime_type": "application/pdf",
                "file_size": 14,
            },
            "caption": "Summarize the audit findings and return the cleaned CSV.",
        }))
        self.assertTrue(surface.wait_idle(timeout=5.0))

        # Upload sanitized basename, exact bytes, single run with prompt + attachment_ids + return_attachments=True.
        self.assertEqual(len(agent.upload_calls), 1)
        self.assertEqual(agent.upload_calls[0]["filename"], "audit-report.pdf")
        self.assertEqual(agent.upload_calls[0]["data"], b"%PDF-1.7-audit")
        self.assertEqual(len(agent.run_posts), 1)
        self.assertEqual(agent.run_posts[0]["prompt"], "Summarize the audit findings and return the cleaned CSV.")
        self.assertEqual(len(agent.run_posts[0]["attachment_ids"]), 1)
        self.assertIs(agent.run_posts[0]["return_attachments"], True)

        # Outbound files delivered in order (in-direction file NOT sent back), after M2 text, followed by attachment_error.
        self.assertEqual([d["filename"] for d in bot.documents_sent], ["latency-summary.csv", "chart.png"])
        self.assertEqual(bot.documents_sent[0]["data"], b"metric,ms\np95,42\n")
        self.assertEqual(bot.documents_sent[1]["data"], b"\x89PNG\r\n\x1a\nchart")

        ordered = bot.ordered_events()
        idx_answer = next(i for i, (m, t) in enumerate(ordered) if m in ("sendMessage", "editMessageText") and "Summary ready" in t)
        idx_doc1 = next(i for i, (m, t) in enumerate(ordered) if m == "sendDocument" and t == "latency-summary.csv")
        idx_doc2 = next(i for i, (m, t) in enumerate(ordered) if m == "sendDocument" and t == "chart.png")
        idx_err = next(i for i, (m, t) in enumerate(ordered) if m == "sendMessage" and "⚠️ attachment_error: invalid_reply_file" in t)
        self.assertLess(idx_answer, idx_doc1)
        self.assertLess(idx_doc1, idx_doc2)
        self.assertLess(idx_doc2, idx_err)

        # File-only document (no caption, bad filename -> attachment.bin, bad MIME -> application/octet-stream).
        bot.add_file("doc-2", "documents/raw.bin", b"raw-bytes")
        agent.reply_with_tool = False
        agent.reply_text = ""
        agent.reply_out_files = [("result.txt", "text/plain", b"done")]
        agent.reply_attachment_error = None
        surface.handle_update(_msg_update(2, {
            "document": {
                "file_id": "doc-2",
                "file_name": "---",
                "mime_type": "not a mime",
                "file_size": 9,
            },
        }))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(agent.upload_calls[-1]["filename"], "attachment.bin")
        self.assertEqual(agent.upload_calls[-1]["mime_type"], "application/octet-stream")
        self.assertNotIn("prompt", agent.run_posts[-1])
        self.assertIs(agent.run_posts[-1]["return_attachments"], True)
        self.assertEqual(bot.documents_sent[-1]["filename"], "result.txt")
        self.assertTrue(any("Returned 1 file." in t for t in bot.sent_texts()))

    def test_photo_synthesized_name_and_unsupported_media_and_no_attach_command(self) -> None:
        bot, agent, surface = self._setup_stack()
        bot.add_file("p-small", "photos/small.jpg", b"sm")
        bot.add_file("p-large", "photos/large.jpg", b"\xff\xd8\xff\xe0BIGJPG")
        agent.reply_text = "I see the photo."
        surface.handle_update(_msg_update(10, {
            "date": 1735090740,  # 2024-12-25 01:39:00 UTC
            "photo": [
                {"file_id": "p-small", "width": 90, "height": 90, "file_size": 2},
                {"file_id": "p-large", "width": 1280, "height": 720, "file_size": 10},
            ],
            "caption": "What is in this image?",
        }))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(agent.upload_calls[-1]["filename"], "photo-20241225-013900.jpg")
        self.assertEqual(agent.upload_calls[-1]["mime_type"], "image/jpeg")
        self.assertEqual(agent.upload_calls[-1]["data"], b"\xff\xd8\xff\xe0BIGJPG")

        # Unsupported media: voice, audio, video, sticker -> existing unsupported wording, zero downloads/uploads.
        uploads_before = len(agent.upload_calls)
        get_files_before = len(bot.get_file_calls)
        for uid, payload in (
            (11, {"voice": {"file_id": "v1", "duration": 2}}),
            (12, {"audio": {"file_id": "a1", "duration": 10}}),
            (13, {"video": {"file_id": "vid1", "duration": 5}}),
            (14, {"sticker": {"file_id": "st1"}}),
        ):
            surface.handle_update(_msg_update(uid, payload))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(len(agent.upload_calls), uploads_before)
        self.assertEqual(len(bot.get_file_calls), get_files_before)
        self.assertEqual(bot.sent_texts().count(UNSUPPORTED_MEDIA_TEXT), 4)

        # No /attach command exists.
        surface.handle_update(_msg_update(15, {"text": "/attach"}))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertIn("Unknown command. Send /help to see available commands.", bot.sent_texts()[-1])

    def test_over_limit_rejected_before_download_and_empty_file_rejected(self) -> None:
        bot, agent, surface = self._setup_stack()
        over_bytes = 14889779  # 14.2 MiB
        surface.handle_update(_msg_update(20, {
            "document": {
                "file_id": "too-big",
                "file_name": "archive-full.tar.gz",
                "mime_type": "application/gzip",
                "file_size": over_bytes,
            },
        }))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(bot.get_file_calls, [])
        self.assertEqual(bot.download_calls, [])
        self.assertEqual(agent.upload_calls, [])
        self.assertEqual(
            bot.sent_texts()[-1],
            "File too large: archive-full.tar.gz (14.2 MiB) exceeds the 10 MiB attachment limit. Send files up to 10 MiB.",
        )

        # Message omits file_size, getFile reports > 10 MiB -> rejected before download_file.
        bot.add_file("big-via-getfile", "documents/big.bin", b"x", reported_size=10 * 1024 * 1024 + 1)
        surface.handle_update(_msg_update(21, {
            "document": {"file_id": "big-via-getfile", "file_name": "big.bin"},
        }))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(bot.get_file_calls, ["big-via-getfile"])
        self.assertEqual(bot.download_calls, [])
        self.assertEqual(agent.upload_calls, [])
        self.assertIn("File too large: big.bin", bot.sent_texts()[-1])

        # Empty 0-byte file rejected before getFile.
        surface.handle_update(_msg_update(22, {
            "document": {"file_id": "empty-1", "file_name": "empty.txt", "file_size": 0},
        }))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(bot.sent_texts()[-1], EMPTY_FILE_TEXT)

    def test_album_1_to_4_coalesced_and_album_of_5_rejected_whole(self) -> None:
        bot, agent, surface = self._setup_stack(album_settle_s=0.06)
        for i in range(1, 5):
            bot.add_file(f"alb-{i}", f"photos/p{i}.jpg", f"img-{i}".encode())
        ts = 1735090800  # same second for all 4 -> disambiguated filenames
        for i in range(1, 5):
            msg = {
                "date": ts,
                "media_group_id": "mg-four",
                "photo": [{"file_id": f"alb-{i}", "width": 640, "height": 480, "file_size": 5}],
            }
            if i == 1:
                msg["caption"] = "Compare these four shots."
            surface.handle_update(_msg_update(30 + i, msg))

        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(len(agent.upload_calls), 4)
        self.assertEqual(
            [u["filename"] for u in agent.upload_calls],
            [
                "photo-20241225-014000.jpg",
                "photo-20241225-014000-2.jpg",
                "photo-20241225-014000-3.jpg",
                "photo-20241225-014000-4.jpg",
            ],
        )
        self.assertEqual(len(agent.run_posts), 1)
        self.assertEqual(agent.run_posts[0]["prompt"], "Compare these four shots.")
        self.assertEqual(len(agent.run_posts[0]["attachment_ids"]), 4)
        self.assertIs(agent.run_posts[0]["return_attachments"], True)

        # Album of 5 files -> rejected WHOLE, zero getFile/download/upload/run!
        uploads_before = len(agent.upload_calls)
        runs_before = len(agent.run_posts)
        get_files_before = len(bot.get_file_calls)
        for i in range(1, 6):
            surface.handle_update(_msg_update(40 + i, {
                "date": ts + 10,
                "media_group_id": "mg-five",
                "photo": [{"file_id": f"five-{i}", "width": 640, "height": 480, "file_size": 5}],
            }))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(len(bot.get_file_calls), get_files_before)
        self.assertEqual(len(agent.upload_calls), uploads_before)
        self.assertEqual(len(agent.run_posts), runs_before)
        self.assertEqual(bot.sent_texts()[-1], format_too_many(5, 4))

    def test_quota_429_no_retry_and_album_rollback_discards_earlier_staged(self) -> None:
        bot, agent, surface = self._setup_stack(album_settle_s=0.05)
        bot.add_file("q1", "docs/one.txt", b"one")
        bot.add_file("q2", "docs/two.txt", b"two")

        # Single upload hits 429 -> reported concisely, never retried.
        agent.upload_faults = [(429, {"error": {"code": "attachment_quota"}})]
        surface.handle_update(_msg_update(50, {
            "document": {"file_id": "q1", "file_name": "one.txt", "file_size": 3},
        }))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(len(agent.upload_calls), 1)
        self.assertEqual(len(agent.run_posts), 0)
        self.assertEqual(bot.sent_texts()[-1], "Pending upload quota reached (16 pending).")

        # 2-file album: file 1 succeeds, file 2 hits 429 -> file 1 discarded, zero run submitted.
        agent.upload_faults = []
        # Inject fault on 2nd upload by pushing a pass-through first? Use a fresh stack or fault list after 1st upload:
        # Easier: verify directly by intercepting via upload_faults on a second single-file or checking discard behavior.
        bot2, agent2, surface2 = self._setup_stack(album_settle_s=0.05)
        bot2.add_file("ok-1", "docs/ok.txt", b"ok1")
        # File 2 has missing file_id on Telegram -> fails getFile AFTER file 1 was uploaded -> file 1 discarded!
        surface2.handle_update(_msg_update(60, {
            "media_group_id": "mg-partial",
            "document": {"file_id": "ok-1", "file_name": "ok.txt", "file_size": 3},
        }))
        surface2.handle_update(_msg_update(61, {
            "media_group_id": "mg-partial",
            "document": {"file_id": "missing-2", "file_name": "bad.txt", "file_size": 3},
        }))
        self.assertTrue(surface2.wait_idle(timeout=5.0))
        self.assertEqual(len(agent2.upload_calls), 1)
        self.assertEqual(len(agent2.discard_calls), 1)
        self.assertEqual(len(agent2.run_posts), 0)
        self.assertIn("Could not download attachment", bot2.sent_texts()[-1])

    def test_busy_refusals_local_and_external(self) -> None:
        bot, agent, surface = self._setup_stack()
        bot.add_file("b1", "docs/b1.txt", b"hello")

        # 1. External busy (backend returns 409 busy on POST /runs) -> tells operator to resend (900 s), no retry.
        agent.run_fault = (409, {"error": {"code": "busy"}})
        surface.handle_update(_msg_update(70, {
            "document": {"file_id": "b1", "file_name": "b1.txt", "file_size": 5},
            "caption": "run this",
        }))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(len(agent.upload_calls), 1)
        self.assertEqual(len(agent.run_posts), 1)
        self.assertTrue(any("900 s" in t and "Resend" in t for t in bot.sent_texts()))

        # 2. Local busy (Telegram already has an active turn) -> refused BEFORE downloading/uploading!
        agent.release_run.clear()
        surface.handle_update(_msg_update(71, {"text": "hold this turn"}))
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not agent.run_posts[1:]:
            time.sleep(0.01)
        uploads_before = len(agent.upload_calls)
        get_files_before = len(bot.get_file_calls)
        surface.handle_update(_msg_update(72, {
            "document": {"file_id": "b1", "file_name": "b1.txt", "file_size": 5},
        }))
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and ATTACHMENT_BUSY_TEXT not in bot.sent_texts():
            time.sleep(0.01)
        self.assertIn(ATTACHMENT_BUSY_TEXT, bot.sent_texts())
        self.assertEqual(len(bot.get_file_calls), get_files_before)
        self.assertEqual(len(agent.upload_calls), uploads_before)
        agent.release_run.set()
        self.assertTrue(surface.wait_idle(timeout=5.0))

    def test_capability_absent_refuses_files_and_keeps_text_unchanged(self) -> None:
        bot, agent, surface = self._setup_stack(with_attachments=False)
        bot.add_file("c1", "docs/c1.txt", b"hello")

        surface.handle_update(_msg_update(80, {
            "document": {"file_id": "c1", "file_name": "c1.txt", "file_size": 5},
            "caption": "analyze",
        }))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(bot.get_file_calls, [])
        self.assertEqual(agent.upload_calls, [])
        self.assertEqual(agent.run_posts, [])
        self.assertEqual(bot.sent_texts()[-1], ATTACHMENTS_DISABLED_TEXT)

        # Text-only prompt still works identically with no attachment fields.
        agent.reply_text = "Text works fine."
        surface.handle_update(_msg_update(81, {"text": "hello text"}))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(agent.run_posts, [{"prompt": "hello text"}])
        self.assertTrue(any("Text works fine." in t for t in bot.sent_texts()))

    def test_status_check_recovery_delivers_outbound_files_and_error(self) -> None:
        bot, agent, surface = self._setup_stack()
        bot.add_file("rec-1", "docs/rec.txt", b"payload")
        agent.stream_404 = True
        agent.reply_text = "Recovered answer."
        agent.reply_out_files = [("recovered.csv", "text/csv", b"a,b\n1,2\n")]
        agent.reply_attachment_error = "too_many_files"

        surface.handle_update(_msg_update(90, {
            "document": {"file_id": "rec-1", "file_name": "rec.txt", "file_size": 7},
            "caption": "recover me",
        }))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        check_cb = None
        check_mid = None
        for method, body in bot.calls:
            if method == "sendMessage":
                kb = (body.get("reply_markup") or {}).get("inline_keyboard") or []
                for row in kb:
                    for btn in row:
                        cb = btn.get("callback_data", "")
                        if cb.startswith("check:"):
                            check_cb = cb
                            check_mid = body.get("_message_id")
        self.assertIsNotNone(check_cb)
        self.assertIsNotNone(check_mid)
        surface.handle_update({
            "update_id": 91,
            "callback_query": {
                "id": "cb-rec",
                "from": {"id": CHAT_ID, "is_bot": False},
                "message": {"message_id": check_mid, "chat": {"id": CHAT_ID, "type": "private"}},
                "data": check_cb,
            },
        })
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertTrue(any("Recovered answer." in t for t in bot.sent_texts()))
        self.assertEqual([d["filename"] for d in bot.documents_sent], ["recovered.csv"])
        self.assertEqual(bot.documents_sent[0]["data"], b"a,b\n1,2\n")
        self.assertTrue(any("⚠️ attachment_error: too_many_files" in t for t in bot.sent_texts()))

        # Help reflects attachment capability without adding /attach.
        surface.handle_update(_msg_update(92, {"text": "/help"}))
        self.assertTrue(surface.wait_idle(timeout=5.0))
        help_txt = bot.sent_texts()[-1]
        self.assertIn("photo, or document", help_txt)
        self.assertNotIn("/attach", help_txt)

    def test_helpers_and_attachment_error_codes(self) -> None:
        self.assertEqual(format_byte_size(512), "512 B")
        self.assertEqual(format_byte_size(68 * 1024), "68 KiB")
        self.assertEqual(format_byte_size(10 * 1024 * 1024), "10 MiB")
        self.assertIn("too_many_files", format_attachment_error("too_many_files"))
        self.assertIn("outbox_unavailable", format_attachment_error("outbox_unavailable"))
        self.assertIn("File too large: foo.bin exceeds the 10 MiB attachment limit.", format_too_large("foo.bin", None))


if __name__ == "__main__":
    unittest.main()
