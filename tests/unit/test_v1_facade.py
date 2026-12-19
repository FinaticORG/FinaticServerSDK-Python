from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import src.v1 as v1_module
from finatic_server_python import (
    AccountOrderPayload,
    SessionStartResult,
    SessionStatus,
    SessionSyncAccountStatus,
    SessionSyncStatusResponse,
)
from src.FinaticServerCore import FinaticServer
from src.v1 import V1Client


def test_public_session_types_match_v1_contract() -> None:
    assert SessionStartResult is v1_module.SessionStartResult
    assert SessionStatus is v1_module.SessionStatus
    assert SessionSyncAccountStatus is v1_module.SessionSyncAccountStatus
    assert SessionSyncStatusResponse is v1_module.SessionSyncStatusResponse


class FakeResponse:
    status = 200

    def __init__(self, payload: dict[str, Any]) -> None:
        self.data = json.dumps(payload).encode("utf-8")
        self.headers = {"x-trace-id": "trace-1"}

    def read(self) -> bytes:
        return self.data


class FakeGeneratedResponse:
    status = 200
    data = b'{"data": {"ok": true}, "warnings": [], "errors": []}'

    def getheaders(self) -> dict[str, str]:
        return {"x-trace-id": "trace-from-generated-response"}


class FakeApiClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def call_api(
        self,
        method: str,
        url: str,
        header_params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> FakeResponse:
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": header_params or {},
                "body": body,
            }
        )
        return FakeResponse({"success": {"data": [], "meta": None}, "error": None})


class DescriptorApiClient(FakeApiClient):
    def call_api(
        self,
        method: str,
        url: str,
        header_params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> FakeResponse:
        instrument = {
            "version": "1",
            "finaticInstrumentId": "finatic:future:MGCZ6",
            "displaySymbol": "MGCZ6",
            "assetType": "FUTURE",
            "future": {"productRoot": "MGC", "identityQuality": "EXACT"},
        }
        if url.endswith("/fills"):
            data = [{"fillId": "fill-1", "instrument": instrument}]
        elif url.endswith("/events"):
            data = [{"eventId": "event-1", "affectedInstruments": [instrument]}]
        elif url.endswith("/positions"):
            data = [{"id": "position-1", "instrument": instrument}]
        else:
            data = [{"orderId": "order-1", "legs": [{"instrument": instrument}]}]
        return FakeResponse({"data": data, "warnings": [], "errors": []})


class SessionApiClient(FakeApiClient):
    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        super().__init__()
        self.payloads = payloads

    def call_api(
        self,
        method: str,
        url: str,
        header_params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> FakeResponse:
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": header_params or {},
                "body": body,
            }
        )
        return FakeResponse(self.payloads.pop(0))


