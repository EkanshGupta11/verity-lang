"""Tests for hash-locked package artifacts."""
from __future__ import annotations

import hashlib
import json

import pytest

from verity.package_artifacts import (
    LOCK_SCHEMA,
    PackageArtifactError,
    verify_package_artifacts,
)


def _lock(tmp_path, filename: str = "demo_pkg-1.2.3-py3-none-any.whl") -> tuple:
    artifact_dir = tmp_path / "artifacts"
    artifact_dir.mkdir()
    artifact = artifact_dir / filename
    artifact.write_bytes(b"wheel bytes")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    lock_path = tmp_path / "lock.json"
    lock_path.write_text(
        json.dumps({
            "schema": LOCK_SCHEMA,
            "version": 1,
            "artifacts": [{
                "filename": filename,
                "name": "demo-pkg",
                "version": "1.2.3",
                "sha256": digest,
            }],
            "packages": [{"name": "demo-pkg", "version": "1.2.3"}],
        }),
        encoding="utf-8",
    )
    return artifact_dir, lock_path, artifact


def test_verify_package_artifact_hash(tmp_path):
    artifact_dir, lock_path, _ = _lock(tmp_path)
    lock = verify_package_artifacts(artifact_dir, lock_path)
    assert lock["packages"] == [{"name": "demo-pkg", "version": "1.2.3"}]


def test_reject_modified_package_artifact(tmp_path):
    artifact_dir, lock_path, artifact = _lock(tmp_path)
    artifact.write_bytes(b"tampered")
    with pytest.raises(PackageArtifactError, match="hash mismatch"):
        verify_package_artifacts(artifact_dir, lock_path)


def test_reject_unlisted_package_artifact(tmp_path):
    artifact_dir, lock_path, _ = _lock(tmp_path)
    (artifact_dir / "extra.whl").write_bytes(b"extra")
    with pytest.raises(PackageArtifactError, match="differs"):
        verify_package_artifacts(artifact_dir, lock_path)


def test_reject_unsafe_artifact_filename(tmp_path):
    artifact_dir, lock_path, _ = _lock(tmp_path)
    data = json.loads(lock_path.read_text(encoding="utf-8"))
    data["artifacts"][0]["filename"] = "../outside.whl"
    lock_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(PackageArtifactError, match="invalid artifact"):
        verify_package_artifacts(artifact_dir, lock_path)
