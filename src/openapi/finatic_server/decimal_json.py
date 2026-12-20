"""Decimal-preserving JSON for the generated client (COV15-04; FinaticORG/.github sdk-conformance/decimal-rule.md).

Money, price, quantity, balance, fee and rate values never pass through a binary float. Parsing keeps every JSON
fraction as a ``decimal.Decimal``; writing emits a ``Decimal`` as its exact digits, as a JSON number.
Copied into the generated package by ``scripts/decimalize_generated.py``; do not edit the copy.
"""

from __future__ import annotations

import json
import re
import secrets
from decimal import Decimal
from typing import Any


def loads(text: str | bytes | bytearray, **kwargs: Any) -> Any:
    """``json.loads`` with every fractional or exponent number parsed as a ``Decimal``."""
    kwargs.setdefault("parse_float", Decimal)
    return json.loads(text, **kwargs)


def dumps(value: Any, **kwargs: Any) -> str:
    """``json.dumps`` that writes a ``Decimal`` as a JSON number with its exact digits.

    A Decimal is first emitted as a quoted marker string carrying a fresh random token, then the quotes are
    stripped. A user string cannot forge a marker: the token is new for every call, and a call whose output
    holds the token more often than it wrote Decimals is redone with another token.
    """
    if "default" in kwargs:
        return json.dumps(value, **kwargs)
    while True:
        token = "\x00dec:" + secrets.token_hex(8) + ":"
        written = 0

        def default(item: Any) -> Any:
            nonlocal written
            if isinstance(item, Decimal):
                if not item.is_finite():
                    raise ValueError("a non-finite Decimal cannot be written as a JSON number")
                written += 1
                return token + format(item, "f")
            raise TypeError(f"Object of type {type(item).__name__} is not JSON serializable")

        text = json.dumps(value, default=default, **kwargs)
        tag = token[1:]  # the NUL is written as \\u0000 in the output
        if text.count(tag) == written:
            return re.sub(r'"\\u0000' + re.escape(tag) + r'([^"]*)"', r"\1", text)
