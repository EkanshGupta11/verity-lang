"""Weakest-precondition generation for the typed executable IR v0.3 subset.

The initial M3 bridge proves only pure Int/Bool expressions and straight-line,
conditional, assertion, and invariant-loop control flow. ADT matching,
constructors, calls, effects, and non-primitive SMT sorts remain UNKNOWN.
Ownership validity is checked independently by validate_body_module.
"""

from __future__ import annotations

from dataclasses import dataclass

from verity.frontend.ast import SourceSpan
from verity.ir import SymbolId
from verity.ir_v03 import IRFunctionHeaderV03
from verity.ir_v03_body import (
    IRV03Assert,
    IRV03Assign,
    IRV03Binding,
    IRV03Binary,
    IRV03Borrow,
    IRV03Call,
    IRV03Compare,
    IRV03Constructor,
    IRV03Expression,
    IRV03FunctionBody,
    IRV03If,
    IRV03Literal,
    IRV03Match,
    IRV03Move,
    IRV03OwnershipPhi,
    IRV03RefinementCheck,
    IRV03Release,
    IRV03Return,
    IRV03Unary,
    IRV03Variable,
    IRV03While,
    IRV03Statement,
    IRV03BodyModule,
    validate_body_module,
)
from verity.types import (
    AppliedType,
    FunctionType,
    PrimitiveType,
    RefinementType,
    TypeExpr,
    TypeVariable,
)
from verity.verification.wp import (
    BoolConstant,
    Conjunction,
    Implication,
    Negation,
    WPGenerationError,
    _and,
    _implies,
    _not,
)


@dataclass(frozen=True, slots=True)
class V03Predicate:
    expression: IRV03Expression
    span: SourceSpan


V03Formula = BoolConstant | V03Predicate | Negation | Conjunction | Implication


@dataclass(frozen=True, slots=True)
class V03VerificationCondition:
    kind: str
    formula: V03Formula
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class V03WeakestPreconditionResult:
    conditions: tuple[V03VerificationCondition, ...]
    complete: bool
    unsupported: tuple[str, ...]
    symbol_types: tuple[tuple[SymbolId, TypeExpr], ...]


class _UnsupportedV03(Exception):
    pass


def _and_v03(terms: list[V03Formula], span: SourceSpan) -> V03Formula:
    return _and(terms, span)  # type: ignore[arg-type,return-value]


def _not_v03(formula: V03Formula, span: SourceSpan) -> V03Formula:
    return _not(formula, span)  # type: ignore[arg-type,return-value]


def _implies_v03(left: V03Formula, right: V03Formula, span: SourceSpan) -> V03Formula:
    return _implies(left, right, span)  # type: ignore[arg-type,return-value]


def _substitute_expression(
    expression: IRV03Expression,
    replacements: dict[SymbolId, IRV03Expression],
) -> IRV03Expression:
    if isinstance(expression, IRV03Variable):
        return replacements.get(expression.symbol_id, expression)
    if isinstance(expression, IRV03Literal):
        return expression
    if isinstance(expression, IRV03Move):
        source = IRV03Variable(
            expression.source_symbol, expression.result_type, expression.span
        )
        return _substitute_expression(source, replacements)
    if isinstance(expression, IRV03Unary):
        return IRV03Unary(
            expression.operator,
            _substitute_expression(expression.operand, replacements),
            expression.result_type,
            expression.span,
        )
    if isinstance(expression, IRV03Binary):
        return IRV03Binary(
            expression.operator,
            _substitute_expression(expression.left, replacements),
            _substitute_expression(expression.right, replacements),
            expression.result_type,
            expression.span,
        )
    if isinstance(expression, IRV03Compare):
        return IRV03Compare(
            expression.operator,
            _substitute_expression(expression.left, replacements),
            _substitute_expression(expression.right, replacements),
            expression.span,
        )
    if isinstance(expression, IRV03RefinementCheck):
        value = _substitute_expression(expression.value, replacements)
        predicate_replacements = {
            key: item
            for key, item in replacements.items()
            if key != expression.value_symbol
        }
        predicate = _substitute_expression(
            expression.predicate, predicate_replacements
        )
        return IRV03RefinementCheck(
            value,
            predicate,
            expression.value_symbol,
            expression.result_type,
            expression.span,
        )
    if isinstance(expression, (IRV03Call, IRV03Constructor)):
        raise _UnsupportedV03(
            f"{type(expression).__name__} proof rules are not yet implemented"
        )
    if isinstance(expression, IRV03Borrow):
        raise _UnsupportedV03("borrow handles are not SMT values")
    raise _UnsupportedV03(
        f"unsupported typed IR v0.3 expression: {type(expression).__name__}"
    )


