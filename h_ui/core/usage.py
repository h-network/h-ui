"""Normalize numeric vendor counters and keep session totals for this process."""

from copy import deepcopy
from math import isfinite

from .models import RunUsage, UsageSnapshot


def numeric(value):
    return type(value) is int or (type(value) is float and isfinite(value))


def counters(usage):
    found = {}

    def visit(value, key):
        if isinstance(value, dict):
            for name, child in value.items():
                visit(child, f"{key}.{name}" if key else name)
        elif isinstance(value, list):
            for i, child in enumerate(value):
                visit(child, f"{key}.{i}")
        elif numeric(value):
            found[key] = value

    if isinstance(usage, dict):
        visit(usage, "")
    return found


class UsageBook:
    """Access under the controller lock. A late recovery can add to an older run."""

    def __init__(self):
        self._sessions = {}

    def record(self, owner, session, target, started, result):
        key = (owner, session)
        latest, previous = self._sessions.get(key, (-1, UsageSnapshot()))
        totals = previous.session_totals
        last = previous.last_run
        values = counters(result.usage)
        for name, value in values.items():
            if name.lower().endswith("tokens"):
                counts = totals.setdefault(target.id, {})
                counts[name] = counts.get(name, 0) + value
        if started >= latest:
            last = RunUsage(target.label, "usage_incomplete" in result.warnings, values)
        self._sessions[key] = max(started, latest), UsageSnapshot(last, totals)

    def read(self, owner, session):
        entry = self._sessions.get((owner, session))
        return deepcopy(entry[1]) if entry else UsageSnapshot()

    def forget(self, owner, session):
        self._sessions.pop((owner, session), None)
