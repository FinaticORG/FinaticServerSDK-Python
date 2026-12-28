# Finatic Server SDK (Python)

Python SDK for embedding Finatic in **your backend**. Keep the company API key on the server. Mint a 90-second one-time token for the browser Client SDK, or start a session and redirect to Connect.

## Install

```bash
pip install finatic-server-python
```

Requires Python 3.11 or newer (Python 3.10 support was dropped; it reached end-of-life in October 2026).

> 2.0.0 was superseded within a day by 3.0.0 (clean call shape). Use 3.x; see [MIGRATION.md](MIGRATION.md).

## Quick start

```python
import asyncio
import os

from finatic_server_python import FinaticServer


async def main() -> None:
    finatic = FinaticServer(
        api_key=os.environ["FINATIC_API_KEY"],
        sdk_config={"environment": "sandbox"},
    )

    # Client iframe: 90-second token. Never send the API key to the browser.
    one_time_token = await finatic.get_token()

    # Redirect flow: start a session first (get_portal_url requires it).
    session = await finatic.start_session()
    if not session.get("session_id"):
        raise RuntimeError(session.get("error") or "Session start failed")
    portal_url = await finatic.get_portal_url(mode="dark")

    # After account.grant.created, start a session for that portal user, then read.
    portal_user_id = "user-from-connect-onSuccess"
    authed = await finatic.start_session(user_id=portal_user_id)
    if not authed.get("authenticated"):
        raise RuntimeError(authed.get("error") or "Authenticated session start failed")
    accounts = await finatic.accounts.list() or []
    if not accounts:
        raise RuntimeError("No granted accounts yet")
    account_id = accounts[0].account_id
    positions = await finatic.positions.list(account_id)
    await finatic.close()


asyncio.run(main())
```

Every API operation is the **generated, typed client**, exposed as one group per resource on
`FinaticServer`: `accounts`, `account_grants`, `balances`, `orders`, `fills`, `positions`,
`transactions`, `holdings`, `analytics` (per account), `portfolio` (all accounts), `integrations`,
`session`, `sessions`, `users` and `webhooks`. They share one transport (company API key, session
id, SDK header, environment, retries). The call shape is the same in the Node and JS client SDKs
(camelCase there):

```python
accounts = await finatic.accounts.list()
orders = await finatic.orders.list(account_id)
placed = await finatic.orders.place(account_id, body, idempotency_key=key)
fills = await finatic.orders.fills(account_id, order_id)
positions = await finatic.positions.list(account_id)
pnl = await finatic.analytics.realized_pnl(account_id)
hook = await finatic.webhooks.create(body)
await finatic.users.offboard(user_id, idempotency_key=key)
```

A call returns the data itself; a failed call **raises `ApiError`**. Paging metadata of a list
call stays reachable: `page_meta(orders)` gives `has_more` / `next_page_token` / `next_offset`. Non-fatal API warnings are read with `result_warnings(orders)` (`[]` when none).

The hand-written helpers on `FinaticServer` cover what generation cannot:
`get_token`, `start_session`, `get_portal_url`, `create/modify/cancel_account_order`,
`get_account_risk_status`, `iterate_*` / `paginate`, `realtime`. Coming from 1.x?
See [MIGRATION.md](MIGRATION.md).

Use `sdk_config={"environment": "sandbox"}` for Finatic synthetic data (`fntc_sandbox_` keys). Broker paper/sim accounts stay `live`.

`FinaticServer.init(...)` is a shortcut that calls `start_session`. Use the constructor + `get_token()` when you only need to hand a token to the browser.

## Embed Connect

Connect UI is the hosted flow at `finatic.dev/connect` (FinaticWeb). This SDK does not open an iframe.

1. `get_token()` → pass the token to `@finatic/client` `FinaticConnect.init(token)` in the browser (token TTL is 90 seconds).
2. Or `start_session()` then `get_portal_url(...)` → redirect. Treat the full URL as secret.

Wait for HTTPS webhook `account.grant.created` (or poll `accounts.list()` on an ACTIVE session) before account-scoped reads.

`start_session()` reports transport/session-start completion in `success` and
account readiness separately in `authenticated`. Account reads require
`authenticated=true`, which is returned only for an `active` session carrying
the server-authoritative `user_id`. The result also exposes `status`,
`provided_user_id_rejected`, and `portal_connection_management_pending` for
portal-flow handling.