def _defined(expression: IRV03Expression) -> V03Formula:
    if isinstance(expression, (IRV03Literal, IRV03Variable, IRV03Move)):
        return BoolConstant(True, expression.span)
    if isinstance(expression, IRV03Borrow):
        return BoolConstant(True, expression.span)
    if isinstance(expression, IRV03Unary):
        return _defined(expression.operand)
    if isinstance(expression, IRV03Binary):
        left_defined = _defined(expression.left)
        right_defined = _defined(expression.right)
        if expression.operator == "and":
            return _and_v03(
                [
                    left_defined,
                    _implies_v03(
                        V03Predicate(expression.left, expression.left.span),
                        right_defined,
                        expression.span,
                    ),
                ],
                expression.span,
            )
        if expression.operator == "or":
            return _and_v03(
                [
                    left_defined,
                    _implies_v03(
                        _not_v03(
                            V03Predicate(expression.left, expression.left.span),
                            expression.span,
                        ),
                        right_defined,
                        expression.span,
                    ),
                ],
                expression.span,
            )
        parts: list[V03Formula] = [left_defined, right_defined]
        if expression.operator in {"//", "%"}:
            zero = IRV03Literal(0, PrimitiveType("Int"), expression.right.span)
            nonzero = IRV03Compare(
                "!=", expression.right, zero, expression.right.span
            )
            parts.append(V03Predicate(nonzero, expression.right.span))
        return _and_v03(parts, expression.span)
    if isinstance(expression, IRV03Compare):
        return _and_v03(
            [_defined(expression.left), _defined(expression.right)],
            expression.span,
        )
    if isinstance(expression, IRV03RefinementCheck):
        predicate = _substitute_expression(
            expression.predicate,
            {expression.value_symbol: expression.value},
        )
        return _and_v03(
            [
                _defined(expression.value),
                _defined(predicate),
                V03Predicate(predicate, predicate.span),
            ],
            expression.span,
        )
    if isinstance(expression, (IRV03Call, IRV03Constructor)):
        raise _UnsupportedV03(
            f"{type(expression).__name__} proof rules are not yet implemented"
        )
    raise _UnsupportedV03(
        f"definedness rule missing for {type(expression).__name__}"
    )


def _formula_defined(formula: V03Formula) -> V03Formula:
    if isinstance(formula, BoolConstant):
        return BoolConstant(True, formula.span)
    if isinstance(formula, V03Predicate):
        return _defined(formula.expression)
    if isinstance(formula, Negation):
        return _formula_defined(formula.operand)  # type: ignore[arg-type]
    if isinstance(formula, Conjunction):
        return _and_v03(
            [_formula_defined(item) for item in formula.terms], formula.span
        )
    if isinstance(formula, Implication):
        return _and_v03(
            [
                _formula_defined(formula.antecedent),  # type: ignore[arg-type]
                _implies_v03(
                    formula.antecedent,  # type: ignore[arg-type]
                    _formula_defined(formula.consequent),  # type: ignore[arg-type]
                    formula.span,
                ),
            ],
            formula.span,
        )
    raise _UnsupportedV03(f"unknown formula node: {type(formula).__name__}")


def _substitute_formula(
    formula: V03Formula,
    replacements: dict[SymbolId, IRV03Expression],
) -> V03Formula:
    if isinstance(formula, BoolConstant):
        return formula
    if isinstance(formula, V03Predicate):
        return V03Predicate(
            _substitute_expression(formula.expression, replacements),
            formula.span,
        )
    if isinstance(formula, Negation):
        return Negation(
            _substitute_formula(formula.operand, replacements), formula.span  # type: ignore[arg-type]
        )
    if isinstance(formula, Conjunction):
        return Conjunction(
            tuple(
                _substitute_formula(item, replacements)  # type: ignore[arg-type]
                for item in formula.terms
            ),
            formula.span,
        )
    if isinstance(formula, Implication):
        return Implication(
            _substitute_formula(formula.antecedent, replacements),  # type: ignore[arg-type]
            _substitute_formula(formula.consequent, replacements),  # type: ignore[arg-type]
            formula.span,
        )
    raise _UnsupportedV03(f"unknown formula node: {type(formula).__name__}")


