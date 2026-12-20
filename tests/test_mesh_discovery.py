"""Discovery contract checks and opt-in read-only tests against both office revisions."""

import os
from pathlib import Path
import unittest

from h_ui.adapters._http import HTTPError
from h_ui.adapters._mesh_discovery import office_caps, target_caps
from h_ui.adapters.mesh_v2 import MeshV2
from h_ui.config import BackendConfig
from h_ui.core import Limits, OfficeAction, TargetAction, TargetSummary, UiError
from h_ui.core.controller import effective_target


class ContractTests(unittest.TestCase):
    def test_only_granted_actions_survive(self):
        office = office_caps({
            "backend": "mesh", "api_version": "2.0", "session_scope": "target",
            "caller": {"role": "operator", "participant": None, "kinds": ["*"]},
            "grants": {"office_grants": ["agents_read", "unrecognized"],
                       "target_grants_by_port_type": {"openshell": ["submit", "new_session"]}},
            "limits": {"prompt_bytes": 99},
        })
        caps = target_caps({
            "paths": [{"path_id": "ag_ui", "text_granularity": "message",
                       "supports_streaming": True, "supports_cancel": True},
                      {"path_id": "envelope", "text_granularity": "both",
                       "supports_streaming": True, "supports_feed_resume": True}],
            "selected_path": "envelope", "supports_new_session": True,
        }, "openshell", office.limits)
        target = TargetSummary("id", "label", "openshell", "idle", "claude", False,
                               caps, office.grants["openshell"])
        self.assertEqual(office.summary.office_grants, {"agents_read"})
        self.assertEqual(office.grants["headless"], set())
        self.assertEqual(caps.limits.prompt_bytes, 99)
        self.assertEqual(caps.selected_path, caps.paths[1])
        self.assertTrue(caps.selected_path.supports_feed_resume)
        self.assertEqual(effective_target(target, office.summary).effective_actions,
                         {"select_target", "submit"})

    def test_unknown_or_explicitly_missing_support_never_infers_a_path(self):
        for value in (None, {}, {"paths": [], "selected_path": "ag_ui"},
                      {"selected_path": "unknown", "paths": [{"path_id": "unknown"}]},
                      {"selected_path": "ag_ui", "paths": [{"path_id": "ag_ui", "text_granularity": "both"}]}):
            self.assertIsNone(target_caps(value, "tmux", Limits()))

    def test_cooperation_or_missing_caller_cannot_enable_operator_discovery(self):
        for caller in ({}, {"role": "coop", "participant": "peer", "kinds": ["Message"]}):
            with self.assertRaises(UiError):
                office_caps({"backend": "mesh", "api_version": "2.0", "session_scope": "target",
                             "caller": caller, "grants": {"office_grants": ["agents_read"],
                                                          "target_grants_by_port_type": {}}, "limits": {}})

    def test_operator_needs_explicit_roster_and_target_grants(self):
        data = {"backend": "mesh", "api_version": "2.0", "session_scope": "target",
                "caller": {"role": "operator", "participant": None, "kinds": ["*"]}, "limits": {}}
        for grants in (None, {"office_grants": ["agents_read"]},
                       {"office_grants": ["overview"], "target_grants_by_port_type": {}}):
            with self.assertRaises(UiError):
                office_caps(dict(data, grants=grants))


def office_bundle(variable):
    root = Path(os.environ[variable])
    values = dict(line.split("=", 1) for line in (root / "poc.env").read_text().splitlines()
                  if line.startswith("H_MESH_") and "=" in line)
    return BackendConfig("mesh", values["H_MESH_API_URL"], values["H_MESH_API_TOKEN"], root / "ca.pem")


class DiscoveryLive(unittest.TestCase):
    @unittest.skipUnless(os.getenv("H_UI_TEST_MESH_DIR"), "requires a capabilities-enabled office")
    def test_enriched_office(self):
        mesh = MeshV2(office_bundle("H_UI_TEST_MESH_DIR"))
        wire = mesh.http.json("GET", "/capabilities")
        rows = {r["agent"]: r for r in mesh.http.json("GET", "/agents")["agent_details"]}
        targets = mesh.list_targets()
        self.assertEqual(mesh.summary.api_version, wire["api_version"])
        grants = wire["grants"]
        self.assertEqual(mesh.summary.office_grants, set(grants["office_grants"]) & set(OfficeAction))
        self.assertIn("overview", mesh.summary.office_grants)
        self.assertTrue({"headless", "tmux"}.issubset({t.port_type for t in targets}))
        for t in targets:
            row = rows[t.label]
            caps = row["capabilities"]
            self.assertEqual(t.grants, set(grants["target_grants_by_port_type"][t.port_type]) & set(TargetAction))
            self.assertEqual(t.caps.selected_path.path_id, caps["selected_path"])
            paths = {p["path_id"]: p for p in caps["paths"]}
            self.assertEqual({p.path_id for p in t.caps.paths}, paths.keys() & {"ag_ui", "envelope"})
            for path in t.caps.paths:
                self.assertEqual(vars(path), {key: paths[path.path_id][key] for key in vars(path)})
            self.assertEqual(t.caps.tuning.model.fixed, caps["tuning"]["model"]["fixed"])
            self.assertEqual(t.caps.tuning.profile_fixed, caps["tuning"]["profile_fixed"])
            self.assertEqual(t.model, row["model"])
            self.assertEqual(t.effort, row["effort"])
            self.assertIn(t.presence, ("working", "idle", "unknown"))
            self.assertIsInstance(t.delivery_unverified, bool)
            self.assertEqual(t.caps.limits.prompt_bytes, wire["limits"]["prompt_bytes"])
            self.assertEqual(t.caps.limits.history_turns.max, wire["limits"]["history_turns"]["max"])
            self.assertEqual(t.caps.limits.attachment_bytes, wire["limits"]["attachment_bytes"])
            self.assertEqual(t.caps.supports_attachment_context, caps["supports_attachment_context"])

    @unittest.skipUnless(os.getenv("H_UI_TEST_MESH_LEGACY_DIR"), "requires a pre-capabilities office")
    def test_legacy_office(self):
        mesh = MeshV2(office_bundle("H_UI_TEST_MESH_LEGACY_DIR"))
        with self.assertRaises(HTTPError) as missing:
            mesh.http.json("GET", "/capabilities")
        self.assertEqual(missing.exception.status, 404)
        rows = mesh.http.json("GET", "/agents")["agent_details"]
        self.assertTrue(all("capabilities" not in row for row in rows))
        targets = {t.port_type: t for t in mesh.list_targets()}
        self.assertTrue({"headless", "tmux"}.issubset(targets))
        self.assertEqual(mesh.summary.office_grants, {"agents_read", "overview"})
        with self.assertRaises(UiError):
            mesh.usage()
        self.assertEqual(targets["headless"].caps.selected_path.path_id, "agui")
        self.assertEqual(targets["tmux"].caps.selected_path.path_id, "tmux")
        for port, target in targets.items():
            actions = effective_target(target, mesh.summary).effective_actions
            self.assertIn("submit", actions)
            self.assertEqual("cancel" in actions, port != "tmux")
            self.assertEqual("new_session" in actions, port != "tmux")
