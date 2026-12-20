"""Decode office discovery without granting actions from malformed or unknown fields."""

from dataclasses import dataclass
import re

from ..core.models import (
    BackendSummary, Bound, Limits, Model, OfficeAction, PathCaps, TargetAction,
    TargetCaps, TargetSummary, Tuning, UiError,
)
from ._http import HTTPError, reference


_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_PORTS = ("headless", "openshell", "tmux")


@dataclass(frozen=True)
class Office:
    summary: BackendSummary
    grants: dict[str, frozenset[str]]
    limits: Limits
    legacy: bool = False


def _grants(values, vocabulary):
    if not isinstance(values, list):
        return frozenset()
    return frozenset(action.value for action in vocabulary if action.value in values)


def _window(value):
    if not isinstance(value, dict):
        return None
    default, maximum = value.get("default"), value.get("max")
    if type(default) is int and type(maximum) is int and 0 <= default <= maximum:
        return Bound(default, maximum)
    return None


def _size(value):
    return value if type(value) is int and value > 0 else None


def office_caps(data):
    caller, grants, limits = data.get("caller"), data.get("grants"), data.get("limits")
    version = data.get("api_version")
    if (data.get("backend") != "mesh" or data.get("session_scope") != "target"
            or not isinstance(version, str) or version.split(".")[0] != "2"
            or not isinstance(grants, dict) or not isinstance(limits, dict)):
        raise UiError("Unsupported office capabilities.")
    if (not isinstance(caller, dict) or caller.get("role") != "operator"
            or caller.get("participant", False) is not None or caller.get("kinds") != ["*"]):
        raise UiError("Office operator access required.")
    actions = _grants(grants.get("office_grants"), OfficeAction)
    if "agents_read" not in actions:
        raise UiError("Office roster access unavailable.")
    by_port = grants.get("target_grants_by_port_type")
    if not isinstance(by_port, dict):
        raise UiError("Missing office target grants.")
    return Office(
        BackendSummary("mesh", version, True, "target", has_office_adapter=True, office_grants=actions),
        {port: _grants(by_port.get(port), TargetAction) for port in _PORTS},
        Limits(prompt_bytes=_size(limits.get("prompt_bytes")),
               history_turns=_window(limits.get("history_turns")),
               history_age_seconds=_window(limits.get("history_age_seconds")),
               history_budget_bytes=_window(limits.get("history_budget_bytes")),
               envelope_bytes=_size(limits.get("envelope_bytes")),
               attachment_bytes=_size(limits.get("attachment_bytes")),
               document_bytes=_size(limits.get("document_bytes"))),
    )


def discover_office(http):
    try:
        return office_caps(http.json("GET", "/capabilities"))
    except HTTPError as exc:
        if exc.status != 404:
            raise

    who = http.json("GET", "/whoami")
    if who.get("participant", False) is not None or who.get("kinds") != ["*"]:
        raise UiError("Office operator access required.")
    memory = frozenset({"submit", "cancel", "contexts", "attachments", "activity_stream"})
    return Office(
        BackendSummary("mesh", "2", True, "target", has_office_adapter=True,
                       office_grants=frozenset({"agents_read", "overview"})),
        {"headless": memory, "openshell": memory,
         "tmux": frozenset({"submit", "attachments", "activity_stream"})},
        Limits(prompt_bytes=1048576), legacy=True,
    )


def _legacy_caps(port, limits):
    memory = port != "tmux"
    if memory:
        paths = (PathCaps("agui", True, "delta", True, True, False, False, "delivery"),
                 PathCaps("envelope", True, "both", True, True, False, True, "delivery"))
    else:
        paths = (PathCaps("tmux", False, "none", True, False, False, True, "delivery"),)
    return TargetCaps(paths, paths[0], memory, False, memory, True, limits=limits)


def target_caps(data, port, limits):
    if not isinstance(data, dict) or not isinstance(data.get("paths"), list):
        return None
    paths = {}
    for item in data["paths"]:
        if not isinstance(item, dict):
            continue
        key = item.get("path_id")
        if key != "envelope" and not (key == "ag_ui" and port != "tmux"):
            continue
        if key in paths:
            return None
        granularity = item.get("text_granularity")
        if (granularity not in ("delta", "message", "both", "none")
                or type(item.get("supports_streaming")) is not bool):
            continue
        paths[key] = PathCaps(
            key, item.get("supports_streaming") is True, granularity,
            item.get("supports_activity") is True, item.get("supports_cancel") is True,
            item.get("supports_reattach") is True, item.get("supports_feed_resume") is True,
            "delivery" if item.get("status_lookup") == "delivery" else "none",
        )
    selected = data.get("selected_path")
    if not isinstance(selected, str) or selected not in paths:
        return None
    tuning = data.get("tuning")
    if not isinstance(tuning, dict):
        tuning = {}
    model = tuning.get("model")
    fixed = model.get("fixed") if isinstance(model, dict) and model.get("mode") == "fixed" else None
    choice = Model("fixed", fixed) if isinstance(fixed, str) and fixed.strip() else Model()
    return TargetCaps(
        tuple(paths.values()), paths[selected],
        data.get("supports_history") is True, data.get("supports_named_sessions") is True,
        data.get("supports_new_session") is True, data.get("supports_attachments") is True,
        Tuning(model=choice, profile_fixed=tuning.get("profile_fixed") is True), limits,
        supports_attachment_context=data.get("supports_attachment_context") is True,
    )


def discover_targets(http, instance_id, office, *, only=None):
    rows = http.json("GET", "/agents").get("agent_details")
    if not isinstance(rows, list):
        raise UiError("Invalid office roster.")
    targets = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name, port = row.get("agent"), row.get("port_type")
        if only is not None and name != only:
            continue
        if (not isinstance(name, str) or not _NAME.fullmatch(name) or name in {"api", "host", "relay"}
                or port not in _PORTS):
            continue
        if office.legacy and "capabilities" not in row:
            caps = _legacy_caps(port, office.limits)
            try:
                status = http.json("GET", "/agents/" + name)
            except HTTPError as exc:
                if exc.status == 404:
                    continue
                raise
            if status.get("agent") != name or status.get("port_type") != port:
                continue
            warning = bool(status.get("delivery_unverified"))
        else:
            caps = target_caps(row.get("capabilities"), port, office.limits)
            if caps is None:
                continue
            status = row
            warning = row.get("delivery_unverified") is True
        presence = status.get("presence")
        state = presence.get("state") if isinstance(presence, dict) else None
        if state not in ("working", "idle", "offline"):
            state = "unknown"
        targets.append(TargetSummary(
            reference(instance_id, name, port), name, port, state, row.get("cli"), warning,
            caps, office.grants[port],
            model=row.get("model") if isinstance(row.get("model"), str) else None,
            effort=row.get("effort") if isinstance(row.get("effort"), str) else None,
        ))
    return tuple(targets)
