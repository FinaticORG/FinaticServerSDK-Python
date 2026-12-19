"""Order-command helpers: asset-type normalization and the command body."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

#: Canonical lowercase asset types the order API accepts. This is the wire contract.
ORDER_ASSET_TYPES: tuple[str, ...] = (
    "equity",
    "equity_option",
    "crypto",
    "future",
    "future_option",
    "forex",
    "bond",
    "cfd",
    "event_contract",
)

#: Deprecated uppercase public names (``FDXAssetType`` values) mapped to the canonical wire
#: values. ``OPTION`` maps to ``equity_option``. Accepted on input, never sent on the wire.
ORDER_ASSET_TYPE_ALIASES: dict[str, str] = {
    "EQUITY": "equity",
    "OPTION": "equity_option",
    "CRYPTO": "crypto",
    "FOREX": "forex",
    "FUTURE": "future",
    "FUTURE_OPTION": "future_option",
    "BOND": "bond",
    "CFD": "cfd",
    "EVENT_CONTRACT": "event_contract",
}


def to_order_asset_type_wire(value: Any) -> str | None:
    """Return the canonical wire asset type for an alias or canonical value, else None."""
    value = getattr(value, "value", value)
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    alias = ORDER_ASSET_TYPE_ALIASES.get(trimmed.upper())
    if alias is not None:
        return alias
    lower = trimmed.lower()
    return lower if lower in ORDER_ASSET_TYPES else None


def normalize_order_asset_type(order: Mapping[str, Any]) -> dict[str, Any]:
    """Copy an order, rewriting a known ``assetType``/``asset_type`` to its canonical value.

    Unrecognized values pass through unchanged (the API remains the authority).
    """
    normalized = dict(order)
    for key in ("assetType", "asset_type"):
        if key in normalized:
            wire = to_order_asset_type_wire(normalized[key])
            if wire is not None:
                normalized[key] = wire
    return normalized


def new_idempotency_key() -> str:
    """Fresh ``Idempotency-Key`` for an order command (UUID v4). Reuse the same key when you retry a command yourself."""
    return str(uuid.uuid4())


def require_idempotency_key(idempotency_key: str | None) -> str:
    """Order commands need an ``Idempotency-Key`` (it also makes them retry-safe)."""
    if not idempotency_key or not str(idempotency_key).strip():
        raise ValueError("idempotency_key is required for account order commands")
    return idempotency_key


def order_command_body(
    order: Any, broker: str | None = None
) -> dict[str, Any]:
    """``{"order": ..., "broker"?: ...}`` with the asset type normalized.

    ``order`` is a mapping or a generated ``AccountOrderPayload``; provider
    specific keys are sent unchanged.
    """
    to_dict = getattr(order, "to_dict", None)
    mapping = to_dict() if callable(to_dict) else order
    if not isinstance(mapping, Mapping):
        raise ValueError("order must be a mapping of broker order fields")
    body: dict[str, Any] = {"order": normalize_order_asset_type(mapping)}
    if broker:
        body["broker"] = broker
    return body


def order_command_request(order: Any, broker: str | None = None) -> Any:
    """The generated ``AccountOrderCommandRequest`` for ``order``.

    Provider-specific keys are carried unchanged and keys the caller did not set
    are not sent (no explicit ``null`` identifiers).
    """
    from finatic_server.models.account_order_command_request import (
        AccountOrderCommandRequest,
    )
    from finatic_server.models.account_order_payload import AccountOrderPayload
    from finatic_server.models.instrumentid import Instrumentid

    fields = order_command_body(order, broker)["order"]
    known: dict[str, Any] = {}
    if "finaticInstrumentId" in fields:
        known["finaticInstrumentId"] = fields["finaticInstrumentId"]
    if fields.get("instrumentId") is not None:
        known["instrumentId"] = Instrumentid.from_dict(fields["instrumentId"])
    payload = AccountOrderPayload(**known)
    for key, value in fields.items():
        if key not in ("finaticInstrumentId", "instrumentId"):
            payload.additional_properties[key] = value
    return AccountOrderCommandRequest(order=payload, broker=broker)
