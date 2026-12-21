"""FDX v1 sandbox session smoke against a local finaticAPI stack."""

from __future__ import annotations

import pytest

from finatic_server_python.FinaticServer import FinaticServer
from tests.integration.helpers.fdx_sandbox import (
    DEFAULT_API_BASE_URL,
    DEVICE_HEADERS,
    assert_api_reachable,
    bootstrap_sandbox_api_key,
    integration_enabled,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not integration_enabled(),
        reason="Set FINATIC_INTEGRATION=1 to run live-stack SDK tests",
    ),
]


def _build_client(api_key: str) -> FinaticServer:
    client = FinaticServer(
        api_key, {"base_url": DEFAULT_API_BASE_URL, "environment": "sandbox"}
    )
    for name, value in DEVICE_HEADERS.items():
        client.api_client.set_default_header(name, value)
    return client


@pytest.mark.asyncio
async def test_v1_starts_sandbox_session_with_api_key() -> None:
    await assert_api_reachable()
    bootstrap, cleanup = await bootstrap_sandbox_api_key()
    v1_client = _build_client(bootstrap.sandbox_api_key)

    try:
        session = await v1_client.start_session()

        assert session["success"] is True, session["error"]
        assert session["session_id"]
        assert session["company_id"] == bootstrap.account_id
        assert v1_client.get_session_id() == session["session_id"]
        assert v1_client.get_company_id() == session["company_id"]
        assert v1_client.is_authed() is False
    finally:
        await cleanup()
