"""Verify a Finatic webhook delivery (framework-agnostic)."""

from __future__ import annotations

import os
from collections.abc import Mapping

from finatic_server_python import WebhookVerificationError, verify_webhook


def handle(raw_body: bytes, headers: Mapping[str, str]) -> tuple[int, str]:
    """Return ``(http_status, text)`` for one delivery. Pass the RAW body."""
    try:
        event = verify_webhook(raw_body, headers, os.environ["FINATIC_WEBHOOK_SECRET"])
    except WebhookVerificationError as error:
        return 400, error.reason
    # Delivery is at-least-once: deduplicate on event.event_id.
    print(event.event_type, event.event_id)
    return 200, "ok"
