"""Independent reconstruction of restricted linear obligations from typed IR v0.3.

This module handles monomorphic Int functions with straight-line local bindings and assignments,
assertions, and assertion-only inequality branches, plus comparison postconditions. It does not
call the WP generator or consume a solver-produced formula.
"""
from __future__ import annotations

from typing import Any

from verity.frontend.semantic import VerityType
from verity.ir_v03_body import (
    IRV03Assert,
    IRV03Assign,
    IRV03Binary,
    IRV03Binding,
    IRV03BodyModule,
    IRV03Borrow,
    IRV03Call,
    IRV03Compare,
    IRV03If,
    IRV03Literal,
    IRV03OwnershipPhi,
    IRV03Release,
    IRV03Return,
    IRV03Unary,
    IRV03Variable,
    validate_body_module,
)
from verity.types import PrimitiveType, TypeExpr
from verity.verification.proof_checker import seal_linear_vc


class UnsupportedIRLinearVC(ValueError):
    """The typed IR function is outside the independently reconstructed profile."""


_MAX_LINEAR_PATHS = 128
_MAX_LINEAR_OBLIGATIONS = 512
_MAX_LINEAR_STATEMENTS = 1_024
_MAX_LINEAR_BRANCH_DEPTH = 64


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


def _comparison_goal_variants(expression: Any) -> tuple[Any, ...]:
    """Turn equality goals into two conjunctive inequalities for Farkas proofs."""
    if isinstance(expression, IRV03Compare) and expression.operator == "==":
        return (
            IRV03Compare("<=", expression.left, expression.right, expression.span),
            IRV03Compare(">=", expression.left, expression.right, expression.span),
        )
    return (expression,)


def _seal_comparison_goal(
    kind: str,
    variables: list[str],
    assumptions: list[dict[str, Any]],
    expression: Any,
    *,
    allowed_symbols: set[int],
    result_symbol: int,
    result_value: Any,
) -> list[tuple[str, dict[str, Any]]]:
    return [
        (
            kind,
            seal_linear_vc(
                variables,
                list(assumptions),
                _comparison(
                    variant,
                    allowed_symbols,
                    result_symbol=result_symbol,
                    result_value=result_value,
                ),
            ),
        )
        for variant in _comparison_goal_variants(expression)
    ]


def _substitute_expression(
    expression: Any, substitutions: dict[int, Any]
) -> Any:
    if isinstance(expression, IRV03Variable):
        replacement = substitutions.get(expression.symbol_id.value)
        return expression if replacement is None else replacement
    if isinstance(expression, IRV03Unary):
        return IRV03Unary(
            expression.operator,
            _substitute_expression(expression.operand, substitutions),
            expression.result_type,
            expression.span,
        )
    if isinstance(expression, IRV03Binary):
        return IRV03Binary(
            expression.operator,
            _substitute_expression(expression.left, substitutions),
            _substitute_expression(expression.right, substitutions),
            expression.result_type,
            expression.span,
        )
    if isinstance(expression, IRV03Compare):
        return IRV03Compare(
            expression.operator,
            _substitute_expression(expression.left, substitutions),
            _substitute_expression(expression.right, substitutions),
            expression.span,
        )
    if isinstance(expression, IRV03Call):
        return IRV03Call(
            expression.function_id,
            expression.type_arguments,
            tuple(_substitute_expression(item, substitutions) for item in expression.arguments),
            expression.result_type,
            expression.effects,
            expression.span,
        )
    if isinstance(expression, IRV03Literal):
        return expression
    raise UnsupportedIRLinearVC(
        f"unsupported expression in straight-line reconstruction: {type(expression).__name__}"
    )


