"""Tests for native platform bundle selection and path confinement."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from verity.package_artifacts import PackageArtifactError, artifact_environment
from verity.platform_bundle import create_platform_bundle, install_platform_bundle


def test_bundle_selects_matching_native_profile(tmp_path: Path) -> None:
    env = artifact_environment()
    lock = tmp_path / "native.json"
    lock.write_text(json.dumps({"environment": env}), encoding="utf-8")
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    bundle = tmp_path / "bundle.json"
    create_platform_bundle({"native": (artifacts, lock)}, bundle)
    with (
        patch("verity.platform_bundle.verify_package_artifacts", return_value={"environment": env}),
        patch("verity.platform_bundle.install_locked_packages") as install,
    ):
        install_platform_bundle(bundle)
    install.assert_called_once_with(artifacts, lock, target=None)


def test_bundle_rejects_duplicate_environment(tmp_path: Path) -> None:
    lock = tmp_path / "native.json"
    lock.write_text(json.dumps({"environment": artifact_environment()}), encoding="utf-8")
    with pytest.raises(PackageArtifactError, match="duplicate"):
        create_platform_bundle({"a": (tmp_path, lock), "b": (tmp_path, lock)}, tmp_path / "b.json")


def test_bundle_rejects_unmatched_and_escaping_paths(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle.json"
    data = {"schema": "verity-python-platform-bundle", "version": 1,
            "targets": [{"environment": {"wrong": "platform"}}]}
    bundle.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(PackageArtifactError, match="no unique"):
        install_platform_bundle(bundle)
    data["targets"] = [{"environment": artifact_environment(), "artifacts": "../outside",
                        "lock": "native.json"}]
    bundle.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(PackageArtifactError, match="escapes"):
        install_platform_bundle(bundle)
