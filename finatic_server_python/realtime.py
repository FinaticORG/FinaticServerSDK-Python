"""Realtime WebSocket client (beta): one shared socket per Finatic client.

Opens on the first subscription and closes with the last. Behaviour mirrors the
TypeScript client: a fresh one-time ticket on every connect, ping/pong
heartbeat, full-jitter reconnect backoff, resume from the last sequence, and
per-subscription event dedupe.

Beta: realtime is rolling out and may not be enabled on every environment yet.
Use it for live screens; keep webhooks for your backend and REST for the first
load and for recovery after ``on_resume_gap``.

The default socket uses the optional ``websockets`` package
(``pip install finatic-server-python[realtime]``). Pass ``socket_factory`` to
use another library or a fake in tests.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import random
import re
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol, TypeGuard
from urllib.parse import quote, urlparse

import finatic_server_python.openapi.decimal_json as decimal_json

PING_INTERVAL_SECONDS = 30.0
MAX_MISSED_PONGS = 2
BACKOFF_BASE_SECONDS = 0.5
BACKOFF_MAX_SECONDS = 30.0
DEDUPE_CAPACITY = 1000
# The server drops frames past maxMessagesPerSecond (ready.limits; 10): queue sends to stay under it.
DEFAULT_MESSAGES_PER_SECOND = 10
PACING_MARGIN_SECONDS = 0.05
FATAL_TICKET_STATUSES = frozenset({400, 401, 403, 404, 422})
# A server-sent heartbeat of 0 (or negative) must not become a tight ping loop. The shared
# realtime scenarios send fractional intervals (0.1 s), so the floor stays below that.
MIN_HEARTBEAT_SECONDS = 0.05
# Events waiting for a (possibly slow) handler; the read loop only blocks when this is full.
HANDLER_QUEUE_CAPACITY = 1000
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_TICKET_IN_TEXT = re.compile(r"(ticket=)[^&\s'\"]+", re.IGNORECASE)


def _redact_ticket(text: str, ticket: str) -> str:
    """Remove the one-time ticket (raw or percent-encoded) from error text."""
    for secret in {ticket, quote(ticket, safe="")}:
        if secret:
            text = text.replace(secret, "[redacted]")
    return _TICKET_IN_TEXT.sub(r"\1[redacted]", text)


def _is_secure_realtime_url(url: str) -> bool:
    """``wss:`` always; ``ws:`` only for a local host (development)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme == "wss":
        return bool(parsed.hostname)
    return parsed.scheme == "ws" and (parsed.hostname or "") in _LOCAL_HOSTS


def _is_sequence(value: Any) -> TypeGuard[int]:
    """A stream position: an integer >= 0 (never a bool)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


RealtimeStatus = Literal[
    "idle", "connecting", "open", "reconnecting", "closed", "error"
]
RealtimeHandler = Callable[[dict[str, Any]], Any]


class RealtimeError(Exception):
    """Failure reported by the realtime client (fatal close, server error frame)."""

    def __init__(
        self,
        message: str,
        code: str | int | None = None,
        subscription_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.subscription_id = subscription_id


class RealtimeSocketClosed(Exception):
    """Raised by a socket's ``recv`` when the connection closes."""

    def __init__(self, code: int = 1006) -> None:
        super().__init__(f"socket closed ({code})")
        self.code = code


class RealtimeSocket(Protocol):
    """The subset of a WebSocket the client uses."""

    async def send(self, data: str) -> None: ...

    async def recv(self) -> str:
        """Next text frame; raise :class:`RealtimeSocketClosed` on close."""
        ...

    async def close(self, code: int = 1000) -> None: ...


SocketFactory = Callable[[str], Awaitable[RealtimeSocket]]


@dataclass
class RealtimeTicket:
    ticket: str
    url: str
    expires_at: str | None = None


@dataclass
class RealtimeSubscription:
    """Returned by ``subscribe()``."""

    id: str
    _cancel: Callable[[str], None]

    def unsubscribe(self) -> None:
        """Stop this subscription; the socket closes with the last one."""
        self._cancel(self.id)


class _WebsocketsAdapter:
    def __init__(self, ws: Any, closed_exc: type[BaseException]) -> None:
        self._ws = ws
        self._closed_exc = closed_exc

    async def send(self, data: str) -> None:
        await self._ws.send(data)

    async def recv(self) -> str:
        try:
            return str(await self._ws.recv())
        except self._closed_exc as exc:
            rcvd = getattr(exc, "rcvd", None)
            raise RealtimeSocketClosed(getattr(rcvd, "code", None) or 1006) from exc

    async def close(self, code: int = 1000) -> None:
        await self._ws.close(code)


