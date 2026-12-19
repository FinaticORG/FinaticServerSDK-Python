#!/usr/bin/env python3
"""Regenerate and verify the curated account OpenAPI client surface."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = ROOT / "artifacts/openapi/finaticapi-v1.json"
PROVENANCE = ROOT / "artifacts/openapi/finaticapi-v1.provenance.json"
MANIFEST = ROOT / "scripts/openapi-account-manifest.txt"
COMPLETE_MANIFEST = ROOT / "scripts/openapi-generated-tree-manifest.json"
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

IMPORT_RE = re.compile(
    r"^from finatic_server(?:(\.models|\.api))?\.([a-z0-9_]+) import ",
    re.MULTILINE,
)
PUBLIC_MODEL_RE = re.compile(
    r"^from finatic_server\.models\.([a-z0-9_]+) import ", re.MULTILINE
)

SUPPORTING_FILES = {
    PACKAGE_ROOT / "api_client.py",
    PACKAGE_ROOT / "api_response.py",
    PACKAGE_ROOT / "configuration.py",
    PACKAGE_ROOT / "exceptions.py",
    PACKAGE_ROOT / "rest.py",
}

# These schemas are not reachable from the curated Accounts/public FDX import
# closure, but retained legacy generated models import them.  Keep them pinned
# to and byte-compared with the current artifact instead of misclassifying new
# files as part of the legacy snapshot.
CURRENT_ARTIFACT_COMPATIBILITY_FILES = {
    PACKAGE_ROOT / "models/broker_data_option_type_enum.py",
    PACKAGE_ROOT / "models/broker_data_order_side_enum.py",
    PACKAGE_ROOT / "models/broker_data_order_status_enum.py",
}

# Legacy snapshot files edited on purpose to remove public surface that must not
# reach API clients (credential-accepting routes moved to the portal-only
# audience). They are checksummed in the manifest but exempt from the
# byte-equality check against the pinned legacy snapshot.
PATCHED_LEGACY_FILES = {PACKAGE_ROOT / "api/owner_portal_api.py"}

LEGACY_PROVENANCE = "origin/develop@4451280121ebd9e29d0bd88e1adeadfad509a8d4"
LEGACY_REVISION = "4451280121ebd9e29d0bd88e1adeadfad509a8d4"


def normalize_generated(content: bytes) -> bytes:
    """Apply the repository's deterministic whitespace curation."""
    text = content.decode("utf-8")
    lines = [line.rstrip(" \t") for line in text.splitlines()]
    return ("\n".join(lines).rstrip("\n") + "\n").encode("utf-8")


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
        COMPLETE_MANIFEST,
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
            if member_name.endswith("artifacts/openapi/finaticapi-v1.json"):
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


def generate_clean(output: Path) -> None:
    generator_args = [
        "generate",
        "-g",
        "python",
        "--library",
        "asyncio",
        "--additional-properties",
        (
            "packageName=finatic_server,projectName=finatic-server-python,"
            "packageVersion=0.1.0,generateSourceCodeOnly=true"
        ),
        "--global-property",
        (
            "apis=accounts,models,supportingFiles,apiDocs=false,modelDocs=false,"
            "apiTests=false,modelTests=false"
        ),
        "--inline-schema-name-mappings",
        "Notional=Notional2,Timeinforce=Timeinforce1",
    ]
    if shutil.which("docker") and not os.environ.get("FINATIC_OPENAPI_USE_NPX"):
        # Docker needs no local Java; the image tag is the pinned generator version.
        command = [
            "docker",
            "run",
            "--rm",
            "-u",
            f"{os.getuid()}:{os.getgid()}",
            "-v",
            f"{ROOT}:/work:ro",
            "-v",
            f"{output}:/out",
            f"openapitools/openapi-generator-cli:v{GENERATOR_VERSION}",
            *generator_args,
            "-i",
            f"/work/{ARTIFACT.relative_to(ROOT).as_posix()}",
            "-o",
            "/out",
        ]
    else:
        command = [
            "npx",
            "--yes",
            "@openapitools/openapi-generator-cli",
            *generator_args,
            "-i",
            str(ARTIFACT.relative_to(ROOT)),
            "-o",
            str(output),
        ]
    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        details = "\n".join((result.stdout + result.stderr).splitlines()[-80:])
        raise RuntimeError(f"OpenAPI generation failed:\n{details}")


def import_path(group: str | None, module: str) -> Path:
    if group == ".models":
        return PACKAGE_ROOT / "models" / f"{module}.py"
    if group == ".api":
        return PACKAGE_ROOT / "api" / f"{module}.py"
    return PACKAGE_ROOT / f"{module}.py"


