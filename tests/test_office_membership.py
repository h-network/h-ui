"""Pure membership rules plus a separately opted-in hire and retire on the PoC office."""

from dataclasses import replace
import os
import secrets
import time
import unittest

from h_ui.adapters._http import HTTPError
from h_ui.adapters._mesh_membership import hire_body, provider_choices
from h_ui.adapters.mesh_v2 import MeshV2
from h_ui.core import (
    BackendSummary, GetChatSnapshot, HireAgent, ListProviders, ListTargets,
    RetireAgent, SelectTarget, UiError,
)
from h_ui.core.office import colleague_name, confirmed_action, retirable_targets
from tests.test_live import Live
from tests.test_mesh_discovery import office_bundle
from tests.test_tuning_usage import cli


class MembershipRules(unittest.TestCase):
    def test_reserved_names_and_current_target_are_ineligible(self):
        for name in ("api", "host", "relay", "all", "switch", "office", "watchdog", "123", "Agent",
                     "-agent", "a" * 64, "a/b", "a\n", " the-agent"):
            self.assertFalse(colleague_name(name))
        self.assertTrue(colleague_name("a" * 63))
        current = replace(cli(), id="current", label="active", port_type="tmux")
        peer = replace(current, id="peer", label="other")
        roster = (current, peer, replace(peer, id="infra", label="host"),
                  replace(peer, id="unknown", label="future", port_type="unrecognized"))
        office = BackendSummary("mesh", "2.0", True, "target", office_grants=frozenset({"agents_admin"}))
        self.assertEqual(retirable_targets(office, roster, current), {"peer"})
        for denied in (replace(office, auth_ok=False), replace(office, kind="agent"),
                       replace(office, office_grants=frozenset())):
            self.assertFalse(retirable_targets(denied, roster, current))

    def test_provider_projection_and_exact_request(self):
        providers = provider_choices({"providers": [
            {"name": "local", "model": "main", "small_model": "small",
             "url": "https://private.example", "has_token": True, "other": "private"},
        ]})
        self.assertEqual(set(vars(providers[0])), {"name", "models", "clis", "port_types"})
        self.assertNotIn("private", repr(providers))
        intent = HireAgent("1", "wt-hire-1", "claude", "headless", "local", "small", "key", confirmed=True)
        self.assertEqual(hire_body(intent, providers),
                         {"name": "wt-hire-1", "cli": "claude", "port_type": "headless",
                          "provider": "local", "model": "small"})
        self.assertNotIn("model", hire_body(replace(intent, port_type="tmux", model=None), providers))
        for bad in (replace(intent, name="host"), replace(intent, confirmed=False),
                    replace(intent, provider=None), replace(intent, cli="unknown"),
                    replace(intent, port_type="tmux"), replace(intent, port_type="api"),
                    replace(intent, model="free-text"), replace(intent, provider="unlisted"),
                    replace(intent, model=None), replace(intent, dedup_key=None)):
            with self.assertRaises(UiError):
                hire_body(bad, providers)

    def test_retirement_requires_explicit_confirmation_and_a_key(self):
        intent = RetireAgent("1", "opaque", "wt-hire-1", "menu", confirmed=True)
        self.assertEqual(confirmed_action(intent), ("retire", "agents_admin"))
        for bad in (replace(intent, confirmed=False), replace(intent, confirm_name="host"),
                    replace(intent, confirm_name="wt-hire-1 "), replace(intent, dedup_key=None)):
            with self.assertRaises(UiError):
                confirmed_action(bad)


@unittest.skipUnless(os.getenv("H_UI_TEST_HIRE_DIR"), "requires explicit disposable hire opt-in")
class MembershipLive(Live):
    def _roster(self):
        return {r["agent"]: (r["port_type"], r.get("cli"), r.get("provider"), r.get("model"), r.get("paused"))
                for r in self.mesh.http.json("GET", "/agents")["agent_details"]}

    def _wait(self, present):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            try:
                status = self.mesh.http.json("GET", "/agents/" + self.name)
            except HTTPError as exc:
                if exc.status != 404:
                    raise
                if not present:
                    return
            else:
                if present and status.get("agent") == self.name:
                    return
            time.sleep(0.25)
        self.fail("Timed out waiting for the disposable agent roster transition.")

    def test_discovered_hire_and_typed_retire_restore_exact_roster(self):
        config = office_bundle("H_UI_TEST_HIRE_DIR")
        self.assertEqual(config.url, "https://172.16.1.34:8080")
        self.mesh = MeshV2(config, scope="disposable-hire")
        self.assertEqual(self.mesh.http.json("GET", "/capabilities")["instance_id"], "hui/poc")
        initial = self._roster()
        self.assertEqual(set(initial), {"api", "host", "wt-tmux", "wt-headless", "hl-claude", "tm-claude"})
        self.name = f"wt-hire-{secrets.randbelow(10**14)}"
        self.assertNotIn(self.name, initial)
        snapshot = self.start(self.mesh)
        self.assertTrue({"providers", "agents_admin"} <= snapshot.backend.effective_office_actions)
        provider = next(p for p in self.dispatch(ListProviders("1")) if p.name == "local")
        self.assertIsNone(self.dispatch(ListProviders("-3")))
        hire = HireAgent("1", self.name, "claude", "headless", provider.name, provider.models[0],
                         secrets.token_hex(12), confirmed=True)
        with self.assertRaises(UiError):
            self.dispatch(replace(hire, confirmed=False))
        with self.assertRaises(UiError):
            self.dispatch(replace(hire, model="not-an-offered-model", dedup_key=secrets.token_hex(12)))
        self.assertEqual(self.dispatch(GetChatSnapshot("1")), snapshot)
        result = self.dispatch(hire)
        self.assertEqual((result.status, result.target_label), ("admitted", self.name))
        self._wait(True)
        # Bind cleanup to this test's admission, name and observed identity.
        expected = ("headless", "claude", "local", hire.model, False)
        self.assertEqual(self._roster().get(self.name), expected)
        created = next(t for t in self.dispatch(ListTargets("1")) if t.label == self.name)
        original = next(t for t in snapshot.targets if t.label == "wt-headless")
        try:
            self.assertIsNone(self.dispatch(hire))
            selected = self.dispatch(SelectTarget("1", created.id))
            self.assertNotIn(created.id, selected.retirable_target_ids)
            with self.assertRaises(UiError):
                self.dispatch(RetireAgent("1", created.id, self.name, "current", confirmed=True))
            self.assertEqual(self.dispatch(GetChatSnapshot("1")), selected)
            other = self.dispatch(SelectTarget("1", original.id))
            self.assertIn(created.id, other.retirable_target_ids)
            for bad in (RetireAgent("1", created.id, self.name, "no-confirm"),
                        RetireAgent("1", created.id, self.name + "x", "wrong", confirmed=True)):
                with self.assertRaises(UiError):
                    self.dispatch(bad)
            self.assertEqual(self.dispatch(GetChatSnapshot("1")), other)
        finally:
            self.assertRegex(self.name, r"^wt-hire-[0-9]+$")
            self.assertNotIn(self.name, initial)
            self.assertEqual(self._roster().get(self.name), expected)
            self.dispatch(SelectTarget("1", original.id))
            retire = RetireAgent("1", created.id, self.name, secrets.token_hex(12), confirmed=True)
            result = self.dispatch(retire)
            self.assertEqual(result.status, "admitted")
            self.assertIsNone(self.dispatch(retire))
            self._wait(False)
            self.assertEqual(self._roster(), initial)
