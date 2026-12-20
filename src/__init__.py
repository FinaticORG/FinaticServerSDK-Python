"""Main SDK entry point."""

from .openapi import path_bootstrap  # noqa: F401

try:
    from .FinaticServer import FinaticServer
except ModuleNotFoundError:
    pass

try:
    from .helpers.envelope import success_data, success_meta  # noqa: F401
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
except ModuleNotFoundError:
    pass

try:
    from .version import SDK_HEADER_VALUE, SDK_VERSION  # noqa: F401
    from .webhooks import (  # noqa: F401
        KNOWN_WEBHOOK_EVENT_TYPES,
        WebhookEvent,
        WebhookVerificationError,
        decode_grouped_sync_webhook,
        verify_webhook,
    )
except ModuleNotFoundError:
    pass

try:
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
        FDXOrdersSyncSummaryChangeCounts,
        FDXOrdersSyncSummaryChangeCountsDict,
        FDXSyncSummaryChangeCounts,
        FDXSyncSummaryChangeCountsDict,
        FDXSyncSummaryData,
        FDXSyncSummaryDataDict,
        FDXSyncSummaryResult,
        FDXSyncSummaryResultDict,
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
except ModuleNotFoundError:
    pass

try:
    from finatic_server import *  # type: ignore[F401,F403]
except ModuleNotFoundError:
    pass

# Hand-written names win over same-named generated models.
try:
    from .FinaticServer import FinaticServer  # noqa: F811
    from .helpers.session import SessionStartResult, SessionStatus  # noqa: F811
except ModuleNotFoundError:
    pass
