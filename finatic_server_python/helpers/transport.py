"""The one HTTP transport every generated operation shares.

``FinaticApiClient`` subclasses the generated ``ApiClient`` and adds, in one
place, what the generated layer does not: the SDK version header, retry policy
(see :mod:`.retry`), error normalization (every non-2xx answer raises
:class:`~.errors.ApiError`) and envelope unwrapping (a call returns ``success.data``;
an ``error`` envelope raises; list results are :class:`~.envelope.PagedList`).
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from typing import Any

from finatic_server_python.openapi import decimal_json
from finatic_server_python.openapi.api_client import ApiClient
from finatic_server_python.openapi.configuration import Configuration

from ..version import SDK_HEADER_NAME, SDK_HEADER_VALUE
from .envelope import PagedList, attach_warnings, unwrap
from .errors import error_from_response
from .retry import (
    DEFAULT_MAX_RETRIES,
    MAX_RETRY_AFTER_SECONDS,
    RETRYABLE_EXCEPTIONS,
    RETRYABLE_STATUSES,
    backoff_delay,
    is_retryable_request,
    parse_retry_after,
)


_STATUS: ContextVar[int] = ContextVar("finatic_response_status", default=200)

class FinaticApiClient(ApiClient):
    """Generated ``ApiClient`` + SDK headers, retries and typed errors."""

    def __init__(
        self,
        configuration: Configuration,
        *,
        environment: str,
        max_retries: int = DEFAULT_MAX_RETRIES,
        timeout: float | None = None,
    ) -> None:
        super().__init__(configuration)
        self.max_retries = max(0, int(max_retries))
        self.timeout = timeout
        # Indirection so tests (and callers) can replace the backoff sleep.
        self._sleep = asyncio.sleep
        self.user_agent = SDK_HEADER_VALUE
        self.set_default_header(SDK_HEADER_NAME, SDK_HEADER_VALUE)
        self.set_default_header("X-Finatic-Environment", environment)

    @property
    def environment(self) -> str:
        return self.default_headers["X-Finatic-Environment"]

    async def call_api(  # type: ignore[override]
        self,
        method: str,
        url: str,
        header_params: dict[str, str] | None = None,
        body: Any = None,
        post_params: Any = None,
        _request_timeout: Any = None,
    ) -> Any:
        if _request_timeout is None and self.timeout:
            _request_timeout = float(self.timeout)
        # Only reads and keyed writes are retried: a write without an
        # Idempotency-Key may already have taken effect on the server.
        retryable = self.max_retries > 0 and is_retryable_request(
            method, header_params
        )
        attempt = 0
        while True:
            try:
                response = await super().call_api(
                    method,
                    url,
                    header_params=header_params,
                    body=body,
                    post_params=post_params,
                    _request_timeout=_request_timeout,
                )
            except RETRYABLE_EXCEPTIONS:
                if not retryable or attempt >= self.max_retries:
                    raise
                await self._sleep(backoff_delay(attempt))
                attempt += 1
                continue
            if (
                retryable
                and attempt < self.max_retries
                and response.status in RETRYABLE_STATUSES
            ):
                retry_after = parse_retry_after(response.headers.get("Retry-After"))
                if retry_after is None or retry_after <= MAX_RETRY_AFTER_SECONDS:
                    await response.read()
                    await self._sleep(
                        retry_after
                        if retry_after is not None
                        else backoff_delay(attempt)
                    )
                    attempt += 1
                    continue
            return response

    def response_deserialize(self, response_data: Any, response_types_map: Any = None) -> Any:
        status = response_data.status
        if isinstance(status, int) and not 200 <= status <= 299:
            raise error_from_response(
                status, response_data.data, response_data.headers
            )
        _STATUS.set(status if isinstance(status, int) else 200)  # read by deserialize(), same task
        return super().response_deserialize(response_data, response_types_map)

    def deserialize(self, response_text: str, response_type: str, content_type: str | None) -> Any:  # type: ignore[override]
        """Read the wire envelope, then deserialize its ``success.data`` as the generated type."""
        if not response_type or not (content_type or "").lower().startswith("application/") or not response_text:
            return super().deserialize(response_text, response_type, content_type)
        data, meta, warnings = unwrap(decimal_json.loads(response_text), _STATUS.get())
        result = self._ApiClient__deserialize(data, response_type)  # type: ignore[attr-defined]
        if isinstance(result, list):
            result = PagedList(result, meta)
        if warnings:
            attach_warnings(result, warnings)
        return result
