from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest


def _load_generator():
    script = Path(__file__).resolve().parents[2] / "scripts" / "verify_surface.py"
    spec = importlib.util.spec_from_file_location("verify_surface", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _configure_surface_guard(
    generator, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, artifact: dict
) -> tuple[Path, Path]:
    artifact_path = tmp_path / "artifact.json"
    artifact_path.write_text(json.dumps(artifact), encoding="utf-8")
    generated_root = tmp_path / "finatic_server_python"
    generated_root.mkdir(parents=True)
    shipped_root = tmp_path / "public-package"
    shipped_root.mkdir()
    monkeypatch.setattr(generator, "ARTIFACT", artifact_path)
    monkeypatch.setattr(generator, "GENERATED_ROOT", generated_root)
    monkeypatch.setattr(generator, "SHIPPED_PACKAGE_ROOTS", (shipped_root,))
    return generated_root, shipped_root


@pytest.mark.parametrize(
    "forbidden_path",
    ["/api/v1/session/mcp/bootstrap", "/api/v1/session/mcp/link-user"],
)
def test_public_surface_guard_rejects_mcp_path_family(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    forbidden_path: str,
) -> None:
    generator = _load_generator()
    _configure_surface_guard(
        generator,
        tmp_path,
        monkeypatch,
        {"paths": {forbidden_path: {"post": {}}}, "components": {"schemas": {}}},
    )

    with pytest.raises(RuntimeError, match="MCP bootstrap/link surface"):
        generator.verify_no_forbidden_mcp_public_surface()


def test_public_surface_guard_rejects_forbidden_operation_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    generator = _load_generator()
    _configure_surface_guard(
        generator,
        tmp_path,
        monkeypatch,
        {
            "paths": {
                "/api/v1/example": {"post": {"operationId": "link_user_to_mcp_session"}}
            },
            "components": {"schemas": {}},
        },
    )

    with pytest.raises(RuntimeError, match="operationId"):
        generator.verify_no_forbidden_mcp_public_surface()


def test_public_surface_guard_rejects_generated_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    generator = _load_generator()
    generated_root, _ = _configure_surface_guard(
        generator,
        tmp_path,
        monkeypatch,
        {"paths": {}, "components": {"schemas": {}}},
    )
    module = generated_root / "openapi/models/mcp_bootstrap_request.py"
    module.parent.mkdir(parents=True)
    module.write_text("class MCPBootstrapRequest: pass\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="mcp_bootstrap_request"):
        generator.verify_no_forbidden_mcp_public_surface()


def test_public_surface_guard_rejects_public_import_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    generator = _load_generator()
    _, shipped_root = _configure_surface_guard(
        generator,
        tmp_path,
        monkeypatch,
        {"paths": {}, "components": {"schemas": {}}},
    )
    public_import = shipped_root / "__init__.py"
    public_import.write_text(
        "from finatic_server_python.openapi.models.mcp_bootstrap_request import MCPBootstrapRequest\n",
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="public-package"):
        generator.verify_no_forbidden_mcp_public_surface()


@pytest.mark.parametrize("archive_kind", ["wheel", "sdist"])
def test_distribution_guard_rejects_forbidden_archive_member(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    archive_kind: str,
) -> None:
    generator = _load_generator()
    monkeypatch.setattr(generator, "DISTRIBUTION_ROOT", tmp_path)
    member_name = "finatic_server_python/openapi/models/link_user_to_mcp_session.py"
    content = b"class LinkUserToMCPSessionRequest: pass\n"
    if archive_kind == "wheel":
        archive = tmp_path / "package.whl"
        with zipfile.ZipFile(archive, "w") as package:
            package.writestr(member_name, content)
    else:
        archive = tmp_path / "package.tar.gz"
        with tarfile.open(archive, "w:gz") as package:
            info = tarfile.TarInfo(member_name)
            info.size = len(content)
            package.addfile(info, io.BytesIO(content))

    with pytest.raises(RuntimeError, match="built distributions"):
        generator.verify_built_distributions()


def test_credential_model_guard_rejects_generated_credential_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    generator = _load_generator()
    generated_root, _ = _configure_surface_guard(
        generator,
        tmp_path,
        monkeypatch,
        {"paths": {}, "components": {"schemas": {}}},
    )
    module = generated_root / "openapi/models/broker_connection_request.py"
    module.parent.mkdir(parents=True)
    module.write_text("class BrokerConnectionRequest: pass\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="broker_connection_request"):
        generator.verify_no_credential_models()


def test_generated_tree_matches_curated_operations() -> None:
    """Every generated API route is a curated sdk operation (and vice versa)."""
    import re

    root = Path(__file__).resolve().parents[2]
    curated = json.loads((root / "spec/curated/server.json").read_text("utf-8"))
    expected = {
        (method.upper(), re.sub(r"\{[^}]+\}", "{}", path))
        for path, item in curated["paths"].items()
        for method in item
        if method in {"get", "put", "post", "patch", "delete"}
    }
    found = set()
    for api in (root / "finatic_server_python/openapi/api").glob("*_api.py"):
        text = api.read_text("utf-8")
        for method, path in re.findall(
            r"method='(GET|PUT|POST|PATCH|DELETE)',\s*resource_path='(/api/v1/[^']+)'",
            text,
        ):
            found.add((method, re.sub(r"\{[^}]+\}", "{}", path)))
    assert found == expected
