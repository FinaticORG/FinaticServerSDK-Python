"""Regression guards for small public-surface defects found by the docs work (FU-08).

Each test pins something that was once wrong or missing: the error type missing from the package
root, a helper missing from the README reference, and a generated docstring naming another operation.
"""

from __future__ import annotations

import inspect
from pathlib import Path

README = Path(__file__).resolve().parents[2] / "README.md"


def test_feature_not_supported_error_is_exported_from_the_package_root() -> None:
    import finatic_server_python as root
    from finatic_server_python.helpers.errors import ApiError, FeatureNotSupportedError

    assert root.FeatureNotSupportedError is FeatureNotSupportedError
    assert issubclass(FeatureNotSupportedError, ApiError)


def test_readme_documents_account_risk_status_and_its_error() -> None:
    text = README.read_text(encoding="utf-8")
    assert "get_account_risk_status" in text
    assert "FeatureNotSupportedError" in text


def test_session_sync_status_docstring_describes_its_own_operation() -> None:
    from finatic_server_python.openapi.api.sessions_api import SessionsApi

    doc = inspect.getdoc(SessionsApi.get_session_sync_status) or ""
    assert doc.startswith("Get Session Sync Status")
    assert "sync readiness" in doc
    # A copy-paste from a neighbouring operation would name another method id.
    for other in ("start_session", "get_portal", "list_accounts", "risk_status"):
        assert other not in doc.split(":param")[0]
