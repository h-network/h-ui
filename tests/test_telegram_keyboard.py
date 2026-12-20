"""Tests for capability-driven Telegram keyboards, slash parsing, pickers, and formatters."""
from __future__ import annotations

from types import SimpleNamespace
import unittest

from h_ui.core import TurnTerminal
from h_ui.surfaces.telegram.keyboard import (
    build_commands,
    build_keyboard,
    build_picker,
    compact_target_callback,
    format_alert,
    format_alerts,
    format_board,
    format_help,
    format_overview,
    format_status,
    format_usage,
    memory_choices,
    parse_command,
)
from h_ui.surfaces.telegram.surface import REPLY_UNAVAILABLE_TEXT, UNCERTAIN_TEXT, TelegramSurface


def _agent_snapshot(
    *,
    activity: bool = True,
    multi_cli: bool = True,
    fixed_model: str | None = None,
    active_session: Any = "default",
):
    if fixed_model:
        model_caps = SimpleNamespace(mode="fixed", fixed=fixed_model, choices=())
        actions = {
            "submit",
            "cancel",
            "list_sessions",
            "select_session",
            "rename_session",
            "delete_session",
            "new_session",
            "activity",
            "effort",
            "memory",
            "usage",
        }
        eff_model = fixed_model
    else:
        model_caps = SimpleNamespace(mode="allowed", fixed=None, choices=("claude-sonnet", "claude-opus"))
        actions = {
            "submit",
            "cancel",
            "list_sessions",
            "select_session",
            "rename_session",
            "delete_session",
            "new_session",
            "activity",
            "model",
            "effort",
            "memory",
            "usage",
        }
        eff_model = "Default"
    caps = SimpleNamespace(
        tuning=SimpleNamespace(model=model_caps, efforts=("", "low", "high")),
        limits=SimpleNamespace(history_turns=SimpleNamespace(default=3, max=10)),
    )
    targets = [
        SimpleNamespace(
            id="claude",
            label="claude",
            port_type="cli",
            cli="claude",
            presence="idle",
            caps=caps,
            effective_actions=actions,
        )
    ]
    if multi_cli:
        targets.append(
            SimpleNamespace(
                id="codex",
                label="codex",
                port_type="cli",
                cli="codex",
                presence="idle",
                caps=caps,
                effective_actions=actions,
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
        active_session=(
            SimpleNamespace(id="s1", label="Chat 1", active=True) if active_session == "default" else active_session
        ),
        tuning=SimpleNamespace(
            model=None,
            effort="high",
            profile=None,
            history_turns=3,
            effective_model=eff_model,
            effective_effort="high",
            effective_memory="3 turns",
        ),
        preferences=SimpleNamespace(activity=activity),
        active_turn=None,
    )


def _mesh_snapshot(*, selected_id: str = "dev-1"):
    hl_caps = SimpleNamespace(
        tuning=SimpleNamespace(
            model=SimpleNamespace(mode="fixed", fixed="qwen4-35b-a3b-obliterated", choices=()),
            efforts=(),
        ),
        limits=SimpleNamespace(history_turns=None),
    )
    tm_caps = SimpleNamespace(
        tuning=SimpleNamespace(
            model=SimpleNamespace(mode="none", fixed=None, choices=()),
            efforts=(),
        ),
        limits=SimpleNamespace(history_turns=None),
    )
    t1 = SimpleNamespace(
        id="dev-1",
        label="dev-1",
        port_type="headless",
        cli="claude",
        presence="idle",
        caps=hl_caps,
        effective_actions={"submit", "cancel", "new_session", "activity"},
    )
    t2 = SimpleNamespace(
        id="ops-2",
        label="ops-2",
        port_type="tmux",
        cli="claude",
        presence="working",
        caps=tm_caps,
        effective_actions={"submit", "activity"},
    )
    eff_model = "qwen4-35b-a3b-obliterated" if selected_id == "dev-1" else "Default"
    return SimpleNamespace(
        chat_id="11",
        backend=SimpleNamespace(
            kind="mesh",
            permissions_policy=None,
            effective_office_actions={"overview", "agents_read"},
        ),
        targets=(t1, t2),
        selected_target_id=selected_id,
        active_session=None,
        tuning=SimpleNamespace(
            model=None,
            effort=None,
            profile=None,
            history_turns=None,
            effective_model=eff_model,
            effective_effort="Default",
            effective_memory="Default",
        ),
        preferences=SimpleNamespace(activity=True),
        active_turn=None,
    )


class TelegramKeyboardTests(unittest.TestCase):
    def test_parse_command_distinguishes_commands_sticky_buttons_and_unix_paths(self):
        self.assertEqual(parse_command("/status@my_bot"), ("status", ""))
        self.assertEqual(parse_command("/activity off"), ("activity", "off"))
        self.assertEqual(parse_command("🤖 Claude ●"), ("cli:claude", ""))
        self.assertEqual(parse_command("🎛 Model · Default"), ("model", ""))
        self.assertEqual(parse_command("⚡ Effort · high"), ("effort", ""))
        self.assertEqual(parse_command("🧠 Memory · 3 turns"), ("memory", ""))
        self.assertEqual(parse_command("🧠 Recall · ✓"), ("recall", ""))
        self.assertEqual(parse_command("📊 Usage"), ("usage", ""))
        self.assertEqual(parse_command("⚙️ Settings"), ("settings", ""))
        self.assertEqual(parse_command("🛠 Activity · Off"), ("activity", ""))
        self.assertEqual(parse_command("🎯 Agent · dev-1"), ("agents", ""))
        self.assertEqual(parse_command("🎫 Add ticket"), ("addticket", ""))
        self.assertEqual(parse_command("⏯ Lifecycle"), ("lifecycle", ""))
        self.assertEqual(parse_command("➕ Hire"), ("hire", ""))
        self.assertEqual(parse_command("📢 Broadcast"), ("broadcast", ""))
        self.assertEqual(parse_command("🙈 Hide menu"), ("hide", ""))
        for prompt in ("/var/log/messages is missing", "/tmp/file.json", "hello world"):
            self.assertEqual(parse_command(prompt), (None, ""))

    def test_agent_full_keyboard_fixed_model_and_settings_view(self):
        agent_snap = _agent_snapshot(activity=False)
        kb = build_keyboard(agent_snap)
        self.assertTrue(kb["resize_keyboard"] and kb["is_persistent"])
        labels = [b["text"] for row in kb["keyboard"] for b in row]
        self.assertIn("🤖 Claude ●", labels)
        self.assertIn("⚙️ Codex", labels)
        self.assertIn("🎛 Model · Default", labels)
        self.assertIn("⚡ Effort · high", labels)
        self.assertIn("🧠 Memory · 3 turns", labels)
        self.assertIn("📊 Usage", labels)
        self.assertIn("📂 Sessions", labels)
        self.assertIn("✨ New chat", labels)
        self.assertIn("🛠 Activity · Off", labels)
        self.assertIn("⚙️ Settings", labels)
        self.assertNotIn("📋 Overview", labels)
        cmd_names = [c["command"] for c in build_commands(agent_snap)]
        for expected in ("model", "effort", "memory", "recall", "usage", "settings", "sessions", "rename", "delete", "new"):
            self.assertIn(expected, cmd_names)

        help_text = format_help(agent_snap)
        self.assertIn("/rename Name", help_text)
        self.assertIn("/delete", help_text)
        self.assertIn("/sessions", help_text)
        self.assertIn("/new", help_text)

        empty_snap = _agent_snapshot(active_session=None)
        self.assertIn("Session · No active chat", format_status(empty_snap))

        mesh_help = format_help(_mesh_snapshot(selected_id="dev-1"))
        self.assertIn("/overview", mesh_help)
        self.assertNotIn("/rename", mesh_help)
        self.assertNotIn("/delete", mesh_help)
        mesh_cmds = [c["command"] for c in build_commands(_mesh_snapshot(selected_id="dev-1"))]
        self.assertNotIn("rename", mesh_cmds)
        self.assertNotIn("delete", mesh_cmds)
        self.assertNotIn("overview", cmd_names)

        # Fixed local-inference model is shown read-only even though "model" is not in effective_actions.
        fixed_snap = _agent_snapshot(fixed_model="qwen4-35b-a3b-obliterated")
        f_labels = [b["text"] for row in build_keyboard(fixed_snap)["keyboard"] for b in row]
        self.assertTrue(any(lbl.startswith("🎛 Model · qwen4-35b") for lbl in f_labels))
        status_text = format_status(fixed_snap, settings_view=True)
        self.assertIn("Model · qwen4-35b-a3b-obliterated (fixed)", status_text)
        self.assertIn("Change command permissions at the service.", status_text)

    def test_mesh_keyboard_hides_unsupported_controls_and_shows_fixed_model_when_present(self):
        # Headless agent with fixed local model: shows fixed Model + Overview + New chat; hides Effort/Memory/Usage/Sessions.
        hl_snap = _mesh_snapshot(selected_id="dev-1")
        hl_labels = [b["text"] for row in build_keyboard(hl_snap)["keyboard"] for b in row]
        self.assertIn("🎯 Agent · dev-1", hl_labels)
        self.assertTrue(any(lbl.startswith("🎛 Model · qwen4-35b") for lbl in hl_labels))
        self.assertIn("📋 Overview", hl_labels)
        self.assertIn("✨ New chat", hl_labels)
        self.assertIn("⚙️ Settings", hl_labels)
        for forbidden in ("⚡ Effort", "🧠 Memory", "📊 Usage", "📂 Sessions"):
            self.assertFalse(any(lbl.startswith(forbidden) for lbl in hl_labels), hl_labels)

        # tmux agent (model.mode=none, no new_session): hides Model and New chat too.
        tm_snap = _mesh_snapshot(selected_id="ops-2")
        tm_labels = [b["text"] for row in build_keyboard(tm_snap)["keyboard"] for b in row]
        self.assertFalse(any(lbl.startswith("🎛 Model") for lbl in tm_labels), tm_labels)
        self.assertNotIn("✨ New chat", tm_labels)
        tm_cmds = [c["command"] for c in build_commands(tm_snap)]
        self.assertNotIn("model", tm_cmds)
        self.assertNotIn("effort", tm_cmds)
        self.assertNotIn("memory", tm_cmds)
        self.assertNotIn("usage", tm_cmds)

        entries = [
            SimpleNamespace(target=hl_snap.targets[0], doing="Fix login"),
            SimpleNamespace(target=SimpleNamespace(id="ops-2", label="ops-2", port_type="tmux", presence="working", delivery_unverified=True), doing=None),
        ]
        ov = format_overview(entries, hl_snap.selected_target_id)
        self.assertIn("dev-1 [headless] — idle · doing: Fix login", ov)
        self.assertIn("⚠️ delivery unverified", ov)

        # Office read grants add Alerts button and /board + /alerts commands (write controls stay hidden).
        hl_snap.backend.effective_office_actions = {"overview", "agents_read", "board_read", "alerts", "usage"}
        read_labels = [b["text"] for row in build_keyboard(hl_snap)["keyboard"] for b in row]
        self.assertIn("🔔 Alerts", read_labels)
        for hidden_write in ("🎫 Add ticket", "⏯ Lifecycle", "📢 Broadcast"):
            self.assertNotIn(hidden_write, read_labels)
        read_cmds = [c["command"] for c in build_commands(hl_snap)]
        self.assertIn("board", read_cmds)
        self.assertIn("alerts", read_cmds)
        for hidden_cmd in ("addticket", "lifecycle", "broadcast", "hire", "retire"):
            self.assertNotIn(hidden_cmd, read_cmds)
        self.assertIn("@agent", format_help(hl_snap))

        # Office write grants without providers reveal Add ticket, Lifecycle, Retire and Broadcast (never Hire).
        hl_snap.backend.effective_office_actions = {
            "overview",
            "agents_read",
            "board_read",
            "board_write",
            "agents_admin",
            "alerts",
            "broadcast",
            "usage",
        }
        write_labels = [b["text"] for row in build_keyboard(hl_snap)["keyboard"] for b in row]
        self.assertIn("🎫 Add ticket", write_labels)
        self.assertIn("⏯ Lifecycle", write_labels)
        self.assertIn("📢 Broadcast", write_labels)
        self.assertNotIn("➕ Hire", write_labels)
        write_cmds = [c["command"] for c in build_commands(hl_snap)]
        for expected in ("addticket", "lifecycle", "retire", "broadcast"):
            self.assertIn(expected, write_cmds)
        self.assertNotIn("hire", write_cmds)

        # Adding providers grant alongside agents_admin enables Hire too.
        hl_snap.backend.effective_office_actions = set(hl_snap.backend.effective_office_actions) | {"providers"}
        hire_labels = [b["text"] for row in build_keyboard(hl_snap)["keyboard"] for b in row]
        self.assertIn("➕ Hire", hire_labels)
        hire_cmds = [c["command"] for c in build_commands(hl_snap)]
        self.assertIn("hire", hire_cmds)
        write_help = format_help(hl_snap)
        self.assertIn("/addticket", write_help)
        self.assertIn("/lifecycle", write_help)
        self.assertIn("/hire", write_help)
        self.assertIn("/retire", write_help)
        self.assertIn("/broadcast", write_help)

        # Standalone h-agent never exposes Hire or Retire even if office_actions were populated.
        agent_snap = _agent_snapshot()
        agent_cmds = [c["command"] for c in build_commands(agent_snap)]
        self.assertNotIn("hire", agent_cmds)
        self.assertNotIn("retire", agent_cmds)

        board_text = format_board(
            [
                SimpleNamespace(
                    target=hl_snap.targets[0],
                    doing=("Build surface",),
                    todo=("Add tests", "Ship docs"),
                    hold=(),
                    done_count=4,
                ),
                SimpleNamespace(
                    target=hl_snap.targets[1],
                    doing=(),
                    todo=(),
                    hold=(),
                    done_count=0,
                ),
            ],
            selected_target_id="dev-1",
        )
        self.assertIn("● dev-1 [headless] — idle", board_text)
        self.assertIn("doing: Build surface", board_text)
        self.assertIn("todo (2):", board_text)
        self.assertIn("done: 4", board_text)
        self.assertIn("(empty board)", board_text)

        alert = SimpleNamespace(
            chat_id="11",
            kind="stalled",
            target_id="dev-1",
            target_label="dev-1",
            detail="working for 5m without output",
            ts="2026-12-20T00:00:00Z",
        )
        self.assertIn("⏰ Alert · stalled · dev-1", format_alert(alert))
        self.assertIn("Recent office alerts:", format_alerts([alert]))
        self.assertEqual(format_alerts([]), "No recent office alerts.")

    def test_memory_choices_and_usage_formatting(self):
        self.assertEqual([v for v, _ in memory_choices(5)], [None, 0, 1, 2, 3, 4, 5])
        self.assertEqual([v for v, _ in memory_choices(12)], [None, 0, 1, 2, 3, 4, 5, 10])

        empty = SimpleNamespace(last_run=None, session_totals={}, office_summary=None)
        self.assertEqual(format_usage(empty), "No runs in this session since startup.")

        populated = SimpleNamespace(
            last_run=SimpleNamespace(label="claude", incomplete=True, counters={"input_tokens": 12, "output_tokens": 5}),
            session_totals={"claude": {"input_tokens": 20, "output_tokens": 9}},
            office_summary=None,
        )
        rendered = format_usage(populated, target_labels={"claude": "🤖 Claude"})
        self.assertIn("claude · Last run (partial)", rendered)
        self.assertIn("input_tokens: 12", rendered)
        self.assertIn("🤖 Claude · session token counts since startup", rendered)
        self.assertIn("input_tokens: 20", rendered)

        mesh_usage = SimpleNamespace(
            last_run=None,
            session_totals={},
            office_summary=SimpleNamespace(
                total_usd=1.25,
                by_target=(
                    SimpleNamespace(
                        label="hl-claude",
                        usd=None,
                        runs=2,
                        counters={"input_tokens": 150.0},
                        incomplete=False,
                    ),
                    SimpleNamespace(
                        label="tm-claude",
                        usd=1.25,
                        runs=0,
                        counters={},
                        incomplete=True,
                    ),
                ),
            ),
        )
        mesh_rendered = format_usage(mesh_usage)
        self.assertIn("Office usage · total: $1.25", mesh_rendered)
        self.assertIn("- hl-claude: 2 runs", mesh_rendered)
        self.assertIn("  input_tokens: 150", mesh_rendered)
        self.assertIn("- tm-claude: $1.2500, partial", mesh_rendered)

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

        ev_storage = TurnTerminal(
            "11", "t3", "failed", "kept answer", error_code="storage_failed", warnings=("storage_failed",)
        )
        self.assertEqual(
            TelegramSurface._format_terminal(ev_storage, None),
            ("Could not save this exchange.\n\nkept answer", True),
        )

        ev_uncertain = TurnTerminal("11", "t4", "uncertain")
        self.assertEqual(TelegramSurface._format_terminal(ev_uncertain, None), (UNCERTAIN_TEXT, False))


if __name__ == "__main__":
    unittest.main()
