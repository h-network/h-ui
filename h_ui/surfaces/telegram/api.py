"""Zero-dependency stdlib Telegram Bot API transport and UTF-16 message splitting.

Invariants:
- Bot token appears only in the HTTPS request path and is scrubbed from all errors.
- No redirects are followed; HTTPS always verifies certificates and hostnames.
- Plaintext HTTP is rejected except for loopback hosts (local integration tests).
- Long-polling (`getUpdates`) captures the live socket before `getresponse()` so
  `abort_poll()` can interrupt held polls non-blockingly via `SHUT_RDWR`.
- Split 429 retry policy: live preview edits, reactions, and typing indicators
  use `retry=False` (never sleep/replay stale drafts); final sends/edits retry
  at most once on explicit `429 retry_after <= 60` (interruptible by `stop`).
- Ambiguous network errors/timeouts are never retried (prevents duplicate replies).
"""
from __future__ import annotations

import http.client
import json
import re
import secrets
import socket
import ssl
import sys
import threading
from typing import Any, Callable, Iterator
from urllib.parse import urlsplit

ALLOWED_UPDATE_TYPES = ("message", "edited_message", "callback_query")
TELEGRAM_MAX_UTF16 = 4000
_BOT_PATH_TOKEN_RE = re.compile(r"/(?:file/)?bot[^/\s?#]+(?=/|$)")
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_RETRYABLE_429_METHODS = frozenset({"sendMessage", "editMessageText"})
_SAFE_FILE_PATH_RE = re.compile(r"^[A-Za-z0-9_./-]{1,512}$")
_SAFE_MIME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,63}/[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,63}$")


def scrub_bot_token(text: str, token: str | None = None) -> str:
    """Remove any `/bot<token>` path segment and raw token occurrences from `text`."""
    cleaned = _BOT_PATH_TOKEN_RE.sub("/bot<redacted>", str(text))
    if token:
        cleaned = cleaned.replace(token, "<redacted>")
    return cleaned


def _clean_str(text: str) -> str:
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return "".join("\ufffd" if 0xD800 <= ord(ch) <= 0xDFFF else ch for ch in text)


def sanitize_utf8(value: Any) -> Any:
    """Iteratively replace lone UTF-16 surrogates with U+FFFD for safe JSON encoding."""
    if isinstance(value, str):
        return _clean_str(value)
    if not isinstance(value, (list, dict)):
        return value
    root: Any = [] if isinstance(value, list) else {}
    stack: list[tuple[Any, Any]] = [(value, root)]
    while stack:
        src, dst = stack.pop()
        if isinstance(src, list):
            for item in src:
                if isinstance(item, str):
                    dst.append(_clean_str(item))
                elif isinstance(item, list):
                    child_l: list[Any] = []
                    dst.append(child_l)
                    stack.append((item, child_l))
                elif isinstance(item, dict):
                    child_d: dict[Any, Any] = {}
                    dst.append(child_d)
                    stack.append((item, child_d))
                else:
                    dst.append(item)
        else:
            for key, item in src.items():
                sk = _clean_str(key) if isinstance(key, str) else key
                if isinstance(item, str):
                    dst[sk] = _clean_str(item)
                elif isinstance(item, list):
                    child_l2: list[Any] = []
                    dst[sk] = child_l2
                    stack.append((item, child_l2))
                elif isinstance(item, dict):
                    child_d2: dict[Any, Any] = {}
                    dst[sk] = child_d2
                    stack.append((item, child_d2))
                else:
                    dst[sk] = item
    return root


def utf16_len(text: str) -> int:
    """Count UTF-16 code units as Telegram measures message length."""
    if text.isascii():
        return len(text)
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def fit_head(text: str, limit: int) -> str:
    """Keep the longest prefix within `limit` UTF-16 code units without splitting astral chars."""
    if limit <= 0 or not text:
        return ""
    if text.isascii():
        return text[:limit]
    window = text[:limit]
    if utf16_len(window) <= limit:
        return window
    units = end = 0
    while end < len(window):
        units += 2 if ord(window[end]) > 0xFFFF else 1
        if units > limit:
            break
        end += 1
    return window[:end]


def fit_tail(text: str, limit: int) -> str:
    """Keep the longest suffix within `limit` UTF-16 code units without splitting astral chars."""
    if limit <= 0 or not text:
        return ""
    if text.isascii():
        return text[-limit:]
    window = text[-limit:]
    if utf16_len(window) <= limit:
        return window
    units = 0
    start = len(window)
    while start > 0:
        units += 2 if ord(window[start - 1]) > 0xFFFF else 1
        if units > limit:
            break
        start -= 1
    return window[start:]


