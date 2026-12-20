"""Executable-body layer for typed IR v0.3.

This is an additive, fail-closed representation. The v0.2 compiler remains the
production lowering path until body validation, verification, and backend
support are integrated end-to-end.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias

from verity.frontend.ast import SourceSpan
from verity.ir import SymbolId
from verity.ir_v03 import (\n    ConstructorId,\n    FunctionId,\n    IRModuleV03,\n    validate_module_v03,\n)
from verity.types import TypeExpr, validate_type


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
    """Validate executable IR identities, scopes, call effects and match tags.

    This pass deliberately does not infer or prove expression typing. It
    checks declared structural type well-formedness and exact metadata
    consistency; unsupported semantic claims remain the verifier's job.
    """
    from verity.types import AppliedType

    diagnostics: list[IRV03BodyDiagnostic] = []
    declaration_diagnostics = __import__(
        "verity.ir_v03", fromlist=["validate_module_v03"]
    ).validate_module_v03(module.declarations)
    diagnostics.extend(
        IRV03BodyDiagnostic(item.code, item.message, item.span)
        for item in declaration_diagnostics
    )
    functions = {item.function_id: item for item in module.declarations.functions}
    constructors = {
        item.constructor_id: item for item in module.declarations.data_constructors
    }
    if len({body.function_id for body in module.bodies}) != len(module.bodies):
        span = module.declarations.functions[0].span if module.declarations.functions else SourceSpan(1, 1, 1, 1, 0, 0)
        diagnostics.append(IRV03BodyDiagnostic("V3101", "duplicate function body", span))
    body_ids = {body.function_id for body in module.bodies}
    for function_id in body_ids - functions.keys():
        span = module.declarations.functions[0].span if module.declarations.functions else SourceSpan(1, 1, 1, 1, 0, 0)
        diagnostics.append(IRV03BodyDiagnostic("V3102", "body references an unknown function identity", span))
    for function_id in functions.keys() - body_ids:
        diagnostics.append(IRV03BodyDiagnostic(
            "V3103", f"function '{functions[function_id].name}' has no executable body",
            functions[function_id].span,
        ))

    for body in module.bodies:
        function = functions.get(body.function_id)
        if function is None:
            continue
        if len(body.parameter_symbols) != len(function.parameter_types):
            diagnostics.append(IRV03BodyDiagnostic(
                "V3104", "parameter symbol count does not match function signature",
                function.span,
            ))
        scope: set[SymbolId] = set(body.parameter_symbols)
        if len(scope) != len(body.parameter_symbols):
            diagnostics.append(IRV03BodyDiagnostic(
                "V3105", "duplicate parameter symbol identity", function.span
            ))

        def check_expr(\n            expr: IRV03Expression,\n            visible: set[SymbolId],\n            enclosing_effects: frozenset[str] = function.effects,\n            type_variables: frozenset[str] = frozenset(function.type_parameters),\n        ) -> None:
            try:
                validate_type(expr.type if isinstance(expr, (IRV03Literal, IRV03Variable)) else (
                    expr.result_type
                ), module.declarations.type_constructors and {
                    item.name: item for item in module.declarations.type_constructors
                } or {}, type_variables=type_variables)
            except (TypeError, ValueError) as exc:
                diagnostics.append(IRV03BodyDiagnostic("V3106", str(exc), expr.span))
            if isinstance(expr, IRV03Variable):
                if expr.symbol_id not in visible:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3107", "variable references an identity outside its lexical scope", expr.span
                    ))
            elif isinstance(expr, IRV03Call):
                target = functions.get(expr.function_id)
                if target is None:
                    diagnostics.append(IRV03BodyDiagnostic("V3108", "call references an unknown function", expr.span))
                else:
                    if len(expr.arguments) != len(target.parameter_types):
                        diagnostics.append(IRV03BodyDiagnostic("V3109", "call argument count mismatch", expr.span))
                    if len(expr.type_arguments) != len(target.type_parameters):
                        diagnostics.append(IRV03BodyDiagnostic("V3110", "call type-argument count mismatch", expr.span))
                    if expr.effects != target.effects:
                        diagnostics.append(IRV03BodyDiagnostic("V3111", "call effect metadata differs from target declaration", expr.span))
                    if not expr.effects.issubset(enclosing_effects):
                        diagnostics.append(IRV03BodyDiagnostic("V3112", "call effects exceed enclosing function effects", expr.span))
                for arg in expr.arguments:
                    check_expr(arg, visible, enclosing_effects, type_variables)
            elif isinstance(expr, IRV03Constructor):
                target = constructors.get(expr.constructor_id)
                if target is None:
                    diagnostics.append(IRV03BodyDiagnostic("V3113", "constructor expression references an unknown identity", expr.span))
                elif len(expr.arguments) != len(target.field_types):
                    diagnostics.append(IRV03BodyDiagnostic("V3114", "constructor argument count mismatch", expr.span))
                for arg in expr.arguments:
                    check_expr(arg, visible)

        def check_statements(statements: tuple[IRV03Statement, ...], inherited: set[SymbolId]) -> set[SymbolId]:
            visible = set(inherited)
            for statement in statements:
                if isinstance(statement, IRV03Binding):
                    check_expr(statement.value, visible, function.effects, frozenset(function.type_parameters))
                    if statement.symbol_id in visible:
                        diagnostics.append(IRV03BodyDiagnostic("V3115", "duplicate or shadowed symbol identity", statement.span))
                    visible.add(statement.symbol_id)
                elif isinstance(statement, IRV03Return):
                    check_expr(statement.value, visible)
                elif isinstance(statement, IRV03If):
                    check_expr(statement.condition, visible, function.effects, frozenset(function.type_parameters))
                    check_statements(statement.then_body, visible)
                    check_statements(statement.else_body, visible)
                elif isinstance(statement, IRV03Match):
                    check_expr(statement.subject, visible, function.effects, frozenset(function.type_parameters))
                    seen: set[ConstructorId] = set()
                    wildcard_seen = False
                    subject_type = statement.subject.type if isinstance(statement.subject, (IRV03Literal, IRV03Variable)) else statement.subject.result_type
                    expected_tags: set[ConstructorId] = set()
                    if isinstance(subject_type, AppliedType):
                        expected_tags = {
                            item.constructor_id for item in module.declarations.data_constructors
                            if item.parent_type == subject_type.constructor
                        }
                    for case in statement.cases:
                        local = set(visible)
                        if isinstance(case.pattern, IRV03WildcardPattern):
                            if wildcard_seen:
                                diagnostics.append(IRV03BodyDiagnostic("V3116", "duplicate wildcard match case", case.span))
                            wildcard_seen = True
                        else:
                            pattern = case.pattern
                            constructor = constructors.get(pattern.constructor_id)
                            if constructor is None:
                                diagnostics.append(IRV03BodyDiagnostic("V3117", "pattern references an unknown constructor", pattern.span))
                            else:
                                if pattern.constructor_id in seen:
                                    diagnostics.append(IRV03BodyDiagnostic("V3118", "duplicate constructor pattern", pattern.span))
                                seen.add(pattern.constructor_id)
                                if isinstance(subject_type, AppliedType) and constructor.parent_type != subject_type.constructor:
                                    diagnostics.append(IRV03BodyDiagnostic("V3119", "pattern constructor does not belong to subject ADT", pattern.span))
                                if len(pattern.binders) != len(constructor.field_types):
                                    diagnostics.append(IRV03BodyDiagnostic("V3120", "pattern binder count mismatch", pattern.span))
                                for symbol, _ in pattern.binders:
                                    if symbol in local:
                                        diagnostics.append(IRV03BodyDiagnostic("V3121", "pattern binder identity collision", pattern.span))
                                    local.add(symbol)
                        check_statements(case.body, local)
                    if expected_tags and not wildcard_seen and seen != expected_tags:
                        diagnostics.append(IRV03BodyDiagnostic("V3122", "match is not exhaustive over the declared closed ADT", statement.span))
        check_statements(body.body, scope)
    return tuple(diagnostics)
