"""Definedness-aware weakest-precondition generation for Verity IR.

This module builds source-located logical obligations only. It does not invoke
an SMT solver and must never be interpreted as a proof result.
"""

from __future__ import annotations

from dataclasses import dataclass

from verity.frontend.ast import SourceSpan
from verity.frontend.semantic import VerityType
from verity.ir import (
    IRAssert,
    IRAssignment,
    IRBinary,
    IRBinding,
    IRExpression,
    IRFunction,
    IRIf,
    IRLiteral,
    IRModule,
    IRResult,
    IRReturn,
    IRStatement,
    IRUnary,
    IRVariable,
    IRWhile,
)
from verity.verification.ir_validation import IRValidationDiagnostic, validate_ir
from verity.verification.substitution import substitute_expression


@dataclass(frozen=True, slots=True)
class BoolConstant:
    value: bool
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class Predicate:
    expression: IRExpression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class Negation:
    operand: Formula
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class Conjunction:
    terms: tuple[Formula, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class Implication:
    antecedent: Formula
    consequent: Formula
    span: SourceSpan


Formula = BoolConstant | Predicate | Negation | Conjunction | Implication


@dataclass(frozen=True, slots=True)
class VerificationCondition:
    kind: str
    formula: Formula
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class WeakestPreconditionResult:
    conditions: tuple[VerificationCondition, ...]
    complete: bool
    unsupported: tuple[str, ...]
    input_diagnostics: tuple[IRValidationDiagnostic, ...] = ()


class WPGenerationError(ValueError):
    """Raised when malformed IR cannot safely enter WP generation."""


def _and(terms: tuple[Formula, ...] | list[Formula], span: SourceSpan) -> Formula:
    flattened: list[Formula] = []
    for term in terms:
        if isinstance(term, BoolConstant):
            if not term.value:
                return term
            continue
        if isinstance(term, Conjunction):
            flattened.extend(term.terms)
        else:
            flattened.append(term)
    if not flattened:
        return BoolConstant(True, span)
    if len(flattened) == 1:
        return flattened[0]
    return Conjunction(tuple(flattened), span)


def _not(formula: Formula, span: SourceSpan) -> Formula:
    if isinstance(formula, BoolConstant):
        return BoolConstant(not formula.value, span)
    if isinstance(formula, Negation):
        return formula.operand
    return Negation(formula, span)


def _implies(left: Formula, right: Formula, span: SourceSpan) -> Formula:
    return Implication(left, right, span)


def _defined(expression: IRExpression) -> Formula:
    if isinstance(expression, (IRLiteral, IRVariable, IRResult)):
        return BoolConstant(True, expression.span)
    if isinstance(expression, IRUnary):
        return _defined(expression.operand)
    if isinstance(expression, IRBinary):
        left_defined = _defined(expression.left)
        right_defined = _defined(expression.right)
        if expression.operator == "and":
            # Python evaluates the right operand only when the left is true.
            return _and(
                [
                    left_defined,
                    _implies(
                        Predicate(expression.left, expression.left.span),
                        right_defined,
                        expression.span,
                    ),
                ],
                expression.span,
            )
        if expression.operator == "or":
            # Python evaluates the right operand only when the left is false.
            return _and(
                [
                    left_defined,
                    _implies(
                        _not(
                            Predicate(expression.left, expression.left.span),
                            expression.span,
                        ),
                        right_defined,
                        expression.span,
                    ),
                ],
                expression.span,
            )
        parts = [left_defined, right_defined]
        if expression.operator in {"//", "%"}:
            zero = IRLiteral(0, VerityType.INT, expression.right.span)
            nonzero = IRBinary(
                "!=", expression.right, zero, VerityType.BOOL, expression.right.span
            )
            parts.append(Predicate(nonzero, expression.right.span))
        return _and(parts, expression.span)
    raise WPGenerationError(f"unsupported expression node: {type(expression).__name__}")


def _formula_defined(formula: Formula) -> Formula:
    if isinstance(formula, BoolConstant):
        return BoolConstant(True, formula.span)
    if isinstance(formula, Predicate):
        return _defined(formula.expression)
    if isinstance(formula, Negation):
        return _formula_defined(formula.operand)
    if isinstance(formula, Conjunction):
        return _and([_formula_defined(item) for item in formula.terms], formula.span)
    if isinstance(formula, Implication):
        return _and(
            [
                _formula_defined(formula.antecedent),
                _formula_defined(formula.consequent),
            ],
            formula.span,
        )
    raise WPGenerationError(f"unsupported formula node: {type(formula).__name__}")


def _substitute_formula(
    formula: Formula,
    replacements: dict,
    *,
    result_replacement: IRExpression | None = None,
) -> Formula:
    if isinstance(formula, BoolConstant):
        return formula
    if isinstance(formula, Predicate):
        expression = substitute_expression(
            formula.expression,
            replacements,
            result_replacement=result_replacement,
        )
        return Predicate(expression, formula.span)
    if isinstance(formula, Negation):
        return Negation(
            _substitute_formula(
                formula.operand, replacements, result_replacement=result_replacement
            ),
            formula.span,
        )
    if isinstance(formula, Conjunction):
        return Conjunction(
            tuple(
                _substitute_formula(
                    item, replacements, result_replacement=result_replacement
                )
                for item in formula.terms
            ),
            formula.span,
        )
    if isinstance(formula, Implication):
        return Implication(
            _substitute_formula(
                formula.antecedent, replacements, result_replacement=result_replacement
            ),
            _substitute_formula(
                formula.consequent, replacements, result_replacement=result_replacement
            ),
            formula.span,
        )
    raise WPGenerationError(f"unsupported formula node: {type(formula).__name__}")


@dataclass(frozen=True, slots=True)
class _Fragment:
    precondition: Formula
    conditions: tuple[VerificationCondition, ...] = ()
    complete: bool = True
    unsupported: tuple[str, ...] = ()


def _sequence(
    statements: tuple[IRStatement, ...],
    postcondition: Formula,
) -> _Fragment:
    current = postcondition
    conditions: list[VerificationCondition] = []
    unsupported: list[str] = []
    complete = True
    for statement in reversed(statements):
        fragment = _statement(statement, current)
        current = fragment.precondition
        conditions.extend(fragment.conditions)
        unsupported.extend(fragment.unsupported)
        complete = complete and fragment.complete
    return _Fragment(current, tuple(conditions), complete, tuple(unsupported))


def _contains_return(statements: tuple[IRStatement, ...]) -> bool:
    for statement in statements:
        if isinstance(statement, IRReturn):
            return True
        if isinstance(statement, IRIf) and (
            _contains_return(statement.then_body) or _contains_return(statement.else_body)
        ):
            return True
        if isinstance(statement, IRWhile) and _contains_return(statement.body):
            return True
    return False


def _statement(statement: IRStatement, postcondition: Formula) -> _Fragment:
    span = statement.span
    if isinstance(statement, IRBinding):
        rewritten = _substitute_formula(postcondition, {statement.symbol_id: statement.value})
        return _Fragment(_and([_defined(statement.value), rewritten], span))
    if isinstance(statement, IRAssignment):
        rewritten = _substitute_formula(postcondition, {statement.symbol_id: statement.value})
        return _Fragment(_and([_defined(statement.value), rewritten], span))
    if isinstance(statement, IRReturn):
        rewritten = _substitute_formula(
            postcondition, {}, result_replacement=statement.value
        )
        return _Fragment(
            _and(
                [
                    _defined(statement.value),
                    _formula_defined(rewritten),
                    rewritten,
                ],
                span,
            )
        )
    if isinstance(statement, IRAssert):
        assertion = Predicate(statement.condition, statement.condition.span)
        return _Fragment(
            _and([_defined(statement.condition), assertion, postcondition], span)
        )
    if isinstance(statement, IRIf):
        then_fragment = _sequence(statement.then_body, postcondition)
        else_fragment = _sequence(statement.else_body, postcondition)
        condition = Predicate(statement.condition, statement.condition.span)
        precondition = _and(
            [
                _defined(statement.condition),
                _implies(condition, then_fragment.precondition, span),
                _implies(_not(condition, span), else_fragment.precondition, span),
            ],
            span,
        )
        return _Fragment(
            precondition,
            (*then_fragment.conditions, *else_fragment.conditions),
            then_fragment.complete and else_fragment.complete,
            (*then_fragment.unsupported, *else_fragment.unsupported),
        )
    if isinstance(statement, IRWhile):
        if _contains_return(statement.body):
            return _Fragment(
                BoolConstant(True, span),
                complete=False,
                unsupported=("return inside a loop body is outside the initial control-flow proof profile",),
            )
        if not statement.invariants:
            return _Fragment(
                BoolConstant(True, span),
                complete=False,
                unsupported=("loop has no invariant; loop proof is unsupported",),
            )
        invariant = _and(
            [Predicate(item, item.span) for item in statement.invariants],
            span,
        )
        invariant_definedness = _and(
            [_defined(item) for item in statement.invariants],
            span,
        )
        loop_entry = _and([invariant_definedness, invariant], span)
        guard = Predicate(statement.condition, statement.condition.span)
        body_fragment = _sequence(statement.body, loop_entry)
        preservation_path = _and([loop_entry, guard], span)
        exit_path = _and([loop_entry, _not(guard, span)], span)
        exit_goal = _and(
            [_formula_defined(postcondition), postcondition],
            span,
        )
        conditions = [
            VerificationCondition(
                "loop_guard_definedness",
                _implies(loop_entry, _defined(statement.condition), span),
                span,
            ),
            VerificationCondition(
                "loop_invariant_preservation",
                _implies(preservation_path, body_fragment.precondition, span),
                span,
            ),
            VerificationCondition(
                "loop_exit",
                _implies(exit_path, exit_goal, span),
                span,
            ),
            *body_fragment.conditions,
        ]
        return _Fragment(
            loop_entry,
            tuple(conditions),
            body_fragment.complete,
            body_fragment.unsupported,
        )
    raise WPGenerationError(f"unsupported statement node: {type(statement).__name__}")


def _has_string_theory(function: IRFunction) -> bool:
    def expression_has_string(expression: IRExpression) -> bool:
        if expression.type == VerityType.STRING:
            return True
        if isinstance(expression, IRUnary):
            return expression_has_string(expression.operand)
        if isinstance(expression, IRBinary):
            return expression_has_string(expression.left) or expression_has_string(
                expression.right
            )
        return False

    def statements_have_string(nodes: tuple[IRStatement, ...]) -> bool:
        for node in nodes:
            expressions: list[IRExpression] = []
            if isinstance(node, (IRBinding, IRAssignment, IRReturn)):
                expressions.append(node.value)
            elif isinstance(node, IRAssert):
                expressions.append(node.condition)
            elif isinstance(node, IRIf):
                expressions.append(node.condition)
                if statements_have_string(node.then_body) or statements_have_string(node.else_body):
                    return True
            elif isinstance(node, IRWhile):
                expressions.append(node.condition)
                expressions.extend(node.invariants)
                if statements_have_string(node.body):
                    return True
            if any(expression_has_string(item) for item in expressions):
                return True
        return False

    contracts = (*function.requires, *function.ensures)
    return any(expression_has_string(item) for item in contracts) or statements_have_string(
        function.body
    )


def generate_weakest_preconditions(
    function: IRFunction,
    *,
    module: IRModule | None = None,
) -> WeakestPreconditionResult:
    """Generate contract and loop VCs for one function, without solving them.

    The optional module argument enables full module-level SymbolId validation.
    If omitted, a one-function module is not fabricated: callers should pass
    the containing module so cross-function identity uniqueness is checked.
    """
    if module is None:
        raise WPGenerationError("the containing IRModule is required for validation")
    diagnostics = validate_ir(module)
    if diagnostics:
        raise WPGenerationError(
            "invalid typed IR: " + "; ".join(item.message for item in diagnostics)
        )
    if function not in module.functions:
        raise WPGenerationError("function does not belong to the validated IR module")

    postcondition = _and(
        [Predicate(item, item.span) for item in function.ensures],
        function.span,
    )
    precondition = _and(
        [Predicate(item, item.span) for item in function.requires],
        function.span,
    )
    body = _sequence(function.body, postcondition)
    conditions = [
        VerificationCondition(
            "precondition_definedness",
            _formula_defined(precondition),
            function.requires[0].span if function.requires else function.span,
        ),
        VerificationCondition(
            "function_contract",
            _implies(precondition, body.precondition, function.span),
            function.span,
        ),
        *body.conditions,
    ]
    unsupported = list(body.unsupported)
    if _has_string_theory(function):
        unsupported.append("String theory is outside the initial SMT proof profile")
    return WeakestPreconditionResult(
        tuple(conditions),
        body.complete and not unsupported,
        tuple(dict.fromkeys(unsupported)),
    )
