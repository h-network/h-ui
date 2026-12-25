"""Capability-driven 4-row Telegram keyboard, slash-command parser, inline pickers, and formatters.

Zero `h_ui.core` imports so `h_ui.surfaces.telegram_fixed` stays isolated under `python3 -I`.
"""
from __future__ import annotations

import re
import secrets
from typing import Any, Sequence

from .api import TELEGRAM_MAX_UTF16, fit_head, utf16_len

_SLASH_RE = re.compile(r"/(\w+)(?:@\w+)?(?:\s|$)", re.ASCII)
PAGE_SIZE = 7

CLI_LABELS: dict[str, str] = {
    "claude": "🤖 Claude",
    "codex": "⚙️ Codex",
    "agy": "💫 Agy",
    "grok": "🚀 Grok",
}

UNAVAILABLE_REASONS: dict[str, str] = {
    "not_installed": "not installed",
    "local_endpoint_incomplete": "local endpoint missing model",
    "local_endpoint_unsupported": "local inference unsupported",
    "local_endpoint_token": "local endpoint requires token-free provider",
}

BUTTON_LABELS: dict[str, str] = {
    "model": "🎛 Model",
    "effort": "⚡ Effort",
    "memory": "🧠 Memory",
    "usage": "📊 Usage",
    "activity": "🛠 Activity",
    "settings": "⚙️ Settings",
    "help": "❓ Help",
    "hide": "🙈 Hide menu",
}

COMMAND_DESCRIPTIONS: dict[str, str] = {
    "start": "Show the keyboard and help",
    "menu": "Show the persistent keyboard",
    "status": "Show the active CLI, session, and settings",
    "settings": "Show tuning, profiles, accounts, and host settings",
    "cli": "Switch CLI in this session",
    "model": "Show or choose a model",
    "effort": "Choose reasoning effort",
    "memory": "Choose how many prior turns to include",
    "recall": "Toggle prior context on or off",
    "usage": "Show last run and session usage",
    "history": "View recent saved exchanges",
    "activity": "Toggle live tool activity",
    "cancel": "Stop the active run",
    "help": "Show available commands",
}


def nonce() -> str:
    """Short URL-safe opaque token (12 ASCII chars)."""
    return secrets.token_urlsafe(9)


def parse_command(text: str) -> tuple[str | None, str]:
    """Accept slash commands with an optional bot name, leaving Unix paths as prompts."""
    match = _SLASH_RE.match(text)
    if match:
        return match.group(1).lower(), text[match.end() :].strip()
    return None, ""


def parse_input(text: str) -> tuple[str | None, str]:
    """Parse a slash command OR a sticky 4-row reply-keyboard button tap (current or stale)."""
    cmd, arg = parse_command(text)
    if cmd is not None:
        return cmd, arg

    stripped = text.strip()
    for cli_name, label in CLI_LABELS.items():
        if stripped in (label, label + " ●"):
            return f"cli:{cli_name}", ""

    for key, label in BUTTON_LABELS.items():
        if stripped == label or stripped.startswith(label + " · "):
            return key, ""

    return None, ""


def cli_label(name: str) -> str:
    return CLI_LABELS.get(name, name)


def reason_label(reason: str | None) -> str:
    if not reason:
        return "unavailable"
    return UNAVAILABLE_REASONS.get(reason, "unavailable")


def _active_provider(snapshot: Any) -> Any | None:
    selected = getattr(snapshot, "selected_provider", None)
    for prov in getattr(snapshot, "providers", ()):
        if getattr(prov, "name", None) == selected:
            return prov
    return None


def _short_value(value: str, limit: int = 18) -> str:
    cleaned = " ".join(value.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1] + "…"


def effort_label(effort: str | None) -> str:
    if effort is None:
        return "Default"
    if effort == "":
        return "CLI default"
    return effort


def memory_label(history_turns: int | None) -> str:
    if history_turns is None:
        return "Default"
    if history_turns == 0:
        return "Off"
    return f"{history_turns}t"


