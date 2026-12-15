"""Error handling utility (Phase 2A/2B).

Generated - do not edit directly.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypedDict


class ParsedFinaticError(TypedDict, total=False):
    type: str | None
    code: str | None
    message: str
    trace_id: str | None
    details: Any
    fields: list[dict[str, str | None]] | None


class FinaticError(Exception):
    """Base error class for Finatic SDK.

    Carries the API error envelope: ``status``, ``code``, ``message``, ``field``,
    ``trace_id``, ``details`` (raw), and optionally ``category`` / ``retry_after``.
    """

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        request_id: str | None = None,
        original_error: Exception | None = None,
        finatic: ParsedFinaticError | None = None,
        *,
        code: str | None = None,
        field: str | None = None,
        trace_id: str | None = None,
        details: Any = None,
        category: str | None = None,
        retry_after: float | None = None,
    ):
        super().__init__(message)
        parsed = finatic or {}
        self.message = message
        self.status_code = status_code
        self.request_id = request_id
        self.original_error = original_error
        self.finatic = finatic
        self.code = code or parsed.get("code")
        self.details = details if details is not None else parsed.get("details")
        self.field = field or extract_error_field(
            {"details": self.details, "fields": parsed.get("fields")}
        )
        self.trace_id = trace_id or parsed.get("trace_id") or request_id
        self.category = category
        self.retry_after = retry_after

    @property
    def status(self) -> int | None:
        """HTTP status (alias of ``status_code``)."""
        return self.status_code


class ApiError(FinaticError, ValueError):
    """Error for API call failures (the one typed error for API envelopes)."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        request_id: str | None = None,
        original_error: Exception | None = None,
        finatic: ParsedFinaticError | None = None,
        **extra: Any,
    ):
        super().__init__(
            message, status_code, request_id, original_error, finatic, **extra
        )

    @classmethod
    def from_error(
        cls,
        error: Mapping[str, Any],
        *,
        status: int | None = None,
        trace_id: str | None = None,
        retry_after: float | None = None,
    ) -> ApiError:
        """Build from one normalized envelope error ``{code, message, status, ...}``."""
        code = error.get("code")
        message = str(error.get("message") or code or "Unknown error")
        text = f"{code}: {message}" if code and code != message else message
        return cls(
            text,
            status if status is not None else error.get("status"),
            code=str(code) if code else None,
            field=extract_error_field(error),
            trace_id=trace_id or error.get("trace_id"),
            details=error.get("details"),
            category=error.get("category"),
            retry_after=retry_after,
        )

    @classmethod
    def from_envelope(cls, response: Mapping[str, Any]) -> ApiError | None:
        """The error for a ``FinaticResponse`` envelope, or ``None`` when it has no errors."""
        errors = response.get("errors") or []
        if not errors:
            return None
        return cls.from_error(errors[0], trace_id=response.get("traceId"))


class ValidationError(FinaticError):
    """Error for validation failures."""

    def __init__(
        self,
        message: str,
        request_id: str | None = None,
        original_error: Exception | None = None,
        finatic: ParsedFinaticError | None = None,
    ):
        super().__init__(message, 422, request_id, original_error, finatic)


def extract_error_field(error: Mapping[str, Any] | None) -> str | None:
    """Field an error points at.

    ``error.field``, else ``error.details.field``, else the first
    ``error.fields[].path``, else the first ``error.details.errors[].loc``, else the first 422 ``detail[].loc`` joined by ".".
    """
    if not isinstance(error, Mapping):
        return None
    value = error.get("field")
    if isinstance(value, str) and value:
        return value
    details = error.get("details")
    if isinstance(details, Mapping):
        value = details.get("field")
        if isinstance(value, str) and value:
            return value
    fields = error.get("fields")
    if isinstance(fields, list):
        for item in fields:
            path = item.get("path") if isinstance(item, Mapping) else None
            if isinstance(path, str) and path:
                return path
    if isinstance(details, Mapping):
        errors = details.get("errors")
        if isinstance(errors, list):
            for item in errors:
                loc = item.get("loc") if isinstance(item, Mapping) else None
                if isinstance(loc, list) and loc:
                    return ".".join(str(part) for part in loc)
    detail = error.get("detail")
    if isinstance(detail, list):
        for item in detail:
            loc = item.get("loc") if isinstance(item, Mapping) else None
            if isinstance(loc, list) and loc:
                return ".".join(str(part) for part in loc)
    return None


def _extract_finatic_error(error: Exception | Any) -> ParsedFinaticError | None:
    data = getattr(error, "response", None)
    if data and hasattr(data, "json"):
        try:
            data = data.json()
        except Exception:
            pass
    elif hasattr(error, "data"):
        data = error.data

    if not data:
        return None

    err = data.get("error", data) if isinstance(data, dict) else None
    meta = data.get("meta", {}) if isinstance(data, dict) else {}
    message = (err or {}).get("message") if isinstance(err, dict) else None
    if not message:
        message = data.get("message") if isinstance(data, dict) else str(error)
    trace_id = None
    if isinstance(err, dict):
        trace_id = err.get("trace_id")
    if not trace_id and isinstance(meta, dict):
        trace_id = meta.get("trace_id")

    fields = None
    if isinstance(err, dict) and isinstance(err.get("fields"), list):
        fields = []
        for f in err["fields"]:
            fields.append(
                {
                    "path": str(f.get("path", "")) if isinstance(f, dict) else "",
                    "message": str(f.get("message", "")) if isinstance(f, dict) else "",
                    "code": f.get("code") if isinstance(f, dict) else None,
                }
            )

    return {
        "type": (err or {}).get("type") if isinstance(err, dict) else None,
        "code": (err or {}).get("code") if isinstance(err, dict) else None,
        "message": message or "Unknown error",
        "trace_id": trace_id,
        "details": (err or {}).get("details") if isinstance(err, dict) else None,
        "fields": fields,
    }


def handle_error(error: Exception, request_id: str | None = None) -> Exception:
    """Handle and transform errors from API calls.

    Args:
        error: Original exception
        request_id: Request ID for tracking

    Returns:
        Transformed error (FinaticError or subclass)

    """
    status_code = getattr(error, "status_code", None) or getattr(error, "status", None)
    finatic = _extract_finatic_error(error)
    message = (finatic or {}).get("message") or str(error) or "Unknown error"
    trace_id = (finatic or {}).get("trace_id") or request_id

    if status_code == 422:
        return ValidationError(message, trace_id, error, finatic)
    elif status_code and status_code >= 400:
        return ApiError(message, status_code, trace_id, error, finatic)

    return FinaticError(message, status_code, trace_id, error, finatic)
