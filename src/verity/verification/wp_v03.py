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
from verity.ir_v03 import ConstructorId, IRFunctionHeaderV03
from verity.ir_v03_body import (
    IRV03Assert,
    IRV03Assign,
    IRV03Binary,
    IRV03Binding,
    IRV03BodyModule,
    IRV03Borrow,
    IRV03Call,
    IRV03Compare,
    IRV03Constructor,
    IRV03ConstructorPattern,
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
    IRV03Statement,
    IRV03Unary,
    IRV03Variable,
    IRV03While,
    IRV03WildcardPattern,
    validate_body_module,
)
from verity.types import (
    BUILTIN_CONSTRUCTORS,
    AppliedType,
    PrimitiveType,
    RefinementType,
    TypeExpr,
)
from verity.verification.call_contracts_v03 import instantiate_call_contract_v03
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
class V03ADTIsConstructor:
    subject: IRV03Expression
    subject_type: TypeExpr
    constructor_id: ConstructorId
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class V03ADTField:
    subject: IRV03Expression
    subject_type: TypeExpr
    constructor_id: ConstructorId
    field_index: int
    type: TypeExpr
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class V03Predicate:
    expression: IRV03Expression | V03ADTIsConstructor | V03ADTField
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
    if isinstance(expression, V03ADTIsConstructor):
        return V03ADTIsConstructor(
            _substitute_expression(expression.subject, replacements),
            expression.subject_type,
            expression.constructor_id,
            expression.span,
        )
    if isinstance(expression, V03ADTField):
        return V03ADTField(
            _substitute_expression(expression.subject, replacements),
            expression.subject_type,
            expression.constructor_id,
            expression.field_index,
            expression.type,
            expression.span,
        )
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
    if isinstance(expression, IRV03Constructor):
        return IRV03Constructor(
            expression.constructor_id,
            tuple(_substitute_expression(item, replacements) for item in expression.arguments),
            expression.result_type,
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


@dataclass(frozen=True, slots=True)
class _CallEvent:
    arguments: tuple[IRV03Expression, ...]
    requires: tuple[IRV03Expression, ...]
    ensures: tuple[IRV03Expression, ...]
    effects: tuple[str, ...] = ()


def _expression_contains_call(expression: IRV03Expression) -> bool:
    if isinstance(expression, IRV03Call):
        return True
    if isinstance(expression, (IRV03Unary,)):
        return _expression_contains_call(expression.operand)
    if isinstance(expression, (IRV03Binary, IRV03Compare)):
        return (
            _expression_contains_call(expression.left)
            or _expression_contains_call(expression.right)
        )
    if isinstance(expression, IRV03Constructor):
        return any(_expression_contains_call(item) for item in expression.arguments)
    if isinstance(expression, IRV03RefinementCheck):
        return (
            _expression_contains_call(expression.value)
            or _expression_contains_call(expression.predicate)
        )
    return False


def _iter_expression_calls(expression: IRV03Expression):
    if isinstance(expression, IRV03Call):
        yield expression
        for argument in expression.arguments:
            yield from _iter_expression_calls(argument)
    elif isinstance(expression, IRV03Unary):
        yield from _iter_expression_calls(expression.operand)
    elif isinstance(expression, (IRV03Binary, IRV03Compare)):
        yield from _iter_expression_calls(expression.left)
        yield from _iter_expression_calls(expression.right)
    elif isinstance(expression, IRV03Constructor):
        for argument in expression.arguments:
            yield from _iter_expression_calls(argument)
    elif isinstance(expression, IRV03RefinementCheck):
        yield from _iter_expression_calls(expression.value)
        yield from _iter_expression_calls(expression.predicate)


def _expression_symbols(expression: IRV03Expression) -> set[SymbolId]:
    if isinstance(expression, IRV03Variable):
        return {expression.symbol_id}
    if isinstance(expression, IRV03Move):
        return {expression.source_symbol}
    if isinstance(expression, IRV03Borrow):
        return {expression.owner_symbol}
    if isinstance(expression, IRV03Unary):
        return _expression_symbols(expression.operand)
    if isinstance(expression, (IRV03Binary, IRV03Compare)):
        return _expression_symbols(expression.left) | _expression_symbols(expression.right)
    if isinstance(expression, IRV03Call):
        return set().union(*(_expression_symbols(item) for item in expression.arguments))
    if isinstance(expression, IRV03Constructor):
        return set().union(*(_expression_symbols(item) for item in expression.arguments))
    if isinstance(expression, IRV03RefinementCheck):
        return (
            _expression_symbols(expression.value)
            | _expression_symbols(expression.predicate)
        )
    return set()


def _expression_writes(expression: IRV03Expression) -> set[SymbolId]:
    if isinstance(expression, (IRV03Move, IRV03Borrow)):
        return _expression_symbols(expression)
    if isinstance(expression, IRV03Unary):
        return _expression_writes(expression.operand)
    if isinstance(expression, (IRV03Binary, IRV03Compare)):
        return _expression_writes(expression.left) | _expression_writes(expression.right)
    if isinstance(expression, IRV03Call):
        return set().union(*(_expression_writes(item) for item in expression.arguments))
    if isinstance(expression, IRV03Constructor):
        return set().union(*(_expression_writes(item) for item in expression.arguments))
    if isinstance(expression, IRV03RefinementCheck):
        return (
            _expression_writes(expression.value)
            | _expression_writes(expression.predicate)
        )
    return set()


def _assigned_symbols(statements: tuple[IRV03Statement, ...]) -> set[SymbolId]:
    assigned: set[SymbolId] = set()
    for statement in statements:
        if isinstance(statement, IRV03Binding):
            assigned.update(_expression_writes(statement.value))
        elif isinstance(statement, IRV03Assign):
            assigned.add(statement.symbol_id)
            assigned.update(_expression_writes(statement.value))
        elif isinstance(statement, IRV03Assert):
            assigned.update(_expression_writes(statement.condition))
        elif isinstance(statement, IRV03Return):
            assigned.update(_expression_writes(statement.value))
        elif isinstance(statement, IRV03If):
            assigned.update(_expression_writes(statement.condition))
            assigned.update(_assigned_symbols(statement.then_body))
            assigned.update(_assigned_symbols(statement.else_body))
        elif isinstance(statement, IRV03While):
            assigned.update(_expression_writes(statement.condition))
            for invariant in statement.invariants:
                assigned.update(_expression_writes(invariant))
            assigned.update(_assigned_symbols(statement.body))
        elif isinstance(statement, IRV03Match):
            assigned.update(_expression_writes(statement.subject))
            for case in statement.cases:
                assigned.update(_assigned_symbols(case.body))
    return assigned


def _determined_call_result(
    ensures: tuple[IRV03Expression, ...], result: IRV03Variable
) -> IRV03Expression:
    candidates: list[IRV03Expression] = []
    for condition in ensures:
        if not isinstance(condition, IRV03Compare) or condition.operator != "==":
            continue
        if (
            isinstance(condition.left, IRV03Variable)
            and condition.left.symbol_id == result.symbol_id
        ):
            candidates.append(condition.right)
        elif (
            isinstance(condition.right, IRV03Variable)
            and condition.right.symbol_id == result.symbol_id
        ):
            candidates.append(condition.left)
    unique_candidates = list(dict.fromkeys(candidates))
    if len(unique_candidates) != 1:
        raise _UnsupportedV03(
            "calls in contracts and invariants require one unambiguous equality determining the call result"
        )
    candidate = unique_candidates[0]
    if result.symbol_id in _expression_symbols(candidate):
        raise _UnsupportedV03(
            "call result definition cannot recursively depend on its result symbol"
        )
    if _expression_type(candidate) != result.type:
        raise _UnsupportedV03("call result definition has an inconsistent type")
    return candidate


def _prepare_expression(
    expression: IRV03Expression,
    module: IRV03BodyModule,
    verified_callees: frozenset,
    next_symbol: list[int],
    extra_symbols: dict[SymbolId, TypeExpr],
    *,
    contract_context: bool = False,
) -> tuple[IRV03Expression, tuple[_CallEvent, ...]]:
    """Replace verified pure calls with fresh symbolic results and contracts."""
    events: list[_CallEvent] = []

    def prepare(node: IRV03Expression) -> IRV03Expression:
        if isinstance(node, IRV03Call):
            arguments = tuple(prepare(item) for item in node.arguments)
            call = IRV03Call(
                node.function_id, node.type_arguments, arguments,
                node.result_type, node.effects, node.span,
            )
            call_target = (node.function_id, node.type_arguments)
            if call_target not in verified_callees:
                raise _UnsupportedV03(
                    f"IRV03Call callee function#{node.function_id.value} "
                    f"with type arguments {node.type_arguments!r} has not been verified"
                )
            result = IRV03Variable(
                SymbolId(next_symbol[0]), node.result_type, node.span
            )
            next_symbol[0] += 1
            if not contract_context:
                extra_symbols[result.symbol_id] = result.type
            contract = instantiate_call_contract_v03(
                module, call, result_expression=result
            )
            prepared_requires = tuple(
                prepare(item) for item in contract.requires
            )
            if contract_context:
                result_expression = _determined_call_result(contract.ensures, result)
                prepared_result = prepare(result_expression)
                result_replacements = {result.symbol_id: prepared_result}
                prepared_ensures = tuple(
                    prepare(_substitute_expression(item, result_replacements))
                    for item in contract.ensures
                )
                events.append(
                    _CallEvent(arguments, prepared_requires, (), node.effects)
                )
                events.append(
                    _CallEvent((), (), prepared_ensures, node.effects)
                )
                return prepared_result
            events.append(_CallEvent(arguments, prepared_requires, (), node.effects))
            prepared_ensures = tuple(
                prepare(item) for item in contract.ensures
            )
            events.append(_CallEvent((), (), prepared_ensures, node.effects))
            return result
        if isinstance(node, IRV03Unary):
            return IRV03Unary(
                node.operator, prepare(node.operand), node.result_type, node.span
            )
        if isinstance(node, IRV03Binary):
            return IRV03Binary(
                node.operator, prepare(node.left), prepare(node.right),
                node.result_type, node.span,
            )
        if isinstance(node, IRV03Compare):
            return IRV03Compare(
                node.operator, prepare(node.left), prepare(node.right), node.span
            )
        if isinstance(node, IRV03RefinementCheck):
            return IRV03RefinementCheck(
                prepare(node.value), prepare(node.predicate), node.value_symbol,
                node.result_type, node.span,
            )
        if isinstance(node, IRV03Constructor):
            return IRV03Constructor(
                node.constructor_id, tuple(prepare(item) for item in node.arguments),
                node.result_type, node.span,
            )
        return node

    prepared = prepare(expression)
    return prepared, tuple(events)


def _apply_call_events(
    events: tuple[_CallEvent, ...],
    postcondition: V03Formula,
) -> V03Formula:
    """Compose call preconditions and postconditions in evaluation order."""
    current = postcondition
    for event in reversed(events):
        requires = _and_v03(
            [
                *[_defined(item) for item in event.arguments],
                *[
                    _and_v03(
                        [_defined(item), V03Predicate(item, item.span)], item.span
                    )
                    for item in event.requires
                ],
            ],
            event.requires[0].span if event.requires else postcondition.span,
        )
        ensures = _and_v03(
            [
                _and_v03(
                    [_defined(item), V03Predicate(item, item.span)], item.span
                )
                for item in event.ensures
            ],
            event.ensures[0].span if event.ensures else postcondition.span,
        )
        current = _and_v03(
            [requires, _implies_v03(ensures, current, postcondition.span)],
            postcondition.span,
        )
    return current


def _expression_type(expression: IRV03Expression) -> TypeExpr:
    if isinstance(expression, (IRV03Literal, IRV03Variable)):
        return expression.type
    if isinstance(
        expression,
        (IRV03Unary, IRV03Binary, IRV03Call, IRV03Constructor, IRV03Move, IRV03Borrow),
    ):
        return expression.result_type
    if isinstance(expression, IRV03RefinementCheck):
        return expression.result_type
    if isinstance(expression, IRV03Compare):
        return PrimitiveType("Bool")
    raise _UnsupportedV03(
        f"cannot determine typed IR expression type for {type(expression).__name__}"
    )


def _substitute_statements(
    statements: tuple[IRV03Statement, ...],
    replacements: dict[SymbolId, IRV03Expression],
) -> tuple[IRV03Statement, ...]:
    """Apply a match-binder substitution to every expression in a branch."""
    rewritten: list[IRV03Statement] = []
    for statement in statements:
        if isinstance(statement, IRV03Binding):
            rewritten.append(IRV03Binding(
                statement.symbol_id, statement.type, statement.mutable,
                _substitute_expression(statement.value, replacements), statement.span,
            ))
        elif isinstance(statement, IRV03Assign):
            rewritten.append(IRV03Assign(
                statement.symbol_id,
                _substitute_expression(statement.value, replacements),
                statement.span,
            ))
        elif isinstance(statement, IRV03Assert):
            rewritten.append(IRV03Assert(
                _substitute_expression(statement.condition, replacements),
                statement.span,
            ))
        elif isinstance(statement, IRV03Return):
            rewritten.append(IRV03Return(
                _substitute_expression(statement.value, replacements),
                statement.span,
            ))
        elif isinstance(statement, IRV03If):
            rewritten.append(IRV03If(
                _substitute_expression(statement.condition, replacements),
                _substitute_statements(statement.then_body, replacements),
                _substitute_statements(statement.else_body, replacements),
                statement.span,
            ))
        elif isinstance(statement, IRV03While):
            rewritten.append(IRV03While(
                _substitute_expression(statement.condition, replacements),
                tuple(
                    _substitute_expression(item, replacements)
                    for item in statement.invariants
                ),
                _substitute_statements(statement.body, replacements),
                statement.span,
            ))
        elif isinstance(statement, IRV03Match):
            rewritten.append(IRV03Match(
                _substitute_expression(statement.subject, replacements),
                tuple(
                    type(case)(
                        case.pattern,
                        _substitute_statements(case.body, replacements),
                        case.span,
                    )
                    for case in statement.cases
                ),
                statement.span,
            ))
        elif isinstance(statement, IRV03OwnershipPhi):
            rewritten.append(IRV03OwnershipPhi(
                _substitute_expression(statement.condition, replacements),
                statement.then_moved, statement.else_moved,
                statement.merged_moved, statement.span,
            ))
        else:
            rewritten.append(statement)
    return tuple(rewritten)


def _call_event_requirements(
    events: tuple[_CallEvent, ...],
) -> V03Formula:
    requirements: list[V03Formula] = []
    prior_ensures: list[V03Formula] = []
    span = events[0].requires[0].span if events and events[0].requires else SourceSpan(1, 1, 1, 1, 0, 0)
    for event in events:
        event_requirements = _and_v03(
            [
                *[_defined(item) for item in event.arguments],
                *[
                    _and_v03(
                        [_defined(item), V03Predicate(item, item.span)], item.span
                    )
                    for item in event.requires
                ],
            ],
            span,
        )
        previous_guarantees = _and_v03(prior_ensures, span)
        requirements.append(
            _implies_v03(previous_guarantees, event_requirements, span)
        )
        prior_ensures.extend(
            _and_v03(
                [_defined(item), V03Predicate(item, item.span)], item.span
            )
            for item in event.ensures
        )
    return _and_v03(requirements, span)


def _call_event_guarantees(
    events: tuple[_CallEvent, ...],
) -> V03Formula:
    guarantees = [
        _and_v03(
            [_defined(item), V03Predicate(item, item.span)], item.span
        )
        for event in events
        for item in event.ensures
    ]
    span = events[0].ensures[0].span if events and events[0].ensures else SourceSpan(1, 1, 1, 1, 0, 0)
    return _and_v03(guarantees, span)


def _defined(expression: IRV03Expression) -> V03Formula:
    if isinstance(expression, (IRV03Literal, IRV03Variable, IRV03Move)):
        return BoolConstant(True, expression.span)
    if isinstance(expression, (V03ADTIsConstructor, V03ADTField)):
        return _defined(expression.subject)
    if isinstance(expression, IRV03Constructor):
        return _and_v03(
            [_defined(item) for item in expression.arguments], expression.span
        )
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
        if isinstance(statement, IRV03Match) and any(
            _contains_return(case.body) for case in statement.cases
        ):
            return True
    return False


def _sequence(
    statements: tuple[IRV03Statement, ...],
    postcondition: V03Formula,
    result_symbol: SymbolId | None,
    module: IRV03BodyModule,
    verified_callees: frozenset,
    next_symbol: list[int],
    extra_symbols: dict[SymbolId, TypeExpr],
) -> _Fragment:
    current = postcondition
    conditions: list[V03VerificationCondition] = []
    unsupported: list[str] = []
    complete = True
    for statement in reversed(statements):
        try:
            fragment = _statement(
                statement, current, result_symbol, module, verified_callees,
                next_symbol, extra_symbols,
            )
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
    result_symbol: SymbolId | None,
    module: IRV03BodyModule,
    verified_callees: frozenset,
    next_symbol: list[int],
    extra_symbols: dict[SymbolId, TypeExpr],
) -> _Fragment:
    span = statement.span
    if isinstance(statement, IRV03Binding):
        if isinstance(statement.value, IRV03Borrow):
            # The independent ownership validator checks its lifetime and use.
            return _Fragment(postcondition)
        value, events = _prepare_expression(
            statement.value, module, verified_callees, next_symbol, extra_symbols
        )
        rewritten = _substitute_formula(postcondition, {statement.symbol_id: value})
        base = _and_v03(
            [_defined(value), _formula_defined(rewritten), rewritten], span
        )
        return _Fragment(_apply_call_events(events, base))
    if isinstance(statement, IRV03Assign):
        value, events = _prepare_expression(
            statement.value, module, verified_callees, next_symbol, extra_symbols
        )
        rewritten = _substitute_formula(postcondition, {statement.symbol_id: value})
        base = _and_v03(
            [_defined(value), _formula_defined(rewritten), rewritten], span
        )
        return _Fragment(_apply_call_events(events, base))
    if isinstance(statement, IRV03Return):
        value, events = _prepare_expression(
            statement.value, module, verified_callees, next_symbol, extra_symbols
        )
        replacements = {result_symbol: value} if result_symbol is not None else {}
        rewritten = _substitute_formula(postcondition, replacements)
        base = _and_v03(
            [_defined(value), _formula_defined(rewritten), rewritten], span
        )
        return _Fragment(_apply_call_events(events, base))
    if isinstance(statement, IRV03Assert):
        condition, events = _prepare_expression(
            statement.condition, module, verified_callees, next_symbol, extra_symbols
        )
        assertion = V03Predicate(condition, condition.span)
        base = _and_v03([_defined(condition), assertion, postcondition], span)
        return _Fragment(_apply_call_events(events, base))
    if isinstance(statement, IRV03If):
        condition_expression, events = _prepare_expression(
            statement.condition, module, verified_callees, next_symbol, extra_symbols
        )
        then_fragment = _sequence(
            statement.then_body, postcondition, result_symbol, module,
            verified_callees, next_symbol, extra_symbols,
        )
        else_fragment = _sequence(
            statement.else_body, postcondition, result_symbol, module,
            verified_callees, next_symbol, extra_symbols,
        )
        condition = V03Predicate(condition_expression, condition_expression.span)
        base = _and_v03(
            [
                _defined(condition_expression),
                _implies_v03(condition, then_fragment.precondition, span),
                _implies_v03(
                    _not_v03(condition, span), else_fragment.precondition, span
                ),
            ],
            span,
        )
        return _Fragment(
            _apply_call_events(events, base),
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
        assigned_in_loop = _assigned_symbols(statement.body)
        prepared_invariants: list[IRV03Expression] = []
        invariant_events: list[_CallEvent] = []
        for invariant_expression in statement.invariants:
            for call in _iter_expression_calls(invariant_expression):
                if call.effects:
                    raise _UnsupportedV03(
                        "effectful calls inside loop invariants are unsupported"
                    )
                argument_symbols = set().union(
                    *(_expression_symbols(item) for item in call.arguments)
                )
                if argument_symbols & assigned_in_loop:
                    raise _UnsupportedV03(
                        "loop-invariant calls must depend only on symbols unchanged by the loop body"
                    )
            prepared, events = _prepare_expression(
                invariant_expression, module, verified_callees,
                next_symbol, extra_symbols, contract_context=True,
            )
            for event in events:
                if event.effects:
                    raise _UnsupportedV03(
                        "effectful calls inside loop invariants are unsupported"
                    )
                if any(
                    _expression_symbols(argument) & assigned_in_loop
                    for argument in event.arguments
                ):
                    raise _UnsupportedV03(
                        "loop-invariant calls must depend only on symbols unchanged by the loop body"
                    )
            prepared_invariants.append(prepared)
            invariant_events.extend(events)
        invariant_formula = _and_v03(
            [V03Predicate(item, item.span) for item in prepared_invariants],
            span,
        )
        invariant = _apply_call_events(tuple(invariant_events), invariant_formula)
        invariant_definedness = _and_v03(
            [_defined(item) for item in prepared_invariants], span
        )
        loop_entry = _and_v03([invariant_definedness, invariant], span)
        guard_expression, guard_events = _prepare_expression(
            statement.condition, module, verified_callees, next_symbol, extra_symbols
        )
        guard = V03Predicate(guard_expression, guard_expression.span)
        guard_requirements = _call_event_requirements(guard_events)
        guard_guarantees = _call_event_guarantees(guard_events)
        body_fragment = _sequence(
            statement.body, loop_entry, result_symbol, module, verified_callees,
            next_symbol, extra_symbols,
        )
        preservation_path = _and_v03(
            [loop_entry, guard_requirements, guard_guarantees, guard], span
        )
        exit_path = _and_v03(
            [
                loop_entry, guard_requirements, guard_guarantees,
                _not_v03(guard, span),
            ],
            span,
        )
        exit_goal = _and_v03(
            [_formula_defined(postcondition), postcondition], span
        )
        guard_definedness = _and_v03(
            [
                guard_requirements,
                _implies_v03(guard_guarantees, _defined(guard_expression), span),
            ],
            span,
        )
        conditions = (
            V03VerificationCondition(
                "loop_guard_definedness",
                _implies_v03(loop_entry, guard_definedness, span),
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
        subject, events = _prepare_expression(
            statement.subject, module, verified_callees, next_symbol, extra_symbols
        )
        branch_formulas: list[V03Formula] = []
        branch_conditions: list[V03VerificationCondition] = []
        branch_unsupported: list[str] = []
        branch_complete = True
        for case in statement.cases:
            replacements: dict[SymbolId, IRV03Expression] = {}
            if isinstance(case.pattern, IRV03ConstructorPattern):
                for index, (symbol_id, field_type) in enumerate(case.pattern.binders):
                    replacements[symbol_id] = V03ADTField(
                        subject, _expression_type(subject),
                        case.pattern.constructor_id, index, field_type,
                        case.pattern.span,
                    )
                guard: V03Formula = V03Predicate(
                    V03ADTIsConstructor(
                        subject, _expression_type(subject),
                        case.pattern.constructor_id, case.pattern.span
                    ),
                    case.pattern.span,
                )
            elif isinstance(case.pattern, IRV03WildcardPattern):
                guard = BoolConstant(True, case.pattern.span)
            else:
                raise _UnsupportedV03(
                    f"unsupported ADT pattern: {type(case.pattern).__name__}"
                )
            case_postcondition = _substitute_formula(postcondition, replacements)
            case_body = _substitute_statements(case.body, replacements)
            case_fragment = _sequence(
                case_body, case_postcondition, result_symbol, module,
                verified_callees, next_symbol, extra_symbols,
            )
            branch_formulas.append(
                _implies_v03(guard, case_fragment.precondition, case.span)
                if not isinstance(case.pattern, IRV03WildcardPattern)
                else case_fragment.precondition
            )
            branch_conditions.extend(case_fragment.conditions)
            branch_unsupported.extend(case_fragment.unsupported)
            branch_complete = branch_complete and case_fragment.complete
        base = _and_v03([_defined(subject), *branch_formulas], span)
        return _Fragment(
            _apply_call_events(events, base),
            tuple(branch_conditions),
            branch_complete,
            tuple(branch_unsupported),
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
        elif isinstance(node, (IRV03Call, IRV03Constructor)):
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
            f"String theory and type {current!r} are outside the v0.3 Int/Bool proof profile"
        )
    return current


def generate_weakest_preconditions_v03(
    module: IRV03BodyModule,
    body: IRV03FunctionBody,
    *,
    verified_callees: frozenset = frozenset(),
    header_override: IRFunctionHeaderV03 | None = None,
) -> V03WeakestPreconditionResult:
    """Generate VCs for one validated v0.3 body; unsupported constructs are UNKNOWN."""
    diagnostics = validate_body_module(module)
    if diagnostics:
        raise WPGenerationError(
            "invalid typed IR v0.3: "
            + "; ".join(item.message for item in diagnostics)
        )
    if header_override is None and body not in module.bodies:
        raise WPGenerationError("function body does not belong to the validated module")
    if not any(
        item.function_id == body.function_id for item in module.bodies
    ):
        raise WPGenerationError("function body does not belong to the validated module")
    header = header_override or next(
        (
            item
            for item in module.declarations.functions
            if item.function_id == body.function_id
        ),
        None,
    )
    if header is None or header.function_id != body.function_id:
        raise WPGenerationError("function body has no matching declaration header")

    unsupported: list[str] = []
    complete = True
    if header.type_parameters:
        complete = False
        unsupported.append("generic function verification is not yet implemented")
    for type_expr in (*header.parameter_types, header.result_type):
        try:
            _primitive_sort(type_expr)
        except _UnsupportedV03 as exc:
            if isinstance(type_expr, AppliedType) and (
                (
                    type_expr.constructor in BUILTIN_CONSTRUCTORS
                    and BUILTIN_CONSTRUCTORS[type_expr.constructor].arity
                    == len(type_expr.arguments)
                )
                or any(
                    item.name == type_expr.constructor
                    and item.arity == len(type_expr.arguments)
                    for item in module.declarations.type_constructors
                )
            ):
                continue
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

    symbol_types = _collect_symbol_types(header, body)
    next_symbol = [max((item.value for item, _ in symbol_types), default=-1) + 1]
    extra_symbols: dict[SymbolId, TypeExpr] = {}
    raw_preconditions = [
        V03Predicate(item, item.span)
        for item in (*parameter_refinements, *body.requires)
    ]
    precondition = _and_v03(raw_preconditions, header.span)
    precondition_definedness = BoolConstant(True, header.span)
    postcondition = _and_v03(
        [V03Predicate(item, item.span) for item in body.ensures],
        header.span,
    )
    try:
        prepared_requires: list[IRV03Expression] = []
        requires_events: list[_CallEvent] = []
        for item in body.requires:
            prepared, events = _prepare_expression(
                item, module, verified_callees, next_symbol, extra_symbols,
                contract_context=True,
            )
            prepared_requires.append(prepared)
            requires_events.extend(events)
        precondition_terms = [
            V03Predicate(item, item.span) for item in parameter_refinements
        ]
        precondition_terms.extend(
            V03Predicate(item, item.span) for item in prepared_requires
        )
        precondition = _apply_call_events(
            tuple(requires_events),
            _and_v03(precondition_terms, header.span),
        )
        precondition_definedness = _and_v03(
            [
                *[_defined(item) for item in parameter_refinements],
                *[_defined(item) for item in prepared_requires],
            ],
            header.span,
        )

        prepared_ensures: list[IRV03Expression] = []
        ensures_events: list[_CallEvent] = []
        for item in body.ensures:
            prepared, events = _prepare_expression(
                item, module, verified_callees, next_symbol, extra_symbols
            )
            prepared_ensures.append(prepared)
            ensures_events.extend(events)
        postcondition = _apply_call_events(
            tuple(ensures_events),
            _and_v03(
                [V03Predicate(item, item.span) for item in prepared_ensures],
                header.span,
            ),
        )
        body_fragment = _sequence(
            tuple(remaining), postcondition, body.result_symbol, module,
            verified_callees, next_symbol, extra_symbols,
        )
    except _UnsupportedV03 as exc:
        complete = False
        unsupported.append(str(exc))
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
        tuple(sorted(
            (*_collect_symbol_types(header, body), *extra_symbols.items()),
            key=lambda item: item[0].value,
        )),
    )