def memory_choices(history_limits: Any) -> list[tuple[str, int | None]]:
    """Build capability-bounded memory depth options `(label, history_turns)`."""
    default = getattr(history_limits, "turns_default", 3)
    maximum = getattr(history_limits, "turns_max", 64)
    if type(maximum) is not int or maximum < 0:
        maximum = 64
    default_desc = f"Service default ({default} turns)" if type(default) is int else "Service default"
    choices: list[tuple[str, int | None]] = [
        (default_desc, None),
        ("Off (0 — still saves)", 0),
    ]
    for turns in (1, 3, 5, 10, 20, 40, 64):
        if 1 <= turns <= maximum:
            choices.append((f"{turns} {'turn' if turns == 1 else 'turns'}", turns))
    if maximum > 0 and all(val != maximum for _, val in choices):
        choices.append((f"{maximum} turns (max)", maximum))
    return choices


def build_keyboard(snapshot: Any) -> dict[str, Any]:
    """Build the 4-row capability-driven persistent ReplyKeyboardMarkup."""
    actions = frozenset(getattr(snapshot, "effective_actions", ()))
    providers = tuple(getattr(snapshot, "providers", ()))
    selected = getattr(snapshot, "selected_provider", None)
    active = _active_provider(snapshot)
    tuning = getattr(snapshot, "tuning", None)

    rows: list[list[str]] = []

    # Row 1: CLI switcher (only installed & available providers; omit if <= 1 usable).
    usable = [p for p in providers if getattr(p, "installed", False) and getattr(p, "available", False)]
    if len(usable) > 1:
        row1 = [
            f"{cli_label(p.name)} ●" if p.name == selected else cli_label(p.name)
            for p in usable
        ]
        rows.append(row1)

    # Row 2: Model & Effort.
    row2: list[str] = []
    model_fixed = getattr(active, "model_fixed", None) if active is not None else None
    if model_fixed:
        row2.append(f"{BUTTON_LABELS['model']} · {_short_value(model_fixed)}")
    elif "model" in actions:
        mval = getattr(tuning, "model", None) if tuning is not None else None
        row2.append(f"{BUTTON_LABELS['model']} · {_short_value(mval) if mval else 'Default'}")
    if "effort" in actions:
        eval_ = getattr(tuning, "effort", None) if tuning is not None else None
        row2.append(f"{BUTTON_LABELS['effort']} · {effort_label(eval_)}")
    if row2:
        rows.append(row2)

    # Row 3: Memory & Usage.
    row3: list[str] = []
    if "memory" in actions:
        turns = getattr(tuning, "history_turns", None) if tuning is not None else None
        row3.append(f"{BUTTON_LABELS['memory']} · {memory_label(turns)}")
    if "usage" in actions:
        row3.append(BUTTON_LABELS["usage"])
    if row3:
        rows.append(row3)

    # Row 4: Activity, Settings, Help, Hide menu.
    row4: list[str] = []
    if "activity" in actions:
        act = "On" if getattr(snapshot, "activity_enabled", True) else "Off"
        row4.append(f"{BUTTON_LABELS['activity']} · {act}")
    row4.extend([BUTTON_LABELS["settings"], BUTTON_LABELS["help"], BUTTON_LABELS["hide"]])
    rows.append(row4)

    return {
        "keyboard": rows,
        "resize_keyboard": True,
        "is_persistent": True,
    }


def build_commands(snapshot: Any) -> list[dict[str, str]]:
    """Build the capability-filtered `setMyCommands` slash menu."""
    actions = frozenset(getattr(snapshot, "effective_actions", ()))
    active = _active_provider(snapshot)
    model_fixed = getattr(active, "model_fixed", None) if active is not None else None

    names: list[str] = ["start", "menu", "status", "settings", "cli"]
    if model_fixed or "model" in actions:
        names.append("model")
    if "effort" in actions:
        names.append("effort")
    if "memory" in actions:
        names.extend(["memory", "recall"])
    if "usage" in actions:
        names.append("usage")
    if "history" in actions:
        names.append("history")
    if "activity" in actions:
        names.append("activity")
    names.extend(["cancel", "help"])

    return [{"command": name, "description": COMMAND_DESCRIPTIONS[name]} for name in names]


