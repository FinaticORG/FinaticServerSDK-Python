from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any

import aiohttp
import pytest

from finatic_server_python import SDK_HEADER_VALUE, SDK_VERSION
from src.config import SdkConfig
from src.FinaticServerCore import FinaticServer
from src.utils.retry import backoff_delay, is_retryable_request, parse_retry_after
from src.v1 import V1Client


class Resp:
    def __init__(
        self, status: int, payload: Any = None, headers: dict | None = None
    ) -> None:
        self.status = status
        self.data = json.dumps(payload if payload is not None else {}).encode()
        self.headers = headers or {}

    async def read(self) -> bytes:
        return self.data


class ScriptedApiClient:
    """Returns (or raises) the scripted outcomes in order."""

    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    async def call_api(self, method, url, header_params=None, body=None):
        self.calls.append({"method": method, "url": url, "headers": header_params})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def make_client(outcomes: list[Any], max_retries: int = 3):
    api = ScriptedApiClient(outcomes)
    client = V1Client(
        api_client=api,  # type: ignore[arg-type]
        config=type("C", (), {"host": "https://api.example"})(),  # type: ignore[arg-type]
        api_key="fntc_test",
        max_retries=max_retries,
    )
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    client._sleep = fake_sleep  # type: ignore[method-assign]
    return client, api, sleeps


OK = {"data": [{"id": 1}], "errors": [], "warnings": []}


def test_sdk_header_value_and_on_every_request() -> None:
    assert SDK_HEADER_VALUE == f"finatic-server-python/{SDK_VERSION}"
    client, api, _ = make_client([Resp(200, OK), Resp(200, OK)])
    asyncio.run(client.init_session())
    asyncio.run(client.list_accounts())
    for call in api.calls:
        assert call["headers"]["X-Finatic-SDK"] == SDK_HEADER_VALUE
        assert call["headers"]["X-API-Key"] == "fntc_test"
        assert "X-Finatic-Environment" in call["headers"]


def test_config_max_retries_reaches_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINATIC_MAX_RETRIES", "5")
    assert SdkConfig().max_retries == 5
    server = FinaticServer("fntc_test", {"max_retries": 0})
    assert server.v1.max_retries == 0


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_get_retries_retryable_status(status: int) -> None:
    client, api, sleeps = make_client([Resp(status), Resp(status), Resp(200, OK)])
    result = asyncio.run(client.get_account("acct"))
    assert result["data"] == [{"id": 1}]
    assert len(api.calls) == 3 and len(sleeps) == 2


def test_get_gives_up_after_max_retries() -> None:
    client, api, sleeps = make_client([Resp(503)] * 4)
    result = asyncio.run(client.get_account("acct"))
    assert result["errors"]
    assert len(api.calls) == 4 and len(sleeps) == 3


def test_non_retryable_status_is_not_retried() -> None:
    client, api, _ = make_client([Resp(500, {"errors": [{"code": "INTERNAL"}]})])
    asyncio.run(client.get_account("acct"))
    assert len(api.calls) == 1


def test_connection_errors_and_timeouts_retry_for_get() -> None:
    client, api, sleeps = make_client(
        [aiohttp.ClientConnectionError("reset"), asyncio.TimeoutError(), Resp(200, OK)]
    )
    asyncio.run(client.get_account("acct"))
    assert len(api.calls) == 3 and len(sleeps) == 2


def test_connection_error_raises_when_exhausted() -> None:
    client, _, _ = make_client([aiohttp.ClientConnectionError("x")] * 2, max_retries=1)
    with pytest.raises(aiohttp.ClientConnectionError):
        asyncio.run(client.get_account("acct"))


def test_write_without_idempotency_key_is_never_retried() -> None:
    client, api, _ = make_client([Resp(503), Resp(200, OK)])
    asyncio.run(client.revoke_account_grant("grant"))
    assert len(api.calls) == 1
    client, api, _ = make_client([aiohttp.ClientConnectionError("x"), Resp(200, OK)])
    with pytest.raises(aiohttp.ClientConnectionError):
        asyncio.run(client.revoke_account_grant("grant"))
    assert len(api.calls) == 1


def test_write_with_idempotency_key_is_retried() -> None:
    client, api, _ = make_client([Resp(502), Resp(200, OK)])
    client.session_id = "sess"
    asyncio.run(client.cancel_account_order("acct", "ord", idempotency_key="idem-1"))
    assert len(api.calls) == 2
    assert all(c["headers"]["Idempotency-Key"] == "idem-1" for c in api.calls)


