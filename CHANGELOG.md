# Changelog

## 3.6.0

### Features

- **spec:** regenerate from FinaticAPI 685fb72d5c0c

## 3.5.0

### Features

- **spec:** regenerate from FinaticAPI 6de5e3eb6fa5

### Fixes

- **spec:** accept a null order leg quantity (#298)

## 3.4.0

### Features

- **spec:** regenerate from FinaticAPI 1fdf96431fd2
- **spec:** regenerate from FinaticAPI eb5941eb6a24

## 3.3.0

### Features

- **spec:** regenerate from FinaticAPI 83e5ca10f0e2

## 3.2.0

### Features

- **spec:** regenerate from FinaticAPI d3de7052fb65 (#271)

## 3.1.0

### Other changes

- **changelog:** file shipped notes under 3.0.0; add market data (#265)
- re-pin sdk-tooling to 2fbe51f (#264)
- approve the bot PR's held runs from the broker-matrix workflow
- note that 2.0.0 is superseded by 3.0.0 (#262)

## 3.0.0

### Breaking changes

- clean call shape (finatic.orders.list, data returned directly) (#253)

### Other changes

- **integration:** seed sandbox company key in account_api_keys (#2668)

### Notes

### Breaking changes (3.0)

- Clean call shape, the same in every Finatic SDK: `finatic.orders.list(account_id)`, `finatic.webhooks.create(body)`, `finatic.users.offboard(user_id, idempotency_key=key)`. One group per resource replaces the `*_api` readers; names come from the shared rename map (`.github` `sdk-conformance/method-map.json`) applied when the spec is curated, and `tests/unit/test_call_shape.py` fails if a group or method is missing, extra or named differently.
- A call returns the data itself. `success_data` / `success_meta` are removed; list calls return a `PagedList` and `page_meta(result)` reads the paging metadata and `result_warnings(result)` the API's non-fatal warnings. Errors still raise `ApiError`. Request bodies are named `body`. `paginate` takes the rows a list call returns.
- Migration table for every operation: `MIGRATION.md` (2.x to 3.0).

## 2.0.0

### Breaking changes

- **sdk:** decimal-preserving JSON, Decimal for money/price/quantity (COV15-04) (#238)
- generated client + thin helper layer (drop hand-written V1Client) (#220)

### Features

- **spec:** regenerate from FinaticAPI 4c04e6b51d19 (#247)
- **webhooks:** signature v2 (send-time), multi-secret verify, 18-event catalog (#221)
- **orders:** port Event Contract preparation, clear auth state on failed start_session (COV20-180) (#232)
- **spec:** regenerate from FinaticAPI 18aca0457a39
- **spec:** generate from the sdk-curated spec; drop the legacy snapshot tree
- **spec:** regenerate from FinaticAPI 8c5baeb53037
- **spec:** regenerate from FinaticAPI a48f378d79fa (#216)
- **spec:** regenerate from FinaticAPI 60f1d6f0f2dc (#215)
- **spec:** regenerate from FinaticAPI 8924fc98946d (#208)
- **spec:** regenerate from FinaticAPI 331e51abaa99 (#206)

### Fixes

- **realtime:** wss-only ticket url, redact ticket, no dedupe without eventId, heartbeat floor, off-loop handlers (COV20-181) (#236)
- **portal:** keep the secret URL out of errors, raise instead of dropping options, keep blank query values (COV20-183) (#234)
- **config:** raise on unknown sdk_config keys, fall back on malformed FINATIC_TIMEOUT (COV20-186) (#235)
- **errors:** consult the HTTP status map before the provider/broker message heuristic (COV20-182) (#233)
- **webhooks:** return flagged event instead of invalid_payload when grouped data decode fails (COV20-179) (#231)
- **pagination:** raise when has_more has no advancing cursor or data is not a list (COV20-87) (#230)
- **ci:** generate.sh falls back to /tmp when the local scratch dir is absent
- **sdk:** remove credential-accepting owner-portal brokers/connect from legacy owner portal API
- **openapi:** prune generated models the artifact no longer emits; regenerate from FinaticAPI ab8847b886e3 (#204)

### Other changes

- Sync main into develop before release (12-21) (#248)
- refresh broker matrix from the live catalog
- re-pin shared .github workflows to main d0e7a15 (#244)
- one real package, finatic_server_python (no top-level src); generated client in finatic_server_python/openapi (#245)
- fix stale [tool.coverage] config and document the gate (COV-22) (#243)
- structure cleanup (linguist-generated, hand-written table, workflow test out of tests/) (#242)
- **conformance:** run the shared pagination vectors (SDK-CL8) (#241)
- architecture overview, how we work, docs checklist (#240)
- coverage floor just under current actual (COV-22) (#239)
- ticket as first auth message, not in the URL (OUT-20) (#226)
- **packaging:** stop sys.path insert, narrow import guards, delete dead files and stale mypy overrides (COV20-184) (#237)
- **ci:** re-pin sdk-tooling to .github 6ba4153 (realtime conformance, gitleaks test-data allowlist) (#229)
- **realtime:** run the client against the shared protocol simulator (SDK-F5 / SDK-CL15) (#228)
- guard the FU-08 public-surface defects (error export, risk-status docs, sync-status docstring) (#227)
- check the conformance vector copy in CI (conformance_dir) (#225)
- **conformance:** shared cross-SDK vectors + fixes (retryable, idempotency key) (#224)
- **tooling:** shared sdk-tooling, thin workflows, one release system (#223)
- the API contract is the one owner of this SDK's surface (#222)
- **spec-sync:** regenerate only when the FinaticAPI spec hash changed (#211)
- bring broker-matrix workflow fix (FIN-18385) to main
- **broker-matrix:** dispatch CI on the bot branch and enable auto-merge

### Notes

### Structure

- One real package. The hand-written SDK that used to live in `src/` (and was installed as the top-level package `src`) is now `finatic_server_python` itself, and the generated client moved from `src/openapi/finatic_server` to `finatic_server_python/openapi`. `pip install finatic-server-python` installs exactly two top-level packages: `finatic_server_python` and the compatibility alias `finatic_server`. `from finatic_server_python import ...` is unchanged; `from finatic_server.models.x import X` still works and yields the same module/classes as `finatic_server_python.openapi.models.x`. Migration: only code that imported the accidental top-level `src` (`from src.helpers.errors import ApiError`) must change to `finatic_server_python.helpers.errors`. `scripts/generate.sh`, the decimal post-process, the drift paths in `sdk-tooling.json` and the coverage/lint configs use the new paths.

### Breaking

- Pagination (SDK-CL8): the stalled-cursor `ApiError` from `paginate` (`has_more` with a missing, empty or repeated token, or an offset that does not advance) now carries `code == "PAGINATION_STALLED"`, the same code in every Finatic SDK; it had no code before. Rows already read are still yielded first.
- Decimal-preserving JSON (COV15-04, FinaticORG/.github `sdk-conformance/decimal-rule.md`): money, price, quantity, balance, fee and rate values never pass through a binary float. Generated model fields that were `float` / `StrictFloat | StrictInt` are now `decimal.Decimal` (and `Decimal | str` in the anyOf wrapper models such as `Price` and `Currentbalance`); `FinaticServer` webhook events (`verify_webhook`), realtime event frames and `finatic_server.decimal_json` decode every fractional number as `Decimal`; a `Decimal` in an order body is written as its exact digits (a JSON number). The `finatic_fdx_typed_dicts` mapping types use `Decimal` for numbers. Code that did arithmetic on these fields as floats must use `Decimal`; build order prices from strings (`Decimal("187.25")`), not float arithmetic. A native float in an order body is accepted for compatibility and converted to its shortest round-trip digits (`0.1` is sent as `0.1`, never `0.1000000000000000055511`); `NaN`/`Infinity` raise `ValueError`. The shared vectors are vendored as `tests/conformance/decimal.json`; tooling is pinned to the merged `.github` #49 sha (ca4c809).
- Webhooks: removed the summary events `account.orders.updated` and `account.transactions.updated` and `decode_grouped_sync_webhook`. Use `order.*`, `account.transaction.created` and the counts on `account.sync.succeeded`. `account.risk.updated` is now in the public catalog (18 events).
- Removed `iterate_account_resource` and `accounts_api.get_account_resource`: the API dropped `GET /accounts/{accountId}/{resource}`. Use the typed `iterate_orders` / `iterate_positions` / `iterate_balances` / `iterate_transactions` (or `list_*`). Regenerated from FinaticAPI 8d79c77: adds webhook secret rotate/resume/redelivery and connect-link operations.
- Fixed: `paginate` read paging metadata only from plain dicts, so the generated `PageMeta` model ended iteration after the first page.

### Features

- `verify_webhook` supports signature v2 (`Finatic-Signature-Timestamp` + `Finatic-Signature-V2`, HMAC over `<send time>.<body>`). The replay window is checked against the signed send time, never the body `createdAt`, so late/backlog deliveries verify. v1-only deliveries still verify (no window). `secret` may be a list of secrets for rotation overlap. `missing_timestamp` is no longer raised.

### Changes

- The generated `finatic_server` package now follows the same rule as every other Finatic SDK: `scripts/curate_spec.py` keeps only operations whose `x-sdk-audiences` contains `sdk`, prunes components to what those operations reference, and `scripts/generate.sh` regenerates the whole package from `spec/curated/server.json`. The legacy snapshot tree, its manifests and the hand-patched `owner_portal_api.py` are gone. The owner-portal, portal, consents and default API clients and every credential-accepting model (`BrokerConnectionRequest`, hosted-MT credentials and connect offer) no longer ship; none were part of the `FinaticServer` / `src` public API. Generated models now match the current API spec (for example `FDXAccountGrantUpdate` no longer carries `_id`).

### Fixes

- Iterator errors read `Listing <resource> failed: <code>: <message>` again, as before 1.4.0 (still an `ApiError`, a `ValueError`, with `code`, `field` and `trace_id`).
- `field` is also read from the first `error.details.errors[].loc` (where the API puts validation failures); the README order sample uses the valid order body.
- A failed websocket open (handshake timeout, reset) now backs off and reconnects with a new ticket instead of ending the realtime stream with an error.

## 1.4.1

### Fixes

- **sdk:** read validation field from details.errors, retry failed websocket opens, keep iterator error text

## 1.4.0

### Features

- **sdk:** helper-layer parity (realtime, typed errors, generic paginate)

## 1.3.0

### Features

- **spec:** regenerate from FinaticAPI 3c69819a995e

## 1.2.1

### Features

- **facade:** new v1 methods `batch_revoke_account_grants`, `offboard_user`, `list_integrations`, `get_public_order_schema`, `create_realtime_ticket`, `set_mt_ingest_host`, `remove_mt_ingest_host`, `get_mt_ingest_host_status` and `verify_mt_ingest_host` (#175)

### Notes

- 1.2.0 was published from `main` before these facade methods were promoted and does not contain them; use 1.2.1.

## 1.2.0

- No user-facing changes.

## 1.1.0

### Features

- regenerate from FinaticAPI 6e52f604; infer environment from key prefix
- SDK header, webhook verification, retries, pagination, real changelogs (#163)
- **v1:** page_token support, response meta and iterate_account_resource
- **v1:** get_account_risk_status with a typed FeatureNotSupportedError (#148)

### Fixes

- **ci:** carry inert dependency workflow repair to staging
- **ci:** remove unconditional dependency auto-enable (#168)
- **webhooks:** validated webhook events, current API contract, version sync (#165)
- **v1:** send canonical lowercase order asset types, keep uppercase aliases (#155) (#156)
- **deps:** require Python >=3.11 and clear OSV advisories (#154)
- **v1:** preserve asset filters while adding functional capability filters (#152)
- **v1:** stop reading _id for trace id
- **v1:** stop iterating when the next page token repeats

### Other changes

- **deps-dev:** update types-python-dateutil requirement from >=2.9.0.20260716 to >=2.9.0.20260807 (#73)
- license the SDK under Apache-2.0
- **changelog:** note the Apache-2.0 license
- generated broker matrix in README (#164)
- describe the hosted Connect flow instead of FinaticConnect
- **integration:** link sandbox users through session link-user (#157)
- restore uv.lock accidentally regenerated by an older uv in #152 (#153)

### Notes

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

- Added the `account.sync.recent_ready` webhook event type.
- Added the `market_data` group for market data: availability, connection availability, bars and quotes.

## 3.0.0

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
