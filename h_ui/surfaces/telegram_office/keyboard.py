"""Capability-driven keyboard, pickers, parser, and formatters for `telegram_office` v2.

Zero `h_ui.office` imports so this module stays pure presentation and trivially unit-testable.
"""
from __future__ import annotations

import re
from typing import Any

from h_ui.surfaces.telegram.keyboard import PAGE_SIZE, build_picker, nonce

_AGENT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_MENTION_RE = re.compile(r"^@([a-zA-Z0-9][a-zA-Z0-9-]{0,62})(?:[ \t]+(.*))?$", re.DOTALL)
_CMD_RE = re.compile(r"^/([a-zA-Z][a-zA-Z0-9_]{0,31})(?:@[A-Za-z0-9_]{3,64})?(?:\s+(.*))?$", re.DOTALL)

INFRA_NAMES = frozenset({"api", "host", "relay", "office", "watchdog", "switch", "all", "pod", "tenant", "agent"})
HIRE_CLIS = ("claude", "codex", "agy", "grok")
HIRE_PORT_TYPES = ("headless", "openshell", "tmux")
HIRE_EFFORTS = ("low", "medium", "high")

OFFICE_BUTTONS = {
    "target": "🎯 Agent",
    "choose_target": "🎯 Choose agent",
    "overview": "📋 Overview",
    "ticket": "🎫 Add ticket",
    "lifecycle": "⏯ Lifecycle",
    "port": "🔀 Port",
    "hire": "➕ Hire",
    "alerts": "🔔 Alerts",
    "broadcast": "📢 Broadcast",
    "new": "✨ New chat",
    "usage": "📊 Usage",
    "activity": "🛠 Activity",
    "help": "❓ Help",
    "hide": "🙈 Hide menu",
}

# Commands permanently dropped for safety or architecture.
POC_STUB_COMMANDS: dict[str, str] = {
    "watch": "Live tmux /watch pane tail is dropped (use tmux directly; Activity shows tool steps).",
    "unwatch": "Live tmux /watch pane tail is dropped.",
    "run": "Raw /run terminal commands are dropped for safety.",
}

_PRESENCE_ICON = {
    "working": "🟢",
    "idle": "⚪",
    "unknown": "❔",
}


def valid_hire_name(raw: str) -> str | None:
    """Validate an agent name for hiring; returns normalized name or None."""
    if not isinstance(raw, str):
        return None
    name = raw.strip()
    if not _AGENT_RE.fullmatch(name) or name.isdigit() or name in INFRA_NAMES:
        return None
    return name


def parse_mention(text: str) -> tuple[str, str] | None:
    """Parse a strictly leading `@agent <message>` override (inline `@word` returns None)."""
    if not isinstance(text, str) or not text.startswith("@"):
        return None
    m = _MENTION_RE.match(text)
    if not m:
        return None
    agent = m.group(1).lower()
    if not _AGENT_RE.fullmatch(agent) or agent.isdigit():
        return None
    body = (m.group(2) or "").strip()
    return agent, body


def parse_office_input(text: str) -> tuple[str | None, str]:
    """Parse an office slash command or sticky keyboard button; plain prompts return `(None, text)`."""
    stripped = text.strip()
    if not stripped:
        return None, ""

    if stripped.startswith(OFFICE_BUTTONS["target"] + ":") or stripped == OFFICE_BUTTONS["choose_target"]:
        return "agents", ""
    if stripped == OFFICE_BUTTONS["overview"]:
        return "overview", ""
    if stripped == OFFICE_BUTTONS["ticket"]:
        return "ticket", ""
    if stripped == OFFICE_BUTTONS["lifecycle"]:
        return "lifecycle", ""
    if stripped == OFFICE_BUTTONS["port"]:
        return "port", ""
    if stripped == OFFICE_BUTTONS["hire"]:
        return "hire", ""
    if stripped == OFFICE_BUTTONS["alerts"]:
        return "alerts", ""
    if stripped == OFFICE_BUTTONS["broadcast"]:
        return "broadcast", ""
    if stripped == OFFICE_BUTTONS["new"]:
        return "new", ""
    if stripped == OFFICE_BUTTONS["usage"]:
        return "usage", ""
    if stripped == OFFICE_BUTTONS["activity"] or stripped.startswith(OFFICE_BUTTONS["activity"] + " ·"):
        return "activity", ""
    if stripped == OFFICE_BUTTONS["help"]:
        return "help", ""
    if stripped == OFFICE_BUTTONS["hide"]:
        return "hide", ""

    if stripped.startswith("/"):
        first = stripped.split(None, 1)[0]
        # Treat Unix file paths like `/var/log/messages` as ordinary prompts.
        if "/" in first[1:]:
            return None, text
        m = _CMD_RE.match(stripped)
        if m:
            cmd = m.group(1).lower()
            if cmd == "addticket":
                cmd = "ticket"
            return cmd, (m.group(2) or "").strip()
    return None, text


