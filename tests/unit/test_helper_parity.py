"""Helper-layer contract: typed errors, generic pagination, idempotency retries."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from finatic_server_python.helpers.envelope import PagedList
from finatic_server_python.helpers.errors import ApiError, extract_error_field
from finatic_server_python.helpers.pagination import paginate
from tests.unit._fakes import Resp, fail, make_client, ok

ACCT = "11111111-1111-4111-8111-111111111111"


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# -- errors -------------------------------------------------------------------


def get_resource(client: Any) -> Any:
    return client.orders.list(ACCT)


def test_envelope_error_exposes_fields() -> None:
    client, _, _ = make_client(
        [
            fail(
                400,
                type="validation_error",
                code="INVALID_ORDER",
                message="bad qty",
                details={"field": "order.quantity"},
            )
        ]
    )
    with pytest.raises(ApiError) as info:
        run(get_resource(client))
    err = info.value
    assert (err.status, err.code, err.field, err.trace_id) == (
        400,
        "INVALID_ORDER",
        "order.quantity",
        "tr_1",
    )
    assert err.category == "VALIDATION"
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
    with pytest.raises(ApiError) as info:
        run(get_resource(client))
    assert info.value.status == 422 and info.value.field == "body.qty"

    class Html(Resp):
        def __init__(self) -> None:
            super().__init__(502)
            self.data = b"<html>Bad Gateway</html>"

    client, _, _ = make_client([Html()], max_retries=0)
    with pytest.raises(ApiError) as info:
        run(get_resource(client))
    err = info.value
    assert err.status == 502 and "Bad Gateway" in err.message and not err.field


# -- pagination ---------------------------------------------------------------


def _page(rows: list[Any], **meta: Any) -> PagedList[Any]:
    return PagedList(rows, meta)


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

    with pytest.raises(ApiError, match="next_offset"):
        run(collect())
    assert seen == [0, 1]


def test_paginate_raises_when_has_more_without_a_cursor() -> None:
    async def no_token(token: Any) -> Any:
        return _page([1], has_more=True)

    async def empty_token(token: Any) -> Any:
        return _page([1], has_more=True, next_page_token="")

    async def drain(fetch: Any) -> None:
        async for _ in paginate(fetch, label="orders"):
            pass

    for fetch in (no_token, empty_token):
        with pytest.raises(ApiError, match="Listing orders failed.*next_page_token"):
            run(drain(fetch))


def test_paginate_raises_when_page_data_is_not_a_list() -> None:
    async def bad(token: Any) -> Any:
        return {"rows": []}

    async def drain() -> None:
        async for _ in paginate(bad):
            pass

    with pytest.raises(ApiError, match="not a list"):
        run(drain())


def test_paginate_raises_on_repeated_token_and_raises_mid_way() -> None:
    n = 0

    async def loop(token: Any) -> Any:
        return _page([token], has_more=True, next_page_token="same")

    async def collect(fetch: Any) -> list[Any]:
        return [r async for r in paginate(fetch)]

    with pytest.raises(ApiError, match="repeated"):
        run(collect(loop))

    async def broken(token: Any) -> Any:
        nonlocal n
        n += 1
        if n == 1:
            return _page([1], has_more=True, next_page_token="t")
        raise ApiError("slow", 429, code="RATE_LIMITED")

    got: list[Any] = []

    async def drain() -> None:
        async for row in paginate(broken):
            got.append(row)

    with pytest.raises(ApiError) as info:
        run(drain())
    assert got == [1] and info.value.code == "RATE_LIMITED" and info.value.status == 429


def test_paginate_wraps_any_generated_list_call() -> None:
    pages = [
        ok([{"accountId": "a", "orderId": "o1", "status": "NEW"}], {"limit": 50, "has_more": True, "next_page_token": "x"}),
        ok([{"accountId": "a", "orderId": "o2", "status": "NEW"}], {"limit": 50, "has_more": False}),
    ]
    client, api, _ = make_client(pages)

    async def collect() -> list[Any]:
        return [
            r.order_id
            async for r in client.paginate(
                lambda t: client.orders.list(ACCT, page_token=t)
            )
        ]

    assert run(collect()) == ["o1", "o2"]
    assert "pageToken=x" in api.calls[1]["url"]


# -- idempotency ----------------------------------------------------------------


def test_order_idempotency_header_required_and_retried_on_503() -> None:
    result = {
        "accepted": True,
        "action": "PLACE",
        "order": {"orderId": "o1", "accountId": ACCT, "status": "NEW"},
    }
    client, api, sleeps = make_client([Resp(503), ok(result)])
    run(client.create_account_order(ACCT, {"symbol": "X"}, idempotency_key="key-1"))
    assert len(api.calls) == 2 and len(sleeps) == 1
    assert all(c["headers"]["Idempotency-Key"] == "key-1" for c in api.calls)
    with pytest.raises(ValueError):
        run(client.cancel_account_order(ACCT, "o", idempotency_key=""))
    with pytest.raises(ValueError):
        run(client.modify_account_order(ACCT, "o", {"x": 1}, idempotency_key=""))


def test_event_contract_order_preparation_matches_node() -> None:
    from finatic_server_python.helpers.orders import (
        EventContractOrderValidationError,
        prepare_event_contract_order,
    )

    got = prepare_event_contract_order(
        {"assetType": "event_contract", "positionEffect": " Open "}
    )
    assert got == {"assetType": "event_contract", "positionEffect": "open"}
    got = prepare_event_contract_order({"asset_type": "EVENT_CONTRACT" , "position_effect": "close"})
    assert got["asset_type"] == "event_contract"
    other = {"assetType": "equity"}
    assert prepare_event_contract_order(other) == other
    with pytest.raises(EventContractOrderValidationError):
        prepare_event_contract_order({"assetType": "event_contract"})

    # create applies it before any request; modify does not.
    client, api, _ = make_client([])
    with pytest.raises(EventContractOrderValidationError):
        run(
            client.create_account_order(
                ACCT, {"assetType": "EVENT_CONTRACT"}, idempotency_key="k"
            )
        )
    assert api.calls == []


def test_page_meta_reads_list_results_and_plain_pages() -> None:
    from finatic_server_python import PagedList, page_meta

    rows = PagedList([1], {"limit": 50, "has_more": True, "next_page_token": "t"})
    assert page_meta(rows)["next_page_token"] == "t" and rows == [1]
    assert page_meta([1]) == {} and page_meta(None) == {}
    assert page_meta({"data": [], "meta": {"has_more": False}}) == {"has_more": False}


def test_unwrap_returns_data_and_raises_on_error() -> None:
    from finatic_server_python.helpers.envelope import unwrap

    assert unwrap({"success": {"data": [1], "meta": {"has_more": False}}}) == ([1], {"has_more": False}, [])
    assert unwrap({"success": {"data": 1}, "warning": ["w"]}) == (1, {}, ["w"])
    assert unwrap([1, 2]) == ([1, 2], {}, [])
    with pytest.raises(ApiError) as info:
        unwrap({"error": {"code": "X", "message": "m"}, "trace_id": "t1"})
    assert info.value.code == "X" and info.value.trace_id == "t1" and info.value.status_code == 200
    with pytest.raises(ApiError) as neither:  # neither success nor error is a failure, never None
        unwrap({"success": None, "trace_id": "t2"})
    assert neither.value.trace_id == "t2" and neither.value.status_code == 200


def test_result_warnings_follow_the_result() -> None:
    from finatic_server_python import PagedList, result_warnings
    from finatic_server_python.helpers.envelope import attach_warnings

    rows = PagedList([1], {})
    attach_warnings(rows, ["careful"])
    assert result_warnings(rows) == ["careful"]
    assert result_warnings(PagedList([1], {})) == [] and result_warnings(None) == []


def test_portal_url_keeps_blank_params_and_hides_secret_in_errors() -> None:
    from finatic_server_python.helpers.portal import append_kind_to_url, build_portal_url

    url = build_portal_url("https://connect.example/p?token=abc&flag=", kind="broker")
    assert "flag=" in url and "type=broker" in url
    assert "flag=" in append_kind_to_url("https://x.example/?flag=", "exchange")
    with pytest.raises(ValueError) as info:
        build_portal_url("secret-token-123")
    assert "secret-token-123" not in str(info.value)
    with pytest.raises(Exception):
        append_kind_to_url("http://[bad", "broker")


def test_status_outranks_provider_message_heuristic() -> None:
    from finatic_server_python.helpers.errors import normalize_error

    assert normalize_error({"message": "Broker account not found"}, 404)["category"] == "NOT_FOUND"
    assert normalize_error({"message": "broker rejected the field"}, 422)["category"] == "VALIDATION"
    assert normalize_error({"message": "provider is down"}, 502)["category"] == "PROVIDER_ERROR"
    assert normalize_error({"message": "broker timeout"}, None)["category"] == "PROVIDER_ERROR"
    assert normalize_error({"message": "please reauthorize"}, 401)["category"] == "REAUTH_REQUIRED"
