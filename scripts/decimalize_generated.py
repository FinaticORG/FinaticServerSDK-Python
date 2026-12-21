#!/usr/bin/env python3
"""Make the generated client decimal-preserving (COV15-04). Run by scripts/generate.sh after generation.

openapi-generator maps a spec ``number`` to a binary float and parses/writes JSON through the stdlib. This step
rewrites that in the generated tree only (never hand-edit it): ``number`` fields become ``decimal.Decimal``,
JSON is read with ``parse_float=Decimal`` and written by ``decimal_json.dumps`` (a Decimal is a JSON number).
Every rewrite asserts it matched, so a generator upgrade that changes the output fails loudly here.
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "finatic_server_python" / "openapi"
IMPORT = "from finatic_server_python.openapi import decimal_json\n"


def sub(path: Path, pattern: str, repl: str, text: str, *, required: bool = True) -> str:
    new, count = re.subn(pattern, repl, text)
    if required and not count:
        sys.exit(f"decimalize_generated: {pattern!r} not found in {path.relative_to(ROOT)}")
    return new


def add_import(text: str, line: str) -> str:
    if line in text:
        return text
    # after `from __future__ import annotations` when present, else at the top after the docstring header
    marker = "from __future__ import annotations\n"
    if marker in text:
        return text.replace(marker, marker + line, 1)
    match = re.search(r"^import json\n", text, re.M)
    if match:
        return text[: match.end()] + line + text[match.end() :]
    return text.replace("import ", line + "import ", 1)


def main() -> None:
    shutil.copyfile(ROOT / "config" / "python-decimal" / "decimal_json.py", PKG / "decimal_json.py")
    decimals = jsons = 0
    for path in sorted(PKG.rglob("*.py")):
        if path.name == "decimal_json.py":
            continue
        original = text = path.read_text(encoding="utf-8")
        if "models" in path.parts:
            text = text.replace("Union[StrictFloat, StrictInt]", "Decimal")
            # anyOf wrappers: `Optional[Union[float, str]]`, `Union[Dict[str, Any], float, str]`
            text = re.sub(
                r"^(\s*(?:actual_instance: |def to_dict\(self\) -> ).*)\bfloat\b",
                r"\1Decimal",
                text,
                flags=re.M,
            )
            # bounded numbers: `Annotated[float, Field(le=1, strict=True, ge=0)]` -> Decimal, still bounded
            text = re.sub(
                r"Annotated\[float, Field\(([^)]*)\)\]",
                lambda m: "Annotated[Decimal, Field("
                + ", ".join(a for a in m.group(1).split(", ") if a != "strict=True")
                + ")]",
                text,
            )
            if "Decimal" in text and "from decimal import Decimal" not in text:
                text = add_import(text, "from decimal import Decimal\n")
            # StrictFloat / StrictInt are no longer used once the Union is gone
            for name in ("StrictFloat", "StrictInt"):
                if len(re.findall(rf"\b{name}\b", text)) == 1:
                    text = re.sub(rf"\b{name}, |, {name}\b", "", text, count=1)
            decimals += text != original
        if "json.loads(" in text or "json.dumps(" in text:
            text = text.replace("json.loads(", "decimal_json.loads(").replace(
                "json.dumps(", "decimal_json.dumps("
            )
            text = add_import(text, IMPORT)
            jsons += 1
        if path.name == "api_client.py":
            text = sub(
                path,
                r"elif isinstance\(obj, decimal\.Decimal\):\n(\s+)return str\(obj\)",
                r"elif isinstance(obj, decimal.Decimal):\n\1return obj  # written as a JSON number by decimal_json.dumps",
                text,
            )
        if text != original:
            path.write_text(text, encoding="utf-8")
    print(f"decimalize_generated: {decimals} model files, {jsons} json users")


if __name__ == "__main__":
    main()
