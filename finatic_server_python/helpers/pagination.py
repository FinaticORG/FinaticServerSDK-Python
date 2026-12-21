"""Generic auto-pagination over any list call."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, Literal

from .errors import ApiError
from .envelope import envelope_error, success_data, success_meta

PageMode = Literal["token", "offset"]

# Error code when has_more is true but there is no usable next cursor (shared by every Finatic SDK).
PAGINATION_STALLED = "PAGINATION_STALLED"


def _labelled(error: ApiError, label: str | None) -> ApiError:
    if label:
        text = f"Listing {label} failed: {error}"
        error.args = (text,)
        error.message = text
    return error


async def paginate(
    fetch_page: Callable[[Any], Awaitable[Any]],
    *,
    mode: PageMode = "token",
    start: str | int | None = None,
    label: str | None = None,
) -> AsyncIterator[Any]:
    """Yield every row of a paged list call, lazily.

    ``fetch_page(cursor)`` fetches ONE page from any list call and returns its
    envelope (a generated ``*Envelope`` model or a plain dict with ``data`` /
    ``meta`` / ``errors``). In ``"token"`` mode the cursor
    is the previous ``meta.next_page_token`` (``None`` on the first call); in
    ``"offset"`` mode it is an ``int`` offset (``0`` on the first call) taken
    from ``meta.next_offset``. Iteration stops when ``meta.has_more`` is false.
    A page with ``has_more`` but no advancing cursor (missing, empty or
    repeated token; offset that does not advance) raises :class:`ApiError` with
    ``code == "PAGINATION_STALLED"`` after the rows already read, and a page whose
    data is not a list raises :class:`ApiError` too, instead of ending silently. A page with
    errors raises :class:`ApiError` (also a ``ValueError``); with ``label`` the text
    reads ``Listing <label> failed: <code>: <message>``.

    @example
    ```python
    async for row in paginate(lambda token: client.accounts_api.list_orders(acct, page_token=token)):
        ...
    ```
    """
    if mode not in ("token", "offset"):
        raise ValueError("mode must be 'token' or 'offset'")
    cursor: Any = start if start is not None else (0 if mode == "offset" else None)
    seen: set[str] = set()
    if mode == "token" and isinstance(cursor, str):
        seen.add(cursor)
    while True:
        try:
            page = await fetch_page(cursor)
        except ApiError as error:  # HTTP failure raised by the transport
            raise _labelled(error, label) from error.__cause__
        error = envelope_error(page)
        if error is not None:
            raise _labelled(error, label)
        rows = success_data(page)
        if rows is None:
            rows = []
        elif not isinstance(rows, list):
            raise _labelled(
                ApiError(f"page data is not a list (got {type(rows).__name__})"),
                label,
            )
        for row in rows:
            yield row
        meta = success_meta(page)
        if not meta.get("has_more"):
            return
        if mode == "token":
            token = meta.get("next_page_token")
            if not isinstance(token, str) or not token or token in seen:
                raise _labelled(
                    ApiError(
                        "has_more is true but next_page_token is missing, "
                        "empty or repeated; the list would be incomplete",
                        code=PAGINATION_STALLED,
                    ),
                    label,
                )
            seen.add(token)
            cursor = token
        else:
            next_offset = meta.get("next_offset")
            if (
                not isinstance(next_offset, int)
                or isinstance(next_offset, bool)
                or next_offset <= cursor
            ):
                raise _labelled(
                    ApiError(
                        "has_more is true but next_offset is missing or does "
                        "not advance; the list would be incomplete",
                        code=PAGINATION_STALLED,
                    ),
                    label,
                )
            cursor = next_offset


__all__ = ["PAGINATION_STALLED", "PageMode", "paginate"]
