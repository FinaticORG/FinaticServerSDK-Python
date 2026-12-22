"""Unwrap the wire envelope (``success`` / ``error`` / ``trace_id`` / ``warning``).

Every generated call returns the data itself. The transport reads the wire envelope
once (:func:`unwrap`): an ``error`` raises :class:`~.errors.ApiError`, otherwise
``success.data`` is what the call returns. Page metadata of list calls stays
reachable through :func:`page_meta`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Generic, TypeVar

from .errors import ApiError, normalize_error

T = TypeVar("T")


class PagedList(list[T], Generic[T]):
    """A ``list`` of rows that also carries the page metadata (``.meta``)."""

    meta: dict[str, Any]

    def __init__(self, rows: Any = (), meta: Mapping[str, Any] | None = None) -> None:
        super().__init__(rows)
        self.meta = dict(meta or {})


def page_meta(result: Any) -> dict[str, Any]:
    """Paging metadata (``has_more``, ``next_page_token``, ``next_offset``) of a list call, or ``{}``."""
    meta = getattr(result, "meta", None)
    if isinstance(meta, Mapping):
        return dict(meta)
    if isinstance(result, Mapping):  # a plain ``{"data": ..., "meta": ...}`` page
        raw = result.get("meta")
        return dict(raw) if isinstance(raw, Mapping) else {}
    return {}


def _trace_id(envelope: Mapping[str, Any]) -> str | None:
    value = envelope.get("trace_id") or envelope.get("traceId")
    return value if isinstance(value, str) and value else None


def envelope_error(envelope: Any) -> ApiError | None:
    """The :class:`ApiError` for an envelope that carries ``error`` (or ``errors``)."""
    if not isinstance(envelope, Mapping):
        return None
    raw = envelope.get("error")
    if not raw:
        errors = envelope.get("errors")
        raw = errors[0] if errors else None
    if not raw:
        return None
    return ApiError.from_error(normalize_error(raw), trace_id=_trace_id(envelope))


def is_envelope(body: Any) -> bool:
    return isinstance(body, Mapping) and ("success" in body or "error" in body)


def unwrap(body: Any) -> tuple[Any, dict[str, Any]]:
    """``(success.data, success.meta)`` of a parsed wire envelope.

    Raises :class:`ApiError` when the envelope carries an error. A body that is not
    an envelope is returned unchanged with no metadata.
    """
    if not is_envelope(body):
        return body, {}
    error = envelope_error(body)
    if error is not None:
        raise error
    success = body.get("success")
    if not isinstance(success, Mapping):
        return None, {}
    meta = success.get("meta")
    return success.get("data"), dict(meta) if isinstance(meta, Mapping) else {}
