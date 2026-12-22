"""Examples must import (compile) against the real public surface."""

from __future__ import annotations

import importlib.util
from typing import Any
from pathlib import Path

import pytest

EXAMPLES = sorted((Path(__file__).resolve().parents[2] / "examples").glob("*.py"))


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_example_imports(path: Path) -> None:
    spec = importlib.util.spec_from_file_location(f"example_{path.stem}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)


def test_examples_exist() -> None:
    assert len(EXAMPLES) >= 2


def test_quickstart_runs_end_to_end_against_a_scripted_transport(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The example's calls (the clean call shape) execute, not just import."""
    import asyncio

    import finatic_server_python
    from tests.unit._fakes import make_client, ok

    spec = importlib.util.spec_from_file_location("example_quickstart_run", EXAMPLES[0].parent / "quickstart.py")
    assert spec and spec.loader
    quickstart = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(quickstart)

    acct = "11111111-1111-4111-8111-111111111111"
    answers = {
        "/session/init": {"one_time_token": "tok-123456", "expires_at": "2030-01-01T00:00:00Z"},
        "/session/start": {"session_id": "s1", "company_id": "c1", "status": "active", "user_id": "u1", "expires_at": "2030-01-01T00:00:00Z"},
        "/session/portal": {"portal_url": "https://connect.example/p?token=abc"},
        "/orders": [{"accountId": acct, "orderId": "o1", "status": "NEW"}],
        "/accounts": [{"accountId": acct, "brokerId": "alpaca", "syncStatus": "completed"}],
    }

    def route(url: str) -> Any:
        key = next(k for k in answers if url.split("?")[0].endswith(k) or k in url)
        return ok(answers[key], {"has_more": False, "limit": 100} if isinstance(answers[key], list) else None)

    client, script, _ = make_client([])

    async def request(method, url, headers=None, body=None, post_params=None, _request_timeout=None):  # type: ignore[no-untyped-def]
        script.calls.append({"method": method, "url": url})
        return route(url)

    client.api_client.rest_client.request = request  # type: ignore[method-assign]
    monkeypatch.setattr(quickstart, "FinaticServer", lambda *_a, **_k: client)
    monkeypatch.setenv("FINATIC_API_KEY", "fntc_test")
    monkeypatch.setenv("FINATIC_PORTAL_USER_ID", "u1")
    asyncio.run(quickstart.main())
    out = capsys.readouterr().out
    assert "redirect to:" in out and "o1" in out and acct in out
    assert any(c["url"].endswith(f"/accounts/{acct}/orders") or "/orders" in c["url"] for c in script.calls)
    assert finatic_server_python.FinaticServer is not None


def test_webhook_handler_example_rejects_a_bad_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.spec_from_file_location("example_webhook_run", EXAMPLES[1].parent / "webhook_handler.py")
    assert spec and spec.loader
    handler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(handler)
    monkeypatch.setenv("FINATIC_WEBHOOK_SECRET", "whsec_test")
    status, _ = handler.handle(b"{}", {})
    assert status == 400
