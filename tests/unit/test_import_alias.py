"""One real package: the generated client is finatic_server_python.openapi; `finatic_server` is an alias."""

import importlib

import finatic_server_python
from finatic_server_python.openapi.models.account_allocation import AccountAllocation


def test_finatic_server_alias_is_the_same_modules() -> None:
    legacy = importlib.import_module("finatic_server.models.account_allocation")
    assert legacy is importlib.import_module("finatic_server_python.openapi.models.account_allocation")
    assert legacy.AccountAllocation is AccountAllocation
    assert importlib.import_module("finatic_server") is importlib.import_module("finatic_server_python.openapi")
    from finatic_server.api_client import ApiClient as LegacyApiClient
    from finatic_server_python.openapi.api_client import ApiClient

    assert LegacyApiClient is ApiClient


def test_no_top_level_src_package() -> None:
    assert importlib.util.find_spec("src") is None
    assert finatic_server_python.FinaticServer.__module__ == "finatic_server_python.FinaticServer"
