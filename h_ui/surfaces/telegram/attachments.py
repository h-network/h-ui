"""Inbound/outbound attachment helpers for the `h-agent` Telegram surface."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from h_ui.core import (
    ATTACHMENT_MAX_BYTES,
    ATTACHMENT_MAX_PER_RUN,
    ControllerError,
    normalize_attachment_mime,
    sanitize_attachment_filename,
)

UNSUPPORTED_MEDIA_TEXT = "Send a text message."
ATTACHMENTS_DISABLED_TEXT = "Attachments are not supported by the backend."
EMPTY_FILE_TEXT = "Empty file cannot be attached."

_ATTACHMENT_ERROR_MESSAGES: dict[str, str] = {
    "invalid_reply_file": (
        "⚠️ attachment_error: invalid_reply_file — "
        "a reply file could not be returned (invalid filename, empty, or exceeds the 10 MiB limit)."
    ),
    "too_many_files": (
        "⚠️ attachment_error: too_many_files — "
        "the agent produced more than 4 reply files; only the first 4 were returned."
    ),
    "outbox_unavailable": (
        "⚠️ attachment_error: outbox_unavailable — "
        "the reply file outbox was unavailable."
    ),
}


@dataclass(frozen=True)
class InboundFile:
    kind: str  # "photo" | "document"
    file_id: str
    filename: str
    mime_type: str
    file_size: int | None


def format_byte_size(num_bytes: int) -> str:
    """Format byte counts concisely (matching `10 MiB`, `14.2 MiB`, `68 KiB`)."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        val = f"{num_bytes / 1024:.1f}".removesuffix(".0")
        return f"{val} KiB"
    val = f"{num_bytes / (1024 * 1024):.1f}".removesuffix(".0")
    return f"{val} MiB"


def format_too_large(filename: str, size_bytes: int | None, limit_bytes: int = ATTACHMENT_MAX_BYTES) -> str:
    """Concise rejection bubble when an inbound file exceeds the attachment byte limit."""
    limit_str = format_byte_size(limit_bytes)
    if type(size_bytes) is int and size_bytes > 0:
        return (
            f"File too large: {filename} ({format_byte_size(size_bytes)}) "
            f"exceeds the {limit_str} attachment limit. Send files up to {limit_str}."
        )
    return (
        f"File too large: {filename} exceeds the {limit_str} attachment limit. "
        f"Send files up to {limit_str}."
    )


def format_too_many(count: int, max_per_run: int = ATTACHMENT_MAX_PER_RUN) -> str:
    """Concise rejection bubble when an album exceeds the per-run file limit."""
    return f"Too many files: sent {count} files, maximum is {max_per_run} per message."


def format_attachment_error(code: str) -> str:
    """Plain-text warning notice for `run.completed` outbound `attachment_error` codes."""
    known = _ATTACHMENT_ERROR_MESSAGES.get(code)
    if known is not None:
        return known
    return f"⚠️ attachment_error: {code}"


def synthesize_photo_filename(msg_date: Any, *, existing: set[str] | None = None) -> str:
    """Synthesize `photo-YYYYMMDD-HHMMSS.jpg`, disambiguating duplicates inside an album."""
    if type(msg_date) is int and 0 < msg_date < 4_000_000_000:
        dt = datetime.fromtimestamp(msg_date, tz=timezone.utc)
    else:
        dt = datetime.now(timezone.utc)
    stem = f"photo-{dt.strftime('%Y%m%d-%H%M%S')}"
    candidate = f"{stem}.jpg"
    if existing is not None:
        suffix = 2
        while candidate in existing:
            candidate = f"{stem}-{suffix}.jpg"
            suffix += 1
        existing.add(candidate)
    return candidate


def extract_inbound_file(
    payload: dict[str, Any],
    *,
    existing_names: set[str] | None = None,
) -> InboundFile | None:
    """Extract a supported Telegram `document` or `photo` attachment; return `None` otherwise."""
    document = payload.get("document")
    if isinstance(document, dict):
        file_id = document.get("file_id")
        if not isinstance(file_id, str) or not file_id.strip():
            return None
        raw_name = document.get("file_name")
        filename = sanitize_attachment_filename(raw_name if isinstance(raw_name, str) else None)
        if existing_names is not None:
            existing_names.add(filename)
        raw_mime = document.get("mime_type")
        try:
            mime = normalize_attachment_mime(raw_mime if isinstance(raw_mime, str) else None)
        except ControllerError:
            mime = "application/octet-stream"
        raw_size = document.get("file_size")
        file_size = raw_size if type(raw_size) is int and raw_size >= 0 else None
        return InboundFile("document", file_id.strip(), filename, mime, file_size)

    photo = payload.get("photo")
    if isinstance(photo, list) and photo:
        candidates: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
        for idx, item in enumerate(photo):
            if not isinstance(item, dict):
                continue
            fid = item.get("file_id")
            if not isinstance(fid, str) or not fid.strip():
                continue
            fsize = item.get("file_size")
            size_rank = fsize if type(fsize) is int and fsize >= 0 else -1
            w = item.get("width")
            h = item.get("height")
            area = (w if type(w) is int and w > 0 else 0) * (h if type(h) is int and h > 0 else 0)
            candidates.append(((size_rank, area, idx), item))
        if not candidates:
            return None
        _rank, best = max(candidates, key=lambda pair: pair[0])
        filename = synthesize_photo_filename(payload.get("date"), existing=existing_names)
        raw_size = best.get("file_size")
        file_size = raw_size if type(raw_size) is int and raw_size >= 0 else None
        return InboundFile("photo", best["file_id"].strip(), filename, "image/jpeg", file_size)

    return None
