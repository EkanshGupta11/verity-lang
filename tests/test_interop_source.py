from __future__ import annotations

import json
import sys
import types

import pytest

from verity.frontend.parser import parse_ast
from verity.interop_source import (
    PythonImportEnvironment,
    PythonImportResolutionError,
)


def _manifest(module: str = "interop_source_fixture") -> dict[str, object]:
    return {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": module,
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "add",
            "parameters": [
                {"name": "left", "type": "Int"},
                {"name": "right", "type": "Int"},
            ],
            "returns": "Int",
            "effect": "pure",
        }],
    }


def _source() -> str:
    return """module application
import interop_source_fixture as ext

fn calculate() -> Int:
    return ext.add(20, 22)
"""


def test_parser_preserves_qualified_foreign_call_name() -> None:
    from verity.frontend.ast import CallExpression, ReturnStatement, module_from_ast

    unit = module_from_ast(parse_ast(_source()))
    function = unit.declarations[0]
    statement = function.body[0]
    assert isinstance(statement, ReturnStatement)
    assert isinstance(statement.value, CallExpression)
    assert statement.value.name == "ext.add"


def test_python_import_environment_resolves_manifest_and_checks_call_types(
    tmp_path, monkeypatch
) -> None:
    module = types.ModuleType("interop_source_fixture")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "interop_source_fixture", module)
    manifest_path = tmp_path / "interop_source_fixture.verity.json"
    manifest_path.write_text(json.dumps(_manifest()), encoding="utf-8")

    root = parse_ast(_source())
    environment = PythonImportEnvironment.resolve(
        root, {"ext": manifest_path}, check_dependencies=False
    )
    result = environment.analyze(root)
    assert result.ok, result.diagnostics
    assert environment.call("ext.add", 20, 22) == 42


def test_python_import_environment_rejects_missing_manifest(tmp_path) -> None:
    root = parse_ast(_source())
    with pytest.raises(PythonImportResolutionError, match="missing manifests"):
        PythonImportEnvironment.resolve(root, {}, check_dependencies=False)


def test_python_import_environment_rejects_manifest_module_mismatch(tmp_path) -> None:
    manifest_path = tmp_path / "wrong.json"
    manifest_path.write_text(
        json.dumps(_manifest("different.module")), encoding="utf-8"
    )
    root = parse_ast(_source())
    with pytest.raises(PythonImportResolutionError, match="does not match"):
        PythonImportEnvironment.resolve(
            root, {"ext": manifest_path}, check_dependencies=False
        )


def test_python_import_environment_rejects_undeclared_external_function(
    tmp_path, monkeypatch
) -> None:
    module = types.ModuleType("interop_source_fixture")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "interop_source_fixture", module)
    manifest_path = tmp_path / "interop.json"
    manifest_path.write_text(json.dumps(_manifest()), encoding="utf-8")
    source = _source().replace("ext.add", "ext.subtract")
    root = parse_ast(source)
    environment = PythonImportEnvironment.resolve(
        root, {"ext": manifest_path}, check_dependencies=False
    )
    result = environment.analyze(root)
    assert any(item.code == "V1071" for item in result.diagnostics)
    from verity.interop import InteropError

    with pytest.raises(InteropError, match="not declared"):
        environment.call("ext.subtract", 22, 20)


def test_python_import_environment_rejects_wrong_argument_types(
    tmp_path, monkeypatch
) -> None:
    module = types.ModuleType("interop_source_fixture")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "interop_source_fixture", module)
    manifest_path = tmp_path / "interop.json"
    manifest_path.write_text(json.dumps(_manifest()), encoding="utf-8")
    source = _source().replace("ext.add(20, 22)", 'ext.add("20", 22)')
    root = parse_ast(source)
    environment = PythonImportEnvironment.resolve(
        root, {"ext": manifest_path}, check_dependencies=False
    )
    result = environment.analyze(root)
    assert any(item.code == "V1073" for item in result.diagnostics)