## Create a client

```python
finatic = FinaticServer(
    os.environ["FINATIC_API_KEY"],
    sdk_config={"base_url": "https://api.finatic.dev", "max_retries": 3, "timeout": 30},
)
await finatic.start_session()  # sessions are needed for most reads and for realtime
```

## Sandbox vs live

The environment is chosen in this order: the `environment` option, then the
`FINATIC_API_ENVIRONMENT` variable, then the key prefix (`fntc_sandbox_` means
sandbox), then `live`. It is sent as `X-Finatic-Environment`; read it back with
`finatic.environment()`.

## Place an order (idempotency key)

Fetch the broker schema, then send an idempotent command:

```python
schema = await finatic.orders.schemas(account_id, "place")
created = await finatic.create_account_order(
    account_id,
    {"symbol": "AAPL", "assetType": "equity", "orderType": "market", "action": "buy", "orderQty": 1, "timeInForce": "day"},
    idempotency_key="partner-order-123",
)
```

Prices and quantities are `Decimal`, never a float (see [Decimals](#decimals-never-a-binary-float)):

```python
from decimal import Decimal

await finatic.create_account_order(
    account_id,
    {"symbol": "AAPL", "assetType": "equity", "orderType": "limit", "action": "buy",
     "orderQty": Decimal("10"), "price": Decimal("187.25"), "timeInForce": "day"},
    idempotency_key="partner-order-124",
)
```

The helper wraps the dict as `{"order": ...}` on the wire. `idempotency_key` is required (it also makes the call safe to retry).

Order asset types: the API's lowercase canonical values are the wire contract (`equity`,
`equity_option`, `crypto`, `future`, `future_option`, `forex`, `bond`, `cfd`, `event_contract`).
`assetType` / `asset_type` on `create_account_order` and `modify_account_order` accepts the
canonical value or the uppercase `FDXAssetType` names (deprecated aliases, e.g. `OPTION` maps to
`equity_option`), and the SDK always sends the canonical lowercase value. Unrecognized values pass
through for the API to reject. Helpers live in `finatic_server_python.helpers.orders` and are re-exported:
`ORDER_ASSET_TYPES`, `ORDER_ASSET_TYPE_ALIASES`, `to_order_asset_type_wire`.

### Decimals, never a binary float

Money, price, quantity, balance, fee and rate values never pass through a `float`, in either direction.
Responses, webhook events and realtime events are decoded with `parse_float=Decimal`, so every digit is
kept (`0.1000000000000000055511`, `12345678901234567.89`); generated model fields that carry a number are
`decimal.Decimal` (a field the API may also send as a string is `Decimal` or the exact digit `str`).
An order body is written from `Decimal` values and sends their exact digits as a JSON number.
Build prices from strings or integers (`Decimal("0.3")`), never from float arithmetic (`0.1 + 0.2` is
`0.30000000000000004` as a float). Equality is by value: `Decimal("1.50") == Decimal("1.5")`.

### Exact instrument identity

Order, fill, event, position, lot, and lot-fill responses expose the generated
`FDXInstrumentDescriptor` contract. `future.identityQuality` distinguishes an
exact contract such as `MGCZ6` from a root-only identity such as `MGC`; optional
month, expiry, MIC, and provenance fields remain absent when the API did not
prove them.

```python
from finatic_server_python import AccountOrderPayload, FDXInstrumentDescriptor

order = AccountOrderPayload.from_dict(
    {
        "finaticInstrumentId": "finatic:future:MGCZ6",
        "instrumentId": 611092087,  # provider-native identity remains supported
        "symbol": "MGCZ6",
    }
)
result = await finatic.create_account_order(
    account_id, order, idempotency_key="unique-command-key"
)
```

The server authorizes and resolves identities in account/provider scope. The
SDK preserves both identifiers and never infers an exact contract from a root.
Responses are the generated typed models, so descriptor fields are
discoverable and validated.

## Webhooks

Subscribe with the public event names (19-event catalog, generated from the Finatic
Core catalog). The former summary events `account.orders.updated` and
`account.transactions.updated` are removed: use the per-item events (`order.*`,
`account.transaction.created`) and the counts on `account.sync.succeeded`.
`account.risk.updated` is a public event.

```python
from finatic_server_python import (
    FDXWebhookSubscriptionCreate,
    FDXWebhookSubscriptionCreateDict,
    verify_webhook,
)

subscription: FDXWebhookSubscriptionCreateDict = {
    "url": "https://partner.example/webhooks",
    "environment": "sandbox",
    "eventTypes": ["order.created", "order.filled", "account.sync.succeeded"],
}
created = await finatic.webhooks.create(
    FDXWebhookSubscriptionCreate.from_dict(subscription)
)

# In your webhook handler (see "Verify a webhook" below):
event = verify_webhook(raw_body, request.headers, os.environ["FINATIC_WEBHOOK_SECRET"])
print(event.event_type)
```

## Verify a webhook

Every delivery is signed with your endpoint's signing secret as given (do not
hex-decode it):

