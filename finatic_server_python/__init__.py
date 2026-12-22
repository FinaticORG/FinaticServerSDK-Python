"""Finatic Server Python SDK.

Install: ``pip install finatic-server-python``

Import::

    from finatic_server_python import FinaticServer

    finatic = FinaticServer(
        api_key="fntc_sandbox_your_key",
        sdk_config={"environment": "sandbox"},
    )
    token = await finatic.get_token()  # 90 seconds; send to the browser only

Package layout (one real package):

- ``finatic_server_python`` -- hand-written SDK: ``FinaticServer`` and ``helpers/`` (transport, retry, errors,
  pagination, portal, session, orders), ``realtime``, ``webhooks``.
- ``finatic_server_python.openapi`` -- generated OpenAPI transport client (never edited by hand); exposed as
  ``FinaticServer.orders``, ``.accounts`` & co. The older import name ``finatic_server`` is an alias of it.

Portal auth UX runs in the hosted Connect flow (FinaticWeb ``/connect``). This SDK mints one-time tokens and
portal URLs and exposes post-grant account, order, grant, and webhook APIs.
"""

from __future__ import annotations

from .FinaticServer import FinaticServer

from .helpers.envelope import PagedList, page_meta, result_warnings  # noqa: F401
from .helpers.errors import (  # noqa: F401
    ApiError,
    FeatureNotSupportedError,
    FinaticError,
    ValidationError,
)
from .helpers.orders import (  # noqa: F401
    ORDER_ASSET_TYPE_ALIASES,
    ORDER_ASSET_TYPES,
    EventContractOrderValidationError,
    prepare_event_contract_order,
    new_idempotency_key,
    normalize_order_asset_type,
    to_order_asset_type_wire,
)
from .helpers.pagination import paginate  # noqa: F401
from .helpers.session import SessionStartResult, SessionStatus  # noqa: F401
from .realtime import RealtimeClient, RealtimeError  # noqa: F401

from .version import SDK_HEADER_VALUE, SDK_VERSION  # noqa: F401
from .webhooks import (  # noqa: F401
    KNOWN_WEBHOOK_EVENT_TYPES,
    WebhookEvent,
    WebhookVerificationError,
    verify_webhook,
)

from .finatic_fdx_types import (
    AccountOrderCommandRequest,
    AccountOrderPayload,
    AccountOrderSchemaResponse,
    AccountOrderSchemaResponseDict,
    EventContractCapabilityResponse,
    EventContractCapabilityResponseDict,
    FDXAssetType,
    FDXBrokerOrder,
    FDXBrokerOrderCommandResult,
    FDXBrokerOrderCommandResultDict,
    FDXBrokerOrderDict,
    FDXBrokerOrderEvent,
    FDXBrokerOrderEventDict,
    FDXBrokerOrderFill,
    FDXBrokerOrderFillDict,
    FDXBrokerOrderGroup,
    FDXBrokerPosition,
    FDXBrokerPositionDict,
    FDXBrokerPositionLot,
    FDXBrokerPositionLotFill,
    FDXBrokerTransaction,
    FDXFutureInstrumentDetails,
    FDXInstrumentDescriptor,
    FDXWebhookPayload,
    FDXWebhookPayloadDict,
    FDXWebhookPayloadResource,
    FDXWebhookPayloadResourceDict,
    FDXWebhookSubscriptionCreate,
    FDXWebhookSubscriptionCreateDict,
    FDXWebhookSubscriptionUpdate,
    FDXWebhookSubscriptionUpdateDict,
    FinaticAPIErrorResponse,
    FinaticV1Error,
    FinaticV1ErrorCategory,
    FinaticV1ErrorDict,
)

from finatic_server_python.openapi import *  # type: ignore[F401,F403]

# Hand-written names win over same-named generated models.
from .FinaticServer import FinaticServer  # noqa: F811
from .helpers.session import SessionStartResult, SessionStatus  # noqa: F811
