"""The decimal rule (COV15-04): tests/conformance/decimal.json through every real decode and encode path.

Money, price, quantity, balance, fee and rate values never pass through a binary float: the REST model
decode, the webhook decode and the realtime event decode keep every digit, and an order body writes the
exact digits as a JSON number. The vectors come from FinaticORG/.github `sdk-conformance/`; a failure here
is a bug in the SDK, not in the vector.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from multidict import CIMultiDict

from finatic_server_python.openapi import decimal_json
from finatic_server_python.openapi.api_client import ApiClient
from finatic_server_python.openapi.configuration import Configuration
from finatic_server_python import verify_webhook
from finatic_server_python.FinaticServer import FinaticServer
from finatic_server_python.realtime import RealtimeClient, RealtimeTicket
from tests.unit.test_client import ACCT, ORDER_RESULT
from tests.unit.test_realtime import FakeSocket, settle

VECTORS = json.loads(
    (Path(__file__).parents[1] / "conformance" / "decimal.json").read_text(encoding="utf-8")
)
PARSE = VECTORS["parse"]
SERIALIZE = VECTORS["serialize"]
SERIALIZE_FLOAT = VECTORS["serialize_float"]
HOOKS = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "webhook-signature-fixtures.json").read_text(encoding="utf-8")
)


def members(vector: str) -> str:
    """The members of the vector's JSON object, as raw text (the digits are never re-encoded)."""
    assert vector.startswith("{") and vector.endswith("}")
    return vector[1:-1]


def value_at(obj: Any, case: dict[str, Any]) -> Any:
    """The value the case names: `field`, every key of `fields`, or the `path`."""
    if "path" in case:
        for step in case["path"]:
            obj = obj[step]
        return obj
    return obj[case["field"]]


def as_decimal(value: Any) -> Decimal:
    """Compare as a decimal value (scale is not part of the contract), never through a float."""
    assert not isinstance(value, float), f"binary float {value!r}"
    assert isinstance(value, (Decimal, int, str)) and not isinstance(value, bool), repr(value)
    return Decimal(str(value))


def expectations(case: dict[str, Any]) -> list[tuple[Any, str]]:
    """[(selector, expected)] for a case: one field/path, or every entry of `fields`."""
    if "fields" in case:
        return [({"field": name}, text) for name, text in case["fields"].items()]
    return [(case, case["expect"])]


# -- REST model decode (the generated ApiClient) ---------------------------------------------------


def leg_base() -> dict[str, Any]:
    return {
        "assetType": "equity",
        "legIndex": 0,
        "securityId": "AAPL",
        "securityIdType": "SYMBOL",
        "side": "BUY",
        "quantity": 1,
    }


def raw_members(base: dict[str, Any], skip: set[str]) -> str:
    return ",".join(f'"{k}":{json.dumps(v)}' for k, v in base.items() if k not in skip)


def fill_base() -> dict[str, Any]:
    return {
        "assetType": "equity",
        "executedAt": "2026-12-12T15:04:05Z",
        "fillId": "f1",
        "orderId": "o1",
        "price": 1,
        "quantity": 1,
        "securityId": "AAPL",
        "securityIdType": "SYMBOL",
        "side": "BUY",
    }


def rest_document(case: dict[str, Any]) -> tuple[str, str]:
    """(model name, JSON text) with the vector's raw text spliced into a valid model body."""
    vector = case["json"]
    keys = set(json.loads(vector))
    if "path" in case:  # legs[0].quantity on a broker order
        leg = raw_members(leg_base(), {"quantity"})
        text = vector.replace('"legs":[{', '"legs":[{' + leg + ",", 1)
        base = {"accountId": "a1", "orderId": "o1", "status": "FILLED"}
        return "FDXBrokerOrder", "{" + raw_members(base, {"legs"}) + "," + text[1:]
    if keys <= {"limitPrice", "stopPrice"}:
        return "FDXOrderLeg", "{" + raw_members(leg_base(), keys) + "," + members(vector) + "}"
    if keys == {"balance"}:
        base = {"accountId": "a1", "balanceId": "b1", "balanceType": "CURRENT"}
        text = vector.replace('"balance"', '"currentBalance"', 1)
        return "FDXV1Balance", "{" + raw_members(base, set()) + "," + members(text) + "}"
    return "FDXBrokerOrderFill", "{" + raw_members(fill_base(), keys) + "," + members(vector) + "}"


def plain(value: Any) -> Any:
    """The decimal an anyOf wrapper (`Price`, `Currentbalance`, ...) holds."""
    return getattr(value, "actual_instance", value)


