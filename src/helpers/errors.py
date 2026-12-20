"""Typed API errors and error-envelope normalization (hand-written helper).

``ApiError`` is the one error every failed API call raises. ``error_from_response``
turns an HTTP error answer into it (stable ``category``, ``code``, ``field``,
``trace_id``, ``retry_after``).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, TypedDict

from .retry import RETRYABLE_STATUSES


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

    @property
    def retryable(self) -> bool:
        """True for the statuses the transport retries (429, 502, 503, 504): trying again later may succeed."""
        return self.status_code in RETRYABLE_STATUSES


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


_CATEGORY_BY_STATUS = {
    400: "VALIDATION",
    401: "AUTHENTICATION",
    403: "AUTHORIZATION",
    404: "NOT_FOUND",
    409: "CONFLICT",
    422: "VALIDATION",
    429: "RATE_LIMITED",
}
STABLE_ERROR_CATEGORIES = frozenset(
    {
        "AUTHENTICATION",
        "AUTHORIZATION",
        "VALIDATION",
        "RATE_LIMITED",
        "REAUTH_REQUIRED",
        "PROVIDER_ERROR",
        "CONFLICT",
        "NOT_FOUND",
        "INTERNAL",
    }
)


def _category_for(status: int | None, error: Mapping[str, Any]) -> str:
    message = str(error.get("message", "")).lower()
    if "reauth" in message or "re-authoriz" in message:
        return "REAUTH_REQUIRED"
    if status in _CATEGORY_BY_STATUS:
        return _CATEGORY_BY_STATUS[status]
    # Only for 5xx / unknown status: a 404 "Broker account not found" is NOT_FOUND.
    if "provider" in message or "broker" in message:
        return "PROVIDER_ERROR"
    return "INTERNAL"


def normalize_error(error: Any, status: int | None = None) -> dict[str, Any]:
    """One envelope error as ``{category, code, message, status?, field?, ...}``."""
    normalized: dict[str, Any] = (
        dict(error) if isinstance(error, Mapping) else {"message": str(error)}
    )
    if status is not None:
        normalized["status"] = status
    category = normalized.get("category")
    if category not in STABLE_ERROR_CATEGORIES:
        category = _category_for(status, normalized)
        normalized["category"] = category
    code = normalized.get("code")
    if not isinstance(code, str) or not code:
        normalized["code"] = str(category)
    normalized.setdefault("message", "")
    field_path = extract_error_field(normalized)
    if field_path:
        normalized["field"] = field_path
    return normalized


def trace_id_from(payload: Any, headers: Any) -> str | None:
    """Trace id from the body (``traceId`` / ``trace_id``) or response headers."""
    if isinstance(payload, Mapping):
        value = payload.get("traceId") or payload.get("trace_id")
        if isinstance(value, str):
            return value
    if headers is not None and hasattr(headers, "get"):
        for name in ("x-trace-id", "X-Trace-ID", "x-request-id", "X-Request-ID"):
            value = headers.get(name)
            if isinstance(value, str):
                return value
    return None


def error_from_response(
    status: int, body: bytes | str | None, headers: Any = None
) -> ApiError:
    """Build the :class:`ApiError` for a non-2xx response.

    Understands the Finatic envelope (``error`` / ``errors``), FastAPI 422
    ``detail`` lists, and non-JSON bodies (HTML / plain text).
    """
    from .retry import parse_retry_after

    text = body.decode("utf-8", "replace") if isinstance(body, bytes) else body
    payload: Any = None
    if text:
        try:
            payload = json.loads(text)
        except ValueError:
            payload = {"message": text.strip()[:500]}
    trace_id = trace_id_from(payload, headers)
    if isinstance(payload, dict):
        errors_payload = payload.get("errors")
        error_payload = payload.get("error")
        if isinstance(errors_payload, list) and errors_payload:
            raw: Any = errors_payload[0]
        elif isinstance(error_payload, dict):
            raw = error_payload
        else:
            message = (
                payload.get("message")
                or payload.get("detail")
                or payload.get("title")
                or payload
            )
            raw = {"message": str(message)}
            field_path = extract_error_field(payload)
            if field_path:
                raw["field"] = field_path
    else:
        raw = {"message": str(payload) if payload else f"HTTP {status}"}
    retry_after = parse_retry_after(
        headers.get("Retry-After") if hasattr(headers, "get") else None
    )
    return ApiError.from_error(
        normalize_error(raw, status),
        status=status,
        trace_id=trace_id,
        retry_after=retry_after,
    )


class FeatureNotSupportedError(ApiError):
    """The integration behind this account does not provide the requested feature.

    Raised for the API's ``FEATURE_NOT_SUPPORTED`` (HTTP 422) answer, e.g. account
    risk status on a broker that does not report it. An explicit answer, never an
    empty or "normal" result. It is an :class:`ApiError`.
    """

    def __init__(self, error: ApiError, *, account_id: str | None = None) -> None:
        details = error.details if isinstance(error.details, Mapping) else {}
        super().__init__(
            error.message,
            error.status_code,
            code="FEATURE_NOT_SUPPORTED",
            field=error.field,
            trace_id=error.trace_id,
            details=error.details,
            category=error.category,
            retry_after=error.retry_after,
        )
        self.feature = details.get("feature")
        self.support_level = details.get("support_level")
        self.notes = details.get("notes")
        self.account_id = details.get("account_id") or account_id
        self.error = {"code": "FEATURE_NOT_SUPPORTED", "message": error.message}
