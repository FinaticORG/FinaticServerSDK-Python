# Architecture overview: FinaticServerSDK-Python

Last verified against `develop` on 2026-12-20.

## Role in Finatic

Finatic is a multi-service broker aggregation platform: **FinaticWeb** (Vercel: dashboards and hosted Connect at `/connect`),
**FinaticAPI** (ECS: the public `/v1` REST API and its OpenAPI contract), **FinaticBackground** (ECS workers: polling, streams,
webhooks, MT ingest), **FinaticCore** (Python library: broker adapters and normalization) and **Database** (Supabase/Postgres).

`finatic-server-python` is the server-side Python SDK (async): company API key, sessions, Connect URL, account-first reads, order commands, webhooks and realtime. Generated Pydantic client plus a hand-written `FinaticServer` class and helpers.

## Generated vs handwritten

| Path | What it is | Hand-written |
|---|---|---|
| `src/openapi/finatic_server/` | Generated Python client and Pydantic models (never edited) | No |
| `src/FinaticServer.py` | One flat class: generated `*_api` readers plus `get_token`, `start_session`, `get_portal_url`, order, pagination and realtime helpers | Yes |
| `src/helpers/` | `transport` (SDK header, environment, retries, typed errors), `retry`, `errors`, `envelope`, `pagination`, `portal`, `session`, `orders` | Yes |
| `src/webhooks.py`, `src/realtime.py` | Webhook verification; WebSocket realtime | Yes |
| `src/finatic_fdx_typed_dicts.py` | Webhook and subscription TypedDicts, generated from the pinned artifact by `scripts/generate_fdx_typeddicts.py` | Generated |
| `src/finatic_fdx_types.py` | Public type aliases | Yes |
| `finatic_server/`, `finatic_server_python/` | Import shims so `finatic_server` and `finatic_server_python` resolve to `src/` | Yes |

## Relationship to the API contract and regeneration

The contract is the FinaticAPI OpenAPI document, pinned (not fetched live) as `spec/finaticapi-v1.json` with its source commit and
SHA-256 in `spec/finaticapi-v1.provenance.json`.

1. FinaticAPI's `sdk-spec-dispatch.yml` dispatches `finatic-api-spec-updated` when the artifact changes.
2. `.github/workflows/spec-sync.yml` (thin caller of the shared `sdk-spec-sync.yml` in FinaticORG/.github) pulls the artifact,
   runs `scripts/generate.sh` and opens or updates the single `bot/spec-sync` PR into `develop` with auto-merge. Token name:
   `FINATIC_API_SPEC_TOKEN`.
3. `scripts/generate.sh` runs shared `curate_spec.py` (keeps only operations marked `x-sdk-audiences: sdk`, prunes unused schemas, and aborts
   if any credential-accepting route or model survives) into `spec/curated/server.json`, then OpenAPI Generator `7.18.0`
   (pinned Docker image, generator `python`, library `asyncio`) and regenerates `src/finatic_fdx_typed_dicts.py`; `scripts/verify_surface.py` also scans the tree and built wheel/sdist for MCP bootstrap or broker-credential surface.
4. `checks.yml` (shared `sdk-checks.yml`) fails a PR if regenerating produces any diff, so generated code is never hand-edited.
   `spec-lag.yml` opens a `spec-lag` issue if the SDK trails the API spec by more than 24 h.
Shared plumbing is in FinaticORG/.github `sdk-tooling/`; this repo keeps only `sdk-tooling.json`, `scripts/generate.sh` and a copy of `scripts/tooling.sh`.

## Main modules and behavior

Operations are typed methods such as `accounts_api.list_orders(...)`; a non-2xx answer raises `ApiError`. `FinaticServer(api_key, sdk_config)` builds one `FinaticApiClient` (generated client plus headers, retries and error normalization).

## Auth

The company API key lives only on your backend (passed to the constructor; the Node SDK also reads env `FINATIC_API_KEY`; a `fntc_sandbox_` key selects the sandbox). Every request carries
the key plus `X-Finatic-SDK` and `X-Finatic-Environment` (`live` or `sandbox`; env `FINATIC_API_ENVIRONMENT` is honored). `getToken` mints a
short-lived one-time token for a client SDK; `startSession` creates a user session whose id is then sent as `x-session-id`.
Base URL defaults to `https://api.finatic.dev` (override it in config; staging is `https://api-staging.finatic.dev`).

## Webhook signature verification

`verify_webhook(...)` checks a delivery against the endpoint secret and returns a typed event. Current (v2) scheme: header
`Finatic-Signature-Timestamp` (Unix seconds of this send attempt) and `Finatic-Signature-V2: v2=<hex>`, an HMAC-SHA256 of
`<timestamp>.<raw body>` keyed with the secret's UTF-8 bytes, compared in constant time, with a 300 s default replay window
(measured on the signed send time, not the event's `createdAt`). Fallback (v1): `Finatic-Signature: sha256=<hex>` over the raw body
with no freshness check, so dedupe on `eventId`. Pass several secrets to survive secret rotation. Always verify the **raw**
bytes, before JSON parsing. Unknown event types are returned, not rejected. Event-type constants come from `scripts/gen_webhook_event_types.py`
(the API's webhook catalog). The shared test vectors are `webhook-signature.json` in FinaticORG/.github `sdk-conformance/`.

## Testing

`uv run pytest -q -m "not integration"` (unit, conformance, fixtures under `tests/`), `uv run python scripts/verify_surface.py`, `uv run python -m build`; `quality_check.py` runs the local gate. Integration tests are opt-in.

## Release and publishing

Releases use the one shared flow (FinaticORG/.github `sdk-tooling/README.md`): `feature/*` -> `develop` -> human promotion PR -> `main`;
run *Prepare release* (opens `chore(release): vX.Y.Z`, rewrites the version source and its mirrors together); merge it, then tag the
merge commit `vX.Y.Z`. `release.yml` (shared `sdk-release.yml`) verifies tag, version mirrors and `main`, tests, builds, creates the GitHub release from
`CHANGELOG.md`, opens a develop sync PR, then runs the `publish` job: PyPI (`finatic-server-python`) via trusted publishing (bound to `release.yml`). Version source: `pyproject.toml` (see `sdk-tooling.json` for mirrors).

## Links

- Existing deeper doc: [architecture-and-runtime.md](architecture-and-runtime.md)
- [README](../README.md), [CHANGELOG](../CHANGELOG.md)
- [FinaticORG/.github `sdk-tooling/README.md`](https://github.com/FinaticORG/.github/blob/main/sdk-tooling/README.md): shared spec, drift, version and release tooling
- [FinaticORG/.github `sdk-conformance/`](https://github.com/FinaticORG/.github/tree/main/sdk-conformance): shared cross-language test vectors
- Public docs: https://finatic.dev/docs, API reference: https://finatic.dev/docs/api-reference

## Superseded

None found.
