"""Contract tests for stable, hand-authored SDK surfaces (not generated internals)."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest


def test_finatic_server_public_entrypoint() -> None:
    """Stable import path for the server SDK."""
    from finatic_server_python import FinaticServer

    assert FinaticServer is not None
    assert hasattr(FinaticServer, "init")
    assert inspect.iscoroutinefunction(FinaticServer.init)


def test_finatic_server_is_one_flat_client() -> None:
    """Helpers on the client, generated operations on the ``*_api`` readers."""
    from finatic_server_python import FinaticServer

    sdk = FinaticServer(api_key="test-api-key")
    assert not hasattr(sdk, "v1")
    assert inspect.iscoroutinefunction(sdk.start_session)
    assert inspect.iscoroutinefunction(sdk.close)
    assert inspect.iscoroutinefunction(sdk.get_account_risk_status)
    assert inspect.iscoroutinefunction(sdk.accounts_api.list_accounts)
    assert inspect.iscoroutinefunction(sdk.accounts_api.list_positions)
    assert hasattr(sdk, "get_session_id")


def test_helper_modules_import_in_isolation() -> None:
    import importlib

    for name in ("errors", "retry", "envelope", "pagination", "portal", "session", "orders"):
        importlib.import_module(f"finatic_server_python.helpers.{name}")


def test_event_contract_models_are_public_and_fail_closed() -> None:
    from finatic_server_python import (
        AccountOrderCommandRequest,
        AccountOrderSchemaResponse,
        EventContractCapabilityResponse,
        FDXAssetType,
    )

    assert FDXAssetType.BOND.value == "BOND"
    assert FDXAssetType.CFD.value == "CFD"
    assert FDXAssetType.EVENT_CONTRACT.value == "EVENT_CONTRACT"
    with pytest.raises(ValueError):
        FDXAssetType("UNSUPPORTED_EVENT_CONTRACT")

    request = AccountOrderCommandRequest.from_dict(
        {
            "order": {
                "finaticInstrumentId": "finatic:event-contract:series-1:yes",
                "instrumentId": "provider-contract-1",
            }
        }
    )
    assert request is not None
    assert request.to_dict()["order"]["finaticInstrumentId"] == (
        "finatic:event-contract:series-1:yes"
    )

    capability = EventContractCapabilityResponse.from_dict(
        {
            "providerOffered": True,
            "implementationEvidenced": True,
            "publicEnabled": False,
            "accountEntitled": True,
            "closingOnly": False,
            "observedAt": "2026-10-16T10:00:00Z",
            "implementationRef": "core-sha",
            "provenanceSource": "provider-capability-observation",
        }
    )
    assert capability is not None
    schema = AccountOrderSchemaResponse.from_dict(
        {
            "brokerId": "tastytrade",
            "action": "PLACE",
            "orderSchema": {"type": "object"},
            "brokerWireSchema": None,
            "supportedOrderTypesByAssetClass": {"EVENT_CONTRACT": ["MARKET"]},
            "orderFeaturesByAssetClass": {"EVENT_CONTRACT": {"fractional": False}},
            "eventContract": capability.to_dict(),
        }
    )
    assert schema is not None
    serialized = schema.to_dict()
    assert serialized["supportedOrderTypesByAssetClass"]["EVENT_CONTRACT"] == ["MARKET"]
    assert serialized["eventContract"]["accountEntitled"] is True
    assert serialized["eventContract"]["closingOnly"] is False
    assert serialized["eventContract"]["publicEnabled"] is False


def test_stable_public_error_models_are_reachable() -> None:
    from finatic_server_python import (
        FinaticAPIErrorResponse,
        FinaticV1Error,
        FinaticV1ErrorCategory,
    )

    error = FinaticV1Error.from_dict(
        {
            "category": "VALIDATION",
            "code": "EVENT_CONTRACT_IDENTITY_INVALID",
            "message": "Event Contract identity is invalid",
            "details": {"field": "assetType"},
        }
    )
    assert error is not None
    assert error.category == FinaticV1ErrorCategory.VALIDATION
    assert error.to_dict()["code"] == "EVENT_CONTRACT_IDENTITY_INVALID"
    assert FinaticAPIErrorResponse is not None
