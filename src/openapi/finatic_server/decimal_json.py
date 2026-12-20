"""Decimal-preserving JSON for the generated client (COV15-04; FinaticORG/.github sdk-conformance/decimal-rule.md).

Money, price, quantity, balance, fee and rate values never pass through a binary float. Parsing keeps every JSON
fraction as a ``decimal.Decimal``; writing emits a ``Decimal`` as its exact digits, as a JSON number.
A native ``float`` in a body is written as its shortest round-trip digits (decimal rule, Floats).
Copied into the generated package by ``scripts/decimalize_generated.py``; do not edit the copy.
"""

from __future__ import annotations

import json
import math
import re
import secrets
from decimal import Decimal
from typing import Any


def loads(text: str | bytes | bytearray, **kwargs: Any) -> Any:
    """``json.loads`` with every fractional or exponent number parsed as a ``Decimal``."""
    kwargs.setdefault("parse_float", Decimal)
    return json.loads(text, **kwargs)


def decimal_from_float(value: float) -> Decimal:
    """A native float as its shortest round-trip decimal (``0.1`` -> ``Decimal("0.1")``), never its binary expansion."""
    if not math.isfinite(value):
        raise ValueError("a non-finite float cannot be written as a JSON number")
    d = Decimal(repr(value))
    return Decimal(0) if d == 0 else d.normalize()


def _floats_to_decimals(value: Any) -> Any:
    """Order inputs may carry a native float for compatibility; convert it by the shortest round-trip rule."""
    if isinstance(value, float):
        return decimal_from_float(value)
    if isinstance(value, dict):
        return {k: _floats_to_decimals(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_floats_to_decimals(v) for v in value]
    return value


def dumps(value: Any, **kwargs: Any) -> str:
    """``json.dumps`` that writes a ``Decimal`` as a JSON number with its exact digits.

    A Decimal is first emitted as a quoted marker string carrying a fresh random token, then the quotes are
    stripped. A user string cannot forge a marker: the token is new for every call, and a call whose output
    holds the token more often than it wrote Decimals is redone with another token.
    """
    if "default" in kwargs:
        return json.dumps(value, **kwargs)
    value = _floats_to_decimals(value)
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