def _grants(snapshot: Any) -> frozenset[str]:
    return frozenset(getattr(snapshot, "grants", ()) or getattr(snapshot, "office_grants", ()) or ())


def has_grant(snapshot: Any, *names: str) -> bool:
    grants = _grants(snapshot)
    return all(n in grants for n in names)


def has_any_grant(snapshot: Any, *names: str) -> bool:
    grants = _grants(snapshot)
    return any(n in grants for n in names)


def selected_agent_obj(snapshot: Any) -> Any | None:
    selected = getattr(snapshot, "selected_agent", None) or getattr(snapshot, "selected", None)
    if not selected:
        return None
    for ag in tuple(getattr(snapshot, "agents", ()) or ()):
        name = getattr(ag, "name", None) or getattr(ag, "agent", None)
        if name == selected:
            return ag
    return None


def can_broadcast(snapshot: Any) -> bool:
    explicit = getattr(snapshot, "can_broadcast", None)
    if isinstance(explicit, bool):
        return explicit and has_grant(snapshot, "broadcast")
    return has_grant(snapshot, "broadcast")


def agent_badge(agent: Any) -> str:
    name = getattr(agent, "name", None) or getattr(agent, "agent", "?")
    ptype = getattr(agent, "port_type", "")
    state = getattr(agent, "presence", None)
    if not isinstance(state, str):
        state = getattr(state, "state", "unknown")
    icon = _PRESENCE_ICON.get(state, "❔")
    tags: list[str] = []
    if ptype:
        tags.append(str(ptype))
    tags.append(state)
    if getattr(agent, "lead", False):
        tags.append("lead")
    if getattr(agent, "paused", False):
        tags.append("paused")
    if getattr(agent, "delivery_unverified", False):
        tags.append("unverified")
    switching = getattr(agent, "switching", None)
    if switching is not None:
        tags.append(f"switching {switching.from_port}→{switching.to_port}")
    return f"{icon} {name} ({', '.join(tags)})"


def build_office_keyboard(snapshot: Any) -> dict[str, Any]:
    """Build the capability-gated persistent ReplyKeyboardMarkup for the office client."""
    selected = getattr(snapshot, "selected", None) or getattr(snapshot, "selected_agent", None)
    sel_obj = selected_agent_obj(snapshot)
    rows: list[list[str]] = []

    if has_grant(snapshot, "agents_read"):
        target_btn = f"{OFFICE_BUTTONS['target']}: {selected}" if selected else OFFICE_BUTTONS["choose_target"]
        rows.append([target_btn])

    row2: list[str] = []
    if has_any_grant(snapshot, "overview", "agents_read"):
        row2.append(OFFICE_BUTTONS["overview"])
    if has_grant(snapshot, "board_write"):
        row2.append(OFFICE_BUTTONS["ticket"])
    if row2:
        rows.append(row2)

    row3: list[str] = []
    if has_grant(snapshot, "agents_admin"):
        row3.append(OFFICE_BUTTONS["lifecycle"])
    if has_grant(snapshot, "agents_admin", "providers"):
        row3.append(OFFICE_BUTTONS["hire"])
    if getattr(snapshot, "role", None) == "operator" and has_grant(snapshot, "agents_switch_port"):
        row3.append(OFFICE_BUTTONS["port"])
    if row3:
        rows.append(row3)

    row4: list[str] = []
    if has_grant(snapshot, "alerts"):
        row4.append(OFFICE_BUTTONS["alerts"])
    if can_broadcast(snapshot):
        row4.append(OFFICE_BUTTONS["broadcast"])
    if row4:
        rows.append(row4)

    row5: list[str] = []
    if sel_obj is not None and getattr(sel_obj, "can_new", False):
        row5.append(OFFICE_BUTTONS["new"])
    if has_grant(snapshot, "usage"):
        row5.append(OFFICE_BUTTONS["usage"])
    if row5:
        rows.append(row5)

    act = "On" if getattr(snapshot, "activity_enabled", True) else "Off"
    rows.append([f"{OFFICE_BUTTONS['activity']} · {act}", OFFICE_BUTTONS["help"], OFFICE_BUTTONS["hide"]])

    return {
        "keyboard": rows,
        "resize_keyboard": True,
        "is_persistent": True,
    }


