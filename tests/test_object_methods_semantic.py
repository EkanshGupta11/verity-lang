"""Source-level Object method resolution against interop manifests (M5)."""

from __future__ import annotations

from verity.frontend.parser import parse_ast
from verity.frontend.semantic import analyze_ast
from verity.interop import InteropManifest


def _manifest_with_counter() -> InteropManifest:
    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "demo.counter",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [
            {
                "name": "make_counter",
                "parameters": [],
                "returns": "Object[Counter]",
                "effect": "io",
            }
        ],
        "objects": [
            {
                "name": "Counter",
                "methods": [
                    {
                        "name": "value",
                        "parameters": [],
                        "returns": "Int",
                        "effect": "pure",
                    },
                    {
                        "name": "increment",
                        "parameters": [{"name": "by", "type": "Int"}],
                        "returns": "Int",
                        "effect": "state",
                    },
                ],
            }
        ],
    }
    return InteropManifest.from_data(data)


def test_object_method_is_resolved_from_manifest() -> None:
    source = """module object_methods
import demo.counter as counter
fn use_counter(handle: Object[Counter]) -> Int !{State}:
    let current: Int = handle.value()
    return handle.increment(1)
"""
    root = parse_ast(source)
    manifest = _manifest_with_counter()
    result = analyze_ast(root, external_modules={"counter": manifest})
    codes = {d.code for d in result.diagnostics}
    assert "V1081" not in codes
    assert "V1082" not in codes
    assert "V1083" not in codes
    assert "V1020" not in codes
    assert not any(
        "not declared for Object[Counter]" in d.message for d in result.diagnostics
    )


def test_undeclared_object_method_is_rejected() -> None:
    source = """module object_methods_bad
import demo.counter as counter
fn use_counter(handle: Object[Counter]) -> Int:
    return handle.reset()
"""
    root = parse_ast(source)
    manifest = _manifest_with_counter()
    result = analyze_ast(root, external_modules={"counter": manifest})
    assert any(d.code == "V1081" for d in result.diagnostics)
    assert any("reset" in d.message for d in result.diagnostics)


def test_object_method_arity_mismatch_is_rejected() -> None:
    source = """module object_methods_arity
import demo.counter as counter
fn use_counter(handle: Object[Counter]) -> Int !{State}:
    return handle.increment()
"""
    root = parse_ast(source)
    manifest = _manifest_with_counter()
    result = analyze_ast(root, external_modules={"counter": manifest})
    assert any(d.code == "V1082" for d in result.diagnostics)
