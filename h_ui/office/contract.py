"""Parse h-mesh office snapshots, feed records and grants."""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, replace
import re

from .models import (
    ATTACHMENT_MAX_BYTES,
    ATTACHMENT_MAX_CAPTION_BYTES,
    Agent,
    Alert,
    Attachment,
    OfficeError,
    Switching,
)


ID = re.compile(r"[0-9a-f]{32}")
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
MIME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,63}/[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,63}$")
ATTACHMENT_REQUIRED_KEYS = frozenset({"filename", "mime_type", "content_base64"})
ATTACHMENT_ALLOWED_KEYS = frozenset({"filename", "mime_type", "content_base64", "caption"})
CLIS = ("claude", "codex", "agy", "grok")
LIVE = ("headless", "openshell")
MAX_PART = 2**64 - 1
INFRA = {"api", "host", "relay", "office", "watchdog", "switch", "all", "pod", "tenant", "agent"}


def valid_attachment_filename(value) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    if value in (".", "..") or "/" in value or "\\" in value or "\x00" in value:
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return False
    try:
        return 1 <= len(value.encode("utf-8")) <= 255
    except UnicodeEncodeError:
        return False


def valid_attachment_mime_type(value) -> bool:
    return isinstance(value, str) and bool(MIME_RE.fullmatch(value))


