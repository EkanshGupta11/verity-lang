"""Executable-body layer for typed IR v0.3.

The v0.2 compiler remains the production lowering path until v0.3 bodies
are integrated with semantic lowering, verification, and code generation.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TypeAlias

from verity.frontend.ast import SourceSpan
from verity.ir import SymbolId
from verity.ir_v03 import (
    ConstructorId,
    FunctionId,
    IRConstructorHeaderV03,
    IRModuleV03,
    module_v03_from_data,
    module_v03_to_data,
    validate_module_v03,
)
from verity.types import (
    BUILTIN_CONSTRUCTORS,
    AppliedType,
    PrimitiveType,
    RefinementType,
    TypeAlgebraError,
    TypeExpr,
    TypeVariable,
    substitute_type,
    type_from_data,
    type_to_data,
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
class IRV03Unary:
    operator: str
    operand: IRV03Expression
    result_type: TypeExpr
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Binary:
    operator: str
    left: IRV03Expression
    right: IRV03Expression
    result_type: TypeExpr
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Compare:
    operator: str
    left: IRV03Expression
    right: IRV03Expression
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
class IRV03ObjectMethodCall:
    """Call a manifest-declared method on an opaque Python Object handle.

    The receiver must be an Object[T] value. Only methods declared in an
    interop manifest for T may be invoked. The underlying Python object
    remains unverified.
    """

    receiver: IRV03Expression
    method_name: str
    arguments: tuple[IRV03Expression, ...]
    result_type: TypeExpr
    effects: frozenset[str]
    object_type: str
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Constructor:
    constructor_id: ConstructorId
    arguments: tuple[IRV03Expression, ...]
    result_type: TypeExpr
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03RefinementCheck:
    value: IRV03Expression
    predicate: IRV03Expression
    value_symbol: SymbolId
    result_type: RefinementType
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Move:
    source_symbol: SymbolId
    result_type: TypeExpr
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Borrow:
    owner_symbol: SymbolId
    mutable: bool
    result_type: TypeExpr
    span: SourceSpan


IRV03Expression: TypeAlias = (
    IRV03Literal | IRV03Variable | IRV03Unary | IRV03Binary
    | IRV03Compare | IRV03Call | IRV03ObjectMethodCall | IRV03Constructor
    | IRV03RefinementCheck | IRV03Move | IRV03Borrow
)


@dataclass(frozen=True, slots=True)
class IRV03Binding:
    symbol_id: SymbolId
    type: TypeExpr
    mutable: bool
    value: IRV03Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Assign:
    symbol_id: SymbolId
    value: IRV03Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Assert:
    condition: IRV03Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03Release:
    borrow_symbol: SymbolId
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRV03OwnershipPhi:
    condition: IRV03Expression
    then_moved: tuple[SymbolId, ...]
    else_moved: tuple[SymbolId, ...]
    merged_moved: tuple[SymbolId, ...]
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
class IRV03While:
    condition: IRV03Expression
    invariants: tuple[IRV03Expression, ...]
    body: tuple[IRV03Statement, ...]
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
    IRV03Binding | IRV03Assign | IRV03Assert | IRV03Release | IRV03OwnershipPhi | IRV03Return | IRV03If | IRV03While | IRV03Match
)


@dataclass(frozen=True, slots=True)
class IRV03FunctionBody:
    function_id: FunctionId
    parameter_symbols: tuple[SymbolId, ...]
    body: tuple[IRV03Statement, ...]
    requires: tuple[IRV03Expression, ...] = ()
    ensures: tuple[IRV03Expression, ...] = ()
    result_symbol: SymbolId | None = None


@dataclass(frozen=True, slots=True)
class IRV03BodyModule:
    declarations: IRModuleV03
    bodies: tuple[IRV03FunctionBody, ...]


@dataclass(frozen=True, slots=True)
class IRV03BodyDiagnostic:
    code: str
    message: str
    span: SourceSpan


def _validate_body_module_unchecked(module: IRV03BodyModule) -> tuple[IRV03BodyDiagnostic, ...]:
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
    next_constructor_id = max(
        (item.value for item in constructors), default=-1
    ) + 1
    builtin_fields = {
        "None": ("Option", ()),
        "Some": ("Option", (TypeVariable("T"),)),
        "Ok": ("Result", (TypeVariable("T"),)),
        "Err": ("Result", (TypeVariable("E"),)),
    }
    builtin_span = (
        module.declarations.functions[0].span
        if module.declarations.functions
        else SourceSpan(1, 1, 1, 1, 0, 0)
    )
    for offset, (name, (parent, fields)) in enumerate(builtin_fields.items()):
        header = IRConstructorHeaderV03(
            ConstructorId(next_constructor_id + offset),
            name,
            parent,
            fields,
            builtin_span,
        )
        constructors[header.constructor_id] = header
    type_constructors = dict(BUILTIN_CONSTRUCTORS)
    type_constructors.update(
        (item.name, item) for item in module.declarations.type_constructors
    )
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
        if function.external_alias is not None:
            continue
        diagnostics.append(
            IRV03BodyDiagnostic(
                "V3103", f"function '{function.name}' has no executable body",
                function.span,
            )
        )

    for body in module.bodies:
        function = functions.get(body.function_id)
        if function is not None and function.external_alias is not None:
            diagnostics.append(IRV03BodyDiagnostic(
                "V3200", "external function declarations cannot contain Verity bodies",
                function.span,
            ))

    def report_type_error(code: str, expected: TypeExpr, actual: TypeExpr, span: SourceSpan) -> None:
        if isinstance(actual, RefinementType) and actual.base == expected:
            return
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

    def expression_has_effects(expression: IRV03Expression) -> bool:
        # Ownership operations mutate linear state and are never pure, even
        # when their value type is otherwise admissible in a predicate.
        if isinstance(expression, (IRV03Move, IRV03Borrow)):
            return True
        if isinstance(expression, IRV03Call):
            return bool(expression.effects) or any(
                expression_has_effects(item) for item in expression.arguments
            )
        if isinstance(expression, IRV03ObjectMethodCall):
            return bool(expression.effects) or expression_has_effects(expression.receiver) or any(
                expression_has_effects(item) for item in expression.arguments
            )
        if isinstance(expression, IRV03Constructor):
            return any(expression_has_effects(item) for item in expression.arguments)
        if isinstance(expression, IRV03Unary):
            return expression_has_effects(expression.operand)
        if isinstance(expression, IRV03Binary):
            return expression_has_effects(expression.left) or expression_has_effects(expression.right)
        if isinstance(expression, IRV03Compare):
            return expression_has_effects(expression.left) or expression_has_effects(expression.right)
        if isinstance(expression, IRV03RefinementCheck):
            return expression_has_effects(expression.value) or expression_has_effects(expression.predicate)
        return False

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
        symbol_mutability: dict[SymbolId, bool] = {}
        defined_symbols = set(body.parameter_symbols)
        moved_symbols: set[SymbolId] = set()
        active_borrows: dict[SymbolId, dict[SymbolId, bool]] = {}
        borrow_owners: dict[SymbolId, tuple[SymbolId, bool]] = {}
        released_borrows: set[SymbolId] = set()
        for symbol, parameter_type in zip(body.parameter_symbols, function.parameter_types):
            symbol_types[symbol] = parameter_type
            symbol_mutability[symbol] = False
        if body.result_symbol is not None:
            if body.result_symbol in defined_symbols:
                diagnostics.append(IRV03BodyDiagnostic(
                    "V3156", "contract result symbol collides with a parameter", function.span
                ))
            else:
                defined_symbols.add(body.result_symbol)
                symbol_types[body.result_symbol] = function.result_type
                symbol_mutability[body.result_symbol] = False
        if body.ensures and body.result_symbol is None:
            diagnostics.append(IRV03BodyDiagnostic(
                "V3157", "postconditions require a result symbol", function.span
            ))

        def expression_type(
            expr: IRV03Expression,
            visible: set[SymbolId],
            body_symbol_types: dict[SymbolId, TypeExpr] = symbol_types,
            body_symbol_mutability: dict[SymbolId, bool] = symbol_mutability,
            body_type_variables: frozenset[str] = quantified,
            current_function: object = function,
            function_defined_symbols: set[SymbolId] = defined_symbols,
            moved_state: set[SymbolId] = moved_symbols,
            active_borrow_state: dict[SymbolId, dict[SymbolId, bool]] = active_borrows,
            borrow_owner_state: dict[SymbolId, tuple[SymbolId, bool]] = borrow_owners,
            released_borrow_state: set[SymbolId] = released_borrows,
        ) -> TypeExpr | None:
            declared_type = (
                expr.type if isinstance(expr, (IRV03Literal, IRV03Variable))
                else PrimitiveType("Bool") if isinstance(expr, IRV03Compare)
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
                if expr.symbol_id in moved_state:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3170", "use of a moved value", expr.span
                    ))
                if expr.symbol_id in released_borrow_state:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3175", "use of a released borrow handle", expr.span
                    ))
                if expr.symbol_id in borrow_owner_state:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3186", "borrow handles may only be used by release",
                        expr.span,
                    ))
                if any(active_borrow_state.get(expr.symbol_id, {}).values()):
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3176", "owner cannot be accessed while mutably borrowed", expr.span
                    ))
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

            if isinstance(expr, IRV03Unary):
                operand_type = expression_type(expr.operand, visible)
                expected_operand = (
                    PrimitiveType("Bool") if expr.operator == "not"
                    else PrimitiveType("Int")
                )
                if expr.operator not in {"not", "-"}:
                    diagnostics.append(
                        IRV03BodyDiagnostic("V3140", "unsupported unary operator", expr.span)
                    )
                elif operand_type is not None:
                    report_type_error("V3141", expected_operand, operand_type, expr.operand.span)
                report_type_error("V3142", expected_operand, declared_type, expr.span)
                return expected_operand

            if isinstance(expr, IRV03Binary):
                left_type = expression_type(expr.left, visible)
                right_type = expression_type(expr.right, visible)
                boolean_operator = expr.operator in {"and", "or"}
                expected_operand = PrimitiveType("Bool" if boolean_operator else "Int")
                if expr.operator not in {"+", "-", "*", "//", "%", "and", "or"}:
                    diagnostics.append(
                        IRV03BodyDiagnostic("V3143", "unsupported binary operator", expr.span)
                    )
                else:
                    if left_type is not None:
                        report_type_error("V3144", expected_operand, left_type, expr.left.span)
                    if right_type is not None:
                        report_type_error("V3145", expected_operand, right_type, expr.right.span)
                report_type_error(
                    "V3146", expected_operand if boolean_operator else PrimitiveType("Int"),
                    declared_type, expr.span,
                )
                return declared_type

            if isinstance(expr, IRV03Compare):
                left_type = expression_type(expr.left, visible)
                right_type = expression_type(expr.right, visible)
                if expr.operator not in {"==", "!=", "<", "<=", ">", ">="}:
                    diagnostics.append(
                        IRV03BodyDiagnostic("V3147", "unsupported comparison operator", expr.span)
                    )
                elif left_type is not None and right_type is not None:
                    left_base = left_type.base if isinstance(left_type, RefinementType) else left_type
                    right_base = right_type.base if isinstance(right_type, RefinementType) else right_type
                    if left_base != right_base:
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3148", "comparison operands must have identical base types", expr.span
                            )
                        )
                    elif expr.operator in {"<", "<=", ">", ">="} and left_base not in {
                        PrimitiveType("Int"), PrimitiveType("String")
                    }:
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3149", "ordered comparison requires Int or String operands",
                                expr.span,
                            )
                        )
                return PrimitiveType("Bool")

            if isinstance(expr, IRV03RefinementCheck):
                actual_value = expression_type(expr.value, visible)
                if actual_value is not None and actual_value not in {
                    expr.result_type.base, expr.result_type
                }:
                    report_type_error(
                        "V3162", expr.result_type.base, actual_value, expr.value.span
                    )
                if expr.value_symbol in function_defined_symbols:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3163", "refinement value symbol identity is reused", expr.span
                    ))
                else:
                    function_defined_symbols.add(expr.value_symbol)
                    body_symbol_types[expr.value_symbol] = expr.result_type.base
                    body_symbol_mutability[expr.value_symbol] = False
                predicate_scope = set(visible)
                predicate_scope.add(expr.value_symbol)
                predicate_type = expression_type(expr.predicate, predicate_scope)
                if predicate_type is not None:
                    report_type_error(
                        "V3164", PrimitiveType("Bool"), predicate_type,
                        expr.predicate.span,
                    )
                if expression_has_effects(expr.predicate):
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3165", "refinement predicates must be pure", expr.predicate.span
                    ))
                return expr.result_type

            if isinstance(expr, IRV03Move):
                if expr.source_symbol not in visible:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3178", "move source is outside lexical scope", expr.span
                    ))
                    return None
                if expr.source_symbol in moved_state:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3170", "cannot move an already moved value", expr.span
                    ))
                if expr.source_symbol in borrow_owner_state:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3179", "borrow handles cannot be moved", expr.span
                    ))
                if active_borrow_state.get(expr.source_symbol):
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3180", "cannot move a value while it is borrowed", expr.span
                    ))
                actual = body_symbol_types.get(expr.source_symbol)
                if actual is not None:
                    report_type_error("V3181", actual, expr.result_type, expr.span)
                    moved_state.add(expr.source_symbol)
                return actual
            if isinstance(expr, IRV03Borrow):
                if expr.owner_symbol not in visible:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3182", "borrow owner is outside lexical scope", expr.span
                    ))
                    return None
                if expr.owner_symbol in moved_state:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3170", "cannot borrow a moved value", expr.span
                    ))
                existing = active_borrow_state.get(expr.owner_symbol, {})
                if expr.mutable and existing:
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3183", "mutable borrow requires exclusive access", expr.span
                    ))
                if not expr.mutable and any(existing.values()):
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3184", "shared borrow conflicts with mutable borrow", expr.span
                    ))
                owner_type = body_symbol_types.get(expr.owner_symbol)
                expected_borrow = AppliedType("Borrow", (owner_type,)) if owner_type is not None else None
                if expected_borrow is not None:
                    report_type_error("V3185", expected_borrow, expr.result_type, expr.span)
                return expr.result_type
            if isinstance(expr, IRV03ObjectMethodCall):
                expression_type(expr.receiver, visible)
                for argument in expr.arguments:
                    expression_type(argument, visible)
                return expr.result_type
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

        def contains_borrow_expression(expression: IRV03Expression) -> bool:
            if isinstance(expression, IRV03Borrow):
                return True
            if isinstance(expression, IRV03ObjectMethodCall):
                return contains_borrow_expression(expression.receiver) or any(
                    contains_borrow_expression(item) for item in expression.arguments
                )
            if isinstance(expression, (IRV03Call, IRV03Constructor)):
                return any(contains_borrow_expression(item) for item in expression.arguments)
            if isinstance(expression, IRV03Unary):
                return contains_borrow_expression(expression.operand)
            if isinstance(expression, IRV03Binary):
                return contains_borrow_expression(expression.left) or contains_borrow_expression(expression.right)
            if isinstance(expression, IRV03Compare):
                return contains_borrow_expression(expression.left) or contains_borrow_expression(expression.right)
            if isinstance(expression, IRV03RefinementCheck):
                return contains_borrow_expression(expression.value) or contains_borrow_expression(expression.predicate)
            return False

        def contains_effectful_call(expression: IRV03Expression) -> bool:
            # Contracts are independently validated at the IR boundary;
            # source-level purity checks are not a substitute for this guard.
            if isinstance(expression, (IRV03Move, IRV03Borrow)):
                return True
            if isinstance(expression, IRV03Call):
                return bool(expression.effects) or any(
                    contains_effectful_call(item) for item in expression.arguments
                )
            if isinstance(expression, IRV03ObjectMethodCall):
                return bool(expression.effects) or contains_effectful_call(expression.receiver) or any(
                    contains_effectful_call(item) for item in expression.arguments
                )
            if isinstance(expression, IRV03Constructor):
                return any(contains_effectful_call(item) for item in expression.arguments)
            if isinstance(expression, IRV03Unary):
                return contains_effectful_call(expression.operand)
            if isinstance(expression, IRV03Binary):
                return contains_effectful_call(expression.left) or contains_effectful_call(expression.right)
            if isinstance(expression, IRV03Compare):
                return contains_effectful_call(expression.left) or contains_effectful_call(expression.right)
            return False

        contract_visible = set(body.parameter_symbols)
        for clause in body.requires:
            actual = expression_type(clause, contract_visible)
            if actual is not None:
                report_type_error("V3158", PrimitiveType("Bool"), actual, clause.span)
            if contains_effectful_call(clause):
                diagnostics.append(IRV03BodyDiagnostic(
                    "V3159", "preconditions must be pure", clause.span
                ))
        postcondition_visible = set(contract_visible)
        if body.result_symbol is not None:
            postcondition_visible.add(body.result_symbol)
        for clause in body.ensures:
            actual = expression_type(clause, postcondition_visible)
            if actual is not None:
                report_type_error("V3160", PrimitiveType("Bool"), actual, clause.span)
            if contains_effectful_call(clause):
                diagnostics.append(IRV03BodyDiagnostic(
                    "V3161", "postconditions must be pure", clause.span
                ))

        def check_statements(
            statements: tuple[IRV03Statement, ...],
            inherited: set[SymbolId],
            body_symbol_types: dict[SymbolId, TypeExpr] = symbol_types,
            body_symbol_mutability: dict[SymbolId, bool] = symbol_mutability,
            body_type_variables: frozenset[str] = quantified,
            current_function: object = function,
            function_span: SourceSpan = function.span,
            body_defined_symbols: set[SymbolId] = defined_symbols,
            moved_state: set[SymbolId] = moved_symbols,
            active_borrow_state: dict[SymbolId, dict[SymbolId, bool]] = active_borrows,
            borrow_owner_state: dict[SymbolId, tuple[SymbolId, bool]] = borrow_owners,
            released_borrow_state: set[SymbolId] = released_borrows,
        ) -> bool:
            visible = set(inherited)
            terminated = False
            pending_ownership_phi = None
            for statement in statements:
                if pending_ownership_phi is not None:
                    if isinstance(statement, IRV03OwnershipPhi):
                        expected_condition, expected_then, expected_else, expected_merged = pending_ownership_phi
                        actual_merged = tuple(sorted(
                            set(statement.then_moved) | set(statement.else_moved),
                            key=lambda item: item.value,
                        ))
                        if (
                            statement.condition != expected_condition
                            or statement.then_moved != expected_then
                            or statement.else_moved != expected_else
                            or statement.merged_moved != expected_merged
                            or statement.merged_moved != actual_merged
                        ):
                            diagnostics.append(IRV03BodyDiagnostic(
                                "V3197", "ownership phi does not match branch move states",
                                statement.span,
                            ))
                        pending_ownership_phi = None
                        continue
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3198", "branch-dependent moves require an ownership phi",
                        statement.span,
                    ))
                    pending_ownership_phi = None
                elif isinstance(statement, IRV03OwnershipPhi):
                    diagnostics.append(IRV03BodyDiagnostic(
                        "V3199", "ownership phi has no preceding branch move join",
                        statement.span,
                    ))
                    continue
                if terminated:
                    diagnostics.append(
                        IRV03BodyDiagnostic(
                            "V3138", "unreachable statement after a guaranteed return",
                            statement.span,
                        )
                    )
                if isinstance(statement, IRV03Binding):
                    validate_structural_type(statement.type, body_type_variables, statement.span)
                    actual = expression_type(statement.value, visible)
                    if actual is not None:
                        report_type_error("V3132", statement.type, actual, statement.span)
                    if contains_borrow_expression(statement.value) and not isinstance(statement.value, IRV03Borrow):
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3186", "borrow must directly initialize an immutable binding",
                            statement.span,
                        ))
                    if isinstance(statement.value, IRV03Borrow) and statement.mutable:
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3187", "borrow handles must be immutable bindings", statement.span
                        ))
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
                        body_symbol_mutability[statement.symbol_id] = statement.mutable
                        if isinstance(statement.value, IRV03Borrow):
                            owner = statement.value.owner_symbol
                            active_borrow_state.setdefault(owner, {})[statement.symbol_id] = statement.value.mutable
                            borrow_owner_state[statement.symbol_id] = (
                                owner, statement.value.mutable
                            )
                elif isinstance(statement, IRV03Assign):
                    if statement.symbol_id not in visible:
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3150", "assignment targets an identity outside its lexical scope",
                            statement.span,
                        ))
                    elif not body_symbol_mutability.get(statement.symbol_id, False):
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3151", "assignment targets an immutable binding", statement.span,
                        ))
                    if active_borrow_state.get(statement.symbol_id):
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3192", "cannot assign to an owner while it is borrowed", statement.span
                        ))
                    actual = expression_type(statement.value, visible)
                    expected = body_symbol_types.get(statement.symbol_id)
                    if actual is not None and expected is not None:
                        report_type_error("V3152", expected, actual, statement.span)
                    if statement.symbol_id in moved_state and actual is not None:
                        moved_state.discard(statement.symbol_id)
                elif isinstance(statement, IRV03Assert):
                    condition_type = expression_type(statement.condition, visible)
                    if condition_type is not None:
                        report_type_error("V3155", PrimitiveType("Bool"), condition_type, statement.condition.span)
                elif isinstance(statement, IRV03Release):
                    if statement.borrow_symbol not in visible:
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3188", "release target is outside lexical scope", statement.span
                        ))
                    record = borrow_owner_state.get(statement.borrow_symbol)
                    if record is None or statement.borrow_symbol in released_borrow_state:
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3189", "release target is not a live borrow", statement.span
                        ))
                    else:
                        owner, _mutable = record
                        owner_active = active_borrow_state.get(owner, {})
                        owner_active.pop(statement.borrow_symbol, None)
                        if not owner_active:
                            active_borrow_state.pop(owner, None)
                        released_borrow_state.add(statement.borrow_symbol)
                elif isinstance(statement, IRV03Return):
                    if isinstance(statement.value, IRV03Variable) and statement.value.symbol_id in borrow_owner_state:
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3190", "borrow handles cannot escape through returns", statement.span
                        ))
                    if active_borrow_state:
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3191", "function returns with live borrows", statement.span
                        ))
                    actual = expression_type(statement.value, visible)
                    if actual is not None:
                        report_type_error("V3133", current_function.result_type, actual, statement.span)
                    terminated = True
                elif isinstance(statement, IRV03If):
                    condition_type = expression_type(statement.condition, visible)
                    if condition_type is not None:
                        report_type_error(
                            "V3134", PrimitiveType("Bool"), condition_type,
                            statement.condition.span,
                        )
                    # Branches fork ownership state and must join exactly for borrows.
                    moved_before = set(moved_state)
                    borrows_before = {owner: dict(items) for owner, items in active_borrow_state.items()}
                    owners_before = dict(borrow_owner_state)
                    released_before = set(released_borrow_state)
                    then_returns = check_statements(statement.then_body, set(visible))
                    then_moved = set(moved_state)
                    then_borrows = {owner: dict(items) for owner, items in active_borrow_state.items()}
                    then_released = set(released_borrow_state)
                    moved_state.clear()
                    moved_state.update(moved_before)
                    active_borrow_state.clear()
                    active_borrow_state.update({owner: dict(items) for owner, items in borrows_before.items()})
                    borrow_owner_state.clear()
                    borrow_owner_state.update(owners_before)
                    released_borrow_state.clear()
                    released_borrow_state.update(released_before)
                    else_returns = check_statements(statement.else_body, set(visible))
                    else_moved = set(moved_state)
                    else_borrows = {owner: dict(items) for owner, items in active_borrow_state.items()}
                    else_released = set(released_borrow_state)
                    if then_borrows != else_borrows:
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3193", "ownership borrow state differs across conditional branches",
                            statement.span,
                        ))
                        active_borrow_state.clear()
                        active_borrow_state.update(borrows_before)
                    else:
                        active_borrow_state.clear()
                        active_borrow_state.update(then_borrows)
                    moved_state.clear()
                    moved_state.update(then_moved | else_moved)
                    if then_moved != else_moved:
                        pending_ownership_phi = (
                            statement.condition,
                            tuple(sorted(then_moved, key=lambda item: item.value)),
                            tuple(sorted(else_moved, key=lambda item: item.value)),
                            tuple(sorted(then_moved | else_moved, key=lambda item: item.value)),
                        )
                    borrow_owner_state.clear()
                    borrow_owner_state.update(owners_before)
                    released_borrow_state.clear()
                    released_borrow_state.update(
                        released_before | (then_released & else_released)
                    )
                    if then_returns and else_returns:
                        terminated = True
                elif isinstance(statement, IRV03While):
                    condition_type = expression_type(statement.condition, visible)
                    if condition_type is not None:
                        report_type_error("V3153", PrimitiveType("Bool"), condition_type, statement.condition.span)
                    for invariant in statement.invariants:
                        invariant_type = expression_type(invariant, visible)
                        if invariant_type is not None:
                            report_type_error("V3154", PrimitiveType("Bool"), invariant_type, invariant.span)
                    # A loop may execute zero times; borrows must be restored on
                    # every back-edge, while moves are conservatively joined.
                    moved_before = set(moved_state)
                    borrows_before = {owner: dict(items) for owner, items in active_borrow_state.items()}
                    owners_before = dict(borrow_owner_state)
                    released_before = set(released_borrow_state)
                    check_statements(statement.body, set(visible))
                    moved_after = set(moved_state)
                    borrows_after = {owner: dict(items) for owner, items in active_borrow_state.items()}
                    if borrows_after != borrows_before:
                        diagnostics.append(IRV03BodyDiagnostic(
                            "V3194", "borrow state is not restored on the loop back-edge",
                            statement.span,
                        ))
                    moved_state.clear()
                    moved_state.update(moved_before | moved_after)
                    active_borrow_state.clear()
                    active_borrow_state.update(borrows_before)
                    borrow_owner_state.clear()
                    borrow_owner_state.update(owners_before)
                    released_borrow_state.clear()
                    released_borrow_state.update(released_before)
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
                            for item in constructors.values()
                            if item.parent_type == subject_type.constructor
                        }
                        if parent_info is not None and len(subject_type.arguments) == parent_info.arity:
                            substitutions = dict(
                                zip(parent_info.type_parameters, subject_type.arguments)
                            )
                    case_returns: list[bool] = []
                    moved_before_match = set(moved_state)
                    borrows_before_match = {
                        owner: dict(items) for owner, items in active_borrow_state.items()
                    }
                    owners_before_match = dict(borrow_owner_state)
                    released_before_match = set(released_borrow_state)
                    case_ownership_states = []
                    for case in statement.cases:
                        moved_state.clear()
                        moved_state.update(moved_before_match)
                        active_borrow_state.clear()
                        active_borrow_state.update({
                            owner: dict(items) for owner, items in borrows_before_match.items()
                        })
                        borrow_owner_state.clear()
                        borrow_owner_state.update(owners_before_match)
                        released_borrow_state.clear()
                        released_borrow_state.update(released_before_match)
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
                                    body_symbol_mutability[symbol_id] = False
                        case_returns.append(check_statements(case.body, local_scope))
                        case_ownership_states.append((
                            set(moved_state),
                            {owner: dict(items) for owner, items in active_borrow_state.items()},
                            set(released_borrow_state),
                        ))
                    if case_ownership_states:
                        active_states = [item[1] for item in case_ownership_states]
                        if any(item != active_states[0] for item in active_states[1:]):
                            diagnostics.append(IRV03BodyDiagnostic(
                                "V3195", "ownership borrow state differs across match cases",
                                statement.span,
                            ))
                            active_borrow_state.clear()
                            active_borrow_state.update(borrows_before_match)
                        else:
                            active_borrow_state.clear()
                            active_borrow_state.update(active_states[0])
                        moved_state.clear()
                        for state in case_ownership_states:
                            moved_state.update(state[0])
                        borrow_owner_state.clear()
                        borrow_owner_state.update(owners_before_match)
                        released_borrow_state.clear()
                        released_intersection = set.intersection(
                            *(item[2] for item in case_ownership_states)
                        )
                        released_borrow_state.update(released_intersection)
                    match_exhaustive = wildcard_seen or (
                        bool(expected_tags) and seen == expected_tags
                    )
                    if match_exhaustive and case_returns and all(case_returns):
                        terminated = True
                    if expected_tags and not wildcard_seen and seen != expected_tags:
                        diagnostics.append(
                            IRV03BodyDiagnostic(
                                "V3122", "match is not exhaustive over the declared closed ADT",
                                statement.span,
                            )
                        )
            if pending_ownership_phi is not None:
                diagnostics.append(IRV03BodyDiagnostic(
                    "V3198", "branch-dependent moves require an ownership phi",
                    statements[-1].span if statements else function_span,
                ))
            return terminated

        if not check_statements(body.body, set(body.parameter_symbols)):
            diagnostics.append(
                IRV03BodyDiagnostic(
                    "V3139", "function body does not return on every control-flow path",
                    function.span,
                )
            )
        if active_borrows:
            diagnostics.append(IRV03BodyDiagnostic(
                "V3196", "function body exits with live borrows", function.span
            ))
    return tuple(diagnostics)


def validate_body_module(module: IRV03BodyModule) -> tuple[IRV03BodyDiagnostic, ...]:
    """Validate an in-memory body module without leaking malformed-node exceptions.

    The dataclasses are intentionally lightweight interchange structures, so
    callers can construct malformed instances despite their type hints. Treat
    malformed shapes as invalid IR and fail closed rather than crashing CLI,
    tooling, or serializers.
    """
    try:
        if not isinstance(module, IRV03BodyModule):
            raise TypeError("expected an IRV03BodyModule")
        return _validate_body_module_unchecked(module)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        return (
            IRV03BodyDiagnostic(
                "V3199",
                f"malformed IR v0.3 body structure: {type(exc).__name__}: {exc}",
                SourceSpan(1, 1, 1, 1, 0, 0),
            ),
        )


_BODY_SCHEMA_VERSION = "0.3-body"


def _body_span_to_data(span: SourceSpan) -> dict[str, int]:
    return {
        "start_line": span.start_line,
        "start_column": span.start_column,
        "end_line": span.end_line,
        "end_column": span.end_column,
        "start_offset": span.start_offset,
        "end_offset": span.end_offset,
    }


def _body_span_from_data(value: object) -> SourceSpan:
    keys = {
        "start_line", "start_column", "end_line", "end_column",
        "start_offset", "end_offset",
    }
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError("malformed IR v0.3 body source span")
    if any(type(item) is not int for item in value.values()):
        raise ValueError("IR v0.3 body span coordinates must be integers")
    span = SourceSpan(**value)
    if (
        min(span.start_line, span.start_column, span.end_line, span.end_column) < 1
        or span.start_offset < 0
        or span.end_offset < span.start_offset
    ):
        raise ValueError("invalid IR v0.3 body source span")
    return span


def _body_expression_to_data(expr: IRV03Expression) -> dict[str, object]:
    common = {"span": _body_span_to_data(expr.span)}
    if isinstance(expr, IRV03Literal):
        return {
            "kind": "literal", "value": expr.value,
            "type": type_to_data(expr.type), **common,
        }
    if isinstance(expr, IRV03Variable):
        return {
            "kind": "variable", "symbol_id": expr.symbol_id.value,
            "type": type_to_data(expr.type), **common,
        }
    if isinstance(expr, IRV03Unary):
        return {
            "kind": "unary", "operator": expr.operator,
            "operand": _body_expression_to_data(expr.operand),
            "result_type": type_to_data(expr.result_type), **common,
        }
    if isinstance(expr, IRV03Binary):
        return {
            "kind": "binary", "operator": expr.operator,
            "left": _body_expression_to_data(expr.left),
            "right": _body_expression_to_data(expr.right),
            "result_type": type_to_data(expr.result_type), **common,
        }
    if isinstance(expr, IRV03Compare):
        return {
            "kind": "compare", "operator": expr.operator,
            "left": _body_expression_to_data(expr.left),
            "right": _body_expression_to_data(expr.right), **common,
        }
    if isinstance(expr, IRV03Call):
        return {
            "kind": "call", "function_id": expr.function_id.value,
            "type_arguments": [type_to_data(item) for item in expr.type_arguments],
            "arguments": [_body_expression_to_data(item) for item in expr.arguments],
            "result_type": type_to_data(expr.result_type),
            "effects": sorted(expr.effects), **common,
        }
    if isinstance(expr, IRV03ObjectMethodCall):
        return {
            "kind": "object_method_call",
            "receiver": _body_expression_to_data(expr.receiver),
            "method_name": expr.method_name,
            "arguments": [_body_expression_to_data(item) for item in expr.arguments],
            "result_type": type_to_data(expr.result_type),
            "effects": sorted(expr.effects),
            "object_type": expr.object_type,
            **common,
        }
    if isinstance(expr, IRV03Constructor):
        return {
            "kind": "constructor", "constructor_id": expr.constructor_id.value,
            "arguments": [_body_expression_to_data(item) for item in expr.arguments],
            "result_type": type_to_data(expr.result_type), **common,
        }
    if isinstance(expr, IRV03RefinementCheck):
        return {
            "kind": "refinement_check",
            "value": _body_expression_to_data(expr.value),
            "predicate": _body_expression_to_data(expr.predicate),
            "value_symbol": expr.value_symbol.value,
            "result_type": type_to_data(expr.result_type),
            **common,
        }
    if isinstance(expr, IRV03Move):
        return {
            "kind": "move",
            "source_symbol": expr.source_symbol.value,
            "result_type": type_to_data(expr.result_type),
            **common,
        }
    if isinstance(expr, IRV03Borrow):
        return {
            "kind": "borrow",
            "owner_symbol": expr.owner_symbol.value,
            "mutable": expr.mutable,
            "result_type": type_to_data(expr.result_type),
            **common,
        }
    raise TypeError(f"unsupported IR v0.3 expression: {type(expr).__name__}")


def _body_pattern_to_data(pattern: IRV03Pattern) -> dict[str, object]:
    if isinstance(pattern, IRV03WildcardPattern):
        return {"kind": "wildcard", "span": _body_span_to_data(pattern.span)}
    return {
        "kind": "constructor",
        "constructor_id": pattern.constructor_id.value,
        "binders": [
            {"symbol_id": symbol.value, "type": type_to_data(value_type)}
            for symbol, value_type in pattern.binders
        ],
        "span": _body_span_to_data(pattern.span),
    }


def _body_statement_to_data(statement: IRV03Statement) -> dict[str, object]:
    span = _body_span_to_data(statement.span)
    if isinstance(statement, IRV03Binding):
        return {
            "kind": "binding", "symbol_id": statement.symbol_id.value,
            "type": type_to_data(statement.type), "mutable": statement.mutable,
            "value": _body_expression_to_data(statement.value), "span": span,
        }
    if isinstance(statement, IRV03Assign):
        return {
            "kind": "assign", "symbol_id": statement.symbol_id.value,
            "value": _body_expression_to_data(statement.value), "span": span,
        }
    if isinstance(statement, IRV03Assert):
        return {
            "kind": "assert", "condition": _body_expression_to_data(statement.condition),
            "span": span,
        }
    if isinstance(statement, IRV03Release):
        return {
            "kind": "release", "borrow_symbol": statement.borrow_symbol.value,
            "span": span,
        }
    if isinstance(statement, IRV03OwnershipPhi):
        return {
            "kind": "ownership_phi",
            "condition": _body_expression_to_data(statement.condition),
            "then_moved": [item.value for item in statement.then_moved],
            "else_moved": [item.value for item in statement.else_moved],
            "merged_moved": [item.value for item in statement.merged_moved],
            "span": span,
        }
    if isinstance(statement, IRV03Return):
        return {"kind": "return", "value": _body_expression_to_data(statement.value), "span": span}
    if isinstance(statement, IRV03If):
        return {
            "kind": "if", "condition": _body_expression_to_data(statement.condition),
            "then_body": [_body_statement_to_data(item) for item in statement.then_body],
            "else_body": [_body_statement_to_data(item) for item in statement.else_body],
            "span": span,
        }
    if isinstance(statement, IRV03While):
        return {
            "kind": "while", "condition": _body_expression_to_data(statement.condition),
            "invariants": [_body_expression_to_data(item) for item in statement.invariants],
            "body": [_body_statement_to_data(item) for item in statement.body],
            "span": span,
        }
    if isinstance(statement, IRV03Match):
        return {
            "kind": "match", "subject": _body_expression_to_data(statement.subject),
            "cases": [
                {
                    "pattern": _body_pattern_to_data(case.pattern),
                    "body": [_body_statement_to_data(item) for item in case.body],
                    "span": _body_span_to_data(case.span),
                }
                for case in statement.cases
            ],
            "span": span,
        }
    raise TypeError(f"unsupported IR v0.3 statement: {type(statement).__name__}")


def body_module_v03_to_data(module: IRV03BodyModule) -> dict[str, object]:
    diagnostics = validate_body_module(module)
    if diagnostics:
        raise ValueError(
            "cannot serialize invalid IR v0.3 body: " + diagnostics[0].message
        )
    return {
        "schema_version": _BODY_SCHEMA_VERSION,
        "declarations": module_v03_to_data(module.declarations),
        "bodies": [
            {
                "function_id": body.function_id.value,
                "parameter_symbols": [item.value for item in body.parameter_symbols],
                "body": [_body_statement_to_data(item) for item in body.body],
                "requires": [_body_expression_to_data(item) for item in body.requires],
                "ensures": [_body_expression_to_data(item) for item in body.ensures],
                "result_symbol": body.result_symbol.value if body.result_symbol is not None else None,
            }
            for body in module.bodies
        ],
    }


def serialize_body_module_v03(module: IRV03BodyModule) -> str:
    """Serialize validated executable IR v0.3 as canonical compact JSON."""
    return json.dumps(
        body_module_v03_to_data(module),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _body_object(value: object, keys: set[str], label: str) -> dict[str, object]:
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError(f"malformed IR v0.3 {label}")
    return value


def _body_int(value: object, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"IR v0.3 {label} must be a non-negative integer")
    return value


def _body_array(value: object, label: str) -> list[object]:
    if not isinstance(value, list):
        raise TypeError(f"IR v0.3 {label} must be an array")
    return value


def _body_expression_from_data(value: object) -> IRV03Expression:
    if not isinstance(value, dict) or not isinstance(value.get("kind"), str):
        raise TypeError("malformed IR v0.3 expression")
    kind = value["kind"]
    span = _body_span_from_data(value.get("span"))
    if kind == "literal":
        item = _body_object(value, {"kind", "value", "type", "span"}, "literal")
        literal = item["value"]
        if type(literal) not in {int, bool, str}:
            raise ValueError("unsupported IR v0.3 literal value")
        return IRV03Literal(literal, type_from_data(item["type"]), span)
    if kind == "variable":
        item = _body_object(value, {"kind", "symbol_id", "type", "span"}, "variable")
        return IRV03Variable(
            SymbolId(_body_int(item["symbol_id"], "symbol identity")),
            type_from_data(item["type"]), span,
        )
    if kind == "unary":
        item = _body_object(
            value, {"kind", "operator", "operand", "result_type", "span"},
            "unary expression",
        )
        if not isinstance(item["operator"], str):
            raise ValueError("IR v0.3 unary operator must be a string")
        return IRV03Unary(
            item["operator"], _body_expression_from_data(item["operand"]),
            type_from_data(item["result_type"]), span,
        )
    if kind == "binary":
        item = _body_object(
            value, {"kind", "operator", "left", "right", "result_type", "span"},
            "binary expression",
        )
        if not isinstance(item["operator"], str):
            raise ValueError("IR v0.3 binary operator must be a string")
        return IRV03Binary(
            item["operator"], _body_expression_from_data(item["left"]),
            _body_expression_from_data(item["right"]),
            type_from_data(item["result_type"]), span,
        )
    if kind == "compare":
        item = _body_object(
            value, {"kind", "operator", "left", "right", "span"},
            "comparison expression",
        )
        if not isinstance(item["operator"], str):
            raise ValueError("IR v0.3 comparison operator must be a string")
        return IRV03Compare(
            item["operator"], _body_expression_from_data(item["left"]),
            _body_expression_from_data(item["right"]), span,
        )
    if kind == "call":
        item = _body_object(
            value,
            {"kind", "function_id", "type_arguments", "arguments", "result_type", "effects", "span"},
            "call expression",
        )
        effects = _body_array(item["effects"], "call effects")
        if any(not isinstance(effect, str) for effect in effects) or len(set(effects)) != len(effects):
            raise ValueError("invalid or duplicate IR v0.3 call effects")
        return IRV03Call(
            FunctionId(_body_int(item["function_id"], "function identity")),
            tuple(type_from_data(arg) for arg in _body_array(item["type_arguments"], "type arguments")),
            tuple(_body_expression_from_data(arg) for arg in _body_array(item["arguments"], "call arguments")),
            type_from_data(item["result_type"]), frozenset(effects), span,
        )
    if kind == "object_method_call":
        item = _body_object(
            value,
            {
                "kind", "receiver", "method_name", "arguments", "result_type",
                "effects", "object_type", "span",
            },
            "object method call",
        )
        effects = _body_array(item["effects"], "object method effects")
        if any(not isinstance(effect, str) for effect in effects) or len(set(effects)) != len(effects):
            raise ValueError("invalid or duplicate IR v0.3 object method effects")
        if not isinstance(item["method_name"], str) or not item["method_name"]:
            raise ValueError("object method name must be a non-empty string")
        if not isinstance(item["object_type"], str) or not item["object_type"]:
            raise ValueError("object type must be a non-empty string")
        return IRV03ObjectMethodCall(
            _body_expression_from_data(item["receiver"]),
            item["method_name"],
            tuple(_body_expression_from_data(arg) for arg in _body_array(item["arguments"], "method arguments")),
            type_from_data(item["result_type"]),
            frozenset(effects),
            item["object_type"],
            span,
        )
    if kind == "constructor":
        item = _body_object(
            value, {"kind", "constructor_id", "arguments", "result_type", "span"},
            "constructor expression",
        )
        return IRV03Constructor(
            ConstructorId(_body_int(item["constructor_id"], "constructor identity")),
            tuple(_body_expression_from_data(arg) for arg in _body_array(item["arguments"], "constructor arguments")),
            type_from_data(item["result_type"]), span,
        )
    if kind == "refinement_check":
        item = _body_object(
            value,
            {"kind", "value", "predicate", "value_symbol", "result_type", "span"},
            "refinement check",
        )
        result_type = type_from_data(item["result_type"])
        if not isinstance(result_type, RefinementType):
            raise ValueError("refinement check result type must be a refinement")
        return IRV03RefinementCheck(
            _body_expression_from_data(item["value"]),
            _body_expression_from_data(item["predicate"]),
            SymbolId(_body_int(item["value_symbol"], "refinement value symbol")),
            result_type,
            span,
        )
    if kind == "move":
        item = _body_object(
            value, {"kind", "source_symbol", "result_type", "span"}, "move expression"
        )
        return IRV03Move(
            SymbolId(_body_int(item["source_symbol"], "move source symbol")),
            type_from_data(item["result_type"]),
            span,
        )
    if kind == "borrow":
        item = _body_object(
            value,
            {"kind", "owner_symbol", "mutable", "result_type", "span"},
            "borrow expression",
        )
        if type(item["mutable"]) is not bool:
            raise ValueError("IR v0.3 borrow mutability must be Boolean")
        return IRV03Borrow(
            SymbolId(_body_int(item["owner_symbol"], "borrow owner symbol")),
            item["mutable"],
            type_from_data(item["result_type"]),
            span,
        )
    raise ValueError(f"unknown IR v0.3 expression kind '{kind}'")


def _body_pattern_from_data(value: object) -> IRV03Pattern:
    if not isinstance(value, dict) or not isinstance(value.get("kind"), str):
        raise TypeError("malformed IR v0.3 pattern")
    kind = value["kind"]
    span = _body_span_from_data(value.get("span"))
    if kind == "wildcard":
        _body_object(value, {"kind", "span"}, "wildcard pattern")
        return IRV03WildcardPattern(span)
    if kind == "constructor":
        item = _body_object(value, {"kind", "constructor_id", "binders", "span"}, "constructor pattern")
        binders = []
        for binder in _body_array(item["binders"], "pattern binders"):
            binder_item = _body_object(binder, {"symbol_id", "type"}, "pattern binder")
            binders.append((
                SymbolId(_body_int(binder_item["symbol_id"], "pattern binder identity")),
                type_from_data(binder_item["type"]),
            ))
        return IRV03ConstructorPattern(
            ConstructorId(_body_int(item["constructor_id"], "constructor identity")),
            tuple(binders), span,
        )
    raise ValueError(f"unknown IR v0.3 pattern kind '{kind}'")


def _body_statement_from_data(value: object) -> IRV03Statement:
    if not isinstance(value, dict) or not isinstance(value.get("kind"), str):
        raise TypeError("malformed IR v0.3 statement")
    kind = value["kind"]
    span = _body_span_from_data(value.get("span"))
    if kind == "binding":
        item = _body_object(value, {"kind", "symbol_id", "type", "mutable", "value", "span"}, "binding")
        if type(item["mutable"]) is not bool:
            raise ValueError("IR v0.3 binding mutability must be Boolean")
        return IRV03Binding(
            SymbolId(_body_int(item["symbol_id"], "binding identity")),
            type_from_data(item["type"]), item["mutable"],
            _body_expression_from_data(item["value"]), span,
        )
    if kind == "assign":
        item = _body_object(value, {"kind", "symbol_id", "value", "span"}, "assignment")
        return IRV03Assign(
            SymbolId(_body_int(item["symbol_id"], "assignment target identity")),
            _body_expression_from_data(item["value"]), span,
        )
    if kind == "assert":
        item = _body_object(value, {"kind", "condition", "span"}, "assert statement")
        return IRV03Assert(_body_expression_from_data(item["condition"]), span)
    if kind == "release":
        item = _body_object(
            value, {"kind", "borrow_symbol", "span"}, "release statement"
        )
        return IRV03Release(
            SymbolId(_body_int(item["borrow_symbol"], "released borrow symbol")),
            span,
        )
    if kind == "ownership_phi":
        item = _body_object(
            value,
            {"kind", "condition", "then_moved", "else_moved", "merged_moved", "span"},
            "ownership phi",
        )
        def symbol_tuple(key: str) -> tuple[SymbolId, ...]:
            return tuple(
                SymbolId(_body_int(child, f"{key} symbol"))
                for child in _body_array(item[key], key)
            )
        return IRV03OwnershipPhi(
            _body_expression_from_data(item["condition"]),
            symbol_tuple("then_moved"),
            symbol_tuple("else_moved"),
            symbol_tuple("merged_moved"),
            span,
        )
    if kind == "return":
        item = _body_object(value, {"kind", "value", "span"}, "return")
        return IRV03Return(_body_expression_from_data(item["value"]), span)
    if kind == "if":
        item = _body_object(value, {"kind", "condition", "then_body", "else_body", "span"}, "if statement")
        return IRV03If(
            _body_expression_from_data(item["condition"]),
            tuple(_body_statement_from_data(child) for child in _body_array(item["then_body"], "then body")),
            tuple(_body_statement_from_data(child) for child in _body_array(item["else_body"], "else body")),
            span,
        )
    if kind == "while":
        item = _body_object(value, {"kind", "condition", "invariants", "body", "span"}, "while statement")
        return IRV03While(
            _body_expression_from_data(item["condition"]),
            tuple(_body_expression_from_data(child) for child in _body_array(item["invariants"], "loop invariants")),
            tuple(_body_statement_from_data(child) for child in _body_array(item["body"], "loop body")),
            span,
        )
    if kind == "match":
        item = _body_object(value, {"kind", "subject", "cases", "span"}, "match statement")
        cases = []
        for case in _body_array(item["cases"], "match cases"):
            case_item = _body_object(case, {"pattern", "body", "span"}, "match case")
            cases.append(IRV03MatchCase(
                _body_pattern_from_data(case_item["pattern"]),
                tuple(_body_statement_from_data(child) for child in _body_array(case_item["body"], "match case body")),
                _body_span_from_data(case_item["span"]),
            ))
        return IRV03Match(
            _body_expression_from_data(item["subject"]), tuple(cases), span
        )
    raise ValueError(f"unknown IR v0.3 statement kind '{kind}'")


def _reject_duplicate_json_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key '{key}' in IR v0.3 body")
        result[key] = value
    return result


def deserialize_body_module_v03(payload: str) -> IRV03BodyModule:
    """Decode strict executable IR v0.3 JSON and revalidate all invariants."""
    try:
        value = json.loads(payload, object_pairs_hook=_reject_duplicate_json_keys)
    except json.JSONDecodeError as exc:
        raise ValueError("invalid IR v0.3 body JSON") from exc
    root = _body_object(value, {"schema_version", "declarations", "bodies"}, "body module")
    if root["schema_version"] != _BODY_SCHEMA_VERSION:
        raise ValueError("unsupported IR v0.3 body schema version")
    declarations = module_v03_from_data(root["declarations"])
    bodies = []
    for body in _body_array(root["bodies"], "function bodies"):
        if not isinstance(body, dict):
            raise TypeError("malformed IR v0.3 function body")
        legacy_keys = {"function_id", "parameter_symbols", "body"}
        contract_keys = legacy_keys | {"requires", "ensures", "result_symbol"}
        if set(body) == legacy_keys:
            item = body
            requires = ()
            ensures = ()
            result_symbol = None
        elif set(body) == contract_keys:
            item = body
            requires = tuple(
                _body_expression_from_data(expression)
                for expression in _body_array(item["requires"], "preconditions")
            )
            ensures = tuple(
                _body_expression_from_data(expression)
                for expression in _body_array(item["ensures"], "postconditions")
            )
            result_symbol = (
                None if item["result_symbol"] is None
                else SymbolId(_body_int(item["result_symbol"], "contract result symbol"))
            )
        else:
            raise ValueError("malformed IR v0.3 function body")
        bodies.append(IRV03FunctionBody(
            FunctionId(_body_int(item["function_id"], "function identity")),
            tuple(
                SymbolId(_body_int(symbol, "parameter symbol identity"))
                for symbol in _body_array(item["parameter_symbols"], "parameter symbols")
            ),
            tuple(
                _body_statement_from_data(statement)
                for statement in _body_array(item["body"], "function body statements")
            ),
            requires,
            ensures,
            result_symbol,
        ))
    module = IRV03BodyModule(declarations, tuple(bodies))
    diagnostics = validate_body_module(module)
    if diagnostics:
        raise ValueError("invalid IR v0.3 body: " + diagnostics[0].message)
    return module
