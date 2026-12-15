# Changelog

## Unreleased (breaking)

- Regenerate the account surface from FinaticAPI 6e52f604 (standard error
  envelope on every route, order-schema fixes, partial history fields).
  `scripts/regenerate_openapi.py` now generates with the pinned
  openapi-generator Docker image (7.18.0) when Docker is available, so no local
  Java is needed.
- Add `get_accounts_allocation`, `get_account_allocation`,
  `get_accounts_value_history`, `get_account_value_history`,
  `get_accounts_realized_pnl`, `get_account_realized_pnl` and
  `list_account_fills`.
- Infer the environment from the API key: `fntc_sandbox_` keys use the sandbox
  without any other setting. An explicit `environment` (SDK config) or the
  `FINATIC_API_ENVIRONMENT` / `FINATIC_ENVIRONMENT` variable still wins;
  otherwise the default stays `live`. `SdkConfig.environment` is now
  `str | None` (`None` = infer).
- Licensed under the Apache License, Version 2.0 (was a proprietary license
  that forbade publishing to package registries). Adds a NOTICE file.
- **BREAKING:** drop Python 3.10 support. `requires-python` is now `>=3.11`
  (Python 3.10 reached end-of-life in October 2026); the 3.10 classifier is
  removed. The CI matrix already covers 3.11 and 3.12.
- Raise the `aiohttp` minimum to `>=3.14.4` and relock with uv; the lock now
  resolves `filelock` 4.3.2 and a patched `virtualenv`, clearing the strict OSV
  gate.
- Send `X-Finatic-SDK: finatic-server-python/<version>` on every request so
  Finatic can see which SDK versions are in use (no user data).
- Add `verify_webhook(payload, headers, secret, tolerance_seconds=300)` and
  `WebhookVerificationError`: HMAC-SHA256 over the raw body
  (`Finatic-Signature: sha256=<hex>`), constant-time compare, and a replay
  window on the signed `createdAt`.
- Retry idempotent requests (GET, and writes that carry an `Idempotency-Key`)
  on 429/502/503/504 and connection errors with full-jitter exponential
  backoff, honoring `Retry-After`. Configure with `max_retries` /
  `FINATIC_MAX_RETRIES` (default 3, `0` disables). Writes without an
  idempotency key are never retried.
- Add `iterate_order_fills` (offset paging, `limit`/`offset` on
  `get_account_order_fills`) and `iterate_orders` / `iterate_positions` /
  `iterate_balances` / `iterate_transactions` over `iterate_account_resource`.
- Releases now write real changelog entries from conventional commits
  (`scripts/release_changelog.py`) instead of "Release from <sha>".
- `verify_webhook` now returns a validated `WebhookEvent` (an
  `FDXWebhookPayload`) instead of a plain dict. Grouped-sync events carry a
  typed `FDXSyncSummaryData` in `data.actual_instance`, including the
  `completionEvidence` the live sender always includes; unknown future fields
  are kept in `additional_properties`, and an `eventType` newer than the SDK is
  accepted with `is_known_event_type == False`. New
  `decode_grouped_sync_webhook` and `KNOWN_WEBHOOK_EVENT_TYPES`.
- Regenerate the client from the current FinaticAPI contract (develop
  6508c45): `order.fill.created` webhook events, `completionEvidence`
  receipts, account risk status route, `pageToken`/`clientOrderId` query
  parameters, option instrument details, contract multiplier/tick fields, and
  `UNKNOWN`/`PENDING_REPLACE`/`REPLACED` enum values. The generated
  `paperTradeConfirmed` cancel parameter is gone (the API no longer accepts it;
  the hand-written client never sent it).
- README: dedupe webhooks on `eventId`, use `tolerance_seconds=None` for
  redeliveries; the timestamp header is unsigned and a v2 signing scheme is a
  planned follow-up.
- Develop now carries the published version (1.0.11), and the release
  workflow opens a matching version-sync PR against develop after each
  publish.

## 1.0.11

### Features

- **v1:** `page_token` support, response `meta` and `iterate_account_resource`.
- **v1:** `get_account_risk_status` with a typed `FeatureNotSupportedError` (#148).
- Expose grouped sync webhook summaries (#136).

### Fixes

- **v1:** stop reading `_id` for the trace id.
- **v1:** stop iterating when the next page token repeats.

### Other changes

- Run CI on develop/staging pushes for release-lane evidence.
- Repin grouped sync/webhook API provenance to the merged API head.
- **deps:** bump virtualenv to 21.14.9 (#132) and black to 26.10.1 (#131).

## 1.0.11

- Release from 6a71beea1c0893f33f3cca2217f2aa3e2fca7ea4.

## 1.0.10

### Features

- Add the session sync-status wrapper.
- Regenerate the Event Contract SDK surface.

### Fixes

- **sdk:** refresh Event Contract asset types.
- **sdk:** record the Event Contract source branch.

## 1.0.8

- Release from d308802b22a6619e425c85381cce760f27bf4334.

## 1.0.7

- Release from 9d0bf917cea75f47cfc22038d9e6094ebf561108.

## 1.0.6

- Release from 9b0c85c8266e91b181faa365336c7aef98fd5026.

## 1.0.5

- Release from d4277ef3e830b95a4d337992784833d864d679f1.

## Unreleased

- Preserve server-authoritative session status and provisional-identity flags,
  expose authenticated readiness consistently, and clear rejected or stale
  local identities instead of falling back to caller input.
- Regenerate the account-resource client from FinaticAPI PR #748 and expose
  typed instrument descriptors for orders, fills, events, positions, lots, and
  lot fills.
- Add typed canonical `finaticInstrumentId` placement while preserving the
  provider-native `instrumentId`, arbitrary provider fields, raw dictionaries,
  account scoping, and idempotency behavior.

## 1.0.4

- Release from 1f12f4e6b4f0eba77d315913d338d90aef8adfd9.

## 1.0.3

- Release sync after PyPI publish.

## 1.0.2

- Release from 6e6639c3189421d195165575ba08f571817f6c6c.

## 1.0.1

- Release from 9d9cd9ca5ab93037a171a1131f288806885a093e.

## 1.0.0

- Align the Python server SDK release lane with the FinaticAPI account-first v1
  contract.
- Add the account-first v1 facade, environment header support, and route
  coverage validation against `artifacts/openapi/finaticapi-v1.json`.
- Remove generated beta broker/company clients, connection-first models, and
  inactive position-lot types from the 1.0 SDK source.

## 0.9.14

- Release from 7ce410c4f9bbcdc148bbec0d5eb4a307b123a719.

## 0.9.13

- Release from 1d035a761af0c9b05c619a1abe2760693da70b57.
