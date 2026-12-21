"""Read the generated response envelopes (``success`` / ``error`` / ``trace_id`` / ``warning``).

Generated operations return pydantic envelopes; helpers and :func:`paginate`
read them through these functions, which also accept plain-dict envelopes.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .errors import ApiError, normalize_error


def _get(obj: Any, name: str) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name)
    return getattr(obj, name, None)


def envelope_trace_id(envelope: Any) -> str | None:
    value = _get(envelope, "trace_id") or _get(envelope, "traceId")
    return value if isinstance(value, str) and value else None


def envelope_error(envelope: Any) -> ApiError | None:
    """The :class:`ApiError` for an envelope that carries ``error`` (or ``errors``)."""
    raw = _get(envelope, "error")
    if not raw:
        errors = _get(envelope, "errors")
        raw = errors[0] if errors else None
    if not raw:
        return None
    return ApiError.from_error(
        normalize_error(raw), trace_id=envelope_trace_id(envelope)
    )


def success_data(envelope: Any) -> Any:
    """``envelope.success.data``; raises :class:`ApiError` when the envelope has an error."""
    error = envelope_error(envelope)
    if error is not None:
        raise error
    success = _get(envelope, "success")
    if success is None and isinstance(envelope, Mapping) and "data" in envelope:
        return envelope["data"]
    return _get(success, "data") if success is not None else None


def success_meta(envelope: Any) -> dict[str, Any]:
    """Paging metadata (``has_more``, ``next_page_token``, ``next_offset``) or ``{}``."""
    success = _get(envelope, "success")
    meta = _get(success, "meta") if success is not None else _get(envelope, "meta")
    if isinstance(meta, Mapping):
        return dict(meta)
    to_dict = getattr(meta, "to_dict", None)  # generated PageMeta model
    if callable(to_dict):
        result = to_dict()
        return dict(result) if isinstance(result, Mapping) else {}
    return {}


def envelope_warnings(envelope: Any) -> list[Any]:
    return list(_get(envelope, "warning") or _get(envelope, "warnings") or [])
