"""Unit tests for generated SDK utils (coverage-focused)."""

from __future__ import annotations

from enum import Enum

import pytest
from pydantic import BaseModel, Field

from finatic_server_python.config import SdkConfig
from finatic_server_python.utils import (
    enum_coercion,
    plain_object,
    validation,
)
from finatic_server_python.helpers import portal as url_utils
from finatic_server_python.helpers.errors import ValidationError as SdkValidationError


class _SampleEnum(str, Enum):
    OPEN = "open"
    CLOSED = "closed"


def test_append_theme_and_broker_urls() -> None:
    assert (
        url_utils.append_theme_to_url("https://example.com", None)
        == "https://example.com"
    )
    out = url_utils.append_theme_to_url("https://example.com/path", "dark")
    assert "theme=dark" in out
    out2 = url_utils.append_theme_to_url(
        "https://example.com",
        {"preset": "solarized"},
    )
    assert "theme=solarized" in out2
    out3 = url_utils.append_theme_to_url(
        "https://example.com",
        {"custom": {"a": 1}},
    )
    assert "theme=custom" in out3 and "themeObject=" in out3
    # urlparse is permissive; ensure we still get a string with theme applied.
    odd = url_utils.append_theme_to_url("not-a-valid-scheme", "x")
    assert isinstance(odd, str) and "theme=" in odd

    brokers = url_utils.append_broker_filter_to_url(
        "https://example.com",
        ["alpaca"],
    )
    assert "brokers=" in brokers
    assert (
        url_utils.append_kind_to_url("https://example.com", "broker")
        != "https://example.com"
    )
    caps = url_utils.append_asset_types_to_url(
        "https://example.com",
        ["equity", "crypto"],
    )
    assert "asset_classes=equity%2Ccrypto" in caps
    assert "&capabilities=" not in caps and "?capabilities=" not in caps
    staged = url_utils.append_stage_to_url("https://example.com", ["production"])
    assert "stage=" in staged


def test_coerce_enum_value() -> None:
    assert enum_coercion.coerce_enum_value(None, _SampleEnum, "s") is None
    assert (
        enum_coercion.coerce_enum_value(_SampleEnum.OPEN, _SampleEnum, "s")
        == _SampleEnum.OPEN
    )
    assert enum_coercion.coerce_enum_value("OPEN", _SampleEnum, "s") == _SampleEnum.OPEN
    assert enum_coercion.coerce_enum_value("open", _SampleEnum, "s") == _SampleEnum.OPEN
    with pytest.raises(ValueError):
        enum_coercion.coerce_enum_value("nope", _SampleEnum, "status")


def test_convert_to_plain_object() -> None:
    assert plain_object.convert_to_plain_object(None) is None
    assert plain_object.convert_to_plain_object([1, {"a": 2}]) == [1, {"a": 2}]
    assert plain_object.convert_to_plain_object(_SampleEnum.CLOSED) == "closed"

    class _M(BaseModel):
        x: int = Field(default=1)

    dumped = plain_object.convert_to_plain_object(_M(x=2))
    assert dumped == {"x": 2}

    union_like = {
        "actual_instance": {"k": "v"},
        "any_of_schemas": True,
    }
    assert plain_object.convert_to_plain_object(union_like) == {"k": "v"}


def test_validate_params_paths() -> None:
    class _P(BaseModel):
        name: str

    cfg_off = SdkConfig(validation_enabled=False)
    out = validation.validate_params(_P, {"name": "a"}, cfg_off)
    assert out.name == "a"

    cfg_on = SdkConfig(validation_enabled=True, validation_strict=False)
    out_ok = validation.validate_params(_P, {"name": "ok"}, cfg_on)
    assert out_ok.name == "ok"

    cfg_strict = SdkConfig(validation_enabled=True, validation_strict=True)
    with pytest.raises(SdkValidationError):
        validation.validate_params(_P, {"name": 123}, cfg_strict)  # type: ignore[arg-type]


def test_asset_filters_serialize_to_distinct_wire_params() -> None:
    from urllib.parse import parse_qs, urlparse

    def q(url: str) -> dict[str, list[str]]:
        return parse_qs(urlparse(url).query)

    base = "https://example.com/p?mode=dark"
    legacy = q(url_utils.append_asset_types_to_url(base, ["equity"]))
    assert legacy == {"mode": ["dark"], "asset_classes": ["equity"]}

    canonical = q(url_utils.append_asset_types_to_url(base, asset_classes=["crypto"]))
    assert canonical["asset_classes"] == ["crypto"]

    both = q(
        url_utils.append_asset_types_to_url(
            base, ["equity", "crypto"], asset_classes=["crypto", "options"]
        )
    )
    assert both["asset_classes"] == ["crypto,options,equity"]

    func = q(url_utils.append_asset_types_to_url(base, capabilities=["trading"]))
    assert func["functional_capabilities"] == ["trading"]
    assert "asset_classes" not in func and "capabilities" not in func

    mixed = q(
        url_utils.append_asset_types_to_url(base, ["equity"], capabilities=["trading"])
    )
    assert mixed["asset_classes"] == ["equity"]
    assert mixed["functional_capabilities"] == ["trading"]

    assert url_utils.append_asset_types_to_url(base, [], [], []) == base
    assert url_utils.append_asset_types_to_url(base, [" "], None, [""]) == base
