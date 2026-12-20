"""Capability-driven Telegram keyboards, slash-command parser, and inline pickers.

Invariants:
- Persistent ReplyKeyboardMarkup and `setMyCommands` reflect ONLY controls
  supported by the active target's `effective_actions` / `effective_office_actions`
  (plus read-only fixed model display when `tuning.model.mode == "fixed"`).
- Controls unsupported by the selected target are hidden completely.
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

_CLI_REASONS = {
    "not_installed": "not installed",
    "local_unsupported": "local inference unsupported",
    "mcp_unsupported": "incompatible MCP settings",
    "account_unavailable": "default account unavailable",
    "unknown_account_state": "unrecognized account state",
}

STICKY_AGENT_PREFIX = "🎯 Agent · "

BUTTON_LABELS: dict[str, str] = {
    "overview": "📋 Overview",
    "addticket": "🎫 Add ticket",
    "lifecycle": "⏯ Lifecycle",
    "hire": "➕ Hire",
    "alerts": "🔔 Alerts",
    "broadcast": "📢 Broadcast",
    "agents": "🎯 Agent",
    "sessions": "📂 Sessions",
    "new": "✨ New chat",
    "activity": "🛠 Activity",
    "model": "🎛 Model",
    "effort": "⚡ Effort",
    "memory": "🧠 Memory",
    "recall": "🧠 Recall",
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
    "settings": "Show session, tuning and permission settings",
    "overview": "Show office agents and live presence",
    "board": "Show task board for active agent or all",
    "addticket": "Queue a task ticket for an office agent",
    "lifecycle": "Pause, resume or retire an office agent",
    "hire": "Hire a new office agent",
    "retire": "Retire an office agent",
    "alerts": "Show recent office watchdog alerts",
    "broadcast": "Send a message to the whole office",
    "agents": "Choose an office agent",
    "cli": "Switch CLI in this conversation",
    "model": "Show or choose a model",
    "effort": "Choose reasoning effort",
    "memory": "Choose how many prior turns to include",
    "recall": "Toggle prior context on or off",
    "usage": "Show last run and session usage",
    "sessions": "Resume or start a conversation",
    "rename": "Rename the current conversation",
    "delete": "Delete the current conversation",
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


def _target_model_caps(target: Any | None) -> Any | None:
    caps = getattr(target, "caps", None)
    tuning = getattr(caps, "tuning", None)
    return getattr(tuning, "model", None)


def _is_model_fixed(target: Any | None) -> bool:
    model_caps = _target_model_caps(target)
    return model_caps is not None and getattr(model_caps, "mode", None) == "fixed"


def _control_flags(snapshot: Any) -> dict[str, bool]:
    backend = snapshot.backend
    kind = getattr(backend, "kind", "agent")
    office_actions = set(getattr(backend, "effective_office_actions", ()) or ())
    target = _selected_target(snapshot)
    target_actions = set(getattr(target, "effective_actions", ()) or ()) if target is not None else set()
    tuning = getattr(snapshot, "tuning", None)
    effective_model = getattr(tuning, "effective_model", "") if tuning is not None else ""
    model_editable = "model" in target_actions
    model_fixed = _is_model_fixed(target) and bool(effective_model)
    return {
        "model_editable": model_editable,
        "model_fixed": model_fixed,
        "show_model": model_editable or model_fixed,
        "show_effort": "effort" in target_actions,
        "show_memory": "memory" in target_actions,
        "show_usage": "usage" in target_actions or "usage" in office_actions,
        "show_sessions": "list_sessions" in target_actions or "sessions" in target_actions,
        "show_rename": "rename_session" in target_actions,
        "show_delete": "delete_session" in target_actions,
        "show_new": "new_session" in target_actions or "new" in target_actions,
        "show_overview": kind == "mesh" and "overview" in office_actions,
        "show_board": kind == "mesh" and "board_read" in office_actions,
        "show_addticket": kind == "mesh" and "board_write" in office_actions,
        "show_lifecycle": kind == "mesh" and "agents_admin" in office_actions,
        "show_hire": kind == "mesh" and {"agents_admin", "providers"} <= office_actions,
        "show_retire": kind == "mesh" and "agents_admin" in office_actions,
        "show_alerts": kind == "mesh" and "alerts" in office_actions,
        "show_broadcast": kind == "mesh" and "broadcast" in office_actions,
        "show_agents": kind == "mesh" and ("agents_read" in office_actions or "select_target" in office_actions),
    }


def _labelled(key: str, value: str | None = None) -> dict[str, str]:
    base = BUTTON_LABELS[key]
    if value:
        return {"text": f"{base} · {_short(value)}"}
    return {"text": base}


def build_keyboard(snapshot: Any) -> dict[str, Any]:
    """Build a capability-driven persistent `ReplyKeyboardMarkup` from `ChatSnapshot`."""
    backend = snapshot.backend
    kind = getattr(backend, "kind", "agent")
    target = _selected_target(snapshot)
    targets = list(getattr(snapshot, "targets", ()) or ())
    activity_on = bool(getattr(snapshot.preferences, "activity", True))
    tuning = getattr(snapshot, "tuning", None)
    flags = _control_flags(snapshot)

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

        tuning_row: list[dict[str, str]] = []
        if flags["show_model"]:
            val = getattr(tuning, "effective_model", "Default") if tuning is not None else "Default"
            tuning_row.append(_labelled("model", val))
        if flags["show_effort"]:
            val = getattr(tuning, "effective_effort", "Default") if tuning is not None else "Default"
            tuning_row.append(_labelled("effort", val))
        if tuning_row:
            rows.append(tuning_row)

        mem_usage_row: list[dict[str, str]] = []
        if flags["show_memory"]:
            val = getattr(tuning, "effective_memory", "Default") if tuning is not None else "Default"
            mem_usage_row.append(_labelled("memory", val))
        if flags["show_usage"]:
            mem_usage_row.append(_labelled("usage"))
        if mem_usage_row:
            rows.append(mem_usage_row)

        session_row: list[dict[str, str]] = []
        if flags["show_sessions"]:
            session_row.append(_labelled("sessions"))
        if flags["show_new"]:
            session_row.append(_labelled("new"))
        if session_row:
            rows.append(session_row)
    else:
        if flags["show_agents"] or targets:
            active_label = getattr(target, "label", "(select agent)") if target is not None else "(none)"
            rows.append([{"text": STICKY_AGENT_PREFIX + _short(active_label)}])

        tuning_row = []
        if flags["show_model"]:
            val = getattr(tuning, "effective_model", "Default") if tuning is not None else "Default"
            tuning_row.append(_labelled("model", val))
        if flags["show_effort"]:
            val = getattr(tuning, "effective_effort", "Default") if tuning is not None else "Default"
            tuning_row.append(_labelled("effort", val))
        if tuning_row:
            rows.append(tuning_row)

        office_primary_row: list[dict[str, str]] = []
        if flags["show_overview"]:
            office_primary_row.append(_labelled("overview"))
        if flags["show_addticket"]:
            office_primary_row.append(_labelled("addticket"))
        if office_primary_row:
            rows.append(office_primary_row)

        office_lifecycle_row: list[dict[str, str]] = []
        if flags["show_lifecycle"]:
            office_lifecycle_row.append(_labelled("lifecycle"))
        if flags["show_hire"]:
            office_lifecycle_row.append(_labelled("hire"))
        if office_lifecycle_row:
            rows.append(office_lifecycle_row)

        office_comms_row: list[dict[str, str]] = []
        if flags["show_alerts"]:
            office_comms_row.append(_labelled("alerts"))
        if flags["show_broadcast"]:
            office_comms_row.append(_labelled("broadcast"))
        if office_comms_row:
            rows.append(office_comms_row)

        office_session_row: list[dict[str, str]] = []
        if flags["show_new"]:
            office_session_row.append(_labelled("new"))
        if flags["show_usage"]:
            office_session_row.append(_labelled("usage"))
        if office_session_row:
            rows.append(office_session_row)

    rows.append([_labelled("activity", "On" if activity_on else "Off"), _labelled("settings")])
    rows.append([_labelled("help"), _labelled("hide")])

    return {
        "resize_keyboard": True,
        "is_persistent": True,
        "keyboard": rows,
    }


def build_commands(snapshot: Any) -> list[dict[str, str]]:
    """Build the Telegram `setMyCommands` payload strictly from supported target/office actions."""
    backend = snapshot.backend
    kind = getattr(backend, "kind", "agent")
    targets = list(getattr(snapshot, "targets", ()) or ())
    flags = _control_flags(snapshot)

    names: list[str] = ["start", "menu", "status", "settings"]
    if kind == "mesh":
        if flags["show_overview"]:
            names.append("overview")
        if flags["show_board"]:
            names.append("board")
        if flags["show_addticket"]:
            names.append("addticket")
        if flags["show_lifecycle"]:
            names.append("lifecycle")
        if flags["show_hire"]:
            names.append("hire")
        if flags["show_retire"]:
            names.append("retire")
        if flags["show_alerts"]:
            names.append("alerts")
        if flags["show_broadcast"]:
            names.append("broadcast")
        if flags["show_agents"] or targets:
            names.append("agents")
    elif len(targets) > 1:
        names.append("cli")

    if flags["show_model"]:
        names.append("model")
    if flags["show_effort"]:
        names.append("effort")
    if flags["show_memory"]:
        names.extend(["memory", "recall"])
    if flags["show_usage"]:
        names.append("usage")
    if flags["show_sessions"]:
        names.append("sessions")
    if flags["show_rename"]:
        names.append("rename")
    if flags["show_delete"]:
        names.append("delete")
    if flags["show_new"]:
        names.append("new")
    names.extend(["activity", "cancel", "help"])

    return [{"command": name, "description": COMMAND_DESCRIPTIONS[name]} for name in names]


def memory_choices(max_turns: int | None) -> list[tuple[int | None, str]]:
    """Build `/memory` depth options bounded by the backend's `max_turns` ceiling."""
    choices: list[tuple[int | None, str]] = [(None, "Service default"), (0, "Off")]
    if isinstance(max_turns, int) and max_turns > 0:
        candidates = sorted({1, 2, 3, 4, 5, 10, min(10, max_turns)})
        for count in candidates:
            if 0 < count <= max_turns:
                choices.append((count, f"{count} turn" + ("s" if count != 1 else "")))
    return choices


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

    def button(label: str, /, **action: Any) -> dict[str, str]:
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


