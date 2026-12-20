"""One-turn office routing and per-recipient alert delivery."""

from dataclasses import replace
import re

from .models import OfficeAlert, UiError
from .state import Index


def parse_mention(text):
    """Only the first token of a message can address a colleague."""
    match = re.fullmatch(r"@([a-zA-Z0-9-]{1,63})(?:[ \t]+(.*))?", text, re.DOTALL)
    if match:
        return match[1].lower(), (match[2] or "").strip()
    return None


def route(intent, selected, targets):
    if intent.target_override is not None:
        target = next((t for t in targets if t.id == intent.target_override), None)
    else:
        mention = parse_mention(intent.text)
        if not mention:
            return intent, selected
        name, body = mention
        if not body:
            raise UiError("Include a message after the agent name.")
        target = next((t for t in targets if t.label == name), None)
        if target:
            intent = replace(intent, target_override=target.id, text=body)
    if not target or "select_target" not in target.effective_actions:
        raise UiError("Unknown or unavailable office target.")
    return intent, target


def alert_event(owner, targets, alert):
    target_id = next((t.id for t in targets if t.label == alert.agent), None)
    return OfficeAlert(owner, alert.kind, target_id, alert.agent, alert.detail, alert.ts)


def watch_alerts(adapter, directory, namespace, recipients, signal, emit):
    """One reader per configured recipient set. Checkpoint only after enqueue."""
    delay = 1
    while not signal.stopped.is_set():
        try:
            targets = adapter.list_targets()
            if "alerts" not in adapter.summary.office_grants:
                return
            index = Index(directory, (namespace, "alerts"), recipients)
            cursor = index.data.get("cursor")
            if cursor is None:
                _, cursor = adapter.alerts(0)
                index.data["cursor"] = cursor
                index.save()
            for cursor, alert in adapter.stream_alerts(cursor, signal):
                if signal.stopped.is_set():
                    return
                if alert:
                    for owner in recipients:
                        emit(alert_event(owner, targets, alert))
                index.data["cursor"] = cursor
                index.save()
                delay = 1
        except UiError:
            pass  # Re-discover grants on reconnect. Never advance on a failed read.
        signal.stopped.wait(delay)
        delay = min(delay * 2, 30)
