"""Capability-driven Telegram keyboards, slash-command parser, and inline pickers.

Invariants:
- Persistent ReplyKeyboardMarkup and `setMyCommands` reflect ONLY actions
  present in `effective_actions` / `effective_office_actions`.
- Slash-command parsing uses `r"/(\\w+)(?:@\\w+)?(?:\\s|$)"` so prompts starting
  with Unix paths (e.g. `/var/log/messages`) are never misclassified as commands.
- Sticky reply-keyboard taps match both current and stale button labels.
- Inline pickers keep all action state local and emit compact opaque
  `callback_data` (`<nonce>:<index>`, strictly <= 64 UTF-8 bytes).
"""
from __future__ import annotations

import hashlib
import re
import secrets
from typing import Any

CLI_LABELS: dict[str, str] = {
    "claude": "🤖 Claude",
    "codex": "⚙️ Codex",
    "agy": "💫 Agy",
    "grok": "🚀 Grok",
}

STICKY_AGENT_PREFIX = "🎯 Agent · "

BUTTON_LABELS: dict[str, str] = {
    "overview": "📋 Overview",
    "agents": "🎯 Agent",
    "sessions": "📂 Sessions",
    "new": "✨ New chat",
    "activity": "🛠 Activity",
    "model": "🎛 Model",
    "effort": "⚡ Effort",
    "memory": "🧠 Memory",
    "usage": "📊 Usage",
    "settings": "⚙️ Settings",
    "status": "📍 Status",
    "help": "❓ Help",
    "hide": "🙈 Hide menu",
}

COMMAND_DESCRIPTIONS: dict[str, str] = {
    "start": "Show the keyboard and help",
    "menu": "Show the persistent keyboard",
    "status": "Show the current target and settings",
    "overview": "Show office agents and live presence",
    "agents": "Choose an office agent",
    "cli": "Switch CLI in this conversation",
    "sessions": "Resume or start a conversation",
    "new": "Start a fresh conversation",
    "activity": "Toggle live tool activity for this chat",
    "cancel": "Stop the active run",
    "help": "Show available commands",
}

PAGE_SIZE = 7
_SLASH_RE = re.compile(r"/(\w+)(?:@\w+)?(?:\s|$)", re.ASCII)


def nonce() -> str:
    """Short URL-safe opaque token (12 ASCII chars)."""
    return secrets.token_urlsafe(9)


def compact_target_callback(target_id: str) -> str:
    """Deterministic 18-byte callback_data token (`<=64` UTF-8 bytes for any target name)."""
    digest = hashlib.sha256(target_id.encode("utf-8")).hexdigest()[:16]
    return f"a:{digest}"


def parse_command(text: str) -> tuple[str | None, str]:
    """Parse a slash command or sticky reply-keyboard tap.

    Returns `(command_key, arg_text)` or `(None, "")` for ordinary prompts
    (including prompts starting with Unix file paths like `/var/log/messages`).
    """
    match = _SLASH_RE.match(text)
    if match:
        cmd = match.group(1).lower()
        rest = text[match.end() :].strip()
        return cmd, rest

    stripped = text.strip()
    for cli_name, label in CLI_LABELS.items():
        if stripped in (label, label + " ●"):
            return f"cli:{cli_name}", ""

    if stripped.startswith(STICKY_AGENT_PREFIX):
        return "agents", ""

    for key, label in BUTTON_LABELS.items():
        if stripped == label or stripped.startswith(label + " · "):
            return key, ""

    return None, ""


def _selected_target(snapshot: Any) -> Any | None:
    selected_id = getattr(snapshot, "selected_target_id", None)
    for target in getattr(snapshot, "targets", ()):
        if getattr(target, "id", None) == selected_id:
            return target
    return None


def _short(value: str, max_len: int = 22) -> str:
    if len(value) <= max_len:
        return value
    return value[: max_len - 1] + "…"


