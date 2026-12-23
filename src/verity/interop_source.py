"""Source-level resolution for explicitly declared Python imports.

A Python import is never treated as verified. The manifest is a caller-supplied
interface assumption; loading the module executes external Python code.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from verity.frontend.ast import ASTNode, module_from_ast
from verity.frontend.semantic import SemanticResult, analyze_ast
from verity.interop import (
    ExternalErr,
    ExternalOk,
    InteropError,
    InteropManifest,
    PythonModule,
    load_python_module,
)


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
    ) -> PythonImportEnvironment:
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

    def lower(self, root: ASTNode):
        """Lower source imports and foreign calls into typed executable IR v0.3."""
        from verity.ir_v03_lowering import lower_ast_v03

        result = self.analyze(root)
        if result.diagnostics:
            first = result.diagnostics[0]
            raise PythonImportResolutionError(f"{first.code}: {first.message}")
        return lower_ast_v03(root, external_modules=dict(self.manifests))

    def generate(self, root: ASTNode):
        """Generate Python while retaining external calls as runtime bindings."""
        from verity.backend_v03 import generate_python_v03

        return generate_python_v03(self.lower(root))

    def execution_globals(self) -> dict[str, object]:
        """Return only the explicit runtime bindings required by generated code."""
        return {"__verity_externals": dict(self.modules)}

    def execute(self, root: ASTNode) -> dict[str, object]:
        """Compile and execute with resolved FFI bindings; generated code stays UNVERIFIED."""
        generated = self.generate(root)
        namespace = self.execution_globals()
        exec(compile(generated.code, "<verity-generated>", "exec"), namespace)  # noqa: S102
        namespace["__verity_manifest"] = generated.manifest
        return namespace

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

    def call_result(
        self, qualified_name: str, *args: object, **kwargs: object
    ) -> ExternalOk | ExternalErr:
        """Invoke a declared source import and convert only declared exceptions.

        Argument/return boundary failures and undeclared exceptions continue to
        raise. This is an explicit source-import runtime API; it does not claim
        that ordinary source calls are implicitly exception-safe.
        """
        alias, function_name = self._split_external_target(qualified_name)
        try:
            function = self.modules[alias].functions[function_name]
        except KeyError as exc:
            raise PythonImportResolutionError(
                f"unknown or undeclared Python function '{qualified_name}'"
            ) from exc
        return function.call_result(*args, **kwargs)

    async def call_async_result(
        self, qualified_name: str, *args: object, **kwargs: object
    ) -> ExternalOk | ExternalErr:
        """Async source-import counterpart; catches declared failures at await."""
        alias, function_name = self._split_external_target(qualified_name)
        try:
            function = self.modules[alias].functions[function_name]
        except KeyError as exc:
            raise PythonImportResolutionError(
                f"unknown or undeclared Python function '{qualified_name}'"
            ) from exc
        return await function.call_async_result(*args, **kwargs)

    @staticmethod
    def _split_external_target(qualified_name: str) -> tuple[str, str]:
        if not isinstance(qualified_name, str) or qualified_name.count(".") < 1:
            raise PythonImportResolutionError(
                "foreign calls must use an explicit alias.function target"
            )
        alias, function_name = qualified_name.split(".", 1)
        if (
            not alias.isidentifier()
            or not function_name.isidentifier()
        ):
            raise PythonImportResolutionError(
                "foreign call target must be alias.function"
            )
        return alias, function_name
