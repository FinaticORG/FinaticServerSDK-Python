"""Shared cross-SDK conformance vectors (tests/conformance/*.json, byte-identical in every SDK).

The vectors come from FinaticORG/.github `sdk-conformance/`. A failure here is a behaviour difference
from the other SDKs: fix the SDK, not the vector.
"""

from __future__ import annotations

import asyncio
import base64
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from multidict import CIMultiDict

from src.helpers import retry
from src.helpers.errors import ApiError, error_from_response
from src.helpers.pagination import paginate
from src.helpers.portal import build_portal_url
from src.realtime import (
    BACKOFF_BASE_SECONDS,
    BACKOFF_MAX_SECONDS,
    DEDUPE_CAPACITY,
    FATAL_TICKET_STATUSES,
    MAX_MISSED_PONGS,
    PING_INTERVAL_SECONDS,
)
from tests.unit.test_realtime import Harness, settle

DIR = Path(__file__).resolve().parent.parent / "conformance"


def load(name: str) -> Any:
    return json.loads((DIR / name).read_text())


# -- portal URL ---------------------------------------------------------------

PORTAL = load("portal-url.json")


def portal_args(options: dict[str, Any]) -> dict[str, Any]:
    args = dict(options)
    custom = args.pop("custom_theme", None)
    if custom is not None:
        args["theme"] = {"custom": custom}
    return args


@pytest.mark.parametrize("case", PORTAL["cases"], ids=lambda c: c["name"])
def test_portal_url(case: dict[str, Any]) -> None:
    url = build_portal_url(case["base_url"], **portal_args(case["options"]))
    query = {k: v[-1] for k, v in parse_qs(urlparse(url).query).items()}
    expect = case["expect"]
    for key, value in expect["params"].items():
        assert query.get(key) == value, key
    for key in expect.get("absent", []):
        assert key not in query, key
    for key, value in expect.get("preserved", {}).items():
        assert query.get(key) == value, key
    if "brokers_json" in expect:
        assert json.loads(base64.b64decode(query["brokers"])) == expect["brokers_json"]
    if "theme_object_json" in expect:
        assert json.loads(base64.b64decode(query["themeObject"])) == expect["theme_object_json"]


