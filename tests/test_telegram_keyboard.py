"""Unit tests for the greenfield 4-row keyboard, parser, pickers, and formatters."""
from __future__ import annotations

from dataclasses import dataclass, field
import unittest

from h_ui.surfaces.telegram.api import TELEGRAM_MAX_UTF16, utf16_len
from h_ui.surfaces.telegram.keyboard import (
    PAGE_SIZE,
    build_commands,
    build_keyboard,
    build_picker,
    format_help,
    format_history,
    format_settings,
    format_status,
    format_usage,
    memory_choices,
    nonce,
    parse_command,
    parse_input,
)


@dataclass(frozen=True)
class _Prov:
    name: str
    installed: bool = True
    available: bool = True
    reason: str | None = None
    streaming: str = "delta+message"
    efforts: tuple[str, ...] = ("", "low", "medium", "high")
    model_fixed: str | None = None
    model_allowed: tuple[str, ...] | None = None
    model_preferences: tuple[str, ...] = ()
    accounts: tuple = ()
    profiles: tuple = ()


@dataclass(frozen=True)
class _Limits:
    turns_default: int = 3
    turns_max: int = 64
    budget_bytes_default: int = 30720
    budget_bytes_max: int = 1048576
    age_seconds_default: int | None = None
    age_seconds_max: int = 86399999913600


@dataclass(frozen=True)
class _Settings:
    skip_permissions: bool = True
    mcp_injection: bool = True
    capture: bool = False
    idle_compaction: bool = False
    claude_tools: tuple[str, ...] = ("Bash", "Read")
    local_endpoint: bool = False
    startup_profile: str = "default"


@dataclass(frozen=True)
class _Tuning:
    model: str | None = None
    effort: str | None = None
    history_turns: int | None = None
    history_budget_bytes: int | None = None
    history_age: str | None = None


@dataclass(frozen=True)
class _Snap:
    chat_id: str = "42"
    revision: int = 1
    startup_session: str = "research"
    default_provider: str = "claude"
    providers: tuple = field(default_factory=lambda: (_Prov("claude"), _Prov("codex"), _Prov("agy", installed=False, available=False, reason="not_installed")))
    settings: _Settings = field(default_factory=_Settings)
    history_limits: _Limits = field(default_factory=_Limits)
    selected_provider: str | None = "claude"
    tuning: _Tuning = field(default_factory=_Tuning)
    activity_enabled: bool = True
    active_turn_id: str | None = None
    effective_actions: frozenset[str] = field(
        default_factory=lambda: frozenset({"submit", "cancel", "activity", "cli", "model", "effort", "memory", "usage", "history"})
    )


