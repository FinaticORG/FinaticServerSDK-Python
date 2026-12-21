"""Compatibility alias: ``finatic_server`` is ``finatic_server_python.openapi``.

The generated OpenAPI client lives inside the one real package, ``finatic_server_python.openapi``. Code
written against the older ``finatic_server`` import path (``from finatic_server.models.x import X``,
``import finatic_server.api``) keeps working: every ``finatic_server[.sub]`` import resolves to the very same
module object as ``finatic_server_python.openapi[.sub]`` (no second copy, so classes and ``isinstance`` agree).
New code should import ``finatic_server_python`` (hand-written API) or ``finatic_server_python.openapi``.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys

_ALIAS = "finatic_server"
_TARGET = "finatic_server_python.openapi"


class _AliasFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Resolve ``finatic_server.<x>`` to the already-real ``finatic_server_python.openapi.<x>`` module."""

    def find_spec(self, fullname, path=None, target=None):  # type: ignore[no-untyped-def]
        if fullname != _ALIAS and not fullname.startswith(_ALIAS + "."):
            return None
        real = importlib.util.find_spec(_TARGET + fullname[len(_ALIAS) :])
        if real is None:
            return None
        return importlib.util.spec_from_loader(
            fullname, self, is_package=real.submodule_search_locations is not None
        )

    def create_module(self, spec):  # type: ignore[no-untyped-def]
        return importlib.import_module(_TARGET + spec.name[len(_ALIAS) :])

    def exec_module(self, module):  # type: ignore[no-untyped-def]
        return None


if not any(isinstance(finder, _AliasFinder) for finder in sys.meta_path):
    sys.meta_path.insert(0, _AliasFinder())

sys.modules[_ALIAS] = importlib.import_module(_TARGET)
