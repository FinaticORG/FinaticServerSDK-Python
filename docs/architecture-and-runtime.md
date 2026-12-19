# FinaticServerSDK-Python Architecture and Runtime

## Package Role

`FinaticServerSDK-Python` provides server-side Python integration with API-key/session flows and broker-domain operations.

## Internal Structure

- **Public entrypoints**: `src/__init__.py`, `src/FinaticServer.py`
- **Core runtime**: `src/FinaticServerCore.py`
- **Generated API client**: `src/openapi/finatic_server`
- **Domain wrappers**: `src/wrappers`
- **Cross-cutting utilities**: `src/utils`

## Runtime Flow (High Level)

1. SDK initializes with API key and runtime config.
2. Session and token methods establish API call context.
3. Wrapper methods perform domain operations via generated clients.
4. Utility layers handle retries, validation, and response normalization.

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

The public v1 facade intentionally returns ordinary dictionaries. Static
mapping types in `src/finatic_fdx_typed_dicts.py` are generated directly from
the same pinned artifact by `scripts/generate_fdx_typeddicts.py`; the drift
check verifies that output too. Generated Pydantic classes remain available
for explicit construction and validation, but the raw facade does not claim to
return those model instances. The hand-authored public facade and aliases live
in `src/v1.py`, `src/types.py`, and `src/finatic_fdx_types.py`.
