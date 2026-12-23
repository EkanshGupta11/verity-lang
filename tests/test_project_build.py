from __future__ import annotations

import json

import pytest

from verity.project_build import ProjectBuildError, build_project


def _module(name: str, body: str = "fn value() -> Int:\\n    return 1\\n") -> str:
    return f"module {name}\\n\\n{body}"


def test_build_project_emits_modules_in_dependency_order_and_manifest(tmp_path) -> None:
    sources = {
        "app.vpy": (
            "module app\\nimport core as core\\n\\n"
            "fn run() -> Int:\\n    return 2\\n"
        ),
        "core.vpy": _module("core"),
    }

    manifest = build_project(sources, tmp_path)

    assert manifest["order"] == ["core", "app"]
    assert manifest["changed"] == ["core", "app"]
    assert (tmp_path / "core.py").is_file()
    app_code = (tmp_path / "app.py").read_text(encoding="utf-8")
    assert app_code.startswith("import core as core\\n")
    assert json.loads((tmp_path / "verity-build.json").read_text())["schema"] == "verity-project-build"
    assert manifest["linkage_status"].startswith("python_package_modules")


def test_build_project_is_incremental_and_deterministic(tmp_path) -> None:
    sources = {"core.vpy": _module("core")}
    first = build_project(sources, tmp_path)
    second = build_project(sources, tmp_path, previous_manifest=first["graph"])

    assert second["changed"] == []
    assert second["unchanged"] == ["core"]
    assert first["artifacts"] == second["artifacts"]


def test_build_project_does_not_write_partial_output_on_compile_failure(tmp_path) -> None:
    sources = {
        "good.vpy": _module("good"),
        "bad.vpy": "module bad\\nfn broken( -> Int:\\n    return 1\\n",
    }

    with pytest.raises(ProjectBuildError, match="bad"):
        build_project(sources, tmp_path)

    assert not (tmp_path / "good.py").exists()
    assert not (tmp_path / "verity-build.json").exists()
