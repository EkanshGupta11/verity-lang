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



def test_syntax_error_exposes_structured_source_coordinates() -> None:
    source = "\n".join(("module sample", "", "fn broken( -> Int:", ""))
    with pytest.raises(VeritySyntaxError) as captured:
        parse_source(source, filename="broken.vpy")

    error = captured.value
    assert error.line == 3
    assert error.column is not None
    assert error.end_line == error.line
    assert error.end_column == error.column + 1


def test_tab_indentation_error_exposes_structured_source_coordinates() -> None:
    source = "\n".join(
        ("module sample", "", "fn broken() -> Int:", "\treturn 1", "")
    )
    with pytest.raises(VeritySyntaxError) as captured:
        parse_source(source)

    error = captured.value
    assert error.line == 4
    assert error.column == 1
    assert error.end_line == 4
    assert error.end_column == 2
