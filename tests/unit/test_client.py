"""The flat client: generated readers + session / portal / order / risk helpers."""

from __future__ import annotations

import asyncio
import inspect
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from finatic_server_python.FinaticServer import FinaticServer
from finatic_server_python.helpers.errors import ApiError, FeatureNotSupportedError
from tests.unit._fakes import Resp, fail, make_client, ok

ACCT = "11111111-1111-4111-8111-111111111111"
USER = "44444444-4444-4444-8444-444444444444"
EXPIRES = "2030-01-01T00:00:00Z"
TOKEN = {"one_time_token": "tok-1", "expires_at": EXPIRES}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def session_data(**overrides: Any) -> dict[str, Any]:
    data = {
        "session_id": "sess-1",
        "company_id": "co-1",
        "status": "active",
        "user_id": USER,
        "expires_at": EXPIRES,
    }
    data.update(overrides)
    return data


# -- surface ------------------------------------------------------------------


def test_generated_groups_are_exposed_and_share_one_transport() -> None:
    client = FinaticServer("fntc_test")
    groups = {
        name: getattr(client, name)
        for name in (
            "accounts",
            "account_grants",
            "balances",
            "orders",
            "fills",
            "positions",
            "transactions",
            "holdings",
            "analytics",
            "portfolio",
            "integrations",
            "session",
            "sessions",
            "users",
            "webhooks",
        )
    }
    assert all(g.api_client is client.api_client for g in groups.values())
    # The old *_api readers are gone; `realtime` stays the socket helper.
    assert not any(hasattr(client, n) for n in ("accounts_api", "session_api", "realtime_api"))
    assert inspect.ismethod(client.realtime)
    # Analytics + holdings come from generation (no hand wrapper to drift).
    for group, name in (
        ("portfolio", "behavior"),
        ("portfolio", "risk_adjusted"),
        ("portfolio", "concentration"),
        ("holdings", "list"),
        ("holdings", "changes"),
        ("analytics", "risk_adjusted"),
    ):
        assert inspect.iscoroutinefunction(getattr(groups[group], name))


def test_removed_mt_ingest_host_operations_are_gone() -> None:
    client = FinaticServer("fntc_test")
    assert not hasattr(client, "company_api")
    assert not any("mt_ingest" in n for n in dir(client))
    with pytest.raises(ImportError):
        __import__("finatic_server_python.openapi.api.company_api")


def test_flat_client_has_no_v1_facade() -> None:
    client = FinaticServer("fntc_test")
    assert not hasattr(client, "v1")
    for name in ("start_session", "get_token", "get_portal_url", "realtime"):
        assert hasattr(client, name)
    assert inspect.iscoroutinefunction(FinaticServer.init)


def test_invalid_environment_is_rejected() -> None:
    with pytest.raises(ValueError):
        FinaticServer("fntc_test", {"environment": "staging"})
    client = FinaticServer("fntc_test")
    with pytest.raises(ValueError):
        client.set_environment("nope")  # type: ignore[arg-type]
    client.set_environment("sandbox")
    assert client.environment() == "sandbox"


# -- session -------------------------------------------------------------------


def test_start_session_preserves_authoritative_active_identity() -> None:
    client, api, _ = make_client([ok(TOKEN), ok(session_data())])
    result = run(client.start_session(user_id=USER))
    assert result == {
        "success": True,
        "session_id": "sess-1",
        "company_id": "co-1",
        "error": None,
        "status": "active",
        "user_id": USER,
        "provided_user_id_rejected": False,
        "portal_connection_management_pending": False,
        "authenticated": True,
    }
    assert client.get_session_id() == "sess-1" and client.get_user_id() == USER
    assert client.get_company_id() == "co-1" and client.is_authed()
    assert api.calls[0]["url"].endswith("/api/v1/session/init")
    start = api.calls[1]
    assert start["url"].endswith("/api/v1/session/start")
    assert start["headers"]["One-Time-Token"] == "tok-1"
    assert start["body"] == {"user_id": USER}
    # The session id authenticates later calls.
    client2, api2, _ = make_client([ok([])])
    client2.session_id = "sess-1"
    run(client2.orders.list(ACCT))
    assert api2.calls[0]["headers"]["x-session-id"] == "sess-1"


def test_portal_only_session_is_not_authenticated_and_clears_identity() -> None:
    client, _, _ = make_client(
        [ok(TOKEN), ok(session_data()), ok(TOKEN), ok(session_data(status="pending", user_id=None))]
    )
    assert run(client.start_session(user_id=USER))["authenticated"] is True
    result = run(client.start_session())
    assert result["authenticated"] is False and result["status"] == "pending"
    assert client.get_user_id() is None and client.is_authed() is False


