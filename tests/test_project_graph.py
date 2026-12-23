from __future__ import annotations

import pytest

from verity.project_graph import ProjectGraph, ProjectGraphError


def _module(name: str, body: str = "fn value() -> Int:\n    return 1\n") -> str:
    return f"module {name}\n\n{body}"


def test_project_graph_orders_dependencies_before_dependents() -> None:
    graph = ProjectGraph.from_sources({
        "app.vpy": "module app\nimport core as core\n\nfn run() -> Int:\n    return 1\n",
        "core.vpy": _module("core"),
        "zeta.vpy": _module("zeta"),
    })

    assert graph.order.index("core") < graph.order.index("app")
    assert graph.order == ("core", "app", "zeta")


def test_project_graph_fingerprints_are_deterministic() -> None:
    sources = {
        "app.vpy": "module app\nimport core as core\n\nfn run() -> Int:\n    return 1\n",
        "core.vpy": _module("core"),
    }
    first = ProjectGraph.from_sources(sources)
    second = ProjectGraph.from_sources(dict(reversed(list(sources.items()))))

    assert first.to_manifest() == second.to_manifest()


def test_project_graph_invalidates_transitive_dependents() -> None:
    initial = {
        "base.vpy": _module("base"),
        "middle.vpy": "module middle\nimport base as base\n\nfn value() -> Int:\n    return 2\n",
        "app.vpy": "module app\nimport middle as middle\n\nfn run() -> Int:\n    return 3\n",
    }
    old_graph = ProjectGraph.from_sources(initial)
    changed = dict(initial)
    changed["base.vpy"] = _module("base", "fn value() -> Int:\n    return 99\n")

    plan = ProjectGraph.from_sources(changed).plan(old_graph.to_manifest())

    assert plan.changed == ("base", "middle", "app")
    assert plan.unchanged == ()


def test_project_graph_noop_build_reuses_all_fingerprints() -> None:
    sources = {
        "base.vpy": _module("base"),
        "app.vpy": "module app\nimport base as base\n\nfn run() -> Int:\n    return 3\n",
    }
    graph = ProjectGraph.from_sources(sources)
    plan = ProjectGraph.from_sources(sources).plan(graph.to_manifest())

    assert plan.changed == ()
    assert plan.unchanged == ("base", "app")


def test_project_graph_ignores_external_imports_for_local_ordering() -> None:
    graph = ProjectGraph.from_sources({
        "app.vpy": (
            "module app\nimport pathlib as path\nimport third_party.api as api\n\n"
            "fn run() -> Int:\n    return 1\n"
        ),
    })

    assert graph.order == ("app",)
    assert graph.nodes["app"].dependencies == ("pathlib", "third_party.api")


def test_project_graph_rejects_duplicate_module_names() -> None:
    with pytest.raises(ProjectGraphError, match="duplicate project module"):
        ProjectGraph.from_sources({
            "one.vpy": _module("same"),
            "two.vpy": _module("same"),
        })


def test_project_graph_rejects_cycles() -> None:
    with pytest.raises(ProjectGraphError, match="cycle"):
        ProjectGraph.from_sources({
            "a.vpy": "module a\nimport b as b\n\nfn a() -> Int:\n    return 1\n",
            "b.vpy": "module b\nimport a as a\n\nfn b() -> Int:\n    return 2\n",
        })


def test_project_graph_rejects_paths_escaping_project_root() -> None:
    with pytest.raises(ProjectGraphError, match="inside the project"):
        ProjectGraph.from_sources({"../outside.vpy": _module("outside")})


def test_project_graph_marks_new_module_changed_without_invalidating_existing() -> None:
    old = ProjectGraph.from_sources({"base.vpy": _module("base")})
    expanded = ProjectGraph.from_sources({
        "base.vpy": _module("base"),
        "app.vpy": "module app\nimport base as base\n\nfn run() -> Int:\n    return 1\n",
    })

    plan = expanded.plan(old.to_manifest())

    assert plan.changed == ("app",)
    assert plan.unchanged == ("base",)


def test_build_plan_cli_round_trip(tmp_path, monkeypatch, capsys) -> None:
    import json
    import sys

    from verity.cli import main

    monkeypatch.chdir(tmp_path)
    (tmp_path / "base.vpy").write_text(_module("base"), encoding="utf-8")
    (tmp_path / "app.vpy").write_text(
        "module app\nimport base as base\n\nfn run() -> Int:\n    return 1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "build-plan", "app.vpy", "base.vpy",
                                      "--output", "graph.json"])
    assert main() == 0
    first = json.loads(capsys.readouterr().out)
    assert first["changed"] == ["base", "app"]
    monkeypatch.setattr(sys, "argv", ["verity", "build-plan", "base.vpy", "app.vpy",
                                      "--previous", "graph.json"])
    assert main() == 0
    second = json.loads(capsys.readouterr().out)
    assert second["changed"] == []
    assert second["unchanged"] == ["base", "app"]


def test_project_graph_reports_removed_modules() -> None:
    old = ProjectGraph.from_sources({
        "base.vpy": _module("base"),
        "unused.vpy": _module("unused"),
    })
    current = ProjectGraph.from_sources({"base.vpy": _module("base")})
    plan = current.plan(old.to_manifest())
    assert plan.removed == ("unused",)
    assert plan.unchanged == ("base",)
    assert plan.changed == ()


def test_build_plan_cli_does_not_overwrite_source(tmp_path, monkeypatch, capsys) -> None:
    import sys

    from verity.cli import main

    monkeypatch.chdir(tmp_path)
    source = _module("base")
    (tmp_path / "base.vpy").write_text(source, encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "verity", "build-plan", "base.vpy", "--output", "base.vpy",
    ])
    assert main() == 1
    assert (tmp_path / "base.vpy").read_text(encoding="utf-8") == source
    assert "must not overwrite" in capsys.readouterr().err


def test_project_graph_invalidates_importers_when_external_contract_changes() -> None:
    source = {
        "app.vpy": (
            "module app\\nimport vendor.api as api\\n\\n"
            "fn run() -> Int:\\n    return 1\\n"
        )
    }
    first = ProjectGraph.from_sources(
        source, external_fingerprints={"vendor.api": "a" * 64}
    )
    second = ProjectGraph.from_sources(
        source, external_fingerprints={"vendor.api": "b" * 64}
    )
    plan = second.plan(first.to_manifest())
    assert plan.changed == ("app",)


def test_project_graph_rejects_invalid_external_fingerprints() -> None:
    with pytest.raises(ProjectGraphError, match="SHA-256"):
        ProjectGraph.from_sources(
            {"app.vpy": _module("app")},
            external_fingerprints={"vendor": "not-a-digest"},
        )


def test_project_graph_rejects_duplicate_normalized_paths() -> None:
    with pytest.raises(ProjectGraphError, match="normalized source path"):
        ProjectGraph.from_sources({
            "pkg\\\\module.vpy": _module("one"),
            "pkg/module.vpy": _module("two"),
        })