def build_office_commands(snapshot: Any, *, voice_enabled: bool = False) -> list[dict[str, str]]:
    """Build the capability-filtered `setMyCommands` list for the office client."""
    sel_obj = selected_agent_obj(snapshot)
    cmds: list[tuple[str, str]] = [
        ("start", "Show office keyboard and help"),
        ("menu", "Restore the persistent keyboard"),
        ("status", "Show office status, queues and selected agent"),
    ]
    if has_grant(snapshot, "agents_read"):
        cmds.append(("agents", "Choose target colleague agent"))
    if has_any_grant(snapshot, "overview", "agents_read"):
        cmds.append(("overview", "Show colleague roster, presence and active tasks"))
    if has_grant(snapshot, "board_read"):
        cmds.append(("board", "Show task board (/board or /board all)"))
    if has_grant(snapshot, "board_write"):
        cmds.append(("ticket", "Add a task ticket (confirmed)"))
    if has_grant(snapshot, "agents_admin"):
        cmds.append(("lifecycle", "Pause, resume or retire an agent (confirmed)"))
    if has_grant(snapshot, "agents_admin", "providers"):
        cmds.append(("hire", "Hire a new colleague agent (confirmed)"))
    if snapshot.role == "operator" and has_grant(snapshot, "agents_switch_port"):
        cmds.append(("port", "Switch a colleague between headless and tmux (confirmed)"))
    if can_broadcast(snapshot):
        cmds.append(("broadcast", "Broadcast message to all participants (confirmed)"))
    if has_grant(snapshot, "alerts"):
        cmds.append(("alerts", "Show recent watchdog alerts"))
    if has_grant(snapshot, "usage"):
        cmds.append(("usage", "Show office usage totals and tokens"))
    if has_grant(snapshot, "deliveries"):
        cmds.append(("delivery", "Check latest delivery status"))
    if snapshot.role == "operator" and has_grant(snapshot, "agents_read"):
        cmds.append(("dead", "Inspect dead-letter metadata (/dead [agent|host])"))
    if sel_obj is not None and getattr(sel_obj, "can_new", False):
        cmds.append(("new", "Rotate local conversation context (confirmed)"))
        cmds.append(("forget", "Alias for /new (local context rotation only)"))
    if sel_obj is not None and getattr(sel_obj, "can_history", False):
        cmds.append(("history", "Show recent turns for this pairing's context"))
    if snapshot.role == "operator":
        cmds.append(("accounts", "Show host and agent CLI account names (read-only)"))
    if voice_enabled:
        cmds.append(("voice", "Voice replies · /voice on or /voice off"))
    cmds.extend([
        ("activity", "Toggle live tool activity on or off"),
        ("cancel", "Stop live run, dismiss wait, or cancel menu"),
        ("help", "Show available commands"),
    ])
    return [{"command": c, "description": d} for c, d in cmds]