def test_supplied_token_skips_init_and_failures_use_normalized_shape() -> None:
    client, api, _ = make_client([ok(session_data(status="pending", user_id=None))])
    result = run(client.start_session(one_time_token="given"))
    assert result["success"] and len(api.calls) == 1
    assert api.calls[0]["headers"]["One-Time-Token"] == "given"

    client, _, _ = make_client([fail(401, code="AUTH_ERROR", message="bad key")])
    result = run(client.start_session())
    assert result["success"] is False and "bad key" in str(result["error"])
    assert result["authenticated"] is False and result["session_id"] is None


def test_init_requires_requested_user_authentication(monkeypatch: pytest.MonkeyPatch) -> None:
    from finatic_server_python.helpers.session import failed_session_start

    result = {**failed_session_start(""), "success": True, "session_id": "s"}

    async def unauthenticated(self: Any, **_: Any) -> Any:
        return result

    monkeypatch.setattr(FinaticServer, "start_session", unauthenticated)
    with pytest.raises(ValueError, match="not authenticated"):
        run(FinaticServer.init("fntc_test", USER))

    async def failed(self: Any, **_: Any) -> Any:
        return failed_session_start("bad key")

    monkeypatch.setattr(FinaticServer, "start_session", failed)
    with pytest.raises(ValueError, match="bad key"):
        run(FinaticServer.init("fntc_test"))


def test_get_token_and_session_required_errors() -> None:
    client, _, _ = make_client([])
    with pytest.raises(ValueError, match="start_session"):
        run(client.get_portal_url())
    with pytest.raises(ValueError, match="start_session"):
        client.realtime()
    with pytest.raises(ValueError, match="start_session"):
        run(client.get_session_user())


# -- portal --------------------------------------------------------------------


def test_get_portal_url_appends_options_and_keeps_asset_alias() -> None:
    base = "https://app.finatic.dev/connect?token=secret"
    client, api, _ = make_client([ok({"portal_url": base})])
    client.session_id = "sess-1"
    url = run(
        client.get_portal_url(
            theme="dark",
            brokers=["alpaca"],
            kind="broker",
            asset_types=["equity"],
            capabilities=["orders"],
            stage=["production"],
            email="a@b.co",
            mode="dark",
        )
    )
    q = parse_qs(urlparse(url).query)
    assert q["token"] == ["secret"] and q["mode"] == ["dark"] and q["email"] == ["a@b.co"]
    assert q["theme"] == ["dark"] and q["type"] == ["broker"]
    assert api.calls[0]["url"].endswith("/api/v1/session/portal")
    assert api.calls[0]["headers"]["x-session-id"] == "sess-1"
    legacy = parse_qs(urlparse(url).query)
    client2, _, _ = make_client([ok({"portal_url": base})])
    client2.session_id = "s"
    canonical = parse_qs(
        urlparse(run(client2.get_portal_url(asset_classes=["equity"]))).query
    )
    assert any(k.startswith("asset") for k in legacy) and any(
        k.startswith("asset") for k in canonical
    )


def test_get_portal_url_rejects_bad_api_url() -> None:
    client, _, _ = make_client([ok({"portal_url": "not a url"})])
    client.session_id = "s"
    with pytest.raises(ValueError, match="Invalid portal URL"):
        run(client.get_portal_url())


# -- orders --------------------------------------------------------------------

ORDER_RESULT = {
    "accepted": True,
    "action": "PLACE",
    "order": {"orderId": "o1", "accountId": ACCT, "status": "NEW"},
}


@pytest.mark.parametrize(
    "given,wire",
    [("EQUITY", "equity"), ("OPTION", "equity_option"), ("crypto", "crypto"), ("weird", "weird")],
)
def test_order_commands_send_canonical_asset_type_and_idempotency_key(
    given: str, wire: str
) -> None:
    client, api, _ = make_client([ok(ORDER_RESULT)])
    order = {"symbol": "AAPL", "assetType": given}
    run(client.create_account_order(ACCT, order, idempotency_key="k1", broker="alpaca"))
    call = api.calls[0]
    assert call["method"] == "POST" and call["url"].endswith(f"/accounts/{ACCT}/orders")
    assert call["headers"]["Idempotency-Key"] == "k1"
    assert call["body"]["order"]["assetType"] == wire
    assert call["body"]["broker"] == "alpaca"
    assert order["assetType"] == given  # caller input untouched


