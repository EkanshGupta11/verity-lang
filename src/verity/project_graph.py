"""Deterministic project dependency graphs for incremental compilation.

The graph is deliberately conservative: a module fingerprint includes its own
source and the fingerprints of all direct dependencies. This may rebuild more
than a future interface-based cache, but it cannot reuse an artifact after a
transitive dependency changes.
"""

from __future__ import annotations  # noqa: I001

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

from verity.frontend.ast import module_from_ast
from verity.frontend.parser import VeritySyntaxError, parse_ast


GRAPH_SCHEMA = "verity-project-graph"
GRAPH_VERSION = 1


class ProjectGraphError(ValueError):
    """Raised when project modules cannot form an unambiguous DAG."""


@dataclass(frozen=True, slots=True)
class ModuleNode:
    name: str
    source_path: str
    source_sha256: str
    dependencies: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BuildPlan:
    order: tuple[str, ...]
    fingerprints: Mapping[str, str]
    changed: tuple[str, ...]
    unchanged: tuple[str, ...]
    removed: tuple[str, ...] = ()


def _digest(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ProjectGraph:
    """A deterministic DAG of Verity modules and their transitive cache keys."""

    def __init__(
        self,
        nodes: Mapping[str, ModuleNode],
        external_fingerprints: Mapping[str, str] | None = None,
    ) -> None:
        self.nodes = dict(nodes)
        self.external_fingerprints = dict(external_fingerprints or {})
        for name, fingerprint in self.external_fingerprints.items():
            if not name or len(fingerprint) != 64 or any(
                character not in "0123456789abcdef" for character in fingerprint
            ):
                raise ProjectGraphError(
                    "external dependency fingerprints must be named lowercase SHA-256 digests"
                )
        self._validate_edges()
        self.order = self._topological_order()
        self._fingerprints = self._compute_fingerprints()

    @classmethod
    def from_sources(
        cls,
        sources: Mapping[str, str],
        *,
        external_fingerprints: Mapping[str, str] | None = None,
    ) -> ProjectGraph:
        """Parse source text keyed by project-relative path and resolve local imports.

        Imports whose module names are absent from the supplied project are
        external imports; their contracts/manifests are tracked separately by
        the existing interop cache-key inputs.
        """
        nodes: dict[str, ModuleNode] = {}
        seen_paths: set[str] = set()
        for raw_path, source in sorted(sources.items()):
            path = PurePosixPath(raw_path.replace("\\\\", "/").replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts or not path.parts:
                raise ProjectGraphError(f"source path must stay inside the project: {raw_path!r}")
            normalized_path = path.as_posix()
            if normalized_path in seen_paths:
                raise ProjectGraphError(f"duplicate normalized source path: {normalized_path!r}")
            seen_paths.add(normalized_path)
            if not isinstance(source, str):
                raise ProjectGraphError(f"source text for {raw_path!r} must be a string")
            try:
                unit = module_from_ast(parse_ast(source))
            except (VeritySyntaxError, ValueError) as exc:
                raise ProjectGraphError(f"cannot parse project source {raw_path!r}: {exc}") from exc
            name = ".".join(unit.module_path)
            if not name:
                raise ProjectGraphError(f"source {raw_path!r} has an empty module name")
            if name in nodes:
                raise ProjectGraphError(f"duplicate project module {name!r}")
            nodes[name] = ModuleNode(
                name=name,
                source_path=normalized_path,
                source_sha256=hashlib.sha256(source.encode("utf-8")).hexdigest(),
                dependencies=tuple(sorted({".".join(item.module_path) for item in unit.imports})),
            )
        return cls(nodes, external_fingerprints)

    def _validate_edges(self) -> None:
        for name, node in self.nodes.items():
            if name != node.name:
                raise ProjectGraphError("module map key does not match its declared name")
            if len(node.dependencies) != len(set(node.dependencies)):
                raise ProjectGraphError(f"module {name!r} declares duplicate dependencies")
            if name in node.dependencies:
                raise ProjectGraphError(f"module {name!r} imports itself")
            if any(not dependency for dependency in node.dependencies):
                raise ProjectGraphError(f"module {name!r} has an empty dependency")

    def _topological_order(self) -> tuple[str, ...]:
        # External imports are not graph nodes. Local nodes are emitted only
        # after all local dependencies; lexical tie-breaking makes builds stable.
        pending = {
            name: {dep for dep in node.dependencies if dep in self.nodes}
            for name, node in self.nodes.items()
        }
        ready = sorted(name for name, deps in pending.items() if not deps)
        order: list[str] = []
        while ready:
            name = ready.pop(0)
            order.append(name)
            for candidate in sorted(pending):
                if name in pending[candidate]:
                    pending[candidate].remove(name)
                    if not pending[candidate] and candidate not in order and candidate not in ready:
                        ready.append(candidate)
            ready.sort()
        if len(order) != len(self.nodes):
            cycle_members = sorted(name for name, deps in pending.items() if deps)
            raise ProjectGraphError(
                "project import cycle detected among: " + ", ".join(cycle_members)
            )
        return tuple(order)

    def _compute_fingerprints(self) -> dict[str, str]:
        fingerprints: dict[str, str] = {}
        for name in self.order:
            node = self.nodes[name]
            local_dependencies = [
                (
                    dependency,
                    fingerprints.get(
                        dependency,
                        self.external_fingerprints.get(dependency, "UNPINNED_EXTERNAL"),
                    ),
                )
                for dependency in node.dependencies
            ]
            fingerprints[name] = _digest({
                "schema": GRAPH_SCHEMA,
                "version": GRAPH_VERSION,
                "module": name,
                "source_sha256": node.source_sha256,
                "dependencies": local_dependencies,
            })
        return fingerprints

    def plan(self, previous: Mapping[str, object] | None = None) -> BuildPlan:
        """Compare with a prior manifest and classify modules in build order."""
        old: dict[str, str] = {}
        if (
            previous is not None
            and previous.get("schema") == GRAPH_SCHEMA
            and previous.get("version") == GRAPH_VERSION
        ):
            entries = previous.get("modules")
            if isinstance(entries, dict):
                for name, entry in entries.items():
                    if isinstance(name, str) and isinstance(entry, dict):
                        fingerprint = entry.get("fingerprint")
                        if isinstance(fingerprint, str):
                            old[name] = fingerprint
        changed = tuple(name for name in self.order if old.get(name) != self._fingerprints[name])
        unchanged = tuple(name for name in self.order if old.get(name) == self._fingerprints[name])
        removed = tuple(sorted(set(old) - set(self.nodes)))
        return BuildPlan(self.order, dict(self._fingerprints), changed, unchanged, removed)

    def to_manifest(self) -> dict[str, object]:
        """Return a canonical JSON-compatible graph snapshot."""
        return {
            "schema": GRAPH_SCHEMA,
            "version": GRAPH_VERSION,
            "external_fingerprints": dict(sorted(self.external_fingerprints.items())),
            "modules": {
                name: {
                    "source_path": self.nodes[name].source_path,
                    "source_sha256": self.nodes[name].source_sha256,
                    "dependencies": list(self.nodes[name].dependencies),
                    "fingerprint": self._fingerprints[name],
                }
                for name in sorted(self.nodes)
            },
        }