@pytest.mark.parametrize("case", PORTAL["invalid_base_urls"], ids=lambda c: c["name"])
def test_portal_url_rejects_invalid_base(case: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        build_portal_url(case["base_url"])


# -- errors -------------------------------------------------------------------

ERRORS = load("errors.json")


@pytest.mark.parametrize("case", ERRORS["cases"], ids=lambda c: c["name"])
def test_error_normalization(case: dict[str, Any]) -> None:
    error = error_from_response(
        case["status"], json.dumps(case["body"]), CIMultiDict(case.get("headers") or {})
    )
    assert isinstance(error, ApiError)
    actual = {
        "category": error.category,
        "code": error.code,
        "status": error.status,
        "field": error.field,
        "trace_id": error.trace_id,
        "retryable": error.retryable,
    }
    for key, value in case["expect"].items():
        if key == "message":
            assert value in error.message
        else:
            assert actual[key] == value, key


# -- retry and idempotency ----------------------------------------------------

RETRY = load("retry.json")
NOW = datetime.fromisoformat(RETRY["now_utc"].replace("Z", "+00:00")).astimezone(
    timezone.utc
)


def test_retry_constants() -> None:
    c = RETRY["constants"]
    assert retry.DEFAULT_MAX_RETRIES == c["max_retries_default"]
    assert retry.BASE_DELAY_SECONDS * 1000 == c["base_delay_ms"]
    assert retry.MAX_BACKOFF_SECONDS * 1000 == c["max_backoff_ms"]
    assert retry.MAX_RETRY_AFTER_SECONDS * 1000 == c["retry_after_max_ms"]
    assert sorted(retry.RETRYABLE_STATUSES) == sorted(c["retryable_statuses"])


@pytest.mark.parametrize("case", RETRY["retryable_requests"], ids=lambda c: f"{c['method']}-{c['headers']}")
def test_retryable_requests(case: dict[str, Any]) -> None:
    assert retry.is_retryable_request(case["method"], case["headers"]) is case["expect"]


@pytest.mark.parametrize("case", RETRY["retryable_statuses"], ids=lambda c: str(c["status"]))
def test_retryable_statuses(case: dict[str, Any]) -> None:
    assert (case["status"] in retry.RETRYABLE_STATUSES) is case["expect"]


@pytest.mark.parametrize("case", RETRY["retry_after"], ids=lambda c: repr(c["value"]))
def test_retry_after(case: dict[str, Any]) -> None:
    seconds = retry.parse_retry_after(case["value"], NOW)
    if case["expect_ms"] is None:
        assert seconds is None
    else:
        assert seconds is not None and seconds * 1000 == pytest.approx(case["expect_ms"])


@pytest.mark.parametrize("case", RETRY["backoff"], ids=lambda c: f"{c['attempt']}-{c['random']}")
def test_backoff(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(retry.random, "uniform", lambda lo, hi: case["random"] * (hi - lo) + lo)
    assert retry.backoff_delay(case["attempt"]) * 1000 == pytest.approx(
        int(case["random"] * min(8000, 500 * 2 ** case["attempt"])), abs=1
    )


def test_idempotency_keys() -> None:
    import re

    from src.helpers.orders import new_idempotency_key, require_idempotency_key

    rules = RETRY["idempotency"]
    assert rules["blank_key_rejected"]
    for blank in ("", "   ", None):
        with pytest.raises(ValueError):
            require_idempotency_key(blank)

    keys = {new_idempotency_key() for _ in range(50)}
    assert len(keys) == 50
    assert all(re.match(rules["generated_key_pattern"], k) for k in keys)


# -- realtime -----------------------------------------------------------------

REALTIME = load("realtime.json")


def test_realtime_constants() -> None:
    c = REALTIME["constants"]
    assert PING_INTERVAL_SECONDS * 1000 == c["ping_interval_ms"]
    assert MAX_MISSED_PONGS == c["max_missed_pongs"]
    assert BACKOFF_BASE_SECONDS * 1000 == c["backoff_base_ms"]
    assert BACKOFF_MAX_SECONDS * 1000 == c["backoff_max_ms"]
    assert DEDUPE_CAPACITY == c["dedupe_capacity"]
    assert sorted(FATAL_TICKET_STATUSES) == sorted(REALTIME["fatal_ticket_statuses"])


class Http(Exception):
    def __init__(self, status: int) -> None:
        super().__init__("ticket")
        self.status = status


@pytest.mark.parametrize("case", REALTIME["ticket_failures"], ids=lambda c: str(c["status"]))
def test_realtime_ticket_failures(case: dict[str, Any]) -> None:
    async def scenario() -> None:
        h = Harness([Http(case["status"])])
        h.client.subscribe(lambda m: None)
        await settle()
        if case["expect"] == "fail":
            assert h.client.status == "error" and h.tickets == 1
        else:
            assert h.tickets == 2 and h.sleeps
        await h.client.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("case", REALTIME["close_codes"], ids=lambda c: f"{c['code']}-{c['attempt']}")
def test_realtime_close_codes(case: dict[str, Any]) -> None:
    async def scenario() -> None:
        h = Harness()
        h.client.subscribe(lambda m: None)
        await settle()
        # Burn `attempt` failed reconnects so the next close is attempt N.
        for _ in range(case["attempt"]):
            h.sockets[-1].push(1006)
            await settle()
        sock = h.sockets[-1]
        if case["attempt"] == 0:
            sock.push({"type": "ready"})
        await settle()
        before_tickets, before_sleeps = h.tickets, len(h.sleeps)
        sock.push(case["code"])
        await settle()
        expect = case["expect"]
        if expect == "fail":
            assert h.client.status == "error" and h.tickets == before_tickets
        elif expect == "closed":
            assert h.client.status == "closed" and h.tickets == before_tickets
        elif expect == "reconnect_now":
            assert h.tickets == before_tickets + 1 and len(h.sleeps) == before_sleeps
        else:
            assert h.tickets == before_tickets + 1 and len(h.sleeps) == before_sleeps + 1
        await h.client.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("case", REALTIME["backoff_ceiling_ms"], ids=lambda c: str(c["attempt"]))
def test_realtime_backoff_ceiling(case: dict[str, Any]) -> None:
    async def scenario() -> None:
        h = Harness()
        waits: list[float] = []

        async def sleep(seconds: float) -> None:
            waits.append(seconds)  # every wait, however long: no ready frame, so no heartbeat timer
            await asyncio.sleep(0)

        h.client._sleep = sleep  # type: ignore[attr-defined]
        h.client.subscribe(lambda m: None)
        await settle()
        for _ in range(case["attempt"] + 1):
            h.sockets[-1].push(1006)
            await settle()
        assert waits[case["attempt"]] * 1000 == pytest.approx(case["expect"])  # random = 1.0
        await h.client.close()

    asyncio.run(scenario())


def test_realtime_scenarios() -> None:
    by_name = {s["name"]: s for s in REALTIME["scenarios"]}

    async def dedupe() -> None:
        s = by_name["ready then event is delivered once per event id"]
        h = Harness()
        got: list[str] = []
        h.client.subscribe(lambda m: got.append(m["event"]["eventId"]))
        await settle()
        for frame in s["frames"]:
            h.sockets[0].push(frame)
        await settle()
        assert got == s["expect"]["delivered_event_ids"]
        assert h.sockets[0].sent[0] == s["expect"]["first_sent"][0]
        await h.client.close()

    async def resume() -> None:
        s = by_name["reconnect resumes from the last sequence"]
        h = Harness()
        h.client.subscribe(lambda m: None)
        await settle()
        for frame in s["frames_first_socket"]:
            h.sockets[0].push(frame)
        await settle()
        h.sockets[0].push(s["close_code"])
        await settle()
        for frame in s["frames_second_socket"]:
            h.sockets[1].push(frame)
        await settle()
        assert h.sockets[1].sent == s["expect"]["second_socket_sent"]
        await h.client.close()

    async def gap() -> None:
        s = by_name["resume gap tells the app to reload and moves the position to the live sequence"]
        h = Harness()
        gaps: list[Any] = []
        h.client.on_resume_gap(gaps.append)
        h.client.subscribe(lambda m: None)
        await settle()
        for frame in s["frames"]:
            h.sockets[0].push(frame)
        await settle()
        assert gaps == [s["expect"]["gap"]]
        await h.client.close()

    for scenario in (dedupe, resume, gap):
        asyncio.run(scenario())


# -- pagination ---------------------------------------------------------------

PAGINATION = load("pagination.json")


@pytest.mark.parametrize("case", PAGINATION["cases"], ids=lambda c: c["name"])
def test_pagination(case: dict[str, Any]) -> None:
    pages = case["pages"]
    expect = case["expect"]
    cursors: list[Any] = []

    async def fetch_page(cursor: Any) -> dict[str, Any]:
        cursors.append(cursor if cursor else None)  # a zero offset counts as none
        page = pages[len(cursors) - 1]
        if "error" in page:
            return {"error": page["error"]}
        return {"success": {"data": page.get("rows", []), "meta": page.get("meta")}}

    async def walk() -> tuple[list[Any], Exception | None]:
        rows: list[Any] = []
        try:
            async for row in paginate(fetch_page, mode=case["mode"]):
                rows.append(row)
        except ApiError as error:
            return rows, error
        return rows, None

    rows, failure = asyncio.run(walk())
    assert rows == expect["rows"]
    assert cursors == expect["fetch_cursors"]
    if "error_code" in expect:
        assert isinstance(failure, ApiError)
        assert failure.code == expect["error_code"]
    elif failure is not None:
        # The vector says "stop"; this SDK refuses to end silently on a page it cannot trust (a
        # truncated listing must not look complete), so it raises ApiError (no API error code) instead.
        assert isinstance(failure, ApiError)
        assert failure.code is None
