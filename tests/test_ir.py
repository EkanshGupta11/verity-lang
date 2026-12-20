from __future__ import annotations

import pytest

from verity.frontend.parser import parse_ast
from verity.ir import (
    IRAssert,
    IRAssignment,
    IRBinding,
    IRIf,
    IRResult,
    IRReturn,
    IRVariable,
    IRWhile,
    SymbolId,
)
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
    assert module.schema_version == "0.2"
    assert len(module.functions) == 1
    function = module.functions[0]
    assert function.name == "increment"
    assert len(function.parameters) == 1
    assert function.parameters[0].type.value == "Int"
    assert isinstance(function.requires[0].left, IRVariable)
    assert function.requires[0].left.symbol_id == function.parameters[0].symbol_id
    assert isinstance(function.ensures[0].left, IRResult)
    returned = function.body[0]
    assert isinstance(returned, IRReturn)
    assert returned.value.left.symbol_id == function.parameters[0].symbol_id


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


def test_symbol_ids_distinguish_shadowed_bindings_and_references() -> None:
    source = """module shadowing

fn choose(flag: Bool, value: Int) -> Int:
    var total: Int = value
    if flag:
        let total: Int = 10
        assert total > 0
    else:
        let total: Int = 20
        assert total > 0
    total = total + 1
    return total
"""
    module = lower_ast(parse_ast(source))
    function = module.functions[0]
    outer = function.body[0]
    branch = function.body[1]
    assignment = function.body[2]
    returned = function.body[3]

    assert isinstance(outer, IRBinding)
    assert isinstance(branch, IRIf)
    assert isinstance(branch.then_body[0], IRBinding)
    assert isinstance(branch.else_body[0], IRBinding)
    then_binding = branch.then_body[0]
    else_binding = branch.else_body[0]
    assert isinstance(branch.then_body[1], IRAssert)
    assert isinstance(branch.else_body[1], IRAssert)
    assert isinstance(assignment, IRAssignment)
    assert isinstance(returned, IRReturn)

    identities = {
        outer.symbol_id,
        then_binding.symbol_id,
        else_binding.symbol_id,
    }
    assert len(identities) == 3
    assert branch.then_body[1].condition.left.symbol_id == then_binding.symbol_id
    assert branch.else_body[1].condition.left.symbol_id == else_binding.symbol_id
    assert assignment.symbol_id == outer.symbol_id
    assert assignment.value.left.symbol_id == outer.symbol_id
    assert returned.value.symbol_id == outer.symbol_id


def test_symbol_ids_are_deterministic_for_identical_source() -> None:
    source = """module stable

fn add(value: Int) -> Int:
    let copy: Int = value
    return copy
"""
    first = lower_ast(parse_ast(source))
    second = lower_ast(parse_ast(source))
    first_function = first.functions[0]
    second_function = second.functions[0]
    assert first_function.parameters[0].symbol_id == second_function.parameters[0].symbol_id
    first_binding = first_function.body[0]
    second_binding = second_function.body[0]
    assert isinstance(first_binding, IRBinding)
    assert isinstance(second_binding, IRBinding)
    assert first_binding.symbol_id == second_binding.symbol_id
    assert first_binding.symbol_id != first_function.parameters[0].symbol_id
    assert isinstance(first_binding.symbol_id, SymbolId)


def test_symbol_ids_are_unique_across_functions_in_a_module() -> None:
    module = lower_ast(
        parse_ast(
            """module identities

fn first(value: Int) -> Int:
    let copy: Int = value
    return copy

fn second(value: Int) -> Int:
    let copy: Int = value
    return copy
"""
        )
    )
    identities = []
    for function in module.functions:
        identities.extend(parameter.symbol_id for parameter in function.parameters)
        identities.extend(
            statement.symbol_id
            for statement in function.body
            if isinstance(statement, IRBinding)
        )
    assert len(identities) == len(set(identities))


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



def test_postcondition_result_is_distinct_from_parameter_named_result() -> None:
    module = lower_ast(
        parse_ast(
            """module result_binding

fn identity(result: Int) -> Int:
    ensures result > 0
    return result
"""
        )
    )
    function = module.functions[0]
    assert isinstance(function.ensures[0].left, IRResult)
    assert isinstance(function.body[0], IRReturn)
    assert isinstance(function.body[0].value, IRVariable)
    assert function.body[0].value.symbol_id == function.parameters[0].symbol_id


def test_lowers_inferred_primitive_local_binding() -> None:
    module = lower_ast(
        parse_ast(
            """module inferred_local

fn main() -> Int:
    let answer = 42
    return answer
"""
        )
    )
    binding = module.functions[0].body[0]
    assert isinstance(binding, IRBinding)
    assert binding.type.value == "Int"


def test_refuses_to_lower_generic_function_until_ir_supports_generics() -> None:
    with pytest.raises(IRLoweringError, match="generic function"):
        lower_ast(
            parse_ast(
                """module generic

fn identity[T](value: T) -> T:
    return value
"""
            )
        )


def test_refuses_to_lower_function_calls_until_ir_supports_calls() -> None:
    with pytest.raises(IRLoweringError, match="function and constructor calls"):
        lower_ast(
            parse_ast(
                """module calls

fn identity(value: Int) -> Int:
    return value

fn main() -> Int:
    return identity(1)
"""
            )
        )


def test_refuses_to_lower_adt_declarations_until_ir_supports_sum_types() -> None:
    with pytest.raises(IRLoweringError, match="algebraic data type"):
        lower_ast(
            parse_ast(
                """module adts

type Color = Red | Blue

fn main() -> Int:
    return 1
"""
            )
        )


def test_refuses_to_drop_declared_function_effects_during_lowering() -> None:
    with pytest.raises(IRLoweringError, match="function effects"):
        lower_ast(
            parse_ast(
                """module effects

fn task() -> Int !{IO}:
    return 1
"""
            )
        )


def test_refuses_to_lower_refinement_types_until_ir_preserves_obligations() -> None:
    with pytest.raises(IRLoweringError, match="refined parameter"):
        lower_ast(
            parse_ast(
                """module refined_ir

fn positive(value: Int where value > 0) -> Int:
    return value
"""
            )
        )


def test_refuses_to_lower_ownership_operations_until_ir_preserves_them() -> None:
    with pytest.raises(IRLoweringError, match="function and constructor calls"):
        lower_ast(
            parse_ast(
                """module ownership

fn consume(resource: Int) -> Int:
    let moved = move(resource)
    return moved
"""
            )
        )
