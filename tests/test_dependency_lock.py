from __future__ import annotations

import json

import pytest

from verity.dependency_lock import (
    DependencyResolutionError,
    resolve_transitive_dependency_lock,
    serialize_transitive_dependency_lock,
    verify_transitive_dependency_lock,
)
from verity.interop import InteropManifest


def _manifest() -> InteropManifest:
    return InteropManifest.from_data({
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "example",
        "trust": "unverified_dependency",
        "dependencies": [{
            "distribution": "packaging",
            "version": ">=24",
            "module": "packaging",
        }],
        "functions": [],
    })


def test_transitive_lock_contains_versions_and_sha256_file_inventory():
    manifest = _manifest()
    lock = resolve_transitive_dependency_lock(manifest)
    assert lock["schema"] == "verity-python-environment-lock"
    assert lock["packages"]
    package = next(item for item in lock["packages"] if item["distribution"] == "packaging")
    assert package["version"]
    assert package["files"]
    assert all(len(item["sha256"]) == 64 for item in package["files"])
    assert package["files"] == sorted(package["files"], key=lambda item: item["path"])


def test_transitive_lock_serialization_is_deterministic():
    manifest = _manifest()
    first = serialize_transitive_dependency_lock(manifest)
    second = serialize_transitive_dependency_lock(manifest)
    assert first == second
    assert json.loads(first)["module"] == "example"


def test_transitive_lock_verification_detects_tampering():
    manifest = _manifest()
    lock = resolve_transitive_dependency_lock(manifest)
    verify_transitive_dependency_lock(manifest, lock)
    lock["packages"][0]["files"][0]["sha256"] = "0" * 64
    with pytest.raises(DependencyResolutionError, match="does not match"):
        verify_transitive_dependency_lock(manifest, lock)


def test_transitive_lock_rejects_unknown_lock_shape():
    with pytest.raises(DependencyResolutionError, match="invalid shape"):
        verify_transitive_dependency_lock(_manifest(), {"schema": "wrong"})
