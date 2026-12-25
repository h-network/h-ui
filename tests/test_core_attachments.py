"""Unit tests for shared h_ui.core REST v1 attachments (models, adapter, controller)."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import queue
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlsplit

from h_ui import core as c

RID = "a" * 32
AID1 = "1" * 32
AID2 = "2" * 32
AID3 = "3" * 32
AID4 = "4" * 32
AID5 = "5" * 32
OUT1 = "f" * 32


def _caps(*, with_attachments: bool = True, att_overrides: dict | None = None) -> dict:
    limits = {
        "prompt_bytes": 65536,
        "body_bytes": 131072,
        "history": {
            "turns": {"default": 3, "max": 64},
            "budget_bytes": {"default": 30720, "max": 1048576},
            "age_seconds": {"default": None, "max": 86399999913600},
        },
    }
    if with_attachments:
        limits.update({
            "attachment_bytes": 10485760,
            "attachments": 4,
            "attachment_pending": 16,
            "attachment_ttl_s": 900,
        })
        if att_overrides:
            limits.update(att_overrides)
    return {
        "mode": "standalone",
        "session": "research",
        "provider": "claude",
        "settings": {},
        "limits": limits,
        "providers": {
            "claude": {"installed": True, "available": True, "model": {"allowed": None}, "efforts": ["", "low", "high"]},
        },
    }


class _AttachmentWire(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def _dispatch(self):
        srv = self.server
        parsed = urlsplit(self.path)
        path = parsed.path.removeprefix("/api/v1")
        query = parse_qs(parsed.query, keep_blank_values=True)
        cl = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(cl) if cl else b""
        srv.calls.append((self.command, path, query, dict(self.headers), raw))

        if self.headers.get("Authorization") != "Bearer test-token":
            self._send_json(401, {"error": {"code": "unauthorized", "message": "PRIVATE"}})
            return

        if self.command == "GET" and path == "/capabilities":
            self._send_json(200, srv.caps)
            return

        key = (self.command, path)
        queue_replies = srv.replies.get(key)
        if queue_replies:
            reply = queue_replies.pop(0)
            if callable(reply):
                reply = reply(self, query, raw)
            if reply is None:
                self.close_connection = True
                return  # simulate dropped connection
            status, headers, payload = reply
            self.send_response(status)
            for hk, hv in headers.items():
                self.send_header(hk, hv)
            if payload is not None and "Content-Length" not in headers:
                self.send_header("Content-Length", str(len(payload)))
            declared = headers.get("Content-Length")
            if declared is not None and payload is not None and int(declared) != len(payload):
                self.close_connection = True
            self.end_headers()
            if payload:
                self.wfile.write(payload)
            return

        self._send_json(404, {"error": {"code": "not_found"}})

    def _send_json(self, status: int, data: dict):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = _dispatch
    do_POST = _dispatch
    do_DELETE = _dispatch


def _json_reply(status: int, data: dict):
    return (status, {"Content-Type": "application/json"}, json.dumps(data).encode("utf-8"))


class _ChunkedReader:
    """File-like source tracking chunk reads to prove streaming without bytes blob copies."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)
        self.read_sizes: list[int] = []

    def read(self, n: int = -1) -> bytes:
        self.read_sizes.append(n)
        if not self._chunks:
            return b""
        head = self._chunks[0]
        if n < 0 or len(head) <= n:
            return self._chunks.pop(0)
        self._chunks[0] = head[n:]
        return head[:n]


class CoreAttachmentsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _AttachmentWire)
        self.server.caps = _caps()
        self.server.calls = []
        self.server.replies = {}
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.api = c.Adapter(self.url, "test-token")

    def _controller(self) -> tuple[c.Controller, queue.Queue]:
        events: queue.Queue = queue.Queue()
        ctrl = c.Controller(self.api, chat_id="42", bot_id="9", state_dir=self.root, emit=events.put)
        self.addCleanup(ctrl.dispatch, c.Shutdown())
        return ctrl, events

    def test_filename_and_mime_validation_and_sanitization(self) -> None:
        self.assertTrue(c.valid_attachment_filename("report.pdf"))
        self.assertTrue(c.valid_attachment_filename("日本語-メモ.txt"))
        for bad in ("", " a.txt", "a.txt ", ".", "..", ".hidden", "-flag", "a/b.txt", "a\\b.txt", "a\x00b", "a\nb", "x" * 201):
            self.assertFalse(c.valid_attachment_filename(bad), bad)

        self.assertEqual(c.sanitize_attachment_filename("/etc/passwd"), "passwd")
        self.assertEqual(c.sanitize_attachment_filename("..hidden.pdf"), "hidden.pdf")
        self.assertEqual(c.sanitize_attachment_filename("---"), "attachment.bin")
        long_clean = c.sanitize_attachment_filename("a" * 250 + ".csv")
        self.assertTrue(c.valid_attachment_filename(long_clean))
        self.assertTrue(long_clean.endswith(".csv"))
        self.assertLessEqual(len(long_clean.encode("utf-8")), 200)

        self.assertEqual(c.normalize_attachment_mime(None), "application/octet-stream")
        self.assertEqual(c.normalize_attachment_mime("   "), "application/octet-stream")
        self.assertEqual(c.normalize_attachment_mime("Text/Plain; charset=utf-8"), "text/plain")
        with self.assertRaises(c.ControllerError) as err:
            c.normalize_attachment_mime("bad mime")
        self.assertEqual(err.exception.status, 415)

    def test_capabilities_discovery_absent_clamped_and_unusable(self) -> None:
        # 1. Absent attachment limits -> None, text-only works, attachment_ids refused.
        self.server.caps = _caps(with_attachments=False)
        ctrl, events = self._controller()
        snap = ctrl.dispatch(c.GetSnapshot("42"))
        self.assertIsNone(snap.attachment_limits)
        self.assertNotIn("attachments", snap.effective_actions)
        with self.assertRaises(c.ControllerError) as err:
            ctrl.upload_attachment("a.txt", io.BytesIO(b"hi"), 2)
        self.assertEqual(err.exception.code, "attachments_disabled")
        ctrl.dispatch(c.SubmitPrompt("42", "check", "k1", attachment_ids=(AID1,)))
        ev = events.get(timeout=3)
        self.assertIsInstance(ev, c.TurnRejected)
        self.assertEqual(ev.reason_code, "attachments_disabled")

        # 2. Advertised above gateway ceilings -> clamped to (10 MiB, 4, 16, 900).
        self.server.caps = _caps(att_overrides={
            "attachment_bytes": 50 * 1024 * 1024,
            "attachments": 10,
            "attachment_pending": 99,
            "attachment_ttl_s": 7200,
        })
        ctrl2, _ = self._controller()
        snap2 = ctrl2.dispatch(c.GetSnapshot("42"))
        self.assertEqual(snap2.attachment_limits, c.AttachmentLimits(10 * 1024 * 1024, 4, 16, 900))
        self.assertEqual(
            (
                snap2.attachment_limits.max_bytes,
                snap2.attachment_limits.max_per_run,
                snap2.attachment_limits.max_pending,
                snap2.attachment_limits.ttl_seconds,
            ),
            (10 * 1024 * 1024, 4, 16, 900),
        )
        self.assertIn("attachments", snap2.effective_actions)

        # 3. Unusable limit values -> fail-closed None.
        self.server.caps = _caps(att_overrides={"attachment_bytes": 0})
        ctrl3, _ = self._controller()
        self.assertIsNone(ctrl3.dispatch(c.GetSnapshot("42")).attachment_limits)

    def test_upload_streams_chunks_enforces_exact_length_and_maps_errors_without_retry(self) -> None:
        ctrl, _ = self._controller()
        # Stream > 64 KiB across multiple chunks.
        chunk1 = b"A" * 70000
        chunk2 = b"B" * 30000
        total = len(chunk1) + len(chunk2)
        reader = _ChunkedReader([chunk1, chunk2])
        self.server.replies[("POST", "/attachments")] = [
            _json_reply(201, {
                "attachment_id": AID1,
                "filename": "audit report.pdf",
                "mime_type": "application/pdf",
                "size_bytes": total,
                "direction": "in",
            }),
        ]
        ref = ctrl.upload_attachment("audit report.pdf", reader, total, mime_type="application/pdf; version=1.7")
        self.assertEqual(ref, c.AttachmentRef(AID1, "audit report.pdf", "application/pdf", total, "in"))
        # Verify streaming happened in <= 64 KiB reads and exact bytes reached backend.
        self.assertTrue(all(sz <= 65536 for sz in reader.read_sizes))
        method, path, query, hdrs, raw = self.server.calls[-1]
        self.assertEqual((method, path), ("POST", "/attachments"))
        self.assertEqual(query["filename"], ["audit report.pdf"])
        self.assertEqual(hdrs.get("Content-Type"), "application/pdf")
        self.assertEqual(hdrs.get("Content-Length"), str(total))
        self.assertEqual(raw, chunk1 + chunk2)

        # Short stream and over-long stream rejected locally without leaking an upload call.
        calls_before_bad = len(self.server.calls)
        with self.assertRaises(c.ControllerError) as err_short:
            ctrl.upload_attachment("a.txt", io.BytesIO(b"abc"), 5)
        self.assertEqual(err_short.exception.code, "invalid_attachment")
        with self.assertRaises(c.ControllerError) as err_long:
            ctrl.upload_attachment("a.txt", io.BytesIO(b"abcdef"), 3)
        self.assertEqual(err_long.exception.code, "invalid_attachment")
        self.assertEqual(len(self.server.calls), calls_before_bad)

        # Direct UploadAttachment / DiscardAttachment intents return synchronously and emit no turn events.
        events = queue.Queue()
        ctrl_i = c.Controller(self.api, chat_id="42", bot_id="9", state_dir=self.root, emit=events.put)
        self.addCleanup(ctrl_i.dispatch, c.Shutdown())
        self.server.replies[("POST", "/attachments")] = [
            _json_reply(201, {
                "attachment_id": AID2,
                "filename": "note.txt",
                "mime_type": "text/plain",
                "size_bytes": 4,
                "direction": "in",
            }),
        ]
        self.server.replies[("DELETE", f"/attachments/{AID2}")] = [_json_reply(200, {"deleted": AID2})]
        ref_i = ctrl_i.dispatch(c.UploadAttachment("42", "note.txt", io.BytesIO(b"test"), 4, "text/plain"))
        self.assertEqual(ref_i, c.AttachmentRef(AID2, "note.txt", "text/plain", 4, "in"))
        self.assertEqual(ctrl_i.dispatch(c.DiscardAttachment("42", AID2)), AID2)
        self.assertTrue(events.empty())

        # Over-10 MiB rejected locally without hitting backend.
        calls_before = len(self.server.calls)
        with self.assertRaises(c.ControllerError) as err_big:
            ctrl.upload_attachment("big.bin", io.BytesIO(b"x"), 10 * 1024 * 1024 + 1)
        self.assertEqual(err_big.exception.status, 413)
        self.assertEqual(len(self.server.calls), calls_before)

        # Error matrix: 429 quota, 415, 413, 503, lost connection -> NEVER retried.
        error_cases = [
            (_json_reply(429, {"error": {"code": "attachment_quota", "message": "PRIVATE"}}), "attachment_quota", 429),
            (_json_reply(415, {"error": {"code": "unsupported_media_type"}}), "unsupported_media_type", 415),
            (_json_reply(413, {"error": {"code": "attachment_too_large"}}), "attachment_too_large", 413),
            (_json_reply(503, {"error": {"code": "runner_unavailable"}}), "runner_unavailable", 503),
            (None, "transport", None),
        ]
        self.server.replies[("POST", "/attachments")] = [r for r, _, _ in error_cases]
        for idx, (_rep, code, status) in enumerate(error_cases):
            before = len(self.server.calls)
            with self.assertRaises(c.ControllerError) as err:
                ctrl.upload_attachment(f"f{idx}.txt", io.BytesIO(b"data"), 4, mime_type="text/plain")
            self.assertEqual(err.exception.code, code)
            self.assertEqual(err.exception.status, status)
            self.assertNotIn("PRIVATE", err.exception.message)
            self.assertEqual(len(self.server.calls), before + 1)

    def test_discard_and_download_streaming_truncation_and_size_checks(self) -> None:
        ctrl, _ = self._controller()
        # Discard pending -> 200; claimed -> 409; missing -> 404.
        self.server.replies[("DELETE", f"/attachments/{AID1}")] = [
            _json_reply(200, {"deleted": AID1}),
            _json_reply(409, {"error": {"code": "attachment_claimed"}}),
            _json_reply(404, {"error": {"code": "attachment_not_found"}}),
        ]
        self.assertEqual(ctrl.discard_attachment(AID1), AID1)
        with self.assertRaises(c.ControllerError) as e409:
            ctrl.discard_attachment(AID1)
        self.assertEqual((e409.exception.code, e409.exception.status), ("attachment_claimed", 409))
        with self.assertRaises(c.ControllerError) as e404:
            ctrl.discard_attachment(AID1)
        self.assertEqual((e404.exception.code, e404.exception.status), ("attachment_not_found", 404))

        # Invalid attachment ID rejected locally.
        with self.assertRaises(c.ControllerError):
            ctrl.discard_attachment("not-hex")

        # Download valid streamed file with Content-Disposition + Content-Type + Content-Length.
        payload = b"csv-row\n" * 10000  # 80 KiB > 64 KiB chunk size
        self.server.replies[("GET", f"/attachments/{OUT1}")] = [
            (200, {
                "Content-Type": "text/csv; charset=utf-8",
                "Content-Disposition": 'attachment; filename="latency-summary.csv"',
                "Content-Length": str(len(payload)),
            }, payload),
            # Oversize Content-Length rejected before yielding.
            (200, {"Content-Type": "application/octet-stream", "Content-Length": str(10 * 1024 * 1024 + 1)}, b""),
            # Truncated body (declared 100, sent 10) raises transport error on EOF.
            (200, {"Content-Type": "application/octet-stream", "Content-Length": "100"}, b"0123456789"),
            # Missing / evicted attachment -> 404.
            _json_reply(404, {"error": {"code": "attachment_not_found"}}),
        ]
        with ctrl.download_attachment(OUT1) as (meta, stream):
            self.assertEqual(meta, c.AttachmentDownload("latency-summary.csv", "text/csv", len(payload)))
            chunks_seen = list(stream)
        self.assertGreaterEqual(len(chunks_seen), 2)
        self.assertEqual(b"".join(chunks_seen), payload)

        with self.assertRaises(c.ControllerError) as err_over:
            with ctrl.download_attachment(OUT1) as (_m, _s):
                pass
        self.assertEqual(err_over.exception.status, 413)

        with self.assertRaises(c.ControllerError) as err_trunc:
            with ctrl.download_attachment(OUT1) as (_m, stream):
                list(stream)
        self.assertEqual(err_trunc.exception.code, "transport")

        with self.assertRaises(c.ControllerError) as err_404:
            with ctrl.download_attachment(OUT1) as (_m, _s):
                pass
        self.assertEqual(err_404.exception.code, "attachment_not_found")

    def test_run_request_file_only_1_to_4_validation_and_result_history_projection(self) -> None:
        ctrl, events = self._controller()

        def collect_turn():
            out = []
            while True:
                ev = events.get(timeout=5)
                if isinstance(ev, c.TurnEvent):
                    out.append(ev)
                if isinstance(ev, (c.TurnTerminal, c.TurnRejected, c.TurnBusy)):
                    return out

        # Validation failures: >4 IDs, duplicate IDs, bad ID -> rejected locally with zero /runs calls.
        for key, bad_ids, expected_code in (
            ("r1", (AID1, AID2, AID3, AID4, AID5), "too_many_attachments"),
            ("r2", (AID1, AID1), "duplicate_attachment"),
            ("r3", ("bad-id",), "invalid_attachment"),
        ):
            ctrl.dispatch(c.SubmitPrompt("42", "", key, attachment_ids=bad_ids))
            evs = collect_turn()
            self.assertIsInstance(evs[-1], c.TurnRejected)
            self.assertEqual(evs[-1].reason_code, expected_code)
        self.assertFalse(any(p == "/runs" for _, p, _, _, _ in self.server.calls))

        # File-only turn (empty prompt omitted) + return_attachments=True + terminal attachments + attachment_error.
        term_event = {
            "sequence": 1,
            "type": "run.completed",
            "status": "completed",
            "provider": "claude",
            "run_id": RID,
            "response": "Summary ready.",
            "attachments": [
                {"attachment_id": AID1, "filename": "audit-report.pdf", "mime_type": "application/pdf", "size_bytes": 1400, "direction": "in"},
                {"attachment_id": OUT1, "filename": "latency-summary.csv", "mime_type": "text/csv", "size_bytes": 68, "direction": "out"},
                # Malformed row must be omitted safely, never crash projection.
                {"attachment_id": "bad", "filename": "../escape", "mime_type": "text/plain", "size_bytes": 10, "direction": "out"},
            ],
            "attachment_error": "too_many_files",
        }
        sse_body = f"id: 1\ndata: {json.dumps(term_event)}\n\n".encode("utf-8")
        self.server.replies[("POST", "/runs")] = [_json_reply(202, {"run_id": RID, "status": "running"})]
        self.server.replies[("GET", f"/runs/{RID}/events")] = [(200, {"Content-Type": "text/event-stream"}, sse_body)]

        ctrl.dispatch(c.SubmitPrompt("42", "", "file-only", attachment_ids=(AID2, AID1), return_attachments=True))
        evs = collect_turn()
        run_call = next(call for call in reversed(self.server.calls) if call[1] == "/runs")
        sent_body = json.loads(run_call[4].decode("utf-8"))
        self.assertNotIn("prompt", sent_body)
        self.assertEqual(sent_body["attachment_ids"], [AID2, AID1])  # display order preserved
        self.assertIs(sent_body["return_attachments"], True)

        final = evs[-1]
        self.assertIsInstance(final, c.TurnTerminal)
        self.assertEqual(final.outcome, "completed")
        self.assertEqual(final.attachment_error, "too_many_files")
        self.assertEqual(
            final.attachments,
            (
                c.AttachmentRef(AID1, "audit-report.pdf", "application/pdf", 1400, "in"),
                c.AttachmentRef(OUT1, "latency-summary.csv", "text/csv", 68, "out"),
            ),
        )

        # History exchange projects attachments + attachment_error (including file-only prompt="").
        self.server.replies[("GET", "/sessions/research/history")] = [
            _json_reply(200, {
                "conversation_id": "research",
                "has_more": False,
                "next_cursor": None,
                "exchanges": [{
                    "run_id": RID,
                    "prompt": "",
                    "response": "Summary ready.",
                    "completed_at": "2026-12-25T01:00:00Z",
                    "attachments": term_event["attachments"],
                    "attachment_error": "invalid_reply_file",
                }],
            })
        ]
        page = ctrl.dispatch(c.GetHistory("42", limit=5))
        self.assertEqual(len(page.exchanges), 1)
        self.assertEqual(page.exchanges[0].attachments, final.attachments)
        self.assertEqual(page.exchanges[0].attachment_error, "invalid_reply_file")

        # Status check (GET /runs/{id}) also projects attachments + attachment_error cleanly.
        self.server.replies[("POST", "/runs")] = [_json_reply(202, {"run_id": RID, "status": "running"})]
        self.server.replies[("GET", f"/runs/{RID}/events")] = [_json_reply(404, {"error": {"code": "not_found"}})]
        ctrl.dispatch(c.SubmitPrompt("42", "check", "unc-1", attachment_ids=(AID1,), return_attachments=True))
        evs_u = collect_turn()
        self.assertIsInstance(evs_u[-1], c.TurnTerminal)
        self.assertEqual(evs_u[-1].outcome, "uncertain")
        self.assertTrue(evs_u[-1].can_check_status)

        self.server.replies[("GET", f"/runs/{RID}")] = [
            _json_reply(200, {"run_id": RID, "status": "completed", "result": term_event})
        ]
        checked = ctrl.dispatch(c.CheckRunStatus("42", evs_u[-1].turn_id))
        self.assertEqual(checked.attachments, final.attachments)
        self.assertEqual(checked.attachment_error, "too_many_files")


if __name__ == "__main__":
    unittest.main()
