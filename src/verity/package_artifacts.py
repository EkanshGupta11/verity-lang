"""Reproducible package-index resolution and hash-checked installation.

This module downloads the complete pip-resolved artifact set into a caller-owned
directory, records SHA-256 hashes for wheels and sdists, and installs only from
that local artifact set with pip's hash-checking mode enabled. It does not make
the downloaded Python code verified.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from packaging.markers import default_environment
from packaging.tags import sys_tags
from packaging.utils import canonicalize_name, parse_sdist_filename, parse_wheel_filename

LOCK_SCHEMA = "verity-python-artifact-lock"
LOCK_VERSION = 1


class PackageArtifactError(ValueError):
    """Resolution, lock validation, or hash-checked installation failed."""


def _run_pip(arguments: list[str]) -> None:
    command = [sys.executable, "-m", "pip", *arguments]
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True)
    except OSError as exc:
        raise PackageArtifactError("could not execute pip") from exc
    if result.returncode:
        # Avoid leaking index credentials that may be present in pip output.
        raise PackageArtifactError(
            f"pip command failed ({result.returncode}); inspect pip configuration "
            "and package requirements"
        )


def _artifact_identity(path: Path) -> tuple[str, str]:
    filename = path.name
    try:
        name, version, _, _ = parse_wheel_filename(filename)
    except (ValueError, TypeError):
        try:
            name, version = parse_sdist_filename(filename)
        except (ValueError, TypeError) as exc:
            raise PackageArtifactError(
                f"pip produced an unrecognized distribution artifact: {filename}"
            ) from exc
    return canonicalize_name(str(name)), str(version)


def artifact_environment() -> dict[str, str]:
    """Identify the native interpreter and marker environment used by pip."""
    markers = default_environment()
    keys = (
        "implementation_name", "implementation_version", "os_name",
        "platform_machine", "platform_python_implementation", "platform_system",
        "python_full_version", "python_version", "sys_platform",
    )
    environment = {key: markers[key] for key in keys}
    environment["primary_tag"] = str(next(sys_tags()))
    return environment


def resolve_package_artifacts(
    requirements_file: str | Path,
    artifact_directory: str | Path,
    lock_path: str | Path,
    *,
    index_url: str | None = None,
    extra_index_urls: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Resolve requirements through pip and lock every downloaded wheel/sdist hash."""
    requirements = Path(requirements_file)
    destination = Path(artifact_directory)
    lock_file = Path(lock_path)
    if not requirements.is_file():
        raise PackageArtifactError("requirements file does not exist")
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise PackageArtifactError("artifact directory must be empty")
    args = ["download", "--dest", str(destination), "--requirement", str(requirements)]
    if index_url:
        args.extend(["--index-url", index_url])
    for url in extra_index_urls:
        args.extend(["--extra-index-url", url])
    _run_pip(args)

    artifacts: list[dict[str, str]] = []
    package_versions: dict[str, set[str]] = {}
    for path in sorted(destination.iterdir()):
        if not path.is_file() or path.is_symlink():
            raise PackageArtifactError("artifact directory contains a non-regular file")
        name, version = _artifact_identity(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        artifacts.append({
            "filename": path.name,
            "name": name,
            "version": version,
            "sha256": digest,
        })
        package_versions.setdefault(name, set()).add(version)
    if not artifacts:
        raise PackageArtifactError("package resolver returned no artifacts")
    if any(len(versions) != 1 for versions in package_versions.values()):
        raise PackageArtifactError("resolver returned multiple versions of one distribution")

    lock: dict[str, Any] = {
        "schema": LOCK_SCHEMA,
        "version": LOCK_VERSION,
        "environment": artifact_environment(),
        "artifacts": artifacts,
        "packages": [
            {"name": name, "version": next(iter(versions))}
            for name, versions in sorted(package_versions.items())
        ],
    }
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = lock_file.with_name(lock_file.name + ".tmp")
    temporary.write_text(
        json.dumps(lock, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(lock_file)
    return lock


def verify_package_artifacts(
    artifact_directory: str | Path, lock_path: str | Path
) -> dict[str, Any]:
    """Fail closed if any artifact is missing, changed, duplicated, or unlisted."""
    try:
        lock = json.loads(Path(lock_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PackageArtifactError("could not read artifact lock") from exc
    if (
        not isinstance(lock, dict)
        or lock.get("schema") != LOCK_SCHEMA
        or lock.get("version") != LOCK_VERSION
        or not isinstance(lock.get("artifacts"), list)
    ):
        raise PackageArtifactError("unsupported or malformed artifact lock")
    if "environment" in lock and lock["environment"] != artifact_environment():
        raise PackageArtifactError("artifact lock does not match this interpreter/platform")
    root = Path(artifact_directory)
    if not root.is_dir():
        raise PackageArtifactError("artifact directory does not exist")
    expected: set[str] = set()
    for item in lock["artifacts"]:
        if not isinstance(item, dict) or set(item) != {
            "filename", "name", "version", "sha256"
        }:
            raise PackageArtifactError("malformed artifact lock entry")
        filename = item["filename"]
        digest = item["sha256"]
        if (
            not isinstance(filename, str)
            or Path(filename).name != filename
            or not isinstance(digest, str)
            or len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest)
            or filename in expected
        ):
            raise PackageArtifactError("invalid artifact filename or digest")
        expected.add(filename)
        path = root / filename
        if path.is_symlink() or not path.is_file():
            raise PackageArtifactError(f"locked artifact is missing or not regular: {filename}")
        try:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            raise PackageArtifactError(f"locked artifact is missing: {filename}") from exc
        if actual != digest:
            raise PackageArtifactError(f"artifact hash mismatch: {filename}")
        name, version = _artifact_identity(path)
        if name != item["name"] or version != item["version"]:
            raise PackageArtifactError(f"artifact identity mismatch: {filename}")
    if not expected:
        raise PackageArtifactError("artifact lock is empty")
    entries = list(root.iterdir())
    if any(path.is_symlink() or not path.is_file() for path in entries):
        raise PackageArtifactError("artifact directory contains a non-regular entry")
    actual_files = {path.name for path in entries}
    if actual_files != expected:
        raise PackageArtifactError("artifact directory differs from the locked inventory")
    packages = lock.get("packages")
    if not isinstance(packages, list):
        raise PackageArtifactError("malformed package inventory")
    locked_packages: dict[str, str] = {}
    for package in packages:
        if not isinstance(package, dict) or set(package) != {"name", "version"}:
            raise PackageArtifactError("malformed package inventory entry")
        name, version = package["name"], package["version"]
        if not isinstance(name, str) or not isinstance(version, str) or name in locked_packages:
            raise PackageArtifactError("invalid or duplicate locked package")
        locked_packages[name] = version
    artifact_packages = {(item["name"], item["version"]) for item in lock["artifacts"]}
    if artifact_packages != set(locked_packages.items()):
        raise PackageArtifactError("package inventory differs from artifact identities")
    return lock


def install_locked_packages(
    artifact_directory: str | Path,
    lock_path: str | Path,
    *,
    target: str | Path | None = None,
) -> None:
    """Install exclusively from verified local artifacts using pip --require-hashes."""
    lock = verify_package_artifacts(artifact_directory, lock_path)
    lines = []
    by_name: dict[str, list[str]] = {}
    for artifact in lock["artifacts"]:
        by_name.setdefault(artifact["name"], []).append(artifact["sha256"])
    for package in lock["packages"]:
        name, version = package["name"], package["version"]
        hashes = sorted(set(by_name.get(name, [])))
        if not hashes:
            raise PackageArtifactError(f"package has no locked artifact: {name}")
        lines.append(
            f"{name}=={version} " + " ".join(f"--hash=sha256:{value}" for value in hashes)
        )
    with tempfile.TemporaryDirectory(prefix="verity-install-") as temporary:
        requirement_file = Path(temporary) / "requirements.txt"
        requirement_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        args = [
            "install", "--no-index", "--find-links", str(Path(artifact_directory).resolve()),
            "--require-hashes", "--no-deps", "--requirement", str(requirement_file),
        ]
        if target is not None:
            args.extend(["--target", str(Path(target))])
        _run_pip(args)
