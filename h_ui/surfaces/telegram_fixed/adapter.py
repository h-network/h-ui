"""Narrow loopback-only HTTP/SSE adapter for fixed-session h-agent (3dfc7df0).

Intentionally independent of `h_ui.core`: this narrow PoC has no targets,
sessions, tuning, or settings — only a single fixed loopback session.
"""
from __future__ import annotations

from dataclasses import dataclass
import http.client
import json
import re
import socket
import threading
from typing import Any, Callable, Iterator
from urllib.parse import urlsplit

from .config import _loopback_http_url

_API = "/api/v1"
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_CODE_RE = re.compile(r"^[a-z0-9_.-]{1,64}$")
_ACTIVE_STATUSES = frozenset({"queued", "running", "cancelling"})


class CancelSignal:
    """Thread-safe one-shot signal that can also abort a bound socket via SHUT_RDWR."""

    def __init__(self) -> None:
        self.stopped = threading.Event()
        self._lock = threading.Lock()
        self._abort: Callable[[], None] | None = None

    def bind(self, abort: Callable[[], None] | None) -> None:
        call = None
        with self._lock:
            self._abort = abort
            if self.stopped.is_set():
                call = abort
        if call is not None:
            call()

    def stop(self) -> None:
        with self._lock:
            self.stopped.set()
            call = self._abort
        if call is not None:
            call()


def _sse_records(lines) -> Iterator[tuple[str | None, str | None, dict[str, Any]]]:
    """Decode complete UTF-8 SSE frames (`id:`, `event:`, `data:`)."""
    fields: dict[str, str] = {}
    data: list[str] = []
    try:
        for raw in lines:
            line = raw.decode("utf-8").rstrip("\r\n")
            if line:
                key, _, value = line.partition(":")
                if key == "data":
                    data.append(value.removeprefix(" "))
                elif key in ("id", "event"):
                    fields[key] = value.strip()
                continue
            if data:
                parsed = json.loads("\n".join(data))
                if not isinstance(parsed, dict):
                    raise ValueError
                yield fields.get("id"), fields.get("event"), parsed
            fields.clear()
            data.clear()
    except (OSError, http.client.HTTPException, UnicodeDecodeError, ValueError, RecursionError):
        raise FixedBackendError("Event stream interrupted.") from None


