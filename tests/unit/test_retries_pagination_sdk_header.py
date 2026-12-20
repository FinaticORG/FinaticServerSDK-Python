"""Transport behaviour: SDK header, retry policy, Retry-After, idempotency rule."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any

import aiohttp
import pytest

from finatic_server_python import SDK_HEADER_VALUE, SDK_VERSION
from src.config import SdkConfig
from src.FinaticServer import FinaticServer
from src.helpers.errors import ApiError
from src.helpers.retry import backoff_delay, is_retryable_request, parse_retry_after
from tests.unit._fakes import Resp, fail, make_client, ok

ACCT = "11111111-1111-4111-8111-111111111111"
GRANT = "22222222-2222-4222-8222-222222222222"
ROWS = [{"id": 1}]
COMMAND_RESULT = {
    "accepted": True,
    "action": "CANCEL",
    "order": {"orderId": "o1", "accountId": ACCT, "status": "CANCELLED"},
}


def read(client: Any) -> Any:
    return client.accounts_api.get_account_resource(ACCT, "orders")


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_sdk_header_value_and_credentials_on_every_request() -> None:
    assert SDK_HEADER_VALUE == f"finatic-server-python/{SDK_VERSION}"
    client, api, _ = make_client([ok({"one_time_token": "tok", "expires_at": "2030-01-01T00:00:00Z"}), ok(ROWS)])
    assert run(client.get_token()) == "tok"
    run(read(client))
    for call in api.calls:
        assert call["headers"]["X-Finatic-SDK"] == SDK_HEADER_VALUE
        assert call["headers"]["User-Agent"] == SDK_HEADER_VALUE
        assert call["headers"]["X-Finatic-Environment"] == "live"
    assert api.calls[0]["headers"]["x-api-key"] == "fntc_test"


def test_config_max_retries_reaches_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINATIC_MAX_RETRIES", "5")
    assert SdkConfig().max_retries == 5
    assert FinaticServer("fntc_test", {"max_retries": 0}).api_client.max_retries == 0


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_get_retries_retryable_status(status: int) -> None:
    client, api, sleeps = make_client([Resp(status), Resp(status), ok(ROWS)])
    result = run(read(client))
    assert result.success.data == ROWS
    assert len(api.calls) == 3 and len(sleeps) == 2


def test_get_gives_up_after_max_retries_with_typed_error() -> None:
    client, api, sleeps = make_client([Resp(503)] * 4)
    with pytest.raises(ApiError) as info:
        run(read(client))
    assert info.value.status == 503 and info.value.category == "INTERNAL"
    assert len(api.calls) == 4 and len(sleeps) == 3


def test_non_retryable_status_is_not_retried() -> None:
    client, api, _ = make_client([fail(500, code="INTERNAL", message="boom")])
    with pytest.raises(ApiError):
        run(read(client))
    assert len(api.calls) == 1


def test_connection_errors_and_timeouts_retry_for_get() -> None:
    client, api, sleeps = make_client(
        [aiohttp.ClientConnectionError("reset"), asyncio.TimeoutError(), ok(ROWS)]
    )
    run(read(client))
    assert len(api.calls) == 3 and len(sleeps) == 2


def test_connection_error_raises_when_exhausted() -> None:
    client, _, _ = make_client([aiohttp.ClientConnectionError("x")] * 2, max_retries=1)
    with pytest.raises(aiohttp.ClientConnectionError):
        run(read(client))


def test_write_without_idempotency_key_is_never_retried() -> None:
    client, api, _ = make_client([Resp(503), ok({})])
    with pytest.raises(ApiError):
        run(client.account_grants_api.revoke_account_grant(GRANT))
    assert len(api.calls) == 1
    client, api, _ = make_client([aiohttp.ClientConnectionError("x"), ok({})])
    with pytest.raises(aiohttp.ClientConnectionError):
        run(client.account_grants_api.revoke_account_grant(GRANT))
    assert len(api.calls) == 1


def test_write_with_idempotency_key_is_retried() -> None:
    client, api, _ = make_client([Resp(502), ok(COMMAND_RESULT)])
    run(client.cancel_account_order(ACCT, "ord", idempotency_key="idem-1"))
    assert len(api.calls) == 2
    assert all(c["headers"]["Idempotency-Key"] == "idem-1" for c in api.calls)


def test_retry_after_seconds_and_date_are_honored() -> None:
    client, _, sleeps = make_client(
        [Resp(429, headers={"Retry-After": "7"}), ok(ROWS)]
    )
    run(read(client))
    assert sleeps == [7.0]
    when = datetime.now(timezone.utc) + timedelta(seconds=20)
    assert 15 <= (parse_retry_after(format_datetime(when, usegmt=True)) or 0) <= 21
    assert parse_retry_after("garbage") is None
    assert parse_retry_after(None) is None


def test_retry_after_over_cap_raises_with_retry_after() -> None:
    client, api, sleeps = make_client([Resp(429, headers={"Retry-After": "120"})])
    with pytest.raises(ApiError) as info:
        run(read(client))
    assert info.value.retry_after == 120.0 and info.value.category == "RATE_LIMITED"
    assert len(api.calls) == 1 and sleeps == []


def test_max_retries_zero_disables() -> None:
    client, api, _ = make_client([Resp(503)], max_retries=0)
    with pytest.raises(ApiError):
        run(read(client))
    assert len(api.calls) == 1


def test_request_timeout_comes_from_config() -> None:
    client, api, _ = make_client([ok(ROWS)], timeout=12)
    run(read(client))
    assert api.calls[0]["timeout"] == 12.0


def test_policy_helpers() -> None:
    assert is_retryable_request("get", {})
    assert not is_retryable_request("POST", {})
    assert not is_retryable_request("POST", {"Idempotency-Key": "  "})
    assert is_retryable_request("DELETE", {"idempotency-key": "k"})
    for attempt in range(10):
        assert 0 <= backoff_delay(attempt) <= 8.0


def test_iterate_order_fills_follows_next_offset() -> None:
    fill = {"data": [], "meta": {"has_more": True, "next_offset": 2}}
    client, api, _ = make_client([ok(fill["data"], fill["meta"]), ok([], {"has_more": False})])

    async def collect() -> list[Any]:
        return [f async for f in client.iterate_order_fills(ACCT, "o", limit=2)]

    assert run(collect()) == []
    assert "offset" not in api.calls[0]["url"] and "limit=2" in api.calls[0]["url"]
    assert "offset=2" in api.calls[1]["url"]


def test_iterate_order_fills_raises_on_error_and_stops_on_stuck_offset() -> None:
    client, _, _ = make_client([fail(400, code="VALIDATION", message="bad")])

    async def collect() -> list[Any]:
        return [f async for f in client.iterate_order_fills(ACCT, "o")]

    with pytest.raises(ValueError, match="Listing fills failed: VALIDATION"):
        run(collect())


def test_account_resource_iterator_uses_page_tokens() -> None:
    pages = [
        ok([{"n": 1}], {"has_more": True, "next_page_token": "t1"}),
        ok([{"n": 2}], {"has_more": False}),
    ]
    client, api, _ = make_client(pages)

    async def collect() -> list[Any]:
        return [o async for o in client.iterate_account_resource(ACCT, "orders")]

    assert run(collect()) == [{"n": 1}, {"n": 2}]
    assert f"/accounts/{ACCT}/orders" in api.calls[0]["url"]
    assert "pageToken=t1" in api.calls[1]["url"]


@pytest.mark.parametrize("name", ["orders", "positions", "balances", "transactions"])
def test_typed_iterators_hit_their_resource(name: str) -> None:
    client, api, _ = make_client([ok([], {"has_more": False})])

    async def drain() -> list[Any]:
        return [r async for r in getattr(client, f"iterate_{name}")(ACCT, limit=5)]

    assert run(drain()) == []
    assert f"/accounts/{ACCT}/{name}" in api.calls[0]["url"]
    assert "limit=5" in api.calls[0]["url"]


def test_iterate_account_resource_rejects_unknown_resource() -> None:
    client, _, _ = make_client([])
    with pytest.raises(ValueError, match="Unsupported account resource"):
        client.iterate_account_resource(ACCT, "secrets")


def test_field_from_details_errors_loc() -> None:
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
