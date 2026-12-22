"""The call shape is the same in every Finatic SDK: groups and methods come from the one map.

``tests/conformance/method-map.json`` is vendored byte-identical from FinaticORG/.github
(``sdk-conformance/method-map.json``). A missing group or method, an extra one, or a
different name fails here; the curated spec must carry exactly the map's operation ids.
"""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path
from typing import Any

import pytest

from finatic_server_python import FinaticServer, PagedList, page_meta
from tests.unit._fakes import make_client, ok
from tests.unit.test_helper_parity import ACCT, run

ROOT = Path(__file__).resolve().parents[2]
MAP: dict[str, Any] = json.loads((ROOT / "tests/conformance/method-map.json").read_text())["operations"]
PROFILE = "server"
# `realtime` is the socket helper on FinaticServer; its generated ticket group stays private.
PRIVATE_GROUPS = {"realtime"}


def snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).replace("-", "_").lower()


EXPECTED = sorted(
    (snake(e["group"]), snake(e["method"])) for e in MAP.values() if PROFILE in e["profiles"]
)
GROUPS = sorted({g for g, _ in EXPECTED})
CLIENT = FinaticServer("fntc_test")


def group_object(group: str) -> Any:
    return CLIENT._realtime_api if group in PRIVATE_GROUPS else getattr(CLIENT, group)


@pytest.mark.parametrize(("group", "method"), EXPECTED, ids=lambda v: str(v))
def test_every_mapped_method_is_a_callable_coroutine(group: str, method: str) -> None:
    assert inspect.iscoroutinefunction(getattr(group_object(group), method))


@pytest.mark.parametrize("group", GROUPS)
def test_group_has_no_methods_outside_the_map(group: str) -> None:
    allowed = {m for g, m in EXPECTED if g == group}
    public = {
        name
        for name, member in inspect.getmembers(type(group_object(group)), inspect.isfunction)
        if not name.startswith("_") and not name.endswith(("_with_http_info", "_without_preload_content"))
    }
    assert public == allowed


def test_client_exposes_exactly_the_mapped_groups() -> None:
    from finatic_server_python.openapi import api as generated

    classes = {
        n for n in dir(generated) if n.endswith("Api") and inspect.isclass(getattr(generated, n))
    }
    assert {snake(n.removesuffix("Api")) for n in classes} == set(GROUPS)
    for group in set(GROUPS) - PRIVATE_GROUPS:
        assert hasattr(CLIENT, group)


def test_curated_spec_operation_ids_are_the_map() -> None:
    spec = json.loads((ROOT / "spec/curated/server.json").read_text())
    seen = {}
    for item in spec["paths"].values():
        for op in item.values():
            if isinstance(op, dict) and "operationId" in op:
                seen[op["x-finatic-operation-id"]] = (op["tags"], op["operationId"])
    assert seen == {k: ([e["group"]], e["method"]) for k, e in MAP.items() if PROFILE in e["profiles"]}


def test_list_call_returns_rows_and_keeps_page_meta() -> None:
    rows = [{"accountId": ACCT, "orderId": "o1", "status": "NEW"}]
    client, _, _ = make_client([ok(rows, {"limit": 50, "has_more": True, "next_page_token": "x"})])
    result = run(client.orders.list(ACCT))
    assert isinstance(result, PagedList) and [o.order_id for o in result] == ["o1"]
    assert page_meta(result) == {"limit": 50, "has_more": True, "next_page_token": "x"}


def _params(group: str, method: str) -> list[inspect.Parameter]:
    params = list(inspect.signature(getattr(group_object(group), method)).parameters.values())
    return [p for p in params if not p.name.startswith("_")]


def _py_name(name: str) -> str:
    # The generator renames the reserved word `from`; nothing else is renamed.
    return "var_from" if name == "from" else snake(name)


MAPPED = [(snake(e["group"]), snake(e["method"]), e) for e in MAP.values() if PROFILE in e["profiles"]]


@pytest.mark.parametrize(("group", "method", "entry"), MAPPED, ids=lambda v: v if isinstance(v, str) else "")
def test_parameters_are_the_maps_positional_list_then_optional_keywords(
    group: str, method: str, entry: dict[str, Any]
) -> None:
    params = _params(group, method)
    expected = [_py_name(n) for n in entry["positional"]]
    assert [p.name for p in params[: len(expected)]] == expected
    for p in params[: len(expected)]:
        assert p.default is inspect.Parameter.empty, f"{group}.{method}: {p.name} must be required"
    required_options = [p for p in params[len(expected) :] if p.default is inspect.Parameter.empty]
    for p in params[len(expected) :]:
        assert p.kind is inspect.Parameter.KEYWORD_ONLY, f"{group}.{method}: {p.name} must be keyword-only"
    if entry["optionsRequired"]:
        # The API requires an Idempotency-Key: leaving it out fails at call time, not with a 400.
        assert [p.name for p in required_options] == ["idempotency_key"]
        assert required_options[0].kind is inspect.Parameter.KEYWORD_ONLY
    else:
        assert required_options == [], f"{group}.{method}: options must all be optional keywords"


def test_leaving_out_the_idempotency_key_fails_at_call_time_not_with_a_400() -> None:
    # Generated methods are @validate_call: a missing required keyword-only argument raises pydantic's
    # ValidationError (a ValueError) naming the argument, before any request is sent.
    from pydantic import ValidationError

    from finatic_server_python.openapi.models.account_order_command_request import AccountOrderCommandRequest

    client, _, requests = make_client([])
    body = AccountOrderCommandRequest.model_construct()
    with pytest.raises((TypeError, ValidationError), match="idempotency_key"):
        run(client.orders.place(ACCT, body))  # type: ignore[call-arg]
    assert requests == []
