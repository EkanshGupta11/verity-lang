"""Independent reconstruction of a restricted linear VC from typed IR v0.3.

This module intentionally handles only a single-return, monomorphic Int
function with comparison contracts and linear arithmetic. It does not call the
WP generator or consume a solver-produced formula.
"""
from __future__ import annotations

from typing import Any

from verity.frontend.semantic import VerityType
from verity.ir_v03_body import (
    IRV03Binary,
    IRV03BodyModule,
    IRV03Compare,
    IRV03Literal,
    IRV03Return,
    IRV03Unary,
    IRV03Variable,
    validate_body_module,
)
from verity.types import PrimitiveType, TypeExpr
from verity.verification.proof_checker import seal_linear_vc


class UnsupportedIRLinearVC(ValueError):
    """The typed IR function is outside the independently reconstructed profile."""


def _is_int_type(value: TypeExpr) -> bool:
    return value is VerityType.INT or (
        isinstance(value, PrimitiveType) and value.name == "Int"
    )


def _linear_expression(
    expression: Any,
    allowed_symbols: set[int],
    *,
    result_symbol: int,
    result_value: Any,
) -> dict[str, Any]:
    if isinstance(expression, IRV03Literal):
        if type(expression.value) is not int or not _is_int_type(expression.type):
            raise UnsupportedIRLinearVC("only Int literals are supported")
        return {"kind": "int", "value": expression.value}
    if isinstance(expression, IRV03Variable):
        symbol = expression.symbol_id.value
        if symbol == result_symbol:
            return _linear_expression(
                result_value,
                allowed_symbols,
                result_symbol=result_symbol,
                result_value=result_value,
            )
        if symbol not in allowed_symbols or not _is_int_type(expression.type):
            raise UnsupportedIRLinearVC("expression references a non-parameter or non-Int symbol")
        return {"kind": "var", "name": f"s{symbol}"}
    if isinstance(expression, IRV03Unary):
        if expression.operator not in {"-", "+"}:
            raise UnsupportedIRLinearVC("unsupported unary arithmetic operator")
        value = _linear_expression(
            expression.operand, allowed_symbols,
            result_symbol=result_symbol, result_value=result_value,
        )
        return value if expression.operator == "+" else {
            "kind": "scale", "factor": -1, "value": value,
        }
    if isinstance(expression, IRV03Binary):
        left = _linear_expression(
            expression.left, allowed_symbols,
            result_symbol=result_symbol, result_value=result_value,
        )
        right = _linear_expression(
            expression.right, allowed_symbols,
            result_symbol=result_symbol, result_value=result_value,
        )
        if expression.operator in {"+", "-"}:
            return {
                "kind": "add" if expression.operator == "+" else "sub",
                "left": left,
                "right": right,
            }
        if expression.operator == "*":
            if left["kind"] == "int":
                return {"kind": "scale", "factor": left["value"], "value": right}
            if right["kind"] == "int":
                return {"kind": "scale", "factor": right["value"], "value": left}
        raise UnsupportedIRLinearVC("only addition, subtraction, and constant scaling are supported")
    raise UnsupportedIRLinearVC(
        f"unsupported linear expression node {type(expression).__name__}"
    )


def _comparison(
    expression: Any,
    allowed_symbols: set[int],
    *,
    result_symbol: int,
    result_value: Any,
) -> dict[str, Any]:
    if not isinstance(expression, IRV03Compare) or expression.operator not in {
        "<", "<=", ">", ">=", "==",
    }:
        raise UnsupportedIRLinearVC("contracts must be a single supported comparison")
    operators = {"<": "lt", "<=": "le", ">": "gt", ">=": "ge", "==": "eq"}
    return {
        "op": operators[expression.operator],
        "left": _linear_expression(
            expression.left, allowed_symbols,
            result_symbol=result_symbol, result_value=result_value,
        ),
        "right": _linear_expression(
            expression.right, allowed_symbols,
            result_symbol=result_symbol, result_value=result_value,
        ),
    }


def reconstruct_linear_vc_from_ir(
    module: IRV03BodyModule, function_id: int
) -> dict[str, Any]:
    """Reconstruct the function-contract linear VC without using WP output."""
    diagnostics = validate_body_module(module)
    if diagnostics:
        raise UnsupportedIRLinearVC(
            f"invalid typed IR: {diagnostics[0].message}"
        )
    headers = [
        item for item in module.declarations.functions
        if item.function_id.value == function_id
    ]
    bodies = [
        item for item in module.bodies
        if item.function_id.value == function_id
    ]
    if len(headers) != 1 or len(bodies) != 1:
        raise UnsupportedIRLinearVC("function identity must resolve to one header and body")
    header, body = headers[0], bodies[0]
    if header.type_parameters or header.effects:
        raise UnsupportedIRLinearVC("generic or effectful functions are outside the linear VC profile")
    if not all(_is_int_type(item) for item in (*header.parameter_types, header.result_type)):
        raise UnsupportedIRLinearVC("all parameters and the result must have type Int")
    if len(body.body) != 1 or not isinstance(body.body[0], IRV03Return):
        raise UnsupportedIRLinearVC("function body must contain exactly one return")
    if len(body.ensures) != 1:
        raise UnsupportedIRLinearVC("exactly one postcondition comparison is required")
    if body.result_symbol is None:
        raise UnsupportedIRLinearVC("function result symbol is required for postcondition reconstruction")

    result_symbol = body.result_symbol.value
    parameter_symbols = {item.value for item in body.parameter_symbols}
    if result_symbol in parameter_symbols:
        raise UnsupportedIRLinearVC("result symbol must be distinct from parameter symbols")
    return_value = body.body[0].value
    if not _is_int_type(getattr(return_value, "type", None)):
        raise UnsupportedIRLinearVC("return expression must have type Int")
    if result_symbol in _expression_symbols(return_value):
        raise UnsupportedIRLinearVC("return expression may not depend on the result symbol")

    for requirement in body.requires:
        if result_symbol in _expression_symbols(requirement):
            raise UnsupportedIRLinearVC("preconditions may not depend on the result symbol")

    allowed_symbols = parameter_symbols
    assumptions = [
        _comparison(
            item, allowed_symbols,
            result_symbol=result_symbol, result_value=return_value,
        )
        for item in body.requires
    ]
    goal = _comparison(
        body.ensures[0], allowed_symbols,
        result_symbol=result_symbol, result_value=return_value,
    )
    variables = [f"s{item}" for item in sorted((*parameter_symbols, result_symbol))]
    return seal_linear_vc(variables, assumptions, goal)


def _expression_symbols(expression: Any) -> set[int]:
    if isinstance(expression, IRV03Variable):
        return {expression.symbol_id.value}
    if isinstance(expression, IRV03Unary):
        return _expression_symbols(expression.operand)
    if isinstance(expression, IRV03Binary):
        return _expression_symbols(expression.left) | _expression_symbols(expression.right)
    if isinstance(expression, IRV03Compare):
        return _expression_symbols(expression.left) | _expression_symbols(expression.right)
    if isinstance(expression, IRV03Literal):
        return set()
    return set()