V1_DATA_OPERATION_METHODS = {
    ("GET", "/api/v1/account-grants"): "list_account_grants",
    ("GET", "/api/v1/accounts/{accountId}/risk-status"): "get_account_risk_status",
    ("GET", "/api/v1/account-grants/{grantId}"): "get_account_grant",
    ("PATCH", "/api/v1/account-grants/{grantId}"): "update_account_grant",
    ("POST", "/api/v1/account-grants/{grantId}/revoke"): "revoke_account_grant",
    (
        "POST",
        "/api/v1/users/{userId}/broker-connections/offboarding",
    ): "offboard_broker_connection",
    ("GET", "/api/v1/accounts"): "list_accounts",
    ("GET", "/api/v1/accounts/{accountId}"): "get_account",
    ("GET", "/api/v1/accounts/{accountId}/balances"): "list_balances",
    (
        "GET",
        "/api/v1/accounts/{accountId}/order-schemas",
    ): "get_account_order_schema",
    ("GET", "/api/v1/accounts/{accountId}/orders"): "list_orders",
    ("POST", "/api/v1/accounts/{accountId}/orders"): "create_account_order",
    (
        "DELETE",
        "/api/v1/accounts/{accountId}/orders/{orderId}",
    ): "cancel_account_order",
    ("GET", "/api/v1/accounts/{accountId}/orders/{orderId}"): "get_account_order",
    (
        "PATCH",
        "/api/v1/accounts/{accountId}/orders/{orderId}",
    ): "modify_account_order",
    (
        "GET",
        "/api/v1/accounts/{accountId}/orders/{orderId}/events",
    ): "get_account_order_events",
    (
        "GET",
        "/api/v1/accounts/{accountId}/orders/{orderId}/fills",
    ): "get_account_order_fills",
    ("GET", "/api/v1/accounts/{accountId}/positions"): "list_positions",
    (
        "GET",
        "/api/v1/accounts/{accountId}/transactions",
    ): "list_transactions",
    ("GET", "/api/v1/accounts/analytics/behavior"): "get_accounts_behavior_analytics",
    (
        "GET",
        "/api/v1/accounts/{accountId}/analytics/behavior",
    ): "get_account_behavior_analytics",
    (
        "GET",
        "/api/v1/accounts/analytics/concentration",
    ): "get_accounts_concentration_analytics",
    (
        "GET",
        "/api/v1/accounts/{accountId}/analytics/concentration",
    ): "get_account_concentration_analytics",
    (
        "GET",
        "/api/v1/accounts/analytics/risk-adjusted",
    ): "get_accounts_risk_adjusted_analytics",
    (
        "GET",
        "/api/v1/accounts/{accountId}/analytics/risk-adjusted",
    ): "get_account_risk_adjusted_analytics",
    ("GET", "/api/v1/accounts/{accountId}/holdings"): "list_account_holdings",
    (
        "GET",
        "/api/v1/accounts/{accountId}/holdings/changes",
    ): "list_account_holdings_changes",
    ("GET", "/api/v1/accounts/allocation"): "get_accounts_allocation",
    ("GET", "/api/v1/accounts/history"): "get_accounts_value_history",
    ("GET", "/api/v1/accounts/realized-pnl"): "get_accounts_realized_pnl",
    ("GET", "/api/v1/accounts/{accountId}/allocation"): "get_account_allocation",
    ("GET", "/api/v1/accounts/{accountId}/fills"): "list_account_fills",
    ("GET", "/api/v1/accounts/{accountId}/history"): "get_account_value_history",
    ("GET", "/api/v1/accounts/{accountId}/realized-pnl"): "get_account_realized_pnl",
    ("GET", "/api/v1/accounts/{accountId}/{resource}"): "list_account_resource",
    (
        "POST",
        "/api/v1/account-grants/batch-revoke",
    ): "batch_revoke_account_grants",
    ("POST", "/api/v1/users/{userId}/offboarding"): "offboard_user",
    ("GET", "/api/v1/integrations"): "list_integrations",
    (
        "GET",
        "/api/v1/integrations/{broker}/order-schema",
    ): "get_public_order_schema",
    ("POST", "/api/v1/realtime/ticket"): "create_realtime_ticket",
    ("PUT", "/api/v1/company/mt-ingest-host"): "set_mt_ingest_host",
    ("DELETE", "/api/v1/company/mt-ingest-host"): "remove_mt_ingest_host",
    ("GET", "/api/v1/company/mt-ingest-host/status"): "get_mt_ingest_host_status",
    ("POST", "/api/v1/company/mt-ingest-host/verify"): "verify_mt_ingest_host",
    ("GET", "/api/v1/webhooks/catalog"): "get_webhook_catalog",
    ("GET", "/api/v1/webhooks/payload-schema"): "get_webhook_payload_schema",
    ("GET", "/api/v1/webhooks/subscriptions"): "list_webhook_subscriptions",
    ("POST", "/api/v1/webhooks/subscriptions"): "create_webhook_subscription",
    ("PATCH", "/api/v1/webhooks/subscriptions/{subscriptionId}"): (
        "update_webhook_subscription"
    ),
    ("POST", "/api/v1/webhooks/subscriptions/{subscriptionId}/revoke"): (
        "revoke_webhook_subscription"
    ),
}


def _v1_openapi_operations() -> set[tuple[str, str]]:
    artifact_path = Path(__file__).resolve().parents[2] / "spec" / "finaticapi-v1.json"
    schema = json.loads(artifact_path.read_text(encoding="utf-8"))
    operations: set[tuple[str, str]] = set()
    for path, path_item in schema["paths"].items():
        if not path.startswith("/api/v1/"):
            continue
        for method, operation in path_item.items():
            if not isinstance(operation, dict):
                continue
            audiences = set(operation.get("x-sdk-audiences") or [])
            if "sdk" in audiences:
                operations.add((method.upper(), path))
    return operations


def _data_openapi_operations() -> set[tuple[str, str]]:
    return {
        operation
        for operation in _v1_openapi_operations()
        if (
            operation[1].startswith(
                (
                    "/api/v1/account-grants",
                    "/api/v1/accounts",
                    "/api/v1/webhooks",
                    "/api/v1/integrations",
                    "/api/v1/company/mt-ingest-host",
                )
            )
            or operation[1]
            in {
                "/api/v1/users/{userId}/broker-connections/offboarding",
                "/api/v1/users/{userId}/offboarding",
                "/api/v1/realtime/ticket",
            }
        )
    }


def test_v1_facade_covers_data_openapi_sdk_audience_operations() -> None:
    openapi_operations = _data_openapi_operations()

    assert set(V1_DATA_OPERATION_METHODS) == openapi_operations

    for method_name in V1_DATA_OPERATION_METHODS.values():
        assert hasattr(V1Client, method_name)

    assert not hasattr(V1Client, "create_session")
    assert hasattr(V1Client, "start_session")
    assert hasattr(V1Client, "get_portal_url")
    assert hasattr(V1Client, "get_session_sync_status")


def test_finatic_server_exposes_v1_facade_with_environment() -> None:
    sdk = FinaticServer(
        api_key="fntc_sandbox_key",
        sdk_config={"base_url": "https://api.test", "environment": "sandbox"},
    )

    assert isinstance(sdk.v1, V1Client)
    assert sdk.v1.environment == "sandbox"