def format_overview(snapshot: Any, tickets: tuple[Any, ...] | list[Any] | None = None) -> str:
    office = getattr(snapshot, "office", "office")
    selected = getattr(snapshot, "selected", None) or getattr(snapshot, "selected_agent", None)
    agents = tuple(getattr(snapshot, "agents", ()) or ())
    doing_by_agent: dict[str, str] = {}
    if tickets:
        for t in tickets:
            st = getattr(t, "state", None)
            ag = getattr(t, "agent", None)
            title = getattr(t, "title", None)
            if st == "doing" and isinstance(ag, str) and ag not in doing_by_agent and isinstance(title, str) and title:
                doing_by_agent[ag] = title
    lines = [f"📋 Office Overview · {office}"]
    if not agents:
        lines.append("No colleague agents enrolled.")
        return "\n".join(lines)
    for ag in agents:
        name = getattr(ag, "name", None) or getattr(ag, "agent", "?")
        marker = " ●" if name == selected else ""
        detail_bits: list[str] = []
        cli = getattr(ag, "cli", None)
        model = getattr(ag, "model", None)
        effort = getattr(ag, "effort", None)
        if cli:
            detail_bits.append(str(cli))
        if model:
            detail_bits.append(str(model))
        if effort:
            detail_bits.append(f"effort={effort}")
        suffix = f" [{', '.join(detail_bits)}]" if detail_bits else ""
        doing = f" — doing: {doing_by_agent[name]}" if name in doing_by_agent else ""
        lines.append(f"• {agent_badge(ag)}{marker}{suffix}{doing}")
    return "\n".join(lines)


def format_status(snapshot: Any, agent_status: Any | None = None) -> str:
    office = getattr(snapshot, "office", "office")
    selected = getattr(snapshot, "selected_agent", None) or getattr(snapshot, "selected", None)
    act = "On" if getattr(snapshot, "activity_enabled", True) else "Off"
    agents = tuple(getattr(snapshot, "agents", ()) or ())
    sel_obj = selected_agent_obj(snapshot)
    sel_info = agent_badge(sel_obj) if sel_obj is not None else "none selected"
    lines = [
        f"Office: {office}",
        f"Target: {sel_info}",
    ]
    if sel_obj is not None:
        cfg: list[str] = []
        for label, attr in (("cli", "cli"), ("provider", "provider"), ("model", "model"), ("effort", "effort")):
            val = getattr(sel_obj, attr, None)
            if val:
                cfg.append(f"{label}={val}")
        if cfg:
            lines.append("Config: " + ", ".join(cfg))
        accts = tuple(getattr(sel_obj, "accounts", ()) or ())
        if accts:
            lines.append("Accounts: " + ", ".join(accts))
    if agent_status is not None:
        ingress = getattr(agent_status, "ingress", None)
        egress = getattr(agent_status, "egress", None)
        dead = getattr(agent_status, "dead", None)
        if ingress is not None or egress is not None or dead is not None:
            lines.append(f"Queues: ingress={ingress or 0}, egress={egress or 0}, dead={dead or 0}")
        stalled = getattr(agent_status, "stalled", False)
        if stalled:
            lines.append("Warning: ingress stalled" if type(stalled) is bool else f"Warning: ingress stalled ({stalled})")
        if getattr(agent_status, "delivery_unverified", False):
            lines.append("Warning: delivery unverified")
    lines.append(f"Agents: {len(agents)}")
    lines.append(f"Activity: {act}")
    if getattr(snapshot, "active_turn_id", None):
        active_ag = getattr(snapshot, "active_agent", None) or selected or "agent"
        cancellable = " (Stop available)" if getattr(snapshot, "can_cancel", False) else " (tmux wait)"
        lines.append(f"Active turn: {active_ag}{cancellable}")
    return "\n".join(lines)


def format_accounts(snapshot: Any) -> str:
    office = getattr(snapshot, "office", "office")
    accounts = getattr(snapshot, "accounts", None) or {}
    agents = tuple(getattr(snapshot, "agents", ()) or ())
    lines = [f"👤 Named Accounts (read-only) · {office}"]
    if isinstance(accounts, dict) and accounts:
        lines.append("Host CLIs:")
        for cli in sorted(accounts):
            names = tuple(accounts[cli] or ())
            lines.append(f"• {cli}: {', '.join(names) if names else 'none'}")
    else:
        lines.append("Host CLIs: none reported.")
    agent_rows: list[str] = []
    for ag in agents:
        accts = tuple(getattr(ag, "accounts", ()) or ())
        if accts:
            name = getattr(ag, "name", None) or getattr(ag, "agent", "?")
            cli = getattr(ag, "cli", None)
            tag = f" ({cli})" if cli else ""
            agent_rows.append(f"• {name}{tag}: {', '.join(accts)}")
    if agent_rows:
        lines.append("")
        lines.append("By colleague:")
        lines.extend(agent_rows)
    lines.append("")
    lines.append("Read-only discovery (names only). Manage accounts on the host CLI.")
    return "\n".join(lines)


