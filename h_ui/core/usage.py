"""Provider-specific counters observed by this client since startup."""
import math

from .models import RunUsage, UsageSnapshot


def _numbers(data, prefix=""):
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(key, str) and key.isprintable():
                yield from _numbers(value, prefix + key + ".")
    elif type(data) is int or (type(data) is float and math.isfinite(data)):
        yield prefix[:-1], data


class Usage:
    def __init__(self):
        self.last = None
        self.totals = {}

    def add(self, event):
        provider = event["provider"]
        counters = dict(_numbers(event.get("usage")))
        self.last = RunUsage(provider, counters, event.get("usage_is_incomplete") is True,
                             event.get("model"), event.get("duration_ms"),
                             event.get("history_turns_included"), event.get("history_truncated"))
        for key, value in counters.items():
            if key.lower().endswith("tokens"):
                totals = self.totals.setdefault(provider, {})
                totals[key] = totals.get(key, 0) + value

    def snapshot(self):
        return UsageSnapshot(self.last, {k: v.copy() for k, v in self.totals.items()})
