"""Environment inference from the API key prefix."""

import pytest

from finatic_server_python.config import SdkConfig, resolve_environment
from finatic_server_python.FinaticServer import FinaticServer


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch):
    monkeypatch.delenv("FINATIC_API_ENVIRONMENT", raising=False)
    monkeypatch.delenv("FINATIC_ENVIRONMENT", raising=False)


def test_sandbox_prefix_infers_sandbox():
    assert resolve_environment("fntc_sandbox_abc") == "sandbox"


def test_other_keys_default_to_live():
    assert resolve_environment("fntc_live_abc") == "live"
    assert resolve_environment(None) == "live"


def test_explicit_wins():
    assert resolve_environment("fntc_sandbox_abc", "live") == "live"


def test_client_infers_from_key():
    assert FinaticServer("fntc_sandbox_abc").environment() == "sandbox"
    assert FinaticServer("fntc_live_abc").environment() == "live"


def test_client_explicit_config_overrides_key():
    client = FinaticServer("fntc_sandbox_abc", {"environment": "live"})
    assert client.environment() == "live"
    client = FinaticServer("fntc_sandbox_abc", SdkConfig(environment="live"))
    assert client.environment() == "live"


def test_env_var_overrides_key(monkeypatch):
    monkeypatch.setenv("FINATIC_API_ENVIRONMENT", "live")
    assert FinaticServer("fntc_sandbox_abc").environment() == "live"


def test_environment_accessor_and_header():
    client = FinaticServer("fntc_sandbox_abc")
    assert client.environment() == "sandbox"
    assert client.api_client.default_headers["X-Finatic-Environment"] == "sandbox"
    assert FinaticServer("fntc_live_abc").environment() == "live"
