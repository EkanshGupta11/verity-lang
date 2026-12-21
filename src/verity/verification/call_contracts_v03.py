"""Instantiation of v0.3 function contracts at call sites.

This module performs only identity-safe contract substitution. It does not
claim that a callee is verified: callers must discharge the callee's own
verification conditions before treating its postconditions as assumptions.
"""

from __future__ import annotations

from dataclasses import dataclass

from verity.ir import SymbolId
from verity.ir_v03 import FunctionId
from verity.ir_v03_body import (
    IRV03Binary,
    IRV03BodyModule,
    IRV03Call,
    IRV03Compare,
    IRV03Constructor,
    IRV03Expression,
    IRV03Literal,
    IRV03RefinementCheck,
    IRV03Unary,
    IRV03Variable,
)
from verity.types import AppliedType, PrimitiveType, TypeExpr, substitute_type


@dataclass(frozen=True, slots=True)
class InstantiatedCallContractV03:
    """A callee contract with formal identities replaced by call arguments."""

    function_id: FunctionId
    requires: tuple[IRV03Expression, ...]
    ensures: tuple[IRV03Expression, ...]
    result_type: TypeExpr


def _substitute_contract_expression(
    expression: IRV03Expression,
    replacements: dict[SymbolId, IRV03Expression],
) -> IRV03Expression:
    if isinstance(expression, IRV03Variable):
        return replacements.get(expression.symbol_id, expression)
    if isinstance(expression, IRV03Literal):
        return expression
    if isinstance(expression, IRV03Unary):
        return IRV03Unary(
            expression.operator,
            _substitute_contract_expression(expression.operand, replacements),
            expression.result_type,
            expression.span,
        )
    if isinstance(expression, IRV03Binary):
        return IRV03Binary(
            expression.operator,
            _substitute_contract_expression(expression.left, replacements),
            _substitute_contract_expression(expression.right, replacements),
            expression.result_type,
            expression.span,
        )
    if isinstance(expression, IRV03Compare):
        return IRV03Compare(
            expression.operator,
            _substitute_contract_expression(expression.left, replacements),
            _substitute_contract_expression(expression.right, replacements),
            expression.span,
        )
    if isinstance(expression, IRV03Constructor):
        return IRV03Constructor(
            expression.constructor_id,
            tuple(
                _substitute_contract_expression(item, replacements)
                for item in expression.arguments
            ),
            expression.result_type,
            expression.span,
        )
    if isinstance(expression, IRV03Call):
        return IRV03Call(
            expression.function_id,
            expression.type_arguments,
            tuple(
                _substitute_contract_expression(item, replacements)
                for item in expression.arguments
            ),
            expression.result_type,
            expression.effects,
            expression.span,
        )
    if isinstance(expression, IRV03RefinementCheck):
        value = _substitute_contract_expression(expression.value, replacements)
        predicate_replacements = {
            symbol: replacement
            for symbol, replacement in replacements.items()
            if symbol != expression.value_symbol
        }
        predicate = _substitute_contract_expression(
            expression.predicate, predicate_replacements
        )
        return IRV03RefinementCheck(
            value,
            predicate,
            expression.value_symbol,
            expression.result_type,
            expression.span,
        )
    raise ValueError(
        "call contract contains an unsupported expression: "
        + type(expression).__name__
    )


def _argument_type(expression: IRV03Expression) -> TypeExpr:
    # V03ADTField is a WP-level symbolic selector, not an IR node. Avoid a
    # reverse import from wp_v03 (which imports this module) and use its
    # stable structural type field.
    if type(expression).__name__ == "V03ADTField":
        field_type = getattr(expression, "type", None)
        if isinstance(field_type, AppliedType):
            return field_type
    if isinstance(expression, (IRV03Literal, IRV03Variable)):
        return expression.type
    if isinstance(
        expression,
        (IRV03Unary, IRV03Binary, IRV03Call, IRV03Constructor, IRV03RefinementCheck),
    ):
        return expression.result_type
    if isinstance(expression, IRV03Compare):
        return PrimitiveType("Bool")
    raise ValueError(
        "call argument has an unsupported expression type: "
        + type(expression).__name__
    )


def instantiate_call_contract_v03(
    module: IRV03BodyModule,
    call: IRV03Call,
    *,
    result_expression: IRV03Expression | None = None,
) -> InstantiatedCallContractV03:
    """Instantiate a callee contract using SymbolId and generic type substitution.

    Effectful calls are supported only when every parameter and the result are
    by-value Int/Bool scalars. This prevents the initial effect model from
    silently aliasing mutable or borrowed state. The callee body must already
    have been verified by the caller's module-verification order.
    """
    header = next(
        (
            item
            for item in module.declarations.functions
            if item.function_id == call.function_id
        ),
        None,
    )
    if header is None:
        raise ValueError("call references an unknown function identity")
    if call.effects != header.effects:
        raise ValueError("call effect metadata differs from callee declaration")
    if len(call.arguments) != len(header.parameter_types):
        raise ValueError("call argument count does not match callee signature")
    if len(call.type_arguments) != len(header.type_parameters):
        raise ValueError("call type-argument count does not match callee signature")

    substitutions = dict(zip(header.type_parameters, call.type_arguments))
    parameter_types = tuple(
        substitute_type(item, substitutions) for item in header.parameter_types
    )
    result_type = substitute_type(header.result_type, substitutions)
    if call.result_type != result_type:
        raise ValueError("call result type does not match instantiated callee signature")
    for index, (argument, expected_type) in enumerate(
        zip(call.arguments, parameter_types, strict=True)
    ):
        if _argument_type(argument) != expected_type:
            raise ValueError(
                f"call argument {index} does not match instantiated parameter type"
            )
    if call.effects and any(
        not isinstance(item, PrimitiveType) or item.name not in {"Int", "Bool"}
        for item in (*parameter_types, result_type)
    ):
        raise ValueError(
            "effectful calls currently require by-value Int/Bool parameters and result"
        )

    callee_body = next(
        (
            item
            for item in module.bodies
            if item.function_id == call.function_id
        ),
        None,
    )
    if callee_body is None:
        raise ValueError("callee has no executable body")
    if len(callee_body.parameter_symbols) != len(parameter_types):
        raise ValueError("callee parameter identity count does not match signature")

    replacements = dict(zip(callee_body.parameter_symbols, call.arguments))
    if callee_body.result_symbol is not None:
        replacements[callee_body.result_symbol] = result_expression or call

    requires = tuple(
        _substitute_contract_expression(item, replacements)
        for item in callee_body.requires
    )
    ensures = tuple(
        _substitute_contract_expression(item, replacements)
        for item in callee_body.ensures
    )
    return InstantiatedCallContractV03(
        call.function_id, requires, ensures, result_type
    )



# Compatibility alias for code that used the original pure-only name.
instantiate_pure_call_contract_v03 = instantiate_call_contract_v03