def test_modify_and_cancel_use_the_documented_routes() -> None:
    client, api, _ = make_client([ok(ORDER_RESULT), ok(ORDER_RESULT)])
    run(client.modify_account_order(ACCT, "o1", {"quantity": 2}, idempotency_key="k"))
    run(client.cancel_account_order(ACCT, "o1", idempotency_key="k2"))
    assert api.calls[0]["method"] == "PATCH" and api.calls[0]["body"]["order"] == {"quantity": 2}
    assert api.calls[1]["method"] == "DELETE" and api.calls[1]["body"] is None
    assert api.calls[1]["url"].endswith(f"/accounts/{ACCT}/orders/o1")


def test_order_commands_require_idempotency_key() -> None:
    client, api, _ = make_client([])
    for key in ("", "  ", None):
        with pytest.raises(ValueError, match="idempotency_key"):
            run(client.create_account_order(ACCT, {"x": 1}, idempotency_key=key))  # type: ignore[arg-type]
    assert api.calls == []


# -- risk status ---------------------------------------------------------------


def test_risk_status_returns_the_state() -> None:
    client, _, _ = make_client(
        [
            ok(
                {
                    "accountId": ACCT,
                    "supportLevel": "supported",
                    "supportNotes": "",
                    "status": "unknown",
                    "tradingAllowed": None,
                    "restrictions": [],
                }
            )
        ]
    )
    result = run(client.get_account_risk_status(ACCT))
    assert result is not None


def test_risk_status_unsupported_raises_typed_error_other_errors_pass_through() -> None:
    client, _, _ = make_client(
        [
            fail(
                422,
                code="FEATURE_NOT_SUPPORTED",
                message="no risk status",
                details={"feature": "account_risk_status", "support_level": "unsupported", "notes": "n"},
            ),
            fail(404, code="ACCOUNT_NOT_FOUND", message="nope"),
        ]
    )
    with pytest.raises(FeatureNotSupportedError) as info:
        run(client.get_account_risk_status(ACCT))
    err = info.value
    assert isinstance(err, ApiError) and err.code == "FEATURE_NOT_SUPPORTED"
    assert (err.feature, err.support_level, err.notes) == ("account_risk_status", "unsupported", "n")
    assert err.account_id == ACCT and err.trace_id == "tr_1"
    with pytest.raises(ApiError) as other:
        run(client.get_account_risk_status(ACCT))
    assert not isinstance(other.value, FeatureNotSupportedError)
    assert other.value.category == "NOT_FOUND"


# -- realtime ------------------------------------------------------------------


def test_realtime_ticket_provider_uses_generated_ticket_route() -> None:
    client, api, _ = make_client(
        [ok({"ticket": "tk", "url": "wss://rt.example/ws", "expires_at": EXPIRES})]
    )
    client.session_id = "sess-1"
    realtime = client.realtime()
    assert client.realtime() is realtime
    ticket = run(client._fetch_realtime_ticket())
    assert (ticket.ticket, ticket.url) == ("tk", "wss://rt.example/ws")
    assert api.calls[0]["url"].endswith("/api/v1/realtime/ticket")


def test_error_envelope_in_a_200_raises_apierror() -> None:
    client, _, _ = make_client([Resp(200, {"error": {"code": "X", "message": "m"}})])
    with pytest.raises(ApiError):
        run(client.get_token())


def test_failed_start_session_clears_previous_authentication() -> None:
    client, _, _ = make_client(
        [ok(TOKEN), ok(session_data()), fail(401, code="AUTH_ERROR", message="bad key")]
    )
    assert run(client.start_session(user_id=USER))["authenticated"] is True
    assert client.is_authed() is True and client.get_user_id() == USER
    assert run(client.start_session())["success"] is False
    assert client.is_authed() is False and client.get_user_id() is None


def test_config_unknown_key_raises_and_bad_env_numbers_fall_back(monkeypatch) -> None:
    from finatic_server_python.config import SdkConfig
    from finatic_server_python.FinaticServer import _merge_sdk_config

    with pytest.raises(ValueError, match="base_ur"):
        _merge_sdk_config({"base_ur": "https://x.example"})
    assert _merge_sdk_config({"timeout": 5}).timeout == 5
    monkeypatch.setenv("FINATIC_TIMEOUT", "30.5")
    assert SdkConfig().timeout == 30.5
    for bad in ("abc", "nan", "-3", ""):
        monkeypatch.setenv("FINATIC_TIMEOUT", bad)
        assert SdkConfig().timeout == 30.0
    monkeypatch.setenv("FINATIC_MAX_RETRIES", "x")
    assert SdkConfig().max_retries == 3
