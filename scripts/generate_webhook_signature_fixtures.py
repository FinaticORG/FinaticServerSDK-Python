"""Generate tests/fixtures/webhook-signature-fixtures.json with the sender's own code.

This runs inside a FinaticBackground checkout (its venv has the pinned
finatic-core), not in this repo:

    cd FinaticBackground && .venv/bin/python /path/to/this/script <secret> \
        > webhook-signature-fixtures.json

``<secret>`` is the test-only value stored under ``secret`` in the fixture
file (64 hex chars, like FinaticWeb's ``randomBytes(32).toString('hex')``).

It signs real FinaticWebhookOutboundPayload bodies with
``src.outbound.webhooks.outbound_service.sign_webhook_body_json`` and
``_webhook_wire_json`` (the exact bytes ``deliver_to_target`` sends).
"""
import contextlib, datetime, io, json, sys
from uuid import UUID

with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    import logging
    logging.disable(logging.CRITICAL)
    from finatic_core.core.standard_models.outbound_webhook_models import (
        FinaticWebhookOutboundPayload,
    )
    from src.outbound.webhooks.outbound_service import (
        _webhook_wire_json,
        sign_webhook_body_json,
    )

SECRET = sys.argv[1]  # test-only secret; pass the "secret" recorded in the fixture file
CREATED = datetime.datetime(2026, 12, 12, 15, 4, 5, 123456, tzinfo=datetime.UTC)

payloads = {
    "position_updated": FinaticWebhookOutboundPayload(
        event_id="evt_0f8e2b1c-4a5d-4c3b-9e7f-1a2b3c4d5e6f",
        event_type="account.position.updated",
        created_at=CREATED,
        environment="live",
        company_account_id="9b2d1c4e-7f60-4a1b-8c3d-2e5f6a7b8c9d",
        account_id="acct_7c1d2e3f",
        grant_id="grant_4a5b6c7d",
        resource={
            "resource_type": "positions",
            "resource_id": "pos_123",
            "account_id": "acct_7c1d2e3f",
            "grant_id": "grant_4a5b6c7d",
        },
        data={"symbol": "AAPL", "quantity": "10", "note": "café – über"},
    ),
    "orders_sync_summary": FinaticWebhookOutboundPayload(
        event_id="evt_5d6e7f80-1a2b-4c3d-8e9f-0a1b2c3d4e5f",
        event_type="account.orders.updated",
        created_at=CREATED,
        environment="sandbox",
        company_account_id="9b2d1c4e-7f60-4a1b-8c3d-2e5f6a7b8c9d",
        account_id="acct_7c1d2e3f",
        grant_id="grant_4a5b6c7d",
        resource={
            "resource_type": "orders",
            "resource_id": "acct_7c1d2e3f",
            "account_id": "acct_7c1d2e3f",
            "grant_id": "grant_4a5b6c7d",
        },
        data={
            "batchId": UUID("1c2d3e4f-5a6b-4c7d-8e9f-a0b1c2d3e4f5"),
            "origin": "poll",
            "completedAt": CREATED,
            "changeCounts": {"created": 2, "updated": 1, "deleted": 0, "unchanged": 5, "fillsCreated": 3},
            "result": {
                "resourceUrl": "/api/v1/accounts/acct_7c1d2e3f/orders?syncBatchId=1c2d3e4f-5a6b-4c7d-8e9f-a0b1c2d3e4f5",
                "cursor": "c_0001",
            },
        },
    ),
}

out = {
    "generator": "FinaticBackground src/outbound/webhooks/outbound_service.py "
    "sign_webhook_body_json + _webhook_wire_json (finatic-core 41c604b5)",
    "secret": SECRET,
    "fixtures": [],
}
for name, body in payloads.items():
    body_json = _webhook_wire_json(body)
    signature = sign_webhook_body_json(body_json, SECRET)
    timestamp = body.created_at.isoformat()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Finatic-Webhooks/3.0",
        "Finatic-Event-Id": body.event_id,
        "Finatic-Timestamp": timestamp,
        "X-Finatic-Event": body.event_type,
        "X-Finatic-Event-Id": body.event_id,
        "X-Finatic-Timestamp": timestamp,
        "X-Finatic-Delivery": "live",
        "Finatic-Signature": f"sha256={signature}",
        "X-Finatic-Signature": f"sha256={signature}",
    }
    out["fixtures"].append(
        {"name": name, "body": body_json, "headers": headers, "createdAt": json.loads(body_json)["createdAt"]}
    )
json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
sys.stdout.write("\n")
