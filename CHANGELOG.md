# Changelog

## Unreleased (breaking)

- **BREAKING:** drop Python 3.10 support. `requires-python` is now `>=3.11`
  (Python 3.10 reached end-of-life in October 2026); the 3.10 classifier is
  removed. The CI matrix already covers 3.11 and 3.12.
- Raise the `aiohttp` minimum to `>=3.14.4` and relock with uv; the lock now
  resolves `filelock` 4.3.2 and a patched `virtualenv`, clearing the strict OSV
  gate.

## 1.0.11

- Release from 6a71beea1c0893f33f3cca2217f2aa3e2fca7ea4.

## 1.0.10

- Release from 0e73b80d12213471e62da1f4be100b93948a64bb.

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