def format_board(tickets: tuple[Any, ...] | list[Any], scope_label: str = "all") -> str:
    lines = [f"📌 Task Board · {scope_label}"]
    if not tickets:
        lines.append("No tickets.")
        return "\n".join(lines)

    by_agent: dict[str, dict[str, list[Any]]] = {}
    for t in tickets:
        ag = getattr(t, "agent", "?") or "?"
        st = getattr(t, "state", "todo") or "todo"
        by_agent.setdefault(ag, {"doing": [], "todo": [], "hold": [], "done": []}).setdefault(st, []).append(t)

    def _fmt_ticket(t: Any) -> str:
        tid = str(getattr(t, "id", "") or "")[:8]
        title = getattr(t, "title", "") or "(untitled)"
        prio = getattr(t, "priority", None)
        p_tag = f" [{prio}]" if prio else ""
        id_tag = f" ({tid})" if tid else ""
        return f"  - {title}{p_tag}{id_tag}"

    for ag in sorted(by_agent):
        lanes = by_agent[ag]
        if scope_label == "all" or len(by_agent) > 1:
            lines.append("")
            lines.append(f"Agent: {ag}")
        if lanes.get("doing"):
            lines.append("Doing:")
            for t in lanes["doing"]:
                lines.append(_fmt_ticket(t))
        if lanes.get("todo"):
            todo_list = lanes["todo"]
            lines.append(f"Todo ({len(todo_list)}):")
            for t in todo_list[:10]:
                lines.append(_fmt_ticket(t))
            if len(todo_list) > 10:
                lines.append(f"  … +{len(todo_list) - 10} more")
        if lanes.get("hold"):
            lines.append("Hold:")
            for t in lanes["hold"]:
                lines.append(_fmt_ticket(t))
        done_count = len(lanes.get("done", ()))
        lines.append(f"Done: {done_count}")
    return "\n".join(lines)


def format_dead(agent_name: str, entries: tuple[Any, ...] | list[Any]) -> str:
    """Render dead-letter metadata ONLY (never raw text, error strings, or previews)."""
    lines = [f"🪦 Dead Letters · {agent_name}"]
    if not entries:
        lines.append("Queue is empty (0 dead letters).")
        return "\n".join(lines)
    for item in entries:
        pos = getattr(item, "position", "?")
        valid = getattr(item, "valid", True)
        kind = getattr(item, "kind", None) or "unknown"
        src = getattr(item, "source", None) or "?"
        dst = getattr(item, "destination", None) or agent_name
        sid = str(getattr(item, "stream_id", "") or "")[:12]
        size = getattr(item, "size_bytes", None)
        bits = [f"#{pos}"]
        if not valid:
            bits.append("invalid")
        bits.append(str(kind))
        bits.append(f"{src} -> {dst}")
        if sid:
            bits.append(f"id={sid}")
        if isinstance(size, int):
            bits.append(f"{size} B")
        lines.append("• " + ", ".join(bits))
    return "\n".join(lines)


def format_history(agent_name: str, turns: tuple[Any, ...] | list[Any]) -> str:
    lines = [f"🕘 History · {agent_name} (current local context)"]
    if not turns:
        lines.append("No recorded turns in this pairing's current context.")
        return "\n".join(lines)
    for t in turns:
        role = getattr(t, "role", "?") or "?"
        content = getattr(t, "content", "") or ""
        ts = getattr(t, "ts", "") or ""
        hdr = f"{role} ({ts}):" if ts else f"{role}:"
        lines.append(hdr)
        lines.append(content)
        lines.append("")
    return "\n".join(lines).rstrip()


