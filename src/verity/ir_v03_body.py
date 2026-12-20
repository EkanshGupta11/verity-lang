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
from verity.types import (
    AppliedType,
    PrimitiveType,
    TypeAlgebraError,
    TypeExpr,
    substitute_type,
    unify_types,
    validate_type,
)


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
    """Validate executable IR identities, expression types, effects and ADT cases.

    This is a structural validator, not a theorem prover. It rejects any
    expression whose declared type cannot be checked against its operands.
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
                "V3103", f"function '{function.name}' has no executable body",
                function.span,
            )
        )

    def report_type_error(code: str, expected: TypeExpr, actual: TypeExpr, span: SourceSpan) -> None:
        try:
            unify_types(expected, actual)
        except TypeAlgebraError:
            diagnostics.append(
                IRV03BodyDiagnostic(
                    code,
                    f"type mismatch: expected {expected!r}, got {actual!r}",
                    span,
                )
            )
            return
        # A successful unification that requires inventing a substitution is
        # not proof of compatibility at this IR boundary.
        if expected != actual:
            diagnostics.append(
                IRV03BodyDiagnostic(
                    code,
                    f"type mismatch: expected {expected!r}, got {actual!r}",
                    span,
                )
            )

    def validate_structural_type(
        value: TypeExpr, variables: frozenset[str], span: SourceSpan
    ) -> bool:
        try:
            validate_type(value, type_constructors, type_variables=variables)
        except (TypeError, ValueError) as exc:
            diagnostics.append(IRV03BodyDiagnostic("V3106", str(exc), span))
            return False
        return True

    for body in module.bodies:
        function = functions.get(body.function_id)
        if function is None:
            continue
        if len(body.parameter_symbols) != len(function.parameter_types):
            diagnostics.append(
                IRV03BodyDiagnostic(
                    "V3104", "parameter symbol count does not match function signature",
                    function.span,
                )
            )
        if len(set(body.parameter_symbols)) != len(body.parameter_symbols):
            diagnostics.append(
                IRV03BodyDiagnostic(
                    "V3105", "duplicate parameter symbol identity", function.span
                )
            )
        quantified = frozenset(function.type_parameters)
        symbol_types: dict[SymbolId, TypeExpr] = {}
        defined_symbols = set(body.parameter_symbols)
        for symbol, parameter_type in zip(body.parameter_symbols, function.parameter_types):
            symbol_types[symbol] = parameter_type

        def expression_type(
            expr: IRV03Expression,
            visible: set[SymbolId],
            body_symbol_types: dict[SymbolId, TypeExpr] = symbol_types,
            body_type_variables: frozenset[str] = quantified,
            current_function: object = function,
        ) -> TypeExpr | None:
            declared_type = (
                expr.type if isinstance(expr, (IRV03Literal, IRV03Variable))
                else expr.result_type
            )
            if not validate_structural_type(declared_type, body_type_variables, expr.span):
                return None

            if isinstance(expr, IRV03Literal):
                valid_literal = (
                    (type(expr.value) is bool and declared_type == PrimitiveType("Bool"))
                    or (type(expr.value) is int and declared_type == PrimitiveType("Int"))
                    or (type(expr.value) is str and declared_type == PrimitiveType("String"))
                )
                if not valid_literal:
                    diagnostics.append(
                        IRV03BodyDiagnostic(
                            "V3124", "literal value does not match its declared primitive type",
                            expr.span,
                        )
                    )
                return declared_type

            if isinstance(expr, IRV03Variable):
                if expr.symbol_id not in visible:
                    diagnostics.append(
                        IRV03BodyDiagnostic(
                            "V3107", "variable references an identity outside its lexical scope",
                            expr.span,
                        )
                    )
                    return None
                actual = body_symbol_types.get(expr.symbol_id)
                if actual is None:
                    diagnostics.append(
                        IRV03BodyDiagnostic(
                            "V3125", "variable identity has no declared type", expr.span
                        )
                    )
                    return None
                report_type_error("V3126", actual, declared_type, expr.span)
                return actual

            if isinstance(expr, IRV03Call):
                target = functions.get(expr.function_id)
                if target is None:
                    diagnostics.append(
                        IRV03BodyDiagnostic("V3108", "call references an unknown function", expr.span)
                    )
                    for argument in expr.arguments:
                        expression_type(argument, visible)
                    return None
                if len(expr.arguments) != len(target.parameter_types):
                    diagnostics.append(
                        IRV03BodyDiagnostic("V3109", "call argument count mismatch", expr.span)
                    )
                if len(expr.type_arguments) != len(target.type_parameters):
                    diagnostics.append(
                        IRV03BodyDiagnostic("V3110", "call type-argument count mismatch", expr.span)
                    )
                if expr.effects != target.effects:
                    diagnostics.append(
                        IRV03BodyDiagnostic(
                            "V3111", "call effect metadata differs from target declaration", expr.span
                        )
                    )
                if not expr.effects.issubset(current_function.effects):
                    diagnostics.append(
                        IRV03BodyDiagnostic(
                            "V3112", "call effects exceed enclosing function effects", expr.span
                        )
                    )
                for type_argument in expr.type_arguments:
                    validate_structural_type(type_argument, body_type_variables, expr.span)
                substitutions = dict(zip(target.type_parameters, expr.type_arguments))
                instantiated_parameters = tuple(
                    substitute_type(item, substitutions) for item in target.parameter_types
                )
                instantiated_result = substitute_type(target.result_type, substitutions)
                for argument, expected in zip(expr.arguments, instantiated_parameters):
                    actual = expression_type(argument, visible)
                    if actual is not None:
                        report_type_error("V3127", expected, actual, argument.span)
                for argument in expr.arguments[len(instantiated_parameters):]:
                    expression_type(argument, visible)
                report_type_error("V3128", instantiated_result, expr.result_type, expr.span)
                return instantiated_result

            target_constructor = constructors.get(expr.constructor_id)
            if target_constructor is None:
                diagnostics.append(
                    IRV03BodyDiagnostic(
                        "V3113", "constructor expression references an unknown identity",
                        expr.span,
                    )
                )
                for argument in expr.arguments:
                    expression_type(argument, visible)
                return None
            parent_info = type_constructors.get(target_constructor.parent_type)
            if parent_info is None:
                diagnostics.append(
                    IRV03BodyDiagnostic(
                        "V3129", "constructor parent type is not declared", expr.span
                    )
                )
                return None
            if (
                not isinstance(expr.result_type, AppliedType)
                or expr.result_type.constructor != target_constructor.parent_type
                or len(expr.result_type.arguments) != parent_info.arity
            ):
                diagnostics.append(
                    IRV03BodyDiagnostic(
                        "V3130", "constructor result type does not match its declared ADT",
                        expr.span,
                    )
                )
                substitutions = {}
            else:
                substitutions = dict(zip(parent_info.type_parameters, expr.result_type.arguments))
            if len(expr.arguments) != len(target_constructor.field_types):
                diagnostics.append(
                    IRV03BodyDiagnostic(
                        "V3114", "constructor argument count mismatch", expr.span
                    )
                )
            for argument, field_type in zip(expr.arguments, target_constructor.field_types):
                actual = expression_type(argument, visible)
                expected = substitute_type(field_type, substitutions)
                if actual is not None:
                    report_type_error("V3131", expected, actual, argument.span)
            for argument in expr.arguments[len(target_constructor.field_types):]:
                expression_type(argument, visible)
            return expr.result_type

        def check_statements(
            statements: tuple[IRV03Statement, ...],
            inherited: set[SymbolId],
            body_symbol_types: dict[SymbolId, TypeExpr] = symbol_types,
            body_type_variables: frozenset[str] = quantified,
            current_function: object = function,
            body_defined_symbols: set[SymbolId] = defined_symbols,
        ) -> None:
            visible = set(inherited)
            for statement in statements:
                if isinstance(statement, IRV03Binding):
                    validate_structural_type(statement.type, body_type_variables, statement.span)
                    actual = expression_type(statement.value, visible)
                    if actual is not None:
                        report_type_error("V3132", statement.type, actual, statement.span)
                    if statement.symbol_id in body_defined_symbols:
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3136", "symbol identity is reused within the function body",
                                statement.span,
                            )
                        )
                    else:
                        body_defined_symbols.add(statement.symbol_id)
                        visible.add(statement.symbol_id)
                        body_symbol_types[statement.symbol_id] = statement.type
                elif isinstance(statement, IRV03Return):
                    actual = expression_type(statement.value, visible)
                    if actual is not None:
                        report_type_error("V3133", current_function.result_type, actual, statement.span)
                elif isinstance(statement, IRV03If):
                    condition_type = expression_type(statement.condition, visible)
                    if condition_type is not None:
                        report_type_error(
                            "V3134", PrimitiveType("Bool"), condition_type,
                            statement.condition.span,
                        )
                    # Each branch receives an independent lexical/type scope.
                    check_statements(statement.then_body, set(visible))
                    check_statements(statement.else_body, set(visible))
                elif isinstance(statement, IRV03Match):
                    subject_type = expression_type(statement.subject, visible)
                    seen: set[ConstructorId] = set()
                    wildcard_seen = False
                    expected_tags: set[ConstructorId] = set()
                    parent_info = None
                    substitutions: dict[str, TypeExpr] = {}
                    if isinstance(subject_type, AppliedType):
                        parent_info = type_constructors.get(subject_type.constructor)
                        expected_tags = {
                            item.constructor_id
                            for item in module.declarations.data_constructors
                            if item.parent_type == subject_type.constructor
                        }
                        if parent_info is not None and len(subject_type.arguments) == parent_info.arity:
                            substitutions = dict(
                                zip(parent_info.type_parameters, subject_type.arguments)
                            )
                    for case in statement.cases:
                        local_scope = set(visible)
                        if wildcard_seen:
                            diagnostics.append(
                                IRV03BodyDiagnostic(
                                    "V3137", "match case is unreachable after a wildcard",
                                    case.span,
                                )
                            )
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
                                        "V3117", "pattern references an unknown constructor",
                                        pattern.span,
                                    )
                                )
                            else:
                                if pattern.constructor_id in seen:
                                    diagnostics.append(
                                        IRV03BodyDiagnostic(
                                            "V3118", "duplicate constructor pattern", pattern.span
                                        )
                                    )
                                seen.add(pattern.constructor_id)
                                if parent_info is None or constructor.parent_type != parent_info.name:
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
                                for (symbol_id, binder_type), field_type in zip(
                                    pattern.binders, constructor.field_types
                                ):
                                    expected_binder = substitute_type(field_type, substitutions)
                                    validate_structural_type(binder_type, body_type_variables, pattern.span)
                                    report_type_error(
                                        "V3135", expected_binder, binder_type, pattern.span
                                    )
                                    if symbol_id in body_defined_symbols:
                                        diagnostics.append(
                                            IRV03BodyDiagnostic(
                                                "V3121", "pattern binder identity collision",
                                                pattern.span,
                                            )
                                        )
                                    else:
                                        body_defined_symbols.add(symbol_id)
                                        local_scope.add(symbol_id)
                                        body_symbol_types[symbol_id] = expected_binder
                        check_statements(case.body, local_scope)
                    if expected_tags and not wildcard_seen and seen != expected_tags:
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3122", "match is not exhaustive over the declared closed ADT",
                                statement.span,
                            )
                        )

        check_statements(body.body, set(body.parameter_symbols))
    return tuple(diagnostics)
