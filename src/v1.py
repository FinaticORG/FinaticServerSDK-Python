"""Hand-written v1 client (session, accounts, trading, grants, webhooks).

All versioned public API surface lives here under ``finatic.v1``.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, TypedDict, cast
from urllib.parse import parse_qs, quote, urlencode, urlparse, urlunparse

from finatic_server.api_client import ApiClient
from finatic_server.configuration import Configuration

from .finatic_fdx_types import (
    AccountOrderPayload,
    AccountOrderSchemaResponseDict,
    FDXBrokerOrderCommandResultDict,
    FDXBrokerOrderDict,
    FDXBrokerOrderEventDict,
    FDXBrokerOrderFillDict,
    FDXBrokerPositionDict,
    FDXWebhookSubscriptionCreateDict,
    FDXWebhookSubscriptionUpdateDict,
)
from .types import FinaticResponse
from .realtime import RealtimeClient, RealtimeTicket
from .utils.error_handling import ApiError, extract_error_field
from .utils.pagination import paginate
from .utils.retry import (
    DEFAULT_MAX_RETRIES,
    MAX_RETRY_AFTER_SECONDS,
    RETRYABLE_EXCEPTIONS,
    RETRYABLE_STATUSES,
    backoff_delay,
    is_retryable_request,
    parse_retry_after,
)
from .utils.url_utils import (
    append_asset_types_to_url,
    append_broker_filter_to_url,
    append_kind_to_url,
    append_stage_to_url,
    append_theme_to_url,
)
from .version import SDK_HEADER_NAME, SDK_HEADER_VALUE

Environment = str
SessionStatus = Literal[
    "pending",
    "authenticating",
    "active",
    "completed",
    "expired",
]
_SESSION_STATUSES: set[str] = {
    "pending",
    "authenticating",
    "active",
    "completed",
    "expired",
}


class SessionSyncAccountStatus(TypedDict):
    """Public camelCase sync state for one selected account."""

    accountId: str | None
    brokerId: str | None
    lastSyncedAt: str | None
    providerHealth: str
    syncError: str | None
    syncStatus: str


class SessionSyncStatusResponse(TypedDict):
    """Pollable session sync state; status strings remain forward-compatible."""

    accounts: list[SessionSyncAccountStatus]
    companyId: str
    sessionId: str
    status: str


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


_ERROR_CODE_BY_STATUS = {
    400: "VALIDATION",
    401: "AUTHENTICATION",
    403: "AUTHORIZATION",
    404: "NOT_FOUND",
    409: "CONFLICT",
    422: "VALIDATION",
    429: "RATE_LIMITED",
}
_STABLE_ERROR_CODES = {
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


class FeatureNotSupportedError(Exception):
    """The integration behind this account does not provide the requested feature.

    Raised for the API's ``FEATURE_NOT_SUPPORTED`` (HTTP 422) answer, e.g. account
    risk status on a broker that does not report it. It is an explicit answer,
    never an empty or "normal" result.
    """

    def __init__(
        self,
        message: str,
        *,
        feature: str | None = None,
        support_level: str | None = None,
        notes: str | None = None,
        account_id: str | None = None,
        trace_id: str | None = None,
        error: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = "FEATURE_NOT_SUPPORTED"
        self.feature = feature
        self.support_level = support_level
        self.notes = notes
        self.account_id = account_id
        self.trace_id = trace_id
        self.error = dict(error) if error is not None else None


class AccountRiskStatusDict(TypedDict, total=False):
    """Broker-reported risk / trading-restriction state for an account."""

    accountId: str
    supportLevel: Literal["supported", "partial"]
    supportNotes: str
    status: Literal[
        "normal", "restricted", "close_only", "liquidating", "blocked", "unknown"
    ]
    tradingAllowed: bool | None
    restrictions: list[str]
    brokerStatus: str | None
    reason: str | None
    effectiveAt: str | None
    observedAt: str | None


@dataclass(frozen=True)
class AccountOrderCommand:
    """Account-scoped order command payload."""

    order: AccountOrderPayload | Mapping[str, Any]


#: Canonical lowercase asset types the order API accepts. This is the wire contract.
ORDER_ASSET_TYPES: tuple[str, ...] = (
    "equity",
    "equity_option",
    "crypto",
    "future",
    "future_option",
    "forex",
    "bond",
    "cfd",
    "event_contract",
)

#: Deprecated uppercase public names (``FDXAssetType`` values) mapped to the canonical wire
#: values. ``OPTION`` maps to ``equity_option``. Accepted on input, never sent on the wire.
ORDER_ASSET_TYPE_ALIASES: dict[str, str] = {
    "EQUITY": "equity",
    "OPTION": "equity_option",
    "CRYPTO": "crypto",
    "FOREX": "forex",
    "FUTURE": "future",
    "FUTURE_OPTION": "future_option",
    "BOND": "bond",
    "CFD": "cfd",
    "EVENT_CONTRACT": "event_contract",
}


def to_order_asset_type_wire(value: Any) -> str | None:
    """Return the canonical wire asset type for an alias or canonical value, else None."""
    value = getattr(value, "value", value)
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    alias = ORDER_ASSET_TYPE_ALIASES.get(trimmed.upper())
    if alias is not None:
        return alias
    lower = trimmed.lower()
    return lower if lower in ORDER_ASSET_TYPES else None


def normalize_order_asset_type(order: Mapping[str, Any]) -> dict[str, Any]:
    """Copy an order, rewriting a known ``assetType``/``asset_type`` to its canonical value.

    Unrecognized values pass through unchanged (the API remains the authority).
    """
    normalized = dict(order)
    for key in ("assetType", "asset_type"):
        if key in normalized:
            wire = to_order_asset_type_wire(normalized[key])
            if wire is not None:
                normalized[key] = wire
    return normalized


def _read_session_field(data: dict[str, Any] | None, keys: tuple[str, ...]) -> str:
    if not data:
        return ""
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _read_session_status(
    data: dict[str, Any] | None, keys: tuple[str, ...]
) -> SessionStatus | None:
    value = _read_session_field(data, keys)
    if value not in _SESSION_STATUSES:
        return None
    return cast(SessionStatus, value)


def _read_session_bool(data: dict[str, Any] | None, keys: tuple[str, ...]) -> bool:
    if not data:
        return False
    for key in keys:
        if key in data:
            value = data[key]
            return value if type(value) is bool else False
    return False


def _failed_session_start(error: str) -> SessionStartResult:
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


def _append_query_param(url: str, name: str, value: str) -> str:
    parsed = urlparse(url)
    query_params = parse_qs(parsed.query)
    query_params[name] = [value]
    return urlunparse(parsed._replace(query=urlencode(query_params, doseq=True)))


class V1Client:
    """Versioned v1 client over generated transport."""

    def __init__(
        self,
        *,
        api_client: ApiClient,
        config: Configuration,
        api_key: str,
        environment: Environment = "live",
        max_retries: int = DEFAULT_MAX_RETRIES,
        timeout: float | None = None,
    ) -> None:
        self.api_client = api_client
        self.timeout = timeout
        self._realtime: RealtimeClient | None = None
        self.max_retries = max(0, int(max_retries))
        # Indirection so tests (and callers) can replace the backoff sleep.
        self._sleep = asyncio.sleep
        self.config = config
        self.api_key = api_key
        self.environment = self._validate_environment(environment)
        self.session_id: str | None = None
        self.company_id: str | None = None
        self.authorization: str | None = None
        self.csrf_token: str | None = None
        self.user_id: str | None = None
        self.session_status: SessionStatus | None = None
        self.authenticated = False

    def set_environment(self, environment: Environment) -> None:
        """Set the public v1 environment for subsequent requests."""
        self.environment = self._validate_environment(environment)

    def set_session_context(
        self,
        session_id: str,
        company_id: str | None = None,
        authorization: str | None = None,
        csrf_token: str | None = None,
    ) -> None:
        """Set session headers used by account-first v1 routes."""
        self.session_id = session_id
        self.company_id = company_id
        self.authorization = authorization
        if csrf_token is not None:
            self.csrf_token = csrf_token

    def get_session_id(self) -> str | None:
        return self.session_id

    def get_company_id(self) -> str | None:
        return self.company_id

    def get_user_id(self) -> str | None:
        return self.user_id

    def is_authed(self) -> bool:
        return self.authenticated

    async def init_session(self, api_key: str | None = None) -> FinaticResponse:
        return await self._request(
            "POST",
            "/api/v1/session/init",
            headers={"X-API-Key": api_key or self.api_key},
        )

    async def get_token(self, api_key: str | None = None) -> str:
        """Mint a 90-second one-time token for the browser Client SDK.

        Does not start a session. For redirect, call ``start_session()`` then
        ``get_portal_url()``.

        @example
        ```python
        token = await finatic.v1.get_token()
        ```
        """
        response = await self.init_session(api_key)
        if response.get("errors"):
            errors = response["errors"]
            message = (
                errors[0].get("message") if errors else "Failed to initialize session"
            )
            raise ValueError(str(message))
        session_data = response.get("data")
        token = _read_session_field(
            session_data if isinstance(session_data, dict) else None,
            ("one_time_token", "oneTimeToken"),
        )
        if not token:
            raise ValueError("Failed to get one-time token from /api/v1/session/init")
        return token

    async def start_session(
        self,
        *,
        one_time_token: str | None = None,
        user_id: str | None = None,
    ) -> SessionStartResult:
        if not one_time_token:
            if not self.api_key:
                return _failed_session_start("API key is required in the constructor.")
            try:
                one_time_token = await self.get_token()
            except Exception as error:
                return _failed_session_start(str(error))
        try:
            return await self._start_session_with_token(one_time_token, user_id)
        except Exception as error:
            return _failed_session_start(str(error))

    async def _start_session_with_token(
        self,
        one_time_token: str,
        user_id: str | None = None,
    ) -> SessionStartResult:
        body = {"user_id": user_id} if user_id else None
        response = await self._request(
            "POST",
            "/api/v1/session/start",
            body=body,
            headers={"One-Time-Token": one_time_token},
        )
        if response.get("errors"):
            errors = response["errors"]
            message = errors[0].get("message") if errors else "Failed to start session"
            raise ValueError(str(message))

        session_data = response.get("data")
        session_data_dict = session_data if isinstance(session_data, dict) else {}
        session_id = _read_session_field(session_data_dict, ("session_id", "sessionId"))
        company_id = _read_session_field(session_data_dict, ("company_id", "companyId"))
        csrf_token = _read_session_field(session_data_dict, ("csrf_token", "csrfToken"))
        response_user_id = _read_session_field(session_data_dict, ("user_id", "userId"))
        status = _read_session_status(session_data_dict, ("status",))
        provided_user_id_rejected = _read_session_bool(
            session_data_dict,
            ("provided_user_id_rejected", "providedUserIdRejected"),
        )
        portal_connection_management_pending = _read_session_bool(
            session_data_dict,
            (
                "portal_connection_management_pending",
                "portalConnectionManagementPending",
            ),
        )
        authenticated = status == "active" and bool(response_user_id)

        if session_id and company_id:
            self.set_session_context(session_id, company_id, csrf_token=csrf_token)

        self.session_status = status
        self.authenticated = authenticated
        self.user_id = response_user_id if authenticated else None

        return {
            "success": True,
            "session_id": session_id or None,
            "company_id": company_id or None,
            "error": None,
            "status": status,
            "user_id": response_user_id or None,
            "provided_user_id_rejected": provided_user_id_rejected,
            "portal_connection_management_pending": (
                portal_connection_management_pending
            ),
            "authenticated": authenticated,
        }

    async def get_portal_url(
        self,
        *,
        theme: str | dict[str, Any] | None = None,
        brokers: list[str] | None = None,
        kind: Literal["broker", "exchange"] | None = None,
        asset_types: list[str] | None = None,
        asset_classes: list[str] | None = None,
        capabilities: list[str] | None = None,
        stage: list[Literal["production", "beta", "alpha"]] | None = None,
        email: str | None = None,
        mode: Literal["light", "dark"] | None = None,
    ) -> str:
        """Return a Connect redirect URL. Does not open a browser iframe.

        @example
        ```python
        session = await finatic.v1.start_session()
        portal_url = await finatic.v1.get_portal_url(mode='dark')
        ```
        """
        if not self.session_id:
            raise ValueError("Session not initialized. Call v1.start_session() first.")

        response = await self._request("GET", "/api/v1/session/portal")
        if response.get("errors"):
            errors = response["errors"]
            message = errors[0].get("message") if errors else "Failed to get portal URL"
            raise ValueError(str(message))

        portal_data = response.get("data")
        portal_url = _read_session_field(
            portal_data if isinstance(portal_data, dict) else None,
            ("portal_url", "portalUrl"),
        )
        if not portal_url:
            raise ValueError("Invalid portal URL response: missing portal_url")

        parsed_url = urlparse(portal_url)
        if not parsed_url.scheme or not parsed_url.netloc:
            raise ValueError(f"Invalid portal URL received from API: {portal_url}")

        if theme:
            portal_url = append_theme_to_url(portal_url, theme)
        if brokers:
            portal_url = append_broker_filter_to_url(portal_url, brokers)
        if kind:
            portal_url = append_kind_to_url(portal_url, kind)
        if asset_types or asset_classes or capabilities:
            # asset_types is a deprecated alias of asset_classes.
            portal_url = append_asset_types_to_url(
                portal_url,
                asset_types=asset_types,
                asset_classes=asset_classes,
                capabilities=capabilities,
            )
        if stage:
            portal_url = append_stage_to_url(portal_url, list(stage))
        if email:
            portal_url = _append_query_param(portal_url, "email", email)
        if mode:
            portal_url = _append_query_param(portal_url, "mode", mode)
        return portal_url

    async def get_session_sync_status(
        self, session_id: str | None = None
    ) -> FinaticResponse[SessionSyncStatusResponse]:
        """Read selected-account sync readiness for an explicit or stored session."""
        resolved_session_id = session_id if session_id is not None else self.session_id
        if not resolved_session_id:
            raise ValueError(
                "Session ID is required. Pass session_id or initialize session context first."
            )

        response = await self._request(
            "GET",
            f"/api/v1/sessions/{quote(resolved_session_id, safe='')}/sync-status",
        )
        return cast(FinaticResponse[SessionSyncStatusResponse], response)

    async def get_session_user(self) -> dict[str, str]:
        if not self.session_id:
            raise ValueError("Session not initialized. Call v1.start_session() first.")

        response = await self._request("GET", f"/api/v1/session/{self.session_id}/user")
        if response.get("errors"):
            errors = response["errors"]
            message = (
                errors[0].get("message") if errors else "Failed to get session user"
            )
            raise ValueError(str(message))

        user_data = response.get("data")
        user_data_dict = user_data if isinstance(user_data, dict) else {}
        resolved_user_id = _read_session_field(user_data_dict, ("user_id", "userId"))
        if resolved_user_id:
            self.user_id = resolved_user_id

        return {
            "user_id": resolved_user_id,
            "company_id": self.company_id or "",
        }

    async def list_accounts(
        self,
        *,
        limit: int | None = None,
        offset: int | None = None,
        include_sync_status: bool | None = None,
    ) -> FinaticResponse:
        """List granted financial accounts. Server envelope uses ``data`` / ``errors``.

        @example
        ```python
        result = await finatic.v1.list_accounts()
        print(result.get('data'), result.get('traceId'))
        ```
        """
        return await self._request(
            "GET",
            "/api/v1/accounts",
            query=self._compact_query(
                {
                    "limit": limit,
                    "offset": offset,
                    "include_sync_status": include_sync_status,
                }
            ),
        )

    async def get_account(self, account_id: str) -> FinaticResponse:
        return await self._request("GET", f"/api/v1/accounts/{account_id}")

    async def get_accounts_allocation(
        self, *, as_of: str | date | None = None
    ) -> FinaticResponse:
        """Allocation across every granted account (optionally as of a date)."""
        return await self._request(
            "GET",
            "/api/v1/accounts/allocation",
            query=self._compact_query({"asOf": self._date_param(as_of)}),
        )

    async def get_account_allocation(
        self, account_id: str, *, as_of: str | date | None = None
    ) -> FinaticResponse:
        """Allocation for one account (optionally as of a date)."""
        return await self._request(
            "GET",
            f"/api/v1/accounts/{quote(str(account_id), safe='')}/allocation",
            query=self._compact_query({"asOf": self._date_param(as_of)}),
        )

    async def get_accounts_behavior_analytics(
        self,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        account_mode: str | None = None,
    ) -> FinaticResponse:
        """Trading behavior analytics across every granted account."""
        return await self._request(
            "GET",
            "/api/v1/accounts/analytics/behavior",
            query=self._compact_query(
                {
                    "startDate": self._date_param(start_date),
                    "endDate": self._date_param(end_date),
                    "accountMode": account_mode,
                }
            ),
        )

    async def get_account_behavior_analytics(
        self,
        account_id: str,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
    ) -> FinaticResponse:
        """Trading behavior analytics for one account."""
        return await self._request(
            "GET",
            f"/api/v1/accounts/{quote(str(account_id), safe='')}/analytics/behavior",
            query=self._compact_query(
                {
                    "startDate": self._date_param(start_date),
                    "endDate": self._date_param(end_date),
                }
            ),
        )

    async def get_accounts_concentration_analytics(
        self,
        *,
        as_of: str | date | None = None,
        top: int | None = None,
        account_mode: str | None = None,
    ) -> FinaticResponse:
        """Concentration analytics across every granted account."""
        return await self._request(
            "GET",
            "/api/v1/accounts/analytics/concentration",
            query=self._compact_query(
                {
                    "asOf": self._date_param(as_of),
                    "top": top,
                    "accountMode": account_mode,
                }
            ),
        )

    async def get_account_concentration_analytics(
        self,
        account_id: str,
        *,
        as_of: str | date | None = None,
        top: int | None = None,
    ) -> FinaticResponse:
        """Concentration analytics for one account."""
        return await self._request(
            "GET",
            f"/api/v1/accounts/{quote(str(account_id), safe='')}/analytics/concentration",
            query=self._compact_query(
                {
                    "asOf": self._date_param(as_of),
                    "top": top,
                }
            ),
        )

    async def get_accounts_risk_adjusted_analytics(
        self,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        risk_free_rate: float | None = None,
        account_mode: str | None = None,
    ) -> FinaticResponse:
        """Risk-adjusted return analytics across every granted account."""
        return await self._request(
            "GET",
            "/api/v1/accounts/analytics/risk-adjusted",
            query=self._compact_query(
                {
                    "startDate": self._date_param(start_date),
                    "endDate": self._date_param(end_date),
                    "riskFreeRate": risk_free_rate,
                    "accountMode": account_mode,
                }
            ),
        )

    async def get_account_risk_adjusted_analytics(
        self,
        account_id: str,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        risk_free_rate: float | None = None,
    ) -> FinaticResponse:
        """Risk-adjusted return analytics for one account."""
        return await self._request(
            "GET",
            f"/api/v1/accounts/{quote(str(account_id), safe='')}/analytics/risk-adjusted",
            query=self._compact_query(
                {
                    "startDate": self._date_param(start_date),
                    "endDate": self._date_param(end_date),
                    "riskFreeRate": risk_free_rate,
                }
            ),
        )

    async def list_account_holdings(
        self,
        account_id: str,
        *,
        as_of: str | date | None = None,
    ) -> FinaticResponse:
        """Holdings for one account (optionally as of a date)."""
        return await self._request(
            "GET",
            f"/api/v1/accounts/{quote(str(account_id), safe='')}/holdings",
            query=self._compact_query(
                {
                    "asOf": self._date_param(as_of),
                }
            ),
        )

    async def list_account_holdings_changes(
        self,
        account_id: str,
        *,
        from_date: str | date,
        to_date: str | date | None = None,
    ) -> FinaticResponse:
        """Holdings changes for one account between two dates."""
        return await self._request(
            "GET",
            f"/api/v1/accounts/{quote(str(account_id), safe='')}/holdings/changes",
            query=self._compact_query(
                {
                    "from": self._date_param(from_date),
                    "to": self._date_param(to_date),
                }
            ),
        )

    async def get_accounts_value_history(
        self,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        group_by: str | None = None,
    ) -> FinaticResponse:
        """Value history across every granted account."""
        return await self._request(
            "GET",
            "/api/v1/accounts/history",
            query=self._compact_query(
                {
                    "startDate": self._date_param(start_date),
                    "endDate": self._date_param(end_date),
                    "groupBy": group_by,
                }
            ),
        )

    async def get_account_value_history(
        self,
        account_id: str,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
    ) -> FinaticResponse:
        """Value history for one account."""
        return await self._request(
            "GET",
            f"/api/v1/accounts/{quote(str(account_id), safe='')}/history",
            query=self._compact_query(
                {
                    "startDate": self._date_param(start_date),
                    "endDate": self._date_param(end_date),
                }
            ),
        )

    async def get_accounts_realized_pnl(
        self,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
    ) -> FinaticResponse:
        """Realized P&L across every granted account."""
        return await self._request(
            "GET",
            "/api/v1/accounts/realized-pnl",
            query=self._compact_query(
                {
                    "startDate": self._date_param(start_date),
                    "endDate": self._date_param(end_date),
                }
            ),
        )

    async def get_account_realized_pnl(
        self,
        account_id: str,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
    ) -> FinaticResponse:
        """Realized P&L for one account."""
        return await self._request(
            "GET",
            f"/api/v1/accounts/{quote(str(account_id), safe='')}/realized-pnl",
            query=self._compact_query(
                {
                    "startDate": self._date_param(start_date),
                    "endDate": self._date_param(end_date),
                }
            ),
        )

    async def list_account_fills(
        self,
        account_id: str,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        limit: int | None = None,
        page_token: str | None = None,
    ) -> FinaticResponse:
        """Fills for one account, newest page first; follow ``page_token``."""
        return await self._request(
            "GET",
            f"/api/v1/accounts/{quote(str(account_id), safe='')}/fills",
            query=self._compact_query(
                {
                    "startDate": self._date_param(start_date),
                    "endDate": self._date_param(end_date),
                    "limit": limit,
                    "pageToken": page_token,
                }
            ),
        )

    async def get_account_risk_status(
        self, account_id: str
    ) -> FinaticResponse[AccountRiskStatusDict]:
        """Broker-reported risk / trading-restriction state for one account.

        Raises ``FeatureNotSupportedError`` when the integration does not provide
        it (see the catalog's ``capabilities.accountRiskStatus``); other errors
        use the normal envelope. A supported integration that has not reported
        yet returns ``status: "unknown"``, never ``"normal"``.

        @example
        ```python
        try:
            result = await finatic.v1.get_account_risk_status('acct_123')
        except FeatureNotSupportedError as error:
            print(error.notes)
        ```
        """
        response = await self._request(
            "GET", f"/api/v1/accounts/{quote(str(account_id), safe='')}/risk-status"
        )
        for error in response.get("errors") or []:
            if isinstance(error, dict) and error.get("code") == "FEATURE_NOT_SUPPORTED":
                details = error.get("details")
                details = details if isinstance(details, dict) else {}
                raise FeatureNotSupportedError(
                    str(error.get("message") or "Feature not supported"),
                    feature=details.get("feature"),
                    support_level=details.get("support_level"),
                    notes=details.get("notes"),
                    account_id=details.get("account_id") or str(account_id),
                    trace_id=response.get("traceId"),
                    error=error,
                )
        return cast("FinaticResponse[AccountRiskStatusDict]", response)

    async def list_account_resource(
        self,
        account_id: str,
        resource: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
        page_token: str | None = None,
    ) -> FinaticResponse:
        """List one page of an account resource.

        Prefer ``page_token`` (the previous response's
        ``meta["next_page_token"]``) over ``offset``; they cannot be combined.
        """
        self._validate_resource(resource)
        return await self._request(
            "GET",
            f"/api/v1/accounts/{account_id}/{resource}",
            query=self._compact_query(
                {"limit": limit, "offset": offset, "pageToken": page_token}
            ),
        )

    async def iterate_account_resource(
        self,
        account_id: str,
        resource: str,
        *,
        limit: int | None = None,
        page_token: str | None = None,
    ) -> AsyncIterator[Any]:
        """Yield every row of an account resource using keyset pagination.

        Raises ``ApiError`` (a ``ValueError``) if any page returns an API error.

        @example
        ```python
        async for order in finatic.v1.iterate_account_resource('acct_123', 'orders'):
            print(order)
        ```
        """
        self._validate_resource(resource)
        async for row in paginate(
            lambda token: self.list_account_resource(
                account_id, resource, limit=limit, page_token=token
            ),
            start=page_token,
            label=resource,
        ):
            yield row

    async def list_balances(
        self,
        account_id: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
        page_token: str | None = None,
    ) -> FinaticResponse:
        return await self.list_account_resource(
            account_id,
            "balances",
            limit=limit,
            offset=offset,
            page_token=page_token,
        )

    async def list_positions(
        self,
        account_id: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
        page_token: str | None = None,
    ) -> FinaticResponse[list[FDXBrokerPositionDict]]:
        """Positions for one financial account.

        @example
        ```python
        result = await finatic.v1.list_positions('acct_123')
        ```
        """
        return await self.list_account_resource(
            account_id,
            "positions",
            limit=limit,
            offset=offset,
            page_token=page_token,
        )

    async def list_transactions(
        self,
        account_id: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
        page_token: str | None = None,
    ) -> FinaticResponse:
        return await self.list_account_resource(
            account_id,
            "transactions",
            limit=limit,
            offset=offset,
            page_token=page_token,
        )

    async def list_orders(
        self,
        account_id: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
        page_token: str | None = None,
    ) -> FinaticResponse[list[FDXBrokerOrderDict]]:
        return await self.list_account_resource(
            account_id,
            "orders",
            limit=limit,
            offset=offset,
            page_token=page_token,
        )

    def iterate_orders(
        self, account_id: str, *, limit: int | None = None
    ) -> AsyncIterator[FDXBrokerOrderDict]:
        """Yield every order of an account (keyset pagination)."""
        return self.iterate_account_resource(account_id, "orders", limit=limit)

    def iterate_positions(
        self, account_id: str, *, limit: int | None = None
    ) -> AsyncIterator[FDXBrokerPositionDict]:
        """Yield every position of an account (keyset pagination)."""
        return self.iterate_account_resource(account_id, "positions", limit=limit)

    def iterate_balances(
        self, account_id: str, *, limit: int | None = None
    ) -> AsyncIterator[Any]:
        """Yield every balance row of an account (keyset pagination)."""
        return self.iterate_account_resource(account_id, "balances", limit=limit)

    def iterate_transactions(
        self, account_id: str, *, limit: int | None = None
    ) -> AsyncIterator[Any]:
        """Yield every transaction of an account (keyset pagination)."""
        return self.iterate_account_resource(account_id, "transactions", limit=limit)

    async def get_account_order(
        self, account_id: str, order_id: str
    ) -> FinaticResponse[FDXBrokerOrderDict]:
        return await self._request(
            "GET", f"/api/v1/accounts/{account_id}/orders/{order_id}"
        )

    async def get_account_order_fills(
        self,
        account_id: str,
        order_id: str,
        *,
        limit: int | None = None,
        offset: int | None = None,
    ) -> FinaticResponse[list[FDXBrokerOrderFillDict]]:
        """One page of fills for an order (offset-paged; ``limit`` <= 1000)."""
        return await self._request(
            "GET",
            f"/api/v1/accounts/{account_id}/orders/{order_id}/fills",
            query=self._compact_query({"limit": limit, "offset": offset}),
        )

    async def iterate_order_fills(
        self,
        account_id: str,
        order_id: str,
        *,
        limit: int | None = None,
    ) -> AsyncIterator[FDXBrokerOrderFillDict]:
        """Yield every fill of an order, following ``meta.next_offset``.

        Raises ``ApiError`` (a ``ValueError``) if any page returns an API error.

        @example
        ```python
        async for fill in finatic.v1.iterate_order_fills('acct_123', 'ord_1'):
            print(fill)
        ```
        """
        async for row in paginate(
            lambda offset: self.get_account_order_fills(
                account_id, order_id, limit=limit, offset=offset or None
            ),
            mode="offset",
            label="fills",
        ):
            yield row

    async def get_account_order_events(
        self, account_id: str, order_id: str
    ) -> FinaticResponse[list[FDXBrokerOrderEventDict]]:
        return await self._request(
            "GET", f"/api/v1/accounts/{account_id}/orders/{order_id}/events"
        )

    async def get_account_order_schema(
        self,
        account_id: str,
        action: Literal["place", "modify", "cancel"],
        *,
        broker: str | None = None,
    ) -> FinaticResponse[AccountOrderSchemaResponseDict]:
        query: dict[str, Any] = {"action": action}
        if broker is not None:
            query["broker"] = broker
        return await self._request(
            "GET",
            f"/api/v1/accounts/{account_id}/order-schemas",
            query=query,
        )

    async def create_account_order(
        self,
        account_id: str,
        order: AccountOrderPayload | Mapping[str, Any],
        *,
        idempotency_key: str,
    ) -> FinaticResponse[FDXBrokerOrderCommandResultDict]:
        return await self._account_order_request(
            "POST", f"/api/v1/accounts/{account_id}/orders", order, idempotency_key
        )

    async def modify_account_order(
        self,
        account_id: str,
        order_id: str,
        order: AccountOrderPayload | Mapping[str, Any],
        *,
        idempotency_key: str,
    ) -> FinaticResponse[FDXBrokerOrderCommandResultDict]:
        return await self._account_order_request(
            "PATCH",
            f"/api/v1/accounts/{account_id}/orders/{order_id}",
            order,
            idempotency_key,
        )

    async def cancel_account_order(
        self,
        account_id: str,
        order_id: str,
        *,
        idempotency_key: str,
    ) -> FinaticResponse:
        return await self._account_order_request(
            "DELETE",
            f"/api/v1/accounts/{account_id}/orders/{order_id}",
            None,
            idempotency_key,
        )

    async def list_account_grants(self) -> FinaticResponse:
        return await self._request("GET", "/api/v1/account-grants")

    async def get_account_grant(self, grant_id: str) -> FinaticResponse:
        return await self._request("GET", f"/api/v1/account-grants/{grant_id}")

    async def update_account_grant(
        self, grant_id: str, update: dict[str, Any]
    ) -> FinaticResponse:
        return await self._request(
            "PATCH", f"/api/v1/account-grants/{grant_id}", body=update
        )

    async def revoke_account_grant(self, grant_id: str) -> FinaticResponse:
        return await self._request("POST", f"/api/v1/account-grants/{grant_id}/revoke")

    async def offboard_broker_connection(
        self,
        user_id: str,
        account_id: str,
        *,
        idempotency_key: str,
    ) -> FinaticResponse:
        """Offboard one account-selected broker connection without its internal ID."""
        return await self._request(
            "POST",
            f"/api/v1/users/{user_id}/broker-connections/offboarding",
            body={"accountId": account_id},
            headers={"Idempotency-Key": self._require_idempotency_key(idempotency_key)},
        )

    async def batch_revoke_account_grants(
        self,
        grant_ids: list[str],
        *,
        declared_count: int,
        confirmation: str,
        idempotency_key: str,
    ) -> FinaticResponse:
        """Revoke several grants at once; the API requires the declared count and confirmation text."""
        return await self._request(
            "POST",
            "/api/v1/account-grants/batch-revoke",
            body={
                "grantIds": list(grant_ids),
                "declaredCount": declared_count,
                "confirmation": confirmation,
            },
            headers={"Idempotency-Key": self._require_idempotency_key(idempotency_key)},
        )

    async def offboard_user(
        self, user_id: str, *, idempotency_key: str
    ) -> FinaticResponse:
        """Remove a user's data from the company (``POST /users/{userId}/offboarding``)."""
        return await self._request(
            "POST",
            f"/api/v1/users/{quote(str(user_id), safe='')}/offboarding",
            headers={"Idempotency-Key": self._require_idempotency_key(idempotency_key)},
        )

    async def list_integrations(
        self, *, environment: Literal["live", "sandbox"] | None = None
    ) -> FinaticResponse:
        """Public integration catalog with capabilities and health (no session needed)."""
        return await self._request(
            "GET",
            "/api/v1/integrations",
            query=self._compact_query({"environment": environment}),
        )

    async def get_public_order_schema(
        self,
        broker: str,
        *,
        action: Literal["place", "modify", "cancel"] | None = None,
        asset_type: str | None = None,
    ) -> FinaticResponse:
        """A broker's order schema from the public catalog (``GET /integrations/{broker}/order-schema``)."""
        return await self._request(
            "GET",
            f"/api/v1/integrations/{quote(str(broker), safe='')}/order-schema",
            query=self._compact_query({"action": action, "assetType": asset_type}),
        )

    async def create_realtime_ticket(self) -> FinaticResponse:
        """One-time WebSocket ticket for the current session (valid 30 seconds)."""
        return await self._request("POST", "/api/v1/realtime/ticket")

    def realtime(self, **options: Any) -> RealtimeClient:
        """Realtime (beta) client for the current session; needs ``start_session``.

        The same client is returned on every call. Options are passed to
        :class:`RealtimeClient` on first use (``socket_factory``,
        ``heartbeat_seconds``, ...).
        """
        self._require_session_id()
        if self._realtime is None:
            self._realtime = RealtimeClient(self._fetch_realtime_ticket, **options)
        return self._realtime

    async def _fetch_realtime_ticket(self) -> RealtimeTicket:
        response = await self.create_realtime_ticket()
        error = ApiError.from_envelope(response)
        if error is not None:
            raise error
        data = self._extract_data(response) or {}
        ticket, url = data.get("ticket"), data.get("url")
        if not ticket or not url:
            raise ApiError("Realtime ticket response is missing ticket or url", 502)
        return RealtimeTicket(ticket=ticket, url=url, expires_at=data.get("expires_at"))

    async def set_mt_ingest_host(self, hostname: str) -> FinaticResponse:
        """Request a custom MetaTrader ingest hostname (enterprise; live company key)."""
        return await self._request(
            "PUT", "/api/v1/company/mt-ingest-host", body={"hostname": hostname}
        )

    async def remove_mt_ingest_host(self) -> FinaticResponse:
        """Fall back to the shared ingress."""
        return await self._request("DELETE", "/api/v1/company/mt-ingest-host")

    async def get_mt_ingest_host_status(self) -> FinaticResponse:
        """Lifecycle status and the exact DNS records to create."""
        return await self._request("GET", "/api/v1/company/mt-ingest-host/status")

    async def verify_mt_ingest_host(self) -> FinaticResponse:
        """Schedule a DNS/TLS check now (throttled server-side)."""
        return await self._request("POST", "/api/v1/company/mt-ingest-host/verify")

    async def get_webhook_catalog(self) -> FinaticResponse:
        return await self._request("GET", "/api/v1/webhooks/catalog")

    async def get_webhook_payload_schema(self) -> FinaticResponse:
        return await self._request("GET", "/api/v1/webhooks/payload-schema")

    async def list_webhook_subscriptions(
        self,
    ) -> FinaticResponse:
        return await self._request("GET", "/api/v1/webhooks/subscriptions")

    async def create_webhook_subscription(
        self, subscription: FDXWebhookSubscriptionCreateDict | dict[str, Any]
    ) -> FinaticResponse:
        return await self._request(
            "POST", "/api/v1/webhooks/subscriptions", body=subscription
        )

    async def update_webhook_subscription(
        self,
        subscription_id: str,
        update: FDXWebhookSubscriptionUpdateDict | dict[str, Any],
    ) -> FinaticResponse:
        return await self._request(
            "PATCH",
            f"/api/v1/webhooks/subscriptions/{subscription_id}",
            body=update,
        )

    async def revoke_webhook_subscription(
        self, subscription_id: str
    ) -> FinaticResponse:
        return await self._request(
            "POST", f"/api/v1/webhooks/subscriptions/{subscription_id}/revoke"
        )

    async def _account_order_request(
        self,
        method: str,
        path: str,
        order: AccountOrderPayload | Mapping[str, Any] | None,
        idempotency_key: str,
    ) -> FinaticResponse[FDXBrokerOrderCommandResultDict]:
        if not idempotency_key:
            raise ValueError("idempotency_key is required for account order commands")
        headers = {"Idempotency-Key": idempotency_key}
        normalized_order = (
            order.to_dict() if isinstance(order, AccountOrderPayload) else order
        )
        body = (
            {"order": normalize_order_asset_type(normalized_order)}
            if normalized_order is not None
            else None
        )
        return await self._request(method, path, body=body, headers=headers)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> FinaticResponse:
        url = self._url(path, query)
        header_params = self._headers(headers)
        # Only reads and keyed writes are retried: a write without an
        # Idempotency-Key may already have taken effect on the server.
        retryable = self.max_retries > 0 and is_retryable_request(method, header_params)
        attempt = 0
        while True:
            try:
                response = await self._send(method, url, header_params, body)
            except RETRYABLE_EXCEPTIONS:
                if not retryable or attempt >= self.max_retries:
                    raise
                await self._sleep(backoff_delay(attempt))
                attempt += 1
                continue
            status = getattr(response, "status", None)
            if (
                retryable
                and attempt < self.max_retries
                and status in RETRYABLE_STATUSES
            ):
                response_headers = self._response_headers(response)
                retry_after = parse_retry_after(
                    response_headers.get("Retry-After")
                    if hasattr(response_headers, "get")
                    else None
                )
                if retry_after is None or retry_after <= MAX_RETRY_AFTER_SECONDS:
                    await self._sleep(
                        retry_after
                        if retry_after is not None
                        else backoff_delay(attempt)
                    )
                    attempt += 1
                    continue
            return self._deserialize_response(response)

    async def _send(
        self,
        method: str,
        url: str,
        header_params: dict[str, str],
        body: dict[str, Any] | None,
    ) -> Any:
        call_api = self.api_client.call_api
        extra: dict[str, Any] = {}
        if (
            self.timeout
            and "_request_timeout" in inspect.signature(call_api).parameters
        ):
            extra["_request_timeout"] = self.timeout
        if inspect.iscoroutinefunction(call_api):
            response = await call_api(
                method,
                url,
                header_params=header_params,
                body=body,
                **extra,
            )
        else:
            response = await asyncio.to_thread(
                call_api,
                method,
                url,
                header_params=header_params,
                body=body,
                **extra,
            )
        read = getattr(response, "read", None)
        if read is not None:
            if inspect.iscoroutinefunction(read):
                await read()
            else:
                await asyncio.to_thread(read)
        return response

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "X-API-Key": self.api_key,
            "X-Finatic-Environment": self.environment,
            SDK_HEADER_NAME: SDK_HEADER_VALUE,
        }
        if self.session_id:
            headers["X-Session-ID"] = self.session_id
        if self.company_id:
            headers["X-Company-ID"] = self.company_id
        if self.authorization:
            headers["Authorization"] = self.authorization
        if self.csrf_token:
            headers["X-CSRF-Token"] = self.csrf_token
        if extra:
            headers.update({key: value for key, value in extra.items() if value})
        return headers

    def _url(self, path: str, query: dict[str, Any] | None = None) -> str:
        host = self.config.host.rstrip("/")
        url = f"{host}{path}"
        if query:
            url = f"{url}?{urlencode(query, doseq=True)}"
        return url

    def _deserialize_response(self, response: Any) -> FinaticResponse:
        status = getattr(response, "status", None)
        data = getattr(response, "data", None)
        headers = self._response_headers(response)
        failed = isinstance(status, int) and not 200 <= status <= 299
        try:
            if isinstance(data, bytes):
                payload: Any = json.loads(data.decode("utf-8")) if data else {}
            elif isinstance(data, str):
                payload = json.loads(data) if data else {}
            else:
                payload = data if data is not None else {}
        except ValueError:
            if not failed:
                raise
            # Non-envelope failure (HTML/plain text): keep status and message.
            text = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
            payload = {"message": str(text).strip()[:500]}

        if failed and isinstance(status, int):
            return self._error_envelope(
                payload=payload,
                status=status,
                trace_id=self._trace_id(payload, headers),
            )

        return self._success_envelope(
            payload=payload,
            trace_id=self._trace_id(payload, headers),
        )

    def _success_envelope(self, payload: Any, trace_id: str | None) -> FinaticResponse:
        if isinstance(payload, dict) and (
            "traceId" in payload or "data" in payload or "errors" in payload
        ):
            envelope = dict(payload)
            if trace_id and not envelope.get("traceId"):
                envelope["traceId"] = trace_id
            envelope.setdefault("data", None)
            envelope.setdefault("warnings", [])
            envelope.setdefault("errors", [])
            return cast(FinaticResponse, envelope)

        if isinstance(payload, dict) and (
            "success" in payload or "error" in payload or "warning" in payload
        ):
            success = payload.get("success")
            data = success.get("data") if isinstance(success, dict) else None
            errors = self._errors_from_api_error(payload.get("error"))
            warnings = payload.get("warnings", payload.get("warning")) or []
            success_envelope: dict[str, Any] = {
                "traceId": self._trace_id(payload, None) or trace_id,
                "data": data,
                "warnings": warnings,
                "errors": errors,
            }
            meta = success.get("meta") if isinstance(success, dict) else None
            if isinstance(meta, dict):
                success_envelope["meta"] = meta
            return cast(FinaticResponse, success_envelope)

        return cast(
            FinaticResponse,
            {
                "traceId": trace_id,
                "data": payload,
                "warnings": [],
                "errors": [],
            },
        )

    def _error_envelope(
        self, *, payload: Any, status: int, trace_id: str | None
    ) -> FinaticResponse:
        if isinstance(payload, dict):
            error_payload = payload.get("error")
            errors_payload = payload.get("errors")
            if isinstance(errors_payload, list) and errors_payload:
                error = self._normalize_error(errors_payload[0], status)
            elif isinstance(error_payload, dict):
                error = self._normalize_error(error_payload, status)
            else:
                message = (
                    payload.get("message")
                    or payload.get("detail")
                    or payload.get("title")
                    or payload
                )
                error = {"message": str(message)}
                field_path = extract_error_field(payload)
                if field_path:
                    error["field"] = field_path
            warnings = payload.get("warnings", payload.get("warning")) or []
        else:
            error = {"message": str(payload)}
            warnings = []

        error = self._normalize_error(error, status)

        return {
            "traceId": trace_id,
            "data": None,
            "warnings": warnings,
            "errors": [error],
        }

    def _errors_from_api_error(self, error: Any) -> list[dict[str, Any]]:
        if error is None:
            return []
        if isinstance(error, list):
            return [
                self._normalize_error(item, None)
                for item in error
                if isinstance(item, dict)
            ]
        if isinstance(error, dict):
            return [self._normalize_error(error, None)]
        return [self._normalize_error({"message": str(error)}, None)]

    def _normalize_error(self, error: Any, status: int | None) -> dict[str, Any]:
        if isinstance(error, dict):
            normalized = dict(error)
        else:
            normalized = {"message": str(error)}
        if status is not None:
            normalized["status"] = status
        category = normalized.get("category")
        code = normalized.get("code")
        if category not in _STABLE_ERROR_CODES:
            category = self._error_category_for_status(status, normalized)
            normalized["category"] = category
        if not isinstance(code, str) or not code:
            normalized["code"] = str(category)
        normalized.setdefault("message", "")
        field_path = extract_error_field(normalized)
        if field_path:
            normalized["field"] = field_path
        return normalized

    def _error_category_for_status(
        self, status: int | None, error: dict[str, Any]
    ) -> str:
        raw_message = str(error.get("message", "")).lower()
        if "reauth" in raw_message or "re-authoriz" in raw_message:
            return "REAUTH_REQUIRED"
        if "provider" in raw_message or "broker" in raw_message:
            return "PROVIDER_ERROR"
        if status is None:
            return "INTERNAL"
        return _ERROR_CODE_BY_STATUS.get(status, "INTERNAL")

    def _trace_id(self, payload: Any, headers: Any) -> str | None:
        if isinstance(payload, dict):
            trace_id = payload.get("traceId") or payload.get("trace_id")
            if isinstance(trace_id, str):
                return trace_id
        if headers is not None:
            for name in ("x-trace-id", "X-Trace-ID", "x-request-id", "X-Request-ID"):
                value = headers.get(name) if hasattr(headers, "get") else None
                if isinstance(value, str):
                    return value
        return None

    def _response_headers(self, response: Any) -> Any:
        headers = getattr(response, "headers", None)
        if headers is not None:
            return headers
        getheaders = getattr(response, "getheaders", None)
        if callable(getheaders):
            return getheaders()
        return None

    def _extract_data(self, response: FinaticResponse) -> Any:
        if isinstance(response, dict) and "data" in response:
            return response.get("data")
        success = response.get("success") if isinstance(response, dict) else None
        if isinstance(success, dict):
            return success.get("data")
        return None

    def _require_session_id(self) -> str:
        if not self.session_id:
            raise ValueError("Session not initialized. Call v1.start_session() first.")
        return self.session_id

    @staticmethod
    def _require_idempotency_key(idempotency_key: str) -> str:
        if not idempotency_key:
            raise ValueError("idempotency_key is required")
        return idempotency_key

    @staticmethod
    def _date_param(value: str | date | None) -> str | None:
        return value.isoformat() if isinstance(value, date) else value

    def _compact_query(self, query: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in query.items() if value is not None}

    def _validate_environment(self, environment: Environment) -> Environment:
        if environment not in {"live", "sandbox"}:
            raise ValueError("environment must be either 'live' or 'sandbox'")
        return environment

    def _validate_resource(self, resource: str) -> None:
        allowed = {
            "balances",
            "positions",
            "transactions",
            "orders",
        }
        if resource not in allowed:
            raise ValueError(f"Unsupported account resource: {resource}")