- **v2 (current):** `Finatic-Signature-Timestamp` is the Unix-seconds *send time*
  of this attempt and `Finatic-Signature-V2` is `v2=<hex>`, HMAC-SHA256 of
  `<timestamp>.<raw body>`. Every retry is signed again with a fresh send time.
  (Also sent as `X-Finatic-*`.)
- **v1 (compatibility):** `Finatic-Signature: sha256=<hex>`, HMAC-SHA256 of the raw body.

`verify_webhook` uses v2 when both v2 headers are present (and then never falls
back to v1), otherwise v1. It compares in constant time and returns a validated
`WebhookEvent` (an `FDXWebhookPayload`):

```python
from finatic_server_python import WebhookVerificationError, verify_webhook

try:
    event = verify_webhook(raw_body, request.headers, os.environ["FINATIC_WEBHOOK_SECRET"])
except WebhookVerificationError as error:
    return 400, error.reason  # e.g. signature_mismatch, timestamp_outside_tolerance
if already_processed(event.event_id):
    return 200, "duplicate"
print(event.event_type, event.event_id)
```

- Pass the raw body (`bytes` or `str`), never a parsed dict: re-serializing
  cannot reproduce the signed bytes.
- **Secret rotation.** Pass every active secret, e.g.
  `verify_webhook(raw_body, headers, [new_secret, old_secret])`. A delivery
  verifies if any secret matches any signature on it (during a rotation
  overlap Finatic sends one signature per active secret).
- **Replay window.** `tolerance_seconds` (default 300) is measured on the
  *signed send time*, never on the event's `createdAt`, so a retry or backlog
  delivery of an old event verifies. Pass `tolerance_seconds=None` (or `0`) to
  skip it. v1-only deliveries have no signed send time, so no window applies.
- **Deduplicate on `eventId`.** Delivery is at-least-once.
- An `eventType` newer than this SDK is accepted: `event.is_known_event_type`
  is then `False` and the other fields are still validated. A signed body that
  does not match the model fails with `invalid_payload`.
- Failure reasons: `missing_signature`, `invalid_signature_format`,
  `signature_mismatch`, `invalid_payload`, `timestamp_outside_tolerance`.

## Errors and retries

Every request is retried on 429/502/503/504 and connection errors: GETs always,
writes only when they carry an `Idempotency-Key` (order commands require one,
so they are safe to retry). Backoff is exponential with full jitter (0.5 s base,
8 s cap) and `Retry-After` (seconds or HTTP date) is honored up to 60 seconds.
Set `max_retries` in `sdk_config` or `FINATIC_MAX_RETRIES` (default 3; `0`
disables).

A failed call raises `ApiError` (also a `ValueError`) carrying `status`, `code`,
`category` (`AUTHENTICATION`, `AUTHORIZATION`, `VALIDATION`, `RATE_LIMITED`,
`REAUTH_REQUIRED`, `PROVIDER_ERROR`, `CONFLICT`, `NOT_FOUND`, `INTERNAL`),
`message`, `field`, `trace_id`, `details` and `retry_after`:

```python
from finatic_server_python import ApiError, FeatureNotSupportedError

try:
    await finatic.accounts.get(account_id)
except ApiError as error:
    print(error.status, error.code, error.field, error.trace_id)

try:
    await finatic.get_account_risk_status(account_id)
except FeatureNotSupportedError as error:  # an ApiError: the broker has no risk status
    print(error.notes)
```

## Paginate

`paginate(fetch_page)` (also `finatic.paginate`) turns any generated list call
into a lazy async iterator. The callback receives the cursor (the page token, or
the offset with `mode="offset"`) and returns one page; an error raises `ApiError`,
and so does `has_more` with no usable cursor (missing, empty or repeated token, or an
offset that does not advance): `ApiError.code == "PAGINATION_STALLED"`, raised after the
rows already read.

