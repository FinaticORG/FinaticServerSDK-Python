"""Portal (Finatic Connect) URL building: options appended to the API-issued URL."""

import base64
import json
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse


def _parse_query(query: str) -> dict[str, list[str]]:
    # keep_blank_values: blank params already in the API-issued URL must survive.
    return parse_qs(query, keep_blank_values=True)


def _rebuild(parsed: Any, query_params: dict[str, list[str]]) -> str:
    return urlunparse(parsed._replace(query=urlencode(query_params, doseq=True)))


def append_theme_to_url(
    base_url: str, theme: str | dict[str, Any] | None = None
) -> str:
    """Append theme parameters to a portal URL.

    Args:
        base_url: The base portal URL (may already have query parameters)
        theme: The theme configuration (preset string or custom dict)

    Raises on malformed input rather than silently dropping the option.

    Returns:
        The portal URL with theme parameters appended

    """
    if not theme:
        return base_url

    parsed = urlparse(base_url)
    query_params = _parse_query(parsed.query)

    if isinstance(theme, str):
        # Preset theme
        query_params["theme"] = [theme]
    elif isinstance(theme, dict):
        if theme.get("preset"):
            # Preset theme from object
            query_params["theme"] = [theme["preset"]]
        elif theme.get("custom"):
            # Custom theme
            encoded_theme = base64.b64encode(
                json.dumps(theme["custom"]).encode()
            ).decode()
            query_params["theme"] = ["custom"]
            query_params["themeObject"] = [encoded_theme]

    return _rebuild(parsed, query_params)


def append_broker_filter_to_url(
    base_url: str, broker_names: list[str] | None = None
) -> str:
    """Append broker filter parameters to a portal URL.

    Args:
        base_url: The base portal URL (may already have query parameters)
        broker_names: Array of broker names/IDs to filter by

    Raises on malformed input rather than silently dropping the option.

    Returns:
        The portal URL with broker filter parameters appended

    """
    if not broker_names or len(broker_names) == 0:
        return base_url

    parsed = urlparse(base_url)
    query_params = _parse_query(parsed.query)
    encoded_brokers = base64.b64encode(json.dumps(broker_names).encode()).decode()
    query_params["brokers"] = [encoded_brokers]
    return _rebuild(parsed, query_params)


def append_kind_to_url(base_url: str, kind: str | None = None) -> str:
    """Append broker/exchange type filter to a portal URL.

    Args:
        base_url: The base portal URL (may already have query parameters)
        kind: Filter by provider type: 'broker' or 'exchange'

    Raises on malformed input rather than silently dropping the option.

    Returns:
        The portal URL with type parameter appended

    """
    if not kind:
        return base_url

    parsed = urlparse(base_url)
    query_params = _parse_query(parsed.query)
    query_params["type"] = [kind]
    return _rebuild(parsed, query_params)


def _normalize_filter_values(*groups: list[str] | None) -> list[str]:
    """Merge value groups into one de-duplicated, order-preserving list."""
    seen: dict[str, None] = {}
    for group in groups:
        for value in group or []:
            cleaned = value.strip() if isinstance(value, str) else ""
            if cleaned:
                seen.setdefault(cleaned, None)
    return list(seen)


def append_asset_types_to_url(
    base_url: str,
    asset_types: list[str] | None = None,
    asset_classes: list[str] | None = None,
    capabilities: list[str] | None = None,
) -> str:
    """Append asset-class and functional-capability filters to a portal URL.

    ``asset_types`` is a deprecated alias of ``asset_classes``; both are merged
    into one set and serialized only as ``asset_classes``. Functional
    ``capabilities`` are serialized only as ``functional_capabilities``. The
    legacy wire ``capabilities`` parameter is never written, because Connect
    reserves it for URLs produced by older SDK releases (asset classes).
    Multiple values are AND-filtered.

    Args:
        base_url: The base portal URL (may already have query parameters)
        asset_types: Deprecated alias for asset_classes
        asset_classes: Asset classes (e.g. ['equity', 'crypto', 'options'])
        capabilities: Functional capabilities

    Raises on malformed input rather than silently dropping the option.

    Returns:
        The portal URL with the filter parameters appended

    """
    classes = _normalize_filter_values(asset_classes, asset_types)
    functional = _normalize_filter_values(capabilities)
    if not classes and not functional:
        return base_url

    parsed = urlparse(base_url)
    query_params = _parse_query(parsed.query)
    if classes:
        query_params["asset_classes"] = [",".join(classes)]
    if functional:
        query_params["functional_capabilities"] = [",".join(functional)]
    return _rebuild(parsed, query_params)


def append_stage_to_url(
    base_url: str,
    stages: list[str] | None = None,
) -> str:
    """Append stage filter to a portal URL.

    Portal shows only brokers in any of the given stages (OR). Omit or empty = show all.
    Valid stages: 'production', 'beta', 'alpha'.

    Args:
        base_url: The base portal URL (may already have query parameters)
        stages: One or more of 'production' | 'beta' | 'alpha'

    Raises on malformed input rather than silently dropping the option.

    Returns:
        The portal URL with stage parameter appended

    """
    if not stages or len(stages) == 0:
        return base_url

    parsed = urlparse(base_url)
    query_params = _parse_query(parsed.query)
    query_params["stage"] = [",".join(stages)]
    return _rebuild(parsed, query_params)


def _set_query_param(url: str, name: str, value: str) -> str:
    parsed = urlparse(url)
    query_params = _parse_query(parsed.query)
    query_params[name] = [value]
    return _rebuild(parsed, query_params)


def build_portal_url(
    portal_url: str | None,
    *,
    theme: str | dict[str, Any] | None = None,
    brokers: list[str] | None = None,
    kind: str | None = None,
    asset_types: list[str] | None = None,
    asset_classes: list[str] | None = None,
    capabilities: list[str] | None = None,
    stage: list[str] | None = None,
    email: str | None = None,
    mode: str | None = None,
) -> str:
    """Validate the API-issued portal URL and append the Connect options.

    ``asset_types`` is a deprecated alias of ``asset_classes``. The result is a
    secret: do not log it.
    """
    if not portal_url:
        raise ValueError("Invalid portal URL response: missing portal_url")
    parsed = urlparse(portal_url)
    if not parsed.scheme or not parsed.netloc:
        # The URL is a secret: name only its shape, never its text.
        raise ValueError(
            "Invalid portal URL received from API: expected an absolute URL "
            f"(scheme={parsed.scheme!r}, host={'present' if parsed.netloc else 'missing'})"
        )
    url = portal_url
    if theme:
        url = append_theme_to_url(url, theme)
    if brokers:
        url = append_broker_filter_to_url(url, brokers)
    if kind:
        url = append_kind_to_url(url, kind)
    if asset_types or asset_classes or capabilities:
        url = append_asset_types_to_url(
            url,
            asset_types=asset_types,
            asset_classes=asset_classes,
            capabilities=capabilities,
        )
    if stage:
        url = append_stage_to_url(url, list(stage))
    if email:
        url = _set_query_param(url, "email", email)
    if mode:
        url = _set_query_param(url, "mode", mode)
    return url
