from __future__ import annotations

import pytest

from verity.frontend.parser import parse_ast
from verity.ir_v03_body import (
    IRV03Assert,
    IRV03Assign,
    IRV03Binary,
    IRV03Binding,
    IRV03Borrow,
    IRV03Call,
    IRV03Compare,
    IRV03Constructor,
    IRV03ConstructorPattern,
    IRV03If,
    IRV03Match,
    IRV03Move,
    IRV03OwnershipPhi,
    IRV03RefinementCheck,
    IRV03Release,
    IRV03Return,
    IRV03Unary,
    IRV03While,
    validate_body_module,
)
from verity.ir_v03_lowering import IRV03LoweringError, lower_ast_v03
from verity.types import INT


def test_lowers_primitive_function_to_valid_typed_ir_v03() -> None:
    source = """module identity

fn identity(value: Int) -> Int:
    let copied: Int = value
    return copied
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    assert module.declarations.functions[0].name == "identity"
    assert module.declarations.functions[0].parameter_types == (INT,)
    assert isinstance(module.bodies[0].body[0], IRV03Binding)
    assert isinstance(module.bodies[0].body[1], IRV03Return)


def test_lowers_boolean_conditional_with_branch_local_scopes() -> None:
    source = """module choose

fn choose(flag: Bool, value: Int) -> Int:
    if flag:
        let selected: Int = value
        return selected
    else:
        return value
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    assert isinstance(module.bodies[0].body[0], IRV03If)


def test_lowers_arithmetic_and_unary_expressions() -> None:
    source = """module arithmetic

fn calculate(value: Int) -> Int:
    let adjusted: Int = -value + 3 * 2
    return adjusted
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    binding = module.bodies[0].body[0]
    assert isinstance(binding, IRV03Binding)
    assert isinstance(binding.value, IRV03Binary)
    assert isinstance(binding.value.left, IRV03Unary)
    assert isinstance(binding.value.right, IRV03Binary)


def test_lowers_boolean_operators() -> None:
    source = """module logic

fn negate_and(flag: Bool, other: Bool) -> Bool:
    return not flag and other
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    expression = module.bodies[0].body[0].value
    assert isinstance(expression, IRV03Binary)
    assert expression.operator == "and"
    assert isinstance(expression.left, IRV03Unary)


def test_lowers_pure_function_contracts_with_result_identity() -> None:
    source = """module contracted

fn increment(value: Int) -> Int:
    requires value > 0
    ensures result > value
    return value + 1
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    body = module.bodies[0]
    assert len(body.requires) == 1
    assert len(body.ensures) == 1
    assert body.result_symbol is not None


def test_lowers_generic_function_calls_with_explicit_type_arguments() -> None:
    source = """module generic

fn identity[T](value: T) -> T:
    return value

fn use(value: Int) -> Int:
    return identity(value)
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    call = module.bodies[1].body[0].value
    assert isinstance(call, IRV03Call)
    assert call.type_arguments == (INT,)


def test_lowers_generic_adt_constructors_and_exhaustive_matches() -> None:
    source = """module maybe

type Maybe[T] = Nothing | Just(value: T)

fn wrap(value: Int) -> Maybe[Int]:
    return Just(value)

fn unwrap(value: Maybe[Int]) -> Int:
    match value:
        case Just(item):
            return item
        case Nothing:
            return 0
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    constructor = module.bodies[0].body[0].value
    assert isinstance(constructor, IRV03Constructor)
    assert constructor.result_type.constructor == "Maybe"
    match = module.bodies[1].body[0]
    assert isinstance(match, IRV03Match)
    assert isinstance(match.cases[0].pattern, IRV03ConstructorPattern)
    assert len(match.cases[0].pattern.binders) == 1



def test_lowers_comparisons_for_conditions_and_results() -> None:
    source = """module comparisons

fn is_positive(value: Int) -> Bool:
    return value > 0
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    expression = module.bodies[0].body[0].value
    assert isinstance(expression, IRV03Compare)
    assert expression.operator == ">"



def test_lowers_mutable_assignment_to_original_symbol_identity() -> None:
    source = """module mutation

fn increment(value: Int) -> Int:
    var current: Int = value
    current = current + 1
    return current
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    binding, assignment, result = module.bodies[0].body
    assert isinstance(binding, IRV03Binding) and binding.mutable
    assert isinstance(assignment, IRV03Assign)
    assert assignment.symbol_id == binding.symbol_id
    assert isinstance(result, IRV03Return)


def test_rejects_assignment_to_immutable_binding_during_semantic_analysis() -> None:
    source = """module immutable

fn invalid(value: Int) -> Int:
    let current: Int = value
    current = 2
    return current
"""
    with pytest.raises(IRV03LoweringError, match="V1007"):
        lower_ast_v03(parse_ast(source))


def test_rejects_assignment_to_parameter() -> None:
    source = """module parameter

fn invalid(value: Int) -> Int:
    value = 2
    return value
"""
    with pytest.raises(IRV03LoweringError, match="V1007"):
        lower_ast_v03(parse_ast(source))



def test_lowers_loop_condition_invariants_and_mutating_body() -> None:
    source = """module loops

fn countdown(value: Int) -> Int:
    var count: Int = value
    while count > 0:
        invariant count >= 0
        count = count - 1
    return count
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    binding, loop, result = module.bodies[0].body
    assert isinstance(binding, IRV03Binding)
    assert isinstance(loop, IRV03While)
    assert len(loop.invariants) == 1
    assert isinstance(result, IRV03Return)