def test_retry_after_seconds_and_date_are_honored() -> None:
    client, _, sleeps = make_client(
        [Resp(429, headers={"Retry-After": "7"}), Resp(200, OK)]
    )
    asyncio.run(client.get_account("acct"))
    assert sleeps == [7.0]
    when = datetime.now(timezone.utc) + timedelta(seconds=20)
    assert 15 <= (parse_retry_after(format_datetime(when, usegmt=True)) or 0) <= 21
    assert parse_retry_after("garbage") is None
    assert parse_retry_after(None) is None


def test_retry_after_over_cap_returns_response() -> None:
    client, api, sleeps = make_client([Resp(429, headers={"Retry-After": "120"})])
    result = asyncio.run(client.get_account("acct"))
    assert result["errors"] and len(api.calls) == 1 and sleeps == []


def test_max_retries_zero_disables() -> None:
    client, api, _ = make_client([Resp(503)], max_retries=0)
    asyncio.run(client.get_account("acct"))
    assert len(api.calls) == 1


def test_policy_helpers() -> None:
    assert is_retryable_request("get", {})
    assert not is_retryable_request("POST", {})
    assert not is_retryable_request("POST", {"Idempotency-Key": "  "})
    assert is_retryable_request("DELETE", {"idempotency-key": "k"})
    for attempt in range(10):
        assert 0 <= backoff_delay(attempt) <= 8.0


def test_iterate_order_fills_follows_next_offset() -> None:
    pages = [
        Resp(200, {"data": [1, 2], "meta": {"has_more": True, "next_offset": 2}}),
        Resp(200, {"data": [3], "meta": {"has_more": False, "next_offset": None}}),
    ]
    client, api, _ = make_client(pages)

    async def collect() -> list[Any]:
        return [f async for f in client.iterate_order_fills("a", "o", limit=2)]

    assert asyncio.run(collect()) == [1, 2, 3]
    assert "offset" not in api.calls[0]["url"] and "limit=2" in api.calls[0]["url"]
    assert "offset=2" in api.calls[1]["url"]


def test_iterate_order_fills_raises_on_error_and_stops_on_stuck_offset() -> None:
    client, _, _ = make_client([Resp(400, {"errors": [{"code": "VALIDATION"}]})])

    async def collect() -> list[Any]:
        return [f async for f in client.iterate_order_fills("a", "o")]

    with pytest.raises(ValueError, match="Listing fills failed: VALIDATION"):
        asyncio.run(collect())
    client, _, _ = make_client(
        [Resp(200, {"data": [1], "meta": {"has_more": True, "next_offset": 0}})]
    )
    assert asyncio.run(collect()) == [1]


def test_resource_iterators_use_page_tokens() -> None:
    pages = [
        Resp(200, {"data": [1], "meta": {"has_more": True, "next_page_token": "t1"}}),
        Resp(200, {"data": [2], "meta": {"has_more": False}}),
    ]
    client, api, _ = make_client(pages)

    async def collect() -> list[Any]:
        return [o async for o in client.iterate_orders("acct")]

    assert asyncio.run(collect()) == [1, 2]
    assert "/accounts/acct/orders" in api.calls[0]["url"]
    assert "pageToken=t1" in api.calls[1]["url"]
    for name, resource in (
        ("iterate_positions", "positions"),
        ("iterate_balances", "balances"),
        ("iterate_transactions", "transactions"),
    ):
        client, api, _ = make_client([Resp(200, {"data": [], "meta": {}})])

        async def drain(n: str = name) -> None:
            async for _ in getattr(client, n)("acct"):
                pass

        asyncio.run(drain())
        assert f"/accounts/acct/{resource}" in api.calls[0]["url"]


def test_field_from_details_errors_loc() -> None:
    from src.utils.error_handling import ApiError

    error = ApiError.from_error(
        {
            "type": "VALIDATION",
            "code": "VALIDATION_ERROR",
            "message": "Invalid order payload for broker: assetType: Field required",
            "status": 422,
            "details": {"errors": [{"type": "missing", "loc": ["assetType"]}]},
        },
        trace_id="t1",
    )
    assert error.field == "assetType"
    assert error.trace_id == "t1"
    assert error.status == 422
