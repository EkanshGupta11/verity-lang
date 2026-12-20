from dataclasses import replace

import pytest

from verity.frontend.parser import parse_ast
from verity.ir import IRBinary, IRLiteral, IRVariable, SymbolId
from verity.ir_lowering import lower_ast
from verity.verification.wp import (
    Conjunction,
    Implication,
    Predicate,
    WPGenerationError,
    generate_weakest_preconditions,
)


def _generate(source: str):
    module = lower_ast(parse_ast(source))
    return module, generate_weakest_preconditions(module.functions[0], module=module)


def _formulas(formula):
    yield formula
    if isinstance(formula, Conjunction):
        for term in formula.terms:
            yield from _formulas(term)
    elif isinstance(formula, Implication):
        yield from _formulas(formula.antecedent)
        yield from _formulas(formula.consequent)


def _predicates(conditions):
    for condition in conditions:
        for item in _formulas(condition.formula):
            if isinstance(item, Predicate):
                yield item.expression


def test_generates_contract_obligations_for_a_simple_function() -> None:
    _, result = _generate(
        """module identity

fn identity(value: Int) -> Int:
    requires value >= 0
    ensures result >= 0
    return value
"""
    )
    assert result.complete
    assert [item.kind for item in result.conditions] == [
        "precondition_definedness",
        "function_contract",
    ]
    contract_formula = result.conditions[1].formula
    assert isinstance(contract_formula, Implication)


def test_return_substitutes_result_and_tracks_division_definedness() -> None:
    _, result = _generate(
        """module division

fn quotient(left: Int, right: Int) -> Int:
    ensures result >= 0
    return left // right
"""
    )
    assert result.complete
    comparisons = [
        item for item in _predicates(result.conditions)
        if isinstance(item, IRBinary) and item.operator == "!="
    ]
    assert comparisons, "division-by-zero definedness must become a VC predicate"
    assert all(not isinstance(item, IRLiteral) for item in _predicates(result.conditions))


def test_generates_loop_guard_preservation_and_exit_conditions() -> None:
    _, result = _generate(
        """module countdown

fn countdown(value: Int) -> Int:
    requires value >= 0
    ensures result >= 0
    var remaining: Int = value
    while remaining > 0:
        invariant remaining >= 0
        remaining = remaining - 1
    return remaining
"""
    )
    assert result.complete
    kinds = [item.kind for item in result.conditions]
    assert "loop_guard_definedness" in kinds
    assert "loop_invariant_preservation" in kinds
    assert "loop_exit" in kinds


def test_loop_without_invariant_is_incomplete_not_a_proof() -> None:
    _, result = _generate(
        """module unbounded

fn spin(value: Int) -> Int:
    var current: Int = value
    while current > 0:
        current = current - 1
    return current
"""
    )
    assert not result.complete
    assert any("no invariant" in item for item in result.unsupported)


def test_string_theory_is_marked_unsupported() -> None:
    _, result = _generate(
        """module strings

fn identity(value: String) -> String:
    ensures result == value
    return value
"""
    )
    assert not result.complete
    assert any("String theory" in item for item in result.unsupported)


def test_loop_body_return_is_fail_closed() -> None:
    _, result = _generate(
        """module early_exit

fn maybe_return(flag: Bool, value: Int) -> Int:
    while flag:
        invariant value >= 0
        return value
    return value
"""
    )
    assert not result.complete
    assert any("return inside a loop" in item for item in result.unsupported)


def test_rejects_malformed_ir_before_generating_conditions() -> None:
    module = lower_ast(
        parse_ast(
            """module malformed

fn identity(value: Int) -> Int:
    return value
"""
        )
    )
    function = module.functions[0]
    returned = function.body[0]
    broken_return = replace(
        returned,
        value=IRVariable(SymbolId(999), "missing", returned.value.type, returned.value.span),
    )
    broken_function = replace(function, body=(broken_return,))
    broken_module = replace(module, functions=(broken_function,))
    with pytest.raises(WPGenerationError, match="invalid typed IR"):
        generate_weakest_preconditions(broken_function, module=broken_module)


def test_conditional_wp_uses_both_branch_obligations() -> None:
    _, result = _generate(
        """module branch_wp

fn choose(flag: Bool, value: Int) -> Int:
    requires value >= 0
    ensures result >= 0
    var selected: Int = value
    if flag:
        selected = selected + 1
    else:
        assert selected >= 0
    return selected
"""
    )
    assert result.complete
    function_condition = result.conditions[1].formula
    assert isinstance(function_condition, Implication)
    assert any(
        isinstance(item, Implication)
        for item in _formulas(function_condition.consequent)
    )
