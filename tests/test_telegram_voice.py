"""Only final text is eligible for a local voice note."""
import os
from pathlib import Path
import queue
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from h_ui.core import TurnTerminal
from h_ui.surfaces.telegram.api import TelegramError
from h_ui.surfaces.telegram.config import load_voice_config
from h_ui.surfaces.telegram_fixed.config import FixedConfigError
from h_ui.surfaces.telegram.surface import TelegramSurface
from h_ui.surfaces.telegram.voice import VoiceReplies


class VoiceTests(unittest.TestCase):
    def test_only_delivered_successful_text_is_spoken(self):
        calls = []
        api, voice = Mock(), Mock()
        api.send_message.side_effect = lambda chat, text, **kw: calls.append(text) or {"message_id": 1}
        voice.submit.side_effect = lambda text: calls.append("spoken " + text)
        surface = TelegramSurface(api, Mock(), 42, queue.Queue(), voice=voice)
        self.addCleanup(surface.stop)
        for outcome in ("cancelled", "uncertain", "failed", "completed"):
            surface._handle_event(TurnTerminal("42", outcome, outcome, final_text="answer",
                                               storage_failed=outcome == "failed"))
        surface._handle_event(TurnTerminal("42", "empty", "completed", final_text="   "))
        api.send_message.side_effect = TelegramError(403)
        surface._handle_event(TurnTerminal("42", "lost", "completed", final_text="lost"))
        voice.submit.assert_called_once_with("answer")
        self.assertIn(["answer", "spoken answer"], [calls[i:i+2] for i in range(len(calls))])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.helper = self.root / "renderer.py"
        self.api = Mock()

    def start(self):
        voice = VoiceReplies(str(self.helper), str(self.root), self.api, 42, threading.Event())
        self.addCleanup(voice.close)
        return voice

    def test_worker_stdin_only_and_no_bot_or_backend_credentials(self):
        self.helper.write_text("""
import sys, os
assert len(sys.argv) == 1
assert not any(k in os.environ for k in ("TELEGRAM_BOT_TOKEN", "BACKEND_TOKEN", "AGENT_PROVIDER_TOKEN"))
assert sys.stdin.buffer.read() == b"text; $(ignored)"
sys.stdout.buffer.write(b"OggS---OpusHead")
""")
        with patch.dict(os.environ, TELEGRAM_BOT_TOKEN="fixture", BACKEND_TOKEN="fixture",
                        AGENT_PROVIDER_TOKEN="fixture"):
            voice = self.start()
            voice.enable(False)
            voice.submit("muted")
            voice.enable(True)
            voice.submit("text; $(ignored)")
            voice._pending.join()
        self.api.send_voice.assert_called_once_with(42, b"OggS---OpusHead")

    def test_failure_does_not_stop_later_voice(self):
        self.helper.write_text("print('bad output')")
        voice = self.start()
        voice.submit("one")
        voice._pending.join()
        self.api.send_voice.assert_not_called()
        self.helper.write_text('print("OggS---OpusHead")')
        self.api.send_voice.side_effect = [TelegramError(500), None]
        voice.submit("two")
        voice.submit("three")
        voice._pending.join()
        self.assertEqual(self.api.send_voice.call_count, 2)

    def test_voice_config_requires_both_absolute_paths(self):
        self.assertIsNone(load_voice_config({}))
        self.helper.touch()
        pair = {"TELEGRAM_VOICE_HELPER": str(self.helper), "TELEGRAM_VOICE_DIR": str(self.root)}
        self.assertEqual(load_voice_config(pair), (str(self.helper), str(self.root)))
        for key in pair:
            for value in (None, "", "relative", str(self.root / "missing")):
                env = dict(pair)
                if value is None:
                    del env[key]
                else:
                    env[key] = value
                with self.assertRaises(FixedConfigError):
                    load_voice_config(env)

    def test_output_over_limit_kills_helper_and_does_not_upload(self):
        self.helper.write_text("""
import sys, time, os
sys.stdin.buffer.read()
with open('pid', 'w') as f:
    f.write(str(os.getpid()))
sys.stdout.buffer.write(b'OggS---OpusHead' + bytes(1024))
sys.stdout.buffer.flush()
time.sleep(30)
""")
        voice = self.start()
        self.assertTrue(voice.enabled)
        with patch("h_ui.surfaces.telegram.voice.MAX_VOICE_BYTES", 1024):
            with self.assertRaisesRegex(ValueError, "too large"):
                voice._render("overflow", threading.Event())
        self.assertRaises(ProcessLookupError, os.kill, int((self.root / "pid").read_text()), 0)
        self.api.send_voice.assert_not_called()

    def test_shutdown_interrupts_synthesis(self):
        self.helper.write_text("import time,os\nopen('pid','w').write(str(os.getpid()))\ntime.sleep(30)")
        voice = self.start()
        voice.submit("slow")
        pid = self.root / "pid"
        deadline = time.monotonic() + 4
        while not pid.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        voice.close()
        self.assertFalse(voice._thread.is_alive())
        self.assertRaises(ProcessLookupError, os.kill, int(pid.read_text()), 0)
        self.api.send_voice.assert_not_called()
