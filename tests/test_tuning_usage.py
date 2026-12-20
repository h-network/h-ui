"""Pure selection, option policy, counter normalization and accounting checks."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from h_ui.adapters.agent_v1 import _caps, _result, _run_request
from h_ui.adapters.mesh_v2 import _office_usage
from h_ui.core import BackendSummary, TargetSummary, UiError
from h_ui.core.controller import effective_target
from h_ui.core.state import Index
from h_ui.core.tuning import select_target, selected_tuning, set_option, turn_options, validate_option
from h_ui.core.usage import UsageBook


def cli(name="claude", allowed=None, efforts=("", "high")):
    info = {"model": {"allowed": allowed, "preferences": [{"model": "suggested"}]},
            "efforts": list(efforts), "profiles": [], "accounts": [], "streaming": "delta"}
    limits = {"prompt_bytes": 1000, "history": {
        key: {"default": 3, "max": 8} for key in ("turns", "age_seconds", "budget_bytes")}}
    target = TargetSummary(name, name, "cli", "unknown", name, False,
                           _caps(info, limits), frozenset({"submit", "contexts"}))
    return effective_target(target, BackendSummary("agent", "1.0.0", True, "backend"))


class TuningTests(unittest.TestCase):
    def test_native_effort_and_disabled_memory_survive_wire_encoding(self):
        target = cli(allowed=["sonnet"])
        base = {"provider": target.cli, "conversation_id": "session", "prompt": "hello"}
        self.assertEqual(_run_request(target, "session", "hello", {}), base)
        opts = {"model": "sonnet", "effort": "", "history_turns": 0}
        self.assertEqual(_run_request(target, "session", "hello", opts), {**base, **opts})
        for invalid in ({"effort": None}, {"history_turns": None}, {"model": None},
                        {"model": "unknown"}, {"provider": "codex"}, {"conversation_id": "other"}):
            with self.assertRaises(UiError):
                _run_request(target, "session", "hello", invalid)

    def test_allowed_unrestricted_and_denied(self):
        target = cli()
        self.assertIn("model", target.effective_actions)
        validate_option(target.caps, "model", "other:release-1.0")
        for value in (None, "", "-name", "a" * 129, "a b", "a\n", [], True):
            with self.assertRaises(UiError):
                validate_option(target.caps, "model", value)
        restricted = cli(allowed=["first"], efforts=["high"])
        validate_option(restricted.caps, "model", "first")
        for key, value in (("model", "second"), ("effort", ""), ("effort", None),
                           ("history_turns", True), ("history_turns", 9), ("prompt", "unexpected")):
            with self.assertRaises(UiError):
                validate_option(restricted.caps, key, value)
        empty = cli(allowed=[], efforts=[])
        self.assertFalse({"effort", "model"} & empty.effective_actions)
        for key, value in (("model", "first"), ("effort", "high")):
            with self.assertRaises(UiError):
                validate_option(empty.caps, key, value)

    def test_switch_keeps_recall_and_conversation_but_resets_cli_overrides(self):
        with TemporaryDirectory() as root:
            a, b = cli(), cli("codex")
            index = Index(Path(root), "test", "owner")
            index.new("backend", named=True)
            session = index.active("backend")
            set_option(index, a, "model", "custom")
            set_option(index, a, "effort", "")
            set_option(index, a, "history_turns", 0)
            select_target(index, a)
            frozen = turn_options(index, a)
            self.assertEqual(frozen, {"model": "custom", "effort": "", "history_turns": 0})
            self.assertEqual(selected_tuning(index, a).effective_memory, "Off")
            select_target(index, b)
            index = Index(Path(root), "test", "owner")
            self.assertEqual(turn_options(index, b), {"history_turns": 0})
            self.assertEqual(index.active("backend"), session)
            set_option(index, b, "history_turns", None)
            self.assertEqual(turn_options(index, b), {})
            self.assertEqual(selected_tuning(index, b).effective_memory, "3 turns")
            self.assertEqual(frozen["history_turns"], 0)

    def test_narrowed_grants_and_mesh_do_not_apply_options(self):
        with TemporaryDirectory() as root:
            index = Index(Path(root), "test", "owner")
            target = cli()
            set_option(index, target, "model", "old-model")
            set_option(index, target, "effort", "high")
            self.assertEqual(turn_options(index, cli(allowed=["new-model"], efforts=["low"])), {})
            office = BackendSummary("mesh", "2.0", True, "target", office_grants=frozenset({"usage"}))
            mesh = effective_target(replace(target, port_type="headless"), office)
            self.assertFalse({"model", "effort", "memory", "usage"} & mesh.effective_actions)
            self.assertEqual(turn_options(index, mesh), {})


class UsageTests(unittest.TestCase):
    def test_partial_nested_usage_and_late_recovery_are_isolated(self):
        book = UsageBook()
        a, b = cli(), cli("codex")
        partial = _result({"type": "run.cancelled", "usage_is_incomplete": True,
                           "usage": {"details": [{"cache_tokens": 0}], "calls": 1, "input_tokens": 7,
                                     "private": "omit", "flag": True, "invalid": float("inf")}})
        self.assertEqual(partial.usage, {"details.0.cache_tokens": 0, "calls": 1, "input_tokens": 7})
        book.record("1", "s", a, 1, partial)
        book.record("1", "s", b, 3, partial)
        book.record("1", "s", a, 2, partial)
        saved = book.read("1", "s")
        self.assertEqual(saved.last_run.label, b.label)
        self.assertTrue(saved.last_run.incomplete)
        self.assertEqual(saved.session_totals[a.id], {"input_tokens": 14, "details.0.cache_tokens": 0})
        self.assertEqual(saved.session_totals[b.id]["input_tokens"], 7)
        saved.session_totals.clear()
        self.assertTrue(book.read("1", "s").session_totals)
        self.assertFalse(book.read("2", "s").session_totals)
        self.assertIsNone(book.read("1", "other").last_run)
        book.record("1", "s", a, 4, _result({"type": "run.failed", "usage_is_incomplete": True}))
        self.assertTrue(book.read("1", "s").last_run.incomplete)
        self.assertEqual(book.read("1", "s").last_run.counters, {})

    def test_office_native_counters_are_unpriced(self):
        report = _office_usage({
            "rows": [{"agent": "a", "usd": 0.3, "input": 2, "output": 0}],
            "total_usd": 0.3,
            "headless": [{"agent": "b", "usage": {"input_tokens": 2}},
                         {"agent": "b", "usage": {"input_tokens": 4}, "usage_is_incomplete": True}],
            "by_agent": [{"agent": "a", "usd": 0.3, "headless_runs": 0},
                         {"agent": "b", "usd": 0.0, "headless_runs": 2}],
        })
        priced, native = report.by_target
        self.assertEqual(priced.usd, report.total_usd)
        self.assertEqual(priced.counters, {"input": 2, "output": 0})
        self.assertIsNone(native.usd)
        self.assertEqual(native.counters, {"input_tokens": 6})
        self.assertTrue(native.incomplete)
