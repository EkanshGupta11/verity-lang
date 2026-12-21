"""Source-level resolution for explicitly declared Python imports.

A Python import is never treated as verified. The manifest is a caller-supplied
interface assumption; loading the module executes external Python code.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from verity.frontend.ast import ASTNode, module_from_ast
from verity.frontend.semantic import SemanticResult, analyze_ast
from verity.interop import InteropError, InteropManifest, PythonModule, load_python_module


class PythonImportResolutionError(ValueError):
    """A source import cannot be bound to its declared Python interface."""


def read_interop_manifest(path: str | Path) -> InteropManifest:
    """Read and validate a strict JSON Python interop manifest."""
    manifest_path = Path(path)
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PythonImportResolutionError(
            f"cannot read Python interop manifest {manifest_path}: {exc}"
        ) from exc
    try:
        return InteropManifest.from_data(data)
    except InteropError as exc:
        raise PythonImportResolutionError(
            f"invalid Python interop manifest {manifest_path}: {exc}"
        ) from exc


@dataclass(frozen=True, slots=True)
class PythonImportEnvironment:
    """Resolved aliases, manifests and runtime modules for one Verity source unit."""

    manifests: Mapping[str, InteropManifest]
    modules: Mapping[str, PythonModule]

    @classmethod
    def resolve(
        cls,
        root: ASTNode,
        manifest_paths: Mapping[str, str | Path],
        *,
        check_dependencies: bool = True,
    ) -> "PythonImportEnvironment":
        unit = module_from_ast(root)
        imports = {
            imported.alias or imported.module_path[-1]: imported
            for imported in unit.imports
        }
        if len(imports) != len(unit.imports):
            raise PythonImportResolutionError("duplicate Python import aliases")
        if set(manifest_paths) != set(imports):
            missing = sorted(set(imports) - set(manifest_paths))
            extra = sorted(set(manifest_paths) - set(imports))
            details = []
            if missing:
                details.append("missing manifests for " + ", ".join(missing))
            if extra:
                details.append("manifests supplied for undeclared aliases " + ", ".join(extra))
            raise PythonImportResolutionError("; ".join(details))
        manifests: dict[str, InteropManifest] = {}
        modules: dict[str, PythonModule] = {}
        for alias, imported in imports.items():
            manifest = read_interop_manifest(manifest_paths[alias])
            source_module = ".".join(imported.module_path)
            if manifest.module != source_module:
                raise PythonImportResolutionError(
                    f"import '{source_module}' as '{alias}' does not match "
                    f"manifest module '{manifest.module}'"
                )
            manifests[alias] = manifest
            modules[alias] = load_python_module(
                manifest, check_dependencies=check_dependencies
            )
        return cls(manifests, modules)

    def analyze(self, root: ASTNode) -> SemanticResult:
        """Type-check this source unit against the imported manifest contracts."""
        return analyze_ast(root, external_modules=dict(self.manifests))

    def call(self, qualified_name: str, *args: object, **kwargs: object) -> object:
        """Dispatch one alias.function call through its declared runtime contract."""
        if "." not in qualified_name:
            raise PythonImportResolutionError(
                "foreign calls must use an explicit alias.function target"
            )
        alias, function_name = qualified_name.split(".", 1)
        if "." in function_name or not function_name.isidentifier():
            raise PythonImportResolutionError("foreign call target must be alias.function")
        try:
            module = self.modules[alias]
        except KeyError as exc:
            raise PythonImportResolutionError(
                f"unknown Python import alias '{alias}'"
            ) from exc
        return module.call(function_name, *args, **kwargs)
