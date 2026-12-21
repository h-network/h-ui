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
