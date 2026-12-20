"""Office membership operations. Discovery exposes only selectable names."""

import re

from ..core.models import ProviderSummary, UiError
from ..core.office import colleague_name, confirmed_action
from ._http import HTTPError
from ._mesh_discovery import discover_office, discover_targets


_CLIS = ("claude", "codex", "agy", "grok")
_PORTS = ("headless", "openshell", "tmux")


def provider_choices(data):
    rows = data.get("providers")
    if not isinstance(rows, list):
        raise UiError("Invalid office provider list.")
    choices = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name):
            continue
        if name in choices:
            raise UiError("Ambiguous office provider name.")
        models = tuple(dict.fromkeys(value for value in (row.get("model"), row.get("small_model"))
                                     if isinstance(value, str) and value and value.isprintable()
                                     and value == value.strip() and "://" not in value))
        choices[name] = ProviderSummary(name, models, _CLIS, _PORTS if models else ("tmux",))
    return tuple(choices.values())


def hire_body(intent, providers):
    if confirmed_action(intent)[0] != "hire":
        raise UiError("Invalid hire request.")
    provider = next((p for p in providers if p.name == intent.provider), None)
    if not provider or intent.cli not in provider.clis or intent.port_type not in provider.port_types:
        raise UiError("Choose an available provider, CLI and agent type.")
    body = {"name": intent.name, "cli": intent.cli, "port_type": intent.port_type, "provider": provider.name}
    if intent.port_type == "tmux":
        if intent.model is not None:
            raise UiError("A tmux agent uses the provider default model.")
    elif intent.model in provider.models:
        body["model"] = intent.model
    else:
        raise UiError("Choose a model offered by this provider.")
    return body


def _admit(http, method, path, body, expected):
    try:
        data = http.json(method, path, body, expected_status=202)
        sid = data.get("stream_id")
        if (isinstance(sid, str) and re.fullmatch(r"[0-9a-f]{32}", sid)
                and all(data.get(k) == v for k, v in expected.items())):
            return
    except HTTPError as exc:
        if 400 <= exc.status < 500:
            raise UiError("Office rejected the request. Refresh the roster before trying again.") from None
    except UiError:
        pass
    raise UiError("Admission is uncertain. Check the roster before taking further action.")


def hire(http, intent):
    office = discover_office(http)
    if not {"agents_admin", "providers"} <= office.summary.office_grants:
        raise UiError("Office hire unavailable.")
    body = hire_body(intent, provider_choices(http.json("GET", "/providers")))
    roster = http.json("GET", "/agents").get("agents")
    if not isinstance(roster, list) or intent.name in roster:
        raise UiError("The agent name is unavailable. Refresh the roster.")
    _admit(http, "POST", "/agents", body,
           {"agent": intent.name, "cli": intent.cli, "port_type": intent.port_type})


def retire(http, instance_id, target, intent):
    if (confirmed_action(intent)[0] != "retire" or not colleague_name(target.label)
            or intent.target_id != target.id or intent.confirm_name != target.label):
        raise UiError("Agent retirement confirmation does not match.")
    office = discover_office(http)
    if "agents_admin" not in office.summary.office_grants:
        raise UiError("Agent retirement unavailable.")
    matches = discover_targets(http, instance_id, office, only=target.label)
    if len(matches) != 1 or matches[0].id != target.id or matches[0].cli != target.cli:
        raise UiError("Office target changed. Open the menu again.")
    _admit(http, "DELETE", "/agents/" + target.label, None, {"agent": target.label})