@pytest.mark.asyncio
async def test_session_sync_status_supports_pre_auth_explicit_polling() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    fake_api_client = SessionApiClient(
        [
            {
                "traceId": "sync-trace",
                "data": {
                    "sessionId": "session/explicit ?",
                    "companyId": "company-1",
                    "status": "waiting_for_provider",
                    "accounts": [
                        {
                            "accountId": None,
                            "brokerId": None,
                            "lastSyncedAt": None,
                            "providerHealth": "degraded_custom",
                            "syncError": None,
                            "syncStatus": "provider_specific_future_state",
                        }
                    ],
                },
                "warnings": [{"code": "FUTURE_WARNING"}],
                "errors": [],
            }
        ]
    )
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]

    assert sdk.v1.is_authed() is False
    result = await sdk.v1.get_session_sync_status("session/explicit ?")
    typed_result: SessionSyncStatusResponse | None = result["data"]

    assert typed_result is not None
    assert typed_result["status"] == "waiting_for_provider"
    account: SessionSyncAccountStatus = typed_result["accounts"][0]
    assert account == {
        "accountId": None,
        "brokerId": None,
        "lastSyncedAt": None,
        "providerHealth": "degraded_custom",
        "syncError": None,
        "syncStatus": "provider_specific_future_state",
    }
    assert result["traceId"] == "sync-trace"
    assert result["warnings"] == [{"code": "FUTURE_WARNING"}]
    assert result["errors"] == []
    assert sdk.v1.is_authed() is False
    assert fake_api_client.calls[0]["url"] == (
        "https://api.test/api/v1/sessions/session%2Fexplicit%20%3F/sync-status"
    )
    assert fake_api_client.calls[0]["headers"]["X-API-Key"] == "fntc_live_key"
    assert fake_api_client.calls[0]["headers"]["X-Finatic-Environment"] == "live"


@pytest.mark.asyncio
async def test_session_sync_status_uses_stored_session_id() -> None:
    sdk = FinaticServer(
        api_key="fntc_sandbox_key",
        sdk_config={"base_url": "https://api.test", "environment": "sandbox"},
    )
    fake_api_client = SessionApiClient(
        [{"data": {"status": "ready", "accounts": []}, "errors": []}]
    )
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]
    sdk.v1.set_session_context("stored/session")

    await sdk.v1.get_session_sync_status()

    assert fake_api_client.calls[0]["url"] == (
        "https://api.test/api/v1/sessions/stored%2Fsession/sync-status"
    )
    assert fake_api_client.calls[0]["headers"]["X-Finatic-Environment"] == "sandbox"


@pytest.mark.asyncio
async def test_session_sync_status_requires_explicit_or_stored_session_id() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    fake_api_client = FakeApiClient()
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]

    with pytest.raises(ValueError, match="Session ID is required"):
        await sdk.v1.get_session_sync_status()

    assert fake_api_client.calls == []


@pytest.mark.asyncio
async def test_start_session_preserves_authoritative_active_identity() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    fake_api_client = SessionApiClient(
        [
            {
                "data": {
                    "session_id": "session-1",
                    "company_id": "company-1",
                    "csrf_token": "csrf-1",
                    "status": "active",
                    "user_id": "server-user",
                    "provided_user_id_rejected": False,
                    "portal_connection_management_pending": True,
                },
                "errors": [],
            }
        ]
    )
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]

    result: SessionStartResult = await sdk.v1.start_session(
        one_time_token="token-1", user_id="requested-user"
    )

    assert result == {
        "success": True,
        "session_id": "session-1",
        "company_id": "company-1",
        "error": None,
        "status": "active",
        "user_id": "server-user",
        "provided_user_id_rejected": False,
        "portal_connection_management_pending": True,
        "authenticated": True,
    }
    assert fake_api_client.calls[0]["body"] == {"user_id": "requested-user"}
    assert sdk.v1.get_user_id() == "server-user"
    assert sdk.v1.is_authed() is True


@pytest.mark.asyncio
async def test_rejected_session_clears_reused_identity_and_accepts_wire_aliases() -> (
    None
):
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    sdk.v1.api_client = SessionApiClient(  # type: ignore[assignment]
        [
            {
                "data": {
                    "sessionId": "session-1",
                    "companyId": "company-1",
                    "status": "active",
                    "userId": "server-user",
                },
                "errors": [],
            },
            {
                "data": {
                    "sessionId": "session-2",
                    "companyId": "company-1",
                    "status": "authenticating",
                    "userId": None,
                    "providedUserIdRejected": True,
                    "portalConnectionManagementPending": True,
                },
                "errors": [],
            },
        ]
    )

    active = await sdk.v1.start_session(one_time_token="token-1")
    rejected = await sdk.v1.start_session(
        one_time_token="token-2", user_id="requested-user"
    )

    assert active["authenticated"] is True
    assert rejected == {
        "success": True,
        "session_id": "session-2",
        "company_id": "company-1",
        "error": None,
        "status": "authenticating",
        "user_id": None,
        "provided_user_id_rejected": True,
        "portal_connection_management_pending": True,
        "authenticated": False,
    }
    assert sdk.v1.get_user_id() is None
    assert sdk.v1.is_authed() is False


@pytest.mark.asyncio
async def test_session_state_fails_closed_for_unknown_status_and_truthy_flags() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    sdk.v1.user_id = "stale-user"
    sdk.v1.authenticated = True
    sdk.v1.api_client = SessionApiClient(  # type: ignore[assignment]
        [
            {
                "data": {
                    "session_id": "session-2",
                    "company_id": "company-1",
                    "status": "ACTIVE",
                    "user_id": "server-user",
                    "provided_user_id_rejected": 1,
                    "portal_connection_management_pending": "true",
                },
                "errors": [],
            }
        ]
    )

    result = await sdk.v1.start_session(one_time_token="token-2")

    assert result["status"] is None
    assert result["provided_user_id_rejected"] is False
    assert result["portal_connection_management_pending"] is False
    assert result["authenticated"] is False
    assert sdk.v1.get_user_id() is None
    assert sdk.v1.is_authed() is False


