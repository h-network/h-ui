"""Offline tests for `h_ui.surfaces.telegram_office` config, poller lease, and keyboard/formatters."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from h_ui.office.models import Agent, Alert, DeadLetter, Delivery, Snapshot, Status, Ticket, Turn, Usage
from h_ui.surfaces.telegram_office.config import (
    DEFAULT_OFFICE_PARTICIPANT,
    OfficeConfigError,
    load_office_config,
)
from h_ui.surfaces.telegram_office.keyboard import (
    POC_STUB_COMMANDS,
    build_office_commands,
    build_office_keyboard,
    build_picker,
    format_accounts,
    format_alert,
    format_alerts,
    format_board,
    format_dead,
    format_delivery,
    format_help,
    format_history,
    format_overview,
    format_status,
    format_usage,
    parse_mention,
    parse_office_input,
    valid_hire_name,
)
from h_ui.surfaces.telegram_office.lease import PollerLease, PollerLeaseError

REPO_ROOT = Path(__file__).resolve().parent.parent
FAKE_BOT_TOKEN = "888111:OFFICE_TEST_BOT_TOKEN"
FAKE_BACKEND_TOKEN = "office-operator-secret-bearer"


class OfficeConfigAndLeaseTests(unittest.TestCase):
    def test_valid_config_defaults_and_secret_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ca = Path(tmp) / "ca.pem"
            ca.write_text("-----BEGIN CERTIFICATE-----\nFAKE\n-----END CERTIFICATE-----\n", encoding="utf-8")
            env = {
                "BACKEND_URL": "https://172.16.1.34:8080/",
                "BACKEND_TOKEN": FAKE_BACKEND_TOKEN,
                "BACKEND_CA_FILE": str(ca),
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                "XDG_STATE_HOME": tmp,
                "UNRELATED_HOST_VAR": "ignored",
            }
            cfg = load_office_config(env)
            self.assertEqual(cfg.backend_url, "https://172.16.1.34:8080")
            self.assertEqual(cfg.allowed_chat_id, 42)
            self.assertTrue(cfg.alert_push)
            self.assertEqual(cfg.backend_ca_file, ca)
            self.assertEqual(cfg.participant, DEFAULT_OFFICE_PARTICIPANT)
            self.assertIsNone(cfg.scope)
            self.assertIsNone(cfg.voice_helper)
            self.assertIsNone(cfg.voice_dir)
            self.assertEqual(cfg.state_dir, Path(tmp) / "h-ui" / "telegram-office")
            self.assertNotIn(FAKE_BACKEND_TOKEN, repr(cfg))
            self.assertNotIn(FAKE_BOT_TOKEN, repr(cfg))

            # Full launcher env: BACKEND_KIND=mesh, H_UI_SCOPE, H_UI_OFFICE_ALERT_PUSH=0, participant, voice (0600, no +x needed), loopback http.
            helper = Path(tmp) / "voice_helper.py"
            helper.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            helper.chmod(0o600)
            vdir = Path(tmp) / "vdir"
            vdir.mkdir()
            cfg2 = load_office_config({
                **env,
                "BACKEND_KIND": "mesh",
                "H_UI_SCOPE": "demo/private",
                "H_UI_OFFICE_ALERT_PUSH": "0",
                "TELEGRAM_ALERT_CHAT_IDS": "ignored-value,-100",
                "H_UI_OFFICE_PARTICIPANT": "tg-bot-1",
                "TELEGRAM_API_BASE": "http://127.0.0.1:8081/",
                "TELEGRAM_VOICE_HELPER": str(helper),
                "TELEGRAM_VOICE_DIR": str(vdir),
            })
            self.assertEqual(cfg2.participant, "tg-bot-1")
            self.assertFalse(cfg2.alert_push)
            self.assertEqual(cfg2.scope, "demo/private")
            self.assertEqual(cfg2.telegram_api_base, "http://127.0.0.1:8081")
            self.assertEqual(cfg2.voice_helper, helper)
            self.assertEqual(cfg2.voice_dir, vdir)

            # TELEGRAM_CHAT_ID fallback when TELEGRAM_ALLOWED_CHAT_IDS is omitted.
            env_fb = {k: v for k, v in env.items() if k != "TELEGRAM_ALLOWED_CHAT_IDS"}
            env_fb["TELEGRAM_CHAT_ID"] = "77"
            env_fb["H_UI_OFFICE_ALERT_PUSH"] = "1"
            cfg_fb = load_office_config(env_fb)
            self.assertEqual(cfg_fb.allowed_chat_id, 77)
            self.assertTrue(cfg_fb.alert_push)

    def _base_env(self, tmp: str) -> dict[str, str]:
        return {
            "BACKEND_URL": "http://127.0.0.1:8080",
            "BACKEND_TOKEN": FAKE_BACKEND_TOKEN,
            "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
            "TELEGRAM_ALLOWED_CHAT_IDS": "42",
            "XDG_STATE_HOME": tmp,
        }

    def test_launcher_rule_single_chat_id_rejects_csv_and_padding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = self._base_env(tmp)
            for bad in ("42,43", " 42", "42 ", "42\n", "-100123456", "0", ""):
                with self.subTest(bad=bad):
                    with self.assertRaises(OfficeConfigError):
                        load_office_config({**base, "TELEGRAM_ALLOWED_CHAT_IDS": bad})

    def test_launcher_rule_voice_readable_no_exec_needed_and_symlink_free(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = self._base_env(tmp)
            helper_ro = Path(tmp) / "readable_noexec.py"
            helper_ro.write_text("import sys\n", encoding="utf-8")
            helper_ro.chmod(0o400)
            vdir = Path(tmp) / "vdir"
            vdir.mkdir()
            sym_helper = Path(tmp) / "sym_helper.py"
            sym_helper.symlink_to(helper_ro)
            sym_dir = Path(tmp) / "sym_dir"
            sym_dir.symlink_to(vdir)

            # Readable regular file without +x is accepted.
            cfg = load_office_config({
                **base,
                "TELEGRAM_VOICE_HELPER": str(helper_ro),
                "TELEGRAM_VOICE_DIR": str(vdir),
            })
            self.assertEqual((cfg.voice_helper, cfg.voice_dir), (helper_ro, vdir))

            # Both-or-neither, printable, absolute, symlink-free, regular file, existing dir.
            bad_cases = [
                {"TELEGRAM_VOICE_HELPER": str(helper_ro)},
                {"TELEGRAM_VOICE_DIR": str(vdir)},
                {"TELEGRAM_VOICE_HELPER": str(helper_ro) + "\n", "TELEGRAM_VOICE_DIR": str(vdir)},
                {"TELEGRAM_VOICE_HELPER": str(helper_ro) + "/", "TELEGRAM_VOICE_DIR": str(vdir)},
                {"TELEGRAM_VOICE_HELPER": "relative.py", "TELEGRAM_VOICE_DIR": str(vdir)},
                {"TELEGRAM_VOICE_HELPER": str(vdir), "TELEGRAM_VOICE_DIR": str(vdir)},
                {"TELEGRAM_VOICE_HELPER": str(sym_helper), "TELEGRAM_VOICE_DIR": str(vdir)},
                {"TELEGRAM_VOICE_HELPER": str(helper_ro), "TELEGRAM_VOICE_DIR": str(sym_dir)},
                {"TELEGRAM_VOICE_HELPER": str(helper_ro), "TELEGRAM_VOICE_DIR": str(Path(tmp) / "missing")},
            ]
            for patch in bad_cases:
                with self.subTest(patch=patch):
                    with self.assertRaises(OfficeConfigError):
                        load_office_config({**base, **patch})

            if hasattr(os, "geteuid") and os.geteuid() != 0:
                unreadable = Path(tmp) / "unreadable.py"
                unreadable.write_text("import sys\n", encoding="utf-8")
                unreadable.chmod(0o000)
                try:
                    with self.assertRaises(OfficeConfigError):
                        load_office_config({
                            **base,
                            "TELEGRAM_VOICE_HELPER": str(unreadable),
                            "TELEGRAM_VOICE_DIR": str(vdir),
                        })
                finally:
                    unreadable.chmod(0o600)

    def test_launcher_rule_alert_push_strict_0_1_and_ignores_alert_chat_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = self._base_env(tmp)
            # TELEGRAM_ALERT_CHAT_IDS is ignored regardless of value.
            self.assertTrue(load_office_config({**base, "TELEGRAM_ALERT_CHAT_IDS": ""}).alert_push)
            self.assertTrue(load_office_config({**base, "TELEGRAM_ALERT_CHAT_IDS": "999,-100"}).alert_push)
            self.assertFalse(load_office_config({**base, "H_UI_OFFICE_ALERT_PUSH": "0", "TELEGRAM_ALERT_CHAT_IDS": "42"}).alert_push)
            self.assertTrue(load_office_config({**base, "H_UI_OFFICE_ALERT_PUSH": "1"}).alert_push)
            for bad in ("", " 0", "1 ", "true", "false", "yes", "2"):
                with self.subTest(bad=bad):
                    with self.assertRaises(OfficeConfigError):
                        load_office_config({**base, "H_UI_OFFICE_ALERT_PUSH": bad})

    def test_launcher_rule_urls_loopback_hosts_ports_and_no_query_fragment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = self._base_env(tmp)
            for host_url in ("http://127.0.0.1:1", "http://localhost:8080", "http://[::1]:65535"):
                cfg = load_office_config({**base, "BACKEND_URL": host_url, "TELEGRAM_API_BASE": host_url})
                self.assertEqual(cfg.backend_url, host_url)
                self.assertEqual(cfg.telegram_api_base, host_url)
            bad_cases = [
                {"BACKEND_URL": "http://172.16.1.34:8080"},
                {"BACKEND_URL": "http://127.0.0.1:0"},
                {"BACKEND_URL": "https://[::1"},
                {"BACKEND_URL": "https://é.invalid"},
                {"TELEGRAM_API_BASE": "http://[::1"},
                {"BACKEND_URL": "http://127.0.0.1:65536"},
                {"BACKEND_URL": "http://127.0.0.1:"},
                {"BACKEND_URL": "http://127.0.0.1:8080?x=1"},
                {"BACKEND_URL": "http://127.0.0.1:8080?"},
                {"BACKEND_URL": "http://127.0.0.1:8080#frag"},
                {"BACKEND_URL": "http://127.0.0.1:8080#"},
                {"BACKEND_URL": " http://127.0.0.1:8080"},
                {"BACKEND_URL": "https://user:pass@172.16.1.34:8080"},
                {"BACKEND_CA_FILE": str(Path(tmp) / "missing.pem")},
                {"TELEGRAM_API_BASE": "https://127.0.0.1:8443"},
                {"TELEGRAM_API_BASE": "https://api.telegram.org"},
                {"TELEGRAM_API_BASE": "http://172.16.1.10:8080"},
                {"TELEGRAM_API_BASE": "http://127.0.0.1:0"},
                {"TELEGRAM_API_BASE": "http://127.0.0.1:65536"},
                {"TELEGRAM_API_BASE": "http://127.0.0.1:8080?q=1"},
                {"TELEGRAM_API_BASE": " http://127.0.0.1:8080"},
            ]
            for patch in bad_cases:
                with self.subTest(patch=patch):
                    with self.assertRaises(OfficeConfigError):
                        load_office_config({**base, **patch})

    def test_launcher_rule_backend_token_ascii_no_whitespace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = self._base_env(tmp)
            for bad in ("", " ", " tok", "tok ", "tok en", "tok\ten", "tok\nen", "tök"):
                with self.subTest(bad=bad):
                    with self.assertRaises(OfficeConfigError):
                        load_office_config({**base, "BACKEND_TOKEN": bad})

    def test_launcher_rule_bot_token_secret_8_to_128(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = self._base_env(tmp)
            self.assertEqual(load_office_config({**base, "TELEGRAM_BOT_TOKEN": "123:" + "a" * 8}).telegram_bot_token, "123:" + "a" * 8)
            self.assertEqual(load_office_config({**base, "TELEGRAM_BOT_TOKEN": "123:" + "A" * 128}).telegram_bot_token, "123:" + "A" * 128)
            for bad in ("0:abcdefgh", "001:abcdefgh", "123:" + "a" * 7, "123:" + "a" * 129, " 123:abcdefgh", "123:abcdefgh ", "123:abcd efgh"):
                with self.subTest(bad=bad):
                    with self.assertRaises(OfficeConfigError):
                        load_office_config({**base, "TELEGRAM_BOT_TOKEN": bad})

    def test_launcher_rule_participant_scope_and_backend_kind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = self._base_env(tmp)
            self.assertEqual(load_office_config(base).participant, DEFAULT_OFFICE_PARTICIPANT)
            self.assertEqual(load_office_config({**base, "H_UI_OFFICE_PARTICIPANT": "telegram"}).participant, "telegram")
            for patch in (
                {"H_UI_OFFICE_PARTICIPANT": ""},
                {"H_UI_OFFICE_PARTICIPANT": " telegram"},
                {"H_UI_OFFICE_PARTICIPANT": "Telegram"},
                {"H_UI_OFFICE_PARTICIPANT": "bad/name"},
                {"H_UI_OFFICE_PARTICIPANT": "host"},
                {"H_UI_OFFICE_PARTICIPANT": "12345"},
                {"BACKEND_KIND": "agent"},
                {"BACKEND_KIND": ""},
                {"H_UI_SCOPE": ""},
                {"H_UI_SCOPE": "missing-slash"},
                {"H_UI_SCOPE": "a/b/c"},
            ):
                with self.subTest(patch=patch):
                    with self.assertRaises(OfficeConfigError):
                        load_office_config({**base, **patch})

    def test_single_poller_lease_blocks_second_holder_and_releases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "office"
            lease1 = PollerLease(state_dir, "888111")
            try:
                with self.assertRaises(PollerLeaseError):
                    PollerLease(state_dir, "888111")
                # Different bot ID uses an independent lock file.
                lease_other = PollerLease(state_dir, "999222")
                lease_other.release()
            finally:
                lease1.release()
            # Re-acquirable after release.
            lease2 = PollerLease(state_dir, "888111")
            lease2.release()

    def test_isolated_import_has_zero_side_effects(self) -> None:
        code = (
            "import importlib.util, sys, threading\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "assert importlib.util.find_spec('h_ui.surfaces.telegram_office') is not None\n"
            "import h_ui.surfaces.telegram_office\n"
            "assert threading.active_count() == 1\n"
            "assert 'h_ui.office' not in sys.modules\n"
        )
        res = subprocess.run([sys.executable, "-I", "-c", code], env={}, capture_output=True, text=True, timeout=5.0, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)


class OfficeKeyboardAndFormatterTests(unittest.TestCase):
    def _snap(self, grants: frozenset[str] | None = None, *, selected: str = "tm-claude", can_broadcast: bool = True) -> Snapshot:
        return Snapshot(
            office="lab/poc",
            revision=3,
            agents=(
                Agent("tm-claude", "tmux", "working", paused=False, delivery_unverified=False, can_send=True, can_activity=True,
                      cli="claude", provider="local", accounts=("default", "work")),
                Agent("tm-codex", "tmux", "idle", paused=True, delivery_unverified=True, can_send=True, can_activity=False,
                      cli="codex", provider="local", accounts=("default",)),
                Agent("hl-claude", "headless", "idle", paused=False, delivery_unverified=False, can_send=True, can_activity=True,
                      cli="claude", provider="local", model="local-model", effort="high",
                      accounts=("default", "work"), can_new=True, can_cancel=True, can_history=True),
            ),
            selected_agent=selected,
            office_grants=grants
            if grants is not None
            else frozenset({
                "agents_read", "overview", "agents_admin", "providers",
                "board_read", "board_write", "broadcast", "alerts", "usage", "deliveries", "events_stream",
                "agents_switch_port",
            }),
            activity_enabled=True,
            active_turn_id=None,
            last_turn_id="t1",
            accounts={"claude": ("default", "work"), "codex": ("default",), "agy": ("default",)},
            can_broadcast=can_broadcast,
            retirable=("tm-codex", "hl-claude"),
            can_pause=True,
        )

    def test_parse_mention_and_office_input_and_unix_paths(self) -> None:
        self.assertEqual(parse_mention("@tm-claude check status"), ("tm-claude", "check status"))
        self.assertEqual(parse_mention("@TM-Codex"), ("tm-codex", ""))
        self.assertIsNone(parse_mention("hello @tm-claude"))
        self.assertIsNone(parse_mention("@12345 hi"))

        self.assertEqual(parse_office_input("/var/log/messages"), (None, "/var/log/messages"))
        self.assertEqual(parse_office_input("🎯 Agent: tm-claude"), ("agents", ""))
        self.assertEqual(parse_office_input("🎫 Add ticket"), ("ticket", ""))
        self.assertEqual(parse_office_input("⏯ Lifecycle"), ("lifecycle", ""))
        self.assertEqual(parse_office_input("🔀 Port"), ("port", ""))
        self.assertEqual(parse_office_input("/port bob"), ("port", "bob"))
        self.assertEqual(parse_office_input("➕ Hire"), ("hire", ""))
        self.assertEqual(parse_office_input("📢 Broadcast"), ("broadcast", ""))
        self.assertEqual(parse_office_input("✨ New chat"), ("new", ""))
        self.assertEqual(parse_office_input("🛠 Activity · On"), ("activity", ""))
        self.assertEqual(parse_office_input("/hire foo"), ("hire", "foo"))
        self.assertEqual(parse_office_input("/addticket alice"), ("ticket", "alice"))
        self.assertNotIn("hire", POC_STUB_COMMANDS)
        self.assertIn("watch", POC_STUB_COMMANDS)
        self.assertIn("run", POC_STUB_COMMANDS)

        self.assertEqual(valid_hire_name("worker-1"), "worker-1")
        self.assertIsNone(valid_hire_name("host"))
        self.assertIsNone(valid_hire_name("api"))
        self.assertIsNone(valid_hire_name("12345"))
        self.assertIsNone(valid_hire_name("Bad_Name"))

    def test_grant_gating_picker_64_byte_cap_and_formatters(self) -> None:
        full_tmux = self._snap(selected="tm-claude")
        kb = build_office_keyboard(full_tmux)
        flat = [btn for row in kb["keyboard"] for btn in row]
        self.assertIn("🎯 Agent: tm-claude", flat)
        self.assertIn("📋 Overview", flat)
        self.assertIn("🎫 Add ticket", flat)
        self.assertIn("⏯ Lifecycle", flat)
        self.assertIn("➕ Hire", flat)
        self.assertIn("🔀 Port", flat)
        self.assertIn("🔔 Alerts", flat)
        self.assertIn("📢 Broadcast", flat)
        self.assertIn("📊 Usage", flat)
        # New chat hidden on tmux target.
        self.assertNotIn("✨ New chat", flat)
        tmux_cmds = [c["command"] for c in build_office_commands(full_tmux)]
        self.assertNotIn("new", tmux_cmds)
        self.assertNotIn("forget", tmux_cmds)
        self.assertNotIn("history", tmux_cmds)
        for c in ("board", "ticket", "lifecycle", "hire", "port", "broadcast", "dead", "accounts"):
            self.assertIn(c, tmux_cmds)

        # New chat & history shown on eligible headless target.
        full_live = self._snap(selected="hl-claude")
        flat_live = [btn for row in build_office_keyboard(full_live)["keyboard"] for btn in row]
        self.assertIn("✨ New chat", flat_live)
        live_cmds = [c["command"] for c in build_office_commands(full_live)]
        self.assertIn("new", live_cmds)
        self.assertIn("forget", live_cmds)
        self.assertIn("history", live_cmds)

        minimal = self._snap(grants=frozenset({"agents_read"}), can_broadcast=False)
        kb_min = build_office_keyboard(minimal)
        flat_min = [btn for row in kb_min["keyboard"] for btn in row]
        for hidden in ("⏯ Lifecycle", "➕ Hire", "🔀 Port", "🎫 Add ticket", "📢 Broadcast", "🔔 Alerts", "📊 Usage"):
            self.assertNotIn(hidden, flat_min)

        cmd_names = [c["command"] for c in build_office_commands(minimal)]
        for hidden_cmd in ("lifecycle", "hire", "port", "board", "ticket", "broadcast", "usage", "alerts"):
            self.assertNotIn(hidden_cmd, cmd_names)

        # 63-char agent names stay well under Telegram's 64-byte callback_data limit.
        long_items = [(f"a{'x' * 60}{i:02d}", {"agent": f"a{'x' * 60}{i:02d}"}) for i in range(10)]
        _txt, markup, actions, _tok, pages = build_picker("Pick agent", long_items, page=0)
        self.assertEqual(pages, 2)
        for cb in actions:
            self.assertLessEqual(len(cb.encode("utf-8")), 64)
        self.assertTrue(markup["inline_keyboard"])

        tickets = (
            Ticket("tm-claude", "a1b2c3d4e5f6", "doing", "Fix BGP flap", "desc", "high"),
            Ticket("tm-claude", "b2c3d4e5f6a1", "todo", "Write docs", "desc", None),
            Ticket("tm-claude", "c3d4e5f6a1b2", "done", "Old task", "desc", None),
        )
        ov = format_overview(full_tmux, tickets)
        self.assertIn("tm-claude", ov)
        self.assertIn("paused", ov)
        self.assertIn("doing: Fix BGP flap", ov)

        st = format_status(full_live, Status("hl-claude", ingress=2, egress=1, dead=3, stalled=True, delivery_unverified=True))
        self.assertIn("lab/poc", st)
        self.assertIn("model=local-model", st)
        self.assertIn("ingress=2, egress=1, dead=3", st)
        self.assertIn("ingress stalled", st)
        self.assertIn("delivery unverified", st)

        acc_txt = format_accounts(full_tmux)
        self.assertIn("claude: default, work", acc_txt)
        self.assertIn("Read-only discovery", acc_txt)

        brd_txt = format_board(tickets, "tm-claude")
        self.assertIn("Fix BGP flap [high]", brd_txt)
        self.assertIn("Write docs", brd_txt)
        self.assertIn("Done: 1", brd_txt)

        dead_txt = format_dead("host", (DeadLetter(0, True, "0123456789abcdef", "Message", "api", "host", 128),))
        self.assertIn("#0, Message, api -> host, id=0123456789ab, 128 B", dead_txt)

        hist_txt = format_history("hl-claude", (Turn("user", "ping", 100), Turn("assistant", "pong", 101)))
        self.assertIn("ping", hist_txt)
        self.assertIn("pong", hist_txt)

        self.assertIn("delivered", format_delivery(Delivery("0" * 32, "delivered", "pending", (("tm-claude", "ingress"),))))
        self.assertIn("$1.2500", format_usage(Usage(1.25, ({"agent": "tm-claude", "usd": 1.25},), ({"agent": "hl-1", "runs": 3},))))
        # Unpriced local model: shows token counts + 'cost unknown', never '$0.0000' or 'headless_runs=0'.
        unpriced = format_usage(Usage(
            0.0,
            ({"agent": "alice", "usd": 0.0, "headless_runs": 0}, {"agent": "bob", "usd": 0.0, "headless_runs": 2}),
            ({"agent": "bob", "runs": 2, "usage": {"input_tokens": 5000, "output_tokens": 1200}, "usage_is_incomplete": True},),
            ({"agent": "alice", "input": 12000, "cache_read": 4000, "cache_write": 0, "output": 3200, "unpriced": True},),
        ))
        self.assertIn("Total USD: cost unknown", unpriced)
        self.assertNotIn("$0.0000", unpriced)
        self.assertNotIn("headless_runs=0", unpriced)
        self.assertIn("alice: cost unknown, 12000 in / 3200 out tokens, cache_read=4000", unpriced)
        self.assertIn("bob: cost unknown, 2 runs, 5000 in / 1200 out tokens, partial", unpriced)
        # Missing total_usd also renders 'cost unknown'.
        self.assertIn("Total USD: cost unknown", format_usage(Usage(None, ({"agent": "alice"},))))
        # Mixed priced + unpriced preserves priced total and labels only the unpriced agent as 'cost unknown'.
        mixed = format_usage(Usage(
            1.25,
            ({"agent": "alice", "usd": 1.25, "headless_runs": 0}, {"agent": "bob", "usd": 0.0, "headless_runs": 0}),
            (),
            (
                {"agent": "alice", "input": 10000, "output": 2500, "usd": 1.25, "unpriced": False},
                {"agent": "bob", "input": 8000, "output": 1500, "unpriced": True},
            ),
        ))
        self.assertIn("Total USD: $1.2500", mixed)
        self.assertIn("alice: $1.2500, 10000 in / 2500 out tokens", mixed)
        self.assertIn("bob: cost unknown, 8000 in / 1500 out tokens", mixed)
        self.assertNotIn("$0.0000", mixed)
        self.assertNotIn("headless_runs=0", mixed)
        al = Alert("a1", "stalled", "tm-claude", "2026-12-21T22:00:00Z")
        self.assertIn("stalled", format_alert(al))
        self.assertIn("tm-claude", format_alerts([al]))
        self.assertIn("Send a message, photo, or document", format_help(full_tmux))
        self.assertIn("Use h-mesh CLI for ticket edits/deletes", format_help(full_tmux))


if __name__ == "__main__":
    unittest.main()
