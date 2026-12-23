"""verify_webhook against fixtures signed by the real sender (v2 + v1 fallback).

``tests/fixtures/webhook-signature-fixtures.json`` is byte-identical in all 7
server SDKs and is produced by FinaticBackground's
``scripts/gen_webhook_signature_fixtures.py`` using the sender's own signing
code. ``cases[]`` drives most tests.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import pytest

from finatic_server_python.openapi.models.fdx_webhook_payload import FDXWebhookPayload
from finatic_server_python import (
    KNOWN_WEBHOOK_EVENT_TYPES,
    WebhookEvent,
    WebhookVerificationError,
    verify_webhook,
)

FIXTURES = json.loads(
    (Path(__file__).parents[1] / "fixtures/webhook-signature-fixtures.json").read_text(
        encoding="utf-8"
    )
)
SECRET = FIXTURES["secret"]
BY_NAME = {f["name"]: f for f in FIXTURES["fixtures"]}
FIRST = FIXTURES["fixtures"][0]
NOW = FIRST["sentAt"]


def _delivery(case: dict) -> tuple[str, dict]:
    fixture = BY_NAME[case["fixture"]]
    removed = {h.lower() for h in case.get("removeHeaders", [])}
    overrides = case.get("setHeaders", {})
    headers: dict[str, str] = {}
    merged = {**fixture["headers"], **overrides}
    for name, value in merged.items():
        if name.lower() in removed and name not in overrides:
            continue
        style = case.get("headerNameCase")
        key = name.lower() if style == "lower" else name.upper() if style == "upper" else name
        headers[key] = value
    return fixture["body"] + case.get("bodySuffix", ""), headers


@pytest.mark.parametrize("case", FIXTURES["cases"], ids=lambda c: c["name"])
def test_shared_cases(case: dict) -> None:
    body, headers = _delivery(case)
    run = lambda: verify_webhook(  # noqa: E731
        body, headers, case["secrets"], case["tolerance"], now=case["now"]
    )
    if case["expect"] == "ok":
        event = run()
        assert event.event_id == json.loads(body)["eventId"]
    else:
        with pytest.raises(WebhookVerificationError) as info:
            run()
        assert info.value.reason == case["expect"]


@pytest.mark.parametrize("fixture", FIXTURES["fixtures"], ids=lambda f: f["name"])
def test_sender_signed_fixtures_verify(fixture: dict) -> None:
    event = verify_webhook(fixture["body"], fixture["headers"], SECRET, now=NOW)
    assert isinstance(event, FDXWebhookPayload)
    assert isinstance(event, WebhookEvent)
    assert event.is_known_event_type or fixture["name"].startswith("sync_succeeded")
    assert event.additional_properties == {}
    verify_webhook(fixture["body"].encode("utf-8"), fixture["headers"], SECRET, now=NOW)


def test_window_is_on_send_time_not_event_time() -> None:
    event = verify_webhook(FIRST["body"], FIRST["headers"], SECRET, 300, now=NOW)
    assert event.created_at.timestamp() < NOW - 6 * 86400


def test_secret_may_be_a_tuple() -> None:
    verify_webhook(FIRST["body"], FIRST["headers"], (FIXTURES["wrongSecret"], SECRET), now=NOW)


def test_parsed_payload_is_refused() -> None:
    with pytest.raises(TypeError):
        verify_webhook(json.loads(FIRST["body"]), FIRST["headers"], SECRET)  # type: ignore[arg-type]


def test_empty_secret_is_refused() -> None:
    with pytest.raises(ValueError):
        verify_webhook(FIRST["body"], FIRST["headers"], [])


def _sign_v1(body: str) -> dict:
    digest = hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
    return {"Finatic-Signature": f"sha256={digest}"}


def test_signed_but_invalid_json_or_non_object() -> None:
    for body in ("not json", "[1]"):
        with pytest.raises(WebhookVerificationError) as info:
            verify_webhook(body, _sign_v1(body), SECRET)
        assert info.value.reason == "invalid_payload"


def _signed_variant(mutate) -> tuple[str, dict]:
    event = json.loads(FIRST["body"])
    mutate(event)
    body = json.dumps(event)
    return body, _sign_v1(body)


def test_unknown_event_type_is_accepted_forward_compatibly() -> None:
    def mutate(event: dict) -> None:
        event["eventType"] = "account.future.event"
        event["data"] = {"anything": 1}

    body, headers = _signed_variant(mutate)
    assert "account.future.event" not in KNOWN_WEBHOOK_EVENT_TYPES
    event = verify_webhook(body, headers, SECRET)
    assert event.event_type == "account.future.event"
    assert not event.is_known_event_type


def test_known_contract_is_the_19_event_catalog() -> None:
    assert "order.fill.created" in KNOWN_WEBHOOK_EVENT_TYPES
    assert "account.risk.updated" in KNOWN_WEBHOOK_EVENT_TYPES
    assert "account.sync.recent_ready" in KNOWN_WEBHOOK_EVENT_TYPES
    assert "account.orders.updated" not in KNOWN_WEBHOOK_EVENT_TYPES
    assert "account.transactions.updated" not in KNOWN_WEBHOOK_EVENT_TYPES
    assert len(KNOWN_WEBHOOK_EVENT_TYPES) == 19


def test_signed_body_that_breaks_the_model_is_invalid_payload() -> None:
    body, headers = _signed_variant(lambda e: e.pop("companyAccountId"))
    with pytest.raises(WebhookVerificationError) as info:
        verify_webhook(body, headers, SECRET)
    assert info.value.reason == "invalid_payload"