def rest_values(model: Any, case: dict[str, Any]) -> dict[str, Any]:
    if "path" in case:
        return {case["path"][0]: [{case["path"][2]: plain(model.legs[0].quantity)}]}
    out: dict[str, Any] = {}
    for selector, _ in expectations(case):
        name = selector["field"]
        attr = {"balance": "current_balance"}.get(name)
        if attr is None:
            attr = "".join("_" + c.lower() if c.isupper() else c for c in name)
        out[name] = plain(getattr(model, attr))
    return out


@pytest.mark.parametrize("case", PARSE, ids=lambda c: c["name"])
def test_rest_model_decode_keeps_every_digit(case: dict[str, Any]) -> None:
    name, text = rest_document(case)
    client = ApiClient(Configuration(host="https://api.example"))
    response = SimpleNamespace(
        status=200,
        reason="OK",
        data=text.encode(),
        headers=CIMultiDict({"content-type": "application/json"}),
    )
    model = client.response_deserialize(response, {"200": name}).data
    values = rest_values(model, case)
    if "path" in case:
        assert as_decimal(values[case["path"][0]][0][case["path"][2]]) == Decimal(case["expect"])
        return
    for selector, expected in expectations(case):
        assert as_decimal(values[selector["field"]]) == Decimal(expected)


def test_rest_model_dumps_back_the_same_digits() -> None:
    """A decoded model written out again (`to_json`) must not round."""
    text = '{"assetType":"%s","legIndex":0,"securityId":"AAPL","securityIdType":"%s","side":"%s","quantity":0.1000000000000000055511}' % (
        "equity",
        "SYMBOL",
        "BUY",
    )
    from finatic_server_python.openapi.models.fdx_order_leg import FDXOrderLeg

    leg = FDXOrderLeg.from_json(text)
    assert leg is not None and "0.1000000000000000055511" in leg.to_json()


# -- webhook decode ----------------------------------------------------------------------------------


def signed_webhook(data_members: str) -> tuple[str, dict[str, str]]:
    base = json.loads(HOOKS["fixtures"][0]["body"])
    base.pop("data")
    head = json.dumps(base, separators=(",", ":"))
    body = head[:-1] + ',"data":{' + data_members + "}}"
    digest = hmac.new(HOOKS["secret"].encode(), body.encode(), hashlib.sha256).hexdigest()
    return body, {"Finatic-Signature": f"sha256={digest}"}


@pytest.mark.parametrize("case", PARSE, ids=lambda c: c["name"])
def test_webhook_decode_keeps_every_digit(case: dict[str, Any]) -> None:
    body, headers = signed_webhook(members(case["json"]))
    event = verify_webhook(body, headers, HOOKS["secret"], tolerance_seconds=None)
    data = event.data.actual_instance if hasattr(event.data, "actual_instance") else event.data
    data = data.to_dict() if hasattr(data, "to_dict") else data
    for selector, expected in expectations(case):
        assert as_decimal(value_at(data, selector)) == Decimal(expected)


# -- realtime event decode -------------------------------------------------------------------------


class RawSocket(FakeSocket):
    """Delivers a str frame untouched (the wire text), so the client's own decoder sees the raw digits."""

    async def recv(self) -> str:  # type: ignore[override]
        item = await self.inbox.get()
        if isinstance(item, str):
            return item
        return await super_recv(self, item)


async def super_recv(sock: FakeSocket, item: Any) -> str:
    if isinstance(item, int):
        from finatic_server_python.realtime import RealtimeSocketClosed

        raise RealtimeSocketClosed(item)
    return json.dumps(item)


@pytest.mark.parametrize("case", PARSE, ids=lambda c: c["name"])
def test_realtime_event_decode_keeps_every_digit(case: dict[str, Any]) -> None:
    async def scenario() -> dict[str, Any]:
        sockets: list[RawSocket] = []

        async def get_ticket() -> RealtimeTicket:
            return RealtimeTicket("tk1", "wss://rt.example/ws")

        async def factory(url: str) -> RawSocket:
            sock = RawSocket()
            sockets.append(sock)
            return sock

        async def sleep(seconds: float) -> None:
            if seconds >= 10:
                await asyncio.Event().wait()
            await asyncio.sleep(0)

        client = RealtimeClient(get_ticket, socket_factory=factory, sleep=sleep, random_fn=lambda: 1.0)
        got: list[dict[str, Any]] = []
        sub = client.subscribe(got.append, events=["order.updated"], accounts=["a1"])
        await settle()
        sockets[0].push('{"type":"ready","latestSequence":5,"heartbeatSeconds":30.5}')
        await settle()
        frame = (
            '{"type":"event","sequence":6,"subscriptionId":"%s","event":{"eventId":"e1",%s}}'
            % (sub.id, members(case["json"]))
        )
        sockets[0].push(frame)
        await settle()
        sub.unsubscribe()
        await settle()
        assert client.status == "closed" and len(got) == 1
        return got[0]["event"]

    event = asyncio.run(scenario())
    for selector, expected in expectations(case):
        assert as_decimal(value_at(event, selector)) == Decimal(expected)


