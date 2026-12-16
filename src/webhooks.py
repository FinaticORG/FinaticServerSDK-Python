"""Verify Finatic webhook deliveries.

Finatic signs each delivery with HMAC-SHA256 over the exact raw request body,
keyed with the endpoint's signing secret (its UTF-8 bytes, used as-is), and
sends ``Finatic-Signature: sha256=<hex>`` (mirrored as ``X-Finatic-Signature``).
The ``Finatic-Timestamp`` header is not covered by the signature, so the replay
window is checked against the signed body's ``createdAt``.

Deliveries are at-least-once: retries and redeliveries reuse ``eventId`` and
``createdAt``, so deduplicate on ``eventId``. A signing scheme that also signs
a timestamp is planned as a v2 follow-up; this module verifies the current v1
scheme.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any, Literal, TypedDict, get_args, get_type_hints

from pydantic import ValidationError, field_validator

from finatic_server.models.data import Data
from finatic_server.models.fdx_sync_summary_data import FDXSyncSummaryData
from finatic_server.models.fdx_webhook_payload import FDXWebhookPayload

from .finatic_fdx_typed_dicts import FDXWebhookPayloadDict

SIGNATURE_HEADERS = ("finatic-signature", "x-finatic-signature")
SIGNATURE_PREFIX = "sha256="
DEFAULT_TOLERANCE_SECONDS = 300
_HEX_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")

#: Event types in the OpenAPI contract this SDK was generated from.
KNOWN_WEBHOOK_EVENT_TYPES: frozenset[str] = frozenset(
    get_args(get_type_hints(FDXWebhookPayloadDict)["eventType"])
)
#: Grouped-sync events whose ``data`` is an ``FDXSyncSummaryData``.
#: ``account.orders.updated`` is deprecated: it is no longer sent. Use the
#: ``order.*`` events and the counts on ``account.sync.succeeded``
#: (``SyncSucceededCountsDict``). It stays here so old stored events still decode.
GROUPED_SYNC_EVENT_RESOURCES: dict[str, str] = {
    "account.orders.updated": "orders",
    "account.transactions.updated": "transactions",
}


class SyncResourceCountsDict(TypedDict, total=False):
    """Counts for one resource on ``account.sync.succeeded``.

    ``records`` is what this sync covered (rows received from the broker for
    the account), not the account total. ``0`` means the broker returned none;
    a missing key means unknown, never zero. The other counts appear only
    where they are exact.
    """

    records: int
    created: int
    updated: int
    deleted: int
    unchanged: int
    fillsCreated: int


class SyncSucceededCountsDict(TypedDict, total=False):
    """Additive fields in ``data`` of ``account.sync.succeeded``."""

    syncType: Literal["initial", "poll", "reconcile", "orderRefresh"]
    changeCounts: dict[str, SyncResourceCountsDict]
    historyCoverage: dict[str, object]


class WebhookEvent(FDXWebhookPayload):
    """A verified delivery: ``FDXWebhookPayload`` plus forward compatibility.

    ``eventType`` may be newer than this SDK (``is_known_event_type`` is then
    ``False``); every other field is validated against the generated model.
    Unknown JSON keys are kept in ``additional_properties``. For grouped-sync
    events (``account.orders.updated`` / ``account.transactions.updated``)
    ``data.actual_instance`` is an ``FDXSyncSummaryData``.
    """

    @field_validator("event_type")
    def event_type_validate_enum(cls, value: str) -> str:  # noqa: N805
        """Accept event types added after this SDK was generated."""
        return value

    @property
    def is_known_event_type(self) -> bool:
        """Whether ``event_type`` is in this SDK's generated contract."""
        return self.event_type in KNOWN_WEBHOOK_EVENT_TYPES


class WebhookVerificationError(Exception):
    """A webhook delivery failed verification; ``reason`` is a stable code.

    Reasons: ``missing_signature``, ``invalid_signature_format``,
    ``signature_mismatch``, ``invalid_payload``, ``missing_timestamp``,
    ``timestamp_outside_tolerance``.
    """

    def __init__(self, reason: str, message: str | None = None) -> None:
        super().__init__(message or reason)
        self.reason = reason


