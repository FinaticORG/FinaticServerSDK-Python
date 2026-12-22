# FinaticServerSDK-Python: architecture overview

Last verified against `develop` on 2026-12-20.

## Role in Finatic

Finatic is a multi-service broker aggregation platform (FinaticWeb on Vercel, FinaticAPI on ECS, FinaticBackground workers, FinaticCore library, Database on Supabase). This SDK is a language binding for the public `/v1` API. `finatic-server-python` is the server-side Python SDK (async): company API key, sessions, Connect URL, account-first reads, order commands, webhooks and realtime. Generated Pydantic client plus a hand-written `FinaticServer` class and helpers.

Shared by all SDKs and documented once: generation from the OpenAPI contract, auth, webhook signature scheme and release/publish flow. See the [FinaticORG/.github architecture doc](https://github.com/FinaticORG/.github/blob/develop/docs/ARCHITECTURE.md#shared-sdk-facts-single-home-sdk-repos-link-here).

## Generated vs handwritten

| Path | What it is | Hand-written |
|---|---|---|
| `finatic_server_python/openapi/` | Generated Python client and Pydantic models (never edited) | No |
| `finatic_server_python/FinaticServer.py` | One flat class: generated resource groups (`orders.list`, `webhooks.create`, ...) plus `get_token`, `start_session`, `get_portal_url`, order, pagination and realtime helpers | Yes |
| `finatic_server_python/helpers/` | `transport` (SDK header, environment, retries, typed errors), `retry`, `errors`, `envelope`, `pagination`, `portal`, `session`, `orders` | Yes |
| `finatic_server_python/webhooks.py`, `finatic_server_python/realtime.py` | Webhook verification; WebSocket realtime | Yes |
| `finatic_server_python/finatic_fdx_typed_dicts.py` | Webhook and subscription TypedDicts, generated from the pinned artifact by `scripts/generate_fdx_typeddicts.py` | Generated |
| `finatic_server_python/finatic_fdx_types.py` | Public type aliases | Yes |
| `finatic_server/` | Compatibility alias: `finatic_server[.x]` resolves to the same module as `finatic_server_python.openapi[.x]` (one import-hook file, no second copy) | Yes |

Generator: `python`, library `asyncio` and regenerates `finatic_server_python/finatic_fdx_typed_dicts.py`; `scripts/verify_surface.py` also scans the tree and built wheel/sdist for MCP bootstrap or broker-credential surface.

## Modules and behavior

Operations are typed methods such as `orders.list(...)`; a non-2xx answer raises `ApiError`. `FinaticServer(api_key, sdk_config)` builds one `FinaticApiClient` (generated client plus headers, retries and error normalization).

Webhook verification: `verify_webhook(...)`. Scheme and headers: see the shared doc.

## Testing

`uv run pytest -q -m "not integration"` (unit, conformance, fixtures under `tests/`), `uv run python scripts/verify_surface.py`, `uv run python -m build`; `quality_check.py` runs the local gate. Integration tests are opt-in.

Coverage: CI runs pytest with `--cov=src --cov=finatic_server_python --cov-fail-under=91` (actual 93.0%, generated `src/openapi/**` omitted). `[tool.coverage]` in `pyproject.toml` carries the same source/omit/`fail_under`; keep both gates in step and raise them when coverage rises (stay 1-2 points under actual).

## Release

Registry: PyPI (`finatic-server-python`) via trusted publishing (bound to `release.yml`). Version source: `pyproject.toml` (see `sdk-tooling.json` for mirrors). Flow: shared doc.

## Links

- [README](../README.md), [CHANGELOG](../CHANGELOG.md)
- [FinaticORG/.github architecture doc](https://github.com/FinaticORG/.github/blob/develop/docs/ARCHITECTURE.md)
- Public docs: https://finatic.dev/docs
