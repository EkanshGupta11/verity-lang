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



def test_source_import_environment_exposes_declared_exception_results(
    tmp_path, monkeypatch
) -> None:
    from verity.interop import ExternalErr, ExternalOk

    module = types.ModuleType("interop_source_result_fixture")

    def divide(left: int, right: int) -> int:
        return left // right

    module.divide = divide
    monkeypatch.setitem(sys.modules, module.__name__, module)
    manifest = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": module.__name__,
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "divide",
            "parameters": [
                {"name": "left", "type": "Int"},
                {"name": "right", "type": "Int"},
            ],
            "returns": "Int",
            "exceptions": {"ZeroDivisionError": "DIV_ZERO"},
        }],
    }
    path = tmp_path / "result.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    root = parse_ast(
        "module app\nimport interop_source_result_fixture as ext\n"
        "\nfn run() -> Int:\n    return ext.divide(8, 2)\n"
    )
    environment = PythonImportEnvironment.resolve(
        root, {"ext": path}, check_dependencies=False
    )

    assert environment.call_result("ext.divide", 8, 2) == ExternalOk(4)
    assert environment.call_result("ext.divide", 8, 0) == ExternalErr("DIV_ZERO")
    with pytest.raises(PythonImportResolutionError, match="unknown or undeclared"):
        environment.call_result("ext.missing", 1, 2)


def test_source_import_environment_async_result_catches_declared_await_failure(
    tmp_path, monkeypatch
) -> None:
    import asyncio

    from verity.interop import ExternalErr

    module = types.ModuleType("interop_source_async_result_fixture")

    async def fetch(code: int) -> int:
        await asyncio.sleep(0)
        if code == 0:
            raise TimeoutError("private transport detail")
        return code

    module.fetch = fetch
    monkeypatch.setitem(sys.modules, module.__name__, module)
    manifest = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": module.__name__,
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "fetch",
            "parameters": [{"name": "code", "type": "Int"}],
            "returns": "Int",
            "async": True,
            "exceptions": {"TimeoutError": "TIMEOUT"},
        }],
    }
    path = tmp_path / "async-result.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    root = parse_ast(
        "module app\nimport interop_source_async_result_fixture as ext\n"
        "\nfn run() -> Int:\n    return ext.fetch(1)\n"
    )
    environment = PythonImportEnvironment.resolve(
        root, {"ext": path}, check_dependencies=False
    )

    result = asyncio.run(environment.call_async_result("ext.fetch", 0))
    assert result == ExternalErr("TIMEOUT")


def test_generated_bindings_reject_changed_exception_mapping(tmp_path, monkeypatch) -> None:
    module = types.ModuleType("interop_exception_binding_fixture")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, module.__name__, module)
    manifest = _manifest(module.__name__)
    manifest["functions"][0]["exceptions"] = {"ValueError": "BAD_VALUE"}
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    root = parse_ast(_source().replace("interop_source_fixture", module.__name__))
    environment = PythonImportEnvironment.resolve(root, {"ext": path}, check_dependencies=False)
    generated = environment.generate(root)
    assert environment.execute(root)["calculate"]() == 42

    manifest["functions"][0]["exceptions"] = {"ValueError": "OTHER"}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    changed = PythonImportEnvironment.resolve(root, {"ext": path}, check_dependencies=False)
    with pytest.raises(RuntimeError, match="external exception contract mismatch"):
        exec(generated.code, changed.execution_globals())  # noqa: S102


def test_async_foreign_call_is_rejected_by_source_compiler(tmp_path, monkeypatch) -> None:
    from verity.ir_v03_lowering import IRV03LoweringError

    module = types.ModuleType("interop_source_fixture")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, module.__name__, module)
    manifest = _manifest()
    manifest["functions"][0]["async"] = True
    path = tmp_path / "interop.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    root = parse_ast(_source())
    environment = PythonImportEnvironment.resolve(root, {"ext": path}, check_dependencies=False)
    assert any(item.code == "V1075" for item in environment.analyze(root).diagnostics)
    with pytest.raises((IRV03LoweringError, ValueError)):
        environment.generate(root)