def chunks(text: str, limit: int = TELEGRAM_MAX_UTF16) -> Iterator[str]:
    """Split `text` losslessly into chunks each within `limit` UTF-16 code units.

    Prefers paragraph (`\\n\\n`), line (`\\n`), then space/tab boundaries in the
    second half of each window. Concatenating yielded chunks reproduces `text`.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 2:
        raise ValueError("Chunk limit must be an integer of at least 2 UTF-16 code units.")
    start = 0
    half = limit // 2
    while start < len(text):
        end = start
        units = para = line = space = 0
        while end < len(text):
            char = text[end]
            units += 2 if ord(char) > 0xFFFF else 1
            if units > limit:
                break
            end += 1
            if units >= half:
                if char == "\n":
                    if end - start >= 2 and text[end - 2] == "\n":
                        para = end
                    line = end
                elif char in (" ", "\t"):
                    space = end
        if end < len(text):
            for split in (para, line, space):
                if split and text[split:].strip():
                    end = split
                    break
        yield text[start:end]
        start = end


class TelegramError(Exception):
    """Redacted Bot API failure (never carries bot token or raw URL)."""

    def __init__(self, code: int | None = None, retry_after: int | None = None) -> None:
        super().__init__("Telegram request failed")
        self.code = code
        self.retry_after = retry_after


DEFAULT_API_BASE = "https://api.telegram.org"


class TelegramApi:
    """Stdlib HTTP/HTTPS client for the Telegram Bot API."""

    def __init__(
        self,
        bot_token: str,
        stop: threading.Event,
        *,
        api_base: str | None = DEFAULT_API_BASE,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        if not isinstance(bot_token, str) or not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", bot_token):
            raise ValueError("Invalid Telegram bot token.")
        resolved_base = DEFAULT_API_BASE if api_base is None else api_base
        if not isinstance(resolved_base, str):
            raise ValueError("Invalid Telegram API base URL.")
        parts = urlsplit(resolved_base.rstrip("/"))
        host = parts.hostname or ""
        if (
            parts.scheme not in ("http", "https")
            or not host
            or parts.username is not None
            or parts.password is not None
            or parts.query
            or parts.fragment
        ):
            raise ValueError("Invalid Telegram API base URL.")
        if parts.scheme == "http" and host.lower() not in _LOOPBACK_HOSTS:
            raise ValueError("Plaintext Telegram API URL is allowed only on loopback.")
        self._token = bot_token
        self._stop = stop
        self._scheme = parts.scheme
        self._host = host
        self._port = parts.port or (443 if parts.scheme == "https" else 80)
        self._base_path = parts.path.rstrip("/")
        self._ssl_context = ssl_context if ssl_context is not None else ssl.create_default_context()
        self._poll_lock = threading.RLock()
        self._poll_aborted = threading.Event()
        self._active_poll_conn: http.client.HTTPConnection | None = None
        self._active_poll_sock: socket.socket | None = None

    @property
    def bot_id(self) -> str:
        return self._token.partition(":")[0]

    @property
    def api_base(self) -> str:
        default_port = 443 if self._scheme == "https" else 80
        host = f"[{self._host}]" if ":" in self._host else self._host
        netloc = host if self._port == default_port else f"{host}:{self._port}"
        return f"{self._scheme}://{netloc}{self._base_path}"

    def _open_conn(self, timeout: float) -> http.client.HTTPConnection:
        if self._scheme == "https":
            return http.client.HTTPSConnection(
                self._host,
                self._port,
                timeout=timeout,
                context=self._ssl_context,
            )
        return http.client.HTTPConnection(self._host, self._port, timeout=timeout)

    def abort_poll(self) -> None:
        """Interrupt any held `getUpdates` long-poll socket non-blockingly."""
        self._poll_aborted.set()
        with self._poll_lock:
            conn = self._active_poll_conn
            sock = self._active_poll_sock
        sockets: list[Any] = []
        if sock is not None:
            sockets.append(sock)
        conn_sock = getattr(conn, "sock", None) if conn is not None else None
        if conn_sock is not None and conn_sock is not sock:
            sockets.append(conn_sock)
        for item in sockets:
            try:
                item.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                item.close()
            except OSError:
                pass

    def _request(
        self,
        method: str,
        body: dict[str, Any],
        *,
        timeout: float | None = None,
        interruptible: bool = False,
        voice: bytes | None = None,
        document: tuple[str, bytes, str] | None = None,
    ) -> Any:
        code: int | None = None
        retry_after: int | None = None
        if interruptible and (self._stop.is_set() or self._poll_aborted.is_set()):
            return []
        req_timeout = (
            (35.0 if method == "getUpdates" else (30.0 if document is not None else 10.0))
            if timeout is None
            else float(timeout)
        )
        conn = self._open_conn(req_timeout)
        if interruptible:
            with self._poll_lock:
                if self._stop.is_set() or self._poll_aborted.is_set():
                    conn.close()
                    return []
                self._active_poll_conn = conn
        try:
            if voice is None and document is None:
                payload = json.dumps(sanitize_utf8(body), ensure_ascii=False).encode("utf-8")
                content_type = "application/json"
            elif voice is not None:
                boundary = secrets.token_hex(16)
                content_type = f"multipart/form-data; boundary={boundary}"
                payload = (
                    f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n'
                    f'{int(body["chat_id"])}\r\n--{boundary}\r\n'
                    'Content-Disposition: form-data; name="voice"; filename="reply.ogg"\r\n'
                    'Content-Type: audio/ogg\r\n\r\n'
                ).encode("ascii") + voice + f"\r\n--{boundary}--\r\n".encode("ascii")
            else:
                filename, doc_bytes, mime_type = document
                safe_name = filename.replace("\\", "_").replace('"', "_").replace("\r", "").replace("\n", "")
                if not safe_name or "/" in safe_name:
                    safe_name = "attachment.bin"
                safe_mime = mime_type if _SAFE_MIME_RE.fullmatch(mime_type) else "application/octet-stream"
                boundary = secrets.token_hex(16)
                content_type = f"multipart/form-data; boundary={boundary}"
                parts: list[bytes] = [
                    (
                        f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n'
                        f'{int(body["chat_id"])}\r\n'
                    ).encode("ascii")
                ]
                caption = body.get("caption")
                if isinstance(caption, str) and caption:
                    parts.append(
                        f'--{boundary}\r\nContent-Disposition: form-data; name="caption"\r\n\r\n'.encode("ascii")
                        + sanitize_utf8(caption).encode("utf-8")
                        + b"\r\n"
                    )
                parts.append(
                    f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="'.encode("ascii")
                    + safe_name.encode("utf-8")
                    + f'"\r\nContent-Type: {safe_mime}\r\n\r\n'.encode("ascii")
                    + doc_bytes
                    + f"\r\n--{boundary}--\r\n".encode("ascii")
                )
                payload = b"".join(parts)
            headers = {"Content-Type": content_type, "Accept": "application/json"}
            conn.connect()
            if interruptible:
                with self._poll_lock:
                    self._active_poll_sock = conn.sock
                    if self._stop.is_set() or self._poll_aborted.is_set():
                        return []
            conn.request("POST", f"{self._base_path}/bot{self._token}/{method}", payload, headers)
            response = conn.getresponse()
            if interruptible:
                resp_sock = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
                if resp_sock is not None:
                    with self._poll_lock:
                        self._active_poll_sock = resp_sock
                        if self._stop.is_set() or self._poll_aborted.is_set():
                            return []
            code = response.status
            data = json.loads(response.read())
        except (http.client.HTTPException, OSError, ValueError, TypeError, RecursionError):
            if interruptible and (self._stop.is_set() or self._poll_aborted.is_set()):
                return []
            data = None
        finally:
            if interruptible:
                with self._poll_lock:
                    if self._active_poll_conn is conn:
                        self._active_poll_conn = None
                        self._active_poll_sock = None
            try:
                conn.close()
            except Exception:
                pass

        if isinstance(data, dict):
            if code == 200 and data.get("ok") is True:
                result = data.get("result")
                if isinstance(result, (dict, list)):
                    return result
                if result is True:
                    return {}
            err_code = data.get("error_code")
            if type(err_code) is int and 400 <= err_code <= 599:
                code = err_code
            description = data.get("description")
            if (
                method in ("editMessageText", "editMessageReplyMarkup")
                and code == 400
                and isinstance(description, str)
                and "message is not modified" in description.lower()
            ):
                return {}
            params = data.get("parameters")
            if code == 429 and isinstance(params, dict):
                delay = params.get("retry_after")
                if type(delay) is int and delay > 0:
                    retry_after = delay

        # Raise outside the network except handler so neither URL nor response
        # description can leak via exception chaining.
        raise TelegramError(code, retry_after)

    def request(
        self,
        method: str,
        body: dict[str, Any],
        *,
        retry: bool = True,
        timeout: float | None = None,
        interruptible: bool = False,
    ) -> Any:
        """Send one Bot API call.

        Only explicit `429 retry_after <= 60` on final `sendMessage`/`editMessageText`
        is retried once. Ambiguous network errors are never retried.
        """
        try:
            return self._request(method, body, timeout=timeout, interruptible=interruptible)
        except TelegramError as error:
            if (
                not retry
                or method not in _RETRYABLE_429_METHODS
                or not error.retry_after
                or error.retry_after > 60
                or self._stop.wait(error.retry_after)
            ):
                raise
        return self._request(method, body, timeout=timeout, interruptible=interruptible)

    def __call__(self, method: str, body: dict[str, Any]) -> Any:
        return self.request(method, body, retry=True)

    # Convenience wrappers
    def get_updates(
        self,
        *,
        offset: int = 0,
        timeout: int = 25,
        allowed_updates: tuple[str, ...] = ALLOWED_UPDATE_TYPES,
    ) -> list[dict[str, Any]]:
        result = self.request(
            "getUpdates",
            {
                "offset": int(offset),
                "timeout": max(0, int(timeout)),
                "allowed_updates": list(allowed_updates),
            },
            retry=False,
            timeout=max(10.0, float(timeout) + 10.0),
            interruptible=True,
        )
        if self._stop.is_set() or self._poll_aborted.is_set():
            return []
        if not isinstance(result, list) or not all(
            isinstance(u, dict) and type(u.get("update_id")) is int for u in result
        ):
            raise TelegramError()
        return result

    def set_my_commands(self, commands: list[dict[str, str]]) -> dict[str, Any]:
        return self.request(
            "setMyCommands",
            {"scope": {"type": "all_private_chats"}, "commands": commands},
            retry=False,
        )

    def send_voice(self, chat_id: int, audio: bytes) -> None:
        """Send an in-memory Ogg Opus note once, with no retry on ambiguous delivery."""
        self._request("sendVoice", {"chat_id": chat_id}, voice=audio)

    def get_file(self, file_id: str) -> dict[str, Any]:
        """Resolve a Telegram `file_id` to `{file_path, file_size?}` without retrying."""
        if not isinstance(file_id, str) or not file_id.strip() or len(file_id) > 256:
            raise ValueError("Invalid Telegram file_id.")
        result = self.request("getFile", {"file_id": file_id.strip()}, retry=False)
        if not isinstance(result, dict):
            raise TelegramError()
        file_path = result.get("file_path")
        if (
            not isinstance(file_path, str)
            or not _SAFE_FILE_PATH_RE.fullmatch(file_path)
            or file_path.startswith("/")
            or ".." in file_path.split("/")
        ):
            raise TelegramError()
        return result

    def download_file(self, file_path: str, *, max_bytes: int, timeout: float = 30.0) -> bytes:
        """Download a Telegram file once up to `max_bytes`; raises ValueError if oversize."""
        if (
            not isinstance(file_path, str)
            or not _SAFE_FILE_PATH_RE.fullmatch(file_path)
            or file_path.startswith("/")
            or ".." in file_path.split("/")
        ):
            raise ValueError("Invalid Telegram file path.")
        if type(max_bytes) is not int or max_bytes <= 0:
            raise ValueError("Invalid max_bytes limit.")
        conn = self._open_conn(float(timeout))
        code: int | None = None
        buf = bytearray()
        oversize = False
        ok = False
        try:
            conn.connect()
            conn.request("GET", f"{self._base_path}/file/bot{self._token}/{file_path}")
            response = conn.getresponse()
            code = response.status
            if code == 200:
                cl = response.getheader("Content-Length")
                if cl is not None:
                    if not cl.isascii() or not cl.isdecimal() or len(cl) > 16 or response.chunked:
                        raise ValueError
                    oversize = int(cl) > max_bytes
                if not oversize:
                    while True:
                        remaining = max_bytes + 1 - len(buf)
                        chunk = response.read(min(65536, remaining))
                        if not chunk:
                            break
                        buf.extend(chunk)
                        if len(buf) > max_bytes:
                            oversize = True
                            break
                    if not oversize:
                        ok = cl is None or len(buf) == int(cl)
        except (http.client.HTTPException, OSError, ValueError):
            ok = False
        finally:
            try:
                conn.close()
            except Exception:
                pass
        if oversize:
            raise ValueError("Telegram file exceeds size limit.")
        if not ok:
            raise TelegramError(code)
        return bytes(buf)

    def send_document(
        self,
        chat_id: int,
        filename: str,
        data: bytes,
        *,
        mime_type: str = "application/octet-stream",
        caption: str = "",
    ) -> dict[str, Any]:
        """Upload one in-memory document with no retry on ambiguous delivery."""
        if not isinstance(data, (bytes, bytearray)):
            raise ValueError("Document payload must be bytes.")
        body: dict[str, Any] = {"chat_id": int(chat_id)}
        if caption:
            body["caption"] = caption
        return self._request(
            "sendDocument",
            body,
            document=(filename, bytes(data), mime_type),
        )

    def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "chat_id": int(chat_id),
            "text": text,
            "link_preview_options": {"is_disabled": True},
        }
        if reply_markup is not None:
            body["reply_markup"] = reply_markup
        if parse_mode is not None:
            body["parse_mode"] = parse_mode
        return self.request("sendMessage", body, retry=retry)

    def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str | None = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "chat_id": int(chat_id),
            "message_id": int(message_id),
            "text": text,
            "link_preview_options": {"is_disabled": True},
            "reply_markup": {"inline_keyboard": []} if reply_markup is None else reply_markup,
        }
        if parse_mode is not None:
            body["parse_mode"] = parse_mode
        return self.request("editMessageText", body, retry=retry)

    def edit_message_reply_markup(
        self,
        chat_id: int,
        message_id: int,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.request(
            "editMessageReplyMarkup",
            {
                "chat_id": int(chat_id),
                "message_id": int(message_id),
                "reply_markup": {"inline_keyboard": []} if reply_markup is None else reply_markup,
            },
            retry=False,
        )

    def send_chat_action(self, chat_id: int, action: str = "typing") -> dict[str, Any]:
        return self.request("sendChatAction", {"chat_id": int(chat_id), "action": action}, retry=False)

    def answer_callback_query(
        self,
        callback_query_id: str,
        *,
        text: str = "",
        show_alert: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"callback_query_id": str(callback_query_id)}
        if text:
            body["text"] = text[:200]
        if show_alert:
            body["show_alert"] = True
        return self.request("answerCallbackQuery", body, retry=False)

    def set_message_reaction(
        self,
        chat_id: int,
        message_id: int,
        emoji: str = "👀",
    ) -> dict[str, Any]:
        return self.request(
            "setMessageReaction",
            {
                "chat_id": int(chat_id),
                "message_id": int(message_id),
                "reaction": [{"type": "emoji", "emoji": emoji}],
            },
            retry=False,
        )


def poll(
    api: TelegramApi,
    handle: Callable[[dict[str, Any]], None],
    stop: threading.Event,
    *,
    commands: list[dict[str, str]] | None = None,
    poll_timeout: int = 25,
) -> None:
    """Long-poll Telegram updates, advancing offset only after dispatch.

    - Registers `setMyCommands` once before polling when `commands` is supplied.
    - Asserts `ALLOWED_UPDATE_TYPES` on every `getUpdates` call.
    - Exits promptly on `stop`, fatal config errors (`400/401/403/404/409`), or
      `KeyboardInterrupt`; backs off with `stop.wait` on transient errors.
    """
    registered = commands is None
    offset = 0
    while not stop.is_set():
        try:
            if not registered:
                api.set_my_commands(commands or [])
                registered = True
                if stop.is_set():
                    break
            updates = api.get_updates(
                offset=offset,
                timeout=poll_timeout,
                allowed_updates=ALLOWED_UPDATE_TYPES,
            )
        except TelegramError as error:
            if stop.is_set():
                break
            if error.code in (400, 401, 403, 404, 409):
                raise
            print("Telegram poll failed. Retrying.", file=sys.stderr)
            stop.wait(min(error.retry_after or 3, 86400))
            continue
        for update in updates:
            if stop.is_set():
                break
            uid = update["update_id"]
            if uid < offset:
                continue
            handle(update)
            offset = uid + 1