def _header(headers: Mapping[str, Any], names: tuple[str, ...]) -> str | None:
    lowered: dict[str, Any] = {}
    for key, value in headers.items():
        lowered.setdefault(str(key).lower(), value)
    for name in names:
        value = lowered.get(name)
        if isinstance(value, (list, tuple)):
            value = value[0] if value else None
        if isinstance(value, bytes):
            value = value.decode("latin-1")
        if value:
            return str(value).strip()
    return None


def _parse_instant(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _now(now: datetime | float | int | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, datetime):
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    return datetime.fromtimestamp(float(now), tz=timezone.utc)


def decode_grouped_sync_webhook(
    event: FDXWebhookPayload | Mapping[str, Any],
) -> FDXSyncSummaryData:
    """Return the typed sync summary of a grouped-sync webhook event.

    Accepts a verified ``WebhookEvent`` / ``FDXWebhookPayload`` or the parsed
    JSON body. Unknown keys (future fields) are kept in
    ``additional_properties``; ``completionEvidence`` may be ``None`` or the
    typed receipt. Raises ``ValueError`` for non-grouped or malformed events.
    This does not authenticate the delivery; call ``verify_webhook`` first.
    """
    if isinstance(event, FDXWebhookPayload):
        event_type = event.event_type
        resource = event.resource
        resource_type = resource.resource_type if resource else None
        has_scope = bool(resource and resource.account_id and resource.grant_id)
        raw_data: Any = event.data.actual_instance if event.data else None
    elif isinstance(event, Mapping):
        event_type = event.get("eventType")
        resource_map = event.get("resource")
        resource_map = resource_map if isinstance(resource_map, Mapping) else {}
        resource_type = resource_map.get("resourceType")
        has_scope = bool(resource_map.get("accountId") and resource_map.get("grantId"))
        raw_data = event.get("data")
    else:
        raise TypeError("decode_grouped_sync_webhook needs an event or a dict")

    expected_resource = GROUPED_SYNC_EVENT_RESOURCES.get(str(event_type))
    if expected_resource is None:
        raise ValueError(f"{event_type!r} is not a grouped-sync event")
    if resource_type != expected_resource:
        raise ValueError("grouped event resourceType does not match eventType")
    if not has_scope:
        raise ValueError("grouped event resource requires accountId and grantId")
    if isinstance(raw_data, FDXSyncSummaryData):
        summary = raw_data
    elif isinstance(raw_data, Mapping):
        try:
            parsed = FDXSyncSummaryData.from_dict(dict(raw_data))
        except ValidationError as error:
            raise ValueError(f"invalid grouped-sync data: {error}") from error
        if parsed is None:  # pragma: no cover - from_dict only returns None for None
            raise ValueError("grouped-sync event has no data")
        summary = parsed
    else:
        raise ValueError("grouped-sync event has no data object")
    counts = summary.change_counts.actual_instance if summary.change_counts else None
    has_fills = getattr(counts, "fills_created", None) is not None
    if event_type == "account.orders.updated" and not has_fills:
        raise ValueError("account.orders.updated requires changeCounts.fillsCreated")
    if event_type == "account.transactions.updated" and has_fills:
        raise ValueError(
            "account.transactions.updated must not include changeCounts.fillsCreated"
        )
    return summary


def _validated_event(event: dict[str, Any]) -> WebhookEvent:
    try:
        model: WebhookEvent | None = WebhookEvent.from_dict(event)
    except (ValidationError, ValueError) as error:
        raise WebhookVerificationError(
            "invalid_payload",
            f"signature is valid but the body does not match FDXWebhookPayload: {error}",
        ) from error
    if model is None:  # pragma: no cover - only for a None body
        raise WebhookVerificationError("invalid_payload", "webhook body is empty")
    if model.event_type in GROUPED_SYNC_EVENT_RESOURCES:
        try:
            summary = decode_grouped_sync_webhook(model)
        except ValueError as error:
            raise WebhookVerificationError(
                "invalid_payload", f"invalid grouped-sync event: {error}"
            ) from error
        model.data = Data(summary)
    return model


def verify_webhook(
    payload: str | bytes | bytearray,
    headers: Mapping[str, Any],
    secret: str,
    tolerance_seconds: float | None = DEFAULT_TOLERANCE_SECONDS,
    *,
    now: datetime | float | int | None = None,
) -> WebhookEvent:
    """Verify a Finatic webhook delivery and return the validated event.

    ``payload`` must be the raw request body (``str`` or ``bytes``) exactly as
    received; a parsed dict cannot be re-serialized to the signed bytes.
    ``tolerance_seconds`` bounds ``|now - createdAt|``; pass ``None`` or ``0``
    to skip the replay window (for example when processing a manual
    redelivery or an old event), and deduplicate on ``eventId`` either way:
    retries and redeliveries reuse ``eventId`` and ``createdAt``.

    Returns a ``WebhookEvent`` (an ``FDXWebhookPayload``). An ``eventType``
    newer than this SDK is accepted with ``is_known_event_type == False``;
    grouped-sync events carry an ``FDXSyncSummaryData`` in
    ``data.actual_instance``. Raises ``WebhookVerificationError`` (with
    ``reason``) on any failure, including ``invalid_payload`` when the signed
    body does not match the generated model.

    @example
    ```python
    event = verify_webhook(request.body, request.headers, os.environ["FINATIC_WEBHOOK_SECRET"])
    print(event.event_type, event.event_id)
    ```
    """
    if isinstance(payload, str):
        body = payload.encode("utf-8")
    elif isinstance(payload, (bytes, bytearray)):
        body = bytes(payload)
    else:
        raise TypeError(
            "verify_webhook needs the raw request body (str or bytes); "
            "a parsed object cannot reproduce the signed bytes"
        )
    if not secret:
        raise ValueError("verify_webhook needs the endpoint signing secret")

    signature = _header(headers, SIGNATURE_HEADERS)
    if not signature:
        raise WebhookVerificationError(
            "missing_signature", "Finatic-Signature header is missing"
        )
    if not signature.startswith(SIGNATURE_PREFIX) or not _HEX_SHA256.match(
        signature[len(SIGNATURE_PREFIX) :]
    ):
        raise WebhookVerificationError(
            "invalid_signature_format", "Finatic-Signature must be sha256=<hex>"
        )
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature[len(SIGNATURE_PREFIX) :].lower()):
        raise WebhookVerificationError(
            "signature_mismatch", "webhook signature does not match"
        )

    try:
        event = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise WebhookVerificationError(
            "invalid_payload", "webhook body is not valid JSON"
        ) from error
    if not isinstance(event, dict):
        raise WebhookVerificationError(
            "invalid_payload", "webhook body must be a JSON object"
        )

    if tolerance_seconds:
        created_at = _parse_instant(event.get("createdAt"))
        if created_at is None:
            raise WebhookVerificationError(
                "missing_timestamp", "webhook body has no valid createdAt"
            )
        skew = abs((_now(now) - created_at).total_seconds())
        if skew > float(tolerance_seconds):
            raise WebhookVerificationError(
                "timestamp_outside_tolerance",
                f"webhook createdAt is {skew:.0f}s from now "
                f"(tolerance {tolerance_seconds}s)",
            )
    return _validated_event(event)


__all__ = [
    "DEFAULT_TOLERANCE_SECONDS",
    "GROUPED_SYNC_EVENT_RESOURCES",
    "KNOWN_WEBHOOK_EVENT_TYPES",
    "SyncResourceCountsDict",
    "SyncSucceededCountsDict",
    "WebhookEvent",
    "WebhookVerificationError",
    "decode_grouped_sync_webhook",
    "verify_webhook",
]
