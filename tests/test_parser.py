from __future__ import annotations

import pytest

from verity.frontend.parser import VeritySyntaxError, parse_source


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