def build_picker(
    title: str,
    items: Sequence[tuple[str, dict[str, Any]]],
    page: int = 0,
    *,
    page_size: int = PAGE_SIZE,
    menu_nonce: str | None = None,
    footer: str | None = None,
) -> tuple[str, dict[str, Any], dict[str, dict[str, Any]], str, int]:
    """Build a paginated inline keyboard with compact opaque `callback_data` (`<= 64` B)."""
    token = menu_nonce or nonce()
    per_page = max(1, int(page_size))
    total_pages = max(1, (len(items) + per_page - 1) // per_page)
    cur = max(0, min(int(page), total_pages - 1))
    start = cur * per_page
    window = items[start : start + per_page]

    actions: dict[str, dict[str, Any]] = {}
    keyboard: list[list[dict[str, str]]] = []
    idx = 0

    def _btn(label: str, action: dict[str, Any]) -> dict[str, str]:
        nonlocal idx
        cb = f"{token}:{idx}"
        idx += 1
        actions[cb] = action
        return {"text": label, "callback_data": cb}

    for label, action in window:
        keyboard.append([_btn(label, action)])

    nav_row: list[dict[str, str]] = []
    if cur > 0:
        nav_row.append(_btn("‹ Back", {"kind": "page", "page": cur - 1}))
    if cur + 1 < total_pages:
        nav_row.append(_btn("More ›", {"kind": "page", "page": cur + 1}))
    nav_row.append(_btn("Cancel", {"kind": "cancel"}))
    keyboard.append(nav_row)

    header = f"{title} ({cur + 1}/{total_pages})" if total_pages > 1 else title
    text = f"{header}\n\n{footer}" if footer else header
    return text, {"inline_keyboard": keyboard}, actions, token, total_pages


def _format_num(value: int | float) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def _unavailable_lines(snapshot: Any) -> list[str]:
    out: list[str] = []
    for prov in getattr(snapshot, "providers", ()):
        if not (getattr(prov, "installed", False) and getattr(prov, "available", False)):
            out.append(f"{prov.name} ({reason_label(getattr(prov, 'reason', None))})")
    return out


def format_status(snapshot: Any) -> str:
    """Concise `/status` output for the single served agent and session."""
    selected = getattr(snapshot, "selected_provider", None)
    active = _active_provider(snapshot)
    tuning = getattr(snapshot, "tuning", None)
    run_state = "Working" if getattr(snapshot, "active_turn_id", None) else "Idle"
    session_name = getattr(snapshot, "startup_session", "")

    model_fixed = getattr(active, "model_fixed", None) if active is not None else None
    if model_fixed:
        model_desc = f"{model_fixed} (fixed)"
    else:
        mval = getattr(tuning, "model", None) if tuning is not None else None
        model_desc = mval or "Service default"

    eff_val = getattr(tuning, "effort", None) if tuning is not None else None
    mem_val = getattr(tuning, "history_turns", None) if tuning is not None else None
    act_val = "On" if getattr(snapshot, "activity_enabled", True) else "Off"

    lines = [
        f"CLI: {selected or 'None selected'} ({run_state})",
        f"Session: {session_name}",
        f"Model: {model_desc}",
        f"Effort: {effort_label(eff_val)}",
        f"Memory: {memory_label(mem_val)}",
        f"Activity: {act_val}",
    ]
    unavail = _unavailable_lines(snapshot)
    if unavail:
        lines.append("Unavailable CLIs: " + ", ".join(unavail))
    return "\n".join(lines)


def format_settings(snapshot: Any) -> str:
    """Full read-only `/settings` view including host settings, profiles, and accounts."""
    lines = [format_status(snapshot)]
    tuning = getattr(snapshot, "tuning", None)
    limits = getattr(snapshot, "history_limits", None)
    settings = getattr(snapshot, "settings", None)
    active = _active_provider(snapshot)

    if limits is not None:
        turns_def = getattr(limits, "turns_default", 3)
        turns_max = getattr(limits, "turns_max", 64)
        budget_cur = getattr(tuning, "history_budget_bytes", None) if tuning is not None else None
        budget_def = getattr(limits, "budget_bytes_default", None)
        age_cur = getattr(tuning, "history_age", None) if tuning is not None else None
        age_def = getattr(limits, "age_seconds_default", None)
        budget_desc = f"{budget_cur} B" if budget_cur is not None else (f"default ({budget_def} B)" if budget_def is not None else "default")
        age_desc = age_cur if age_cur is not None else (f"default ({age_def}s)" if age_def is not None else "no cutoff")
        lines.append(f"History limits: default {turns_def} / max {turns_max} turns · budget {budget_desc} · age {age_desc}")

    if settings is not None:
        lines.append("")
        lines.append("Host settings (read-only):")
        lines.append(f"• Startup profile: {getattr(settings, 'startup_profile', 'default')}")
        lines.append(f"• Skip permissions: {'Yes' if getattr(settings, 'skip_permissions', False) else 'No'}")
        lines.append(f"• Local endpoint: {'Yes' if getattr(settings, 'local_endpoint', False) else 'No'}")
        lines.append(f"• MCP injection: {'On' if getattr(settings, 'mcp_injection', False) else 'Off'}")
        lines.append(f"• Capture: {'On' if getattr(settings, 'capture', False) else 'Off'}")
        lines.append(f"• Idle compaction: {'On' if getattr(settings, 'idle_compaction', False) else 'Off'}")
        tools = getattr(settings, "claude_tools", None)
        if tools:
            lines.append("• Claude tools: " + ", ".join(str(t) for t in tools))
        groups = getattr(settings, "management_groups", ())
        lines.append("• Management groups: " + (", ".join(str(g) for g in groups) if groups else "none"))

    if active is not None:
        profiles = tuple(getattr(active, "profiles", ()))
        if profiles:
            p_desc = ", ".join(
                f"{getattr(p, 'name', str(p))}{' (local)' if getattr(p, 'local', False) else ''}"
                for p in profiles
            )
            lines.append(f"Profiles (read-only): {p_desc}")
        accounts = tuple(getattr(active, "accounts", ()))
        if accounts:
            a_desc = ", ".join(
                f"{getattr(a, 'name', str(a))} [{getattr(a, 'state', 'unknown')}]"
                for a in accounts
            )
            lines.append(f"Accounts (read-only): {a_desc}")

    lines.append("")
    lines.append("Manage sessions and host settings on the CLI.")
    return "\n".join(lines)


def format_usage(usage_snapshot: Any) -> str:
    """Format last-run counters and per-provider session totals since client startup."""
    last_run = getattr(usage_snapshot, "last_run", None)
    totals = getattr(usage_snapshot, "session_totals_by_provider", None) or {}
    if last_run is None and not totals:
        return "No usage recorded yet."

    sections: list[str] = []
    if last_run is not None:
        incomplete = bool(getattr(last_run, "usage_is_incomplete", False))
        prov = getattr(last_run, "provider", "run")
        model = getattr(last_run, "model", None)
        duration_ms = getattr(last_run, "duration_ms", None)
        meta_parts = [str(prov)]
        if model:
            meta_parts.append(str(model))
        if type(duration_ms) is int and duration_ms >= 0:
            meta_parts.append(f"{duration_ms} ms")
        meta = " · ".join(meta_parts)
        header = f"Last run (partial · {meta}):" if incomplete else f"Last run ({meta}):"
        counters = getattr(last_run, "counters", None) or {}
        rows = [f"• {k}: {_format_num(v)}" for k, v in sorted(counters.items())]
        turns_inc = getattr(last_run, "history_turns_included", None)
        truncated = getattr(last_run, "history_truncated", None)
        if type(turns_inc) is int:
            trunc_note = " (truncated)" if truncated else ""
            rows.append(f"• history turns included: {turns_inc}{trunc_note}")
        if rows:
            sections.append(header + "\n" + "\n".join(rows))
        else:
            sections.append(header + "\n• No numeric counters reported.")

    if totals:
        lines = ["Session totals (since startup):"]
        for prov_name in sorted(totals):
            prov_counters = totals[prov_name] or {}
            if not prov_counters:
                continue
            summary = ", ".join(f"{k}={_format_num(v)}" for k, v in sorted(prov_counters.items()))
            lines.append(f"• {prov_name}: {summary}")
        if len(lines) > 1:
            sections.append("\n".join(lines))

    return "\n\n".join(sections) if sections else "No usage recorded yet."


def _clamp_excerpt(text: str, max_units: int) -> str:
    cleaned = " ".join(text.split())
    if not cleaned:
        return "(empty)"
    if utf16_len(cleaned) <= max_units:
        return cleaned
    return fit_head(cleaned, max(1, max_units - 1)).rstrip() + "…"


def format_history(session_name: str, page: Any, *, page_num: int = 1) -> str:
    """Format a read-only `HistoryPage` strictly within `TELEGRAM_MAX_UTF16` units."""
    exchanges = tuple(getattr(page, "exchanges", ()))
    if not exchanges:
        return "No saved exchanges yet in this session."

    header = f"📜 History · {session_name} (page {page_num})"
    # Reserve safe per-exchange budget so even 4 MiB exchanges stay well under 4,000 UTF-16 units.
    per_entry = max(120, (TELEGRAM_MAX_UTF16 - utf16_len(header) - 80) // max(1, len(exchanges)))
    prompt_budget = max(48, per_entry // 3)
    reply_budget = max(64, per_entry - prompt_budget - 36)

    blocks = [header]
    for item in exchanges:
        ts = str(getattr(item, "completed_at", "") or "").replace("T", " ").removesuffix("Z")[:16]
        prompt = _clamp_excerpt(str(getattr(item, "prompt", "") or ""), prompt_budget)
        response = _clamp_excerpt(str(getattr(item, "response", "") or ""), reply_budget)
        stamp = f"[{ts} UTC]\n" if ts else ""
        blocks.append(f"{stamp}You: {prompt}\nAssistant: {response}")

    text = "\n\n".join(blocks)
    if utf16_len(text) > TELEGRAM_MAX_UTF16:
        text = fit_head(text, TELEGRAM_MAX_UTF16 - 1).rstrip() + "…"
    return text


def format_help(snapshot: Any, *, voice_enabled: bool = False) -> str:
    """Concise capability-accurate `/start` and `/help` text."""
    actions = frozenset(getattr(snapshot, "effective_actions", ()))
    session_name = getattr(snapshot, "startup_session", "")
    selected = getattr(snapshot, "selected_provider", None) or getattr(snapshot, "default_provider", "")
    active = _active_provider(snapshot)
    model_fixed = getattr(active, "model_fixed", None) if active is not None else None

    att_limits = getattr(snapshot, "attachment_limits", None)
    if att_limits is not None:
        max_files = getattr(att_limits, "max_per_run", 4)
        max_bytes = getattr(att_limits, "max_bytes", 10 * 1024 * 1024)
        max_mib = f"{max_bytes / (1024 * 1024):.1f}".removesuffix(".0")
        intro = f"Send a message, photo, or document (up to {max_files} files, {max_mib} MiB each) to continue this session."
    else:
        intro = "Send any message to continue this session."

    lines = [
        f"Connected to h-agent · {selected} (session: {session_name}).",
        intro,
        "",
        "Commands:",
        "/cli — switch CLI in this session",
    ]
    if model_fixed or "model" in actions:
        lines.append("/model — show or choose a model")
    if "effort" in actions:
        lines.append("/effort — choose reasoning effort")
    if "memory" in actions:
        lines.append("/memory · /recall — control prior-turn recall")
    if "usage" in actions:
        lines.append("/usage — show last run and session usage")
    if "history" in actions:
        lines.append("/history — view recent saved exchanges")
    if "activity" in actions:
        lines.append("/activity [on|off] — toggle live tool activity")
    if voice_enabled:
        lines.append("/voice [on|full|off] — voice replies (excerpt, whole answer, or off)")
    lines.extend([
        "/status · /settings — view current state and host settings",
        "/cancel — stop the active run",
        "/menu — show the persistent keyboard",
        "",
        "Manage sessions on the CLI.",
    ])
    return "\n".join(lines)