def _expand_pure_calls(
    expression: Any,
    module: IRV03BodyModule,
    *,
    active: tuple[int, ...] = (),
    call_obligations: list[tuple[str, dict[str, Any]]] | None = None,
    assumption_paths: list[list[dict[str, Any]]] | None = None,
    allowed_symbols: set[int] | None = None,
    result_symbol: int = -1,
) -> Any:
    """Inline acyclic pure calls with one result-determining postcondition.

    The callee body is inlined rather than trusting its contract as an axiom.
    The callee's own contract is independently checked as a separate function
    obligation by the evidence reader.
    """
    if isinstance(expression, IRV03Call):
        function_id = expression.function_id.value
        if function_id in active:
            raise UnsupportedIRLinearVC("recursive calls are outside the linear call-inlining profile")
        headers = [
            item for item in module.declarations.functions
            if item.function_id == expression.function_id
        ]
        bodies = [
            item for item in module.bodies
            if item.function_id == expression.function_id
        ]
        if len(headers) != 1 or len(bodies) != 1:
            raise UnsupportedIRLinearVC("pure call must resolve to one typed-IR function")
        header, body = headers[0], bodies[0]
        expanded_arguments = tuple(
            _expand_pure_calls(
                item, module, active=active,
                call_obligations=call_obligations,
                assumption_paths=assumption_paths,
                allowed_symbols=allowed_symbols, result_symbol=result_symbol,
            )
            for item in expression.arguments
        )
        argument_types = [
            getattr(item, "type", getattr(item, "result_type", None))
            for item in expanded_arguments
        ]
        if (
            header.type_parameters
            or header.effects
            or expression.effects
            or len(expanded_arguments) != len(header.parameter_types)
            or not all(_is_int_type(item) for item in (*header.parameter_types, header.result_type))
            or not all(_is_int_type(item) for item in argument_types)
        ):
            raise UnsupportedIRLinearVC("call is outside the monomorphic pure Int profile")
        if body.result_symbol is None or not body.ensures:
            raise UnsupportedIRLinearVC(
                "pure call requires a result-determining postcondition"
            )
        if body.requires:
            if call_obligations is None or assumption_paths is None or allowed_symbols is None:
                raise UnsupportedIRLinearVC(
                    "callee preconditions require a caller proof context"
                )
            if len(body.parameter_symbols) != len(expression.arguments):
                raise UnsupportedIRLinearVC("callee parameter mapping is incomplete")
            parameter_substitutions = {
                symbol.value: argument
                for symbol, argument in zip(
                    body.parameter_symbols, expanded_arguments, strict=True
                )
            }
            for requirement in body.requires:
                if body.result_symbol.value in _expression_symbols(requirement):
                    raise UnsupportedIRLinearVC(
                        "callee precondition may not depend on its result"
                    )
                for conjunct in _comparison_conjuncts(requirement):
                    instantiated = _substitute_expression(
                        conjunct, parameter_substitutions
                    )
                    instantiated = _expand_pure_calls(
                        instantiated, module, active=(*active, function_id),
                        call_obligations=call_obligations,
                        assumption_paths=assumption_paths,
                        allowed_symbols=allowed_symbols,
                        result_symbol=result_symbol,
                    )
                    for path in assumption_paths:
                        call_obligations.extend(
                            _seal_comparison_goal(
                                "call_precondition",
                                [
                                    f"s{item}" for item in sorted(
                                        (*allowed_symbols, result_symbol)
                                    )
                                ],
                                path,
                                instantiated,
                                allowed_symbols=allowed_symbols,
                                result_symbol=result_symbol,
                                result_value=IRV03Literal(
                                    0, VerityType.INT, conjunct.span
                                ),
                            )
                        )
                        if len(call_obligations) > _MAX_LINEAR_OBLIGATIONS:
                            raise UnsupportedIRLinearVC(
                                "linear call-precondition obligation count exceeds the configured limit"
                            )
        determining_guarantees = [
            guarantee
            for guarantee in body.ensures
            if (
                isinstance(guarantee, IRV03Compare)
                and guarantee.operator == "=="
                and (
                    isinstance(guarantee.left, IRV03Variable)
                    and guarantee.left.symbol_id == body.result_symbol
                    or isinstance(guarantee.right, IRV03Variable)
                    and guarantee.right.symbol_id == body.result_symbol
                )
            )
        ]
        if len(determining_guarantees) != 1:
            raise UnsupportedIRLinearVC(
                "pure call requires exactly one result-determining equality postcondition"
            )
        if len(body.body) != 1 or not isinstance(body.body[0], IRV03Return):
            raise UnsupportedIRLinearVC("pure call callee must have one straight-line return")
        substitutions = {
            symbol.value: argument
            for symbol, argument in zip(body.parameter_symbols, expanded_arguments)
        }
        returned = _substitute_expression(body.body[0].value, substitutions)
        return _expand_pure_calls(
            returned, module, active=(*active, function_id),
            call_obligations=call_obligations,
            assumption_paths=assumption_paths,
            allowed_symbols=allowed_symbols,
            result_symbol=result_symbol,
        )
    if isinstance(expression, IRV03Unary):
        return IRV03Unary(
            expression.operator,
            _expand_pure_calls(
                expression.operand, module, active=active,
                call_obligations=call_obligations,
                assumption_paths=assumption_paths,
                allowed_symbols=allowed_symbols, result_symbol=result_symbol,
            ),
            expression.result_type,
            expression.span,
        )
    if isinstance(expression, IRV03Binary):
        return IRV03Binary(
            expression.operator,
            _expand_pure_calls(
                expression.left, module, active=active,
                call_obligations=call_obligations,
                assumption_paths=assumption_paths,
                allowed_symbols=allowed_symbols, result_symbol=result_symbol,
            ),
            _expand_pure_calls(
                expression.right, module, active=active,
                call_obligations=call_obligations,
                assumption_paths=assumption_paths,
                allowed_symbols=allowed_symbols, result_symbol=result_symbol,
            ),
            expression.result_type,
            expression.span,
        )
    if isinstance(expression, IRV03Compare):
        return IRV03Compare(
            expression.operator,
            _expand_pure_calls(
                expression.left, module, active=active,
                call_obligations=call_obligations,
                assumption_paths=assumption_paths,
                allowed_symbols=allowed_symbols, result_symbol=result_symbol,
            ),
            _expand_pure_calls(
                expression.right, module, active=active,
                call_obligations=call_obligations,
                assumption_paths=assumption_paths,
                allowed_symbols=allowed_symbols, result_symbol=result_symbol,
            ),
            expression.span,
        )
    return expression