@pytest.mark.parametrize(
    "session_data",
    [
        {"status": "active"},
        {"status": "active", "user_id": 123},
        {"user_id": "server-user"},
        {},
    ],
)
@pytest.mark.asyncio
async def test_session_state_fails_closed_for_missing_or_malformed_identity(
    session_data: dict[str, Any],
) -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    sdk.v1.user_id = "stale-user"
    sdk.v1.authenticated = True
    sdk.v1.api_client = SessionApiClient(  # type: ignore[assignment]
        [
            {
                "data": {
                    "session_id": "session-2",
                    "company_id": "company-1",
                    **session_data,
                },
                "errors": [],
            }
        ]
    )

    result = await sdk.v1.start_session(one_time_token="token-2")

    assert result["authenticated"] is False
    assert sdk.v1.get_user_id() is None
    assert sdk.v1.is_authed() is False


@pytest.mark.asyncio
async def test_automatic_and_supplied_token_paths_share_result_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    response = {
        "data": {
            "session_id": "session-1",
            "company_id": "company-1",
            "status": "pending",
        },
        "errors": [],
    }
    fake_api_client = SessionApiClient([response, response])
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]

    async def fake_get_token(api_key: str | None = None) -> str:
        return "automatic-token"

    monkeypatch.setattr(sdk.v1, "get_token", fake_get_token)

    automatic = await sdk.v1.start_session()
    supplied = await sdk.v1.start_session(one_time_token="supplied-token")

    assert automatic == supplied
    assert set(automatic) == set(SessionStartResult.__required_keys__)
    assert fake_api_client.calls[0]["headers"]["One-Time-Token"] == "automatic-token"
    assert fake_api_client.calls[1]["headers"]["One-Time-Token"] == "supplied-token"


@pytest.mark.asyncio
async def test_start_session_request_errors_use_the_normalized_failure_shape() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    sdk.v1.api_client = SessionApiClient(  # type: ignore[assignment]
        [{"data": None, "errors": [{"message": "token rejected"}]}]
    )

    result = await sdk.v1.start_session(one_time_token="bad-token")

    assert result == {
        "success": False,
        "session_id": None,
        "company_id": None,
        "error": "token rejected",
        "status": None,
        "user_id": None,
        "provided_user_id_rejected": False,
        "portal_connection_management_pending": False,
        "authenticated": False,
    }


@pytest.mark.asyncio
async def test_finatic_server_init_requires_requested_user_authentication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def pending_start_session(
        self: V1Client,
        *,
        one_time_token: str | None = None,
        user_id: str | None = None,
    ) -> SessionStartResult:
        self.set_session_context("session-1", "company-1")
        status: SessionStatus = "authenticating"
        return {
            "success": True,
            "session_id": "session-1",
            "company_id": "company-1",
            "error": None,
            "status": status,
            "user_id": None,
            "provided_user_id_rejected": user_id is not None,
            "portal_connection_management_pending": True,
            "authenticated": False,
        }

    monkeypatch.setattr(V1Client, "start_session", pending_start_session)

    with pytest.raises(ValueError, match="requested user identity"):
        await FinaticServer.init("fntc_live_key", user_id="requested-user")

    unauthenticated = await FinaticServer.init("fntc_live_key")
    assert unauthenticated.v1.get_session_id() == "session-1"


@pytest.mark.asyncio
async def test_v1_account_routes_use_session_environment_and_query() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key",
        sdk_config={"base_url": "https://api.test", "environment": "sandbox"},
    )
    fake_api_client = FakeApiClient()
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]
    sdk.v1.set_session_context("session-1", "company-1")

    await sdk.v1.list_transactions("account-1", limit=50, offset=10)

    call = fake_api_client.calls[0]
    assert call["method"] == "GET"
    assert (
        call["url"]
        == "https://api.test/api/v1/accounts/account-1/transactions?limit=50&offset=10"
    )
    assert call["headers"]["X-Session-ID"] == "session-1"
    assert call["headers"]["X-Company-ID"] == "company-1"
    assert call["headers"]["X-Finatic-Environment"] == "sandbox"


@pytest.mark.asyncio
async def test_v1_webhook_catalog_uses_catalog_route() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key",
        sdk_config={"base_url": "https://api.test", "environment": "live"},
    )
    fake_api_client = FakeApiClient()
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]

    await sdk.v1.get_webhook_catalog()

    assert fake_api_client.calls[0]["method"] == "GET"
    assert fake_api_client.calls[0]["url"] == (
        "https://api.test/api/v1/webhooks/catalog"
    )


@pytest.mark.asyncio
async def test_v1_order_commands_send_idempotency_key() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    fake_api_client = FakeApiClient()
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]

    await sdk.v1.create_account_order(
        "account-1",
        {"symbol": "AAPL", "quantity": 1},
        idempotency_key="order-key-1",
    )

    call = fake_api_client.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == "https://api.test/api/v1/accounts/account-1/orders"
    assert call["headers"]["Idempotency-Key"] == "order-key-1"
    assert call["body"] == {"order": {"symbol": "AAPL", "quantity": 1}}