def with_unavailable_clis(snapshot: Any, text: str, *, cli: str | None = None) -> str:
    """Render only known labels and local explanations, never backend-provided text."""
    lines = [text]
    for name, reason in getattr(snapshot.backend, "unavailable_clis", ()):
        if name in CLI_LABELS and (cli is None or name == cli):
            detail = _CLI_REASONS.get(reason, "unrecognized service response")
            lines.append(f"{CLI_LABELS[name]} unavailable · {detail}")
    return "\n".join(lines)


def build_target_picker(snapshot: Any, *, page: int = 0) -> dict[str, Any]:
    if snapshot.backend.kind == "mesh":
        choices = [(t.id, f"{t.label} [{t.port_type}] — {t.presence}") for t in snapshot.targets]
        prompt = "Choose an active office agent:"
    else:
        choices = [(t.id, CLI_LABELS.get(t.cli or "", t.label)) for t in snapshot.targets]
        prompt = with_unavailable_clis(snapshot, "Choose a CLI for this conversation:")
    return build_picker("target", prompt, choices, snapshot.selected_target_id, page=page)


def format_status(snapshot: Any, *, settings_view: bool = False) -> str:
    """Format `/status` or `/settings` cleanly from `ChatSnapshot`."""
    backend = snapshot.backend
    target = _selected_target(snapshot)
    tuning = getattr(snapshot, "tuning", None)
    flags = _control_flags(snapshot)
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
        ]
        if flags["show_model"] and tuning is not None:
            suffix = " (fixed)" if flags["model_fixed"] else ""
            lines.append(f"Model · {tuning.effective_model}{suffix}")
        if flags["show_effort"] and tuning is not None:
            lines.append(f"Effort · {tuning.effective_effort}")
        if flags["show_memory"] and tuning is not None:
            lines.append(f"Memory · {tuning.effective_memory}")
        lines.append(f"Activity · {act_pref}")
        policy = getattr(backend, "permissions_policy", None)
        if policy:
            lines.append(f"Permissions · {policy}")
        if settings_view:
            lines.append("Change command permissions at the service. Telegram cannot approve CLI prompts.")
        return with_unavailable_clis(snapshot, "\n".join(lines))

    active_label = getattr(target, "label", "(none selected)") if target is not None else "(none selected)"
    lines = [
        f"Office · {activity_state}",
        f"Active agent · {active_label}",
    ]
    if target is not None:
        lines.append(f"Port · {target.port_type} ({target.presence})")
    if flags["show_model"] and tuning is not None:
        suffix = " (fixed)" if flags["model_fixed"] else ""
        lines.append(f"Model · {tuning.effective_model}{suffix}")
    if flags["show_effort"] and tuning is not None:
        lines.append(f"Effort · {tuning.effective_effort}")
    if flags["show_memory"] and tuning is not None:
        lines.append(f"Memory · {tuning.effective_memory}")
    lines.append(f"Activity · {act_pref}")
    if settings_view:
        lines.append("Agent model, provider, and permissions are managed by the office.")
        return "\n".join(lines)
    targets = list(getattr(snapshot, "targets", ()) or ())
    if targets:
        lines.append("")
        for item in targets:
            mark = "● " if getattr(item, "id", None) == snapshot.selected_target_id else "  "
            lines.append(f"{mark}{item.label} [{item.port_type}] — {item.presence}")
    return "\n".join(lines)


