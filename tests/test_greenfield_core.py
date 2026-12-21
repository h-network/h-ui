"""Loopback HTTP fault cases. No CLI, external network or Telegram required."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import queue
import tempfile
import threading
import unittest

from h_ui import core as c

RID = "a" * 32
JOB = "/runs/" + RID
ADMITTED = (202, {"run_id": RID, "status": "running"})
RUNNING = (200, ADMITTED[1])


def frame(seq, kind, **kw):
    return dict(sequence=seq, type=kind, provider="claude", run_id=RID, **kw)


def terminal(seq=2, status="completed", **kw):
    if status == "completed":
        kw.setdefault("response", "Done")
    return frame(seq, "run." + status, status=status, **kw)


def result(event):
    return 200, dict(run_id=RID, status=event["status"], result=event)


def stream(*events):
    return 200, b": keepalive\n\n" + b"".join(
        f"id: {event['sequence']}\ndata: {json.dumps(event)}\n\n".encode() for event in events)


def fail(status, code):
    return status, {"error": {"code": code, "message": "PRIVATE"}}


def capabilities():
    return dict(mode="standalone", session="research", provider="claude", settings={},
                limits=dict(prompt_bytes=65536, body_bytes=131072, history={
                    "turns": dict(default=3, max=64), "budget_bytes": dict(default=30720, max=1048576),
                    "age_seconds": dict(default=None, max=86399999913600)}),
                providers={
                    "claude": dict(installed=True, available=True, model={"allowed": None},
                                   efforts=["", "low", "high"]),
                    "codex": dict(installed=True, available=True, model={"fixed": "local"}, efforts=[""]),
                    "agy": dict(installed=True, available=False, reason="unfamiliar"),
                })


class Wire(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.removeprefix("/api/v1")
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.calls.append((self.command, path, json.loads(body) if body else None))
        if self.headers.get("Authorization") != "Bearer test":
            response = fail(401, "unauthorized")
        elif path == "/capabilities":
            response = 200, self.server.caps
        else:
            options = self.server.replies.get(path, [])
            response = options.pop(0) if options else fail(404, "not_found")
        if callable(response):
            response = response()
        if response is None:
            return  # lost reply
        status, data = response
        payload = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_POST = do_GET


class Greenfield(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Wire)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        self.api = c.Adapter("http://127.0.0.1:%d" % server.server_port, "test")
        self.caps = server.caps = capabilities()
        self.calls = server.calls = []
        self.replies = server.replies = {}
        self.events = queue.Queue()
        self.start()

    def start(self, **options):
        self.client = c.Controller(self.api, chat_id="7", bot_id="9", state_dir=self.directory,
                                   emit=self.events.put, **options)
        self.send = self.client.dispatch
        self.addCleanup(self.send, c.Shutdown())

    def collect(self, until=(c.TurnTerminal, c.TurnRejected, c.TurnBusy)):
        taken = []
        while True:
            event = self.events.get(timeout=5)
            if isinstance(event, c.TurnEvent):
                taken.append(event)
            if isinstance(event, until):
                return taken

    def turn(self, key="1", prompt="hello"):
        self.send(c.SubmitPrompt("7", prompt, key))
        return self.collect()

    def test_submit_error_matrix_never_resends_or_emits_receipt(self):
        cases = [
            (fail(409, "busy"), c.TurnBusy), (fail(409, "model_fixed"), c.TurnRejected),
            (fail(401, "unauthorized"), c.TurnRejected), (fail(403, "unknown"), c.TurnRejected),
            (fail(413, "body_too_large"), c.TurnRejected), (fail(422, "PRIVATE"), c.TurnRejected),
            (fail(503, "startup_timeout"), c.TurnTerminal), (None, c.TurnTerminal),
            ((202, {"run_id": "bad"}), c.TurnTerminal),
        ]
        self.replies["/runs"] = [r for r, _ in cases]
        for i, (_, cls) in enumerate(cases):
            events = self.turn(str(i))
            self.assertIsInstance(events[-1], cls)
            self.assertFalse(any(isinstance(e, c.TurnAccepted) for e in events))
            self.assertNotIn("PRIVATE", repr(events))
            if cls is c.TurnTerminal:
                self.assertEqual(events[-1].outcome, "uncertain")
                self.assertFalse(events[-1].can_check_status)
                self.assertIn("outcome unknown", events[-1].error_message)
        self.assertEqual(sum(p == "/runs" for _, p, _ in self.calls), len(cases))

    def test_dedup_restart_zero_recall_and_native_effort(self):
        self.send(c.SetMemory("7", 0, "mem"))
        self.send(c.SetActivity("7", False, "act"))
        self.send(c.SetEffort("7", "", "eff"))
        self.replies["/runs"] = [fail(503, "startup_timeout")]
        self.assertEqual(self.turn()[-1].outcome, "uncertain")
        self.assertEqual(self.calls[-1][2], {"prompt": "hello", "effort": "", "history_turns": 0})
        self.send(c.Shutdown())
        self.start()
        self.assertTrue(self.client.is_duplicate("1"))
        self.assertIsNone(self.client.recovery.run_id)
        self.assertIsNone(self.send(c.SubmitPrompt("7", "hello", "1")))
        self.assertFalse(self.send(c.SetActivity("7", True, "act")).activity_enabled)
        path, = self.directory.glob("*.json")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("hello", path.read_text())
        self.assertEqual(sum(p == "/runs" for _, p, _ in self.calls), 1)

    def test_refuse_corrupt_or_symlink_checkpoint(self):
        self.send(c.SetActivity("7", False, "act"))
        path, = self.directory.glob("*.json")
        path.write_text("{")
        with self.assertRaises(c.ControllerError):
            self.start()
        path.unlink()
        path.symlink_to(self.directory / "other")
        with self.assertRaises(c.ControllerError):
            self.turn()
        self.assertFalse(any(p == "/runs" for _, p, _ in self.calls))

    def test_selectors_limits_and_chat_binding(self):
        for intent in [c.SelectProvider("7", "agy", "x"), c.SetMemory("7", True, "x"),
                       c.SetMemory("7", 65, "x"), c.SetHistoryBudget("7", -1, "x"),
                       c.SetHistoryAge("7", "42y", "x"), c.SetEffort("7", "unknown", "x"),
                       c.SetModel("7", "../text", "x"), c.GetHistory("8")]:
            with self.assertRaises(c.ControllerError):
                self.send(intent)
        self.assertEqual(self.turn("1", "é" * 32769)[-1].reason_code, "prompt_too_large")
        self.assertEqual(self.turn("2", "\x01" * 65536)[-1].reason_code, "body_too_large")
        self.send(c.SetMemory("7", 3, "a"))
        self.send(c.SetHistoryAge("7", "5m", "b"))
        self.send(c.SetHistoryBudget("7", 256, "c"))
        self.send(c.SetEffort("7", "low", "d"))
        self.send(c.SetModel("7", "test", "e"))
        fixed = self.send(c.SelectProvider("7", "codex", "f"))
        self.assertNotIn("model", fixed.effective_actions)
        with self.assertRaises(c.ControllerError):
            self.send(c.SetModel("7", "local", "g"))
        self.replies["/runs"] = [fail(409, "busy")]
        self.turn("3")
        self.assertEqual(self.calls[-1][2], dict(provider="codex", prompt="hello", history_turns=3,
                                                 history_age="5m", history_budget_bytes=256))

    def test_history_confined_to_served_session(self):
        path = "/sessions/research/history?limit=5&before=a%2Bb%2Fc"
        self.replies[path] = [(200, dict(conversation_id="other", exchanges=[], has_more=False,
                                          next_cursor=None))]
        with self.assertRaises(c.ControllerError):
            self.send(c.GetHistory("7", before="a+b/c"))
        self.assertEqual(self.calls[-1][1], path)
        self.assertEqual(self.send(c.GetHistory("7")).exchanges, ())

    def test_stream_resume_sequence_and_tools(self):
        self.replies["/runs"] = [ADMITTED]
        started = frame(1, "run.started")
        self.replies[JOB + "/events?after=0"] = [stream(started, frame(2, "assistant.delta", text="draft"),
            frame(3, "tool.started", tool="Read", call_id="a", args="PRIVATE"),
            frame(4, "tool.started", tool="Read", call_id="b"))]
        self.replies[JOB] = [RUNNING]
        self.replies[JOB + "/events?after=4"] = [stream(
            frame(4, "tool.started", tool="Read", call_id="b"),
            frame(5, "tool.completed", call_id="b", output="PRIVATE"),
            frame(6, "tool.completed", call_id="a"), frame(7, "assistant.message", text="new"), terminal(8))]
        events = self.turn()
        self.assertEqual([x.call_id for x in events if isinstance(x, c.TurnProgress)], [None, "a", "b", "b", "a"])
        self.assertNotIn("PRIVATE", repr(events))
        self.assertEqual(events[-1].final_text, "Done")
        self.assertEqual(events[-2].segment_id, "2")

    def test_410_then_get_running_then_completed(self):
        self.replies["/runs"] = [ADMITTED]
        self.replies[JOB + "/events?after=0"] = [fail(410, "replay_expired")]
        self.replies[JOB] = [RUNNING, result(terminal(600, usage={"input_tokens": 2}))]
        self.assertEqual(self.turn()[-1].final_text, "Done")
        self.assertEqual(self.send(c.GetUsage("7")).session_totals_by_provider["claude"]["input_tokens"], 2)

    def test_missing_run_restart_and_late_recovery_no_second_terminal(self):
        self.replies["/runs"] = [ADMITTED]
        last = self.turn()[-1]
        self.assertTrue(last.can_check_status)
        self.send(c.Shutdown())
        self.start()
        self.assertEqual(self.client.recovery.turn_id, last.turn_id)
        self.replies[JOB] = [result(terminal(usage={"out_tokens": 1}, usage_is_incomplete=True))]
        self.assertEqual(self.send(c.CheckRunStatus("7", last.turn_id)).final_text, "Done")
        with self.assertRaises(c.ControllerError):
            self.send(c.CheckRunStatus("7", last.turn_id))
        self.assertTrue(self.send(c.GetUsage("7")).last_run.usage_is_incomplete)
        self.assertFalse(any(isinstance(x, c.TurnTerminal) for x in self.events.queue))

    def test_unauthorized_stream_no_retry(self):
        for status in (401, 403):
            self.replies["/runs"] = [ADMITTED]
            self.replies[JOB + "/events?after=0"] = [fail(status, "unknown")]
            event = self.turn(str(status))[-1]
            self.assertEqual(event.outcome, "uncertain")
            self.assertEqual(event.error_code, "unauthorized" if status == 401 else "forbidden")
        self.assertFalse(any(path == JOB for _, path, _ in self.calls))

    def test_failure_drops_draft_and_preserves_only_explicit_storage_response(self):
        for code, text in [("storage_failed", "saved answer"), ("storage_failed", None), ("runner_failed", "bad")]:
            self.replies["/runs"] = [ADMITTED]
            self.replies[JOB + "/events?after=0"] = [stream(frame(1, "assistant.delta", text="draft"),
                terminal(status="failed", error={"code": code, "message": "PRIVATE"}, response=text))]
            event = self.turn(code + str(bool(text)))[-1]
            self.assertEqual(event.final_text, text if code == "storage_failed" else None)
            self.assertEqual(event.storage_failed, code == "storage_failed")
            self.assertNotIn("PRIVATE", repr(event))

    def test_stop_races_admission_and_terminal(self):
        for outcome in ("completed", "cancelled"):
            started, release, done = threading.Event(), threading.Event(), threading.Event()

            def waiting():
                started.set()
                release.wait(3)
                return ADMITTED

            def held_stream():
                done.wait(3)
                return stream(frame(1, "run.started"), terminal(status=outcome))

            self.replies.update({"/runs": [waiting], JOB + "/events?after=0": [held_stream],
                                 JOB + "/cancel": [fail(409, "finished") if outcome == "completed" else ADMITTED],
                                 JOB: [result(terminal(status=outcome))]})
            tid = self.send(c.SubmitPrompt("7", "hi", outcome))
            self.assertTrue(started.wait(2))
            self.assertIsInstance(self.turn(outcome + "busy")[-1], c.TurnBusy)
            self.assertTrue(self.send(c.CancelTurn("7", tid)))
            self.assertTrue(self.send(c.CancelTurn("7", tid)))
            release.set()
            event = self.collect()[-1]
            done.set()
            self.assertEqual(event.outcome, outcome)
            self.assertEqual(event.turn_id, tid)
            self.assertFalse(self.send(c.CancelTurn("7", tid)))
        self.assertEqual(sum(path == JOB + "/cancel" for _, path, _ in self.calls), 2)


    def test_stop_before_send_does_not_post_or_receipt(self):
        entered = queue.Queue()
        release = threading.Event()

        def wait_for_bubble(tid):
            entered.put(tid)
            release.wait(5)

        self.send(c.Shutdown())
        self.start(before_submit=wait_for_bubble)
        self.addCleanup(release.set)
        tid = self.send(c.SubmitPrompt("7", "not sent", "99"))
        self.assertEqual(entered.get(timeout=2), tid)
        self.assertTrue(self.send(c.CancelTurn("7", tid)))
        events = self.collect()
        self.assertEqual(events[-1].outcome, "cancelled")
        self.assertFalse(any(isinstance(e, c.TurnAccepted) for e in events))
        release.set()
        self.send(c.Shutdown())
        self.assertFalse(any(path == "/runs" for _, path, _ in self.calls))

    def test_wrong_identity_or_sequence_gap_uses_authoritative_lookup(self):
        for i, bad in enumerate((dict(terminal(), provider="other"), dict(terminal(), sequence=8),
                                 dict(terminal(), run_id="b" * 32))):
            self.replies["/runs"] = [ADMITTED]
            self.replies[JOB + "/events?after=0"] = [stream(frame(1, "run.started"), bad)]
            self.replies[JOB] = [result(terminal(response="verified"))]
            self.assertEqual(self.turn(str(i))[-1].final_text, "verified")

    def test_settings_discovery_checks_verb_path_and_provider(self):
        self.caps["management"] = {"operations": [
            dict(id="accounts.list", method="GET", state="enabled", path="/api/v1/accounts"),
            dict(id="profiles.list", method="POST", state="enabled", path="/api/v1/profiles"),
        ]}
        self.caps["providers"]["claude"]["accounts"] = [{"name": "default"}]
        self.replies["/accounts"] = [(200, {"accounts": [
            dict(provider="codex", name="default", state="wrong"),
            dict(provider="claude", name="default", state="prepared"),
            dict(provider="claude", name="unknown", state="prepared"),
        ]})]
        caps = self.api.discover()
        self.assertEqual(caps.usable("claude").accounts, (c.AccountInfo("default", "prepared"),))
        self.assertFalse(any(path == "/profiles" for _, path, _ in self.calls))

    def test_conflict_refresh_keeps_recall_off_and_requires_selection(self):
        self.send(c.SetMemory("7", 0, "mem"))
        self.send(c.SetModel("7", "old", "model"))
        self.caps["providers"]["claude"]["model"] = {"fixed": "new"}
        self.replies["/runs"] = [fail(409, "model_fixed")]
        self.assertIsInstance(self.turn()[-1], c.TurnRejected)
        state = self.send(c.GetSnapshot("7"))
        self.assertIsNone(state.selected_provider)
        self.assertNotIn("submit", state.effective_actions)
        self.assertEqual(self.send(c.SelectProvider("7", "codex", "cli")).tuning.history_turns, 0)
        self.assertEqual(sum(p == "/runs" for _, p, _ in self.calls), 1)
