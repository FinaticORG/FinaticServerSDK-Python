"""verify_webhook against fixtures signed by the real sender.

``tests/fixtures/webhook-signature-fixtures.json`` was produced by
FinaticBackground's own ``sign_webhook_body_json`` / ``_webhook_wire_json``
(``src/outbound/webhooks/outbound_service.py``) over real
``FinaticWebhookOutboundPayload`` models; see
``scripts/generate_webhook_signature_fixtures.py``.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from finatic_server_python import WebhookVerificationError, verify_webhook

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
    assert event == json.loads(fixture["body"])
    assert event["eventId"] == fixture["headers"]["Finatic-Event-Id"]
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
    assert verify_webhook(fixture["body"], headers, SECRET, now=NOW)["eventType"] == (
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
    assert event["eventType"] == "account.orders.updated"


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


def test_legacy_occurred_at_is_used_for_window() -> None:
    body = json.dumps({"event_id": "e", "occurred_at": "2026-12-12T15:04:05+00:00"})
    assert verify_webhook(body, _sign(body), SECRET, now=NOW)["event_id"] == "e"  # type: ignore[typeddict-item]
