from __future__ import annotations

import json

from verity.build_cache import BuildCache, build_cache_key


def test_build_cache_key_tracks_source_compiler_target_and_manifests(tmp_path):
    manifest = tmp_path / "interop.json"
    manifest.write_text('{"module":"sample"}', encoding="utf-8")
    base = {
        "source": "module sample\n",
        "compiler_version": "1.2.3",
        "ir_version": "0.3",
        "python_target": "3.12",
        "interop_manifest_paths": (str(manifest),),
    }
    key = build_cache_key(**base)
    assert key == build_cache_key(**base)
    assert key != build_cache_key(**{**base, "source": "module changed\n"})
    assert key != build_cache_key(**{**base, "python_target": "3.13"})
    manifest.write_text('{"module":"changed"}', encoding="utf-8")
    assert key != build_cache_key(**base)


def test_build_cache_round_trip_and_integrity_rejection(tmp_path):
    cache = BuildCache(tmp_path / "cache")
    key = "a" * 64
    artifact = {
        "code": "def answer():\n    return 42\n",
        "manifest": {"verification_status": "UNVERIFIED"},
        "source_map": [{"generated_line": 1, "source": {"start_line": 1}}],
    }
    cache.store(key, artifact)
    assert cache.load(key) == artifact
    path = tmp_path / "cache" / f"{key}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["code"] += "# tampered\n"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert cache.load(key) is None


def test_build_cache_rejects_invalid_keys_and_artifacts(tmp_path):
    cache = BuildCache(tmp_path)
    try:
        cache.load("../escape")
    except ValueError:
        pass
    else:
        raise AssertionError("invalid key should fail closed")
    try:
        cache.store("b" * 64, {"code": "x", "manifest": [], "source_map": []})
    except ValueError:
        pass
    else:
        raise AssertionError("invalid artifact should fail closed")
