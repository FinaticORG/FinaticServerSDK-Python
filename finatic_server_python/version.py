"""SDK identification sent with every request as ``X-Finatic-SDK``."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

SDK_PACKAGE_NAME = "finatic-server-python"
SDK_HEADER_NAME = "X-Finatic-SDK"


def _resolve_version() -> str:
    try:
        return version(SDK_PACKAGE_NAME)
    except PackageNotFoundError:
        # Source checkouts that were never installed: still identify the SDK.
        return "0.0.0+unknown"


SDK_VERSION = _resolve_version()
SDK_HEADER_VALUE = f"{SDK_PACKAGE_NAME}/{SDK_VERSION}"

__all__ = [
    "SDK_HEADER_NAME",
    "SDK_HEADER_VALUE",
    "SDK_PACKAGE_NAME",
    "SDK_VERSION",
]