def parse_attachment_payload(payload, *, max_bytes: int = ATTACHMENT_MAX_BYTES) -> tuple[Attachment | None, str | None]:
    """Validate a closed REST v2 `Attachment` payload without leaking bytes or base64."""
    if not isinstance(payload, dict):
        return None, "invalid payload"
    keys = set(payload)
    if not ATTACHMENT_REQUIRED_KEYS.issubset(keys) or not keys.issubset(ATTACHMENT_ALLOWED_KEYS):
        return None, "unsupported fields"
    filename = payload.get("filename")
    if not valid_attachment_filename(filename):
        return None, "invalid filename"
    mime_type = payload.get("mime_type")
    if not valid_attachment_mime_type(mime_type):
        return None, "invalid MIME type"
    caption = payload.get("caption", "")
    if caption is None:
        caption = ""
    try:
        if not isinstance(caption, str) or len(caption.encode("utf-8")) > ATTACHMENT_MAX_CAPTION_BYTES:
            return None, "invalid caption"
    except UnicodeEncodeError:
        return None, "invalid caption"
    raw_b64 = payload.get("content_base64")
    if not isinstance(raw_b64, str) or not raw_b64 or not raw_b64.isascii():
        return None, "invalid encoding"
    max_b64_len = ((max_bytes + 2) // 3) * 4 + 4
    if len(raw_b64) > max_b64_len:
        return None, "exceeds size limit"
    try:
        data = base64.b64decode(raw_b64, validate=True)
    except (binascii.Error, ValueError):
        return None, "invalid base64"
    if not data:
        return None, "empty file"
    if len(data) > max_bytes:
        return None, "exceeds size limit"
    return Attachment(filename=filename, mime_type=mime_type, data=data, caption=caption), None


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
    attachment_limit: int = ATTACHMENT_MAX_BYTES

    @property
    def can_pause(self):
        return "agents_admin" in self.grants and ("*" in self.kinds or {"PauseAgent", "ResumeAgent"} <= self.kinds)

    @property
    def can_broadcast(self):
        return "broadcast" in self.grants and bool(self.kinds & {"*", "Message"})

    def permissions(self):
        return (self.grants, self.registry, self.accounts, self.kinds, self.limit,
                self.attachment_limit, self.agents, self.role, self.lead)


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


def switching_value(value, port):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise invalid()
    source, target, sid = value.get("from"), value.get("to"), value.get("stream_id")
    since = value.get("since")
    if (source not in ("headless", "tmux") or target not in ("headless", "tmux") or source == target
            or source != port or not isinstance(sid, str) or not ID.fullmatch(sid)
            or not isinstance(since, str) or len(since) > 64 or not since.isprintable()):
        raise invalid()
    return Switching(source, target, since, sid)


def parse(data, *, kind, caps=None):
    """events_cursor is sampled before a snapshot. Null means empty or unreadable.
    alert_id is stable across feeds. events_stream and deliveries are office grants.
    Unknown or missing optional grants never enable actions.
    """
    if not isinstance(data, dict):
        raise invalid()
    if kind == "alert":
        aid, agent = data.get("alert_id"), data.get("agent")
        # Pre-upgrade alerts lack alert_id. Only the authoritative /alerts page is
        # parsed here. Its own cursor is stable across re-reads on that route.
        cursor(data.get("cursor"))
        if "alert_id" in data and (not isinstance(aid, str) or not ID.fullmatch(aid)):
            return None
        kind_name = data.get("kind")
        if not isinstance(kind_name, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", kind_name):
            return None
        ts = data.get("ts")
        ts = ts[:64] if isinstance(ts, str) else ""
        cursor_value = data["cursor"]
        if kind_name == "sandbox":
            status = data.get("status")
            reason = data.get("reason")
            cluster = data.get("cluster")
            agent = data.get("agent")
            if status not in ("unreachable", "unready", "ready"):
                return Alert(aid, kind_name, None, ts, cursor_value)
            if reason not in (None, "gateway_unavailable", "invalid_config", "missing", "not_ready"):
                reason = None
            if cluster is not None and (not isinstance(cluster, str) or not NAME.fullmatch(cluster)):
                cluster = None
            if agent is not None and (not isinstance(agent, str) or not NAME.fullmatch(agent)):
                agent = None
            return Alert(aid, kind_name, agent, ts, cursor_value, status, reason, cluster)
        if kind_name not in ("blocked", "stalled", "credential"):
            return Alert(aid, kind_name, None, ts, cursor_value)
        if agent is None and kind_name == "credential" and data.get("cli") in CLIS:
            agent = data["cli"]
        if not isinstance(agent, str) or not NAME.fullmatch(agent):
            return None
        return Alert(aid, kind_name, agent, ts, cursor_value)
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
        raw_att_limit = caps["limits"].get("attachment_bytes", ATTACHMENT_MAX_BYTES)
        if type(raw_att_limit) is not int or raw_att_limit <= 0:
            raise invalid()
        attachment_limit = min(raw_att_limit, ATTACHMENT_MAX_BYTES, max(0, (limit - 512) * 3 // 4))
        mark = watermark(data)
        lead = data.get("lead")
        flags = [r["agent"] for r in data["agent_details"] if r.get("lead") is True]
        if flags and flags != [lead]:
            raise invalid()
        agents = {}
        models_by_cli, efforts_by_cli = {}, {}
        can_switch = caller["role"] == "operator" and "agents_switch_port" in grants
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
            switching = switching_value(row.get("switching"), port)
            send = send and switching is None
            can_attach = bool(attachment_limit > 0 and "attachments" in actions and kinds & {"*", "Attachment"}
                              and {"messages_feed", "deliveries"} <= grants
                              and envelope.get("status_lookup") == "delivery"
                              and target.get("supports_attachments") is True and switching is None)
            context = live and "contexts" in actions
            tuning = target.get("tuning") or {}
            cli = safe_label(row.get("cli"))
            model_caps = tuning.get("model") or {}
            model_mode = model_caps.get("mode")
            model_values = model_caps.get("choices", []) if model_mode == "allowed" else []
            if model_mode == "fixed" and safe_label(model_caps.get("fixed")):
                model_values = [model_caps["fixed"]]
            if cli and isinstance(model_values, list):
                models_by_cli.setdefault(cli, set()).update(
                    model for model in model_values if safe_label(model))
            raw_efforts = tuning.get("efforts", [])
            if cli and live and isinstance(raw_efforts, list):
                efforts_by_cli.setdefault(cli, set()).update(
                    effort for effort in raw_efforts if effort in ("low", "medium", "high"))
            agents[name] = Agent(
                name, port, state, row["paused"], bool(row.get("delivery_unverified")), send, activity,
                cli, safe_label(row.get("provider")),
                safe_label(row.get("model")) or safe_label(model_caps.get("fixed")),
                safe_label(row.get("effort")), () if device else account_names(tuning.get("accounts")),
                can_new=send and context and target.get("supports_new_session") is True,
                can_cancel=live and send and "cancel" in actions and envelope.get("supports_cancel") is True,
                can_history=context and target.get("supports_history") is True, lead=name == lead,
                can_attach=can_attach, can_switch_port=can_switch and port in ("headless", "tmux"),
                switching=switching)
        if lead is not None and lead not in agents:
            raise invalid()
        agents = [replace(agent,
                          switch_models=tuple(sorted(models_by_cli.get(agent.cli, set()))) if agent.can_switch_port else (),
                          switch_efforts=tuple(sorted(efforts_by_cli.get(agent.cli, set()))) if agent.can_switch_port else ())
                  for agent in agents.values()]
        return Discovery(office, grants, tuple(agents), min(limit, 1048576), mark,
                         registry, accounts, kinds, caller["role"], lead, attachment_limit)
    except (KeyError, TypeError, AttributeError):
        raise invalid() from None
