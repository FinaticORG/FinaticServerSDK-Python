"""Unwrap the wire envelope (``success`` / ``error`` / ``trace_id`` / ``warning``).

Every generated call returns the data itself. The transport reads the wire envelope
once (:func:`unwrap`): an ``error`` raises :class:`~.errors.ApiError`, otherwise
``success.data`` is what the call returns. Page metadata of list calls stays
reachable through :func:`page_meta`.
"""

from __future__ import annotations

import weakref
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


# Non-fatal API warnings of a result. Generated models reject unknown attributes and plain values
# cannot carry any, so the warnings live beside the result (keyed by identity, dropped with it).
_WARNINGS: dict[int, tuple[weakref.ref[Any], list[Any]]] = {}


def attach_warnings(result: Any, warnings: list[Any]) -> None:
    try:
        key = id(result)
        _WARNINGS[key] = (weakref.ref(result, lambda _ref, k=key: _WARNINGS.pop(k, None)), warnings)
    except TypeError:  # None, str, int, dict: nothing to attach to
        return


def result_warnings(result: Any) -> list[Any]:
    """Non-fatal warnings the API attached to a result (models and lists), or ``[]``."""
    entry = _WARNINGS.get(id(result))
    return list(entry[1]) if entry is not None and entry[0]() is result else []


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
    """An object with ``success``, or with an ``error`` object (anything else passes through unchanged)."""
    return isinstance(body, Mapping) and ("success" in body or isinstance(body.get("error"), Mapping))


def unwrap(body: Any, status: int | None = 200) -> tuple[Any, dict[str, Any], list[Any]]:
    """``(success.data, success.meta, warnings)`` of a parsed wire envelope.

    Raises :class:`ApiError` (with the HTTP ``status``) when the envelope carries an error, or
    carries neither ``success`` nor ``error``. A body that is not an envelope is returned unchanged.
    """
    if not is_envelope(body):
        return body, {}, []
    error = envelope_error(body)
    if error is not None:
        if error.status_code is None:
            error.status_code = status
        raise error
    success = body.get("success")
    if not isinstance(success, Mapping):
        raise ApiError(
            "Response carried neither success nor error",
            status,
            trace_id=_trace_id(body),
        )
    meta = success.get("meta")
    warning = body.get("warning") or body.get("warnings")
    return (
        success.get("data"),
        dict(meta) if isinstance(meta, Mapping) else {},
        list(warning) if isinstance(warning, list) else [],
    )
