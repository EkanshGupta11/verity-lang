"""Executable-body layer for typed IR v0.3.

The v0.2 compiler remains the production lowering path until v0.3 bodies
are integrated with semantic lowering, verification, and code generation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias

from verity.frontend.ast import SourceSpan
from verity.ir import SymbolId
from verity.ir_v03 import (
    ConstructorId,
    FunctionId,
    IRModuleV03,
    validate_module_v03,
)
from verity.types import AppliedType, TypeExpr, validate_type


@dataclass(frozen=True, slots=True)
class IRV03Literal:
    value: int | bool | str
    type: TypeExpr
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Variable:
    symbol_id: SymbolId
    type: TypeExpr
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Call:
    function_id: FunctionId
    type_arguments: tuple[TypeExpr, ...]
    arguments: tuple[IRV03Expression, ...]
    result_type: TypeExpr
    effects: frozenset[str]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Constructor:
    constructor_id: ConstructorId
    arguments: tuple[IRV03Expression, ...]
    result_type: TypeExpr
    span: SourceSpan


IRV03Expression: TypeAlias = (
    IRV03Literal | IRV03Variable | IRV03Call | IRV03Constructor
)


@dataclass(frozen=True, slots=True)
class IRV03Binding:
    symbol_id: SymbolId
    type: TypeExpr
    mutable: bool
    value: IRV03Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Return:
    value: IRV03Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03If:
    condition: IRV03Expression
    then_body: tuple[IRV03Statement, ...]
    else_body: tuple[IRV03Statement, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03ConstructorPattern:
    constructor_id: ConstructorId
    binders: tuple[tuple[SymbolId, TypeExpr], ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03WildcardPattern:
    span: SourceSpan


IRV03Pattern: TypeAlias = IRV03ConstructorPattern | IRV03WildcardPattern


@dataclass(frozen=True, slots=True)
class IRV03MatchCase:
    pattern: IRV03Pattern
    body: tuple[IRV03Statement, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Match:
    subject: IRV03Expression
    cases: tuple[IRV03MatchCase, ...]
    span: SourceSpan


IRV03Statement: TypeAlias = (
    IRV03Binding | IRV03Return | IRV03If | IRV03Match
)


@dataclass(frozen=True, slots=True)
class IRV03FunctionBody:
    function_id: FunctionId
    parameter_symbols: tuple[SymbolId, ...]
    body: tuple[IRV03Statement, ...]


@dataclass(frozen=True, slots=True)
class IRV03BodyModule:
    declarations: IRModuleV03
    bodies: tuple[IRV03FunctionBody, ...]


@dataclass(frozen=True, slots=True)
class IRV03BodyDiagnostic:
    code: str
    message: str
    span: SourceSpan


def validate_body_module(module: IRV03BodyModule) -> tuple[IRV03BodyDiagnostic, ...]:
    """Check identities, lexical scope, declared effects and closed ADT tags.

    This validator intentionally does not claim full expression type
    compatibility, generic instantiation, or control-flow correctness.
    Those checks must be completed before this representation is executable.
    """
    diagnostics = [
        IRV03BodyDiagnostic(item.code, item.message, item.span)
        for item in validate_module_v03(module.declarations)
    ]
    functions = {item.function_id: item for item in module.declarations.functions}
    constructors = {
        item.constructor_id: item for item in module.declarations.data_constructors
    }
    type_constructors = {
        item.name: item for item in module.declarations.type_constructors
    }
    fallback_span = (
        module.declarations.functions[0].span
        if module.declarations.functions
        else SourceSpan(1, 1, 1, 1, 0, 0)
    )

    body_ids = [body.function_id for body in module.bodies]
    if len(set(body_ids)) != len(body_ids):
        diagnostics.append(
            IRV03BodyDiagnostic("V3101", "duplicate function body", fallback_span)
        )
    for function_id in set(body_ids) - functions.keys():
        diagnostics.append(
            IRV03BodyDiagnostic(
                "V3102", "body references an unknown function identity", fallback_span
            )
        )
    for function_id in functions.keys() - set(body_ids):
        function = functions[function_id]
        diagnostics.append(
            IRV03BodyDiagnostic(
                "V3103",
                f"function '{function.name}' has no executable body",
                function.span,
            )
        )

    for body in module.bodies:
        function = functions.get(body.function_id)
        if function is None:
            continue
        if len(body.parameter_symbols) != len(function.parameter_types):
            diagnostics.append(
                IRV03BodyDiagnostic(
                    "V3104",
                    "parameter symbol count does not match function signature",
                    function.span,
                )
            )
        initial_scope = set(body.parameter_symbols)
        if len(initial_scope) != len(body.parameter_symbols):
            diagnostics.append(
                IRV03BodyDiagnostic(
                    "V3105", "duplicate parameter symbol identity", function.span
                )
            )
        quantified = frozenset(function.type_parameters)

        def expression_type(expr: IRV03Expression) -> TypeExpr:
            if isinstance(expr, (IRV03Literal, IRV03Variable)):
                return expr.type
            return expr.result_type

        def check_expr(
            expr: IRV03Expression,
            visible: set[SymbolId],
            enclosing_effects: frozenset[str],
            type_variables: frozenset[str] = quantified,
        ) -> None:
            try:
                validate_type(
                    expression_type(expr),
                    type_constructors,
                    type_variables=type_variables,
                )
            except (TypeError, ValueError) as exc:
                diagnostics.append(
                    IRV03BodyDiagnostic("V3106", str(exc), expr.span)
                )
            if isinstance(expr, IRV03Variable):
                if expr.symbol_id not in visible:
                    diagnostics.append(
                        IRV03BodyDiagnostic(
                            "V3107",
                            "variable references an identity outside its lexical scope",
                            expr.span,
                        )
                    )
            elif isinstance(expr, IRV03Call):
                target = functions.get(expr.function_id)
                if target is None:
                    diagnostics.append(
                        IRV03BodyDiagnostic(
                            "V3108", "call references an unknown function", expr.span
                        )
                    )
                else:
                    if len(expr.arguments) != len(target.parameter_types):
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3109", "call argument count mismatch", expr.span
                            )
                        )
                    if len(expr.type_arguments) != len(target.type_parameters):
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3110", "call type-argument count mismatch", expr.span
                            )
                        )
                    if expr.effects != target.effects:
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3111",
                                "call effect metadata differs from target declaration",
                                expr.span,
                            )
                        )
                    if not expr.effects.issubset(enclosing_effects):
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3112",
                                "call effects exceed enclosing function effects",
                                expr.span,
                            )
                        )
                for argument in expr.arguments:
                    check_expr(argument, visible, enclosing_effects, type_variables)
            elif isinstance(expr, IRV03Constructor):
                target = constructors.get(expr.constructor_id)
                if target is None:
                    diagnostics.append(
                        IRV03BodyDiagnostic(
                            "V3113",
                            "constructor expression references an unknown identity",
                            expr.span,
                        )
                    )
                elif len(expr.arguments) != len(target.field_types):
                    diagnostics.append(
                        IRV03BodyDiagnostic(
                            "V3114", "constructor argument count mismatch", expr.span
                        )
                    )
                for argument in expr.arguments:
                    check_expr(argument, visible, enclosing_effects, type_variables)

        def check_statements(
            statements: tuple[IRV03Statement, ...],
            inherited: set[SymbolId],
            enclosing_effects: frozenset[str] = function.effects,
            type_variables: frozenset[str] = quantified,
        ) -> None:
            visible = set(inherited)
            for statement in statements:
                if isinstance(statement, IRV03Binding):
                    check_expr(statement.value, visible, enclosing_effects, type_variables)
                    if statement.symbol_id in visible:
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3115",
                                "duplicate or shadowed symbol identity",
                                statement.span,
                            )
                        )
                    visible.add(statement.symbol_id)
                elif isinstance(statement, IRV03Return):
                    check_expr(statement.value, visible, enclosing_effects, type_variables)
                elif isinstance(statement, IRV03If):
                    check_expr(statement.condition, visible, enclosing_effects, type_variables)
                    check_statements(statement.then_body, visible, enclosing_effects, type_variables)
                    check_statements(statement.else_body, visible, enclosing_effects, type_variables)
                elif isinstance(statement, IRV03Match):
                    check_expr(statement.subject, visible, enclosing_effects, type_variables)
                    seen: set[ConstructorId] = set()
                    wildcard_seen = False
                    subject_type = expression_type(statement.subject)
                    expected_tags: set[ConstructorId] = set()
                    if isinstance(subject_type, AppliedType):
                        expected_tags = {
                            item.constructor_id
                            for item in module.declarations.data_constructors
                            if item.parent_type == subject_type.constructor
                        }
                    for case in statement.cases:
                        local_scope = set(visible)
                        pattern = case.pattern
                        if isinstance(pattern, IRV03WildcardPattern):
                            if wildcard_seen:
                                diagnostics.append(
                                    IRV03BodyDiagnostic(
                                        "V3116", "duplicate wildcard match case", case.span
                                    )
                                )
                            wildcard_seen = True
                        else:
                            constructor = constructors.get(pattern.constructor_id)
                            if constructor is None:
                                diagnostics.append(
                                    IRV03BodyDiagnostic(
                                        "V3117",
                                        "pattern references an unknown constructor",
                                        pattern.span,
                                    )
                                )
                            else:
                                if pattern.constructor_id in seen:
                                    diagnostics.append(
                                        IRV03BodyDiagnostic(
                                            "V3118",
                                            "duplicate constructor pattern",
                                            pattern.span,
                                        )
                                    )
                                seen.add(pattern.constructor_id)
                                if (
                                    isinstance(subject_type, AppliedType)
                                    and constructor.parent_type != subject_type.constructor
                                ):
                                    diagnostics.append(
                                        IRV03BodyDiagnostic(
                                            "V3119",
                                            "pattern constructor does not belong to subject ADT",
                                            pattern.span,
                                        )
                                    )
                                if len(pattern.binders) != len(constructor.field_types):
                                    diagnostics.append(
                                        IRV03BodyDiagnostic(
                                            "V3120", "pattern binder count mismatch", pattern.span
                                        )
                                    )
                                for symbol_id, binder_type in pattern.binders:
                                    try:
                                        validate_type(
                                            binder_type,
                                            type_constructors,
                                            type_variables=type_variables,
                                        )
                                    except (TypeError, ValueError) as exc:
                                        diagnostics.append(
                                            IRV03BodyDiagnostic("V3123", str(exc), pattern.span)
                                        )
                                    if symbol_id in local_scope:
                                        diagnostics.append(
                                            IRV03BodyDiagnostic(
                                                "V3121",
                                                "pattern binder identity collision",
                                                pattern.span,
                                            )
                                        )
                                    local_scope.add(symbol_id)
                        check_statements(case.body, local_scope, enclosing_effects, type_variables)
                    if expected_tags and not wildcard_seen and seen != expected_tags:
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3122",
                                "match is not exhaustive over the declared closed ADT",
                                statement.span,
                            )
                        )

        check_statements(body.body, initial_scope)
    return tuple(diagnostics)