def build_keyboard(snapshot: Any) -> dict[str, Any]:
    """Build a capability-driven persistent `ReplyKeyboardMarkup` from `ChatSnapshot`."""
    backend = snapshot.backend
    kind = getattr(backend, "kind", "agent")
    office_actions = set(getattr(backend, "effective_office_actions", ()) or ())
    target = _selected_target(snapshot)
    target_actions = set(getattr(target, "effective_actions", ()) or ()) if target is not None else set()
    targets = list(getattr(snapshot, "targets", ()) or ())
    activity_on = bool(getattr(snapshot.preferences, "activity", True))

    rows: list[list[dict[str, str]]] = []

    if kind == "agent":
        if len(targets) > 1:
            cli_row = []
            for item in targets:
                cli_name = getattr(item, "cli", None) or getattr(item, "id", "")
                base = CLI_LABELS.get(cli_name, getattr(item, "label", cli_name))
                mark = " ●" if getattr(item, "id", None) == snapshot.selected_target_id else ""
                cli_row.append({"text": base + mark})
            rows.append(cli_row)

        session_row: list[dict[str, str]] = []
        if "list_sessions" in target_actions or "sessions" in target_actions:
            session_row.append({"text": BUTTON_LABELS["sessions"]})
        if "new_session" in target_actions or "new" in target_actions:
            session_row.append({"text": BUTTON_LABELS["new"]})
        if session_row:
            rows.append(session_row)
    else:
        if "agents_read" in office_actions or "select_target" in office_actions or targets:
            active_label = getattr(target, "label", "(select agent)") if target is not None else "(none)"
            rows.append([{"text": STICKY_AGENT_PREFIX + _short(active_label)}])

        office_row: list[dict[str, str]] = []
        if "overview" in office_actions:
            office_row.append({"text": BUTTON_LABELS["overview"]})
        if "new_session" in target_actions or "new" in target_actions:
            office_row.append({"text": BUTTON_LABELS["new"]})
        if office_row:
            rows.append(office_row)

    controls_row: list[dict[str, str]] = [
        {"text": f"{BUTTON_LABELS['activity']} · {'On' if activity_on else 'Off'}"},
        {"text": BUTTON_LABELS["help"]},
        {"text": BUTTON_LABELS["hide"]},
    ]
    rows.append(controls_row)

    return {
        "resize_keyboard": True,
        "is_persistent": True,
        "keyboard": rows,
    }


def build_commands(snapshot: Any) -> list[dict[str, str]]:
    """Build the Telegram `setMyCommands` payload strictly from effective PoC actions."""
    backend = snapshot.backend
    kind = getattr(backend, "kind", "agent")
    office_actions = set(getattr(backend, "effective_office_actions", ()) or ())
    target = _selected_target(snapshot)
    target_actions = set(getattr(target, "effective_actions", ()) or ()) if target is not None else set()
    targets = list(getattr(snapshot, "targets", ()) or ())

    names: list[str] = ["start", "menu", "status"]
    if kind == "mesh":
        if "overview" in office_actions:
            names.append("overview")
        if "agents_read" in office_actions or "select_target" in office_actions or targets:
            names.append("agents")
    elif len(targets) > 1:
        names.append("cli")

    if "list_sessions" in target_actions or "sessions" in target_actions:
        names.append("sessions")
    if "new_session" in target_actions or "new" in target_actions:
        names.append("new")
    names.extend(["activity", "cancel", "help"])

    return [{"command": name, "description": COMMAND_DESCRIPTIONS[name]} for name in names]


