"""Opt-in loopback contract check using h-agent's own scripted vendor fixture."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import queue
import shutil
import sys
import tempfile
import unittest

from h_ui import core

SOURCE = os.environ.get("H_UI_AGENT_SOURCE")


@unittest.skipUnless(SOURCE, "set H_UI_AGENT_SOURCE to h-agent single-serve 6507f4a")
class ScriptedContract(unittest.TestCase):
    def setUp(self):
        root = Path(SOURCE).resolve()
        spec = importlib.util.spec_from_file_location("serve_fixture", root / "tests/ci/serve_contract_test.py")
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        server = fixture.Contract()
        server.root = Path(tmp.name)
        server.bin = server.root / "install/bin"
        server.bin.mkdir(parents=True)
        # Reproduce Makefile install in the temporary prefix, including on hosts without make.
        for item in (root / "h-app").iterdir():
            if item.is_file():
                dest = server.bin / item.name
                shutil.copyfile(item, dest)
                dest.chmod(0o644 if item.suffix == ".py" else 0o755)
        for provider in fixture.PROVIDERS:
            exe = server.bin / provider
            exe.write_text(fixture.RECORDER)
            exe.chmod(0o700)
        (server.bin / "python3").symlink_to(sys.executable)
        self.addCleanup(server.doCleanups)
        server.setUp()
        self.server = server
        self.adapter = core.Adapter(f"http://127.0.0.1:{server.port}", server.token)

    def test_discovery_and_stream(self):
        caps = self.adapter.discover()
        self.assertEqual((caps.session, caps.provider), ("research", "claude"))
        self.assertTrue(caps.usable("claude").accounts)
        ident = self.adapter.submit(caps.encode("claude", core.Tuning(), "hello"))
        frames = list(self.adapter.events(ident, "claude", 0))
        self.assertEqual(frames[-1]["response"], "answer-claude")
        self.assertEqual(frames[-1], self.adapter.lookup(ident, "claude"))
        self.assertEqual(frames[1:], list(self.adapter.events(ident, "claude", 1)))
        self.adapter.cancel(ident)  # 409 finished
        self.assertEqual(self.adapter.history(caps.session, 5, None).exchanges[0].prompt, "hello")

    def test_controller_four_clis_one_transcript(self):
        events = queue.Queue()
        client = core.Controller(self.adapter, chat_id="17", bot_id="9", state_dir=self.server.home / "state",
                                 emit=events.put)
        self.addCleanup(client.dispatch, core.Shutdown())
        for i, provider in enumerate(("claude", "codex", "grok", "agy")):
            snapshot = client.dispatch(core.SelectProvider("17", provider, f"cli{i}"))
            self.assertIsNone(snapshot.tuning.model)
            self.assertIsNone(snapshot.tuning.effort)
            self.assertEqual(snapshot.tuning.history_turns, 1 if i else None)
            client.dispatch(core.SetModel("17", "qa-model", f"model{i}"))
            client.dispatch(core.SetEffort("17", "low", f"effort{i}"))
            client.dispatch(core.SetMemory("17", 1, f"memory{i}"))
            tid = client.dispatch(core.SubmitPrompt("17", f"test {i}", f"prompt{i}"))
            accepted = []
            while True:
                event = events.get(timeout=15)
                if isinstance(event, core.TurnAccepted):
                    accepted.append(event.turn_id)
                if isinstance(event, (core.TurnTerminal, core.TurnRejected, core.TurnBusy)):
                    break
            self.assertEqual(accepted, [tid])
            self.assertEqual(event, core.TurnTerminal("17", tid, "completed", "answer-" + provider))
            usage = client.dispatch(core.GetUsage("17"))
            self.assertEqual(usage.last_run.history_turns_included, min(i, 1))
        self.assertEqual(usage.session_totals_by_provider["codex"]["input_tokens"], 11)
        calls = [json.loads(row) for row in (self.server.home / "calls").read_text().splitlines()]
        self.assertEqual(len(calls), 4)
        for i, (cli, argv, prompt) in enumerate(calls):
            self.assertIn("qa-model", argv)
            self.assertIn("low", " ".join(argv))
            self.assertIn(f"test {i}", prompt)
            if i:
                self.assertIn(f"test {i-1}", prompt)
        page = client.dispatch(core.GetHistory("17", limit=2))
        self.assertEqual([x.prompt for x in page.exchanges], ["test 2", "test 3"])
        older = client.dispatch(core.GetHistory("17", before=page.next_cursor))
        self.assertEqual([x.prompt for x in older.exchanges], ["test 0", "test 1"])

    def test_busy_and_stop_while_recorder_waits(self):
        # The unmodified recorder opens this file before replying. A FIFO with
        # no reader keeps the job active until h-agent handles cancellation.
        os.mkfifo(self.server.home / "calls", 0o600)
        caps = self.adapter.discover()
        body = caps.encode("claude", core.Tuning(effort="", history_turns=0), "hold")
        ident = self.adapter.submit(body)
        try:
            with self.assertRaises(core.ControllerError) as raised:
                self.adapter.submit(body)
            self.assertEqual((raised.exception.status, raised.exception.code), (409, "busy"))
        finally:
            self.adapter.cancel(ident)
        frames = list(self.adapter.events(ident, "claude", 0))
        self.assertEqual(frames[-1]["type"], "run.cancelled")
        self.assertEqual(self.adapter.lookup(ident, "claude"), frames[-1])
        self.assertEqual(self.adapter.history(caps.session, 5, None).exchanges, ())
