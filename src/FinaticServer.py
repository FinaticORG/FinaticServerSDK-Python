"""Finatic Server SDK entry point.

Hand-written and thin: every API operation is the *generated* client, exposed as
``*_api`` readers (``finatic.accounts_api.list_orders(account_id)``) that share one
configured transport (company API key, session id, SDK header, environment,
retries, typed errors). This class adds only the session / portal / order /
pagination / realtime helpers the generated layer cannot express.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from datetime import date, datetime
from typing import Any, Literal

from finatic_server.api import (
    AccountGrantsApi,
    AccountsApi,
    IntegrationsApi,
    RealtimeApi,
    SessionApi,
    SessionsApi,
    UserLifecycleApi,
    WebhooksApi,
)
from finatic_server.configuration import Configuration
from finatic_server.models.session_start_request import SessionStartRequest

from .config import SdkConfig, get_config, resolve_environment
from .helpers.envelope import success_data
from .helpers.errors import ApiError, FeatureNotSupportedError
from .helpers.orders import order_command_request, require_idempotency_key
from .helpers.pagination import PageMode, paginate
from .helpers.portal import build_portal_url
from .helpers.session import (
    SessionStartResult,
    failed_session_start,
    session_start_result,
)
from .helpers.transport import FinaticApiClient
from .realtime import RealtimeClient, RealtimeTicket
from .utils.logger import get_logger

ACCOUNT_RESOURCES = frozenset({"balances", "positions", "transactions", "orders"})
_COMPANY_KEY = "FinaticCompanyApiKey"
_SESSION_KEY = "FinaticSession"


def _merge_sdk_config(sdk_config: SdkConfig | dict[str, Any] | None) -> SdkConfig:
    merged_config = get_config()
    if sdk_config is None:
        return merged_config
    if isinstance(sdk_config, SdkConfig):
        for field_name in sdk_config.__dataclass_fields__:
            setattr(merged_config, field_name, getattr(sdk_config, field_name))
        return merged_config
    for key, value in sdk_config.items():
        if hasattr(merged_config, key):
            setattr(merged_config, key, value)
    return merged_config


class FinaticServer:
    """Server-side client. Keep it on your backend: it holds the company API key."""

    def __init__(
        self,
        api_key: str,
        sdk_config: SdkConfig | dict[str, Any] | None = None,
    ) -> None:
        self.api_key = api_key
        self.sdk_config = _merge_sdk_config(sdk_config)
        self.sdk_config.environment = resolve_environment(
            api_key, self.sdk_config.environment
        )
        if self.sdk_config.environment not in {"live", "sandbox"}:
            raise ValueError("environment must be either 'live' or 'sandbox'")
        self.logger = get_logger(self.sdk_config)

        self.configuration = Configuration(
            host=self.sdk_config.base_url, api_key={_COMPANY_KEY: api_key}
        )
        self.api_client = FinaticApiClient(
            self.configuration,
            environment=self.sdk_config.environment,
            max_retries=self.sdk_config.max_retries,
            timeout=self.sdk_config.timeout,
        )
        self._company_id: str | None = None
        self._user_id: str | None = None
        self._authenticated = False
        self._realtime: RealtimeClient | None = None
        # Generated operations, one reader per API tag.
        self.accounts_api = AccountsApi(self.api_client)
        self.account_grants_api = AccountGrantsApi(self.api_client)
        self.session_api = SessionApi(self.api_client)
        self.sessions_api = SessionsApi(self.api_client)
        self.webhooks_api = WebhooksApi(self.api_client)
        self.user_lifecycle_api = UserLifecycleApi(self.api_client)
        self.integrations_api = IntegrationsApi(self.api_client)
        self.realtime_api = RealtimeApi(self.api_client)

    @classmethod
    async def init(
        cls,
        api_key: str,
        user_id: str | None = None,
        sdk_config: SdkConfig | dict[str, Any] | None = None,
    ) -> FinaticServer:
        """Create a client and start a session (authenticated when ``user_id`` is given)."""
        instance = cls(api_key, sdk_config)
        result = await instance.start_session(user_id=user_id)
        if not result["success"]:
            raise ValueError(
                str(
                    result["error"]
                    or "Session initialization failed. Check the API key and "
                    "/api/v1/session/init + /start responses."
                )
            )
        if user_id is not None and not result["authenticated"]:
            raise ValueError(
                "Session initialization failed: requested user identity was not "
                "authenticated."
            )
        if not instance.session_id:
            raise ValueError("Session initialization failed: missing session_id.")
        return instance

    async def close(self) -> None:
        """Close the HTTP connection pool."""
        if self._realtime is not None:
            await self._realtime.close()
            self._realtime = None
        await self.api_client.close()

    async def __aenter__(self) -> FinaticServer:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    # -- environment / session state -------------------------------------------------

    def environment(self) -> str:
        """The environment in use (``live`` or ``sandbox``), after auto-detection."""
        return self.api_client.environment

    def set_environment(self, environment: Literal["live", "sandbox"]) -> None:
        if environment not in {"live", "sandbox"}:
            raise ValueError("environment must be either 'live' or 'sandbox'")
        self.api_client.set_default_header("X-Finatic-Environment", environment)
        self.sdk_config.environment = environment

    @property
    def session_id(self) -> str | None:
        """Current session id (``None`` before ``start_session``)."""
        return self.configuration.api_key.get(_SESSION_KEY)

    @session_id.setter
    def session_id(self, value: str | None) -> None:
        """Reuse a session started elsewhere."""
        if value:
            self.configuration.api_key[_SESSION_KEY] = value
        else:
            self.configuration.api_key.pop(_SESSION_KEY, None)

    def get_session_id(self) -> str | None:
        return self.session_id

    def get_company_id(self) -> str | None:
        return self._company_id

    def get_user_id(self) -> str | None:
        return self._user_id

    def is_authed(self) -> bool:
        return self._authenticated

    def _require_session_id(self) -> str:
        if not self.session_id:
            raise ValueError("Session not initialized. Call start_session() first.")
        return self.session_id

    # -- session / portal ------------------------------------------------------------

    async def get_token(self) -> str:
        """Mint a 90-second one-time token for the browser Client SDK.

        Does not start a session. Never send the API key to a device.
        """
        data = success_data(await self.session_api.init_session())
        token = getattr(data, "one_time_token", None)
        if not token:
            raise ValueError("Failed to get one-time token from /api/v1/session/init")
        return str(token)

    async def start_session(
        self,
        *,
        one_time_token: str | None = None,
        user_id: str | None = None,
    ) -> SessionStartResult:
        """Start a session (mints a token first unless ``one_time_token`` is given).

        Pass the portal user id (Connect ``onSuccess`` / ``account.grant.created``)
        for an authenticated session. Never raises on API failures: check
        ``result["success"]`` and ``result["authenticated"]``.
        """
        try:
            token = one_time_token or await self.get_token()
            request = SessionStartRequest(user_id=user_id) if user_id else None
            data = success_data(
                await self.session_api.start_session(
                    token, session_start_request=request
                )
            )
            result = session_start_result(data)
        except Exception as error:
            self._authenticated = False
            self._user_id = None
            return failed_session_start(str(error))
        if result["session_id"]:
            self.session_id = result["session_id"]
            self._company_id = result["company_id"]
        self._authenticated = result["authenticated"]
        self._user_id = result["user_id"] if result["authenticated"] else None
        return result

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
        """Connect redirect URL for the current session. Treat it as a secret.

        ``asset_types`` is a deprecated alias of ``asset_classes``.
        """
        session_id = self._require_session_id()
        data = success_data(await self.session_api.get_portal_url(session_id))
        return build_portal_url(
            getattr(data, "portal_url", None),
            theme=theme,
            brokers=brokers,
            kind=kind,
            asset_types=asset_types,
            asset_classes=asset_classes,
            capabilities=capabilities,
            stage=list(stage) if stage else None,
            email=email,
            mode=mode,
        )

    async def get_session_user(self) -> dict[str, str]:
        """User of the current session; remembers the user id."""
        session_id = self._require_session_id()
        data = success_data(await self.session_api.get_session_user(session_id))
        user_id = str(getattr(data, "user_id", "") or "")
        if user_id:
            self._user_id = user_id
        return {"user_id": user_id, "company_id": self._company_id or ""}

    # -- realtime --------------------------------------------------------------------

    def realtime(self, **options: Any) -> RealtimeClient:
        """Realtime (beta) client for the current session; needs ``start_session``.

        The same client is returned on every call; options apply on first use.
        """
        self._require_session_id()
        if self._realtime is None:
            self._realtime = RealtimeClient(self._fetch_realtime_ticket, **options)
        return self._realtime

    async def _fetch_realtime_ticket(self) -> RealtimeTicket:
        data = success_data(await self.realtime_api.create_realtime_ticket())
        ticket, url = getattr(data, "ticket", None), getattr(data, "url", None)
        if not ticket or not url:
            raise ApiError("Realtime ticket response is missing ticket or url", 502)
        expires_at = getattr(data, "expires_at", None)
        return RealtimeTicket(
            ticket=ticket,
            url=url,
            expires_at=expires_at.isoformat()
            if isinstance(expires_at, datetime)
            else expires_at,
        )

    # -- orders ----------------------------------------------------------------------

    async def create_account_order(
        self,
        account_id: str,
        order: Mapping[str, Any] | Any,
        *,
        idempotency_key: str,
        broker: str | None = None,
    ) -> Any:
        """Place an order (``POST /accounts/{id}/orders``).

        ``order`` holds broker fields (see ``accounts_api.get_order_schemas``);
        provider-specific keys are sent unchanged. An ``event_contract`` order must
        carry ``positionEffect`` ``open`` or ``close`` (``EventContractOrderValidationError``
        otherwise, before any request). ``idempotency_key`` is required and makes the
        call safe to retry.
        """
        key = require_idempotency_key(idempotency_key)
        body = order_command_request(order, broker, place=True)
        return await self.accounts_api.place_order(account_id, key, body)

    async def modify_account_order(
        self,
        account_id: str,
        order_id: str,
        order: Mapping[str, Any] | Any,
        *,
        idempotency_key: str,
        broker: str | None = None,
    ) -> Any:
        """Modify an order (same body rules as :meth:`create_account_order`)."""
        key = require_idempotency_key(idempotency_key)
        body = order_command_request(order, broker)
        return await self.accounts_api.modify_order(account_id, order_id, key, body)

    async def cancel_account_order(
        self,
        account_id: str,
        order_id: str,
        *,
        idempotency_key: str,
        broker: str | None = None,
    ) -> Any:
        """Cancel an order."""
        key = require_idempotency_key(idempotency_key)
        return await self.accounts_api.cancel_order(
            account_id, order_id, key, broker=broker
        )

    async def get_account_risk_status(self, account_id: str) -> Any:
        """Broker-reported risk state; raises :class:`FeatureNotSupportedError` when
        the integration does not provide it (never an empty / "normal" result)."""
        try:
            return await self.accounts_api.get_risk_status(account_id)
        except ApiError as error:
            if error.code == "FEATURE_NOT_SUPPORTED":
                raise FeatureNotSupportedError(
                    error, account_id=str(account_id)
                ) from error
            raise

    # -- pagination ------------------------------------------------------------------

    def paginate(
        self,
        fetch_page: Any,
        *,
        mode: PageMode = "token",
        start: str | int | None = None,
        label: str | None = None,
    ) -> AsyncIterator[Any]:
        """Lazy rows of ANY generated list call (see :func:`paginate`)."""
        return paginate(fetch_page, mode=mode, start=start, label=label)

    def iterate_account_resource(
        self,
        account_id: str,
        resource: str,
        *,
        limit: int | None = None,
        page_token: str | None = None,
    ) -> AsyncIterator[Any]:
        """Every row of ``balances`` / ``positions`` / ``transactions`` / ``orders`` as
        plain dicts (keyset pagination). Prefer the typed ``iterate_orders`` & co."""
        if resource not in ACCOUNT_RESOURCES:
            raise ValueError(f"Unsupported account resource: {resource}")
        return paginate(
            lambda token: self.accounts_api.get_account_resource(
                account_id, resource, limit=limit, page_token=token
            ),
            start=page_token,
            label=resource,
        )

    def _iterate_typed(
        self,
        list_call: Any,
        account_id: str,
        resource: str,
        limit: int | None,
        page_token: str | None,
    ) -> AsyncIterator[Any]:
        return paginate(
            lambda token: list_call(account_id, limit=limit, page_token=token),
            start=page_token,
            label=resource,
        )

    def iterate_orders(
        self, account_id: str, *, limit: int | None = None, page_token: str | None = None
    ) -> AsyncIterator[Any]:
        """Every order of an account, typed rows (keyset pagination)."""
        return self._iterate_typed(
            self.accounts_api.list_orders, account_id, "orders", limit, page_token
        )

    def iterate_positions(
        self, account_id: str, *, limit: int | None = None, page_token: str | None = None
    ) -> AsyncIterator[Any]:
        """Every position of an account, typed rows (keyset pagination)."""
        return self._iterate_typed(
            self.accounts_api.list_positions, account_id, "positions", limit, page_token
        )

    def iterate_balances(
        self, account_id: str, *, limit: int | None = None, page_token: str | None = None
    ) -> AsyncIterator[Any]:
        """Every balance row of an account, typed rows (keyset pagination)."""
        return self._iterate_typed(
            self.accounts_api.list_balances, account_id, "balances", limit, page_token
        )

    def iterate_transactions(
        self, account_id: str, *, limit: int | None = None, page_token: str | None = None
    ) -> AsyncIterator[Any]:
        """Every transaction of an account, typed rows (keyset pagination)."""
        return self._iterate_typed(
            self.accounts_api.list_transactions,
            account_id,
            "transactions",
            limit,
            page_token,
        )

    def iterate_order_fills(
        self, account_id: str, order_id: str, *, limit: int | None = None
    ) -> AsyncIterator[Any]:
        """Every fill of an order (offset pagination, ``limit`` <= 1000)."""
        return paginate(
            lambda offset: self.accounts_api.list_order_fills(
                account_id, order_id, limit=limit, offset=offset or None
            ),
            mode="offset",
            label="fills",
        )

    def iterate_account_fills(
        self,
        account_id: str,
        *,
        start_date: datetime | date | None = None,
        end_date: datetime | date | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[Any]:
        """Every fill of an account in a date range (keyset pagination)."""
        return paginate(
            lambda token: self.accounts_api.list_fills(
                account_id,
                start_date=start_date,
                end_date=end_date,
                limit=limit,
                page_token=token,
            ),
            label="fills",
        )
