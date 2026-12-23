"""Content-addressed cache for deterministic compiler build artifacts."""

from __future__ import annotations  # noqa: I001

import hashlib
import json
import os
import pathlib
import tempfile


CACHE_SCHEMA = "verity-build-cache"
CACHE_VERSION = 2


def compiler_fingerprint(package_root: str | pathlib.Path) -> str:
    """Hash compiler source files so cache entries cannot survive code changes."""
    root = pathlib.Path(package_root).resolve()
    if not root.is_dir():
        raise ValueError("compiler package root must be an existing directory")
    digest = hashlib.sha256()
    files = sorted(path for path in root.rglob("*.py") if "__pycache__" not in path.parts)
    if not files:
        raise ValueError("compiler package contains no Python source files")
    for path in files:
        relative = path.relative_to(root).as_posix().encode("utf-8")
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise ValueError(f"could not fingerprint compiler source {path}") from exc
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def build_cache_key(
    *,
    source: str,
    compiler_version: str,
    ir_version: str,
    python_target: str,
    interop_manifest_paths: tuple[str, ...] = (),
    interop_manifest_bindings: tuple[tuple[str, str], ...] = (),
    compiler_fingerprint_sha256: str = "",
) -> str:
    """Hash every declared input that can affect current Python code generation."""
    manifests = []
    for raw_path in sorted(interop_manifest_paths):
        path = pathlib.Path(raw_path)
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise ValueError(f"could not read interop manifest {path}") from exc
        manifests.append(
            {"path": path.name, "sha256": hashlib.sha256(data).hexdigest()}
        )
    bindings = []
    for alias, raw_path in sorted(interop_manifest_bindings):
        path = pathlib.Path(raw_path)
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise ValueError(f"could not read interop manifest {path}") from exc
        bindings.append({"alias": alias, "sha256": hashlib.sha256(data).hexdigest()})
    payload = {
        "schema": CACHE_SCHEMA,
        "version": CACHE_VERSION,
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "compiler_version": compiler_version,
        "ir_version": ir_version,
        "python_target": python_target,
        "compiler_fingerprint_sha256": compiler_fingerprint_sha256,
        "interop_manifests": manifests,
        "interop_manifest_bindings": bindings,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class BuildCache:
    """Atomic, integrity-checked cache for generated Python and sidecar metadata."""

    def __init__(self, directory: str | pathlib.Path) -> None:
        self.directory = pathlib.Path(directory)

    def _path(self, key: str) -> pathlib.Path:
        if len(key) != 64 or any(character not in "0123456789abcdef" for character in key):
            raise ValueError("build cache key must be a lowercase SHA-256 digest")
        return self.directory / f"{key}.json"

    def load(self, key: str) -> dict[str, object] | None:
        path = self._path(key)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, UnicodeError, json.JSONDecodeError):
            return None
        if (
            not isinstance(payload, dict)
            or payload.get("schema") != CACHE_SCHEMA
            or payload.get("version") != CACHE_VERSION
            or payload.get("key") != key
            or not isinstance(payload.get("code"), str)
            or not isinstance(payload.get("manifest"), dict)
            or not isinstance(payload.get("source_map"), list)
        ):
            return None
        integrity = hashlib.sha256(
            json.dumps(
                {
                    "code": payload["code"],
                    "manifest": payload["manifest"],
                    "source_map": payload["source_map"],
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        if payload.get("artifact_sha256") != integrity:
            return None
        return {
            "code": payload["code"],
            "manifest": payload["manifest"],
            "source_map": payload["source_map"],
        }

    def store(self, key: str, artifact: dict[str, object]) -> None:
        path = self._path(key)
        code = artifact.get("code")
        manifest = artifact.get("manifest")
        source_map = artifact.get("source_map")
        if not isinstance(code, str) or not isinstance(manifest, dict) or not isinstance(source_map, list):
            raise TypeError("invalid compiler artifact for build cache")
        material = {"code": code, "manifest": manifest, "source_map": source_map}
        integrity = hashlib.sha256(
            json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        payload = {
            "schema": CACHE_SCHEMA,
            "version": CACHE_VERSION,
            "key": key,
            **material,
            "artifact_sha256": integrity,
        }
        self.directory.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{key}.", suffix=".tmp", dir=self.directory
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(payload, handle, sort_keys=True, separators=(",", ":"))
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