def build_picker(
    field: str,
    text: str,
    choices: list[tuple[Any, str]],
    selected: Any,
    *,
    page: int = 0,
    extra_rows: list[list[tuple[str, dict[str, Any]]]] | None = None,
) -> dict[str, Any]:
    """Build a paginated inline keyboard with opaque `<nonce>:<index>` callback tokens.

    Every emitted `callback_data` is guaranteed `<= 64` UTF-8 bytes regardless of
    choice label or value length.
    """
    menu_id = nonce()
    actions: list[dict[str, Any]] = []
    rows: list[list[dict[str, str]]] = []

    def button(label: str, **action: Any) -> dict[str, str]:
        data = f"{menu_id}:{len(actions)}"
        actions.append(action)
        return {"text": label[:64], "callback_data": data}

    start = max(0, int(page)) * PAGE_SIZE
    for value, label in choices[start : start + PAGE_SIZE]:
        mark = "● " if selected == value else ""
        rows.append([button(mark + label, value=value)])

    nav: list[dict[str, str]] = []
    if page > 0:
        nav.append(button("‹ Back", page=page - 1))
    if start + PAGE_SIZE < len(choices):
        nav.append(button("More ›", page=page + 1))
    if nav:
        rows.append(nav)

    for extra_row in extra_rows or ():
        rows.append([button(label, **action) for label, action in extra_row])

    rows.append([button("Cancel", dismiss=True)])
    return {
        "id": menu_id,
        "field": field,
        "text": text,
        "markup": {"inline_keyboard": rows},
        "actions": actions,
    }


def format_status(snapshot: Any) -> str:
    """Format `/status` cleanly from `ChatSnapshot`."""
    backend = snapshot.backend
    target = _selected_target(snapshot)
    activity_state = "Working" if snapshot.active_turn is not None else "Idle"
    act_pref = "On" if getattr(snapshot.preferences, "activity", True) else "Off"

    if getattr(backend, "kind", "agent") == "agent":
        if target is not None:
            cli_name = getattr(target, "cli", None) or getattr(target, "id", "")
            target_label = CLI_LABELS.get(cli_name, getattr(target, "label", cli_name))
        else:
            target_label = "Unavailable"
        session = snapshot.active_session
        session_label = session.label if session is not None else "No active chat"
        lines = [
            f"{target_label} · {activity_state}",
            f"Session · {session_label}",
            f"Activity · {act_pref}",
        ]
        policy = getattr(backend, "permissions_policy", None)
        if policy:
            lines.append(f"Permissions · {policy}")
        return "\n".join(lines)

    active_label = getattr(target, "label", "(none selected)") if target is not None else "(none selected)"
    lines = [
        f"Office · {activity_state}",
        f"Active agent · {active_label}",
        f"Activity · {act_pref}",
    ]
    targets = list(getattr(snapshot, "targets", ()) or ())
    if targets:
        lines.append("")
        for item in targets:
            mark = "● " if getattr(item, "id", None) == snapshot.selected_target_id else "  "
            lines.append(f"{mark}{item.label} [{item.port_type}] — {item.presence}")
    return "\n".join(lines)


def format_overview(entries: list[Any], selected_target_id: str | None = None) -> str:
    """Format office roster/overview from `OverviewEntry(target, doing)` items."""
    if not entries:
        return "No office agents are currently enrolled."
    lines = ["Office overview:"]
    for entry in entries:
        item = getattr(entry, "target", entry)
        mark = "● " if getattr(item, "id", None) == selected_target_id else "  "
        doing = getattr(entry, "doing", None)
        suffix = f" · doing: {doing}" if doing else ""
        lines.append(f"{mark}{item.label} [{item.port_type}] — {item.presence}{suffix}")
    return "\n".join(lines)


def format_help(snapshot: Any) -> str:
    """Format concise capability-accurate help text."""
    backend = snapshot.backend
    kind = getattr(backend, "kind", "agent")
    if kind == "mesh":
        return (
            "Connected to h-mesh office. Send a message to talk to the active agent.\n"
            "Use /overview to see enrolled agents, /agents to switch active agent, "
            "/new to start a fresh thread, /activity to toggle live tool progress, "
            "and Stop or /cancel during a run. Use /menu to restore the keyboard."
        )
    return (
        "Connected to h-agent. Send a message to get started.\n"
        "Use /sessions to switch or start conversations, /new for a fresh chat, "
        "/activity to toggle live tool progress, and Stop or /cancel during a run. "
        "Use /menu to restore the keyboard."
    )