async def default_socket_factory(url: str) -> RealtimeSocket:
    """Connect with the optional ``websockets`` package."""
    try:
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise RealtimeError(
            "Realtime needs the 'websockets' package: "
            "pip install finatic-server-python[realtime]",
            "no_websocket",
        ) from exc
    return _WebsocketsAdapter(await connect(url), ConnectionClosed)


class RealtimeClient:
    """See the module docstring. Get one with ``finatic.realtime()``."""

    def __init__(
        self,
        get_ticket: Callable[[], Awaitable[RealtimeTicket]],
        *,
        socket_factory: SocketFactory | None = None,
        heartbeat_seconds: float = PING_INTERVAL_SECONDS,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        random_fn: Callable[[], float] = random.random,
    ) -> None:
        self._get_ticket = get_ticket
        self._socket_factory = socket_factory or default_socket_factory
        self._heartbeat_seconds = (
            float(heartbeat_seconds)
            if heartbeat_seconds >= MIN_HEARTBEAT_SECONDS
            else PING_INTERVAL_SECONDS
        )
        self._sleep = sleep
        self._random = random_fn
        self._subscriptions: dict[str, tuple[dict[str, Any], RealtimeHandler]] = {}
        self._status_listeners: list[Callable[..., Any]] = []
        self._error_listeners: list[Callable[[RealtimeError], Any]] = []
        self._gap_listeners: list[Callable[[dict[str, Any]], Any]] = []
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._status: RealtimeStatus = "idle"
        self._error: RealtimeError | None = None
        self._socket: RealtimeSocket | None = None
        self._ready = False
        self._generation = 0
        self._attempt = 0
        self._next_id = 1
        self._last_sequence: int | None = None
        self._pending_pings = 0
        self._main_task: asyncio.Task[Any] | None = None
        self._read_task: asyncio.Task[Any] | None = None
        self._ping_task: asyncio.Task[Any] | None = None
        self._outbox: list[dict[str, Any]] = []
        self._sent_at: list[float] = []
        self._rate_limit = DEFAULT_MESSAGES_PER_SECOND
        self._drain_task: asyncio.Task[Any] | None = None
        self._background: set[asyncio.Task[Any]] = set()
        self._handler_queue: asyncio.Queue[tuple[RealtimeHandler, dict[str, Any]]] | None = None
        self._handler_task: asyncio.Task[Any] | None = None

    # -- public API ---------------------------------------------------------

    @property
    def status(self) -> RealtimeStatus:
        """``idle``, ``connecting``, ``open``, ``reconnecting``, ``closed`` or ``error``."""
        return self._status

    @property
    def error(self) -> RealtimeError | None:
        """The error behind the ``error`` status, if any."""
        return self._error

    def subscribe(
        self,
        handler: RealtimeHandler,
        *,
        events: list[str] | None = None,
        accounts: list[str] | None = None,
    ) -> RealtimeSubscription:
        """Subscribe to events for the signed-in end user (call inside a running loop).

        ``events`` and ``accounts`` are optional filters (omitted = all).
        ``handler`` gets ``{"sequence", "subscriptionId", "event"}`` and may be
        sync or async; exceptions it raises go to ``on_error``.
        """
        sub_id = f"s{self._next_id}"
        self._next_id += 1
        self._subscriptions[sub_id] = (
            {"events": events, "accounts": accounts},
            handler,
        )
        if self._ready:
            self._spawn(self._send(self._subscribe_frame(sub_id)))
        elif self._status in ("idle", "closed", "error"):
            self._set_status("connecting")  # before the task runs: no double connect
            self._main_task = asyncio.ensure_future(self._connect())
        return RealtimeSubscription(sub_id, self._unsubscribe)

    def on_status_change(
        self, listener: Callable[[RealtimeStatus, RealtimeError | None], Any]
    ) -> Callable[[], None]:
        return self._add(self._status_listeners, listener)

    def on_error(self, listener: Callable[[RealtimeError], Any]) -> Callable[[], None]:
        """Server error frames (``invalid_subscription``, ...) and handler exceptions."""
        return self._add(self._error_listeners, listener)

    def on_resume_gap(
        self, listener: Callable[[dict[str, Any]], Any]
    ) -> Callable[[], None]:
        """Missed events cannot be replayed: reload state through REST.

        The listener gets ``{action, fromSequence, earliestSequence, latestSequence}``;
        ``earliestSequence`` is ``None`` when the server holds no events."""
        return self._add(self._gap_listeners, listener)

    async def close(self) -> None:
        """Close the socket and stop reconnecting."""
        socket = self._teardown()
        self._cancel_task(self._handler_task)
        self._handler_task = self._handler_queue = None
        self._attempt = 0
        self._last_sequence = None
        self._seen.clear()
        self._set_status("closed")
        await self._close_socket(socket)

    # -- internals ----------------------------------------------------------

    @staticmethod
    def _add(listeners: list[Any], listener: Any) -> Callable[[], None]:
        listeners.append(listener)

        def remove() -> None:
            if listener in listeners:
                listeners.remove(listener)

        return remove

    def _spawn(self, coro: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    def _unsubscribe(self, sub_id: str) -> None:
        if self._subscriptions.pop(sub_id, None) is None:
            return
        if not self._subscriptions:
            self._spawn(self.close())
        elif self._ready:
            self._spawn(self._send({"type": "unsubscribe", "subscriptionId": sub_id}))

    def _cancel_task(self, task: asyncio.Task[Any] | None) -> None:
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    def _teardown(self) -> RealtimeSocket | None:
        """Stop timers/tasks; returns the socket to close (async) if any."""
        self._generation += 1
        self._ready = False
        self._cancel_task(self._main_task)
        self._cancel_task(self._read_task)
        self._cancel_task(self._ping_task)
        self._cancel_task(self._drain_task)
        self._main_task = self._read_task = self._ping_task = self._drain_task = None
        self._outbox.clear()
        self._sent_at.clear()
        socket, self._socket = self._socket, None
        return socket

    @staticmethod
    async def _close_socket(socket: RealtimeSocket | None) -> None:
        if socket is None:
            return
        try:
            await socket.close(1000)
        except Exception:  # noqa: BLE001 - already closed
            pass

    def _set_status(
        self, status: RealtimeStatus, error: RealtimeError | None = None
    ) -> None:
        self._error = error
        if status == self._status and error is None:
            return
        self._status = status
        for listener in list(self._status_listeners):
            self._call_listener(listener, status, error)

    def _call_listener(self, listener: Callable[..., Any], *args: Any) -> None:
        try:
            result = listener(*args)
            if inspect.isawaitable(result):
                self._spawn(result)
        except Exception:  # noqa: BLE001 - a listener must not break the client
            pass

    def _emit_error(self, error: RealtimeError) -> None:
        for listener in list(self._error_listeners):
            self._call_listener(listener, error)

    async def _connect(self) -> None:
        self._generation += 1
        generation = self._generation
        self._set_status("connecting" if self._attempt == 0 else "reconnecting")
        try:
            ticket = await self._get_ticket()
            if not _is_secure_realtime_url(ticket.url):
                raise RealtimeError(
                    "Realtime ticket url must be wss:// (ws:// only for localhost)",
                    "insecure_url",
                )
            # The ticket is sent as the first message, never in the URL: URLs end up
            # in proxy and access logs.
            url = ticket.url
            auth = json.dumps({"type": "auth", "ticket": ticket.ticket})
        except asyncio.CancelledError:
            raise
        except RealtimeError as exc:
            if generation == self._generation:
                self._fail(exc)
            return
        except Exception as exc:  # noqa: BLE001
            if generation == self._generation:
                self._handle_ticket_failure(exc)
            return
        if generation != self._generation:
            return
        try:
            socket = await self._socket_factory(url)
        except asyncio.CancelledError:
            raise
        except RealtimeError as exc:
            if generation == self._generation:
                self._fail(
                    RealtimeError(
                        _redact_ticket(exc.message, ticket.ticket),
                        exc.code,
                        exc.subscription_id,
                    )
                )
            return
        except Exception:  # noqa: BLE001
            # A failed open (handshake timeout, reset, DNS) is transient: back off and retry
            # with a fresh ticket instead of ending the stream.
            if generation == self._generation:
                self._schedule_reconnect(False)
            return
        if generation != self._generation:
            await self._close_socket(socket)
            return
        try:
            await socket.send(auth)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the socket died before it was used
            await self._close_socket(socket)
            if generation == self._generation:
                self._schedule_reconnect(False)
            return
        self._socket = socket
        self._read_task = asyncio.ensure_future(self._read_loop(socket, generation))

    def _handle_ticket_failure(self, exc: Exception) -> None:
        status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
        if status in FATAL_TICKET_STATUSES:
            self._fail(
                RealtimeError(str(exc) or "Realtime ticket request failed", status)
            )
        else:
            self._schedule_reconnect(False)

    async def _read_loop(self, socket: RealtimeSocket, generation: int) -> None:
        code = 1006
        try:
            while True:
                await self._handle_message(await socket.recv())
        except RealtimeSocketClosed as closed:
            code = closed.code
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - treat as an abnormal close
            code = 1006
        if generation == self._generation and self._socket is socket:
            self._socket = None
            self._handle_close(code)

    def _handle_close(self, code: int) -> None:
        self._ready = False
        self._cancel_task(self._ping_task)
        self._ping_task = None
        if code in (4400, 4403):
            self._fail(
                RealtimeError(
                    (
                        "No granted account left; run Finatic Connect again"
                        if code == 4403
                        else "Realtime connection closed for a malformed message"
                    ),
                    code,
                )
            )
        elif code == 1000:
            self._set_status("closed")
        else:
            # 4401/4410 get a new ticket at once; everything else backs off.
            self._schedule_reconnect(code in (4401, 4410) and self._attempt == 0)

    def _fail(self, error: RealtimeError) -> None:
        socket = self._teardown()
        self._attempt = 0
        self._set_status("error", error)
        if socket is not None:
            self._spawn(self._close_socket(socket))

    def _schedule_reconnect(self, immediate: bool) -> None:
        socket = self._teardown()
        ceiling = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * 2**self._attempt)
        delay = 0.0 if immediate else self._random() * ceiling
        self._attempt += 1
        self._set_status("reconnecting")
        self._main_task = asyncio.ensure_future(self._reconnect(delay))
        if socket is not None:
            self._spawn(self._close_socket(socket))

    async def _reconnect(self, delay: float) -> None:
        if delay > 0:
            await self._sleep(delay)
        await self._connect()

    async def _handle_message(self, data: Any) -> None:
        try:
            frame = decimal_json.loads(data)
        except (TypeError, ValueError):
            return
        if not isinstance(frame, dict):
            return
        kind = frame.get("type")
        if kind == "ready":
            await self._handle_ready(frame)
        elif kind == "event":
            await self._handle_event(frame)
        elif kind == "pong":
            self._pending_pings = 0
        elif kind == "resume_gap":
            self._handle_resume_gap(frame)
        elif kind == "error":
            self._handle_server_error(frame)

    async def _handle_ready(self, frame: dict[str, Any]) -> None:
        self._ready = True
        self._attempt = 0
        limits = frame.get("limits")
        per_second = (
            limits.get("maxMessagesPerSecond") if isinstance(limits, dict) else None
        )
        self._rate_limit = (
            per_second
            if isinstance(per_second, int)
            and not isinstance(per_second, bool)
            and per_second > 0
            else DEFAULT_MESSAGES_PER_SECOND
        )
        for sub_id in list(self._subscriptions):
            await self._send(self._subscribe_frame(sub_id))
        if self._last_sequence is None:
            latest = frame.get("latestSequence")
            self._last_sequence = latest if isinstance(latest, int) else 0
        else:
            await self._send({"type": "resume", "fromSequence": self._last_sequence})
        heartbeat = frame.get("heartbeatSeconds")
        interval = (
            float(heartbeat)
            if isinstance(heartbeat, (int, float, Decimal))
            and not isinstance(heartbeat, bool)
            and heartbeat >= MIN_HEARTBEAT_SECONDS
            else self._heartbeat_seconds
        )
        self._cancel_task(self._ping_task)
        self._pending_pings = 0
        self._ping_task = asyncio.ensure_future(self._ping_loop(interval))
        self._set_status("open")

    async def _handle_event(self, frame: dict[str, Any]) -> None:
        sequence = frame.get("sequence")
        sub_id = frame.get("subscriptionId")
        event = frame.get("event")
        # A malformed frame is ignored whole: it must not move the resume position.
        if (
            not _is_sequence(sequence)
            or not isinstance(sub_id, str)
            or not isinstance(event, dict)
        ):
            return
        self._last_sequence = max(self._last_sequence or 0, sequence)
        entry = self._subscriptions.get(sub_id)
        if entry is None:
            return
        # Only a string eventId can be deduped; without one, deliver (never drop).
        event_id = event.get("eventId")
        if isinstance(event_id, str) and self._is_duplicate(sub_id, event_id):
            return
        if self._handler_queue is None:
            self._handler_queue = asyncio.Queue(HANDLER_QUEUE_CAPACITY)
        if self._handler_task is None or self._handler_task.done():
            self._handler_task = asyncio.ensure_future(
                self._run_handlers(self._handler_queue)
            )
        await self._handler_queue.put(
            (entry[1], {"sequence": sequence, "subscriptionId": sub_id, "event": event})
        )

    async def _run_handlers(
        self, queue: asyncio.Queue[tuple[RealtimeHandler, dict[str, Any]]]
    ) -> None:
        """Deliver events in order off the read loop, so a slow handler cannot stall pongs."""
        while True:
            handler, payload = await queue.get()
            try:
                result = handler(payload)
                if inspect.isawaitable(result):
                    await result
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self._emit_error(
                    RealtimeError(
                        str(exc) or "Realtime handler raised",
                        "handler_error",
                        payload["subscriptionId"],
                    )
                )

    def _is_duplicate(self, sub_id: str, event_id: str) -> bool:
        key = f"{sub_id}:{event_id}"
        if key in self._seen:
            return True
        self._seen[key] = None
        if len(self._seen) > DEDUPE_CAPACITY:
            self._seen.popitem(last=False)
        return False

    def _handle_resume_gap(self, frame: dict[str, Any]) -> None:
        earliest = frame.get("earliestSequence")
        if (
            not _is_sequence(frame.get("fromSequence"))
            or not _is_sequence(frame.get("latestSequence"))
            or not (earliest is None or _is_sequence(earliest))
        ):
            return
        gap = {
            "action": "refresh_via_rest",
            "fromSequence": frame["fromSequence"],
            "earliestSequence": earliest,
            "latestSequence": frame["latestSequence"],
        }
        self._last_sequence = max(self._last_sequence or 0, gap["latestSequence"])
        for listener in list(self._gap_listeners):
            self._call_listener(listener, gap)

    def _handle_server_error(self, frame: dict[str, Any]) -> None:
        code = str(frame.get("code"))
        request_id = frame.get("requestId")
        request_id = request_id if isinstance(request_id, str) else None
        rejected = request_id is not None and request_id in self._subscriptions
        self._emit_error(
            RealtimeError(str(frame.get("message") or code), code, request_id)
        )
        if rejected and code == "invalid_subscription":
            # It would be rejected again on every reconnect.
            self._unsubscribe(request_id)  # type: ignore[arg-type]

    @staticmethod
    def _subscribe_frame_for(sub_id: str, options: dict[str, Any]) -> dict[str, Any]:
        frame: dict[str, Any] = {
            "type": "subscribe",
            "requestId": sub_id,
            "subscriptionId": sub_id,
        }
        if options.get("events"):
            frame["eventTypes"] = options["events"]
        if options.get("accounts"):
            frame["accountIds"] = options["accounts"]
        return frame

    def _subscribe_frame(self, sub_id: str) -> dict[str, Any]:
        return self._subscribe_frame_for(sub_id, self._subscriptions[sub_id][0])

    async def _send(self, message: dict[str, Any]) -> None:
        """Send now if the one-second window has room, else queue (in order) behind it."""
        socket = self._socket
        if socket is None:
            return
        if not self._outbox and self._window_wait() == 0:
            await self._write(socket, message)
            return
        self._outbox.append(message)
        if self._drain_task is None or self._drain_task.done():
            self._drain_task = asyncio.ensure_future(self._drain(socket))

    def _window_wait(self) -> float:
        """Seconds until a frame may be sent without exceeding the per-second limit."""
        if len(self._sent_at) < self._rate_limit:
            return 0.0
        wait = (
            self._sent_at[-self._rate_limit]
            + 1.0
            + PACING_MARGIN_SECONDS
            - time.monotonic()
        )
        return max(wait, 0.0)

    async def _write(self, socket: RealtimeSocket, message: dict[str, Any]) -> None:
        self._sent_at.append(time.monotonic())
        del self._sent_at[: -self._rate_limit]
        try:
            await socket.send(json.dumps(message))
        except Exception:  # noqa: BLE001 - the read loop reports the close
            pass

    async def _drain(self, socket: RealtimeSocket) -> None:
        while self._outbox and self._socket is socket:
            wait = self._window_wait()
            if wait > 0:
                await asyncio.sleep(wait)
                continue
            await self._write(socket, self._outbox.pop(0))

    async def _ping_loop(self, interval: float) -> None:
        while True:
            await self._sleep(interval)
            if self._pending_pings >= MAX_MISSED_PONGS:
                self._schedule_reconnect(False)
                return
            self._pending_pings += 1
            await self._send({"type": "ping"})


__all__ = [
    "RealtimeClient",
    "RealtimeError",
    "RealtimeSocket",
    "RealtimeSocketClosed",
    "RealtimeStatus",
    "RealtimeSubscription",
    "RealtimeTicket",
    "default_socket_factory",
]
