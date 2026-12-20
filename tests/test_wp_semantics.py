from __future__ import annotations

from collections.abc import Mapping

from verity.frontend.parser import parse_ast
from verity.ir import (
    IRAssert,
    IRBinary,
    IRBinding,
    IRIf,
    IRLiteral,
    IRModule,
    IRResult,
    IRReturn,
    IRUnary,
    IRVariable,
    SymbolId,
)
from verity.ir_lowering import lower_ast
from verity.verification.wp import (
    BoolConstant,
    Conjunction,
    Formula,
    Implication,
    Negation,
    Predicate,
    generate_weakest_preconditions,
)


def _eval_expression(node, environment: Mapping[SymbolId, int | bool], result=None):
    if isinstance(node, IRLiteral):
        return node.value
    if isinstance(node, IRVariable):
        return environment[node.symbol_id]
    if isinstance(node, IRResult):
        if result is None:
            raise AssertionError("unsubstituted result placeholder")
        return result
    if isinstance(node, IRUnary):
        value = _eval_expression(node.operand, environment, result)
        return -value if node.operator == "-" else not value
    if isinstance(node, IRBinary):
        left = _eval_expression(node.left, environment, result)
        if node.operator == "and":
            return bool(left) and bool(
                _eval_expression(node.right, environment, result)
            )
        if node.operator == "or":
            return bool(left) or bool(
                _eval_expression(node.right, environment, result)
            )
        right = _eval_expression(node.right, environment, result)
        operations = {
            "+": lambda: left + right,
            "-": lambda: left - right,
            "*": lambda: left * right,
            "//": lambda: left // right,
            "%": lambda: left % right,
            "and": lambda: left and right,
            "or": lambda: left or right,
            "==": lambda: left == right,
            "!=": lambda: left != right,
            "<": lambda: left < right,
            "<=": lambda: left <= right,
            ">": lambda: left > right,
            ">=": lambda: left >= right,
        }
        return operations[node.operator]()
    raise TypeError(type(node).__name__)


def _eval_formula(formula: Formula, environment: Mapping[SymbolId, int | bool]) -> bool:
    if isinstance(formula, BoolConstant):
        return formula.value
    if isinstance(formula, Predicate):
        return bool(_eval_expression(formula.expression, environment))
    if isinstance(formula, Negation):
        return not _eval_formula(formula.operand, environment)
    if isinstance(formula, Conjunction):
        return all(_eval_formula(item, environment) for item in formula.terms)
    if isinstance(formula, Implication):
        return not _eval_formula(formula.antecedent, environment) or _eval_formula(
            formula.consequent, environment
        )
    raise TypeError(type(formula).__name__)


def _execute(statements, environment: dict[SymbolId, int | bool]):
    for statement in statements:
        if isinstance(statement, IRBinding):
            environment[statement.symbol_id] = _eval_expression(
                statement.value, environment
            )
        elif isinstance(statement, IRAssert):
            if not _eval_expression(statement.condition, environment):
                return False, None
        elif isinstance(statement, IRIf):
            branch = statement.then_body if _eval_expression(
                statement.condition, environment
            ) else statement.else_body
            succeeded, value = _execute(branch, environment)
            if not succeeded or value is not None:
                return succeeded, value
        elif isinstance(statement, IRReturn):
            return True, _eval_expression(statement.value, environment)
        else:
            # Assignment is intentionally covered by the branch fixture below.
            from verity.ir import IRAssignment

            if isinstance(statement, IRAssignment):
                environment[statement.symbol_id] = _eval_expression(
                    statement.value, environment
                )
            else:
                raise TypeError(type(statement).__name__)
    return True, None


def _check_against_execution(source: str, inputs: tuple[tuple[int | bool, ...], ...]):
    module: IRModule = lower_ast(parse_ast(source))
    function = module.functions[0]
    generated = generate_weakest_preconditions(function, module=module)
    assert generated.complete
    contract_condition = generated.conditions[1].formula

    for values in inputs:
        environment = {
            parameter.symbol_id: value
            for parameter, value in zip(function.parameters, values, strict=True)
        }
        precondition = all(
            _eval_expression(clause, environment) for clause in function.requires
        )
        if not precondition:
            expected = True
        else:
            try:
                succeeded, returned = _execute(function.body, dict(environment))
                expected = succeeded and returned is not None and all(
                    _eval_expression(clause, environment, returned)
                    for clause in function.ensures
                )
            except ZeroDivisionError:
                expected = False
        actual = _eval_formula(contract_condition, environment)
        assert actual is expected, f"input={values}, expected={expected}, actual={actual}"


def test_wp_matches_execution_for_sequential_mutation() -> None:
    source = """module sequential

fn increment(value: Int) -> Int:
    requires value >= -3
    ensures result == value + 1
    var current: Int = value
    current = current + 1
    return current
"""
    _check_against_execution(source, tuple((value,) for value in range(-3, 5)))


def test_wp_matches_execution_for_both_conditional_branches_and_assertions() -> None:
    source = """module branching

fn select(flag: Bool, value: Int) -> Int:
    requires value >= -2
    ensures result >= 0
    var selected: Int = value
    if flag:
        selected = selected + 3
    else:
        assert selected >= 0
    return selected
"""
    inputs = tuple(
        (flag, value)
        for flag in (False, True)
        for value in range(-2, 4)
    )
    _check_against_execution(source, inputs)



def test_wp_matches_short_circuit_definedness_for_and_and_or() -> None:
    and_source = """module short_circuit_and

fn guarded(flag: Bool) -> Bool:
    requires not flag
    ensures result == false
    return flag and (1 // 0 == 0)
"""
    or_source = """module short_circuit_or

fn guarded(flag: Bool) -> Bool:
    requires flag
    ensures result == true
    return flag or (1 // 0 == 0)
"""
    _check_against_execution(and_source, ((False,), (True,)))
    _check_against_execution(or_source, ((False,), (True,)))
