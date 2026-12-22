# Migrating from 2.x to 3.0

3.0 makes the generated calls read the way every Finatic SDK reads. The rename map is one file
(`method-map.json` in FinaticORG/.github `sdk-conformance`), the Node server and JS client SDKs use
the same groups and methods (camelCase there), and a conformance test in each SDK fails if a group or
method is missing or named differently. Nothing here is hand-written wrapper code: names come from the
OpenAPI spec the SDK is generated from.

## What changed in shape

| 2.x | 3.0 |
|-----|-----|
| `finatic.accounts_api.list_orders(account_id)` | `finatic.orders.list(account_id)`: one attribute per resource group (`accounts`, `account_grants`, `balances`, `orders`, `fills`, `positions`, `transactions`, `holdings`, `analytics`, `portfolio`, `integrations`, `session`, `sessions`, `users`, `webhooks`) |
| returns a typed envelope; `success_data(result)` or `result.success.data` | returns **the data itself**: `orders = await finatic.orders.list(account_id)` |
| `result.success.meta` | `page_meta(result)` (`has_more`, `next_page_token`, `next_offset`, `limit`); a list result is a `PagedList` (a `list` with `.meta`) |
| `success_data`, `success_meta` | removed. `page_meta` and `PagedList` are exported from `finatic_server_python` |
| `result.warning` | `result_warnings(result)` returns the API's non-fatal warnings (`[]` when none). A response with neither `success` nor `error` raises `ApiError`; a 2xx error envelope raises with status 200 |
| `webhooks_api.create_webhook_subscription(fDX_webhook_subscription_create)` | `webhooks.create(body)`: request bodies are always called `body` |
| `finatic.realtime_api.create_realtime_ticket()` | not public; `finatic.realtime()` is the realtime helper |
| `finatic.user_lifecycle_api` | `finatic.users` |
| `FinaticServer.get_account_risk_status`, `create/modify/cancel_account_order`, `iterate_*`, `paginate`, `start_session`, `get_portal_url`, `get_session_user`, `get_token`, `realtime` | unchanged (hand-written helpers keep their names) |

Errors are unchanged: a non-2xx answer or an `error` envelope raises `ApiError`.
`paginate(fetch_page)` now takes the list call's result (its rows) instead of an envelope:
`paginate(lambda token: finatic.orders.list(account_id, page_token=token))`.

## Method table

Every server operation with its 3.0 call. Required arguments come first, positionally (path ids in
path order, other required parameters, the required request body); everything else (query
parameters, paging, `idempotency_key`, `x_finatic_environment`, an optional body) is a keyword
argument, shown as `...`. `idempotency_key=` is a **required keyword-only argument** on every operation where the API requires an
Idempotency-Key (orders place/modify/cancel, position exercise, grant batch revoke, user offboarding):
leaving it out fails at call time (pydantic `ValidationError`, a `ValueError`, naming the argument)
instead of a 400 from the API. Every other option is an optional keyword.

