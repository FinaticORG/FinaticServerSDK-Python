"""Hand-written helper layer over the generated client.

Each module is independent and testable in isolation:

- ``transport``  – shared HTTP client (SDK header, retries, typed errors)
- ``retry``      – retry policy (statuses, Retry-After, backoff, idempotency rule)
- ``errors``     – ``ApiError`` / ``FinaticError`` and error-envelope normalization
- ``envelope``   – read generated ``success`` / ``error`` envelopes
- ``pagination`` – lazy keyset / offset pagination
- ``portal``     – Connect (portal) URL options
- ``session``    – session-start result parsing
- ``orders``     – order-command body, asset-type normalization, idempotency key
"""