def _expand_statement_calls(statement: Any, module: IRV03BodyModule) -> Any:
    if isinstance(statement, IRV03Assert):
        return IRV03Assert(
            _expand_pure_calls(statement.condition, module), statement.span
        )
    if isinstance(statement, IRV03If):
        return IRV03If(
            _expand_pure_calls(statement.condition, module),
            tuple(_expand_statement_calls(item, module) for item in statement.then_body),
            tuple(_expand_statement_calls(item, module) for item in statement.else_body),
            statement.span,
        )
    return statement


def _comparison_conjuncts(expression: Any) -> tuple[Any, ...]:
    pending = [expression]
    conjuncts = []
    while pending:
        current = pending.pop()
        if isinstance(current, IRV03Binary) and current.operator == "and":
            pending.append(current.right)
            pending.append(current.left)
        else:
            conjuncts.append(current)
        if len(pending) + len(conjuncts) > _MAX_LINEAR_OBLIGATIONS:
            raise UnsupportedIRLinearVC(
                "linear VC conjunction count exceeds the configured limit"
            )
    return tuple(conjuncts)


def _branch_assertion_paths(
    statements: tuple[Any, ...],
    paths: list[list[dict[str, Any]]],
    *,
    substitutions: dict[int, Any],
    parameter_symbols: set[int],
    result_symbol: int,
    variables: list[str],
    obligations: list[tuple[str, dict[str, Any]]],
    depth: int = 0,
) -> list[list[dict[str, Any]]]:
    if depth > _MAX_LINEAR_BRANCH_DEPTH:
        raise UnsupportedIRLinearVC(
            "linear VC branch nesting exceeds the configured limit"
        )
    inverse_operators = {
        "<": ">=",
        "<=": ">",
        ">": "<=",
        ">=": "<",
    }
    current_paths = paths
    if len(current_paths) > _MAX_LINEAR_PATHS:
        raise UnsupportedIRLinearVC("linear VC path expansion exceeds the configured limit")
    for statement in statements:
        if isinstance(statement, IRV03Assert):
            condition = _substitute_expression(statement.condition, substitutions)
            if result_symbol in _expression_symbols(condition):
                raise UnsupportedIRLinearVC("assertions may not depend on the result symbol")
            next_paths = []
            for path in current_paths:
                current_path = list(path)
                for conjunct in _comparison_conjuncts(condition):
                    if result_symbol in _expression_symbols(conjunct):
                        raise UnsupportedIRLinearVC(
                            "assertions may not depend on the result symbol"
                        )
                    obligations.extend(
                        _seal_comparison_goal(
                            "assertion",
                            variables,
                            current_path,
                            conjunct,
                            allowed_symbols=parameter_symbols,
                            result_symbol=result_symbol,
                            result_value=IRV03Literal(
                                0, VerityType.INT, conjunct.span
                            ),
                        )
                    )
                    if len(obligations) > _MAX_LINEAR_OBLIGATIONS:
                        raise UnsupportedIRLinearVC(
                            "linear VC obligation count exceeds the configured limit"
                        )
                    current_path.append(
                        _comparison(
                            conjunct,
                            parameter_symbols,
                            result_symbol=result_symbol,
                            result_value=IRV03Literal(
                                0, VerityType.INT, conjunct.span
                            ),
                        )
                    )
                next_paths.append(current_path)
            current_paths = next_paths
        elif isinstance(statement, IRV03If):
            condition = _substitute_expression(statement.condition, substitutions)
            if not isinstance(condition, IRV03Compare) or condition.operator not in inverse_operators:
                raise UnsupportedIRLinearVC(
                    "linear branch conditions must be strict or non-strict inequalities"
                )
            if result_symbol in _expression_symbols(condition):
                raise UnsupportedIRLinearVC("branch conditions may not depend on the result symbol")
            positive = _comparison(
                condition, parameter_symbols,
                result_symbol=result_symbol,
                result_value=IRV03Literal(0, VerityType.INT, condition.span),
            )
            inverse = IRV03Compare(
                inverse_operators[condition.operator],
                condition.left,
                condition.right,
                condition.span,
            )
            negative = _comparison(
                inverse, parameter_symbols,
                result_symbol=result_symbol,
                result_value=IRV03Literal(0, VerityType.INT, condition.span),
            )
            next_paths = []
            for path in current_paths:
                then_paths = _branch_assertion_paths(
                    statement.then_body,
                    [[*path, positive]],
                    substitutions=substitutions,
                    parameter_symbols=parameter_symbols,
                    result_symbol=result_symbol,
                    variables=variables,
                    obligations=obligations,
                    depth=depth + 1,
                )
                else_paths = _branch_assertion_paths(
                    statement.else_body,
                    [[*path, negative]],
                    substitutions=substitutions,
                    parameter_symbols=parameter_symbols,
                    result_symbol=result_symbol,
                    variables=variables,
                    obligations=obligations,
                    depth=depth + 1,
                )
                next_paths.extend(then_paths)
                next_paths.extend(else_paths)
                if len(next_paths) > _MAX_LINEAR_PATHS:
                    raise UnsupportedIRLinearVC(
                        "linear VC path expansion exceeds the configured limit"
                    )
            current_paths = next_paths
        else:
            raise UnsupportedIRLinearVC(
                "branch bodies may contain only assertions and nested branches in this profile"
            )
    return current_paths