| 2.x | 3.0 |
|---|---|
| `account_grants_api.batch_revoke_account_grants` | `account_grants.batch_revoke(body, idempotency_key=..., ...)` |
| `account_grants_api.get_account_grant` | `account_grants.get(grant_id, ...)` |
| `account_grants_api.list_account_grants` | `account_grants.list(...)` |
| `account_grants_api.revoke_account_grant` | `account_grants.revoke(grant_id, ...)` |
| `account_grants_api.update_account_grant` | `account_grants.update(grant_id, body, ...)` |
| `accounts_api.get_account` | `accounts.get(account_id, ...)` |
| `accounts_api.list_accounts` | `accounts.list(...)` |
| `accounts_api.get_risk_status` | `accounts.risk_status(account_id, ...)` |
| `accounts_api.get_account_allocation` | `analytics.allocation(account_id, ...)` |
| `accounts_api.get_account_behavior_analytics` | `analytics.behavior(account_id, ...)` |
| `accounts_api.get_account_concentration_analytics` | `analytics.concentration(account_id, ...)` |
| `accounts_api.get_account_realized_pnl` | `analytics.realized_pnl(account_id, ...)` |
| `accounts_api.get_account_risk_adjusted_analytics` | `analytics.risk_adjusted(account_id, ...)` |
| `accounts_api.get_account_value_history` | `analytics.value_history(account_id, ...)` |
| `accounts_api.list_balances` | `balances.list(account_id, ...)` |
| `accounts_api.list_fills` | `fills.list(account_id, ...)` |
| `accounts_api.list_account_holdings_changes` | `holdings.changes(account_id, var_from, ...)` |
| `accounts_api.list_account_holdings` | `holdings.list(account_id, ...)` |
| `integrations_api.list_integrations` | `integrations.list(...)` |
| `integrations_api.get_public_order_schema` | `integrations.order_schema(broker, ...)` |
| `accounts_api.cancel_order` | `orders.cancel(account_id, order_id, idempotency_key=..., ...)` |
| `accounts_api.list_order_events` | `orders.events(account_id, order_id, ...)` |
| `accounts_api.list_order_fills` | `orders.fills(account_id, order_id, ...)` |
| `accounts_api.get_order` | `orders.get(account_id, order_id, ...)` |
| `accounts_api.list_orders` | `orders.list(account_id, ...)` |
| `accounts_api.modify_order` | `orders.modify(account_id, order_id, body, idempotency_key=..., ...)` |
| `accounts_api.place_order` | `orders.place(account_id, body, idempotency_key=..., ...)` |
| `accounts_api.get_order_schemas` | `orders.schemas(account_id, action, ...)` |
| `accounts_api.get_allocation` | `portfolio.allocation(...)` |
| `accounts_api.get_behavior_analytics` | `portfolio.behavior(...)` |
| `accounts_api.get_concentration_analytics` | `portfolio.concentration(...)` |
| `accounts_api.get_realized_pnl` | `portfolio.realized_pnl(...)` |
| `accounts_api.get_risk_adjusted_analytics` | `portfolio.risk_adjusted(...)` |
| `accounts_api.get_value_history` | `portfolio.value_history(...)` |
| `accounts_api.do_not_exercise_position` | `positions.do_not_exercise(account_id, position_id, idempotency_key=..., ...)` |
| `accounts_api.exercise_position` | `positions.exercise(account_id, position_id, idempotency_key=..., ...)` |
| `accounts_api.list_positions` | `positions.list(account_id, ...)` |
| `realtime_api.create_realtime_ticket` | `realtime.create_ticket(...)` |
| `session_api.init_session` | `session.init(...)` |
| `session_api.get_portal_url` | `session.portal_url(session_id, ...)` |
| `session_api.start_session` | `session.start(one_time_token, ...)` |
| `session_api.get_session_user` | `session.user(session_id, ...)` |
| `sessions_api.create_connect_link` | `sessions.connect_link(...)` |
| `sessions_api.create_session` | `sessions.create(...)` |
| `sessions_api.get_session` | `sessions.get(session_id, ...)` |
| `sessions_api.create_portal_link` | `sessions.portal_link(session_id, ...)` |
| `sessions_api.get_session_sync_status` | `sessions.sync_status(session_id, ...)` |
| `sessions_api.get_session_user_for_company` | `sessions.user(session_id, ...)` |
| `accounts_api.list_transactions` | `transactions.list(account_id, ...)` |
| `user_lifecycle_api.offboard_user_broker_connections` | `users.offboard_broker_connections(user_id, body, idempotency_key=..., ...)` |
| `user_lifecycle_api.offboard_user` | `users.offboard(user_id, idempotency_key=..., ...)` |
| `webhooks_api.get_webhook_catalog` | `webhooks.catalog(...)` |
| `webhooks_api.create_webhook_subscription` | `webhooks.create(body, ...)` |
| `webhooks_api.get_webhook_redelivery` | `webhooks.get_redelivery(subscription_id, redelivery_id, ...)` |
| `webhooks_api.list_webhook_redeliveries` | `webhooks.list_redeliveries(subscription_id, ...)` |
| `webhooks_api.list_webhook_subscriptions` | `webhooks.list(...)` |
| `webhooks_api.get_webhook_payload_schema` | `webhooks.payload_schema(...)` |
| `webhooks_api.create_webhook_redelivery` | `webhooks.redeliver(subscription_id, body, ...)` |
| `webhooks_api.resume_webhook_subscription` | `webhooks.resume(subscription_id, ...)` |
| `webhooks_api.revoke_webhook_subscription` | `webhooks.revoke(subscription_id, ...)` |
| `webhooks_api.rotate_webhook_secret` | `webhooks.rotate_secret(subscription_id, ...)` |
| `webhooks_api.update_webhook_subscription` | `webhooks.update(subscription_id, body, ...)` |

## Examples

```python
# 2.x
from finatic_server_python import success_data

orders = success_data(await finatic.accounts_api.list_orders(account_id))
meta = (await finatic.accounts_api.list_orders(account_id)).success.meta

# 3.0
from finatic_server_python import page_meta

orders = await finatic.orders.list(account_id)
meta = page_meta(orders)  # {"has_more": ..., "next_page_token": ...}
```

---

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
| `create_account_order(account_id, order, idempotency_key=...)` | `finatic.create_account_order(account_id, order, idempotency_key=, broker=None)` |
| `modify_account_order(account_id, order_id, order, idempotency_key=...)` | `finatic.modify_account_order(...)` |
| `cancel_account_order(account_id, order_id, idempotency_key=...)` | `finatic.cancel_account_order(...)` |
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
| `batch_revoke_account_grants(ids, declared_count=, confirmation=, idempotency_key=...)` | `account_grants.batch_revoke(FDXAccountGrantBatchRevoke(...), idempotency_key=key)` |
| `offboard_broker_connection(user_id, account_id, idempotency_key=...)` | `users.offboard_broker_connections(user_id, BrokerConnectionOffboardingRequest(account_id=...), idempotency_key=key)` |
| `offboard_user(user_id, idempotency_key=...)` | `users.offboard(user_id, idempotency_key=key)` |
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