@dataclass(frozen=True, slots=True)
class _Fragment:
    precondition: V03Formula
    conditions: tuple[V03VerificationCondition, ...] = ()
    complete: bool = True
    unsupported: tuple[str, ...] = ()


def _contains_return(statements: tuple[IRV03Statement, ...]) -> bool:
    for statement in statements:
        if isinstance(statement, IRV03Return):
            return True
        if isinstance(statement, IRV03If) and (
            _contains_return(statement.then_body)
            or _contains_return(statement.else_body)
        ):
            return True
        if isinstance(statement, IRV03While) and _contains_return(statement.body):
            return True
        if isinstance(statement, IRV03Match):
            if any(_contains_return(case.body) for case in statement.cases):
                return True
    return False


def _sequence(
    statements: tuple[IRV03Statement, ...],
    postcondition: V03Formula,
    result_symbol: SymbolId | None = None,
) -> _Fragment:
    current = postcondition
    conditions: list[V03VerificationCondition] = []
    unsupported: list[str] = []
    complete = True
    for statement in reversed(statements):
        try:
            fragment = _statement(statement, current, result_symbol)
        except _UnsupportedV03 as exc:
            complete = False
            unsupported.append(str(exc))
            current = BoolConstant(True, statement.span)
            continue
        current = fragment.precondition
        conditions.extend(fragment.conditions)
        unsupported.extend(fragment.unsupported)
        complete = complete and fragment.complete
    return _Fragment(current, tuple(conditions), complete, tuple(unsupported))


def _statement(
    statement: IRV03Statement,
    postcondition: V03Formula,
    result_symbol: SymbolId | None = None,
) -> _Fragment:
    span = statement.span
    if isinstance(statement, IRV03Binding):
        if isinstance(statement.value, IRV03Borrow):
            # The independent ownership validator checks its lifetime and use.
            return _Fragment(postcondition)
        rewritten = _substitute_formula(
            postcondition, {statement.symbol_id: statement.value}
        )
        return _Fragment(
            _and_v03([_defined(statement.value), rewritten], span)
        )
    if isinstance(statement, IRV03Assign):
        rewritten = _substitute_formula(
            postcondition, {statement.symbol_id: statement.value}
        )
        return _Fragment(
            _and_v03([_defined(statement.value), rewritten], span)
        )
    if isinstance(statement, IRV03Return):
        replacements = (
            {result_symbol: statement.value}
            if result_symbol is not None
            else {}
        )
        rewritten = _substitute_formula(postcondition, replacements)
        return _Fragment(
            _and_v03(
                [_defined(statement.value), _formula_defined(rewritten), rewritten],
                span,
            )
        )
    if isinstance(statement, IRV03Assert):
        assertion = V03Predicate(statement.condition, statement.condition.span)
        return _Fragment(
            _and_v03(
                [_defined(statement.condition), assertion, postcondition], span
            )
        )
    if isinstance(statement, IRV03If):
        then_fragment = _sequence(statement.then_body, postcondition, result_symbol)
        else_fragment = _sequence(statement.else_body, postcondition, result_symbol)
        condition = V03Predicate(statement.condition, statement.condition.span)
        return _Fragment(
            _and_v03(
                [
                    _defined(statement.condition),
                    _implies_v03(condition, then_fragment.precondition, span),
                    _implies_v03(
                        _not_v03(condition, span),
                        else_fragment.precondition,
                        span,
                    ),
                ],
                span,
            ),
            (*then_fragment.conditions, *else_fragment.conditions),
            then_fragment.complete and else_fragment.complete,
            (*then_fragment.unsupported, *else_fragment.unsupported),
        )
    if isinstance(statement, IRV03While):
        if _contains_return(statement.body):
            return _Fragment(
                BoolConstant(True, span),
                complete=False,
                unsupported=(
                    "return inside a loop body is outside the v0.3 proof profile",
                ),
            )
        if not statement.invariants:
            return _Fragment(
                BoolConstant(True, span),
                complete=False,
                unsupported=("loop has no invariant; loop proof is unsupported",),
            )
        invariant = _and_v03(
            [V03Predicate(item, item.span) for item in statement.invariants],
            span,
        )
        invariant_definedness = _and_v03(
            [_defined(item) for item in statement.invariants], span
        )
        loop_entry = _and_v03([invariant_definedness, invariant], span)
        guard = V03Predicate(statement.condition, statement.condition.span)
        body_fragment = _sequence(statement.body, loop_entry, result_symbol)
        preservation_path = _and_v03([loop_entry, guard], span)
        exit_path = _and_v03(
            [loop_entry, _not_v03(guard, span)], span
        )
        exit_goal = _and_v03(
            [_formula_defined(postcondition), postcondition], span
        )
        conditions = (
            V03VerificationCondition(
                "loop_guard_definedness",
                _implies_v03(loop_entry, _defined(statement.condition), span),
                span,
            ),
            V03VerificationCondition(
                "loop_invariant_preservation",
                _implies_v03(
                    preservation_path, body_fragment.precondition, span
                ),
                span,
            ),
            V03VerificationCondition(
                "loop_exit",
                _implies_v03(exit_path, exit_goal, span),
                span,
            ),
            *body_fragment.conditions,
        )
        return _Fragment(
            loop_entry,
            conditions,
            body_fragment.complete,
            body_fragment.unsupported,
        )
    if isinstance(statement, (IRV03OwnershipPhi, IRV03Release)):
        # Ownership flow has already been checked independently by the body
        # validator; these nodes do not change the mathematical value state.
        return _Fragment(postcondition)
    if isinstance(statement, IRV03Match):
        return _Fragment(
            BoolConstant(True, span),
            complete=False,
            unsupported=("ADT match proof rules are not yet implemented",),
        )
    raise _UnsupportedV03(
        f"statement proof rule missing for {type(statement).__name__}"
    )


