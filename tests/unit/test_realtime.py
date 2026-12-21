"""Realtime client against a fake socket (no network)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from finatic_server_python.realtime import (
    RealtimeClient,
    RealtimeError,
    RealtimeSocketClosed,
    RealtimeTicket,
)
from finatic_server_python.helpers.errors import ApiError


class FakeSocket:
    def __init__(self) -> None:
        self.inbox: asyncio.Queue[Any] = asyncio.Queue()
        self.sent: list[dict[str, Any]] = []
        self.auth: list[dict[str, Any]] = []
        self.closed_with: int | None = None

    async def send(self, data: str) -> None:
        message = json.loads(data)
        # The ticket auth message is kept apart from protocol frames.
        (self.auth if message.get("type") == "auth" else self.sent).append(message)

    async def recv(self) -> str:
        item = await self.inbox.get()
        if isinstance(item, int):
            raise RealtimeSocketClosed(item)
        return json.dumps(item)

    async def close(self, code: int = 1000) -> None:
        self.closed_with = code

    def push(self, frame: Any) -> None:
        self.inbox.put_nowait(frame)


class Harness:
    def __init__(self, ticket_errors: list[Exception] | None = None) -> None:
        self.sockets: list[FakeSocket] = []
        self.urls: list[str] = []
        self.tickets = 0
        self.ticket_errors = ticket_errors or []
        self.sleeps: list[float] = []
        self.instant_ping = False

        async def get_ticket() -> RealtimeTicket:
            self.tickets += 1
            if self.ticket_errors:
                raise self.ticket_errors.pop(0)
            return RealtimeTicket(f"tk{self.tickets}", "wss://rt.example/ws")

        async def factory(url: str) -> FakeSocket:
            self.urls.append(url)
            sock = FakeSocket()
            self.sockets.append(sock)
            return sock

        async def sleep(seconds: float) -> None:
            if seconds >= 10:  # heartbeat timer: only elapses when a test asks
                if not self.instant_ping:
                    await asyncio.Event().wait()
            else:
                self.sleeps.append(seconds)
            await asyncio.sleep(0)

        self.client = RealtimeClient(
            get_ticket, socket_factory=factory, sleep=sleep, random_fn=lambda: 1.0
        )


async def settle(times: int = 20) -> None:
    for _ in range(times):
        await asyncio.sleep(0)


def event_frame(seq: int, sub: str, event_id: str) -> dict[str, Any]:
    return {
        "type": "event",
        "sequence": seq,
        "subscriptionId": sub,
        "event": {"eventId": event_id},
    }


def test_ready_event_dedupe_and_handler_error() -> None:
    async def scenario() -> None:
        h = Harness()
        got: list[Any] = []
        errors: list[RealtimeError] = []
        statuses: list[str] = []
        h.client.on_error(errors.append)
        h.client.on_status_change(lambda s, e: statuses.append(s))

        def handler(msg: dict[str, Any]) -> None:
            got.append(msg["event"]["eventId"])
            if msg["event"]["eventId"] == "boom":
                raise RuntimeError("bad")

        sub = h.client.subscribe(handler, events=["order.updated"], accounts=["a1"])
        await settle()
        sock = h.sockets[0]
        # The ticket is never in the URL; it is the first message.
        assert h.urls == ["wss://rt.example/ws"]
        assert sock.auth == [{"type": "auth", "ticket": "tk1"}]
        sock.push({"type": "ready", "latestSequence": 5, "heartbeatSeconds": 30})
        await settle()
        assert h.client.status == "open"
        assert sock.sent[0] == {
            "type": "subscribe",
            "requestId": sub.id,
            "subscriptionId": sub.id,
            "eventTypes": ["order.updated"],
            "accountIds": ["a1"],
        }
        sock.push(event_frame(6, sub.id, "e1"))
        sock.push(event_frame(7, sub.id, "e1"))
        sock.push(event_frame(8, sub.id, "boom"))
        await settle()
        assert got == ["e1", "boom"]
        assert errors and errors[0].code == "handler_error"
        assert statuses[:2] == ["connecting", "open"]
        sub.unsubscribe()
        await settle()
        assert h.client.status == "closed" and sock.closed_with == 1000

    asyncio.run(scenario())


def test_reconnect_resumes_and_resume_gap() -> None:
    async def scenario() -> None:
        h = Harness()
        gaps: list[Any] = []
        h.client.on_resume_gap(gaps.append)
        sub = h.client.subscribe(lambda m: None)
        await settle()
        h.sockets[0].push({"type": "ready", "latestSequence": 1})
        h.sockets[0].push(event_frame(4, sub.id, "e"))
        await settle()
        h.sockets[0].push(1006)  # abnormal close => backoff reconnect
        await settle()
        assert h.sleeps and h.sleeps[0] == pytest.approx(0.5)  # full jitter, random=1
        assert h.tickets == 2 and h.urls[1] == "wss://rt.example/ws"
        assert h.sockets[1].auth == [{"type": "auth", "ticket": "tk2"}]  # fresh ticket
        h.sockets[1].push({"type": "ready"})
        await settle()
        assert {"type": "resume", "fromSequence": 4} in h.sockets[1].sent
        h.sockets[1].push(
            {
                "type": "resume_gap",
                "fromSequence": 4,
                "earliestSequence": 9,
                "latestSequence": 12,
            }
        )
        await settle()
        assert gaps == [
            {
                "action": "refresh_via_rest",
                "fromSequence": 4,
                "earliestSequence": 9,
                "latestSequence": 12,
            }
        ]
        await h.client.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "code,expected", [(4400, "error"), (4403, "error"), (1000, "closed")]
)
def test_fatal_and_normal_close(code: int, expected: str) -> None:
    async def scenario() -> None:
        h = Harness()
        h.client.subscribe(lambda m: None)
        await settle()
        h.sockets[0].push({"type": "ready"})
        h.sockets[0].push(code)
        await settle()
        assert h.client.status == expected
        if expected == "error":
            assert h.client.error is not None and h.client.error.code == code
        assert h.tickets == 1

    asyncio.run(scenario())


def test_4401_reconnects_immediately() -> None:
    async def scenario() -> None:
        h = Harness()
        h.client.subscribe(lambda m: None)
        await settle()
        h.sockets[0].push({"type": "ready"})
        h.sockets[0].push(4401)
        await settle()
        assert h.sleeps == [] and h.tickets == 2
        await h.client.close()

    asyncio.run(scenario())


def test_ticket_failures() -> None:
    class Http(Exception):
        def __init__(self, status: int) -> None:
            super().__init__("ticket")
            self.status = status

    async def scenario() -> None:
        h = Harness([Http(401)])
        h.client.subscribe(lambda m: None)
        await settle()
        assert h.client.status == "error" and h.client.error.code == 401  # type: ignore[union-attr]
        h = Harness(
            [
                ApiError("down", 503),
            ]
        )
        h.client.subscribe(lambda m: None)
        await settle()
        assert h.tickets == 2 and h.sleeps  # retried with backoff, then connected
        await h.client.close()

    asyncio.run(scenario())


def test_ping_timeout_reconnects_after_two_missed_pongs() -> None:
    async def scenario() -> None:
        h = Harness()
        h.instant_ping = True
        h.client.subscribe(lambda m: None)
        await settle()
        h.sockets[0].push({"type": "ready", "heartbeatSeconds": 10})
        await settle()
        # Ping sleeps (10s each) elapse instantly in the fake clock.
        await settle(60)
        pings = [f for f in h.sockets[0].sent if f["type"] == "ping"]
        assert len(pings) == 2 and len(h.sockets) >= 2
        await h.client.close()

    asyncio.run(scenario())


def test_server_invalid_subscription_unsubscribes() -> None:
    async def scenario() -> None:
        h = Harness()
        errors: list[RealtimeError] = []
        h.client.on_error(errors.append)
        h.client.subscribe(lambda m: None)
        h.client.subscribe(lambda m: None)
        await settle()
        h.sockets[0].push({"type": "ready"})
        h.sockets[0].push(
            {
                "type": "error",
                "code": "invalid_subscription",
                "requestId": "s1",
                "message": "no",
            }
        )
        await settle()
        assert errors[0].code == "invalid_subscription"
        assert {"type": "unsubscribe", "subscriptionId": "s1"} in h.sockets[0].sent
        await h.client.close()

    asyncio.run(scenario())


def test_failed_socket_open_is_retried_not_fatal() -> None:
    async def scenario() -> None:
        h = Harness()
        real_factory = h.client._socket_factory
        calls = {"n": 0}

        async def flaky(url: str) -> Any:
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutError("timed out during opening handshake")
            return await real_factory(url)

        h.client._socket_factory = flaky
        h.client.subscribe(lambda m: None)
        await settle(60)
        assert h.client.status != "error"
        assert h.tickets == 2 and len(h.sockets) == 1
        await h.client.close()

    asyncio.run(scenario())



def test_auth_send_failure_reconnects_with_a_fresh_ticket() -> None:
    async def scenario() -> None:
        h = Harness()
        original = FakeSocket.send
        calls = {"n": 0}

        async def flaky(self: FakeSocket, data: str) -> None:
            calls["n"] += 1
            if calls["n"] == 1:  # the socket died before the auth message
                raise ConnectionError("reset")
            await original(self, data)

        FakeSocket.send = flaky  # type: ignore[method-assign]
        try:
            h.client.subscribe(lambda m: None, events=["order.updated"])
            await settle()
            assert h.tickets == 2 and len(h.sockets) == 2
            assert h.sockets[0].closed_with is not None
            assert h.sockets[1].auth == [{"type": "auth", "ticket": "tk2"}]
        finally:
            FakeSocket.send = original  # type: ignore[method-assign]
            await h.client.close()


def test_insecure_ticket_url_is_fatal_and_localhost_ws_is_allowed() -> None:
    async def scenario() -> None:
        for url, ok in (
            ("ws://rt.example/ws", False),
            ("http://rt.example/ws", False),
            ("ws://localhost:8080/ws", True),
            ("ws://127.0.0.1/ws", True),
            ("wss://rt.example/ws", True),
        ):
            urls: list[str] = []

            async def get_ticket(url: str = url) -> RealtimeTicket:
                return RealtimeTicket("tk", url)

            async def factory(u: str, urls: list[str] = urls) -> FakeSocket:
                urls.append(u)
                return FakeSocket()

            client = RealtimeClient(get_ticket, socket_factory=factory)
            client.subscribe(lambda m: None)
            await settle()
            if ok:
                assert urls and client.status != "error", url
            else:
                assert not urls and client.status == "error", url
                assert client.error is not None and client.error.code == "insecure_url"
            await client.close()

    asyncio.run(scenario())


def test_ticket_is_redacted_from_socket_factory_errors() -> None:
    async def scenario() -> None:
        async def get_ticket() -> RealtimeTicket:
            return RealtimeTicket("sec ret/1", "wss://rt.example/ws")

        async def factory(url: str) -> FakeSocket:
            raise RealtimeError(f"invalid uri {url} (ticket=sec%20ret%2F1)", "bad_uri")

        client = RealtimeClient(get_ticket, socket_factory=factory)
        client.subscribe(lambda m: None)
        await settle()
        assert client.status == "error" and client.error is not None
        assert "sec" not in client.error.message and "ret" not in client.error.message.replace("[redacted]", "")
        assert "ticket=[redacted]" in client.error.message
        await client.close()

    asyncio.run(scenario())


def test_events_without_string_event_id_are_not_deduped() -> None:
    async def scenario() -> None:
        h = Harness()
        got: list[int] = []
        sub = h.client.subscribe(lambda m: got.append(m["sequence"]))
        await settle()
        sock = h.sockets[0]
        sock.push({"type": "ready", "latestSequence": 0, "heartbeatSeconds": 30})
        for seq in (1, 2, 3):
            sock.push({"type": "event", "sequence": seq, "subscriptionId": sub.id, "event": {}})
        await settle()
        assert got == [1, 2, 3]
        await h.client.close()

    asyncio.run(scenario())


def test_zero_heartbeat_does_not_make_a_tight_ping_loop() -> None:
    async def scenario() -> None:
        h = Harness()
        h.client.subscribe(lambda m: None)
        await settle()
        sock = h.sockets[0]
        sock.push({"type": "ready", "latestSequence": 0, "heartbeatSeconds": 0})
        await settle()
        assert not [f for f in sock.sent if f.get("type") == "ping"]
        assert h.client._heartbeat_seconds >= 0.05
        await h.client.close()

    asyncio.run(scenario())


def test_slow_handler_does_not_block_pong_handling() -> None:
    async def scenario() -> None:
        h = Harness()
        release = asyncio.Event()
        got: list[int] = []

        async def slow(m: dict[str, Any]) -> None:
            await release.wait()
            got.append(m["sequence"])

        sub = h.client.subscribe(slow)
        await settle()
        sock = h.sockets[0]
        sock.push({"type": "ready", "latestSequence": 0, "heartbeatSeconds": 30})
        sock.push(event_frame(1, sub.id, "e1"))
        sock.push(event_frame(2, sub.id, "e2"))
        await settle()
        h.client._pending_pings = 2
        sock.push({"type": "pong"})
        await settle()
        assert h.client._pending_pings == 0  # read loop still serviced the pong
        release.set()
        await settle()
        assert got == [1, 2]  # in order
        await h.client.close()

    asyncio.run(scenario())