```python
from finatic_server_python import paginate

async for order in paginate(lambda token: finatic.orders.list(account_id, page_token=token)):
    ...
async for fill in paginate(
    lambda offset: finatic.orders.fills(account_id, order_id, offset=offset or None),
    mode="offset",
):
    ...
```

`iterate_orders`, `iterate_positions`, `iterate_balances`,
`iterate_transactions`, `iterate_account_resource`, `iterate_order_fills` and
`iterate_account_fills` are shortcuts built on it.

## Realtime (beta)

Live events over a WebSocket, for live screens (keep webhooks for your backend
and REST for first load and recovery). Needs a started session and the optional
`websockets` package: `pip install "finatic-server-python[realtime]"`.

```python
realtime = finatic.realtime()
realtime.on_error(lambda err: print(err.code, err.message))
realtime.on_resume_gap(lambda gap: print("reload state through REST", gap))
subscription = realtime.subscribe(
    lambda message: print(message["sequence"], message["event"]),
    events=["account.orders.updated"],
    accounts=[account_id],
)
# later
subscription.unsubscribe()  # the socket closes with the last subscription
await realtime.close()
```

It fetches a fresh ticket on every connect, reconnects with backoff, resumes
from the last sequence, and drops duplicate events. Pass `socket_factory` to
use a different WebSocket library.

## SDK identification

Each request sends `X-Finatic-SDK: finatic-server-python/<version>` so Finatic
can tell which SDK versions are in use. It carries no user data.

## Package layout

| Name | Role |
|------|------|
| `finatic-server-python` | PyPI package |
| `finatic_server_python` | Public import |
| `finatic_server_python/FinaticServer.py` | The one hand-written client: session, portal, orders, pagination, realtime helpers |
| `finatic_server_python/helpers/` | Isolated helper modules: `transport` (headers, retries, typed errors), `retry`, `errors`, `envelope`, `pagination`, `portal`, `session`, `orders` |
| `finatic_server_python/realtime.py`, `finatic_server_python/webhooks.py` | Realtime WebSocket client; webhook signature verification |
| `finatic_server_python/openapi/` | Generated OpenAPI client (never edited by hand); the older import name `finatic_server` is an alias of it |

## Hand-written vs generated files

| Kind | Files |
|------|-------|
| Hand-written (edit these) | `finatic_server_python/FinaticServer.py`, `helpers/`, `realtime.py`, `webhooks.py`, `config.py`, `utils/`, `internal/`, `finatic_fdx_types.py`, `version.py`, `__init__.py`, and the alias `finatic_server/__init__.py` |
| Generated from the FinaticAPI OpenAPI contract (do not edit; regenerate with `scripts/generate.sh`) | `finatic_server_python/openapi/**` (never edit), `finatic_server_python/finatic_fdx_typed_dicts.py` (from `scripts/generate_fdx_typeddicts.py`) |
| Pinned spec | `spec/` (artifact, provenance, curated server spec) |

`.gitattributes` marks the generated paths `linguist-generated`, so GitHub collapses them in diffs and leaves them out of language statistics. Keep it in step with this table when generated paths change.

## Examples

[`examples/quickstart.py`](examples/quickstart.py) and
[`examples/webhook_handler.py`](examples/webhook_handler.py) are import-checked
in the test suite so they cannot drift from the real surface.

## Common commands

| Task | Command |
|------|---------|
| Test | `pytest` |
| Type check | `mypy` |
| Regenerate the client | `scripts/generate.sh` |

## Supported brokers