def format_delivery(delivery: Any) -> str:
    state = getattr(delivery, "state", "unknown")
    conf = getattr(delivery, "confirmation", None)
    locs = tuple(getattr(delivery, "locations", ()) or ())
    lines = [f"📦 Delivery status: {state}"]
    if conf:
        lines.append(f"Confirmation: {conf}")
    if locs:
        parts: list[str] = []
        for loc in locs:
            if isinstance(loc, tuple) and len(loc) == 2:
                parts.append(f"{loc[0]}:{loc[1]}")
            elif isinstance(loc, dict):
                parts.append(f"{loc.get('agent', '?')}:{loc.get('stage', '?')}")
            else:
                parts.append(str(loc))
        lines.append("Locations: " + ", ".join(parts))
    return "\n".join(lines)


def _is_num(value: Any) -> bool:
    return type(value) is int or type(value) is float


def _fmt_num(value: int | float) -> str:
    if type(value) is int:
        return str(value)
    if float(value).is_integer():
        return str(int(value))
    return f"{float(value):g}"


def _format_token_bits(counters: dict[str, Any]) -> list[str]:
    bits: list[str] = []
    inp = None
    out = None
    consumed: set[str] = set()
    for in_key, out_key in (("input", "output"), ("input_tokens", "output_tokens"), ("prompt_tokens", "completion_tokens")):
        if in_key in counters or out_key in counters:
            if _is_num(counters.get(in_key)):
                inp = (inp or 0) + counters[in_key]
                consumed.add(in_key)
            if _is_num(counters.get(out_key)):
                out = (out or 0) + counters[out_key]
                consumed.add(out_key)
    if inp is not None and out is not None:
        bits.append(f"{_fmt_num(inp)} in / {_fmt_num(out)} out tokens")
    elif inp is not None:
        bits.append(f"{_fmt_num(inp)} in tokens")
    elif out is not None:
        bits.append(f"{_fmt_num(out)} out tokens")
    for k, v in sorted(counters.items()):
        if k in consumed or not _is_num(v) or v == 0:
            continue
        bits.append(f"{k}={_fmt_num(v)}")
    return bits


def _format_usage_row(
    item: dict[str, Any],
    *,
    row_info: dict[str, Any] | None = None,
    headless_info: dict[str, Any] | None = None,
    headless_section: bool = False,
) -> str:
    name = item.get("agent") or item.get("name") or "?"
    bits: list[str] = []

    if not headless_section:
        usd = item.get("usd") if "usd" in item else item.get("total_usd")
        hl_runs = item.get("headless_runs") if type(item.get("headless_runs")) is int else None
        agent_unpriced = (
            item.get("unpriced") is True
            or (row_info is not None and row_info["has_unpriced"] and not row_info["has_priced"])
            or (headless_info is not None and (row_info is None or not row_info["has_priced"]))
            or (hl_runs is not None and hl_runs > 0 and (row_info is None or not row_info["has_priced"]))
        )
        if not _is_num(usd) or (float(usd) == 0.0 and agent_unpriced):
            bits.append("cost unknown")
        else:
            bits.append(f"${float(usd):.4f}")

        runs = item.get("runs") if type(item.get("runs")) is int else None
        if runs is None and hl_runs is not None and hl_runs > 0:
            runs = hl_runs
        if runs is None and headless_info is not None and headless_info["runs"] > 0:
            runs = headless_info["runs"]
        if runs is not None and runs > 0:
            bits.append(f"{runs} {'run' if runs == 1 else 'runs'}")

        counters: dict[str, Any] = {}
        if row_info is not None:
            if row_info["not_collected"] and headless_info is None:
                bits.append("not collected")
            elif row_info["has_io"]:
                counters["input"] = row_info["input"]
                counters["output"] = row_info["output"]
                for k, v in row_info["extras"].items():
                    counters[k] = counters.get(k, 0) + v
        if headless_info is not None and headless_info["usage"]:
            for k, v in headless_info["usage"].items():
                counters[k] = counters.get(k, 0) + v
        for k, v in item.items():
            if k in ("agent", "name", "usd", "total_usd", "runs", "headless_runs", "unpriced", "collected", "usage_is_incomplete"):
                continue
            if _is_num(v) and k not in counters:
                counters[k] = v
        bits.extend(_format_token_bits(counters))
        if headless_info is not None and headless_info["incomplete"]:
            bits.append("partial")
    else:
        runs = item.get("runs") if type(item.get("runs")) is int else None
        if runs is not None:
            bits.append(f"{runs} {'run' if runs == 1 else 'runs'}")
        counters = {}
        if isinstance(item.get("usage"), dict):
            for k, v in item["usage"].items():
                if isinstance(k, str) and _is_num(v):
                    counters[k] = v
        for k, v in item.items():
            if k in ("agent", "name", "usd", "total_usd", "runs", "headless_runs", "usage", "unpriced", "collected", "usage_is_incomplete"):
                continue
            if _is_num(v) and k not in counters:
                counters[k] = v
        bits.extend(_format_token_bits(counters))
        if item.get("usage_is_incomplete") is True:
            bits.append("partial")

    return f"• {name}: {', '.join(bits) if bits else 'recorded'}"


