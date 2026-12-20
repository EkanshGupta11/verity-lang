from __future__ import annotations

import pytest

from verity.frontend.parser import VeritySyntaxError, parse_ast, parse_source


def test_parses_simple_typed_function() -> None:
    tree = parse_source(
        """module sample

fn add(a: Int, b: Int) -> Int:
    return a + b
"""
    )
    assert tree.data == "start"


def test_parses_contract_clauses() -> None:
    tree = parse_source(
        """module arithmetic

fn nonnegative_square(value: Int) -> Int:
    requires value >= 0
    ensures result >= 0
    return value * value
"""
    )
    assert tree.data == "start"


def test_parses_immutable_and_mutable_bindings() -> None:
    parse_source(
        """module bindings

fn calculate(value: Int) -> Int:
    let base: Int = value
    var result: Int = base
    result = result + 1
    return result
"""
    )


def test_rejects_missing_return_type() -> None:
    with pytest.raises(VeritySyntaxError):
        parse_source(
            """module invalid

fn broken(value: Int):
    return value
"""
        )


def test_rejects_tab_indentation() -> None:
    with pytest.raises(VeritySyntaxError):
        parse_source("module invalid\n\nfn broken() -> Int:\n\treturn 1\n")


def test_builds_source_located_ast() -> None:
    tree = parse_ast(
        """module sample

fn add(value: Int) -> Int:
    return value + 1
""",
        filename="sample.vpy",
    )
    nodes = []

    def walk(node):
        nodes.append(node)
        for child in node.children:
            walk(child)

    walk(tree)
    function = next(node for node in nodes if node.kind == "function_decl")
    parameter_name = next(
        node for node in nodes
        if node.kind == "token:NAME" and node.value == "value"
    )
    assert tree.kind == "start"
    assert function.span.start_line == 3
    assert parameter_name.span.start_line == 3
    assert function.span.start_offset < function.span.end_offset


from verity.frontend.semantic import analyze_ast


def _analyze(source: str):
    return analyze_ast(parse_ast(source, filename="test.vpy"))


def test_semantics_accepts_well_typed_function_and_result_contract() -> None:
    result = _analyze(
        """module sample

fn increment(value: Int) -> Int:
    requires value >= 0
    ensures result > value
    return value + 1
"""
    )
    assert result.ok, result.diagnostics


def test_semantics_rejects_undefined_names() -> None:
    result = _analyze(
        """module sample

fn broken(value: Int) -> Int:
    return missing + value
"""
    )
    assert any(item.code == "V1001" for item in result.diagnostics)


def test_semantics_rejects_type_mismatch_and_immutable_assignment() -> None:
    result = _analyze(
        """module sample

fn broken(value: Int) -> Int:
    let fixed: Int = value
    fixed = 2
    let invalid: Bool = 42
    return fixed
"""
    )
    codes = {item.code for item in result.diagnostics}
    assert "V1006" in codes
    assert "V1007" in codes


def test_semantics_checks_boolean_conditions_and_loop_invariants() -> None:
    result = _analyze(
        """module sample

fn broken(value: Int) -> Int:
    if value:
        assert value
    while value:
        invariant value
        value = value - 1
    return value
"""
    )
    assert sum(item.code == "V1003" for item in result.diagnostics) >= 3


def test_semantics_requires_all_if_branches_to_return() -> None:
    accepted = _analyze(
        """module sample

fn choose(flag: Bool) -> Int:
    if flag:
        return 1
    else:
        return 2
"""
    )
    rejected = _analyze(
        """module sample

fn choose(flag: Bool) -> Int:
    if flag:
        return 1
    return 2
"""
    )
    assert accepted.ok, accepted.diagnostics
    assert rejected.ok, rejected.diagnostics


def test_semantics_rejects_missing_return_path() -> None:
    result = _analyze(
        """module sample

fn maybe(flag: Bool) -> Int:
    if flag:
        return 1
"""
    )
    assert any(item.code == "V1012" for item in result.diagnostics)