Which integrations can read data, place orders, and for which asset classes. Generated from the live Finatic catalog
by [`broker_matrix.py`](https://github.com/FinaticORG/finatic-skills/blob/main/scripts/broker_matrix.py); a scheduled
workflow opens a pull request when it changes.

<!-- broker-matrix:start -->
<!-- Generated by scripts/broker_matrix.py from the live Finatic catalog. Do not edit by hand. -->

123 integrations, generated from the public catalog at [`https://api.finatic.dev/api/v1/integrations`](https://api.finatic.dev/api/v1/integrations). Each name links to its page on [finatic.dev/integrations](https://finatic.dev/integrations).

**Read**: account data (accounts, balances, positions, orders, transactions; exact resources vary by integration). **Trade**: placing orders through Finatic. In the asset columns, *Trade* means orders can be placed for that asset class and *Read* means holdings and orders sync but cannot be placed through Finatic. **Status**: Stable, Beta, or Alpha release stage.

| Broker | Type | Read | Trade | Stocks | Options | Futures | Forex/CFD | Crypto | Auth | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| [Alpaca](https://finatic.dev/integrations/alpaca) | Broker | Yes | Yes | Trade | Trade | — | — | Trade | OAuth | Stable |
| [eToro](https://finatic.dev/integrations/etoro) | Broker | Yes | Yes | Trade | — | — | Trade | Trade | OAuth | Stable |
| [Interactive Brokers](https://finatic.dev/integrations/interactive_brokers) | Broker | Yes | — | Read | Read | — | Read | — | API key | Stable |
| [MetaTrader 4](https://finatic.dev/integrations/mt4) | Broker | Yes | Yes | — | — | — | Trade | — | Terminal EA | Stable |
| [MetaTrader 5](https://finatic.dev/integrations/mt5) | Broker | Yes | Yes | Trade | — | Trade | Trade | Trade | Terminal EA | Stable |
| [NinjaTrader](https://finatic.dev/integrations/ninja_trader) | Broker | Yes | Yes | — | Read | Trade | Trade | — | OAuth | Stable |
| [Public](https://finatic.dev/integrations/public) | Broker | Yes | Yes | Trade | Trade | — | — | Trade | OAuth | Stable |
| [Rithmic](https://finatic.dev/integrations/rithmic) | Broker | Yes | Yes | — | — | Trade | — | — | Login | Stable |
| [Robinhood](https://finatic.dev/integrations/robinhood) | Broker | Yes | Yes | Trade | Trade | — | — | Trade | Login | Stable |
| [tastytrade](https://finatic.dev/integrations/tasty_trade) | Broker | Yes | Yes | Trade | Trade | Trade | — | Read | OAuth | Stable |
| [TradeLocker](https://finatic.dev/integrations/tradelocker) | Broker | Yes | Yes | — | — | — | Trade | — | Login | Stable |
| [TradeStation](https://finatic.dev/integrations/tradestation) | Broker | Yes | Yes | Trade | Trade | Trade | — | — | OAuth | Stable |
| [Trading 212](https://finatic.dev/integrations/trading212) | Broker | Yes | Yes | Trade | — | — | — | — | API key | Stable |
| [Webull](https://finatic.dev/integrations/webull) | Broker | Yes | Yes | Trade | Trade | — | — | — | OAuth | Stable |
| [Aark Digital](https://finatic.dev/integrations/aark_digital) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Beta |
| [Aries](https://finatic.dev/integrations/aries) | Broker | Yes | Yes | Trade | Trade | — | — | — | OAuth | Beta |
| [Capital.com](https://finatic.dev/integrations/capital_com) | Broker | Yes | Yes | — | — | — | Trade | — | API key | Beta |
| [cTrader](https://finatic.dev/integrations/ctrader) | Broker | Yes | Partial | — | — | — | Trade | — | OAuth | Beta |
| [Gains Network gTrade](https://finatic.dev/integrations/gains_network_gtrade) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Beta |
| [GMX](https://finatic.dev/integrations/gmx_synthetics) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Beta |
| [Hyperliquid](https://finatic.dev/integrations/hyperliquid) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Beta |
| [OANDA](https://finatic.dev/integrations/oanda) | Broker | Yes | Yes | — | — | — | Trade | — | API key | Beta |
| [Storm Trade](https://finatic.dev/integrations/storm_trade) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Beta |
| [Veranta (formerly Avantis)](https://finatic.dev/integrations/avantis) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Beta |
| [Alp](https://finatic.dev/integrations/alp) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [ApeX Omni](https://finatic.dev/integrations/apex_omni) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Arkham](https://finatic.dev/integrations/arkham) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Ascendex](https://finatic.dev/integrations/ascendex) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Aster (Perpetuals DEX)](https://finatic.dev/integrations/aster) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [B2TRADER](https://finatic.dev/integrations/b2trader) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Backpack](https://finatic.dev/integrations/backpack) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bequant](https://finatic.dev/integrations/bequant) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bigone](https://finatic.dev/integrations/bigone) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Binance COIN-M Futures](https://finatic.dev/integrations/binancecoinm) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Binance Spot](https://finatic.dev/integrations/binance) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Binance USD-M Futures](https://finatic.dev/integrations/binanceusdm) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Binance.US](https://finatic.dev/integrations/binanceus) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Bingx](https://finatic.dev/integrations/bingx) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bit2Me](https://finatic.dev/integrations/bit2me) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Bitbns](https://finatic.dev/integrations/bitbns) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bitfinex](https://finatic.dev/integrations/bitfinex) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bitflyer](https://finatic.dev/integrations/bitflyer) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bitget](https://finatic.dev/integrations/bitget) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [BitMEX](https://finatic.dev/integrations/bitmex) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bitopro](https://finatic.dev/integrations/bitopro) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bitrue](https://finatic.dev/integrations/bitrue) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bitso](https://finatic.dev/integrations/bitso) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bitstamp](https://finatic.dev/integrations/bitstamp) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bitteam](https://finatic.dev/integrations/bitteam) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bittrade](https://finatic.dev/integrations/bittrade) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Bitvavo](https://finatic.dev/integrations/bitvavo) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Blockchaincom](https://finatic.dev/integrations/blockchaincom) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Blofin](https://finatic.dev/integrations/blofin) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Brex](https://finatic.dev/integrations/brex) | Bank | Yes | — | — | — | — | — | — | API key | Alpha |
| [BTC Markets](https://finatic.dev/integrations/btcmarkets) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Bydfi](https://finatic.dev/integrations/bydfi) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [CEX.IO](https://finatic.dev/integrations/cex) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Charles Schwab](https://finatic.dev/integrations/schwab) | Broker | Yes | Yes | Trade | Trade | — | — | — | OAuth | Alpha |
| [Coinbase](https://finatic.dev/integrations/coinbase_ccxt) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Coinbase Exchange (Pro API)](https://finatic.dev/integrations/coinbaseexchange) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Coinbase International](https://finatic.dev/integrations/coinbaseinternational) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Coincatch](https://finatic.dev/integrations/coincatch) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Coincheck](https://finatic.dev/integrations/coincheck) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Coinmate](https://finatic.dev/integrations/coinmate) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Coinsph](https://finatic.dev/integrations/coinsph) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Crypto.com Exchange](https://finatic.dev/integrations/cryptocom) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Currencycloud](https://finatic.dev/integrations/currencycloud) | Bank | Yes | — | — | — | — | — | — | API key | Alpha |
| [Deepcoin](https://finatic.dev/integrations/deepcoin) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Defx (Perps DEX)](https://finatic.dev/integrations/defx) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [DEGIRO](https://finatic.dev/integrations/degiro) | Broker | Yes | Yes | Trade | — | — | — | — | Login | Alpha |
| [Delta Exchange](https://finatic.dev/integrations/delta) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Deribit](https://finatic.dev/integrations/deribit) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Derive (Options & Perps)](https://finatic.dev/integrations/derive) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [DigiFinex](https://finatic.dev/integrations/digifinex) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Dukascopy](https://finatic.dev/integrations/dukascopy_jforex) | Broker | Yes | Yes | — | — | — | Trade | — | Login | Alpha |
| [dYdX](https://finatic.dev/integrations/dydx) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Exmo](https://finatic.dev/integrations/exmo) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Fmfwio](https://finatic.dev/integrations/fmfwio) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Foxbit](https://finatic.dev/integrations/foxbit) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [FXCM](https://finatic.dev/integrations/fxcm) | Broker | Yes | Yes | — | — | — | Trade | — | Login | Alpha |
| [Gate](https://finatic.dev/integrations/gate) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Gemini](https://finatic.dev/integrations/gemini_ccxt) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Hargreaves Lansdown](https://finatic.dev/integrations/hargreaves_lansdown) | Broker | Yes | — | — | — | — | — | — | Login | Alpha |
| [HashKey Global](https://finatic.dev/integrations/hashkey) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Hibachi](https://finatic.dev/integrations/hibachi) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Hitbtc](https://finatic.dev/integrations/hitbtc) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Hollaex](https://finatic.dev/integrations/hollaex) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [HTX (Huobi)](https://finatic.dev/integrations/htx) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [IG Group](https://finatic.dev/integrations/ig_group) | Broker | Yes | Yes | — | — | — | Trade | — | API key | Alpha |
| [Increase](https://finatic.dev/integrations/increase_api) | Bank | Yes | — | — | — | — | — | — | API key | Alpha |
| [INDODAX](https://finatic.dev/integrations/indodax) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Korbit](https://finatic.dev/integrations/korbit) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Kraken](https://finatic.dev/integrations/kraken_ccxt) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [KuCoin](https://finatic.dev/integrations/kucoin) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Kucoinfutures](https://finatic.dev/integrations/kucoinfutures) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Latoken](https://finatic.dev/integrations/latoken) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Luno](https://finatic.dev/integrations/luno) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [MEXC](https://finatic.dev/integrations/mexc) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Mode Trade (L2 Perps)](https://finatic.dev/integrations/modetrade) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [moomoo](https://finatic.dev/integrations/moomoo) | Broker | Yes | Yes | Trade | Trade | — | — | — | OAuth | Alpha |
| [Myokx](https://finatic.dev/integrations/myokx) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [NDAX](https://finatic.dev/integrations/ndax) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Novadax](https://finatic.dev/integrations/novadax) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [OKX](https://finatic.dev/integrations/okx) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Okxus](https://finatic.dev/integrations/okxus) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Oxfun](https://finatic.dev/integrations/oxfun) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Paradex](https://finatic.dev/integrations/paradex) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [PayPal](https://finatic.dev/integrations/paypal_rest_api) | Bank | Yes | — | — | — | — | — | — | API key | Alpha |
| [Phemex](https://finatic.dev/integrations/phemex) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Poloniex](https://finatic.dev/integrations/poloniex) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Polymarket](https://finatic.dev/integrations/polymarket) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [RixTrade](https://finatic.dev/integrations/rixtrade) | Broker | Yes | Yes | — | Trade | — | — | — | API key | Alpha |
| [Timex](https://finatic.dev/integrations/timex) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Tokocrypto](https://finatic.dev/integrations/tokocrypto) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Toobit](https://finatic.dev/integrations/toobit) | Crypto exchange | Yes | Yes | — | — | — | — | Trade | API key | Alpha |
| [Trade Republic](https://finatic.dev/integrations/trade_republic) | Broker | Yes | Yes | Trade | — | — | — | — | Login | Alpha |
| [Upbit](https://finatic.dev/integrations/upbit) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Wealthsimple](https://finatic.dev/integrations/wealthsimple) | Broker | Yes | Yes | Trade | — | — | — | — | Login | Alpha |
| [Whitebit](https://finatic.dev/integrations/whitebit) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [WOO X](https://finatic.dev/integrations/woo) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [WOO X Pro](https://finatic.dev/integrations/woofipro) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [XT.com](https://finatic.dev/integrations/xt) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |
| [Zonda](https://finatic.dev/integrations/zonda) | Crypto exchange | Yes | — | — | — | — | — | Read | API key | Alpha |

Plus 432 broker-branded entries that reuse a connector listed above, such as MetaTrader brokers. They are listed on [finatic.dev/integrations](https://finatic.dev/integrations).
<!-- broker-matrix:end -->

## Documentation

This README is the Python SDK contract. Fetch the rest before writing a full integration:

- Quick start: [https://finatic.dev/docs/quick-start/quick-start](https://finatic.dev/docs/quick-start/quick-start)
- Client SDK README: [https://github.com/FinaticORG/FinaticClientSDK/blob/develop/README.md](https://github.com/FinaticORG/FinaticClientSDK/blob/develop/README.md)
- Node SDK README: [https://github.com/FinaticORG/FinaticServerSDK-Node/blob/develop/README.md](https://github.com/FinaticORG/FinaticServerSDK-Node/blob/develop/README.md)
- Embed Connect: [https://finatic.dev/docs/quick-start/account-grants](https://finatic.dev/docs/quick-start/account-grants)
- Demo apps: [https://github.com/FinaticORG/FinaticDemoApps/blob/develop/README.md](https://github.com/FinaticORG/FinaticDemoApps/blob/develop/README.md)
- API reference: [https://finatic.dev/docs/api-reference](https://finatic.dev/docs/api-reference)
- OpenAPI: [https://finatic.dev/openapi.json](https://finatic.dev/openapi.json)
- Agent index: [https://finatic.dev/llms.txt](https://finatic.dev/llms.txt)
- Agent notes: [https://finatic.dev/AGENTS.md](https://finatic.dev/AGENTS.md)

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE).
The license covers this SDK only; use of the Finatic API and service is subject
to Finatic's terms of service.