# -- order body encode -----------------------------------------------------------------------------


@pytest.mark.parametrize("case", SERIALIZE, ids=lambda c: c["name"])
def test_order_body_writes_the_exact_digits(case: dict[str, Any]) -> None:
    """Through the real generated REST layer; only the aiohttp session underneath is replaced."""
    sent: list[dict[str, Any]] = []

    class Response:
        status = 200
        reason = "OK"
        headers = CIMultiDict({"content-type": "application/json"})

        async def read(self) -> bytes:
            return json.dumps({"success": {"data": ORDER_RESULT, "meta": None}, "error": None}).encode()

    class Session:
        async def request(self, **args: Any) -> Response:
            sent.append(args)
            return Response()

    client = FinaticServer("fntc_test", {"base_url": "https://api.example", "max_retries": 0})
    rest = client.api_client.rest_client
    rest.pool_manager = Session()
    rest.retries = None
    order = {"symbol": "AAPL", "assetType": "equity", "price": Decimal(case["value"])}
    asyncio.run(client.create_account_order(ACCT, order, idempotency_key="k1"))
    wire = sent[0]["data"]
    assert isinstance(wire, str)
    assert f'"price": {case["expect_wire_number"]}' in wire, wire
    assert decimal_json.loads(wire)["order"]["price"] == Decimal(case["value"])


@pytest.mark.parametrize("case", SERIALIZE_FLOAT, ids=lambda c: c["name"])
def test_a_native_float_is_written_as_its_shortest_digits(case: dict[str, Any]) -> None:
    """Floats are accepted on input (compatibility) and converted by the shortest round-trip rule."""
    wire = decimal_json.dumps({"order": {"price": float(case["double"])}})
    assert wire == '{"order": {"price": %s}}' % case["expect_wire_number"], wire


@pytest.mark.parametrize("text", VECTORS["serialize_float_reject"])
def test_a_non_finite_float_is_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        decimal_json.dumps({"price": float(text)})


def test_a_decimal_written_never_becomes_a_string_or_a_float() -> None:
    assert decimal_json.dumps({"p": Decimal("12345678901234567.89"), "s": "x"}) == '{"p": 12345678901234567.89, "s": "x"}'
    assert decimal_json.dumps({"p": Decimal("1E+2")}) == '{"p": 100}'
    with pytest.raises(ValueError):
        decimal_json.dumps({"p": Decimal("NaN")})


def test_a_string_that_looks_like_the_marker_stays_a_string() -> None:
    lookalike = "\x00dec:0123456789abcdef:1"
    wire = decimal_json.dumps({"s": lookalike, "d": Decimal("1.5")})
    assert json.loads(wire) == {"s": lookalike, "d": 1.5}


def test_the_realtime_heartbeat_accepts_a_decimal_interval() -> None:
    """`heartbeatSeconds: 30.5` now arrives as a Decimal; it must still set the ping interval."""

    async def scenario() -> None:
        sockets: list[RawSocket] = []
        intervals: list[Any] = []

        async def get_ticket() -> RealtimeTicket:
            return RealtimeTicket("tk1", "wss://rt.example/ws")

        async def factory(url: str) -> RawSocket:
            sock = RawSocket()
            sockets.append(sock)
            return sock

        async def sleep(seconds: float) -> None:
            intervals.append(seconds)
            if seconds >= 10:
                await asyncio.Event().wait()
            await asyncio.sleep(0)

        client = RealtimeClient(get_ticket, socket_factory=factory, sleep=sleep, random_fn=lambda: 1.0)
        client.subscribe(lambda _: None, events=["order.updated"], accounts=["a1"])
        await settle()
        sockets[0].push('{"type":"ready","latestSequence":5,"heartbeatSeconds":12.5}')
        await settle()
        assert 12.5 in intervals

    asyncio.run(scenario())