def managed_files(output: Path) -> set[Path]:
    public_types = (ROOT / "src/finatic_fdx_types.py").read_text(encoding="utf-8")
    seeds = {
        PACKAGE_ROOT / "api/accounts_api.py",
        *SUPPORTING_FILES,
        *CURRENT_ARTIFACT_COMPATIBILITY_FILES,
        *(
            PACKAGE_ROOT / "models" / f"{module}.py"
            for module in PUBLIC_MODEL_RE.findall(public_types)
        ),
    }

    managed: set[Path] = set()
    queue = deque(sorted(seeds))
    while queue:
        relative = queue.popleft()
        if relative in managed:
            continue
        source = output / relative
        if not source.is_file():
            raise RuntimeError(f"generator did not emit required file: {relative}")
        managed.add(relative)
        content = source.read_text(encoding="utf-8")
        for group, module in IMPORT_RE.findall(content):
            dependency = import_path(group or None, module)
            if dependency not in managed:
                queue.append(dependency)
    return managed


def manifest_files() -> set[Path]:
    return {
        Path(line.strip()).relative_to("src/openapi")
        for line in MANIFEST.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def show_manifest(files: set[Path]) -> None:
    for relative in sorted(files):
        print((Path("src/openapi") / relative).as_posix())


def verify_manifest(actual: set[Path], expected: set[Path]) -> bool:
    if actual == expected:
        return True
    print("Curated generated file manifest is stale.", file=sys.stderr)
    for missing in sorted(actual - expected):
        print(f"  add: src/openapi/{missing}", file=sys.stderr)
    for extra in sorted(expected - actual):
        print(f"  remove: src/openapi/{extra}", file=sys.stderr)
    return False


def synchronize(output: Path, files: set[Path], write: bool) -> bool:
    clean = True
    for relative in sorted(files):
        generated = normalize_generated((output / relative).read_bytes())
        committed_path = GENERATED_ROOT / relative
        committed = committed_path.read_bytes() if committed_path.exists() else b""
        if committed == generated:
            continue
        clean = False
        if write:
            committed_path.parent.mkdir(parents=True, exist_ok=True)
            committed_path.write_bytes(generated)
            print(f"updated {committed_path.relative_to(ROOT)}")
            continue
        print(f"generated drift: {committed_path.relative_to(ROOT)}", file=sys.stderr)
        before = committed.decode("utf-8", errors="replace").splitlines()
        after = generated.decode("utf-8", errors="replace").splitlines()
        for line in list(
            difflib.unified_diff(
                before, after, fromfile="committed", tofile="generated"
            )
        )[:40]:
            print(line, file=sys.stderr)
    return clean or write


def committed_generated_files() -> set[Path]:
    package = GENERATED_ROOT / PACKAGE_ROOT
    return {
        path.relative_to(GENERATED_ROOT)
        for path in package.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.suffix not in {".pyc", ".pyo"}
    }


def legacy_snapshot_content(relative: Path) -> bytes | None:
    """Read a generated file from the pinned legacy Git tree, if it exists."""
    repository_path = (Path("src/openapi") / relative).as_posix()
    result = subprocess.run(
        ["git", "show", f"{LEGACY_REVISION}:{repository_path}"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    if result.returncode == 0:
        return result.stdout
    return None


def prune_superseded_generated(current_files: set[Path]) -> None:
    """Delete generated files the current artifact no longer produces.

    Only files the committed complete manifest already records as
    ``current_artifact`` are removed: the generator emitted them for an earlier
    artifact (for example numeric-suffix inline-schema models such as
    ``commission1.py`` that disappear when a schema changes shape) and nothing
    emits them now.  Legacy-snapshot files and any file the manifest has never
    seen are left alone, so ``write_complete_manifest`` still rejects them.
    """
    payload = json.loads(COMPLETE_MANIFEST.read_text(encoding="utf-8"))
    previously_current = {
        Path(item["path"])
        for item in payload.get("files", [])
        if item.get("provenance") == "current_artifact"
    }
    for relative in sorted(
        (committed_generated_files() & previously_current) - current_files
    ):
        (GENERATED_ROOT / relative).unlink()
        print(f"removed {(GENERATED_ROOT / relative).relative_to(ROOT)}")


def write_complete_manifest(current_files: set[Path]) -> None:
    files = []
    for relative in sorted(committed_generated_files()):
        content = (GENERATED_ROOT / relative).read_bytes()
        provenance = "current_artifact"
        if relative in PATCHED_LEGACY_FILES:
            provenance = "legacy_snapshot_patched"
        elif relative not in current_files:
            legacy_content = legacy_snapshot_content(relative)
            if legacy_content is None:
                raise RuntimeError(
                    "generated file is neither current-artifact managed nor present "
                    f"in {LEGACY_PROVENANCE}: src/openapi/{relative}"
                )
            if content != legacy_content:
                raise RuntimeError(
                    "legacy generated file differs from its pinned snapshot: "
                    f"src/openapi/{relative}"
                )
            provenance = "legacy_snapshot"
        files.append(
            {
                "path": relative.as_posix(),
                "provenance": provenance,
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    payload = {
        "version": 1,
        "current_artifact": json.loads(PROVENANCE.read_text(encoding="utf-8")),
        "legacy_snapshot": LEGACY_PROVENANCE,
        "files": files,
    }
    COMPLETE_MANIFEST.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"updated {COMPLETE_MANIFEST.relative_to(ROOT)}")


def verify_complete_manifest(current_files: set[Path]) -> bool:
    payload = json.loads(COMPLETE_MANIFEST.read_text(encoding="utf-8"))
    entries = {Path(item["path"]): item for item in payload["files"]}
    committed = committed_generated_files()
    clean = True
    if payload.get("legacy_snapshot") != LEGACY_PROVENANCE:
        clean = False
        print("Complete manifest legacy provenance is stale.", file=sys.stderr)
    if payload.get("current_artifact") != json.loads(
        PROVENANCE.read_text(encoding="utf-8")
    ):
        clean = False
        print(
            "Complete manifest current-artifact provenance is stale.", file=sys.stderr
        )
    if committed != set(entries):
        clean = False
        print("Complete generated-tree file manifest is stale.", file=sys.stderr)
        for missing in sorted(committed - set(entries)):
            print(f"  add: src/openapi/{missing}", file=sys.stderr)
        for extra in sorted(set(entries) - committed):
            print(f"  remove: src/openapi/{extra}", file=sys.stderr)
    manifest_current = {
        path
        for path, item in entries.items()
        if item["provenance"] == "current_artifact"
    }
    if manifest_current != current_files:
        clean = False
        print(
            "Complete manifest current-artifact classification is stale.",
            file=sys.stderr,
        )
    unknown_provenance = {
        path
        for path, item in entries.items()
        if item.get("provenance")
        not in {"current_artifact", "legacy_snapshot", "legacy_snapshot_patched"}
    }
    for relative in sorted(unknown_provenance):
        clean = False
        print(f"unknown generated provenance: src/openapi/{relative}", file=sys.stderr)
    for relative in sorted(committed & set(entries)):
        digest = hashlib.sha256((GENERATED_ROOT / relative).read_bytes()).hexdigest()
        if digest != entries[relative]["sha256"]:
            clean = False
            print(f"generated tree drift: src/openapi/{relative}", file=sys.stderr)
        if entries[relative].get("provenance") != "legacy_snapshot":
            continue
        legacy_content = legacy_snapshot_content(relative)
        if legacy_content is None:
            clean = False
            print(
                "legacy provenance path missing from pinned snapshot: "
                f"src/openapi/{relative}",
                file=sys.stderr,
            )
            continue
        legacy_digest = hashlib.sha256(legacy_content).hexdigest()
        if legacy_digest != entries[relative]["sha256"]:
            clean = False
            print(
                f"legacy provenance digest mismatch: src/openapi/{relative}",
                file=sys.stderr,
            )
    return clean


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="replace managed files")
    mode.add_argument(
        "--print-manifest",
        action="store_true",
        help="print the generated transitive file manifest",
    )
    mode.add_argument(
        "--write-complete-manifest",
        action="store_true",
        help="record checksums and provenance for the complete committed generated tree",
    )
    mode.add_argument(
        "--verify-distributions",
        action="store_true",
        help="scan built wheel and sdist contents for forbidden MCP public surface",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        verify_inputs()
        if args.verify_distributions:
            verify_no_forbidden_mcp_public_surface()
            verify_built_distributions()
            print("Built distributions contain no MCP bootstrap/link surface.")
            return 0
        with tempfile.TemporaryDirectory(prefix="finatic-openapi-") as temporary:
            output = Path(temporary)
            generate_clean(output)
            actual = managed_files(output)
            if args.print_manifest:
                show_manifest(actual)
                return 0
            if args.write_complete_manifest:
                write_complete_manifest(actual)
                verify_no_forbidden_mcp_public_surface()
                return 0
            expected = manifest_files()
            if not verify_manifest(actual, expected):
                return 1
            if not synchronize(output, actual, args.write):
                return 1
            if args.write:
                prune_superseded_generated(actual)
                write_complete_manifest(actual)
            verify_no_forbidden_mcp_public_surface()
            if not verify_complete_manifest(actual):
                return 1
            typed_dict_check = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts/generate_fdx_typeddicts.py"),
                    "--check",
                ],
                cwd=ROOT,
                check=False,
            )
            if typed_dict_check.returncode != 0:
                return 1
    except (KeyError, OSError, RuntimeError, ValueError) as error:
        print(f"OpenAPI generation check failed: {error}", file=sys.stderr)
        return 1
    print("OpenAPI generated account surface is reproducible.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
