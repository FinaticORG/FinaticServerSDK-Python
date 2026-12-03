"""URL utility functions for portal URL manipulation.

Generated - do not edit directly.
"""

import base64
import json
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse


def append_theme_to_url(
    base_url: str, theme: str | dict[str, Any] | None = None
) -> str:
    """Append theme parameters to a portal URL.

    Args:
        base_url: The base portal URL (may already have query parameters)
        theme: The theme configuration (preset string or custom dict)

    Returns:
        The portal URL with theme parameters appended

    """
    if not theme:
        return base_url

    try:
        parsed = urlparse(base_url)
        query_params = parse_qs(parsed.query)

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

        new_query = urlencode(query_params, doseq=True)
        new_parsed = parsed._replace(query=new_query)
        return urlunparse(new_parsed)
    except Exception:
        # If URL parsing fails, return original URL
        return base_url


def append_broker_filter_to_url(
    base_url: str, broker_names: list[str] | None = None
) -> str:
    """Append broker filter parameters to a portal URL.

    Args:
        base_url: The base portal URL (may already have query parameters)
        broker_names: Array of broker names/IDs to filter by

    Returns:
        The portal URL with broker filter parameters appended

    """
    if not broker_names or len(broker_names) == 0:
        return base_url

    try:
        parsed = urlparse(base_url)
        query_params = parse_qs(parsed.query)
        encoded_brokers = base64.b64encode(json.dumps(broker_names).encode()).decode()
        query_params["brokers"] = [encoded_brokers]
        new_query = urlencode(query_params, doseq=True)
        new_parsed = parsed._replace(query=new_query)
        return urlunparse(new_parsed)
    except Exception:
        # If URL parsing fails, return original URL
        return base_url


def append_kind_to_url(base_url: str, kind: str | None = None) -> str:
    """Append broker/exchange type filter to a portal URL.

    Args:
        base_url: The base portal URL (may already have query parameters)
        kind: Filter by provider type: 'broker' or 'exchange'

    Returns:
        The portal URL with type parameter appended

    """
    if not kind:
        return base_url

    try:
        parsed = urlparse(base_url)
        query_params = parse_qs(parsed.query)
        query_params["type"] = [kind]
        new_query = urlencode(query_params, doseq=True)
        new_parsed = parsed._replace(query=new_query)
        return urlunparse(new_parsed)
    except Exception:
        return base_url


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

    Returns:
        The portal URL with the filter parameters appended

    """
    classes = _normalize_filter_values(asset_classes, asset_types)
    functional = _normalize_filter_values(capabilities)
    if not classes and not functional:
        return base_url

    try:
        parsed = urlparse(base_url)
        query_params = parse_qs(parsed.query)
        if classes:
            query_params["asset_classes"] = [",".join(classes)]
        if functional:
            query_params["functional_capabilities"] = [",".join(functional)]
        new_query = urlencode(query_params, doseq=True)
        new_parsed = parsed._replace(query=new_query)
        return urlunparse(new_parsed)
    except Exception:
        return base_url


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

    Returns:
        The portal URL with stage parameter appended

    """
    if not stages or len(stages) == 0:
        return base_url

    try:
        parsed = urlparse(base_url)
        query_params = parse_qs(parsed.query)
        query_params["stage"] = [",".join(stages)]
        new_query = urlencode(query_params, doseq=True)
        new_parsed = parsed._replace(query=new_query)
        return urlunparse(new_parsed)
    except Exception:
        return base_url