@pytest.mark.asyncio
async def test_v1_offboards_account_selected_connection_without_connection_id() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    fake_api_client = FakeApiClient()
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]

    await sdk.v1.offboard_broker_connection(
        "user-1", "account-1", idempotency_key="offboard-key-1"
    )

    call = fake_api_client.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == (
        "https://api.test/api/v1/users/user-1/broker-connections/offboarding"
    )
    assert call["headers"]["Idempotency-Key"] == "offboard-key-1"
    assert call["body"] == {"accountId": "account-1"}
    assert "connectionId" not in json.dumps(call)


@pytest.mark.asyncio
async def test_v1_order_commands_accept_typed_additive_identity() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    fake_api_client = FakeApiClient()
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]
    order = AccountOrderPayload.from_dict(
        {
            "finaticInstrumentId": "finatic:future:MGCZ6",
            "instrumentId": 611092087,
            "symbol": "MGCZ6",
        }
    )
    assert order is not None

    await sdk.v1.create_account_order("account-1", order, idempotency_key="order-key-2")

    assert fake_api_client.calls[0]["body"] == {
        "order": {
            "finaticInstrumentId": "finatic:future:MGCZ6",
            "instrumentId": 611092087,
            "symbol": "MGCZ6",
        }
    }


@pytest.mark.asyncio
async def test_v1_cancel_account_order_sends_no_body() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    fake_api_client = FakeApiClient()
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]

    await sdk.v1.cancel_account_order(
        "account-1",
        "order-1",
        idempotency_key="cancel-key-1",
    )

    call = fake_api_client.calls[0]
    assert call["method"] == "DELETE"
    assert call["url"] == "https://api.test/api/v1/accounts/account-1/orders/order-1"
    assert call["headers"]["Idempotency-Key"] == "cancel-key-1"
    assert call["body"] is None


@pytest.mark.asyncio
async def test_v1_order_commands_require_idempotency_key() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )

    with pytest.raises(ValueError, match="idempotency_key is required"):
        await sdk.v1.create_account_order(
            "account-1", {"symbol": "AAPL", "quantity": 1}, idempotency_key=""
        )


def test_v1_rejects_invalid_environment_and_resource() -> None:
    sdk = FinaticServer(api_key="fntc_live_key")

    with pytest.raises(ValueError, match="environment"):
        sdk.v1.set_environment("paper")

    with pytest.raises(ValueError, match="Unsupported account resource"):
        sdk.v1._validate_resource("connections")


def test_v1_normalizes_success_envelope_trace_and_warning_alias() -> None:
    sdk = FinaticServer(api_key="fntc_live_key")
    response = sdk.v1._deserialize_response(
        FakeResponse(
            {
                "success": {"data": {"syncStatus": "pending"}, "meta": None},
                "error": None,
                "warnings": [{"code": "SYNC_PENDING"}],
            }
        )
    )

    assert response["traceId"] == "trace-1"
    assert response["data"]["syncStatus"] == "pending"
    assert response["warnings"] == [{"code": "SYNC_PENDING"}]
    assert response["errors"] == []
    assert "success" not in response
    assert "warning" not in response


def test_v1_normalizes_error_envelope_with_stable_code() -> None:
    sdk = FinaticServer(api_key="fntc_live_key")
    response = FakeResponse({"message": "missing accountId"})
    response.status = 422

    result = sdk.v1._deserialize_response(response)

    assert result["traceId"] == "trace-1"
    assert result["data"] is None
    assert result["warnings"] == []
    assert result["errors"][0]["category"] == "VALIDATION"
    assert result["errors"][0]["code"] == "VALIDATION"
    assert result["errors"][0]["status"] == 422


def test_v1_preserves_current_public_envelope_shape() -> None:
    sdk = FinaticServer(api_key="fntc_live_key")
    response = sdk.v1._deserialize_response(
        FakeResponse(
            {
                "traceId": "trace-from-body",
                "data": {"syncStatus": "reauth_required"},
                "warnings": [],
                "errors": [],
            }
        )
    )

    assert response == {
        "traceId": "trace-from-body",
        "data": {"syncStatus": "reauth_required"},
        "warnings": [],
        "errors": [],
    }


def test_v1_preserves_event_contract_capability_without_coercion_or_field_loss() -> (
    None
):
    sdk = FinaticServer(api_key="fntc_live_key")
    response = sdk.v1._deserialize_response(
        FakeResponse(
            {
                "data": {
                    "brokerId": "tastytrade",
                    "action": "PLACE",
                    "orderSchema": {
                        "properties": {"assetType": {"const": "EVENT_CONTRACT"}}
                    },
                    "brokerWireSchema": None,
                    "supportedOrderTypesByAssetClass": {"EVENT_CONTRACT": ["MARKET"]},
                    "eventContract": {
                        "providerOffered": True,
                        "implementationEvidenced": True,
                        "publicEnabled": False,
                        "accountEntitled": True,
                        "closingOnly": False,
                        "observedAt": "2026-10-16T10:00:00Z",
                        "implementationRef": "core-sha",
                        "provenanceSource": "provider-capability-observation",
                    },
                },
                "warnings": [],
                "errors": [],
            }
        )
    )

    assert response["data"]["orderSchema"]["properties"]["assetType"]["const"] == (
        "EVENT_CONTRACT"
    )
    assert response["data"]["eventContract"] == {
        "providerOffered": True,
        "implementationEvidenced": True,
        "publicEnabled": False,
        "accountEntitled": True,
        "closingOnly": False,
        "observedAt": "2026-10-16T10:00:00Z",
        "implementationRef": "core-sha",
        "provenanceSource": "provider-capability-observation",
    }


