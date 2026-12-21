# Migrating from 1.x to 2.0

2.0 moves this SDK onto the design the other server SDKs (Go, Java, .NET, PHP,
Ruby) already use: **the generated client** (from `spec/curated/server.json`)
plus a **thin hand-written helper layer**. The hand-written `V1Client`
(`src/v1.py`, reachable as `finatic.v1`) is gone, so the SDK can no longer drift
from the API: every operation, including the analytics and holdings routes, is
generated and typed.

## What changed in shape

| 1.x | 2.0 |
|-----|-----|
| `finatic.v1.<method>(...)` | `finatic.<helper>(...)` for session/portal/order/pagination/realtime helpers, `finatic.<tag>_api.<operation>(...)` for every other operation |
| returns a dict `{"traceId", "data", "warnings", "errors"}`; you check `errors` | returns the generated typed envelope (pydantic): `result.success.data`, `result.success.meta`, `result.trace_id`, `result.warning` |
| a non-2xx answer came back in `errors` | a non-2xx answer **raises** `ApiError` (also a `ValueError`) with `status`, `code`, `category`, `field`, `trace_id`, `details`, `retry_after` |
| `FeatureNotSupportedError` was a plain `Exception` | it is an `ApiError` subclass (`code == "FEATURE_NOT_SUPPORTED"`) |
| `finatic.v1.environment` (attribute) | `finatic.environment()` |
| `src.FinaticServerCore`, `src.wrappers`, `src.v1`, `src.types` | removed; import from `finatic_server_python` |
| `src.utils.error_handling`, `src.utils.retry`, `src.utils.pagination`, `src.utils.url_utils` | `src.helpers.errors`, `.retry`, `.pagination`, `.portal` |

Read results with `success_data(envelope)` (raises `ApiError` if the envelope
carries an error) or `envelope.success.data` directly.

Generated operations take typed arguments: ids are UUIDs (strings that parse as
UUIDs are accepted), dates are `date`/`datetime`.

## Removed operations

The four `mt-ingest-host` methods are gone because the API removed the routes
(spec pin moved to FinaticAPI `30800c530170`, which no longer has them):
`set_mt_ingest_host`, `remove_mt_ingest_host`, `get_mt_ingest_host_status`,
`verify_mt_ingest_host`.

## Method table

Helpers keep their name; they just moved up one level.