class TelegramKeyboardTests(unittest.TestCase):
    def test_parse_command_vs_parse_input_and_unix_paths(self) -> None:
        # parse_command stays slash-only (never treats sticky labels or Unix paths as commands).
        self.assertEqual(parse_command("/start"), ("start", ""))
        self.assertEqual(parse_command("/model@MyBot sonnet"), ("model", "sonnet"))
        self.assertEqual(parse_command("/var/log/messages check"), (None, ""))
        self.assertEqual(parse_command("🤖 Claude"), (None, ""))

        # parse_input recognizes slash commands AND current/stale sticky button taps.
        self.assertEqual(parse_input("/var/log/messages check"), (None, ""))
        self.assertEqual(parse_input("🤖 Claude"), ("cli:claude", ""))
        self.assertEqual(parse_input("🤖 Claude ●"), ("cli:claude", ""))
        self.assertEqual(parse_input("⚙️ Codex"), ("cli:codex", ""))
        self.assertEqual(parse_input("🎛 Model · stale-model"), ("model", ""))
        self.assertEqual(parse_input("⚡ Effort · CLI default"), ("effort", ""))
        self.assertEqual(parse_input("🧠 Memory · Off"), ("memory", ""))
        self.assertEqual(parse_input("📊 Usage"), ("usage", ""))
        self.assertEqual(parse_input("🛠 Activity · Off"), ("activity", ""))
        self.assertEqual(parse_input("⚙️ Settings"), ("settings", ""))
        self.assertEqual(parse_input("❓ Help"), ("help", ""))
        self.assertEqual(parse_input("🙈 Hide menu"), ("hide", ""))

    def test_four_row_keyboard_and_fixed_model_and_hidden_controls(self) -> None:
        snap = _Snap()
        kb = build_keyboard(snap)
        self.assertTrue(kb["resize_keyboard"])
        self.assertTrue(kb["is_persistent"])
        self.assertEqual(len(kb["keyboard"]), 4)
        # Row 1: usable CLIs only (agy excluded), active marked with ●.
        self.assertEqual(kb["keyboard"][0], ["🤖 Claude ●", "⚙️ Codex"])
        self.assertEqual(kb["keyboard"][1], ["🎛 Model · Default", "⚡ Effort · Default"])
        self.assertEqual(kb["keyboard"][2], ["🧠 Memory · Default", "📊 Usage"])
        self.assertEqual(kb["keyboard"][3], ["🛠 Activity · On", "⚙️ Settings", "❓ Help", "🙈 Hide menu"])

        # Fixed model shows read-only label even without "model" in effective_actions; single usable CLI hides row 1.
        snap_fixed = _Snap(
            providers=(_Prov("claude", model_fixed="qwen4-35b"),),
            tuning=_Tuning(effort="", history_turns=0),
            activity_enabled=False,
            effective_actions=frozenset({"submit", "cancel", "activity", "effort", "memory", "usage"}),
        )
        kb2 = build_keyboard(snap_fixed)
        self.assertEqual(len(kb2["keyboard"]), 3)
        self.assertEqual(kb2["keyboard"][0], ["🎛 Model · qwen4-35b", "⚡ Effort · CLI default"])
        self.assertEqual(kb2["keyboard"][1], ["🧠 Memory · Off", "📊 Usage"])
        self.assertEqual(kb2["keyboard"][2], ["🛠 Activity · Off", "⚙️ Settings", "❓ Help", "🙈 Hide menu"])

        # Never shows session management buttons.
        flat = [btn for row in kb["keyboard"] for btn in row]
        self.assertFalse(any("Session" in b or "New chat" in b for b in flat))

        cmds = [c["command"] for c in build_commands(snap)]
        self.assertIn("history", cmds)
        self.assertNotIn("sessions", cmds)
        self.assertNotIn("new", cmds)
        self.assertNotIn("rename", cmds)
        self.assertNotIn("delete", cmds)

    def test_picker_pagination_and_64_byte_callback_limit(self) -> None:
        items = [(f"model-with-a-very-long-name-{i}-{'x' * 60}", {"kind": "model", "value": i}) for i in range(15)]
        text, markup, actions, tok, total_pages = build_picker("Choose model", items, page=0)
        self.assertEqual(total_pages, 3)
        self.assertIn("(1/3)", text)
        self.assertEqual(len(markup["inline_keyboard"]), PAGE_SIZE + 1)
        for cb in actions:
            self.assertLessEqual(len(cb.encode("utf-8")), 64)
            self.assertTrue(cb.startswith(tok + ":"))
        self.assertEqual(len(nonce()), 12)

    def test_formatters_status_settings_usage_memory_history_and_help(self) -> None:
        snap = _Snap()
        st = format_status(snap)
        self.assertIn("CLI: claude (Idle)", st)
        self.assertIn("Session: research", st)
        self.assertIn("agy (not installed)", st)

        cfg_txt = format_settings(snap)
        self.assertIn("Host settings (read-only):", cfg_txt)
        self.assertIn("Manage sessions and host settings on the CLI.", cfg_txt)

        choices = memory_choices(_Limits(turns_default=3, turns_max=10))
        self.assertEqual(choices[0][1], None)
        self.assertEqual(choices[1][1], 0)
        self.assertTrue(all(v is None or v <= 10 for _, v in choices))

        @dataclass(frozen=True)
        class _RunUsage:
            provider: str
            counters: dict
            usage_is_incomplete: bool = False
            model: str | None = None
            duration_ms: int | None = None
            history_turns_included: int | None = None
            history_truncated: bool | None = None

        @dataclass(frozen=True)
        class _UsageSnap:
            last_run: object
            session_totals_by_provider: dict

        self.assertEqual(format_usage(_UsageSnap(None, {})), "No usage recorded yet.")
        u_txt = format_usage(
            _UsageSnap(
                _RunUsage("claude", {"input_tokens": 120.0, "output_tokens": 35}, usage_is_incomplete=True, model="sonnet", duration_ms=412, history_turns_included=2, history_truncated=True),
                {"claude": {"input_tokens": 240, "output_tokens": 70}},
            )
        )
        self.assertIn("Last run (partial · claude · sonnet · 412 ms):", u_txt)
        self.assertIn("input_tokens: 120", u_txt)
        self.assertIn("history turns included: 2 (truncated)", u_txt)
        self.assertIn("Session totals (since startup):", u_txt)

        # Oversized 4 MiB exchange still clamps cleanly within TELEGRAM_MAX_UTF16.
        @dataclass(frozen=True)
        class _Ex:
            run_id: str
            prompt: str
            response: str
            completed_at: str

        @dataclass(frozen=True)
        class _Page:
            exchanges: tuple
            has_more: bool
            next_cursor: str | None

        h_txt = format_history(
            "research",
            _Page((_Ex("r1", "p" * 10000, "r" * 50000, "2026-12-21T10:00:00Z"),), True, "cur1"),
        )
        self.assertLessEqual(utf16_len(h_txt), TELEGRAM_MAX_UTF16)
        self.assertIn("History · research (page 1)", h_txt)

        help_txt = format_help(snap)
        self.assertIn("session: research", help_txt)
        self.assertIn("Manage sessions on the CLI.", help_txt)


if __name__ == "__main__":
    unittest.main()