def format_usage(usage: Any) -> str:
    total = getattr(usage, "total_usd", None)
    by_agent = getattr(usage, "by_agent", None) or ()
    headless = getattr(usage, "headless", None) or ()
    raw_rows = getattr(usage, "rows", None) or ()

    rows_by_agent: dict[str, dict[str, Any]] = {}
    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        name = row.get("agent")
        if not isinstance(name, str) or not name:
            continue
        agg = rows_by_agent.setdefault(
            name,
            {"input": 0, "output": 0, "has_io": False, "extras": {}, "has_priced": False, "has_unpriced": False, "not_collected": True},
        )
        if row.get("collected") is not False:
            agg["not_collected"] = False
        row_usd = row.get("usd") if _is_num(row.get("usd")) else None
        if row.get("unpriced") is True or row_usd is None:
            agg["has_unpriced"] = True
        else:
            agg["has_priced"] = True
        if row.get("collected") is not False:
            inp = row.get("input") if _is_num(row.get("input")) else row.get("input_tokens")
            out = row.get("output") if _is_num(row.get("output")) else row.get("output_tokens")
            if _is_num(inp) or _is_num(out):
                agg["has_io"] = True
                if _is_num(inp):
                    agg["input"] += inp
                if _is_num(out):
                    agg["output"] += out
            for k in ("cache_read", "cache_write"):
                v = row.get(k)
                if _is_num(v) and v > 0:
                    agg["extras"][k] = agg["extras"].get(k, 0) + v

    headless_by_agent: dict[str, dict[str, Any]] = {}
    if isinstance(headless, (list, tuple)):
        for row in headless:
            if not isinstance(row, dict):
                continue
            name = row.get("agent")
            if not isinstance(name, str) or not name:
                continue
            agg = headless_by_agent.setdefault(name, {"runs": 0, "usage": {}, "incomplete": False})
            if type(row.get("runs")) is int and row["runs"] > 0:
                agg["runs"] += row["runs"]
            if row.get("usage_is_incomplete") is True:
                agg["incomplete"] = True
            if isinstance(row.get("usage"), dict):
                for k, v in row["usage"].items():
                    if isinstance(k, str) and _is_num(v):
                        agg["usage"][k] = agg["usage"].get(k, 0) + v

    any_unpriced = any(info["has_unpriced"] for info in rows_by_agent.values()) or bool(headless_by_agent)
    if isinstance(by_agent, (list, tuple)):
        for item in by_agent:
            if not isinstance(item, dict):
                continue
            u = item.get("usd") if "usd" in item else item.get("total_usd")
            if item.get("unpriced") is True or not _is_num(u):
                any_unpriced = True
            if type(item.get("headless_runs")) is int and item["headless_runs"] > 0:
                any_unpriced = True

    lines = ["📊 Office Usage"]
    if not _is_num(total) or (float(total) == 0.0 and any_unpriced):
        lines.append("Total USD: cost unknown")
    else:
        lines.append(f"Total USD: ${float(total):.4f}")

    if isinstance(by_agent, (list, tuple)) and by_agent:
        lines.append("")
        lines.append("By agent:")
        for item in by_agent:
            if isinstance(item, dict):
                name = item.get("agent") or item.get("name") or ""
                lines.append(_format_usage_row(
                    item,
                    row_info=rows_by_agent.get(name),
                    headless_info=headless_by_agent.get(name),
                ))
            else:
                lines.append(f"• {item}")
    elif isinstance(by_agent, dict) and by_agent:
        lines.append("")
        lines.append("By agent:")
        for name, val in sorted(by_agent.items()):
            lines.append(f"• {name}: ${float(val):.4f}" if _is_num(val) else f"• {name}: {val}")
    elif rows_by_agent:
        lines.append("")
        lines.append("By agent:")
        for name, info in sorted(rows_by_agent.items()):
            lines.append(_format_usage_row(
                {"agent": name, "usd": None if info["has_unpriced"] and not info["has_priced"] else 0.0},
                row_info=info,
                headless_info=headless_by_agent.get(name),
            ))

    if isinstance(headless, (list, tuple)) and headless:
        lines.append("")
        lines.append("Headless (unpriced):")
        for item in headless:
            lines.append(_format_usage_row(item, headless_section=True) if isinstance(item, dict) else f"• {item}")
    elif isinstance(headless, dict) and headless:
        lines.append("")
        lines.append("Headless (unpriced):")
        for k, v in sorted(headless.items()):
            lines.append(f"• {k}: {v}")
    return "\n".join(lines)


