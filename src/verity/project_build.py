"""Deterministic multi-module Python-target project compilation.

Each Verity module is lowered independently in dependency order and emitted as a
Python package module. Imports retain their declared Python module path; this
stage does not pretend that imported Verity functions have cross-module proof
or type evidence. Such calls remain subject to the explicit interop contract
boundary until cross-module typed linking is implemented.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from collections.abc import Mapping

from verity.backend_v03 import generate_python_v03
from verity.frontend.ast import module_from_ast
from verity.frontend.parser import parse_ast
from verity.ir_v03_lowering import lower_ast_v03
from verity.project_graph import ProjectGraph, ProjectGraphError


class ProjectBuildError(ValueError):
    """Raised when a project cannot be compiled without ambiguous artifacts."""


def build_project(
    sources: Mapping[str, str],
    output_dir: str | Path,
    *,
    previous_manifest: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Compile a complete source set to a deterministic Python package tree.

    Outputs are written only after every module has parsed, lowered and
    generated successfully, avoiding partially updated builds on compiler
    errors. The manifest records source and generated artifact hashes.
    """
    try:
        graph = ProjectGraph.from_sources(sources)
    except (ProjectGraphError, ValueError) as exc:
        raise ProjectBuildError(str(exc)) from exc

    planned = graph.plan(previous_manifest)
    generated: dict[str, tuple[str, str]] = {}
    for name in graph.order:
        node = graph.nodes[name]
        source = sources[node.source_path]
        try:
            tree = parse_ast(source, filename=node.source_path)
            unit = module_from_ast(tree)
            module = lower_ast_v03(tree)
            artifact = generate_python_v03(module)
        except Exception as exc:
            # Preserve the original diagnostic while making the module identity
            # explicit; no artifact has been written at this point.
            raise ProjectBuildError(f"module {name!r} failed compilation: {exc}") from exc

        imports = []
        for item in unit.imports:
            dotted = ".".join(item.module_path)
            alias = item.alias
            imports.append(f"import {dotted}" + (f" as {alias}" if alias else ""))
        prefix = "\n".join(imports)
        code = (prefix + "\n\n" if prefix else "") + artifact.code
        generated[name] = (node.source_path, code)

    root = Path(output_dir)
    if root.exists() and not root.is_dir():
        raise ProjectBuildError(f"output path is not a directory: {root}")
    artifacts: dict[str, dict[str, str]] = {}
    for name, (source_path, code) in generated.items():
        relative = PurePosixPath(*name.split(".")).with_suffix(".py")
        destination = root.joinpath(*relative.parts)
        artifacts[name] = {
            "source": source_path,
            "output": relative.as_posix(),
            "source_sha256": hashlib.sha256(sources[source_path].encode("utf-8")).hexdigest(),
            "artifact_sha256": hashlib.sha256(code.encode("utf-8")).hexdigest(),
        }

    # All compiler work and path validation precedes filesystem mutation.
    destinations = [root.joinpath(*PurePosixPath(item["output"]).parts) for item in artifacts.values()]
    if len(set(destinations)) != len(destinations):
        raise ProjectBuildError("multiple modules map to the same output path")
    for destination, (name, (_, code)) in zip(destinations, generated.items()):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(code, encoding="utf-8", newline="\n")

    manifest: dict[str, object] = {
        "schema": "verity-project-build",
        "schema_version": "1.0",
        "graph": graph.to_manifest(),
        "order": list(graph.order),
        "changed": list(planned.changed),
        "unchanged": list(planned.unchanged),
        "artifacts": artifacts,
        "linkage_status": "python_package_modules; cross_module_verification_not_claimed",
    }
    root.mkdir(parents=True, exist_ok=True)
    (root / "verity-build.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest
