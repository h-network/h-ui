"""Single-decision Telegram update routing and fail-closed private-chat access check.

Invariants (CONTRACT.md §7):
- One decision point (`route_update`) selects the update type from
  `ALLOWED_UPDATE_TYPES` and refuses malformed updates carrying >1 routable type.
- Chat and sender identity are derived strictly from the selected payload.
- Fail-closed allowlist: empty allowlist denies everything; unauthorized chats
  are ignored silently (no reply, no callback ack, no worker spawned).
- Group chats stay denied in the PoC: even if negative IDs were parsed in config,
  only positive private chats (`chat.type == "private"`, `sender.id == chat.id`,
  and `sender.is_bot` false) are admitted.
- `edited_message` is routed explicitly so the surface can decline it without
  re-running prompts or commands.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .api import ALLOWED_UPDATE_TYPES


@dataclass(frozen=True)
class AuthorizedUpdate:
    """Validated, single-type Telegram update authorized for private-chat handling."""

    update_id: int
    kind: str  # "message" | "edited_message" | "callback_query"
    chat_id: int
    sender_id: int
    payload: dict[str, Any]


def route_update(update: Any) -> tuple[int, str, dict[str, Any]] | None:
    """Select the single routable payload from `update`.

    Returns `(update_id, kind, payload)` or `None` if the update is malformed,
    carries no routable type, or carries more than one routable type.
    """
    if not isinstance(update, dict):
        return None
    uid = update.get("update_id")
    if type(uid) is not int:
        return None
    matches: list[tuple[str, dict[str, Any]]] = []
    for kind in ALLOWED_UPDATE_TYPES:
        value = update.get(kind)
        if value is not None:
            if not isinstance(value, dict):
                return None
            matches.append((kind, value))
    if len(matches) != 1:
        return None
    kind, payload = matches[0]
    return uid, kind, payload


def _extract_chat_and_sender(kind: str, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if kind == "callback_query":
        msg = payload.get("message")
        chat = msg.get("chat") if isinstance(msg, dict) else None
        sender = payload.get("from")
    else:
        chat = payload.get("chat")
        sender = payload.get("from")
    return (
        chat if isinstance(chat, dict) else None,
        sender if isinstance(sender, dict) else None,
    )


class AccessGate:
    """Fail-closed PoC access gate (private chats only; group chats stay denied)."""

    def __init__(self, allowed_chat_ids: frozenset[int] | set[int] | tuple[int, ...]) -> None:
        # Keep only positive integer IDs for private chats; negative group IDs
        # are parsed by config but stay denied in the PoC.
        self._allowed_private_ids: frozenset[int] = frozenset(
            cid for cid in allowed_chat_ids if type(cid) is int and cid > 0
        )

    @property
    def allowed_private_ids(self) -> frozenset[int]:
        return self._allowed_private_ids

    def authorize(self, update: dict[str, Any]) -> AuthorizedUpdate | None:
        """Route and authorize one raw Telegram update; returns `None` on denial.

        Raw `update` is unbound immediately after single-decision routing so
        access checks always operate strictly on the selected payload.
        """
        routed = route_update(update)
        del update
        if routed is None or not self._allowed_private_ids:
            return None
        uid, kind, payload = routed
        chat, sender = _extract_chat_and_sender(kind, payload)
        if chat is None or sender is None:
            return None
        chat_id = chat.get("id")
        sender_id = sender.get("id")
        if (
            chat.get("type") != "private"
            or type(chat_id) is not int
            or chat_id <= 0
            or chat_id not in self._allowed_private_ids
            or type(sender_id) is not int
            or sender_id != chat_id
            or bool(sender.get("is_bot"))
        ):
            return None
        return AuthorizedUpdate(
            update_id=uid,
            kind=kind,
            chat_id=chat_id,
            sender_id=sender_id,
            payload=payload,
        )
