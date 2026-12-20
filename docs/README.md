# FinaticServerSDK-Python Docs

Codebase-specific deep dives for Python server SDK behavior.

## What this package owns

- API-key based server initialization/session handling.
- One-time token generation for client-side handoffs.
- The generated, typed client for every API operation plus a thin helper layer (session, portal URL, orders, pagination, realtime, errors, retries).
- Migration from 1.x: [MIGRATION.md](../MIGRATION.md).

## Runtime entrypoints

- Package source: `src` and `finatic_server_python`
- Public package docs: `README.md`

## Related platform docs

- API docs: `/workspaces/Finatic/codebases/Backend/finaticAPI/docs/README.md`
- SDK API inventory: `/workspaces/Finatic/docs/sdk-public-api-inventory.md`

## Deep Dive

- [Architecture and runtime](architecture-and-runtime.md)
