"""verify_webhook against fixtures signed by the real sender.

``tests/fixtures/webhook-signature-fixtures.json`` was produced by
FinaticBackground's own ``sign_webhook_body_json`` / ``_webhook_wire_json``
(``src/outbound/webhooks/outbound_service.py``) over real
``FinaticWebhookOutboundPayload`` models; regenerate with that repo's
``scripts/gen_webhook_signature_fixtures.py`` (the shared copy is
``tests/conformance/webhook-signature.json``).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from finatic_server.models.fdx_sync_completion_evidence import (
    FDXSyncCompletionEvidence,
)
from finatic_server.models.fdx_sync_summary_data import FDXSyncSummaryData
from finatic_server.models.fdx_webhook_payload import FDXWebhookPayload
from finatic_server_python import (
    KNOWN_WEBHOOK_EVENT_TYPES,
    WebhookEvent,
    WebhookVerificationError,
    decode_grouped_sync_webhook,
    verify_webhook,
)

FIXTURES = json.loads(
    (Path(__file__).parents[1] / "fixtures/webhook-signature-fixtures.json").read_text(
        encoding="utf-8"
    )
)
SECRET = FIXTURES["secret"]
CREATED = datetime(2026, 12, 12, 15, 4, 5, 123456, tzinfo=timezone.utc)
NOW = CREATED + timedelta(seconds=30)


@pytest.mark.parametrize("fixture", FIXTURES["fixtures"], ids=lambda f: f["name"])
def test_sender_signed_fixtures_verify(fixture: dict) -> None:
    event = verify_webhook(fixture["body"], fixture["headers"], SECRET, now=NOW)
    assert isinstance(event, FDXWebhookPayload)
    assert isinstance(event, WebhookEvent)
    assert event.is_known_event_type
    assert event.event_id == fixture["headers"]["Finatic-Event-Id"]
    assert event.created_at == CREATED
    assert event.additional_properties == {}
    # bytes bodies verify too
    verify_webhook(fixture["body"].encode("utf-8"), fixture["headers"], SECRET, now=NOW)


def _fixture(name: str = "orders_sync_summary") -> dict:
    return next(f for f in FIXTURES["fixtures"] if f["name"] == name)


def _reason(body: str, headers: dict, secret: str = SECRET, **kwargs) -> str:
    with pytest.raises(WebhookVerificationError) as info:
        verify_webhook(body, headers, secret, **kwargs)
    return info.value.reason


def test_x_prefixed_header_and_case_insensitive_lookup() -> None:
    fixture = _fixture()
    headers = {"x-finatic-signature": fixture["headers"]["X-Finatic-Signature"]}
    assert verify_webhook(fixture["body"], headers, SECRET, now=NOW).event_type == (
        "account.orders.updated"
    )


def test_tampered_body_is_rejected() -> None:
    fixture = _fixture()
    body = fixture["body"].replace('"created": 2', '"created": 3')
    assert _reason(body, fixture["headers"], now=NOW) == "signature_mismatch"


def test_reserialized_body_is_rejected() -> None:
    fixture = _fixture()
    compact = json.dumps(json.loads(fixture["body"]), separators=(",", ":"))
    assert _reason(compact, fixture["headers"], now=NOW) == "signature_mismatch"


def test_wrong_secret_is_rejected() -> None:
    fixture = _fixture()
    assert (
        _reason(fixture["body"], fixture["headers"], secret="0" * 64, now=NOW)
        == "signature_mismatch"
    )


def test_bad_prefix_is_rejected() -> None:
    fixture = _fixture()
    digest = fixture["headers"]["Finatic-Signature"].split("=", 1)[1]
    for value in (f"sha1={digest}", digest, "sha256=nothex"):
        assert (
            _reason(fixture["body"], {"Finatic-Signature": value}, now=NOW)
            == "invalid_signature_format"
        )


def test_missing_header_is_rejected() -> None:
    fixture = _fixture()
    assert _reason(fixture["body"], {"Finatic-Timestamp": "x"}, now=NOW) == (
        "missing_signature"
    )


def test_stale_and_future_timestamps_are_rejected() -> None:
    fixture = _fixture()
    for now in (CREATED + timedelta(seconds=301), CREATED - timedelta(seconds=301)):
        assert _reason(fixture["body"], fixture["headers"], now=now) == (
            "timestamp_outside_tolerance"
        )
    # custom tolerance and epoch-seconds clock
    verify_webhook(
        fixture["body"],
        fixture["headers"],
        SECRET,
        3600,
        now=(CREATED + timedelta(minutes=30)).timestamp(),
    )


@pytest.mark.parametrize("tolerance", [None, 0])
def test_tolerance_disabled_accepts_old_deliveries(tolerance: int | None) -> None:
    fixture = _fixture()
    event = verify_webhook(
        fixture["body"],
        fixture["headers"],
        SECRET,
        tolerance,
        now=CREATED + timedelta(days=30),
    )
    assert event.event_type == "account.orders.updated"


def test_parsed_payload_is_refused() -> None:
    fixture = _fixture()
    with pytest.raises(TypeError):
        verify_webhook(json.loads(fixture["body"]), fixture["headers"], SECRET)  # type: ignore[arg-type]


def _sign(body: str) -> dict:
    import hashlib
    import hmac

    digest = hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
    return {"Finatic-Signature": f"sha256={digest}"}


def test_signed_but_invalid_json_and_missing_timestamp() -> None:
    assert _reason("not json", _sign("not json"), now=NOW) == "invalid_payload"
    assert _reason("[1]", _sign("[1]"), now=NOW) == "invalid_payload"
    body = json.dumps({"eventId": "e"})
    assert _reason(body, _sign(body), now=NOW) == "missing_timestamp"


def test_legacy_occurred_at_shape_is_not_a_v1_payload() -> None:
    body = json.dumps({"event_id": "e", "occurred_at": "2026-12-12T15:04:05+00:00"})
    assert _reason(body, _sign(body), now=NOW) == "missing_timestamp"
    assert _reason(body, _sign(body), tolerance_seconds=None, now=NOW) == (
        "invalid_payload"
    )


def test_grouped_sync_fixture_decodes_end_to_end() -> None:
    """The live sender always sends data.completionEvidence (null here)."""
    fixture = _fixture("orders_sync_summary")
    event = verify_webhook(fixture["body"], fixture["headers"], SECRET, now=NOW)
    summary = event.data.actual_instance
    assert isinstance(summary, FDXSyncSummaryData)
    assert summary.completion_evidence is None
    assert summary.change_counts.actual_instance.fills_created == 3
    assert summary.result.cursor == "c_0001"
    assert decode_grouped_sync_webhook(event) is summary
    decoded = decode_grouped_sync_webhook(json.loads(fixture["body"]))
    assert decoded.batch_id == summary.batch_id


def _signed_variant(mutate) -> tuple[str, dict]:
    event = json.loads(_fixture("orders_sync_summary")["body"])
    mutate(event)
    body = json.dumps(event)
    return body, _sign(body)


def test_grouped_sync_accepts_completion_evidence_and_future_fields() -> None:
    def mutate(event: dict) -> None:
        event["futureEnvelopeField"] = {"x": 1}
        event["data"]["futureDataField"] = "kept"
        event["data"]["completionEvidence"] = {
            "historyCoverage": {
                "version": 1,
                "boundaryMode": "provider_retention",
                "initialRequest": True,
                "requestedLowerBound": "2026-11-12",
                "observedEarliestAt": "2026-11-13T00:00:00Z",
                "status": "complete",
                "futureReceiptField": True,
            },
            "persistenceAudit": {
                "version": 1,
                "status": "succeeded",
                "savedCount": 3,
                "persistedTerminalCount": 2,
                "persistedLifecycleCount": 1,
                "persistedFillCount": 3,
                "durableFillCount": 3,
            },
        }

    body, headers = _signed_variant(mutate)
    event = verify_webhook(body, headers, SECRET, now=NOW)
    summary = event.data.actual_instance
    assert isinstance(summary.completion_evidence, FDXSyncCompletionEvidence)
    assert summary.completion_evidence.persistence_audit.durable_fill_count == 3
    assert summary.additional_properties == {"futureDataField": "kept"}
    assert event.additional_properties == {"futureEnvelopeField": {"x": 1}}


def test_unknown_event_type_is_accepted_forward_compatibly() -> None:
    def mutate(event: dict) -> None:
        event["eventType"] = "account.future.event"
        event["data"] = {"anything": 1}

    body, headers = _signed_variant(mutate)
    assert "account.future.event" not in KNOWN_WEBHOOK_EVENT_TYPES
    event = verify_webhook(body, headers, SECRET, now=NOW)
    assert isinstance(event, FDXWebhookPayload)
    assert event.event_type == "account.future.event"
    assert not event.is_known_event_type
    assert event.data.actual_instance == {"anything": 1}


def test_known_contract_includes_fill_events() -> None:
    assert "order.fill.created" in KNOWN_WEBHOOK_EVENT_TYPES


def test_signed_body_that_breaks_the_model_is_invalid_payload() -> None:
    body, headers = _signed_variant(lambda e: e.pop("companyAccountId"))
    assert _reason(body, headers, now=NOW) == "invalid_payload"


def test_authentic_grouped_event_with_unknown_data_shape_is_not_rejected() -> None:
    """A valid signature on a grouped event whose data we cannot type must pass."""
    for mutate in (
        lambda e: e["data"].pop("result"),
        lambda e: e["data"]["changeCounts"].pop("fillsCreated"),
    ):
        body, headers = _signed_variant(mutate)
        event = verify_webhook(body, headers, SECRET, now=NOW)
        assert event.event_type == "account.orders.updated"
        assert event.grouped_sync_decode_error
    fixture = _fixture("orders_sync_summary")
    ok_event = verify_webhook(fixture["body"], fixture["headers"], SECRET, now=NOW)
    assert ok_event.grouped_sync_decode_error is None


def test_decoder_rejects_non_grouped_events() -> None:
    event = json.loads(_fixture("position_updated")["body"])
    with pytest.raises(ValueError, match="not a grouped-sync event"):
        decode_grouped_sync_webhook(event)
    grouped = json.loads(_fixture("orders_sync_summary")["body"])
    grouped["resource"]["resourceType"] = "transactions"
    with pytest.raises(ValueError, match="resourceType"):
        decode_grouped_sync_webhook(grouped)