def _collect_symbol_types(
    header: IRFunctionHeaderV03,
    body: IRV03FunctionBody,
) -> tuple[tuple[SymbolId, TypeExpr], ...]:
    symbols: dict[SymbolId, TypeExpr] = dict(
        zip(body.parameter_symbols, header.parameter_types)
    )
    if body.result_symbol is not None:
        symbols[body.result_symbol] = header.result_type

    def expression(node: IRV03Expression) -> None:
        if isinstance(node, IRV03Variable):
            symbols.setdefault(node.symbol_id, node.type)
        elif isinstance(node, IRV03Move):
            symbols.setdefault(node.source_symbol, node.result_type)
        elif isinstance(node, IRV03RefinementCheck):
            base = (
                node.result_type.base
                if isinstance(node.result_type, RefinementType)
                else node.result_type
            )
            symbols.setdefault(node.value_symbol, base)
            expression(node.value)
            expression(node.predicate)
        elif isinstance(node, IRV03Unary):
            expression(node.operand)
        elif isinstance(node, (IRV03Binary, IRV03Compare)):
            expression(node.left)
            expression(node.right)
        elif isinstance(node, IRV03Call):
            for argument in node.arguments:
                expression(argument)
        elif isinstance(node, IRV03Constructor):
            for argument in node.arguments:
                expression(argument)
        elif isinstance(node, IRV03Borrow):
            symbols.setdefault(node.owner_symbol, node.result_type.arguments[0])

    def statements(nodes: tuple[IRV03Statement, ...]) -> None:
        for node in nodes:
            if isinstance(node, IRV03Binding):
                symbols[node.symbol_id] = node.type
                expression(node.value)
            elif isinstance(node, IRV03Assign):
                expression(node.value)
            elif isinstance(node, IRV03Assert):
                expression(node.condition)
            elif isinstance(node, IRV03Return):
                expression(node.value)
            elif isinstance(node, IRV03If):
                expression(node.condition)
                statements(node.then_body)
                statements(node.else_body)
            elif isinstance(node, IRV03While):
                expression(node.condition)
                for invariant in node.invariants:
                    expression(invariant)
                statements(node.body)
            elif isinstance(node, IRV03Match):
                expression(node.subject)
                for case in node.cases:
                    for symbol_id, type_expr in getattr(case.pattern, "binders", ()):
                        symbols[symbol_id] = type_expr
                    statements(case.body)

    for expression_node in (*body.requires, *body.ensures):
        expression(expression_node)
    statements(body.body)
    return tuple(sorted(symbols.items(), key=lambda item: item[0].value))