def _fmt_counter(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def format_usage(usage: Any, *, target_labels: dict[str, str] | None = None) -> str:
    """Format `UsageSnapshot(last_run, session_totals, office_summary)`."""
    last_run = getattr(usage, "last_run", None)
    totals = getattr(usage, "session_totals", None) or {}
    office = getattr(usage, "office_summary", None)
    labels = target_labels or {}

    if last_run is None and not totals and not office:
        return "No runs in this session since startup."

    lines: list[str] = []
    if last_run is not None:
        counters = getattr(last_run, "counters", None) or {}
        run_label = getattr(last_run, "label", "")
        prefix = f"{run_label} · " if run_label else ""
        if counters:
            title = f"{prefix}Last run (partial)" if getattr(last_run, "incomplete", False) else f"{prefix}Last run"
            lines.append(title)
            lines.extend(f"{k}: {_fmt_counter(v)}" for k, v in counters.items())
        else:
            lines.append(f"{prefix}No usage reported for the last run.")
    elif totals:
        lines.append("No runs in this session since startup.")

    for target_id, counters in totals.items():
        if not counters:
            continue
        name = labels.get(target_id, target_id)
        if lines:
            lines.append("")
        lines.append(f"{name} · session token counts since startup")
        lines.extend(f"{k}: {_fmt_counter(v)}" for k, v in counters.items())

    if office is not None:
        if lines:
            lines.append("")
        total_usd = getattr(office, "total_usd", None)
        if isinstance(total_usd, (int, float)) and not isinstance(total_usd, bool):
            lines.append(f"Office usage · total: ${total_usd:.2f}")
        else:
            lines.append("Office usage")
        by_target = getattr(office, "by_target", None) or ()
        if not by_target:
            lines.append("(no usage recorded)")
        for row in by_target:
            parts: list[str] = []
            usd = getattr(row, "usd", None)
            if isinstance(usd, (int, float)) and not isinstance(usd, bool):
                parts.append(f"${usd:.4f}")
            runs = getattr(row, "runs", 0)
            if isinstance(runs, int) and runs:
                parts.append(f"{runs} run" + ("s" if runs != 1 else ""))
            if getattr(row, "incomplete", False):
                parts.append("partial")
            suffix = ": " + ", ".join(parts) if parts else ""
            lines.append(f"- {row.label}{suffix}")
            row_counters = getattr(row, "counters", None) or {}
            for k, v in row_counters.items():
                lines.append(f"  {k}: {_fmt_counter(v)}")

    return "\n".join(lines) if lines else "No runs in this session since startup."


def format_overview(entries: list[Any], selected_target_id: str | None = None) -> str:
    """Format office roster/overview from `OverviewEntry(target, doing)` items."""
    if not entries:
        return "No office agents are currently enrolled."
    lines = ["Office overview:"]
    for entry in entries:
        item = getattr(entry, "target", entry)
        mark = "● " if getattr(item, "id", None) == selected_target_id else "  "
        doing = getattr(entry, "doing", None)
        extras: list[str] = []
        if doing:
            extras.append(f"doing: {doing}")
        if getattr(item, "delivery_unverified", False):
            extras.append("⚠️ delivery unverified")
        suffix = " · " + " · ".join(extras) if extras else ""
        lines.append(f"{mark}{item.label} [{item.port_type}] — {item.presence}{suffix}")
    return "\n".join(lines)


def format_board(entries: list[Any], selected_target_id: str | None = None) -> str:
    """Format one or all colleague task boards from `BoardEntry` records."""
    if not entries:
        return "No task boards available."
    blocks: list[str] = []
    for entry in entries:
        target = entry.target
        mark = "● " if getattr(target, "id", None) == selected_target_id else ""
        header = f"{mark}{target.label} [{target.port_type}] — {target.presence}"
        lines = [header]
        doing = tuple(getattr(entry, "doing", ()) or ())
        todo = tuple(getattr(entry, "todo", ()) or ())
        hold = tuple(getattr(entry, "hold", ()) or ())
        done_count = int(getattr(entry, "done_count", 0) or 0)
        if not (doing or todo or hold or done_count):
            lines.append("  (empty board)")
        else:
            for title in doing:
                lines.append(f"  doing: {title}")
            if todo:
                lines.append(f"  todo ({len(todo)}):")
                for title in todo:
                    lines.append(f"    - {title}")
            if hold:
                lines.append(f"  hold ({len(hold)}):")
                for title in hold:
                    lines.append(f"    - {title}")
            lines.append(f"  done: {done_count}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


_ALERT_ICONS: dict[str, str] = {
    "blocked": "🚨",
    "stalled": "⏰",
    "credential": "🔑",
}


def format_alert(alert: Any) -> str:
    """Format a single `OfficeAlert` watchdog notification."""
    kind = getattr(alert, "kind", "alert") or "alert"
    icon = _ALERT_ICONS.get(kind, "🔔")
    target_label = getattr(alert, "target_label", None)
    header = f"{icon} Alert · {kind}" + (f" · {target_label}" if target_label else "")
    detail = getattr(alert, "detail", "") or ""
    ts = getattr(alert, "ts", "") or ""
    body = detail + (f" ({ts})" if ts else "") if detail else ts
    return f"{header}\n{body}" if body else header


def format_alerts(alerts: list[Any]) -> str:
    """Format recent office alerts returned by `GetAlerts`."""
    if not alerts:
        return "No recent office alerts."
    return "Recent office alerts:\n\n" + "\n\n".join(format_alert(a) for a in alerts)


def format_help(snapshot: Any) -> str:
    """Format concise capability-accurate help text."""
    backend = snapshot.backend
    kind = getattr(backend, "kind", "agent")
    flags = _control_flags(snapshot)
    if kind == "mesh":
        parts = [
            "Connected to h-mesh office. Send a message to talk to the active agent.",
        ]
        cmds: list[str] = []
        if flags["show_overview"]:
            cmds.append("/overview to see enrolled agents")
        if flags["show_board"]:
            cmds.append("/board [all] for task boards")
        if flags["show_addticket"]:
            cmds.append("/addticket to queue a ticket")
        if flags["show_lifecycle"]:
            cmds.append("/lifecycle to pause, resume or retire an agent")
        if flags["show_hire"]:
            cmds.append("/hire to hire a new agent")
        if flags["show_retire"]:
            cmds.append("/retire to retire an eligible agent")
        if flags["show_alerts"]:
            cmds.append("/alerts for watchdog alerts")
        if flags["show_broadcast"]:
            cmds.append("/broadcast to message the whole office")
        if flags["show_agents"] or getattr(snapshot, "targets", ()):
            cmds.append("/agents to switch active agent (or lead with @agent for one message)")
        if flags["show_new"]:
            cmds.append("/new to start a fresh thread")
        if flags["show_usage"]:
            cmds.append("/usage for office usage")
        cmds.extend([
            "/activity to toggle live tool progress",
            "/status and /settings for current settings",
            "Stop or /cancel during a run",
        ])
        parts.append("Use " + ", ".join(cmds) + ". Use /menu to restore the keyboard.")
        return "\n".join(parts)

    session_parts: list[str] = []
    if flags["show_sessions"]:
        session_parts.append("/sessions to switch conversations")
    if flags["show_rename"]:
        session_parts.append("/rename Name to label the current chat")
    if flags["show_delete"]:
        session_parts.append("/delete to remove the current chat")
    if flags["show_new"]:
        session_parts.append("/new for a fresh chat")
    tuning_parts: list[str] = []
    if flags["show_model"]:
        tuning_parts.append("/model")
    if flags["show_effort"]:
        tuning_parts.append("/effort")
    if flags["show_memory"]:
        tuning_parts.append("/memory")
    if not getattr(snapshot, "targets", ()):
        return with_unavailable_clis(snapshot, "No CLI available. Use /cli to check again.")
    lines = ["Connected to h-agent. Send a message to get started."]
    if tuning_parts:
        tuning_line = "Use " + ", ".join(tuning_parts) + " to adjust supported settings"
        if flags["show_usage"]:
            tuning_line += " and /usage for token counts"
        lines.append(tuning_line + ".")
    elif flags["show_usage"]:
        lines.append("Use /usage for token counts.")
    if session_parts:
        lines.append("Use " + ", ".join(session_parts) + ".")
    lines.append(
        "Use /activity to toggle live tool progress, /status and /settings for permissions, "
        "and Stop or /cancel during a run. Use /menu to restore the keyboard."
    )
    return "\n".join(lines)
