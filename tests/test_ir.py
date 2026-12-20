from __future__ import annotations

import pytest

from verity.frontend.parser import parse_ast
from verity.ir import IRBinary, IRIf, IRReturn, IRWhile
from verity.ir_lowering import IRLoweringError, lower_ast


def test_lowers_typed_function_and_contracts() -> None:
    module = lower_ast(
        parse_ast(
            """module arithmetic

fn increment(value: Int) -> Int:
    requires value >= 0
    ensures result > value
    return value + 1
"""
        )
    )

    assert module.name == "arithmetic"
    assert len(module.functions) == 1
    function = module.functions[0]
    assert function.name == "increment"
    assert len(function.parameters) == 1
    assert function.parameters[0].type.value == "Int"
    assert len(function.requires) == 1
    assert len(function.ensures) == 1
    returned = function.body[0]
    assert isinstance(returned, IRReturn)
    assert isinstance(returned.value, IRBinary)
    assert returned.value.operator == "+"
    assert returned.value.type.value == "Int"


def test_lowers_if_and_loop_control_flow() -> None:
    module = lower_ast(
        parse_ast(
            """module control

fn calculate(flag: Bool, count: Int) -> Int:
    var total: Int = count
    if flag:
        total = total + 1
    else:
        total = total - 1
    while total > 0:
        invariant total >= 0
        total = total - 1
    return total
"""
        )
    )
    body = module.functions[0].body
    assert isinstance(body[1], IRIf)
    assert len(body[1].then_body) == 1
    assert len(body[1].else_body) == 1
    assert isinstance(body[2], IRWhile)
    assert len(body[2].invariants) == 1
    assert isinstance(body[3], IRReturn)


def test_refuses_to_lower_semantically_invalid_program() -> None:
    tree = parse_ast(
        """module invalid

fn broken() -> Int:
    return unknown
"""
    )
    with pytest.raises(IRLoweringError, match="semantic errors"):
        lower_ast(tree)


def test_preserves_source_spans_in_ir() -> None:
    module = lower_ast(
        parse_ast(
            """module sample

fn identity(value: Int) -> Int:
    return value
"""
        )
    )
    statement = module.functions[0].body[0]
    assert statement.span.start_line == 4
    assert statement.span.start_offset < statement.span.end_offset