| 1.x (`finatic.v1.…`) | 2.0 |
|---|---|
| `get_token()` | `finatic.get_token()` |
| `start_session(one_time_token=, user_id=)` | `finatic.start_session(...)` (same result dict) |
| `get_portal_url(...)` (all options, incl. `asset_types`) | `finatic.get_portal_url(...)` |
| `get_session_user()` | `finatic.get_session_user()` |
| `get_session_id()` / `get_company_id()` / `get_user_id()` / `is_authed()` | same names on `finatic`; `finatic.session_id` property (get/set) |
| `set_session_context(session_id, ...)` | `finatic.session_id = "..."` (company/csrf/authorization headers are not part of the API) |
| `set_environment(env)` | `finatic.set_environment(env)` |
| `init_session()` | `finatic.session_api.init_session()` |
| `get_session_sync_status(session_id=None)` | `finatic.sessions_api.get_session_sync_status(session_id)` |
| `realtime(**options)` | `finatic.realtime(**options)` |
| `create_realtime_ticket()` | `finatic.realtime_api.create_realtime_ticket()` |
| `create_account_order(account_id, order, idempotency_key=)` | `finatic.create_account_order(account_id, order, idempotency_key=, broker=None)` |
| `modify_account_order(account_id, order_id, order, idempotency_key=)` | `finatic.modify_account_order(...)` |
| `cancel_account_order(account_id, order_id, idempotency_key=)` | `finatic.cancel_account_order(...)` |
| `get_account_risk_status(account_id)` | `finatic.get_account_risk_status(account_id)` (still raises `FeatureNotSupportedError`) |
| `iterate_orders/positions/balances/transactions(account_id, limit=)` | same names on `finatic` (typed rows) |
| `iterate_account_resource(account_id, resource, ...)` | same (plain dict rows) |
| `iterate_order_fills(account_id, order_id, limit=)` | same |
| *(new)* | `finatic.iterate_account_fills(account_id, start_date=, end_date=, limit=)`, `finatic.paginate(fetch_page)` |
| `list_accounts(limit=, offset=, include_sync_status=)` | `accounts_api.list_accounts()` — the API defines no query parameters; they were never part of the contract |
| `get_account(id)` | `accounts_api.get_account(id)` |
| `list_balances / list_positions / list_transactions / list_orders(id, limit=, offset=, page_token=)` | `accounts_api.list_balances / list_positions / list_transactions / list_orders(id, ...)` |
| `list_account_resource(id, resource, ...)` | `accounts_api.get_account_resource(id, resource, ...)` |
| `get_account_order(id, order_id)` | `accounts_api.get_order(id, order_id)` |
| `get_account_order_fills(id, order_id, limit=, offset=)` | `accounts_api.list_order_fills(...)` |
| `get_account_order_events(id, order_id)` | `accounts_api.list_order_events(id, order_id)` |
| `get_account_order_schema(id, action, broker=)` | `accounts_api.get_order_schemas(id, action, broker=)` |
| `get_accounts_allocation(as_of=)` / `get_account_allocation(id, as_of=)` | `accounts_api.get_allocation(as_of=)` / `get_account_allocation(id, as_of=)` |
| `get_accounts_value_history(...)` / `get_account_value_history(id, ...)` | `accounts_api.get_value_history(...)` / `get_account_value_history(id, ...)` |
| `get_accounts_realized_pnl(...)` / `get_account_realized_pnl(id, ...)` | `accounts_api.get_realized_pnl(...)` / `get_account_realized_pnl(id, ...)` |
| `get_accounts_behavior_analytics(...)` / `get_account_behavior_analytics(id, ...)` | `accounts_api.get_behavior_analytics(...)` / `get_account_behavior_analytics(id, ...)` |
| `get_accounts_concentration_analytics(...)` / `get_account_concentration_analytics(id, ...)` | `accounts_api.get_concentration_analytics(...)` / `get_account_concentration_analytics(id, ...)` |
| `get_accounts_risk_adjusted_analytics(...)` / `get_account_risk_adjusted_analytics(id, ...)` | `accounts_api.get_risk_adjusted_analytics(...)` / `get_account_risk_adjusted_analytics(id, ...)` |
| `list_account_holdings(id, as_of=)` | `accounts_api.list_account_holdings(id, as_of=)` |
| `list_account_holdings_changes(id, from_date=, to_date=)` | `accounts_api.list_account_holdings_changes(id, var_from=, to=)` |
| `list_account_fills(id, start_date=, end_date=, limit=, page_token=)` | `accounts_api.list_fills(id, ...)` |
| `list_account_grants()` / `get_account_grant(id)` / `update_account_grant(id, body)` / `revoke_account_grant(id)` | `account_grants_api.list_account_grants()` / `get_account_grant` / `update_account_grant` / `revoke_account_grant` |
| `batch_revoke_account_grants(ids, declared_count=, confirmation=, idempotency_key=)` | `account_grants_api.batch_revoke_account_grants(idempotency_key, FDXAccountGrantBatchRevoke(...))` |
| `offboard_broker_connection(user_id, account_id, idempotency_key=)` | `user_lifecycle_api.offboard_user_broker_connections(user_id, idempotency_key, BrokerConnectionOffboardingRequest(account_id=...))` |
| `offboard_user(user_id, idempotency_key=)` | `user_lifecycle_api.offboard_user(user_id, idempotency_key)` |
| `list_integrations(environment=)` | `integrations_api.list_integrations(environment=)` |
| `get_public_order_schema(broker, action=, asset_type=)` | `integrations_api.get_public_order_schema(broker, ...)` |
| `get_webhook_catalog()` / `get_webhook_payload_schema()` | `webhooks_api.get_webhook_catalog()` / `get_webhook_payload_schema()` |
| `list_webhook_subscriptions()` | `webhooks_api.list_webhook_subscriptions()` |
| `create_webhook_subscription(dict)` | `webhooks_api.create_webhook_subscription(FDXWebhookSubscriptionCreate.from_dict(dict))` |
| `update_webhook_subscription(id, dict)` | `webhooks_api.update_webhook_subscription(id, FDXWebhookSubscriptionUpdate.from_dict(dict))` |
| `revoke_webhook_subscription(id)` | `webhooks_api.revoke_webhook_subscription(id, ...)` (see generated signature) |
| `set_/remove_/get_…_mt_ingest_host`, `verify_mt_ingest_host` | **removed** (API removed the routes) |

For any generated operation not listed, the Python name is the OpenAPI
`operationId` in snake case; check
`finatic.accounts_api.<TAB>` or `finatic_server_python/openapi/api/`.

## Examples

```python
# 1.x
result = await finatic.v1.list_orders(account_id)
if result["errors"]:
    raise RuntimeError(result["errors"])
orders = result["data"]

# 2.0
from finatic_server_python import success_data

orders = success_data(await finatic.accounts_api.list_orders(account_id))
# or: envelope.success.data; failures raise ApiError
```

```python
# 1.x
error = ApiError.from_envelope(await finatic.v1.get_account(account_id))

# 2.0
try:
    await finatic.accounts_api.get_account(account_id)
except ApiError as error:
    print(error.status, error.code, error.category, error.field, error.trace_id)
```
