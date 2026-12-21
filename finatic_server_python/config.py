"""Finatic Server SDK Configuration."""

import math
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


def _env_number(name: str, default: float, cast: Callable[[float], Any]) -> Any:
    """A numeric env var; a malformed, non-finite or negative value falls back to ``default``."""
    raw = os.getenv(name)
    if raw is None:
        return cast(default)
    try:
        value = float(raw)
    except ValueError:
        return cast(default)
    if not math.isfinite(value) or value < 0:
        return cast(default)
    return cast(value)


@dataclass
class SdkConfig:
    """SDK configuration with customizable options."""

    base_url: str = field(
        default_factory=lambda: os.getenv("FINATIC_API_URL", "https://api.finatic.dev")
    )
    api_key: str | None = field(default_factory=lambda: os.getenv("FINATIC_API_KEY"))
    timeout: float = field(
        default_factory=lambda: _env_number("FINATIC_TIMEOUT", 30, float)
    )
    headers: dict[str, str] = field(default_factory=dict)
    # Retries for idempotent requests (GET, and writes with an Idempotency-Key)
    # on 429/502/503/504 and connection errors. 0 disables.
    max_retries: int = field(
        default_factory=lambda: _env_number("FINATIC_MAX_RETRIES", 3, int)
    )
    # ``None`` means "infer": FINATIC_API_ENVIRONMENT / FINATIC_ENVIRONMENT, then
    # the API key prefix (``fntc_sandbox_`` is sandbox), then ``live``. See
    # :func:`resolve_environment`.
    environment: str | None = field(
        default_factory=lambda: (
            os.getenv("FINATIC_API_ENVIRONMENT") or os.getenv("FINATIC_ENVIRONMENT")
        )
        or None
    )

    log_level: str = field(
        default_factory=lambda: os.getenv("FINATIC_LOG_LEVEL", "error")
    )
    structured_logging: bool = field(
        default_factory=lambda: (
            os.getenv("FINATIC_STRUCTURED_LOGGING", "false").lower() == "true"
        )
    )
    log_request_body: bool = field(
        default_factory=lambda: (
            os.getenv("FINATIC_LOG_REQUEST_BODY", "false").lower() == "true"
        )
    )
    log_response_body: bool = field(
        default_factory=lambda: (
            os.getenv("FINATIC_LOG_RESPONSE_BODY", "false").lower() == "true"
        )
    )
    log_request_id: bool = field(
        default_factory=lambda: (
            os.getenv("FINATIC_LOG_REQUEST_ID", "true").lower() != "false"
        )
    )

    validation_enabled: bool = field(
        default_factory=lambda: (
            os.getenv("FINATIC_VALIDATION_ENABLED", "true").lower() != "false"
        )
    )
    validation_strict: bool = field(
        default_factory=lambda: (
            os.getenv("FINATIC_VALIDATION_STRICT", "false").lower() == "true"
        )
    )

    session_context_storage: str = field(
        default_factory=lambda: os.getenv("FINATIC_SESSION_STORAGE", "memory")
    )
    session_context_getter: Callable[[], dict[str, str | None]] | None = None
    session_context_setter: Callable[[dict[str, str | None]], None] | None = None


def get_config(overrides: dict[str, Any] | None = None) -> SdkConfig:
    """Get configuration with optional overrides; an unknown key raises ``ValueError``."""
    config = SdkConfig()
    apply_overrides(config, overrides)
    return config


def apply_overrides(config: SdkConfig, overrides: dict[str, Any] | None) -> None:
    """Set each override on ``config``; a typo'd key must not silently keep the default."""
    unknown = sorted(set(overrides or {}) - set(SdkConfig.__dataclass_fields__))
    if unknown:
        raise ValueError(
            f"Unknown SDK config key(s): {', '.join(map(str, unknown))}. "
            f"Valid keys: {', '.join(sorted(SdkConfig.__dataclass_fields__))}"
        )
    for key, value in (overrides or {}).items():
        setattr(config, key, value)


SANDBOX_KEY_PREFIX = "fntc_sandbox_"


def resolve_environment(api_key: str | None, explicit: str | None = None) -> str:
    """Environment for a client: explicit setting, else the key prefix, else live.

    An explicit ``environment`` (SDK config or the ``FINATIC_API_ENVIRONMENT`` /
    ``FINATIC_ENVIRONMENT`` variable, which populate the config default) always
    wins, so moving between sandbox and live only needs a different key.
    """
    if explicit:
        return explicit
    if api_key and api_key.startswith(SANDBOX_KEY_PREFIX):
        return "sandbox"
    return "live"
