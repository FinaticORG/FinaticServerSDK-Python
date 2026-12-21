"""A scripted HTTP layer under the real client: tests exercise the whole stack
(generated operation -> transport -> retry -> error normalization)."""

from __future__ import annotations

import json
from typing import Any

from multidict import CIMultiDict

from finatic_server_python.FinaticServer import FinaticServer


class Resp:
    """Stands in for the generated ``RESTResponse``."""

    def __init__(
        self, status: int, payload: Any = None, headers: dict | None = None
    ) -> None:
        self.status = status
        self.reason = "x"
        self.data = json.dumps(payload if payload is not None else {}).encode()
        self.headers = CIMultiDict({"content-type": "application/json", **(headers or {})})

    async def read(self) -> bytes:
        return self.data


def ok(data: Any = None, meta: dict | None = None, trace: str | None = None) -> Resp:
    """A success envelope."""
    body: dict[str, Any] = {"success": {"data": data, "meta": meta}, "error": None}
    if trace:
        body["trace_id"] = trace
    return Resp(200, body)


def fail(status: int, **error: Any) -> Resp:
    return Resp(status, {"error": error, "trace_id": "tr_1"})


class Script:
    """Records every request and replays scripted outcomes (responses or exceptions)."""

    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    async def request(self, method, url, headers=None, body=None, post_params=None, _request_timeout=None):
        self.calls.append(
            {
                "method": method,
                "url": url,
                "headers": dict(headers or {}),
                "body": json.loads(body) if isinstance(body, str) else body,
                "timeout": _request_timeout,
            }
        )
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def make_client(
    outcomes: list[Any],
    max_retries: int = 3,
    api_key: str = "fntc_test",
    **config: Any,
) -> tuple[FinaticServer, Script, list[float]]:
    client = FinaticServer(
        api_key, {"max_retries": max_retries, "base_url": "https://api.example", **config}
    )
    script = Script(outcomes)
    client.api_client.rest_client.request = script.request  # type: ignore[method-assign]
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    client.api_client._sleep = fake_sleep  # type: ignore[assignment]
    return client, script, sleeps