def test_loop_body_does_not_leak_local_symbols() -> None:
    source = """module loop_scope

fn invalid(value: Int) -> Int:
    while value > 0:
        let inner: Int = value
    return inner
"""
    with pytest.raises(IRV03LoweringError, match="V1001|undefined name"):
        lower_ast_v03(parse_ast(source))



def test_lowers_assertion_statement() -> None:
    source = """module assertions

fn require_positive(value: Int) -> Int:
    assert value > 0
    return value
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    assertion = module.bodies[0].body[0]
    assert isinstance(assertion, IRV03Assert)



def test_lowers_direct_function_calls_across_declaration_order() -> None:
    source = """module calls

fn main(value: Int) -> Int:
    return increment(value)

fn increment(value: Int) -> Int:
    return value + 1
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    call = module.bodies[0].body[0].value
    assert isinstance(call, IRV03Call)
    assert call.function_id == module.declarations.functions[1].function_id
    assert call.arguments


def test_rejects_calls_to_unknown_or_unsupported_targets() -> None:
    source = """module calls

fn main(value: Int) -> Int:
    return external(value)
"""
    with pytest.raises(IRV03LoweringError, match="V1024|unknown function|not a supported"):
        lower_ast_v03(parse_ast(source))



def test_lowers_option_and_result_constructors_and_matches() -> None:
    source = """module builtins

fn present(value: Int) -> Option[Int]:
    return Some(value)

fn absent() -> Option[Int]:
    return None()

fn unwrap(value: Option[Int]) -> Int:
    match value:
        case Some(item):
            return item
        case None:
            return 0

fn success(value: Int) -> Result[Int, String]:
    return Ok(value)
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    assert isinstance(module.bodies[0].body[0].value, IRV03Constructor)
    assert isinstance(module.bodies[1].body[0].value, IRV03Constructor)
    assert isinstance(module.bodies[2].body[0], IRV03Match)
    assert isinstance(module.bodies[3].body[0].value, IRV03Constructor)



def test_lowers_refinement_types_to_explicit_proof_obligations() -> None:
    source = """module refinements

fn check_local(value: Int) -> Int:
    let checked: Int where value > 0 = value
    return checked

fn check_parameter(value: Int where value > 0) -> Int:
    return value
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    local_binding = module.bodies[0].body[0]
    parameter_guard = module.bodies[1].body[0]
    assert isinstance(local_binding, IRV03Binding)
    assert isinstance(local_binding.value, IRV03RefinementCheck)
    assert isinstance(parameter_guard, IRV03Binding)
    assert isinstance(parameter_guard.value, IRV03RefinementCheck)


def test_lowers_refined_function_return_obligation() -> None:
    source = """module refined_return

fn positive(value: Int) -> Int where value > 0:
    return value
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    returned = module.bodies[0].body[0].value
    assert isinstance(returned, IRV03RefinementCheck)



def test_lowers_moves_borrows_and_release_into_ownership_ir() -> None:
    source = """module ownership

fn transfer(value: Int) -> Int:
    let moved = move(value)
    return moved

fn read_after_borrow(value: Int) -> Int:
    let reference = borrow(value)
    release(reference)
    return value

fn write_after_borrow(value: Int) -> Int:
    let reference = borrow_mut(value)
    release(reference)
    return value
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    assert isinstance(module.bodies[0].body[0].value, IRV03Move)
    assert isinstance(module.bodies[1].body[0].value, IRV03Borrow)
    assert isinstance(module.bodies[1].body[1], IRV03Release)
    assert isinstance(module.bodies[2].body[0].value, IRV03Borrow)
    assert module.bodies[2].body[0].value.mutable


def test_rejects_owner_access_while_mutably_borrowed() -> None:
    source = """module invalid_borrow

fn invalid(value: Int) -> Int:
    let reference = borrow_mut(value)
    return value
"""
    with pytest.raises(IRV03LoweringError, match="V1052|ownership"):
        lower_ast_v03(parse_ast(source))



def test_lowers_branch_dependent_moves_with_ownership_phi() -> None:
    source = """module ownership_phi

fn choose(condition: Bool, left: Int, right: Int) -> Int:
    var selected: Int = 0
    if condition:
        selected = move(left)
    else:
        selected = move(right)
    return selected
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    assert isinstance(module.bodies[0].body[1], IRV03If)
    phi = module.bodies[0].body[2]
    assert isinstance(phi, IRV03OwnershipPhi)
    assert set(phi.merged_moved) == set(phi.then_moved) | set(phi.else_moved)
    assert len(phi.then_moved) == 1
    assert len(phi.else_moved) == 1

def test_lowers_nominal_field_access_and_receiver_method_dispatch() -> None:
    source = """module nominal_lowering

type Point = Point(x: Int, y: Int)

fn sum(self: Point) -> Int:
    return self.x + self.y

fn main() -> Int:
    let point: Point = Point(19, 23)
    return point.sum()
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    assert len(module.declarations.functions) == 3
    main_call = module.bodies[1].body[-1].value
    assert isinstance(main_call, IRV03Call)
    assert main_call.arguments
    assert any(item.name.startswith("__verity_nominal_get_Point_") for item in module.declarations.functions)
