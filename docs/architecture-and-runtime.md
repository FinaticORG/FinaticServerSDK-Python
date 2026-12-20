# FinaticServerSDK-Python Architecture and Runtime

## Package Role

`FinaticServerSDK-Python` provides server-side Python integration with API-key/session flows and broker-domain operations.

## Internal Structure

- **Public entrypoints**: `src/__init__.py`, `finatic_server_python`
- **Client**: `src/FinaticServer.py` (one flat class: `*_api` readers + session / portal / order / pagination / realtime helpers)
- **Helper modules** (`src/helpers/`, each testable in isolation): `transport` (SDK header, environment, retries, typed errors), `retry`, `errors`, `envelope`, `pagination`, `portal`, `session`, `orders`
- **Realtime / webhooks**: `src/realtime.py`, `src/webhooks.py`
- **Generated API client**: `src/openapi/finatic_server` (never edited by hand)
- **Misc utilities**: `src/utils` (logger, validation, request id, enum coercion)

## Runtime Flow (High Level)

1. `FinaticServer(api_key, sdk_config)` builds one `FinaticApiClient` (the generated `ApiClient` plus headers, retries and error normalization) and the generated `*_api` readers on it.
2. `get_token` / `start_session` use the company API key; `start_session` stores the session id, which the generated operations then send as `x-session-id`.
3. Operations are the generated, typed methods (`accounts_api.list_orders(...)`); a non-2xx answer raises `ApiError`.
4. Helpers (`create_account_order`, `iterate_*`, `get_portal_url`, `realtime`) compose those calls.

## Operational Boundaries

- Browser-focused portal UX ownership is outside this package.
- Backend service authority remains in `finaticAPI`.

## OpenAPI provenance

The committed v1 artifact is pinned in `spec/finaticapi-v1.json`;
`spec/finaticapi-v1.provenance.json` is the machine-checked source record
(FinaticAPI commit and SHA-256).

Every Finatic SDK follows one rule. `curate_spec.py` (shared FinaticORG/.github sdk-tooling) keeps only the
operations whose `x-sdk-audiences` contains `sdk`, then prunes
`components.schemas` to what those operations reference (transitively), and
refuses to continue if a credential-accepting route or model survives
(`BrokerConnectionRequest`, hosted-MT credentials, and similar). The result is
`spec/curated/server.json`. `scripts/generate.sh` feeds it to OpenAPI Generator
`7.18.0` (pinned in `openapitools.json`, run through Docker) and replaces the
whole `src/openapi/finatic_server` package; nothing there is edited by hand.

```bash
scripts/generate.sh        # curate + regenerate
scripts/tooling.sh check_drift     # what CI runs: regenerate and fail on any diff
```

The only schemas kept beyond the operations' closure are the public type
re-exports in `src/finatic_fdx_types.py` (see `curate.helper_schemas` in
`sdk-tooling.json`). `scripts/verify_surface.py` additionally scans the shipped
tree and the built wheel/sdist for MCP bootstrap/link and broker-credential
surface.

The generated Pydantic models are the typed response surface. The static
mapping types in `src/finatic_fdx_typed_dicts.py` (webhook payloads and
subscription bodies) are generated from the same pinned artifact by
`scripts/generate_fdx_typeddicts.py`; the drift check verifies that output too.
Public aliases live in `src/finatic_fdx_types.py`.