@pytest.mark.parametrize("asset_type", ["BOND", "CFD", "EVENT_CONTRACT"])
def test_v1_preserves_public_asset_type_literals(asset_type: str) -> None:
    sdk = FinaticServer(api_key="fntc_live_key")
    response = sdk.v1._deserialize_response(
        FakeResponse(
            {
                "data": [{"id": "position-1", "assetType": asset_type}],
                "warnings": [],
                "errors": [],
            }
        )
    )

    assert response["data"][0]["assetType"] == asset_type


def test_v1_reads_trace_header_from_generated_response() -> None:
    sdk = FinaticServer(api_key="fntc_live_key")

    response = sdk.v1._deserialize_response(FakeGeneratedResponse())

    assert response["traceId"] == "trace-from-generated-response"
    assert response["data"] == {"ok": True}


@pytest.mark.asyncio
async def test_descriptor_facade_methods_return_typed_raw_mappings() -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    sdk.v1.api_client = DescriptorApiClient()  # type: ignore[assignment]

    orders = (await sdk.v1.list_orders("account-1"))["data"] or []
    fills = (await sdk.v1.get_account_order_fills("account-1", "order-1"))["data"] or []
    events = (await sdk.v1.get_account_order_events("account-1", "order-1"))[
        "data"
    ] or []
    positions = (await sdk.v1.list_positions("account-1"))["data"] or []

    assert isinstance(orders[0], dict)
    assert orders[0]["legs"][0]["instrument"]["displaySymbol"] == "MGCZ6"
    assert fills[0]["instrument"]["finaticInstrumentId"] == "finatic:future:MGCZ6"
    assert events[0]["affectedInstruments"][0]["future"]["identityQuality"] == "EXACT"
    assert positions[0]["instrument"]["future"]["productRoot"] == "MGC"


def test_trace_id_comes_from_trace_id_or_request_id_header_not_underscore_id() -> None:
    trace_id = V1Client._trace_id

    assert trace_id(None, {"trace_id": "t-1", "_id": "legacy"}, None) == "t-1"
    assert trace_id(None, {"_id": "legacy"}, None) is None
    assert trace_id(None, {"success": {}}, {"x-request-id": "r-1"}) == "r-1"


