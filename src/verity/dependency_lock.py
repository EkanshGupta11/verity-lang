"""Reproducible lock generation for installed Python interop environments.

This resolver deliberately resolves from the current environment rather than
silently contacting package indexes. It records the complete active transitive
distribution graph and SHA-256 hashes of installed distribution files. Installing
packages remains an explicit, separate operation.
"""
from __future__ import annotations

import hashlib
import json
from importlib import metadata
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from verity.interop import InteropError, InteropManifest


class DependencyResolutionError(InteropError):
    """The installed environment cannot satisfy a reproducible dependency lock."""


def _distribution_files(dist: metadata.Distribution) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    files = dist.files
    if files is None:
        raise DependencyResolutionError(
            f"distribution {dist.metadata.get('Name', '<unknown>')!r} has no file inventory"
        )
    for relative in sorted(files, key=lambda item: str(item).replace("\\", "/")):
        normalized = str(relative).replace("\\", "/")
        if normalized.endswith(".pyc") or "/__pycache__/" in f"/{normalized}":
            continue
        if normalized.endswith(".dist-info/RECORD"):
            continue
        path = Path(dist.locate_file(relative))
        if not path.is_file():
            raise DependencyResolutionError(
                f"installed distribution file is missing: {normalized}"
            )
        digest = hashlib.sha256()
        try:
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError as exc:
            raise DependencyResolutionError(
                f"cannot hash installed distribution file: {normalized}"
            ) from exc
        entries.append({"path": normalized, "sha256": digest.hexdigest()})
    if not entries:
        raise DependencyResolutionError(
            f"distribution {dist.metadata.get('Name', '<unknown>')!r} has no hashable files"
        )
    return entries


def resolve_transitive_dependency_lock(manifest: InteropManifest) -> dict[str, Any]:
    """Resolve active direct and transitive requirements from installed metadata.

    Markers are evaluated for the current interpreter/platform. Conflicting
    constraints, missing distributions, invalid metadata and missing installed
    files fail closed. The resulting document is deterministic for a fixed
    environment and contains hashes for every included installed file.
    """
    pending: list[tuple[str, str]] = []
    roots: list[dict[str, str]] = []
    for dependency in manifest.dependencies:
        if not dependency.applies_to_current_environment():
            continue
        key = canonicalize_name(dependency.distribution)
        pending.append((key, dependency.version))
        roots.append({
            "distribution": key,
            "specifier": dependency.version,
            "module": dependency.module,
        })

    constraints: dict[str, list[str]] = {}
    resolved: dict[str, dict[str, Any]] = {}
    while pending:
        name, specifier = pending.pop()
        constraints.setdefault(name, []).append(specifier)
        try:
            dist = metadata.distribution(name)
            version_text = dist.version
            version = Version(version_text)
        except metadata.PackageNotFoundError as exc:
            raise DependencyResolutionError(
                f"required distribution {name!r} is not installed"
            ) from exc
        except InvalidVersion as exc:
            raise DependencyResolutionError(
                f"distribution {name!r} has an invalid installed version"
            ) from exc

        if any(version not in SpecifierSet(item) for item in constraints[name]):
            raise DependencyResolutionError(
                f"installed {name} {version} does not satisfy all transitive constraints"
            )

        if name in resolved:
            continue

        requirements: list[dict[str, str]] = []
        children: list[tuple[str, str]] = []
        for raw in dist.requires or ():
            try:
                requirement = Requirement(raw)
            except InvalidRequirement as exc:
                raise DependencyResolutionError(
                    f"distribution {name!r} declares invalid requirement metadata"
                ) from exc
            if requirement.url:
                raise DependencyResolutionError(
                    f"direct URL dependency {requirement.name!r} is not lockable in this profile"
                )
            if requirement.marker is not None and not requirement.marker.evaluate():
                continue
            if requirement.extras:
                raise DependencyResolutionError(
                    f"optional extras for dependency {requirement.name!r} must be declared explicitly"
                )
            child_name = canonicalize_name(requirement.name)
            child_specifier = str(requirement.specifier) or ">=0"
            requirements.append({
                "distribution": child_name,
                "specifier": child_specifier,
                "marker": str(requirement.marker) if requirement.marker else "",
            })
            children.append((child_name, child_specifier))
        requirements.sort(key=lambda item: (item["distribution"], item["specifier"], item["marker"]))
        resolved[name] = {
            "version": str(version),
            "requires": requirements,
            "files": _distribution_files(dist),
        }
        pending.extend(children)

    packages = [
        {
            "distribution": name,
            "version": resolved[name]["version"],
            "requires": resolved[name]["requires"],
            "files": resolved[name]["files"],
        }
        for name in sorted(resolved)
    ]
    return {
        "schema": "verity-python-environment-lock",
        "schema_version": "1.0",
        "module": manifest.module,
        "roots": sorted(roots, key=lambda item: (item["distribution"], item["specifier"], item["module"])),
        "packages": packages,
    }


def verify_transitive_dependency_lock(manifest: InteropManifest, lock: object) -> None:
    """Verify an environment lock against the current environment and manifest."""
    if not isinstance(lock, dict) or set(lock) != {
        "schema", "schema_version", "module", "roots", "packages"
    }:
        raise DependencyResolutionError("environment lock has an invalid shape")
    if lock.get("schema") != "verity-python-environment-lock" or lock.get("schema_version") != "1.0":
        raise DependencyResolutionError("unsupported environment lock schema")
    expected = resolve_transitive_dependency_lock(manifest)
    if lock != expected:
        raise DependencyResolutionError(
            "environment lock does not match the current dependency graph or file hashes"
        )


def serialize_transitive_dependency_lock(manifest: InteropManifest) -> str:
    """Return canonical JSON suitable for committing as a lockfile."""
    return json.dumps(
        resolve_transitive_dependency_lock(manifest),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ) + "\n"
