"""Standalone /capabilities rows through discovery and Telegram rendering."""

from dataclasses import replace
import unittest

from h_ui.adapters.agent_v1 import AgentV1, _discovery
from h_ui.core import ChatSnapshot, Preferences, SelectedTuning
from h_ui.surfaces.telegram.keyboard import (
    build_keyboard, build_target_picker, format_help, format_status, with_unavailable_clis,
)


def snapshot(providers):
    row = {
        "installed": True, "available": True, "streaming": "delta", "efforts": [""],
        "model": {"allowed": None, "preferences": [], "entitlement": "unverified"},
        "accounts": [], "profiles": [],
    }
    data = {
        "mode": "hosted",
        "limits": {"prompt_bytes": 1000, "history": {
            key: {"default": 3, "max": 8} for key in ("turns", "age_seconds", "budget_bytes")}},
        "providers": {name: {**row, **options} for name, options in providers.items()},
    }
    targets, unavailable = _discovery(data, "test")
    backend = replace(AgentV1.summary, unavailable_clis=unavailable)
    return ChatSnapshot("1", backend, targets, None, None, None, SelectedTuning(), Preferences(), None)


class AgentAvailabilityTests(unittest.TestCase):
    def test_only_usable_siblings_have_buttons_and_callback_values(self):
        snap = snapshot({
            "claude": {"accounts": [{"name": "optional", "state": "missing"}]},
            "codex": {"accounts": [{"name": "default", "state": "prepared"}]},
            "agy": {"available": False, "reason": "mcp_unsupported"},
            "grok": {"available": False, "reason": "account_unavailable"},
        })
        self.assertEqual([t.cli for t in snap.targets], ["claude", "codex"])
        menu = build_target_picker(snap)
        self.assertEqual([a["value"] for a in menu["actions"] if "value" in a],
                         [t.id for t in snap.targets])
        for markup in (build_keyboard(snap), menu["markup"]):
            self.assertIn("Claude", str(markup))
            self.assertNotRegex(str(markup), "Agy|Grok")
        for text in (format_status(snap), menu["text"]):
            self.assertIn("Agy unavailable · incompatible MCP settings", text)
            self.assertIn("Grok unavailable · default account unavailable", text)
        self.assertNotIn("Grok", with_unavailable_clis(snap, "", cli="agy"))

    def test_unknown_values_are_never_echoed_or_selectable(self):
        for value in (None, "private-detail\n/command", {"private-detail": True}, ["private-detail"]):
            with self.subTest(value_type=type(value)):
                snap = snapshot({
                    "agy": {"available": False, "reason": value},
                    "grok": {"accounts": [{"name": "private-name", "state": value}]},
                    "codex": {"reason": value},  # Contradictory availability.
                    "claude": {"accounts": [None]},
                })
                self.assertEqual(snap.targets, ())
                self.assertNotIn("private", repr(snap))
                self.assertNotRegex(str(build_keyboard(snap)), "Claude|Codex|Agy|Grok")
                for text in (format_help(snap), format_status(snap, settings_view=True)):
                    self.assertIn("Agy unavailable · unrecognized service response", text)
                    self.assertIn("Grok unavailable · unrecognized account state", text)
