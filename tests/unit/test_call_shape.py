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