class FixedBackendError(Exception):
    """Safe, token-free error raised when contacting the narrow h-agent backend."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class FixedCapabilities:
    session: str
    provider: str


@dataclass(frozen=True)
class SubmitOutcome:
    kind: str  # "accepted" | "busy" | "start_failed" | "rejected" | "cancelled" | "uncertain"
    run_id: str | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class TerminalOutcome:
    status: str  # "completed" | "failed" | "cancelled" | "uncertain"
    response: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    storage_failed: bool = False


@dataclass(frozen=True)
class StreamItem:
    kind: str  # "input" | "delta" | "replace" | "tool_started" | "tool_completed" | "terminal"
    segment_id: str = "0"
    text: str = ""
    call_id: str | None = None
    tool: str | None = None
    terminal: TerminalOutcome | None = None


def _safe_code(value: Any, fallback: str) -> str:
    if isinstance(value, str) and _CODE_RE.fullmatch(value):
        return value
    return fallback


def _extract_error_code(raw: bytes, status: int) -> str:
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return f"http_{status}"
    if isinstance(parsed, dict):
        err = parsed.get("error")
        if isinstance(err, dict):
            return _safe_code(err.get("code"), f"http_{status}")
        if isinstance(err, str):
            return _safe_code(err, f"http_{status}")
    return f"http_{status}"


def _parse_terminal(event: dict[str, Any]) -> TerminalOutcome:
    status = event.get("status")
    kind = event.get("type")
    if status == "completed" or kind == "run.completed":
        resp = event.get("response")
        return TerminalOutcome("completed", response=resp if isinstance(resp, str) else "")
    if status == "cancelled" or kind == "run.cancelled":
        return TerminalOutcome("cancelled")
    if status == "failed" or kind == "run.failed":
        err = event.get("error")
        code = _safe_code(err.get("code") if isinstance(err, dict) else None, "run_failed")
        msg = err.get("message") if isinstance(err, dict) and isinstance(err.get("message"), str) else None
        resp = event.get("response") if isinstance(event.get("response"), str) else None
        if code == "storage_failed":
            return TerminalOutcome(
                "failed",
                response=resp,
                error_code="storage_failed",
                error_message=msg,
                storage_failed=True,
            )
        return TerminalOutcome("failed", error_code=code, error_message=msg)
    return TerminalOutcome("uncertain", error_code="unknown_outcome")


class FixedAgentClient:
    """Loopback-only HTTP/SSE client for the fixed-session h-agent narrow API."""

    def __init__(self, url: str, token: str, *, poll_interval: float = 0.25) -> None:
        self._url = _loopback_http_url(url, "BACKEND_URL")
        self._base = urlsplit(self._url)
        self._token = token
        self._poll_interval = max(0.02, float(poll_interval))

    def _open(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        stream: bool = False,
        cancel_signal: CancelSignal | None = None,
        timeout: float = 15.0,
    ) -> tuple[http.client.HTTPConnection, socket.socket | None, http.client.HTTPResponse]:
        host, port = self._base.hostname, self._base.port
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        headers = {
            "Authorization": "Bearer " + self._token,
            "Connection": "close",
        }
        if stream:
            headers["Accept"] = "text/event-stream"
        payload: bytes | None = None
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.connect()
            sock = conn.sock
            if cancel_signal is not None:
                def _abort() -> None:
                    try:
                        if sock is not None:
                            sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

                cancel_signal.bind(_abort)
                if cancel_signal.stopped.is_set():
                    conn.close()
                    raise FixedBackendError("Stopped before request.", code="before_send")
            conn.request(method, self._base.path + path, payload, headers)
            resp = conn.getresponse()
            return conn, sock, resp
        except FixedBackendError:
            conn.close()
            raise
        except (OSError, http.client.HTTPException, ValueError):
            conn.close()
            raise FixedBackendError("Backend connection interrupted.") from None
        finally:
            if cancel_signal is not None and not stream:
                cancel_signal.bind(None)

    def _json_request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        expected: tuple[int, ...] = (200,),
        cancel_signal: CancelSignal | None = None,
        timeout: float = 15.0,
    ) -> tuple[int, dict[str, Any]]:
        conn, _sock, resp = self._open(
            method,
            path,
            body,
            cancel_signal=cancel_signal,
            timeout=timeout,
        )
        try:
            raw = resp.read()
            status = resp.status
        except (OSError, http.client.HTTPException):
            raise FixedBackendError("Backend connection interrupted.") from None
        finally:
            resp.close()
            conn.close()
        if status not in expected:
            code = _extract_error_code(raw, status)
            raise FixedBackendError(f"Backend returned HTTP {status}.", status=status, code=code)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise FixedBackendError("Invalid backend JSON response.", status=status) from None
        if not isinstance(data, dict):
            raise FixedBackendError("Invalid backend JSON response.", status=status)
        return status, data

    def healthz(self) -> bool:
        """Best-effort check of `/healthz`."""
        try:
            conn, _sock, resp = self._open("GET", "/healthz", timeout=5.0)
            try:
                resp.read()
                return resp.status == 200
            finally:
                resp.close()
                conn.close()
        except FixedBackendError:
            return False

    def capabilities(self) -> FixedCapabilities:
        """Fetch `GET /api/v1/capabilities` returning `{session, provider}`."""
        _status, data = self._json_request("GET", f"{_API}/capabilities", expected=(200,), timeout=10.0)
        session = data.get("session")
        provider = data.get("provider")
        if (
            not isinstance(session, str)
            or not session.strip()
            or not isinstance(provider, str)
            or not provider.strip()
        ):
            raise FixedBackendError("Invalid capabilities payload.")
        return FixedCapabilities(session=session.strip(), provider=provider.strip())

    def submit(self, prompt: str, cancel_signal: CancelSignal) -> SubmitOutcome:
        """Submit `POST /api/v1/runs` with exact body `{"prompt": ...}`. Never auto-retries."""
        if cancel_signal.stopped.is_set():
            return SubmitOutcome("cancelled")
        try:
            _status, data = self._json_request(
                "POST",
                f"{_API}/runs",
                {"prompt": prompt},
                expected=(202,),
                cancel_signal=cancel_signal,
                timeout=15.0,
            )
        except FixedBackendError as exc:
            if exc.code == "before_send":
                return SubmitOutcome("cancelled")
            if exc.status == 409:
                return SubmitOutcome("busy", error_code=exc.code or "busy")
            if exc.status == 503:
                return SubmitOutcome("start_failed", error_code=exc.code or "start_timeout")
            if exc.status is not None and 400 <= exc.status < 500:
                return SubmitOutcome("rejected", error_code=exc.code or f"http_{exc.status}")
            return SubmitOutcome("uncertain", error_code=exc.code)
        run_id = data.get("run_id")
        if not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id):
            return SubmitOutcome("uncertain", error_code="invalid_run_id")
        return SubmitOutcome("accepted", run_id=run_id)

    def cancel(self, run_id: str) -> str:
        """Request `POST /api/v1/runs/{run_id}/cancel` (`202` running, `409` already finished)."""
        if not _RUN_ID_RE.fullmatch(run_id):
            raise FixedBackendError("Invalid run_id.")
        try:
            status, _data = self._json_request(
                "POST",
                f"{_API}/runs/{run_id}/cancel",
                expected=(200, 202),
                timeout=10.0,
            )
            return "requested" if status in (200, 202) else "unknown"
        except FixedBackendError as exc:
            if exc.status == 409:
                return "finished"
            if exc.status == 404:
                return "not_found"
            raise

    def get_run(self, run_id: str) -> TerminalOutcome | None:
        """Poll `GET /api/v1/runs/{run_id}`. Returns `None` while still active, or `TerminalOutcome`."""
        if not _RUN_ID_RE.fullmatch(run_id):
            raise FixedBackendError("Invalid run_id.")
        try:
            _status, data = self._json_request("GET", f"{_API}/runs/{run_id}", expected=(200,), timeout=10.0)
        except FixedBackendError as exc:
            if exc.status == 404:
                return TerminalOutcome("uncertain", error_code="not_found")
            raise
        if data.get("run_id") != run_id:
            raise FixedBackendError("Unexpected run_id in status response.")
        result = data.get("result")
        if isinstance(result, dict):
            return _parse_terminal(result)
        run_status = data.get("status")
        if run_status in _ACTIVE_STATUSES:
            return None
        if run_status in ("completed", "failed", "cancelled"):
            return _parse_terminal({"status": run_status, "type": f"run.{run_status}"})
        return TerminalOutcome("uncertain", error_code="unknown_status")

    def stream_events(
        self,
        run_id: str,
        shutdown_event: threading.Event,
        *,
        max_retries: int = 5,
    ) -> Iterator[StreamItem]:
        """Follow `GET /api/v1/runs/{run_id}/events?after=N` with sequence resume and 410 GET fallback."""
        after = 0
        segment = 0
        calls: dict[str, str] = {}
        gap = False
        retries = 0
        reader_signal = CancelSignal()

        def _watch_shutdown() -> None:
            shutdown_event.wait()
            reader_signal.stop()

        watcher = threading.Thread(target=_watch_shutdown, daemon=True)
        watcher.start()

        while not shutdown_event.is_set() and retries < max_retries:
            if not gap:
                conn = None
                resp = None
                try:
                    conn, _sock, resp = self._open(
                        "GET",
                        f"{_API}/runs/{run_id}/events?after={after}",
                        stream=True,
                        cancel_signal=reader_signal,
                        timeout=30.0,
                    )
                    if resp.status == 410:
                        resp.read()
                        gap = True
                    elif resp.status == 404:
                        resp.read()
                        yield StreamItem("terminal", terminal=TerminalOutcome("uncertain", error_code="not_found"))
                        return
                    elif resp.status != 200:
                        resp.read()
                        raise FixedBackendError(f"Backend returned HTTP {resp.status}.", status=resp.status)
                    else:
                        ctype = (resp.getheader("Content-Type") or "").split(";")[0].strip().lower()
                        if ctype != "text/event-stream":
                            raise FixedBackendError("Invalid event stream content type.")
                        for cursor, ev_name, event in _sse_records(resp):
                            if shutdown_event.is_set():
                                return
                            if ev_name == "gap" or event.get("error") == "replay_gap":
                                gap = True
                                break
                            seq = event.get("sequence")
                            if type(seq) is not int and isinstance(cursor, str) and cursor.isdigit():
                                seq = int(cursor)
                            if type(seq) is int:
                                if seq <= after:
                                    continue
                                if seq != after + 1:
                                    gap = True
                                    break
                                after = seq
                            retries = 0
                            kind = event.get("type")
                            if kind == "run.started":
                                yield StreamItem("input")
                            elif kind == "assistant.delta" and isinstance(event.get("text"), str):
                                yield StreamItem("delta", segment_id=str(segment), text=event["text"])
                            elif kind == "assistant.message" and isinstance(event.get("text"), str):
                                yield StreamItem("replace", segment_id=str(segment), text=event["text"])
                            elif kind in ("tool.started", "tool.completed"):
                                started = kind == "tool.started"
                                if started:
                                    segment += 1
                                raw_cid = event.get("call_id")
                                cid = calls.setdefault(str(raw_cid), str(len(calls))) if raw_cid else None
                                tool_name = event.get("tool") if isinstance(event.get("tool"), str) else None
                                yield StreamItem(
                                    "tool_started" if started else "tool_completed",
                                    call_id=cid,
                                    tool=tool_name,
                                )
                            elif (
                                isinstance(kind, str) and kind.startswith("run.")
                            ) or event.get("status") in ("completed", "failed", "cancelled"):
                                yield StreamItem("terminal", terminal=_parse_terminal(event))
                                return
                except FixedBackendError:
                    pass
                finally:
                    reader_signal.bind(None)
                    if resp is not None:
                        try:
                            resp.close()
                        except Exception:
                            pass
                    if conn is not None:
                        try:
                            conn.close()
                        except Exception:
                            pass

            if shutdown_event.is_set():
                return

            # Check GET /api/v1/runs/{run_id} (authoritative on 410 replay gap, cancel 409, or drop).
            poll_ok = False
            try:
                outcome = self.get_run(run_id)
                poll_ok = True
            except FixedBackendError:
                outcome = None
            if outcome is not None:
                yield StreamItem("terminal", terminal=outcome)
                return

            if gap and poll_ok:
                retries = 0
                shutdown_event.wait(self._poll_interval)
                continue

            shutdown_event.wait(min(self._poll_interval * (2**retries), 2.0))
            retries += 1

        yield StreamItem("terminal", terminal=TerminalOutcome("uncertain", error_code="lost_run"))
