"""Helper-layer contract: typed errors, generic pagination, idempotency retries."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from src.utils.error_handling import ApiError, extract_error_field
from src.utils.pagination import paginate
from tests.unit.test_retries_pagination_sdk_header import Resp, make_client


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# -- errors -------------------------------------------------------------------


def test_envelope_error_exposes_fields() -> None:
    client, _, _ = make_client(
        [
            Resp(
                400,
                {
                    "error": {
                        "type": "validation_error",
                        "code": "INVALID_ORDER",
                        "message": "bad qty",
                        "details": {"field": "order.quantity"},
                    },
                    "trace_id": "tr_1",
                },
            )
        ]
    )
    response = run(client.get_account("a"))
    err = ApiError.from_envelope(response)
    assert err is not None
    assert (err.status, err.code, err.field, err.trace_id) == (
        400,
        "INVALID_ORDER",
        "order.quantity",
        "tr_1",
    )
    assert err.details == {"field": "order.quantity"}
    assert "bad qty" in err.message
    assert isinstance(err, ValueError)


def test_field_extraction_order() -> None:
    assert extract_error_field({"field": "a", "details": {"field": "b"}}) == "a"
    assert extract_error_field({"details": {"field": "b"}}) == "b"
    assert extract_error_field({"fields": [{"path": "c"}]}) == "c"
    assert (
        extract_error_field({"detail": [{"loc": ["body", "order", 0]}]})
        == "body.order.0"
    )
    assert extract_error_field({"message": "x"}) is None


def test_fastapi_422_detail_field_and_non_json_body() -> None:
    client, _, _ = make_client(
        [Resp(422, {"detail": [{"loc": ["body", "qty"], "msg": "bad"}]})], max_retries=0
    )
    err = ApiError.from_envelope(run(client.get_account("a")))
    assert err is not None and err.status == 422 and err.field == "body.qty"

    class Html(Resp):
        def __init__(self) -> None:
            self.status = 502
            self.data = b"<html>Bad Gateway</html>"
            self.headers = {}

    client, _, _ = make_client([Html()], max_retries=0)
    err = ApiError.from_envelope(run(client.get_account("a")))
    assert err is not None and err.status == 502 and "Bad Gateway" in err.message
    assert not err.field


# -- pagination ---------------------------------------------------------------


def _page(rows: list[Any], **meta: Any) -> dict[str, Any]:
    return {"data": rows, "meta": meta, "errors": []}


def test_paginate_token_mode_and_laziness() -> None:
    calls: list[Any] = []
    pages = [
        _page([1, 2], has_more=True, next_page_token="t1"),
        _page([3], has_more=False),
    ]

    async def fetch(token: Any) -> Any:
        calls.append(token)
        return pages[len(calls) - 1]

    async def first() -> Any:
        async for row in paginate(fetch):
            return row

    assert run(first()) == 1 and calls == [None]  # second page not fetched yet
    calls.clear()

    async def collect() -> list[Any]:
        return [r async for r in paginate(fetch)]

    assert run(collect()) == [1, 2, 3] and calls == [None, "t1"]


def test_paginate_offset_mode_and_stuck_offset() -> None:
    seen: list[Any] = []
    pages = [
        _page([1], has_more=True, next_offset=1),
        _page([2], has_more=True, next_offset=1),
    ]

    async def fetch(offset: Any) -> Any:
        seen.append(offset)
        return pages[len(seen) - 1]

    async def collect() -> list[Any]:
        return [r async for r in paginate(fetch, mode="offset")]

    assert run(collect()) == [1, 2] and seen == [0, 1]


def test_paginate_stops_on_repeated_token_and_raises_mid_way() -> None:
    n = 0

    async def loop(token: Any) -> Any:
        return _page([token], has_more=True, next_page_token="same")

    async def collect(fetch: Any) -> list[Any]:
        return [r async for r in paginate(fetch)]

    assert run(collect(loop)) == [None, "same"]

    async def broken(token: Any) -> Any:
        nonlocal n
        n += 1
        if n == 1:
            return _page([1], has_more=True, next_page_token="t")
        return {
            "data": None,
            "errors": [{"code": "RATE_LIMITED", "status": 429, "message": "slow"}],
        }

    got: list[Any] = []

    async def drain() -> None:
        async for row in paginate(broken):
            got.append(row)

    with pytest.raises(ApiError) as info:
        run(drain())
    assert got == [1] and info.value.code == "RATE_LIMITED" and info.value.status == 429


def test_paginate_wraps_any_generated_list_call() -> None:
    pages = [
        Resp(200, {"data": [1], "meta": {"has_more": True, "next_page_token": "x"}}),
        Resp(200, {"data": [2], "meta": {"has_more": False}}),
    ]
    client, api, _ = make_client(pages)

    async def collect() -> list[Any]:
        return [
            r async for r in paginate(lambda t: client.list_orders("a", page_token=t))
        ]

    assert run(collect()) == [1, 2] and "pageToken=x" in api.calls[1]["url"]


# -- idempotency ----------------------------------------------------------------


def test_order_idempotency_header_required_and_retried_on_503() -> None:
    client, api, sleeps = make_client([Resp(503), Resp(200, {"data": {"ok": True}})])
    run(client.create_account_order("a", {"symbol": "X"}, idempotency_key="key-1"))
    assert len(api.calls) == 2 and len(sleeps) == 1
    assert all(c["headers"]["Idempotency-Key"] == "key-1" for c in api.calls)
    with pytest.raises(ValueError):
        run(client.cancel_account_order("a", "o", idempotency_key=""))
    for call in (client.modify_account_order("a", "o", {"x": 1}, idempotency_key=""),):
        with pytest.raises(ValueError):
            run(call)