def _primitive_sort(type_expr: TypeExpr) -> PrimitiveType:
    current = type_expr.base if isinstance(type_expr, RefinementType) else type_expr
    if not isinstance(current, PrimitiveType) or current.name not in {"Int", "Bool"}:
        raise _UnsupportedV03(
            f"type {current!r} is outside the v0.3 Int/Bool proof profile"
        )
    return current


def generate_weakest_preconditions_v03(
    module: IRV03BodyModule,
    body: IRV03FunctionBody,
) -> V03WeakestPreconditionResult:
    """Generate VCs for one validated v0.3 body; unsupported constructs are UNKNOWN."""
    diagnostics = validate_body_module(module)
    if diagnostics:
        raise WPGenerationError(
            "invalid typed IR v0.3: "
            + "; ".join(item.message for item in diagnostics)
        )
    if body not in module.bodies:
        raise WPGenerationError("function body does not belong to the validated module")
    header = next(
        (
            item
            for item in module.declarations.functions
            if item.function_id == body.function_id
        ),
        None,
    )
    if header is None:
        raise WPGenerationError("function body has no declaration header")

    unsupported: list[str] = []
    complete = True
    if header.effects:
        complete = False
        unsupported.append("functions with declared effects are outside the initial SMT profile")
    if header.type_parameters:
        complete = False
        unsupported.append("generic function verification is not yet implemented")
    try:
        for type_expr in (*header.parameter_types, header.result_type):
            _primitive_sort(type_expr)
    except _UnsupportedV03 as exc:
        complete = False
        unsupported.append(str(exc))

    remaining = list(body.body)
    parameter_refinements: list[IRV03Expression] = []
    for symbol_id, parameter_type in zip(
        body.parameter_symbols, header.parameter_types
    ):
        if not isinstance(parameter_type, RefinementType):
            continue
        if not remaining or not isinstance(remaining[0], IRV03Binding):
            complete = False
            unsupported.append(
                "refined parameter is missing its explicit entry refinement check"
            )
            continue
        guard_binding = remaining[0]
        guard = guard_binding.value
        if (
            not isinstance(guard, IRV03RefinementCheck)
            or not isinstance(guard.value, IRV03Variable)
            or guard.value.symbol_id != symbol_id
        ):
            complete = False
            unsupported.append(
                "refined parameter entry check does not match its parameter identity"
            )
            continue
        parameter_refinements.append(
            _substitute_expression(
                guard.predicate,
                {guard.value_symbol: guard.value},
            )
        )
        remaining.pop(0)

    preconditions = [
        V03Predicate(item, item.span)
        for item in (*parameter_refinements, *body.requires)
    ]
    precondition = _and_v03(preconditions, header.span)
    try:
        precondition_definedness = _and_v03(
            [
                _defined(item)
                for item in (*parameter_refinements, *body.requires)
            ],
            header.span,
        )
        postcondition = _and_v03(
            [V03Predicate(item, item.span) for item in body.ensures],
            header.span,
        )
        body_fragment = _sequence(tuple(remaining), postcondition, body.result_symbol)
    except _UnsupportedV03 as exc:
        complete = False
        unsupported.append(str(exc))
        precondition_definedness = BoolConstant(True, header.span)
        body_fragment = _Fragment(
            BoolConstant(True, header.span),
            complete=False,
            unsupported=(str(exc),),
        )

    conditions = (
        V03VerificationCondition(
            "precondition_definedness",
            precondition_definedness,
            body.requires[0].span if body.requires else header.span,
        ),
        V03VerificationCondition(
            "function_contract",
            _implies_v03(precondition, body_fragment.precondition, header.span),
            header.span,
        ),
        *body_fragment.conditions,
    )
    unsupported.extend(body_fragment.unsupported)
    complete = complete and body_fragment.complete and not unsupported
    return V03WeakestPreconditionResult(
        conditions,
        complete,
        tuple(dict.fromkeys(unsupported)),
        _collect_symbol_types(header, body),
    )
