"""Typed board summaries and resumable, sanitized watchdog notifications."""

from collections import deque
from datetime import datetime
import re
from urllib.parse import urlencode

from ..core.backend import Alert
from ..core.models import BoardEntry, UiError
from ._http import sse
from ._mesh_discovery import _NAME


def _titles(row, key):
    items = row.get(key)
    if not isinstance(items, list):
        return ()
    return tuple(item["title"] for item in items if isinstance(item, dict)
                 and isinstance(item.get("title"), str) and item["title"].strip())


def boards(http, target=None):
    if target is not None:
        row = http.json("GET", f"/agents/{target.label}/board")
        if row.get("agent") != target.label:
            raise UiError("Unexpected office board.")
        return {target.label: row}
    rows = http.json("GET", "/board").get("agents")
    if not isinstance(rows, list):
        raise UiError("Invalid office board.")
    return {row["agent"]: row for row in rows
            if isinstance(row, dict) and isinstance(row.get("agent"), str)}


def board_entries(http, targets, single):
    data = boards(http, targets[0] if single else None)
    entries = []
    for target in targets:
        row = data.get(target.label)
        if row is not None:
            done = row.get("done")
            entries.append(BoardEntry(target, _titles(row, "doing"), _titles(row, "todo")[:10],
                                      _titles(row, "hold"), len(done) if isinstance(done, list) else 0))
    return tuple(entries)


def overview(http):
    return {name: titles[0] for name, row in boards(http).items() if (titles := _titles(row, "doing"))}


def _position(cursor):
    if not isinstance(cursor, str) or not re.fullmatch(r"[0-9]{1,20}-[0-9]{1,20}", cursor):
        raise UiError("Invalid office alert checkpoint.")
    return tuple(map(int, cursor.split("-")))


def _alert(row):
    # Copy only known fields. In particular never forward raw credential records,
    # account identifiers, nested watchdog evidence or transport IDs.
    kind = row.get("kind")
    ts = row.get("ts")
    try:
        ts = datetime.fromisoformat(ts.replace("Z", "+00:00")).isoformat() if isinstance(ts, str) else ""
    except ValueError:
        ts = ""
    if kind == "credential":
        cli, status = row.get("cli"), row.get("status")
        if cli not in ("claude", "codex", "agy", "grok"):
            cli = "CLI"
        if status not in ("absent", "unknown", "expired", "expiring", "present"):
            status = "unknown"
        return Alert(kind, None, f"{cli} credential {status}", ts)
    name = row.get("agent")
    if kind not in ("blocked", "stalled") or not isinstance(name, str) or not _NAME.fullmatch(name):
        return None
    age = row.get("unconsumed_s" if kind == "blocked" else "doing_age_s")
    detail = "Unconsumed" if kind == "blocked" else "In progress"
    if type(age) is int and age >= 0:
        detail += f" for {age // 60}m"
    return Alert(kind, name, detail, ts)


def alert_tail(http, limit):
    """Scan oldest-first until the cursor stops, including on short pages."""
    recent = deque(maxlen=limit)
    cursor = "0-0"
    while True:
        page = http.json("GET", "/alerts?" + urlencode({"after": cursor, "limit": 500}))
        rows = page.get("alerts")
        if not isinstance(rows, list):
            raise UiError("Invalid alert feed.")
        after = page.get("next_cursor") or cursor
        if after == cursor and not rows:
            return tuple(recent), cursor
        if _position(after) <= _position(cursor):
            raise UiError("Invalid alert feed position.")
        for row in rows:
            if isinstance(row, dict) and (alert := _alert(row)):
                recent.append(alert)
        cursor = after


def stream_alerts(http, after, signal):
    position = _position(after)
    path = "/alerts/stream?" + urlencode({"after": after})
    with http.request("GET", path, stream=True, pending=signal) as reader:
        signal.bind(reader.abort)
        try:
            for cursor, event, row in sse(reader.response):
                if signal.stopped.is_set():
                    return
                if event == "error" or not cursor or row.get("cursor") != cursor:
                    raise UiError("Office alert stream interrupted.")
                if _position(cursor) <= position:
                    continue
                position = _position(cursor)
                yield cursor, _alert(row) if event == "alert" else None
        finally:
            signal.bind(None)