class PagedApiClient(FakeApiClient):
    """Serves queued payloads, one per call."""

    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        super().__init__()
        self.payloads = payloads

    def call_api(  # type: ignore[override]
        self,
        method: str,
        url: str,
        header_params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> FakeResponse:
        super().call_api(method, url, header_params, body)
        return FakeResponse(self.payloads.pop(0))


def _page(rows: list[Any], has_more: bool, token: str | None) -> dict[str, Any]:
    return {
        "success": {
            "data": rows,
            "meta": {
                "has_more": has_more,
                "next_page_token": token,
                "offset": 0,
                "limit": 2,
            },
        },
        "error": None,
    }


def _sdk(client: FakeApiClient) -> FinaticServer:
    sdk = FinaticServer(
        api_key="fntc_live_key",
        sdk_config={"base_url": "https://api.test", "environment": "sandbox"},
    )
    sdk.v1.api_client = client  # type: ignore[assignment]
    sdk.v1.set_session_context("session-1", "company-1")
    return sdk


@pytest.mark.asyncio
async def test_v1_list_orders_sends_page_token_and_exposes_meta() -> None:
    client = PagedApiClient([_page([{"id": "a"}], True, "tok-1")])
    sdk = _sdk(client)

    result = await sdk.v1.list_orders("account-1", limit=2, page_token="tok-0")

    assert (
        client.calls[0]["url"]
        == "https://api.test/api/v1/accounts/account-1/orders?limit=2&pageToken=tok-0"
    )
    assert result["meta"]["next_page_token"] == "tok-1"
    assert result["meta"]["has_more"] is True


@pytest.mark.asyncio
async def test_v1_iterate_account_resource_follows_next_page_token() -> None:
    client = PagedApiClient(
        [
            _page([{"id": "a"}, {"id": "b"}], True, "tok-1"),
            _page([{"id": "c"}, {"id": "d"}], True, "tok-2"),
            _page([{"id": "e"}], False, None),
        ]
    )
    sdk = _sdk(client)

    ids = [
        row["id"]
        async for row in sdk.v1.iterate_account_resource(
            "account-1", "transactions", limit=2
        )
    ]

    assert ids == ["a", "b", "c", "d", "e"]
    assert [call["url"].split("?", 1)[1] for call in client.calls] == [
        "limit=2",
        "limit=2&pageToken=tok-1",
        "limit=2&pageToken=tok-2",
    ]


@pytest.mark.asyncio
async def test_v1_iterate_account_resource_raises_on_api_error() -> None:
    client = PagedApiClient(
        [
            {
                "success": None,
                "error": {"code": "INVALID_PAGE_TOKEN", "message": "bad token"},
            }
        ]
    )
    sdk = _sdk(client)

    with pytest.raises(ValueError, match="INVALID_PAGE_TOKEN"):
        async for _ in sdk.v1.iterate_account_resource(
            "account-1", "orders", page_token="forged"
        ):
            pass


@pytest.mark.asyncio
async def test_v1_iterate_account_resource_stops_on_repeated_token() -> None:
    client = PagedApiClient(
        [
            _page([{"id": "a"}], True, "tok-1"),
            _page([{"id": "b"}], True, "tok-1"),
            _page([{"id": "never"}], False, None),
        ]
    )
    sdk = _sdk(client)

    ids = [
        row["id"]
        async for row in sdk.v1.iterate_account_resource("account-1", "orders")
    ]

    assert ids == ["a", "b"]
    assert len(client.calls) == 2


class _RiskApiClient(FakeApiClient):
    def __init__(self, status: int, payload: dict[str, Any]) -> None:
        super().__init__()
        self._status = status
        self._payload = payload

    def call_api(self, method, url, header_params=None, body=None):  # type: ignore[no-untyped-def]
        self.calls.append({"method": method, "url": url, "headers": header_params})
        response = FakeResponse(self._payload)
        response.status = self._status  # type: ignore[misc]
        return response


def _risk_sdk(client: FakeApiClient) -> FinaticServer:
    sdk = FinaticServer(
        api_key="fntc_live_key",
        sdk_config={"base_url": "https://api.test", "environment": "live"},
    )
    sdk.v1.api_client = client  # type: ignore[assignment]
    return sdk


@pytest.mark.asyncio
async def test_get_account_risk_status_returns_the_state() -> None:
    data = {
        "accountId": "acct-1",
        "supportLevel": "partial",
        "supportNotes": "Stream only.",
        "status": "blocked",
        "tradingAllowed": False,
        "restrictions": ["trading_blocked"],
        "brokerStatus": "DisableAccount",
        "reason": None,
        "effectiveAt": None,
        "observedAt": "2026-11-28T15:00:00+00:00",
    }
    client = _RiskApiClient(200, {"success": {"data": data}, "error": None})
    result = await _risk_sdk(client).v1.get_account_risk_status("acct-1")
    assert result["data"]["status"] == "blocked"
    assert result["data"]["restrictions"] == ["trading_blocked"]
    assert client.calls[0]["method"] == "GET"
    assert client.calls[0]["url"] == (
        "https://api.test/api/v1/accounts/acct-1/risk-status"
    )


@pytest.mark.asyncio
async def test_get_account_risk_status_raises_a_typed_error_when_unsupported() -> None:
    from finatic_server_python import FeatureNotSupportedError

    payload = {
        "success": None,
        "error": {
            "type": "domain",
            "code": "FEATURE_NOT_SUPPORTED",
            "message": "Account risk status is not supported for this integration.",
            "details": {
                "feature": "account_risk_status",
                "account_id": "acct-1",
                "support_level": "not_supported",
                "notes": "Not provided by this integration.",
            },
        },
    }
    with pytest.raises(FeatureNotSupportedError) as raised:
        await _risk_sdk(_RiskApiClient(422, payload)).v1.get_account_risk_status(
            "acct-1"
        )
    error = raised.value
    assert error.code == "FEATURE_NOT_SUPPORTED"
    assert error.feature == "account_risk_status"
    assert error.support_level == "not_supported"
    assert error.notes == "Not provided by this integration."
    assert error.account_id == "acct-1"
    assert "not supported" in error.message


@pytest.mark.asyncio
async def test_get_account_risk_status_other_errors_keep_the_envelope() -> None:
    payload = {
        "success": None,
        "error": {"type": "domain", "code": "ACCOUNT_NOT_FOUND", "message": "nope"},
    }
    result = await _risk_sdk(_RiskApiClient(404, payload)).v1.get_account_risk_status(
        "acct-1"
    )
    assert result["data"] is None
    assert result["errors"][0]["code"] == "ACCOUNT_NOT_FOUND"


@pytest.mark.asyncio
async def test_get_portal_url_preserves_asset_filters_and_adds_capabilities() -> None:
    from urllib.parse import parse_qs, urlparse

    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    sdk.v1.api_client = SessionApiClient(  # type: ignore[assignment]
        [
            {
                "data": {"portal_url": "https://connect.test/portal?s=1"},
                "errors": [],
            }
        ]
    )
    sdk.v1.set_session_context("session-1", "company-1")

    url = await sdk.v1.get_portal_url(asset_types=["equity"], capabilities=["trading"])

    query = parse_qs(urlparse(url).query)
    assert query["s"] == ["1"]
    assert query["asset_classes"] == ["equity"]
    assert query["functional_capabilities"] == ["trading"]
    assert "capabilities" not in query


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("alias", "wire"),
    [
        ("EQUITY", "equity"),
        ("OPTION", "equity_option"),
        ("CRYPTO", "crypto"),
        ("FOREX", "forex"),
        ("FUTURE", "future"),
        ("FUTURE_OPTION", "future_option"),
        ("BOND", "bond"),
        ("CFD", "cfd"),
        ("EVENT_CONTRACT", "event_contract"),
    ],
)
async def test_v1_order_commands_send_canonical_lowercase_asset_type(
    alias: str, wire: str
) -> None:
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    fake_api_client = FakeApiClient()
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]

    for value in (alias, wire):
        await sdk.v1.create_account_order(
            "account-1", {"assetType": value, "symbol": "X"}, idempotency_key="k"
        )
    await sdk.v1.modify_account_order(
        "account-1", "order-1", {"assetType": alias, "symbol": "X"}, idempotency_key="k"
    )
    await sdk.v1.create_account_order(
        "account-1", {"asset_type": alias, "symbol": "X"}, idempotency_key="k"
    )

    bodies = [call["body"]["order"] for call in fake_api_client.calls]
    assert [b["assetType"] for b in bodies[:3]] == [wire, wire, wire]
    assert bodies[3]["asset_type"] == wire