def reconstruct_linear_obligations_from_ir(
    module: IRV03BodyModule, function_id: int
) -> tuple[tuple[str, dict[str, Any]], ...]:
    """Reconstruct assertion and postcondition VCs from straight-line Int IR."""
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
    if not body.ensures:
        raise UnsupportedIRLinearVC("at least one postcondition is required")
    if len(body.body) > _MAX_LINEAR_STATEMENTS:
        raise UnsupportedIRLinearVC("linear VC statement count exceeds the configured limit")
    if len(body.requires) + len(body.ensures) > _MAX_LINEAR_OBLIGATIONS:
        raise UnsupportedIRLinearVC("linear VC contract clause count exceeds the configured limit")
    if body.result_symbol is None:
        raise UnsupportedIRLinearVC("function result symbol is required for postcondition reconstruction")

    result_symbol = body.result_symbol.value
    parameter_symbols = {item.value for item in body.parameter_symbols}
    if result_symbol in parameter_symbols:
        raise UnsupportedIRLinearVC("result symbol must be distinct from parameter symbols")
    variables = [f"s{item}" for item in sorted((*parameter_symbols, result_symbol))]

    substitutions: dict[int, Any] = {}
    initial_assumptions: list[dict[str, Any]] = []
    for requirement in body.requires:
        for conjunct in _comparison_conjuncts(requirement):
            if result_symbol in _expression_symbols(conjunct):
                raise UnsupportedIRLinearVC("preconditions may not depend on the result symbol")
            conjunct = _expand_pure_calls(conjunct, module)
            initial_assumptions.append(_comparison(
                conjunct, parameter_symbols,
                result_symbol=result_symbol,
                result_value=IRV03Literal(0, VerityType.INT, conjunct.span),
            ))

    obligations: list[tuple[str, dict[str, Any]]] = []
    call_obligations: list[tuple[str, dict[str, Any]]] = []
    paths = [initial_assumptions]
    return_value: Any | None = None
    for statement in body.body:
        if isinstance(statement, IRV03Binding):
            # Borrow handles carry no mathematical value in this Int profile.
            # Their lifetime and exclusivity are checked by the independent
            # ownership-state obligation composed into the function report.
            if isinstance(statement.value, IRV03Borrow):
                continue
            if not _is_int_type(statement.type):
                raise UnsupportedIRLinearVC("only Int local bindings are supported")
            value = _substitute_expression(statement.value, substitutions)
            value = _expand_pure_calls(
                value, module, call_obligations=call_obligations,
                assumption_paths=paths, allowed_symbols=parameter_symbols,
                result_symbol=result_symbol,
            )
            substitutions[statement.symbol_id.value] = value
        elif isinstance(statement, IRV03Assign):
            if statement.symbol_id.value not in substitutions:
                raise UnsupportedIRLinearVC("assignment target must be a previously bound local")
            value = _substitute_expression(statement.value, substitutions)
            value = _expand_pure_calls(
                value, module, call_obligations=call_obligations,
                assumption_paths=paths, allowed_symbols=parameter_symbols,
                result_symbol=result_symbol,
            )
            substitutions[statement.symbol_id.value] = value
        elif isinstance(statement, (IRV03Assert, IRV03If)):
            expanded_statement = _expand_statement_calls(statement, module)
            paths = _branch_assertion_paths(
                (expanded_statement,),
                paths,
                substitutions=substitutions,
                parameter_symbols=parameter_symbols,
                result_symbol=result_symbol,
                variables=variables,
                obligations=obligations,
            )
        elif isinstance(statement, (IRV03OwnershipPhi, IRV03Release)):
            # These statements alter only the separately checked ownership
            # state; they do not alter the restricted Int value environment.
            continue
        elif isinstance(statement, IRV03Return):
            if return_value is not None:
                raise UnsupportedIRLinearVC("multiple returns are outside the linear VC profile")
            return_value = _substitute_expression(statement.value, substitutions)
            return_value = _expand_pure_calls(
                return_value, module, call_obligations=call_obligations,
                assumption_paths=paths, allowed_symbols=parameter_symbols,
                result_symbol=result_symbol,
            )
        else:
            raise UnsupportedIRLinearVC(
                f"control flow is outside the straight-line linear VC profile: {type(statement).__name__}"
            )
        if return_value is not None and statement is not body.body[-1]:
            raise UnsupportedIRLinearVC("return must be the final statement")

    if return_value is None:
        raise UnsupportedIRLinearVC("function must end with one return")
    return_type = getattr(
        return_value, "type", getattr(return_value, "result_type", None)
    )
    if not _is_int_type(return_type):
        raise UnsupportedIRLinearVC("return expression must have type Int")
    if result_symbol in _expression_symbols(return_value):
        raise UnsupportedIRLinearVC("return expression may not depend on the result symbol")

    for path in paths:
        for ensure in body.ensures:
            for conjunct in _comparison_conjuncts(ensure):
                # Contract calls may use the caller's result as an argument.
                # Substitute the actual returned expression before deriving
                # any callee-precondition VC; treating result as the dummy zero
                # used by the comparison encoder would be unsound.
                conjunct = _substitute_expression(
                    conjunct, {result_symbol: return_value}
                )
                conjunct = _expand_pure_calls(
                    conjunct, module, call_obligations=call_obligations,
                    assumption_paths=paths, allowed_symbols=parameter_symbols,
                    result_symbol=result_symbol,
                )
                obligations.extend(
                    _seal_comparison_goal(
                        "function_contract",
                        variables,
                        path,
                        conjunct,
                        allowed_symbols=parameter_symbols,
                        result_symbol=result_symbol,
                        result_value=return_value,
                    )
                )
                if len(obligations) > _MAX_LINEAR_OBLIGATIONS:
                    raise UnsupportedIRLinearVC(
                        "linear VC obligation count exceeds the configured limit"
                    )
    return (*call_obligations, *obligations)


