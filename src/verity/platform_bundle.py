"""Bundle independently resolved native locks for reproducible multi-platform installs.

Each target is resolved on its own interpreter/OS. No host-side emulation of
foreign environment markers is attempted.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from verity.package_artifacts import (
    PackageArtifactError,
    artifact_environment,
    install_locked_packages,
    verify_package_artifacts,
)

SCHEMA = "verity-python-platform-bundle"


def _read_bundle(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PackageArtifactError("could not read platform bundle") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or data.get("version") != 1:
        raise PackageArtifactError("unsupported platform bundle")
    if not isinstance(data.get("targets"), list) or not data["targets"]:
        raise PackageArtifactError("empty platform bundle")
    return data


def create_platform_bundle(
    targets: dict[str, tuple[str | Path, str | Path]], output: str | Path
) -> dict[str, Any]:
    """Record native locks and artifact directories relative to the bundle file.

    Each target maps a label to (artifact directory, lock file). All paths must
    reside beneath the bundle directory; locks must include native environments.
    """
    destination = Path(output).resolve()
    base = destination.parent
    base.mkdir(parents=True, exist_ok=True)
    if not targets:
        raise PackageArtifactError("at least one target is required")
    entries = []
    environments = set()
    for label, (artifacts, lock_path) in sorted(targets.items()):
        if not label or not label.replace("-", "").replace("_", "").isalnum():
            raise PackageArtifactError("invalid platform target label")
        artifact_dir, lock_file = Path(artifacts).resolve(), Path(lock_path).resolve()
        try:
            artifact_rel = artifact_dir.relative_to(base)
            lock_rel = lock_file.relative_to(base)
        except ValueError as exc:
            raise PackageArtifactError("bundle paths must be inside bundle directory") from exc
        # Foreign locks are inspected structurally here; full hash verification
        # is performed on the matching target at installation.
        try:
            lock = json.loads(lock_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PackageArtifactError("could not read target lock") from exc
        if not isinstance(lock, dict) or not isinstance(lock.get("environment"), dict):
            raise PackageArtifactError("target lock lacks native environment")
        env = json.dumps(lock["environment"], sort_keys=True)
        if env in environments:
            raise PackageArtifactError("duplicate target environment")
        environments.add(env)
        entries.append({"label": label, "artifacts": artifact_rel.as_posix(),
                        "lock": lock_rel.as_posix(), "environment": lock["environment"]})
    bundle = {"schema": SCHEMA, "version": 1, "targets": entries}
    destination.write_text(json.dumps(bundle, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return bundle


def _inside(base: Path, relative: object) -> Path:
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise PackageArtifactError("invalid bundle path")
    result = (base / relative).resolve()
    if not result.is_relative_to(base):
        raise PackageArtifactError("bundle path escapes bundle directory")
    return result


def install_platform_bundle(path: str | Path, *, target: str | Path | None = None) -> None:
    bundle_path = Path(path).resolve()
    bundle = _read_bundle(bundle_path)
    matches = [
        entry for entry in bundle["targets"]
        if isinstance(entry, dict) and entry.get("environment") == artifact_environment()
    ]
    if len(matches) != 1:
        raise PackageArtifactError("no unique native platform target matches this interpreter")
    entry = matches[0]
    artifacts = _inside(bundle_path.parent, entry.get("artifacts"))
    lock_path = _inside(bundle_path.parent, entry.get("lock"))
    lock = verify_package_artifacts(artifacts, lock_path)
    if lock.get("environment") != entry["environment"]:
        raise PackageArtifactError("bundle target environment differs from lock")
    install_locked_packages(artifacts, lock_path, target=target)
