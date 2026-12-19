"""Tests for capability-driven Telegram keyboards, slash parsing, and paginated inline pickers."""
from __future__ import annotations

from types import SimpleNamespace
import unittest

from h_ui.core import TurnTerminal
from h_ui.surfaces.telegram.keyboard import (
    build_commands,
    build_keyboard,
    build_picker,
    compact_target_callback,
    format_overview,
    format_status,
    parse_command,
)
from h_ui.surfaces.telegram.surface import REPLY_UNAVAILABLE_TEXT, UNCERTAIN_TEXT, TelegramSurface


def _agent_snapshot(*, activity: bool = True, multi_cli: bool = True):
    targets = [
        SimpleNamespace(
            id="claude",
            label="🤖 Claude",
            port_type="cli",
            cli="claude",
            presence="idle",
            effective_actions={"submit", "cancel", "list_sessions", "new_session", "activity"},
        )
    ]
    if multi_cli:
        targets.append(
            SimpleNamespace(
                id="codex",
                label="⚙️ Codex",
                port_type="cli",
                cli="codex",
                presence="idle",
                effective_actions={"submit", "cancel", "list_sessions", "new_session", "activity"},
            )
        )
    return SimpleNamespace(
        chat_id="11",
        backend=SimpleNamespace(
            kind="agent",
            permissions_policy="Controlled by external service",
            effective_office_actions=set(),
        ),
        targets=targets,
        selected_target_id="claude",
        active_session=SimpleNamespace(id="s1", label="Chat 1", active=True),
        preferences=SimpleNamespace(activity=activity),
        active_turn=None,
    )


def _mesh_snapshot():
    t1 = SimpleNamespace(
        id="dev-1",
        label="dev-1",
        port_type="headless",
        cli="claude",
        presence="idle",
        effective_actions={"submit", "cancel", "new_session", "activity"},
    )
    t2 = SimpleNamespace(
        id="ops-2",
        label="ops-2",
        port_type="openshell",
        cli="codex",
        presence="working",
        effective_actions={"submit", "cancel", "new_session", "activity"},
    )
    return SimpleNamespace(
        chat_id="11",
        backend=SimpleNamespace(
            kind="mesh",
            permissions_policy=None,
            effective_office_actions={"overview", "agents_read"},
        ),
        targets=(t1, t2),
        selected_target_id="dev-1",
        active_session=None,
        preferences=SimpleNamespace(activity=True),
        active_turn=None,
    )


class TelegramKeyboardTests(unittest.TestCase):
    def test_parse_command_distinguishes_commands_sticky_buttons_and_unix_paths(self):
        self.assertEqual(parse_command("/status@my_bot"), ("status", ""))
        self.assertEqual(parse_command("/activity off"), ("activity", "off"))
        self.assertEqual(parse_command("🤖 Claude ●"), ("cli:claude", ""))
        self.assertEqual(parse_command("🛠 Activity · Off"), ("activity", ""))
        self.assertEqual(parse_command("🎯 Agent · dev-1"), ("agents", ""))
        self.assertEqual(parse_command("🙈 Hide menu"), ("hide", ""))
        for prompt in ("/var/log/messages is missing", "/tmp/file.json", "hello world"):
            self.assertEqual(parse_command(prompt), (None, ""))

    def test_keyboard_and_commands_follow_effective_actions_for_agent_and_mesh(self):
        agent_snap = _agent_snapshot(activity=False)
        kb = build_keyboard(agent_snap)
        self.assertTrue(kb["resize_keyboard"] and kb["is_persistent"])
        labels = [b["text"] for row in kb["keyboard"] for b in row]
        self.assertIn("🤖 Claude ●", labels)
        self.assertIn("⚙️ Codex", labels)
        self.assertIn("📂 Sessions", labels)
        self.assertIn("✨ New chat", labels)
        self.assertIn("🛠 Activity · Off", labels)
        self.assertNotIn("📋 Overview", labels)
        cmd_names = [c["command"] for c in build_commands(agent_snap)]
        self.assertIn("sessions", cmd_names)
        self.assertNotIn("overview", cmd_names)
        self.assertNotIn("agents", cmd_names)
        self.assertIn("Chat 1", format_status(agent_snap))

        mesh_snap = _mesh_snapshot()
        mkb = build_keyboard(mesh_snap)
        mlabels = [b["text"] for row in mkb["keyboard"] for b in row]
        self.assertIn("🎯 Agent · dev-1", mlabels)
        self.assertIn("📋 Overview", mlabels)
        self.assertIn("✨ New chat", mlabels)
        self.assertNotIn("📂 Sessions", mlabels)
        mcmds = [c["command"] for c in build_commands(mesh_snap)]
        self.assertIn("overview", mcmds)
        self.assertIn("agents", mcmds)
        self.assertNotIn("sessions", mcmds)
        entries = [
            SimpleNamespace(target=mesh_snap.targets[0], doing="Fix login"),
            SimpleNamespace(target=mesh_snap.targets[1], doing=None),
        ]
        ov = format_overview(entries, mesh_snap.selected_target_id)
        self.assertIn("dev-1 [headless] — idle · doing: Fix login", ov)

    def test_picker_pagination_and_64_byte_callback_limit(self):
        long_agent = "a" * 63
        cb = compact_target_callback(long_agent)
        self.assertEqual(len(cb.encode("utf-8")), 18)
        self.assertLessEqual(len(cb.encode("utf-8")), 64)

        choices = [(f"id-{i}-" + "x" * 80, f"Choice {i}") for i in range(15)]
        pages = [build_picker("sessions", "Choose", choices, "id-2-" + "x" * 80, page=p) for p in range(3)]
        seen = []
        for menu in pages:
            buttons = [b for row in menu["markup"]["inline_keyboard"] for b in row]
            self.assertEqual(len(buttons), len(menu["actions"]))
            for idx, btn in enumerate(buttons):
                self.assertLessEqual(len(btn["callback_data"].encode("utf-8")), 64)
                act = menu["actions"][idx]
                if "value" in act:
                    seen.append(act["value"])
        self.assertEqual(seen, [c[0] for c in choices])
        self.assertIn("● Choice 2", [b["text"] for row in pages[0]["markup"]["inline_keyboard"] for b in row])

    def test_terminal_formatting_prioritizes_reply_unavailable_and_storage_failed(self):
        ev_reply_unavail = TurnTerminal("11", "t1", "completed", None, warnings=("reply_unavailable",))
        self.assertEqual(TelegramSurface._format_terminal(ev_reply_unavail, None), (REPLY_UNAVAILABLE_TEXT, False))

        ev_empty = TurnTerminal("11", "t2", "completed", "   \n")
        self.assertEqual(TelegramSurface._format_terminal(ev_empty, None), ("Completed without text.", False))

        ev_storage = TurnTerminal("11", "t3", "failed", "kept answer", error_code="storage_failed", warnings=("storage_failed",))
        self.assertEqual(
            TelegramSurface._format_terminal(ev_storage, None),
            ("Could not save this exchange.\n\nkept answer", True),
        )

        ev_uncertain = TurnTerminal("11", "t4", "uncertain")
        self.assertEqual(TelegramSurface._format_terminal(ev_uncertain, None), (UNCERTAIN_TEXT, False))


if __name__ == "__main__":
    unittest.main()
