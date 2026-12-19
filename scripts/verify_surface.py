#!/usr/bin/env python3
"""Verify the shipped SDK surface: no MCP bootstrap/link routes and no broker-credential models.

Generation itself is scripts/generate.sh (curate_spec.py + openapi-generator); the
curated spec is checked by scripts/tooling.sh check_drift.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = ROOT / "spec/finaticapi-v1.json"
PROVENANCE = ROOT / "spec/finaticapi-v1.provenance.json"
CURATED = ROOT / "spec/curated/server.json"
GENERATED_ROOT = ROOT / "src/openapi"
DISTRIBUTION_ROOT = ROOT / "dist"
PACKAGE_ROOT = Path("finatic_server")
GENERATOR_VERSION = "7.18.0"
FORBIDDEN_MCP_PATH_PREFIX = "/api/v1/session/mcp"
FORBIDDEN_MCP_PUBLIC_MARKERS = (
    b"mcpbootstrap",
    b"linkusertomcpsession",
)
SHIPPED_PACKAGE_ROOTS = (
    ROOT / "finatic_server",
    ROOT / "finatic_server_python",
    ROOT / "src",
)


def verify_inputs() -> None:
    provenance = json.loads(PROVENANCE.read_text(encoding="utf-8"))
    artifact_hash = hashlib.sha256(ARTIFACT.read_bytes()).hexdigest()
    if artifact_hash != provenance["sha256"]:
        raise RuntimeError(
            "OpenAPI artifact does not match its pinned provenance: "
            f"expected {provenance['sha256']}, got {artifact_hash}"
        )

    tools = json.loads((ROOT / "openapitools.json").read_text(encoding="utf-8"))
    actual_version = tools["generator-cli"]["version"]
    if actual_version != GENERATOR_VERSION:
        raise RuntimeError(
            f"expected OpenAPI Generator {GENERATOR_VERSION}, got {actual_version}"
        )


def normalized_surface(name: str | bytes, content: bytes = b"") -> bytes:
    if isinstance(name, str):
        name = name.encode()
    return re.sub(rb"[^a-z0-9]", b"", name.lower() + content.lower())


def contains_forbidden_mcp_marker(name: str | bytes, content: bytes = b"") -> bool:
    surface = normalized_surface(name, content)
    return any(marker in surface for marker in FORBIDDEN_MCP_PUBLIC_MARKERS)


def display_path(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def shipped_package_files() -> set[Path]:
    return {
        path
        for package_root in SHIPPED_PACKAGE_ROOTS
        if package_root.is_dir()
        for path in package_root.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix not in {".pyc", ".pyo"}
    }


def artifact_surface_violations(artifact: dict, label: str) -> list[str]:
    violations: list[str] = []
    for path, path_item in artifact.get("paths", {}).items():
        normalized_path = path.rstrip("/")
        if normalized_path == FORBIDDEN_MCP_PATH_PREFIX or normalized_path.startswith(
            f"{FORBIDDEN_MCP_PATH_PREFIX}/"
        ):
            violations.append(f"{label}:{path}")
        if not isinstance(path_item, dict):
            continue
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            operation_id = operation.get("operationId")
            if isinstance(operation_id, str) and contains_forbidden_mcp_marker(
                operation_id
            ):
                violations.append(f"{label}:operationId={operation_id}")

    for schema_name in artifact.get("components", {}).get("schemas", {}):
        if contains_forbidden_mcp_marker(schema_name):
            violations.append(f"{label}:schema={schema_name}")
    return violations


def verify_no_forbidden_mcp_public_surface() -> None:
    artifact = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    violations = artifact_surface_violations(artifact, display_path(ARTIFACT))

    candidates = {
        *(GENERATED_ROOT / relative for relative in committed_generated_files()),
        *shipped_package_files(),
    }
    for path in sorted(candidates):
        if contains_forbidden_mcp_marker(display_path(path), path.read_bytes()):
            violations.append(display_path(path))
    if violations:
        raise RuntimeError(
            "MCP bootstrap/link surface must not be shipped in the public SDK: "
            + ", ".join(violations)
        )


def distribution_members(archive: Path) -> list[tuple[str, bytes]]:
    if archive.suffix == ".whl":
        with zipfile.ZipFile(archive) as package:
            return [
                (member.filename, package.read(member))
                for member in package.infolist()
                if not member.is_dir()
            ]
    if archive.name.endswith(".tar.gz"):
        with tarfile.open(archive, "r:gz") as package:
            members = []
            for member in package.getmembers():
                if not member.isfile():
                    continue
                extracted = package.extractfile(member)
                if extracted is not None:
                    members.append((member.name, extracted.read()))
            return members
    return []


def is_shipped_archive_member(member_name: str) -> bool:
    parts = Path(member_name).parts
    if not parts:
        return False
    if parts[0].startswith("finatic_server_python-"):
        parts = parts[1:]
    return bool(parts) and parts[0] in {
        "finatic_server",
        "finatic_server_python",
        "src",
    }


def verify_built_distributions() -> None:
    archives = sorted(
        [*DISTRIBUTION_ROOT.glob("*.whl"), *DISTRIBUTION_ROOT.glob("*.tar.gz")]
    )
    if not archives:
        raise RuntimeError(f"no built distributions found in {DISTRIBUTION_ROOT}")

    violations = []
    for archive in archives:
        for member_name, content in distribution_members(archive):
            if contains_forbidden_mcp_marker(member_name):
                violations.append(f"{archive.name}:{member_name}")
                continue
            if member_name.endswith("spec/finaticapi-v1.json"):
                artifact = json.loads(content.decode("utf-8"))
                violations.extend(
                    artifact_surface_violations(
                        artifact, f"{archive.name}:{member_name}"
                    )
                )
                continue
            if not is_shipped_archive_member(member_name):
                continue
            if contains_forbidden_mcp_marker(member_name, content):
                violations.append(f"{archive.name}:{member_name}")
    if violations:
        raise RuntimeError(
            "MCP bootstrap/link surface found in built distributions: "
            + ", ".join(violations)
        )


def committed_generated_files() -> set[Path]:
    package = GENERATED_ROOT / PACKAGE_ROOT
    return {
        path.relative_to(GENERATED_ROOT)
        for path in package.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix not in {".pyc", ".pyo"}
    }


CREDENTIAL_MODULE_RE = re.compile(r"credential|broker_connection_request|hosted_mt")


def verify_no_credential_models() -> None:
    bad = [
        display_path(GENERATED_ROOT / relative)
        for relative in committed_generated_files()
        if CREDENTIAL_MODULE_RE.search(relative.name)
    ]
    if bad:
        raise RuntimeError(
            "broker-credential models must not be shipped in the public SDK: "
            + ", ".join(sorted(bad))
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify-distributions",
        action="store_true",
        help="scan built wheel and sdist contents for forbidden MCP public surface",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        verify_inputs()
        verify_no_forbidden_mcp_public_surface()
        verify_no_credential_models()
        if args.verify_distributions:
            verify_built_distributions()
            print("Built distributions contain no MCP bootstrap/link surface.")
            return 0
    except (KeyError, OSError, RuntimeError, ValueError) as error:
        print(f"SDK surface check failed: {error}", file=sys.stderr)
        return 1
    print("SDK surface check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
