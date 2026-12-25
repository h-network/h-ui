"""Offline end-to-end tests for `h_ui.surfaces.telegram_office` against `FakeOffice` + `LoopbackBotApiServer`."""
from __future__ import annotations

import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from h_ui.office import Adapter, Controller
from h_ui.surfaces.telegram.api import TelegramApi
from h_ui.surfaces.telegram_office import __main__ as office_main
from h_ui.surfaces.telegram_office.lease import PollerLease
from h_ui.surfaces.telegram_office.surface import NON_TEXT_STUB, OfficeStartGate, OfficeTelegramSurface
from tools.demo_telegram_fixed import LoopbackBotApiServer
from tools.demo_telegram_office import run_demo
from tools.office_fixture import FakeOffice

REPO_ROOT = Path(__file__).resolve().parent.parent
FAKE_BOT_TOKEN = "888222:OFFICE_SURFACE_TEST_TOKEN"


class OfficeTelegramSurfaceTests(unittest.TestCase):
    def _boot(
        self,
        office: FakeOffice,
        bot: LoopbackBotApiServer,
        state_dir: Path,
        *,
        alert_push: bool = True,
        expected_office: str | None = None,
        timeout_s: float = 120.0,
        confirm_timeout_s: float = 120.0,
    ):
        stop = threading.Event()
        events: queue.Queue = queue.Queue()
        gate = OfficeStartGate()
        api = TelegramApi(FAKE_BOT_TOKEN, stop, api_base=bot.url)
        adapter = Adapter(office.url, office.token, expected_office=expected_office)
        controller = Controller(
            adapter,
            chat_id="42",
            bot_id=api.bot_id,
            state_dir=state_dir,
            emit=events.put,
            timeout_s=timeout_s,
            before_submit=gate.wait,
        )
        surface = OfficeTelegramSurface(
            api,
            controller,
            42,
            events,
            stop,
            alert_push=alert_push,
            start_gate=gate,
            edit_interval=0.05,
            typing_interval=0.0,
            confirm_timeout_s=confirm_timeout_s,
        )
        th = threading.Thread(target=surface.run_polling, kwargs={"poll_timeout": 1}, daemon=True)
        th.start()
        return surface, th

    def test_tmux_flow_activity_followups_late_unsolicited_timeout_and_stubs(self) -> None:
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
            surf, th = self._boot(office, bot, Path(tmp) / "office", timeout_s=0.6)
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout_s=2.0) if False else th.join(timeout=2.0)))
            bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)

            uid = 0

            def put(text: str, *, chat_id: int = 42, chat_type: str = "private", is_bot: bool = False) -> int:
                nonlocal uid
                uid += 1
                sender = {"id": chat_id}
                if is_bot:
                    sender["is_bot"] = True
                bot.updates.put({
                    "update_id": uid,
                    "message": {
                        "message_id": 1000 + uid,
                        "chat": {"id": chat_id, "type": chat_type},
                        "from": sender,
                        "text": text,
                    },
                })
                return 1000 + uid

            # Unauthorized / group / bot ignored silently.
            s0 = bot.count()
            put("intruder", chat_id=99)
            put("group", chat_id=42, chat_type="group")
            put("bot", chat_id=42, is_bot=True)
            time.sleep(0.15)
            self.assertEqual(bot.count(), s0)

            # Dropped commands and non-text media refuse with zero backend POSTs and zero 👀.
            posts_before = len(office.posts)
            for cmd in ("/watch", "/unwatch", "/run ls"):
                sc = bot.count()
                put(cmd)
                bot.wait_for(lambda c: c[0] == "sendMessage" and "dropped" in c[1].get("text", "").lower(), since=sc, timeout=5.0)
            uid += 1
            sc = bot.count()
            bot.updates.put({
                "update_id": uid,
                "message": {"message_id": 1000 + uid, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "sticker": {"file_id": "s1"}},
            })
            bot.wait_for(lambda c: c[0] == "sendMessage" and NON_TEXT_STUB in c[1].get("text", ""), since=sc, timeout=5.0)
            self.assertEqual(len(office.posts), posts_before)
            self.assertEqual([c for c in bot.calls[s0:] if c[0] == "setMessageReaction"], [])

            # Presence + overview + target selection.
            office.presence("alice", "working")
            s = bot.count()
            put("/overview")
            _, ov = bot.wait_for(lambda c: c[0] == "sendMessage" and "alice" in c[1].get("text", ""), since=s, timeout=5.0)
            self.assertIn("bob", ov["text"])
            s = bot.count()
            put("/agents alice")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Selected agent: alice." in c[1].get("text", ""), since=s, timeout=5.0)

            # Send to tmux alice -> thinking (no Stop button), 👀 receipt, Activity (names only, no args/output),
            # first verified in_reply_to reply finishes bubble, later + unsolicited replies arrive as standalone messages.
            s = bot.count()
            m1_prompt = put("First question")
            bot.wait_for(
                lambda c: c[0] == "setMessageReaction" and c[1].get("message_id") == m1_prompt,
                since=s,
                timeout=5.0,
            )
            think_calls = [c for c in bot.calls[s:] if c[0] == "sendMessage" and "thinking" in c[1].get("text", "")]
            self.assertTrue(think_calls)
            self.assertFalse((think_calls[0][1].get("reply_markup") or {}).get("inline_keyboard"))

            sid1 = office.admissions[office.posts[-1][1]][2]["stream_id"]
            office.activity("alice", "Bash")
            time.sleep(0.1)
            office.activity("alice", kind="output")
            time.sleep(0.1)
            office.reply("alice", "First verified answer.", in_reply_to=sid1)
            bot.wait_for(
                lambda c: c[0] in ("sendMessage", "editMessageText") and "First verified answer." in c[1].get("text", ""),
                since=s,
                timeout=5.0,
            )
            all_text = "\n".join(str(c[1].get("text", "")) for c in bot.calls[s:])
            self.assertIn("Bash", all_text)
            self.assertNotIn("DO_NOT_RENDER", all_text)

            # Later reply for same stream_id -> NEW standalone sendMessage (never edit).
            s_late = bot.count()
            office.reply("alice", "Later follow-up note.", in_reply_to=sid1)
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Later follow-up note." in c[1].get("text", ""), since=s_late, timeout=5.0)
            self.assertEqual([c for c in bot.calls[s_late:] if c[0] == "editMessageText"], [])

            # Unsolicited message from bob -> NEW standalone sendMessage.
            s_unsol = bot.count()
            office.reply("bob", "Heads up from bob.")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Heads up from bob." in c[1].get("text", ""), since=s_unsol, timeout=5.0)

            # Leading @bob one-off send + ordered follow-up superseding first open tmux bubble.
            s_ord = bot.count()
            put("@bob Ordered prompt 1")
            bot.wait_for(lambda c: c[0] == "setMessageReaction", since=s_ord, timeout=5.0)
            put("Ordered prompt 2")
            bot.wait_for(
                lambda c: c[0] in ("sendMessage", "editMessageText") and "Superseded" in c[1].get("text", ""),
                since=s_ord,
                timeout=5.0,
            )
            # Wait for timeout (0.6s) on prompt 2 -> ends cleanly with delivery status note, never auto-resubmits.
            bot.wait_for(
                lambda c: c[0] in ("sendMessage", "editMessageText")
                and "Stopped waiting." in c[1].get("text", "")
                and "delivered" in c[1].get("text", "").lower(),
                since=s_ord,
                timeout=5.0,
            )
            posts_after_ord = len(office.posts)
            time.sleep(0.15)
            self.assertEqual(len(office.posts), posts_after_ord)

            # /delivery check via GET /deliveries/{stream_id}.
            s_del = bot.count()
            put("/delivery")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Delivery status: delivered" in c[1].get("text", ""), since=s_del, timeout=5.0)

    def test_faults_lost_202_same_key_409_410_alerts_usage_pause_confirm_and_missing_grants(self) -> None:
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
            surf, th = self._boot(office, bot, Path(tmp) / "office", timeout_s=5.0)
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))
            bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)

            uid = 0

            def put(text: str) -> None:
                nonlocal uid
                uid += 1
                bot.updates.put({
                    "update_id": uid,
                    "message": {"message_id": 2000 + uid, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": text},
                })

            def tap(msg_rec: dict, label_sub: str) -> None:
                nonlocal uid
                uid += 1
                for row in (msg_rec.get("reply_markup") or {}).get("inline_keyboard", []):
                    for btn in row:
                        if label_sub in btn["text"]:
                            bot.updates.put({
                                "update_id": uid,
                                "callback_query": {
                                    "id": f"cb-{uid}",
                                    "from": {"id": 42},
                                    "message": {"chat": {"id": 42, "type": "private"}, "message_id": msg_rec["message_id"]},
                                    "data": btn["callback_data"],
                                },
                            })
                            return
                raise AssertionError(f"button {label_sub!r} not in {msg_rec!r}")

            s = bot.count()
            put("/agents alice")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Selected agent: alice." in c[1].get("text", ""), since=s, timeout=5.0)

            # 1. Lost 202 -> never auto-resubmits; explicit "Retry safely (same key)" recovers same key & stream_id.
            posts_before = len(office.posts)
            office.faults.append("lost_202")
            s = bot.count()
            put("Lost 202 message")
            _, retry_msg = bot.wait_for(
                lambda c: c[0] == "sendMessage" and "Retry safely" in str(c[1].get("reply_markup", "")),
                since=s,
                timeout=5.0,
            )
            self.assertEqual(len(office.posts), posts_before + 1)
            self.assertEqual([c for c in bot.calls[s:] if c[0] == "setMessageReaction"], [])
            first_key = office.posts[-1][1]

            s_retry = bot.count()
            tap(retry_msg, "Retry safely")
            bot.wait_for(lambda c: c[0] == "setMessageReaction", since=s_retry, timeout=5.0)
            self.assertEqual(office.posts[-1][1], first_key)
            sid = office.admissions[first_key][2]["stream_id"]
            office.reply("alice", "Recovered after lost 202.", in_reply_to=sid)
            bot.wait_for(lambda c: c[0] in ("sendMessage", "editMessageText") and "Recovered after lost 202." in c[1].get("text", ""), since=s_retry, timeout=5.0)

            # 2. 409 key mismatch -> safe rejection, no 👀, no retry button.
            office.faults.append("409")
            s_409 = bot.count()
            put("Trigger 409")
            bot.wait_for(lambda c: c[0] in ("sendMessage", "editMessageText") and c[1].get("text") and "thinking" not in c[1].get("text", ""), since=s_409, timeout=5.0)
            self.assertEqual([c for c in bot.calls[s_409:] if c[0] == "setMessageReaction"], [])
            self.assertFalse(any("Retry safely" in str(c[1].get("reply_markup", "")) for c in bot.calls[s_409:]))

            # 3. Dropped /events/stream + 410 stale cursor -> resyncs and still delivers alerts.
            s_410 = bot.count()
            office.disconnect(stale=True)
            office.alert("bob", kind="stalled")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "stalled" in c[1].get("text", ""), since=s_410, timeout=5.0)
            s_al = bot.count()
            put("/alerts")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "stalled" in c[1].get("text", ""), since=s_al, timeout=5.0)

            # 4. /usage (priced with tokens, then unpriced local + headless counters)
            s_us = bot.count()
            put("/usage")
            _, priced_msg = bot.wait_for(
                lambda c: c[0] == "sendMessage" and "$1.2500" in c[1].get("text", ""),
                since=s_us,
                timeout=5.0,
            )
            self.assertIn("10000 in / 2500 out tokens", priced_msg["text"])
            self.assertNotIn("headless_runs=0", priced_msg["text"])

            office.usage_report = {
                "rows": [
                    {"agent": "alice", "cli": "claude", "model": "local-model",
                     "input": 12000, "cache_read": 4000, "cache_write": 0, "output": 3200,
                     "usd": None, "unpriced": True},
                ],
                "total_usd": 0.0,
                "by_agent": [
                    {"agent": "alice", "usd": 0.0, "headless_runs": 0},
                    {"agent": "bob", "usd": 0.0, "headless_runs": 2},
                ],
                "headless": [
                    {"agent": "bob", "cli": "claude", "model": "local-model",
                     "runs": 2, "usage": {"input_tokens": 5000, "output_tokens": 1200},
                     "usage_is_incomplete": False},
                ],
            }
            s_unp = bot.count()
            put("/usage")
            _, unp_msg = bot.wait_for(
                lambda c: c[0] == "sendMessage" and "Total USD: cost unknown" in c[1].get("text", ""),
                since=s_unp,
                timeout=5.0,
            )
            self.assertNotIn("$0.0000", unp_msg["text"])
            self.assertNotIn("headless_runs=0", unp_msg["text"])
            self.assertIn("alice: cost unknown, 12000 in / 3200 out tokens, cache_read=4000", unp_msg["text"])
            self.assertIn("bob: cost unknown, 2 runs, 5000 in / 1200 out tokens", unp_msg["text"])

            # 5. Pause/Resume with confirmation + double-tap safe + Undo opens fresh confirmation.
            s_lc = bot.count()
            put("/lifecycle")
            _, pick_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "Lifecycle" in c[1].get("text", ""), since=s_lc, timeout=5.0)
            tap(pick_msg, "alice")
            _, act_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "Choose lifecycle action for alice" in c[1].get("text", ""), since=s_lc, timeout=5.0)
            tap(act_msg, "Pause")
            _, conf_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "Confirm: Pause agent alice?" in c[1].get("text", ""), since=s_lc, timeout=5.0)
            self.assertFalse(office.agents["alice"]["paused"])
            tap(conf_msg, "Confirm Pause")
            _, undo_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "Pause queued for alice." in c[1].get("text", ""), since=s_lc, timeout=5.0)
            self.assertTrue(office.agents["alice"]["paused"])
            # Double-tap same confirm expires cleanly.
            s_dup = bot.count()
            tap(conf_msg, "Confirm Pause")
            bot.wait_for(lambda c: c[0] == "answerCallbackQuery" and c[1].get("text") == "Expired.", since=s_dup, timeout=5.0)
            # Undo opens a fresh Resume confirmation (does NOT resume directly).
            s_un = bot.count()
            tap(undo_msg, "Undo")
            _, conf_res = bot.wait_for(lambda c: c[0] == "sendMessage" and "Confirm: Resume agent alice?" in c[1].get("text", ""), since=s_un, timeout=5.0)
            self.assertTrue(office.agents["alice"]["paused"])
            tap(conf_res, "Confirm Resume")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Resume queued for alice." in c[1].get("text", ""), since=s_un, timeout=5.0)
            self.assertFalse(office.agents["alice"]["paused"])

            # 6. Missing grants -> gated cleanly on refresh.
            office.grants.discard("agents_admin")
            s_mg = bot.count()
            put("/lifecycle")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "not permitted" in c[1].get("text", "").lower(), since=s_mg, timeout=5.0)

    def test_entrypoint_exit_codes_poller_lease_sigterm_default_api_base_and_demo(self) -> None:
        with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
            def run_mod(extra_env: dict[str, str]):
                env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(REPO_ROOT), "XDG_STATE_HOME": tmp, **extra_env}
                return subprocess.run(
                    [sys.executable, "-s", "-m", "h_ui.surfaces.telegram_office"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    check=False,
                )

            # Invalid env -> exit 2.
            r_bad = run_mod({
                "BACKEND_URL": "http://172.16.1.34:8080",
                "BACKEND_TOKEN": office.token,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
            })
            self.assertEqual(r_bad.returncode, 2)
            self.assertNotIn(office.token, r_bad.stderr)

            # Backend 401 -> immediate exit 2 (not retried).
            r_401 = run_mod({
                "BACKEND_URL": office.url,
                "BACKEND_TOKEN": "wrong-token",
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
            })
            self.assertEqual(r_401.returncode, 2)

            # Duplicate poller lease -> exit 1 immediately.
            state_dir = Path(tmp) / "h-ui" / "telegram-office"
            lease = PollerLease(state_dir, "888222")
            try:
                r_dup = run_mod({
                    "BACKEND_URL": office.url,
                    "BACKEND_TOKEN": office.token,
                    "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                    "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                })
                self.assertEqual(r_dup.returncode, 1)
            finally:
                lease.release()

            # Exhausted transient startup retry (503 on /health) -> exit 1.
            office.faults.extend(["503"] * 10)
            env_503 = {
                "BACKEND_URL": office.url,
                "BACKEND_TOKEN": office.token,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                "XDG_STATE_HOME": tmp,
            }
            with mock.patch.dict(os.environ, env_503, clear=True):
                rc_503 = office_main.main(startup_budget_s=0.1)
            self.assertEqual(rc_503, 1)
            office.faults.clear()

            # Unset TELEGRAM_API_BASE defaults to https://api.telegram.org with zero network call.
            captured: list[TelegramApi] = []
            with (
                mock.patch.dict(os.environ, env_503, clear=True),
                mock.patch.object(OfficeTelegramSurface, "run_polling", lambda self_s, **_kw: captured.append(self_s._api)),
                mock.patch.object(TelegramApi, "_open_conn", side_effect=AssertionError("no network")),
            ):
                rc_def = office_main.main(startup_budget_s=2.0)
            self.assertEqual(rc_def, 0)
            self.assertEqual(captured[0].api_base, "https://api.telegram.org")

            # Clean SIGTERM via isolated `python3 -I -c "import runpy; ..."` launcher -> exit 0 promptly.
            ok_bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
            self.addCleanup(ok_bot.close)
            env_ok = {
                "PATH": os.environ.get("PATH", ""),
                "BACKEND_URL": office.url,
                "BACKEND_TOKEN": office.token,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                "TELEGRAM_API_BASE": ok_bot.url,
                "XDG_STATE_HOME": tmp,
            }
            boot = (
                "import runpy, sys\n"
                f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
                "runpy.run_module('h_ui.surfaces.telegram_office', run_name='__main__')\n"
            )
            with subprocess.Popen(
                [sys.executable, "-I", "-c", boot, "/tmp/ignored-root", "run"],
                env=env_ok,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as proc:
                try:
                    ok_bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)
                    t0 = time.monotonic()
                    proc.send_signal(signal.SIGTERM)
                    _o, err = proc.communicate(timeout=5.0)
                    self.assertEqual(proc.returncode, 0, err)
                    self.assertLess(time.monotonic() - t0, 3.0)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate(timeout=2.0)

        # Offline demo runs end-to-end and prints full transcript.
        transcript = run_demo()
        for expected in (
            "ignored silently: 0 Bot API calls",
            "[BOT react 👀]",
            "Area 0 neighbors are FULL.",
            "Second late update from alice.",
            "Unsolicited note from bob.",
            "Recovered without duplicate!",
            "stalled",
            "$1.2500",
            "Pause queued for alice.",
        ):
            self.assertIn(expected, transcript)
        self.assertNotIn("DO_NOT_RENDER", transcript)

    def test_v2_live_runs_stop_board_ticket_hire_retire_broadcast_dead_new_history_accounts(self) -> None:
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
            office.add_live("hl-claude", "headless")
            surf, th = self._boot(office, bot, Path(tmp) / "office", timeout_s=5.0)
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))
            bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)

            uid = 0

            def put(text: str) -> int:
                nonlocal uid
                uid += 1
                bot.updates.put({
                    "update_id": uid,
                    "message": {
                        "message_id": 5000 + uid,
                        "chat": {"id": 42, "type": "private"},
                        "from": {"id": 42},
                        "text": text,
                    },
                })
                return 5000 + uid

            def tap(msg_rec: dict, label_sub: str) -> None:
                nonlocal uid
                uid += 1
                for row in (msg_rec.get("reply_markup") or {}).get("inline_keyboard", []):
                    for btn in row:
                        if label_sub in btn["text"]:
                            bot.updates.put({
                                "update_id": uid,
                                "callback_query": {
                                    "id": f"cb-{uid}",
                                    "from": {"id": 42},
                                    "message": {"chat": {"id": 42, "type": "private"}, "message_id": msg_rec["message_id"]},
                                    "data": btn["callback_data"],
                                },
                            })
                            return
                raise AssertionError(f"button {label_sub!r} not found in {msg_rec!r}")

            # 1. Read-only /accounts (names only) + select live agent + /status with queues.
            s = bot.count()
            put("/accounts")
            _, acc_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "Named Accounts" in c[1].get("text", ""), since=s, timeout=5.0)
            self.assertIn("claude: default, research", acc_msg["text"])
            self.assertNotIn("never-display", acc_msg["text"])

            s = bot.count()
            put("/agents hl-claude")
            _, sel_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "Selected agent: hl-claude." in c[1].get("text", ""), since=s, timeout=5.0)
            flat_kb = [b for r in sel_msg["reply_markup"]["keyboard"] for b in r]
            self.assertIn("✨ New chat", flat_kb)

            s = bot.count()
            put("/status")
            _, st_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "Queues:" in c[1].get("text", ""), since=s, timeout=5.0)
            self.assertIn("model=local-model", st_msg["text"])

            # 2. Live headless turn: inline Stop button present, tool activity, verified mailbox final answer.
            s = bot.count()
            put("Run live check")
            _, think_msg = bot.wait_for(
                lambda c: c[0] == "sendMessage" and "Stop" in str(c[1].get("reply_markup", "")),
                since=s,
                timeout=5.0,
            )
            bot.wait_for(lambda c: c[0] == "setMessageReaction", since=s, timeout=5.0)
            sid1 = office.admissions[office.posts[-1][1]][2]["stream_id"]
            office.run("hl-claude", sid1, "tool.started", 1, tool="Read")
            time.sleep(0.1)
            office.run("hl-claude", sid1, "run.completed", 2)
            office.reply("hl-claude", "Live mailbox answer.", in_reply_to=sid1)
            bot.wait_for(
                lambda c: c[0] in ("sendMessage", "editMessageText") and "Live mailbox answer." in c[1].get("text", ""),
                since=s,
                timeout=5.0,
            )

            # 3. Live Stop button: forged/wrong message_id rejected, matching message_id calls POST .../cancel.
            s = bot.count()
            put("Long live run")
            _, stop_think = bot.wait_for(
                lambda c: c[0] == "sendMessage" and "Stop" in str(c[1].get("reply_markup", "")),
                since=s,
                timeout=5.0,
            )
            bot.wait_for(lambda c: c[0] == "setMessageReaction", since=s, timeout=5.0)
            sid2 = office.admissions[office.posts[-1][1]][2]["stream_id"]
            # Forged Stop callback with nonmatching message_id must expire without cancelling.
            s_forged = bot.count()
            stop_cb_data = stop_think["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
            uid += 1
            bot.updates.put({
                "update_id": uid,
                "callback_query": {
                    "id": f"cb-forged-{uid}",
                    "from": {"id": 42},
                    "message": {"chat": {"id": 42, "type": "private"}, "message_id": stop_think["message_id"] + 999},
                    "data": stop_cb_data,
                },
            })
            bot.wait_for(lambda c: c[0] == "answerCallbackQuery" and c[1].get("text") == "Expired.", since=s_forged, timeout=5.0)
            self.assertFalse(any(p == f"/agents/hl-claude/runs/{sid2}/cancel" for _, p, _ in office.writes))

            tap(stop_think, "Stop")
            bot.wait_for(lambda c: c[0] == "answerCallbackQuery" and "Stopping" in c[1].get("text", ""), since=s, timeout=5.0)
            deadline = time.monotonic() + 5.0
            while not any(p == f"/agents/hl-claude/runs/{sid2}/cancel" for _, p, _ in office.writes):
                self.assertLess(time.monotonic(), deadline, "timed out waiting for async cancel POST")
                time.sleep(0.02)
            office.run("hl-claude", sid2, "run.cancelled", 1)
            bot.wait_for(
                lambda c: c[0] in ("sendMessage", "editMessageText")
                and ("cancel" in c[1].get("text", "").lower() or "stopped" in c[1].get("text", "").lower()),
                since=s,
                timeout=5.0,
            )
            self.assertTrue(any(p == f"/agents/hl-claude/runs/{sid2}/cancel" for _, p, _ in office.writes))

            # 4. /forget (alias for /new) rotates local context after confirm; /history reads own current context.
            s = bot.count()
            put("/forget")
            _, new_conf = bot.wait_for(
                lambda c: c[0] == "sendMessage" and "Previous server memory is not deleted." in c[1].get("text", ""),
                since=s,
                timeout=5.0,
            )
            tap(new_conf, "Confirm New Chat")
            bot.wait_for(
                lambda c: c[0] == "sendMessage" and "Started a new local conversation for hl-claude." in c[1].get("text", ""),
                since=s,
                timeout=5.0,
            )
            # Trigger a send so we learn the newly rotated context from the envelope body, seed history, and read /history.
            ctx = surf._controller.data["contexts"]["hl-claude"]
            office.add_history("hl-claude", ctx, "user", "History prompt one", ts=100)
            office.add_history("hl-claude", ctx, "assistant", "History reply one", ts=101)
            s = bot.count()
            put("/history")
            _, h_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "History prompt one" in c[1].get("text", ""), since=s, timeout=5.0)
            self.assertIn("History reply one", h_msg["text"])

            # 5. /ticket wizard + confirm + /board + /overview + uncertain lost_202 (zero retry button).
            s = bot.count()
            put("/ticket alice")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "ticket title" in c[1].get("text", "").lower(), since=s, timeout=5.0)
            put("Check BGP timers")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "description" in c[1].get("text", "").lower(), since=s, timeout=5.0)
            put("-")
            _, prio_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "priority" in c[1].get("text", "").lower(), since=s, timeout=5.0)
            tap(prio_msg, "high")
            _, tk_conf = bot.wait_for(lambda c: c[0] == "sendMessage" and "Confirm: Add ticket for alice?" in c[1].get("text", ""), since=s, timeout=5.0)
            tap(tk_conf, "Confirm Add Ticket")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Ticket queued for alice" in c[1].get("text", ""), since=s, timeout=5.0)
            # Double-tap same confirm expires cleanly.
            s_dup = bot.count()
            tap(tk_conf, "Confirm Add Ticket")
            bot.wait_for(lambda c: c[0] == "answerCallbackQuery" and c[1].get("text") == "Expired.", since=s_dup, timeout=5.0)
            office.materialize_tickets()
            s = bot.count()
            put("/board all")
            _, brd_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "Check BGP timers [high]" in c[1].get("text", ""), since=s, timeout=5.0)
            self.assertIn("Agent: alice", brd_msg["text"])

            # Lost 202 on ticket creation -> uncertain notice, NO retry button.
            s = bot.count()
            put("/ticket alice")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "ticket title" in c[1].get("text", "").lower(), since=s, timeout=5.0)
            put("Uncertain ticket")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "description" in c[1].get("text", "").lower(), since=s, timeout=5.0)
            put("-")
            _, prio2 = bot.wait_for(lambda c: c[0] == "sendMessage" and "priority" in c[1].get("text", "").lower(), since=s, timeout=5.0)
            tap(prio2, "Skip")
            _, tk_conf2 = bot.wait_for(lambda c: c[0] == "sendMessage" and "Uncertain ticket" in c[1].get("text", ""), since=s, timeout=5.0)
            office.faults.append("lost_202")
            tap(tk_conf2, "Confirm Add Ticket")
            _, unc_tk = bot.wait_for(lambda c: c[0] == "sendMessage" and "Ticket creation unknown" in c[1].get("text", ""), since=s, timeout=5.0)
            self.assertFalse((unc_tk.get("reply_markup") or {}).get("inline_keyboard"))

            # 6. /hire wizard (rejects reserved name, no URL leaked, confirmed hire) + /lifecycle Retire (typed name + separate confirm).
            s = bot.count()
            put("/hire")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "new agent name" in c[1].get("text", "").lower(), since=s, timeout=5.0)
            put("host")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Invalid or reserved" in c[1].get("text", ""), since=s, timeout=5.0)
            put("worker-1")
            _, cli_pick = bot.wait_for(lambda c: c[0] == "sendMessage" and "choose CLI" in c[1].get("text", ""), since=s, timeout=5.0)
            tap(cli_pick, "claude")
            _, port_pick = bot.wait_for(lambda c: c[0] == "sendMessage" and "choose port type" in c[1].get("text", ""), since=s, timeout=5.0)
            tap(port_pick, "headless")
            _, prov_pick = bot.wait_for(lambda c: c[0] == "sendMessage" and "choose provider" in c[1].get("text", ""), since=s, timeout=5.0)
            self.assertNotIn("never-display", str(prov_pick))
            tap(prov_pick, "local")
            _, mod_pick = bot.wait_for(lambda c: c[0] == "sendMessage" and "choose model" in c[1].get("text", ""), since=s, timeout=5.0)
            tap(mod_pick, "local-model")
            _, eff_pick = bot.wait_for(lambda c: c[0] == "sendMessage" and "choose effort" in c[1].get("text", ""), since=s, timeout=5.0)
            tap(eff_pick, "high")
            _, hire_conf = bot.wait_for(lambda c: c[0] == "sendMessage" and "Confirm: Hire agent worker-1?" in c[1].get("text", ""), since=s, timeout=5.0)
            tap(hire_conf, "Confirm Hire")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Hire verified for worker-1" in c[1].get("text", ""), since=s, timeout=5.0)
            self.assertIn("worker-1", office.agents)

            # Retire worker-1: wrong case AND surrounding whitespace both re-prompt; exact raw name opens confirm.
            s = bot.count()
            put("/lifecycle")
            _, lc_pick = bot.wait_for(lambda c: c[0] == "sendMessage" and "Lifecycle" in c[1].get("text", ""), since=s, timeout=5.0)
            tap(lc_pick, "worker-1")
            _, lc_act = bot.wait_for(lambda c: c[0] == "sendMessage" and "Choose lifecycle action for worker-1" in c[1].get("text", ""), since=s, timeout=5.0)
            tap(lc_act, "Retire")
            bot.wait_for(lambda c: c[0] == "sendMessage" and 'type "worker-1" exactly' in c[1].get("text", ""), since=s, timeout=5.0)
            s_ws = bot.count()
            put(" worker-1 ")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "did not match" in c[1].get("text", ""), since=s_ws, timeout=5.0)
            s_case = bot.count()
            put("Worker-1")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "did not match" in c[1].get("text", ""), since=s_case, timeout=5.0)
            put("worker-1")
            _, ret_conf = bot.wait_for(lambda c: c[0] == "sendMessage" and "Final confirmation: Retire agent worker-1?" in c[1].get("text", ""), since=s, timeout=5.0)
            tap(ret_conf, "Confirm Retire worker-1")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Retirement verified for worker-1." in c[1].get("text", ""), since=s, timeout=5.0)
            self.assertNotIn("worker-1", office.agents)

            # 7. /broadcast audience warning + confirm -> /delivery shows partial + /dead host shows metadata only.
            s = bot.count()
            put("/broadcast Office maintenance at 02:00 UTC")
            _, bc_conf = bot.wait_for(
                lambda c: c[0] == "sendMessage"
                and "including host" in c[1].get("text", "")
                and "dead-letter" in c[1].get("text", "")
                and "Office maintenance at 02:00 UTC" in c[1].get("text", ""),
                since=s,
                timeout=5.0,
            )
            tap(bc_conf, "Confirm Broadcast")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Broadcast queued." in c[1].get("text", ""), since=s, timeout=5.0)

            s = bot.count()
            put("/delivery")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Delivery status: partial" in c[1].get("text", ""), since=s, timeout=5.0)

            s = bot.count()
            put("/dead host")
            _, dead_msg = bot.wait_for(lambda c: c[0] == "sendMessage" and "api -> host" in c[1].get("text", ""), since=s, timeout=5.0)
            self.assertIn("Message", dead_msg["text"])
            self.assertNotIn("Office maintenance", dead_msg["text"])

    def test_v2_pending_confirmation_and_wizard_expire_on_monotonic_timeout(self) -> None:
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
            surf, th = self._boot(office, bot, Path(tmp) / "office", timeout_s=5.0, confirm_timeout_s=0.12)
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))
            bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)

            uid = 0

            def put(text: str) -> None:
                nonlocal uid
                uid += 1
                bot.updates.put({
                    "update_id": uid,
                    "message": {
                        "message_id": 6000 + uid,
                        "chat": {"id": 42, "type": "private"},
                        "from": {"id": 42},
                        "text": text,
                    },
                })

            # 1. Broadcast confirmation expires after confirm_timeout_s -> Expired. and zero writes.
            s = bot.count()
            put("/broadcast Expiring announcement")
            _, bc_conf = bot.wait_for(
                lambda c: c[0] == "sendMessage" and "Expiring announcement" in c[1].get("text", ""),
                since=s,
                timeout=5.0,
            )
            time.sleep(0.18)
            writes_before = len(office.writes)
            cb_yes = bc_conf["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
            s_exp = bot.count()
            uid += 1
            bot.updates.put({
                "update_id": uid,
                "callback_query": {
                    "id": f"cb-exp-{uid}",
                    "from": {"id": 42},
                    "message": {"chat": {"id": 42, "type": "private"}, "message_id": bc_conf["message_id"]},
                    "data": cb_yes,
                },
            })
            bot.wait_for(lambda c: c[0] == "answerCallbackQuery" and c[1].get("text") == "Expired.", since=s_exp, timeout=5.0)
            self.assertEqual(len(office.writes), writes_before)

            # 2. Expired text wizard does NOT forward stale text as a chat prompt.
            s_w = bot.count()
            put("/ticket alice")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "ticket title" in c[1].get("text", "").lower(), since=s_w, timeout=5.0)
            time.sleep(0.18)
            posts_before = len(office.posts)
            s_late = bot.count()
            put("Late wizard text must not be sent as prompt")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Menu expired." in c[1].get("text", ""), since=s_late, timeout=5.0)
            self.assertEqual(len(office.posts), posts_before)

    def test_sandbox_and_unknown_alerts_render_in_push_and_alerts_command(self) -> None:
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
            surf, th = self._boot(office, bot, Path(tmp) / "office", timeout_s=5.0)
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))
            bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)
            start = bot.count()
            office.alert(None, kind="sandbox", status="unreachable", reason="gateway_unavailable",
                         cluster="sandbox-a")
            office.alert(None, kind="sandbox", status="unready", reason="not_ready", cluster="sandbox-a")
            office.alert(None, kind="sandbox", status="ready", cluster="sandbox-a")
            office.alert(None, kind="future_kind")
            bot.wait_for(lambda c: c[0] == "sendMessage" and
                         "Sandbox unreachable for cluster sandbox-a (gateway_unavailable)" in c[1].get("text", ""),
                         since=start, timeout=5.0)
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Sandbox ready again" in c[1].get("text", ""),
                         since=start, timeout=5.0)
            bot.wait_for(lambda c: c[0] == "sendMessage" and
                         "Sandbox not ready for cluster sandbox-a (not_ready)" in c[1].get("text", ""),
                         since=start, timeout=5.0)
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Unrecognised alert kind future_kind" in c[1].get("text", ""),
                         since=start, timeout=5.0)

            listing = bot.count()
            bot.updates.put({
                "update_id": 1,
                "message": {"message_id": 7201, "chat": {"id": 42, "type": "private"},
                            "from": {"id": 42}, "text": "/alerts"},
            })
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Recent watchdog alerts:" in c[1].get("text", ""),
                         since=listing, timeout=5.0)
            text = next(c[1]["text"] for c in bot.calls[listing:] if c[0] == "sendMessage"
                        and "Recent watchdog alerts:" in c[1].get("text", ""))
            self.assertIn("Sandbox unreachable for cluster sandbox-a (gateway_unavailable)", text)
            self.assertIn("Sandbox ready again", text)
            self.assertIn("Sandbox not ready for cluster sandbox-a (not_ready)", text)
            self.assertIn("Unrecognised alert kind future_kind", text)

    def test_alert_push_disabled_scope_validation_and_launcher_env_contract(self) -> None:
        # 1. H_UI_OFFICE_ALERT_PUSH=0 (alert_push=False): zero proactive alert pushes, /alerts still works on demand.
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
            surf, th = self._boot(
                office, bot, Path(tmp) / "office",
                alert_push=False,
                expected_office="demo/private",
                timeout_s=5.0,
            )
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))
            bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)
            s_silent = bot.count()
            office.alert("bob", kind="blocked")
            time.sleep(0.2)
            self.assertFalse(any(c[0] == "sendMessage" for c in bot.calls[s_silent:]))
            bot.updates.put({
                "update_id": 1,
                "message": {"message_id": 7101, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "/alerts"},
            })
            bot.wait_for(lambda c: c[0] == "sendMessage" and "blocked" in c[1].get("text", ""), since=s_silent, timeout=5.0)

            # End the loopback poll before the entrypoint test guards network access.
            surf.stop(timeout_s=2.0)
            th.join(timeout=2.0)
            self.assertFalse(th.is_alive())

            # 2. Entrypoint enforces H_UI_SCOPE vs /whoami office, BACKEND_KIND=mesh, single chat ID,
            #    H_UI_OFFICE_ALERT_PUSH=0|1, and loopback http-only TELEGRAM_API_BASE (exit 2 on violations).
            base = {
                "PATH": os.environ.get("PATH", ""),
                "PYTHONPATH": str(REPO_ROOT),
                "BACKEND_KIND": "mesh",
                "H_UI_SCOPE": "demo/private",
                "BACKEND_URL": office.url,
                "BACKEND_TOKEN": office.token,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                "H_UI_OFFICE_ALERT_PUSH": "0",
                "XDG_STATE_HOME": str(Path(tmp) / "xdg"),
            }
            for bad_patch in (
                {"H_UI_SCOPE": "other/tenant"},
                {"BACKEND_KIND": "agent"},
                {"TELEGRAM_ALLOWED_CHAT_IDS": "42,43"},
                {"TELEGRAM_API_BASE": "https://127.0.0.1:8443"},
                {"H_UI_OFFICE_ALERT_PUSH": "yes"},
            ):
                with self.subTest(bad_patch=bad_patch):
                    res = subprocess.run(
                        [sys.executable, "-s", "-m", "h_ui.surfaces.telegram_office"],
                        env={**base, **bad_patch},
                        capture_output=True,
                        text=True,
                        timeout=5.0,
                        check=False,
                    )
                    self.assertEqual(res.returncode, 2, res.stderr)

            # Matching H_UI_SCOPE + BACKEND_KIND=mesh + H_UI_OFFICE_ALERT_PUSH=0 starts cleanly and sets alert_push=False.
            seen_alert_push: list[bool] = []
            with (
                mock.patch.dict(os.environ, base, clear=True),
                mock.patch.object(OfficeTelegramSurface, "run_polling", lambda s, **_kw: seen_alert_push.append(s._alert_push)),
                mock.patch.object(TelegramApi, "_open_conn", side_effect=AssertionError("no network")),
            ):
                self.assertEqual(office_main.main(startup_budget_s=2.0), 0)
            self.assertEqual(seen_alert_push, [False])

    def test_port_command_confirms_loss_defaults_and_posts_once(self) -> None:
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
            office.grants.add("agents_switch_port")
            office.lead = "bob"
            office.add_live("sandbox", "openshell")
            office._enrol("alice", "headless", "claude", "local", "local-model", None)
            office.agents["alice"]["capabilities"]["tuning"]["model"] = {
                "mode": "allowed", "fixed": None,
                "choices": ["local-model", "local-small", "qwen-long-model-name-which-must-truncate"]}
            office.agents["alice"]["capabilities"]["tuning"]["efforts"] = ["high"]
            surf, th = self._boot(office, bot, Path(tmp) / "office", timeout_s=5.0)
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))
            bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)
            uid = 0

            def put(text: str) -> None:
                nonlocal uid
                uid += 1
                bot.updates.put({"update_id": uid, "message": {
                    "message_id": 9000 + uid, "chat": {"id": 42, "type": "private"},
                    "from": {"id": 42}, "text": text}})

            def tap(msg_rec: dict, label_sub: str) -> None:
                nonlocal uid
                for row in msg_rec["reply_markup"]["inline_keyboard"]:
                    for btn in row:
                        if label_sub in btn["text"]:
                            uid += 1
                            bot.updates.put({"update_id": uid, "callback_query": {
                                "id": f"cb-port-{uid}", "from": {"id": 42},
                                "message": {"chat": {"id": 42, "type": "private"},
                                            "message_id": msg_rec["message_id"]},
                                "data": btn["callback_data"]}})
                            return
                raise AssertionError(f"missing {label_sub!r}: {msg_rec!r}")

            start = bot.count()
            put("/port sandbox")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "sandbox (openshell)" in c[1].get("text", ""),
                         since=start, timeout=5.0)
            self.assertIn("Only tmux and headless colleagues", bot.calls[-1][1]["text"])
            self.assertFalse(office.switch_posts)

            put("/port bob")
            _, prompt = bot.wait_for(lambda c: c[0] == "sendMessage" and "Confirm port switch for bob" in c[1].get("text", ""),
                                     since=start, timeout=5.0)
            self.assertIn("Omitting model or effort clears", prompt["text"])
            self.assertIn("typed but not sent", prompt["text"])
            self.assertIn("office lead", prompt["text"])
            self.assertIn("Inline rows list model choices first", prompt["text"])
            self.assertIn("Default", str(prompt["reply_markup"]))
            self.assertIn("local-model", str(prompt["reply_markup"]))
            for row in prompt["reply_markup"]["inline_keyboard"]:
                self.assertLessEqual(len(row), 2)
                for button in row:
                    self.assertLess(len(button["text"]), 20, button["text"])
            tap(prompt, "local-model")
            bot.wait_for(lambda c: c[0] == "editMessageText" and "Model: local-model" in c[1].get("text", ""),
                         since=start, timeout=5.0)
            latest = bot.calls[-1][1]
            prompt = {"message_id": prompt["message_id"], "reply_markup": latest.get("reply_markup", prompt["reply_markup"])}
            for row in prompt["reply_markup"]["inline_keyboard"]:
                self.assertLessEqual(len(row), 2)
                for button in row:
                    self.assertLess(len(button["text"]), 20, button["text"])
            tap(prompt, "high")
            bot.wait_for(lambda c: c[0] == "editMessageText" and "Effort: high" in c[1].get("text", ""),
                         since=start, timeout=5.0)
            latest = bot.calls[-1][1]
            prompt["reply_markup"] = latest.get("reply_markup", prompt["reply_markup"])
            for row in prompt["reply_markup"]["inline_keyboard"]:
                self.assertLessEqual(len(row), 2)
                for button in row:
                    self.assertLess(len(button["text"]), 20, button["text"])
            tap(prompt, "Confirm switch")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Switching bob: tmux → headless" in c[1].get("text", ""),
                         since=start, timeout=5.0)
            self.assertEqual(len(office.switch_posts), 1)
            self.assertEqual(office.switch_posts[0][1], {
                "port_type": "headless", "model": "local-model", "effort": "high"})
            self.assertTrue(office.switch_posts[0][2])
            sid = office.agents["bob"]["switching"]["stream_id"]
            office.agents["bob"]["port_type"] = "headless"
            office.agents["bob"]["switching"] = None
            office.deliveries[sid] = "delivered"
            bot.wait_for(lambda c: c[0] == "sendMessage" and
                         "Port switch complete: bob is now headless (lead preserved)." in c[1].get("text", ""),
                         since=start, timeout=5.0)

    def test_inbound_and_outbound_attachments_limits_no_retry_and_zero_leak(self) -> None:
        import base64

        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        bot.files["doc-ok"] = ("documents/report.txt", b"INBOUND_DOC_SECRET_999")
        bot.files["photo-big"] = ("photos/big.jpg", b"\xff\xd8\xff\xe0PHOTO_BYTES")
        bot.files["doc-empty"] = ("documents/empty.txt", b"")

        with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
            surf, th = self._boot(office, bot, Path(tmp) / "office", timeout_s=5.0)
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))
            bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)

            uid = 0

            def put_msg(extra: dict) -> int:
                nonlocal uid
                uid += 1
                msg = {"message_id": 8000 + uid, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}}
                msg.update(extra)
                bot.updates.put({"update_id": uid, "message": msg})
                return 8000 + uid

            # Select alice first.
            s = bot.count()
            put_msg({"text": "/agents alice"})
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Selected agent: alice." in c[1].get("text", ""), since=s, timeout=5.0)

            # 1. Inbound document with @bob caption override -> downloads once, posts Attachment to bob, gets 👀.
            s = bot.count()
            m_doc = put_msg({
                "document": {"file_id": "doc-ok", "file_name": "report.txt", "mime_type": "text/plain", "file_size": 22},
                "caption": "@bob please inspect",
            })
            bot.wait_for(lambda c: c[0] == "setMessageReaction" and c[1].get("message_id") == m_doc, since=s, timeout=5.0)
            target, _key, body = office.posts[-1]
            self.assertEqual(target, "bob")
            self.assertEqual(body["kind"], "Attachment")
            self.assertEqual(body["payload"]["filename"], "report.txt")
            self.assertEqual(body["payload"]["mime_type"], "text/plain")
            self.assertEqual(body["payload"]["caption"], "please inspect")
            self.assertEqual(base64.b64decode(body["payload"]["content_base64"]), b"INBOUND_DOC_SECRET_999")

            # 2. Inbound photo -> picks largest PhotoSize and posts to selected alice.
            s = bot.count()
            m_ph = put_msg({
                "photo": [
                    {"file_id": "photo-small", "file_unique_id": "sm1", "width": 90, "height": 90, "file_size": 10},
                    {"file_id": "photo-big", "file_unique_id": "bg9", "width": 800, "height": 600, "file_size": 15},
                ],
                "caption": "snapshot",
            })
            bot.wait_for(lambda c: c[0] == "setMessageReaction" and c[1].get("message_id") == m_ph, since=s, timeout=5.0)
            target_p, _key_p, body_p = office.posts[-1]
            self.assertEqual(target_p, "alice")
            self.assertEqual(body_p["payload"]["filename"], "photo-bg9.jpg")
            self.assertEqual(body_p["payload"]["mime_type"], "image/jpeg")
            self.assertEqual(base64.b64decode(body_p["payload"]["content_base64"]), b"\xff\xd8\xff\xe0PHOTO_BYTES")

            # 3. Pre-download refusals: >20 MiB, >10 MiB, invalid filename, invalid MIME, empty -> zero POSTs, zero 👀.
            posts_before = len(office.posts)
            getfile_before = sum(1 for c in bot.calls if c[0] == "getFile")
            refusals = [
                ({"document": {"file_id": "huge", "file_name": "a.bin", "mime_type": "application/octet-stream", "file_size": 21 * 1024 * 1024}}, "20 MiB"),
                ({"document": {"file_id": "big", "file_name": "a.bin", "mime_type": "application/octet-stream", "file_size": 11 * 1024 * 1024}}, "767.6 KiB"),
                ({"document": {"file_id": "doc-ok", "file_name": "../bad.txt", "mime_type": "text/plain", "file_size": 10}}, "filename is invalid"),
                ({"document": {"file_id": "doc-ok", "file_name": "ok.txt", "mime_type": "not a mime", "file_size": 10}}, "MIME type is invalid"),
            ]
            for extra, expected in refusals:
                sr = bot.count()
                put_msg(extra)
                bot.wait_for(lambda c: c[0] == "sendMessage" and expected in c[1].get("text", ""), since=sr, timeout=5.0)
            self.assertEqual(len(office.posts), posts_before)
            self.assertEqual(sum(1 for c in bot.calls if c[0] == "getFile"), getfile_before)

            # Metadata from getFile must match the actual download.
            bot.file_sizes["doc-ok"] = 25
            se = bot.count()
            put_msg({"document": {"file_id": "doc-ok", "file_name": "short.txt"}})
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Could not download" in c[1].get("text", ""), since=se)
            del bot.file_sizes["doc-ok"]
            self.assertEqual(len(office.posts), posts_before)

            # Empty downloaded file refused cleanly.
            se = bot.count()
            put_msg({"document": {"file_id": "doc-empty", "file_name": "empty.txt", "mime_type": "text/plain", "file_size": 0}})
            bot.wait_for(lambda c: c[0] == "sendMessage" and "empty" in c[1].get("text", "").lower(), since=se, timeout=5.0)
            self.assertEqual(len(office.posts), posts_before)

            # 4. Lost 202 on inbound attachment -> uncertain, NO retry button, NEVER auto-retried.
            sl = bot.count()
            office.faults.append("lost_202")
            put_msg({"document": {"file_id": "doc-ok", "file_name": "once.txt", "mime_type": "text/plain", "file_size": 22}})
            bot.wait_for(
                lambda c: c[0] in ("sendMessage", "editMessageText") and "Attachment admission uncertain" in c[1].get("text", ""),
                since=sl,
                timeout=5.0,
            )
            self.assertEqual(len(office.posts), posts_before + 1)
            self.assertFalse(any("Retry" in c[1].get("text", "") for c in bot.calls[sl:] if c[0] == "sendMessage"))

            # 5. Outbound valid Attachment from agent -> delivered via sendDocument with caption & bytes.
            so = bot.count()
            office.send_attachment_reply("alice", "out.log", "text/plain", b"OUTBOUND_SECRET_777", caption="Latest log")
            _, doc_call = bot.wait_for(lambda c: c[0] == "sendDocument", since=so, timeout=5.0)
            self.assertIn(b"OUTBOUND_SECRET_777", doc_call["raw"])
            self.assertIn(b"from alice: Latest log", doc_call["raw"])
            self.assertIn(b'filename="out.log"', doc_call["raw"])

            # 6. Outbound malformed Attachment -> clear refusal notice, zero secret leakage.
            sb = bot.count()
            office.send_attachment_reply(
                "alice", "bad.txt", "text/plain", b"x",
                raw_payload={"filename": "../leak.txt", "mime_type": "text/plain", "content_base64": "TEVBS19TRUNSRVQ="},
            )
            _, bad_msg = bot.wait_for(
                lambda c: c[0] == "sendMessage" and "refused" in c[1].get("text", ""),
                since=sb,
                timeout=5.0,
            )
            self.assertNotIn("TEVBS19TRUNSRVQ", bad_msg["text"])

            # 7. Outbound sendDocument failure -> attempted ONCE (never retried), clear refusal notice.
            sf = bot.count()
            bot.fail_method["sendDocument"] = (500, "upload failed")
            office.send_attachment_reply("bob", "fail.bin", "application/octet-stream", b"NO_RETRY_BYTES")
            bot.wait_for(
                lambda c: c[0] == "sendMessage" and "Could not deliver attachment fail.bin from bob" in c[1].get("text", ""),
                since=sf,
                timeout=5.0,
            )
            self.assertEqual(sum(1 for c in bot.calls[sf:] if c[0] == "sendDocument"), 1)

    def test_paused_tmux_queues_with_notice_and_preserves_ordering(self) -> None:
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
            office.add_live("hl-claude")
            office.agents["alice"]["paused"] = True
            office.agents["hl-claude"]["paused"] = True
            surf, th = self._boot(office, bot, Path(tmp) / "office", timeout_s=5.0)
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))
            bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)

            uid = 0

            def put(text: str) -> int:
                nonlocal uid
                uid += 1
                bot.updates.put({
                    "update_id": uid,
                    "message": {
                        "message_id": 9000 + uid,
                        "chat": {"id": 42, "type": "private"},
                        "from": {"id": 42},
                        "text": text,
                    },
                })
                return 9000 + uid

            s = bot.count()
            put("/agents alice")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Selected agent: alice." in c[1].get("text", ""), since=s, timeout=5.0)

            # 1. Prompt to paused tmux alice is queued with 👀 AND visible "queued until resume" notice.
            s1 = bot.count()
            m1 = put("First paused prompt")
            bot.wait_for(lambda c: c[0] == "setMessageReaction" and c[1].get("message_id") == m1, since=s1, timeout=5.0)
            bot.wait_for(
                lambda c: c[0] == "sendMessage" and "queued until resume" in c[1].get("text", ""),
                since=s1,
                timeout=5.0,
            )
            sid1 = office.admissions[office.posts[-1][1]][2]["stream_id"]
            self.assertEqual(office.deliveries[sid1], "queued")

            # 2. Second prompt to paused tmux alice supersedes the first bubble in FIFO order and also queues.
            s2 = bot.count()
            m2 = put("Second paused prompt")
            bot.wait_for(lambda c: c[0] == "setMessageReaction" and c[1].get("message_id") == m2, since=s2, timeout=5.0)
            bot.wait_for(
                lambda c: c[0] in ("sendMessage", "editMessageText") and "Superseded" in c[1].get("text", ""),
                since=s2,
                timeout=5.0,
            )
            bot.wait_for(
                lambda c: c[0] == "sendMessage" and "queued until resume" in c[1].get("text", ""),
                since=s2,
                timeout=5.0,
            )
            sid2 = office.admissions[office.posts[-1][1]][2]["stream_id"]

            # 3. Once alice resumes and replies to sid2, the active bubble finishes cleanly.
            office.agents["alice"]["paused"] = False
            office.reply("alice", "Resumed and answered!", in_reply_to=sid2)
            bot.wait_for(
                lambda c: c[0] in ("sendMessage", "editMessageText") and "Resumed and answered!" in c[1].get("text", ""),
                since=s2,
                timeout=5.0,
            )

            # 4. Paused headless agent is still refused (zero POSTs).
            posts_before = len(office.posts)
            s3 = bot.count()
            put("@hl-claude should be refused")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "unavailable" in c[1].get("text", "").lower(), since=s3, timeout=5.0)
            self.assertEqual(len(office.posts), posts_before)


if __name__ == "__main__":
    unittest.main()
