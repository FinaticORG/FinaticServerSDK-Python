"""Session result types and parsing of ``POST /api/v1/session/start`` answers."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

SessionStatus = Literal["pending", "authenticating", "active", "completed", "expired"]
SESSION_STATUSES: frozenset[str] = frozenset(
    {"pending", "authenticating", "active", "completed", "expired"}
)


class SessionStartResult(TypedDict):
    """Normalized result for every public session-start attempt."""

    success: bool
    session_id: str | None
    company_id: str | None
    error: str | None
    status: SessionStatus | None
    user_id: str | None
    provided_user_id_rejected: bool
    portal_connection_management_pending: bool
    authenticated: bool


def failed_session_start(error: str) -> SessionStartResult:
    return {
        "success": False,
        "session_id": None,
        "company_id": None,
        "error": error,
        "status": None,
        "user_id": None,
        "provided_user_id_rejected": False,
        "portal_connection_management_pending": False,
        "authenticated": False,
    }


def _text(value: Any) -> str:
    value = getattr(value, "value", value)  # enums
    return value if isinstance(value, str) else ""


def session_start_result(data: Any) -> SessionStartResult:
    """Normalize ``SessionResponseData`` (model or mapping).

    ``authenticated`` means an ``active`` session carrying the server-authoritative
    user id; account reads need it.
    """

    def field(name: str) -> Any:
        return data.get(name) if isinstance(data, dict) else getattr(data, name, None)

    status = _text(field("status"))
    user_id = _text(field("user_id"))

    def flag(name: str) -> bool:
        value = field(name)
        return value if type(value) is bool else False

    return {
        "success": True,
        "session_id": _text(field("session_id")) or None,
        "company_id": _text(field("company_id")) or None,
        "error": None,
        "status": status if status in SESSION_STATUSES else None,  # type: ignore[typeddict-item]
        "user_id": user_id or None,
        "provided_user_id_rejected": flag("provided_user_id_rejected"),
        "portal_connection_management_pending": flag(
            "portal_connection_management_pending"
        ),
        "authenticated": status == "active" and bool(user_id),
    }