def reconstruct_linear_vcs_from_ir(
    module: IRV03BodyModule, function_id: int
) -> tuple[dict[str, Any], ...]:
    """Reconstruct all assertion and postcondition VCs from typed IR."""
    return tuple(
        formula
        for _kind, formula in reconstruct_linear_obligations_from_ir(
            module, function_id
        )
    )


def reconstruct_linear_vc_from_ir(
    module: IRV03BodyModule, function_id: int
) -> dict[str, Any]:
    """Reconstruct a single-postcondition VC from typed IR."""
    obligations = reconstruct_linear_obligations_from_ir(module, function_id)
    if len(obligations) != 1 or obligations[0][0] != "function_contract":
        raise UnsupportedIRLinearVC(
            "this compatibility helper requires one postcondition and no assertions"
        )
    return obligations[0][1]


def _expression_symbols(expression: Any) -> set[int]:
    if isinstance(expression, IRV03Variable):
        return {expression.symbol_id.value}
    if isinstance(expression, IRV03Unary):
        return _expression_symbols(expression.operand)
    if isinstance(expression, IRV03Binary):
        return _expression_symbols(expression.left) | _expression_symbols(expression.right)
    if isinstance(expression, IRV03Compare):
        return _expression_symbols(expression.left) | _expression_symbols(expression.right)
    if isinstance(expression, IRV03Call):
        return set().union(*(_expression_symbols(item) for item in expression.arguments))
    if isinstance(expression, IRV03Literal):
        return set()
    return set()