def format_alert(alert: Any) -> str:
    kind = getattr(alert, "kind", None) or getattr(alert, "code", None) or "alert"
    agent = getattr(alert, "agent", None)
    ts = getattr(alert, "ts", None)
    detail = getattr(alert, "text", None) or getattr(alert, "detail", None) or ""
    if kind == "sandbox":
        status = getattr(alert, "status", None)
        cluster = getattr(alert, "cluster", None)
        reason = getattr(alert, "reason", None)
        target = f" for cluster {cluster}" if cluster else ""
        if status == "ready":
            return "Sandbox ready again"
        if status == "unreachable":
            return f"Sandbox unreachable{target}" + (f" ({reason})" if reason else "")
        if status == "unready":
            return f"Sandbox not ready{target}" + (f" ({reason})" if reason else "")
        return "Unrecognised alert kind sandbox"
    if kind not in ("blocked", "stalled", "credential"):
        return f"Unrecognised alert kind {kind[:64]}"
    header = f"🔔 Alert ({kind})" + (f" · {agent}" if agent else "")
    if ts and not detail:
        return f"{header} · {ts}"
    return f"{header}\n{detail}".strip()


def format_alerts(alerts: tuple[Any, ...] | list[Any]) -> str:
    if not alerts:
        return "🔔 No recent watchdog alerts."
    lines = ["🔔 Recent watchdog alerts:"]
    for item in alerts:
        lines.append(f"• {format_alert(item).replace(chr(10), ' — ')}")
    return "\n".join(lines)


def format_help(snapshot: Any, *, voice_enabled: bool = False) -> str:
    office = getattr(snapshot, "office", "office")
    selected = getattr(snapshot, "selected", None) or getattr(snapshot, "selected_agent", None)
    target_line = f"Selected agent: {selected}" if selected else "No agent selected yet — use /agents."
    lines = [
        f"Connected to h-mesh office · {office}.",
        target_line,
        "Send a message, photo, or document to talk to the selected agent, or start with @agent <text> for a one-off send.",
        "",
        "Commands:",
    ]
    for item in build_office_commands(snapshot, voice_enabled=voice_enabled):
        lines.append(f"/{item['command']} — {item['description']}")
    lines.append("")
    lines.append("Use h-mesh CLI for ticket edits/deletes, provider writes, documents, coops and offices.")
    return "\n".join(lines)


__all__ = [
    "HIRE_CLIS",
    "HIRE_EFFORTS",
    "HIRE_PORT_TYPES",
    "INFRA_NAMES",
    "OFFICE_BUTTONS",
    "PAGE_SIZE",
    "POC_STUB_COMMANDS",
    "agent_badge",
    "build_office_commands",
    "build_office_keyboard",
    "build_picker",
    "can_broadcast",
    "format_accounts",
    "format_alert",
    "format_alerts",
    "format_board",
    "format_dead",
    "format_delivery",
    "format_help",
    "format_history",
    "format_overview",
    "format_status",
    "format_usage",
    "has_any_grant",
    "has_grant",
    "nonce",
    "parse_mention",
    "parse_office_input",
    "selected_agent_obj",
    "valid_hire_name",
]
