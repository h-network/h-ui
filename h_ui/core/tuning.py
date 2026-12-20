"""Per-owner selection, display and validation of standalone turn options."""

import re

from .models import SelectedTuning, UiError


def tuning_actions(caps):
    actions = set()
    model = caps.tuning.model
    if model.mode == "unrestricted" or (model.mode == "allowed" and model.choices):
        actions.add("model")
    if caps.tuning.efforts:
        actions.add("effort")
    bounds = caps.limits.history_turns
    if (caps.supports_history and bounds and type(bounds.max) is int
            and type(bounds.default) is int and 0 <= bounds.default <= bounds.max):
        actions.add("memory")
    return actions


def validate_option(caps, key, value):
    """Validate an explicit value. Inherited fields must be omitted on the wire."""
    if key == "model":
        model = caps.tuning.model
        if (isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}", value)
                and (model.mode == "unrestricted" or (model.mode == "allowed" and value in model.choices))):
            return
    elif key == "effort":
        if isinstance(value, str) and value in caps.tuning.efforts:
            return
    elif key == "history_turns":
        if ("memory" in tuning_actions(caps) and type(value) is int
                and 0 <= value <= caps.limits.history_turns.max):
            return
    raise UiError("Unsupported turn option.")


def select_target(index, target):
    if index.data["target"] != target.id:
        options = index.data.get("tuning", {})
        index.data["tuning"] = {k: v for k, v in options.items() if k == "history_turns"}
        index.data["target"] = target.id
        index.save()


def set_option(index, target, key, value):
    options = index.data.setdefault("tuning", {})
    if value is None and key in ("model", "history_turns"):
        options.pop(key, None)
    else:
        validate_option(target.caps, key, value)
        options[key] = value
    # Bind even an implicitly selected CLI to avoid migrating settings if the roster changes.
    index.data["target"] = target.id
    index.save()


def turn_options(index, target):
    options = {}
    saved = index.data.get("tuning", {})
    for key, action in (("model", "model"), ("effort", "effort"), ("history_turns", "memory")):
        if action in target.effective_actions and key in saved:
            try:
                validate_option(target.caps, key, saved[key])
            except UiError:
                # The service may have narrowed its grants since the last run.
                continue
            options[key] = saved[key]
    return options


def selected_tuning(index, target):
    options = turn_options(index, target)
    caps = target.caps
    history = caps.limits.history_turns if caps.supports_history else None
    turns = options.get("history_turns", history.default if history else None)
    memory = {None: "Default", 0: "Off", 1: "1 turn"}.get(turns, f"{turns} turns")
    return SelectedTuning(
        **options,
        effective_model=caps.tuning.model.fixed or options.get("model") or target.model or "Default",
        effective_effort=options.get("effort", target.effort) or "Default",
        effective_memory=memory,
    )
