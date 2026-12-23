"""Parse h-mesh office snapshots, feed records and grants."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .models import Agent, Alert, OfficeError


ID = re.compile(r"[0-9a-f]{32}")
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
CLIS = ("claude", "codex", "agy", "grok")
LIVE = ("headless", "openshell")
MAX_PART = 2**64 - 1
INFRA = {"api", "host", "relay", "office", "watchdog", "switch", "all", "pod", "tenant", "agent"}


def invalid():
    return OfficeError("incompatible", "Unexpected office API response.")


def cursor(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,20}-[0-9]{1,20}", value):
        raise invalid()
    pair = tuple(map(int, value.split("-")))
    if max(pair) > MAX_PART or pair == (MAX_PART, MAX_PART):
        raise invalid()
    return pair


def _names(values):
    if not isinstance(values, list) or not all(isinstance(s, str) for s in values):
        raise invalid()
    return frozenset(values)


@dataclass(frozen=True)
class Discovery:
    office: str
    grants: frozenset[str]
    agents: tuple[Agent, ...]
    limit: int
    watermark: str | None
    registry: frozenset[str]
    accounts: dict[str, tuple[str, ...]]
    kinds: frozenset[str]
    role: str
    lead: str | None

    @property
    def can_pause(self):
        return "agents_admin" in self.grants and ("*" in self.kinds or {"PauseAgent", "ResumeAgent"} <= self.kinds)

    @property
    def can_broadcast(self):
        return "broadcast" in self.grants and bool(self.kinds & {"*", "Message"})

    def permissions(self):
        return self.grants, self.registry, self.accounts, self.kinds, self.limit, self.agents, self.role, self.lead


def safe_label(value):
    if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9._+@:/-]{1,160}", value) and "://" not in value:
        return value
    return None


def account_names(values):
    if not isinstance(values, list):
        return ()
    return tuple(n for n in values if isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9_.@-]{1,128}", n))


def watermark(data):
    if "events_cursor" not in data:
        raise invalid()
    mark = data["events_cursor"]
    if mark is not None:
        cursor(mark)
    return mark


def parse(data, *, kind, caps=None):
    """events_cursor is sampled before a snapshot. Null means empty or unreadable.
    alert_id is stable across feeds. events_stream and deliveries are office grants.
    Unknown or missing optional grants never enable actions.
    """
    if not isinstance(data, dict):
        raise invalid()
    if kind == "alert":
        aid, name = data.get("alert_id"), data.get("agent")
        # Pre-upgrade alerts lack alert_id. Only the authoritative /alerts page is
        # parsed here. Its own cursor is stable across re-reads on that route.
        if name is None and data.get("kind") == "credential" and data.get("cli") in CLIS:
            name = data["cli"]
        cursor(data.get("cursor"))
        if "alert_id" in data and (not isinstance(aid, str) or not ID.fullmatch(aid)):
            return None
        if (not isinstance(name, str) or not NAME.fullmatch(name)
                or data.get("kind") not in ("blocked", "stalled", "credential")):
            return None
        ts = data.get("ts")
        return Alert(aid, data["kind"], name, ts if isinstance(ts, str) else "", data["cursor"])
    if kind != "roster" or not caps:
        raise invalid()
    try:
        office = caps["instance_id"]
        caller = caps["caller"]
        if (not isinstance(office, str) or not office or caps["office"] != office
                or caps["backend"] != "mesh" or caps["api_version"] != "2.0"
                or caller["role"] not in ("operator", "device")):
            raise invalid()
        kinds = _names(caller["kinds"])
        grants = _names(caps["grants"]["office_grants"])
        device = caller["role"] == "device"
        if device:
            grants &= {"agents_read", "overview", "board_read", "board_write", "alerts", "messages_feed",
                       "events_stream", "deliveries", "usage", "documents", "terminal_watch"}
        if "agents_read" not in grants:
            raise OfficeError("forbidden", "Office roster permission required.", 403)
        registry = _names(data["agents"])
        if caps.get("session_scope") != "target":
            raise invalid()
        accounts = {} if device else {cli: account_names(names) for cli, names in caps.get("accounts", {}).items() if cli in CLIS}
        targets = caps["grants"]["target_grants_by_port_type"]
        limit = caps["limits"]["envelope_bytes"]
        if type(limit) is not int or limit <= 0:
            raise invalid()
        mark = watermark(data)
        lead = data.get("lead")
        flags = [r["agent"] for r in data["agent_details"] if r.get("lead") is True]
        if flags and flags != [lead]:
            raise invalid()
        agents = {}
        for row in data["agent_details"]:
            name, port = row["agent"], row["port_type"]
            if name in INFRA or name.isdigit() or port not in ("tmux", "headless", "openshell"):
                continue
            if name not in registry or not NAME.fullmatch(name) or name in agents or type(row.get("paused")) is not bool:
                raise invalid()
            state = (row.get("presence") or {}).get("state")
            if state not in ("working", "idle"):
                state = "unknown"
            actions = _names(targets.get(port, []))
            target = row.get("capabilities") or {}
            paths = target.get("paths", [])
            envelope = next((p for p in paths if p.get("path_id") == "envelope"), {})
            live = port in LIVE
            send = bool("submit" in actions and kinds & {"*", "Message"}
                        and {"messages_feed", "deliveries"} <= grants
                        and envelope.get("status_lookup") == "delivery"
                        and (not live or envelope.get("supports_streaming") is True
                             and envelope.get("supports_feed_resume") is True))
            activity = send and (live or "activity_stream" in actions) and envelope.get("supports_activity") is True
            context = live and "contexts" in actions
            tuning = target.get("tuning") or {}
            agents[name] = Agent(
                name, port, state, row["paused"], bool(row.get("delivery_unverified")), send, activity,
                safe_label(row.get("cli")), safe_label(row.get("provider")),
                safe_label(row.get("model")) or safe_label((tuning.get("model") or {}).get("fixed")),
                safe_label(row.get("effort")), () if device else account_names(tuning.get("accounts")),
                can_new=send and context and target.get("supports_new_session") is True,
                can_cancel=live and send and "cancel" in actions and envelope.get("supports_cancel") is True,
                can_history=context and target.get("supports_history") is True, lead=name == lead)
        if lead is not None and lead not in agents:
            raise invalid()
        return Discovery(office, grants, tuple(agents.values()), min(limit, 1048576), mark,
                         registry, accounts, kinds, caller["role"], lead)
    except (KeyError, TypeError, AttributeError):
        raise invalid() from None