@pytest.mark.asyncio
async def test_v1_order_asset_type_normalization_keeps_caller_input_and_unknown() -> (
    None
):
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    fake_api_client = FakeApiClient()
    sdk.v1.api_client = fake_api_client  # type: ignore[assignment]
    order = {"assetType": "OPTION", "symbol": "X"}

    await sdk.v1.create_account_order("account-1", order, idempotency_key="k")
    await sdk.v1.create_account_order(
        "account-1", {"assetType": "MYSTERY"}, idempotency_key="k"
    )

    assert order["assetType"] == "OPTION"
    assert fake_api_client.calls[0]["body"]["order"]["assetType"] == "equity_option"
    assert fake_api_client.calls[1]["body"]["order"]["assetType"] == "MYSTERY"


@pytest.mark.asyncio
async def test_value_history_and_fills_build_expected_requests() -> None:
    from datetime import date

    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    async def fake_request(
        method: str, path: str, query: dict[str, Any] | None = None, **_: Any
    ) -> dict[str, Any]:
        calls.append((method, path, query))
        return {"data": None, "errors": []}

    sdk.v1._request = fake_request  # type: ignore[method-assign]
    await sdk.v1.get_account_value_history(
        "acct/1", start_date=date(2026, 1, 2), end_date="2026-02-03"
    )
    await sdk.v1.list_account_fills("acct_1", limit=5, page_token="tok")
    await sdk.v1.get_accounts_allocation()
    assert calls == [
        (
            "GET",
            "/api/v1/accounts/acct%2F1/history",
            {"startDate": "2026-01-02", "endDate": "2026-02-03"},
        ),
        ("GET", "/api/v1/accounts/acct_1/fills", {"limit": 5, "pageToken": "tok"}),
        ("GET", "/api/v1/accounts/allocation", {}),
    ]


@pytest.mark.asyncio
async def test_batch_revoke_catalog_and_company_methods_send_the_documented_requests() -> (
    None
):
    sdk = FinaticServer(
        api_key="fntc_live_key", sdk_config={"base_url": "https://api.test"}
    )
    calls: list[dict[str, Any]] = []

    async def fake_request(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        calls.append({"method": method, "path": path, **kwargs})
        return {"data": None, "errors": []}

    sdk.v1._request = fake_request  # type: ignore[method-assign]
    await sdk.v1.batch_revoke_account_grants(
        ["g1"], declared_count=1, confirmation="REVOKE 1 GRANTS", idempotency_key="k1"
    )
    await sdk.v1.offboard_user("u/1", idempotency_key="k2")
    await sdk.v1.list_integrations(environment="sandbox")
    await sdk.v1.get_public_order_schema("alpaca", action="place", asset_type="equity")
    await sdk.v1.create_realtime_ticket()
    await sdk.v1.set_mt_ingest_host("mt.example.com")
    await sdk.v1.get_mt_ingest_host_status()
    await sdk.v1.verify_mt_ingest_host()
    await sdk.v1.remove_mt_ingest_host()
    assert calls == [
        {
            "method": "POST",
            "path": "/api/v1/account-grants/batch-revoke",
            "body": {
                "grantIds": ["g1"],
                "declaredCount": 1,
                "confirmation": "REVOKE 1 GRANTS",
            },
            "headers": {"Idempotency-Key": "k1"},
        },
        {
            "method": "POST",
            "path": "/api/v1/users/u%2F1/offboarding",
            "headers": {"Idempotency-Key": "k2"},
        },
        {
            "method": "GET",
            "path": "/api/v1/integrations",
            "query": {"environment": "sandbox"},
        },
        {
            "method": "GET",
            "path": "/api/v1/integrations/alpaca/order-schema",
            "query": {"action": "place", "assetType": "equity"},
        },
        {"method": "POST", "path": "/api/v1/realtime/ticket"},
        {
            "method": "PUT",
            "path": "/api/v1/company/mt-ingest-host",
            "body": {"hostname": "mt.example.com"},
        },
        {"method": "GET", "path": "/api/v1/company/mt-ingest-host/status"},
        {"method": "POST", "path": "/api/v1/company/mt-ingest-host/verify"},
        {"method": "DELETE", "path": "/api/v1/company/mt-ingest-host"},
    ]
    with pytest.raises(ValueError):
        await sdk.v1.offboard_user("u1", idempotency_key="")
