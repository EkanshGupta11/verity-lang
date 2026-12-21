"""Fail-closed ownership trace extraction from validated typed IR v0.3.

This first extractor deliberately supports only straight-line ownership flow.
Control-flow joins are left UNKNOWN until the extractor can bind branch/loop
scope and ownership-phi semantics without trusting caller-supplied traces.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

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
    body_module_v03_to_data,
    validate_body_module,
)
from verity.verification.ownership_proof import seal_ownership_trace


class UnsupportedOwnershipIR(ValueError):
    """The IR construct is valid but outside the independently extracted subset."""


def _sid(value: Any) -> int:
    identity = getattr(value, "value", None)
    if type(identity) is not int or identity < 0:
        raise UnsupportedOwnershipIR("malformed symbol identity in ownership IR")
    return identity


def _expression_events(expression: Any, events: list[dict[str, Any]]) -> None:
    if isinstance(expression, IRV03Literal):
        return
    if isinstance(expression, IRV03Variable):
        events.append({"kind": "read", "symbol": _sid(expression.symbol_id)})
        return
    if isinstance(expression, IRV03Move):
        events.append({"kind": "move", "symbol": _sid(expression.source_symbol)})
        return
    if isinstance(expression, IRV03Borrow):
        # The binding statement supplies the unique destination handle.
        raise UnsupportedOwnershipIR("borrow expressions must initialize a fresh binding")
    if isinstance(expression, IRV03Unary):
        _expression_events(expression.operand, events)
    elif isinstance(expression, (IRV03Binary, IRV03Compare)):
        _expression_events(expression.left, events)
        _expression_events(expression.right, events)
    elif isinstance(expression, IRV03Call):
        if expression.effects:
            raise UnsupportedOwnershipIR("effectful calls are outside ownership extraction")
        for argument in expression.arguments:
            _expression_events(argument, events)
    elif isinstance(expression, IRV03Constructor):
        for argument in expression.arguments:
            _expression_events(argument, events)
    elif isinstance(expression, IRV03RefinementCheck):
        _expression_events(expression.value, events)
        # Predicate reads are semantically evaluated too.
        _expression_events(expression.predicate, events)
    else:
        raise UnsupportedOwnershipIR(
            f"unsupported ownership expression: {type(expression).__name__}"
        )



def _contains_move_expression(expression: Any) -> bool:
    if isinstance(expression, IRV03Move):
        return True
    if isinstance(expression, IRV03Unary):
        return _contains_move_expression(expression.operand)
    if isinstance(expression, (IRV03Binary, IRV03Compare)):
        return _contains_move_expression(expression.left) or _contains_move_expression(expression.right)
    if isinstance(expression, (IRV03Call, IRV03Constructor)):
        return any(_contains_move_expression(item) for item in expression.arguments)
    if isinstance(expression, IRV03RefinementCheck):
        return (
            _contains_move_expression(expression.value)
            or _contains_move_expression(expression.predicate)
        )
    return False


def _contains_move(statements: tuple[Any, ...]) -> bool:
    for statement in statements:
        expressions = []
        if isinstance(statement, (IRV03Binding, IRV03Assign, IRV03Return)):
            expressions.append(statement.value)
        elif isinstance(statement, IRV03Assert):
            expressions.append(statement.condition)
        elif isinstance(statement, IRV03If):
            expressions.append(statement.condition)
            if _contains_move(statement.then_body) or _contains_move(statement.else_body):
                return True
        elif isinstance(statement, IRV03While):
            expressions.append(statement.condition)
            expressions.extend(statement.invariants)
            if _contains_move(statement.body):
                return True
        elif isinstance(statement, IRV03Match):
            expressions.append(statement.subject)
            if any(_contains_move(case.body) for case in statement.cases):
                return True
        if any(_contains_move_expression(item) for item in expressions):
            return True
    return False


def _local_owner_symbols(statements: tuple[Any, ...]) -> list[int]:
    locals_found = []
    for statement in statements:
        if (
            isinstance(statement, IRV03Binding)
            and not isinstance(statement.value, IRV03Borrow)
        ):
            locals_found.append(_sid(statement.symbol_id))
    return sorted(set(locals_found))


def _scoped_events(
    statements: tuple[Any, ...], *, pattern_binders: tuple[Any, ...] = ()
) -> dict[str, Any]:
    locals_found = set(_local_owner_symbols(statements))
    binder_symbols = []
    for symbol, _binder_type in pattern_binders:
        symbol_id = _sid(symbol)
        locals_found.add(symbol_id)
        binder_symbols.append(symbol_id)
    body = []
    body.extend(
        {"kind": "declare", "symbol": symbol}
        for symbol in sorted(set(binder_symbols))
    )
    body.extend(_structured_events(statements))
    return {
        "kind": "scope",
        "locals": sorted(locals_found),
        "body": body,
    }


def _structured_events(
    statements: tuple[Any, ...], *, nested: bool = False
) -> list[dict[str, Any]]:
    del nested  # Scopes are represented explicitly by _scoped_events.
    events: list[dict[str, Any]] = []
    seen_move = False
    for statement in statements:
        is_control_flow = isinstance(statement, (IRV03If, IRV03While, IRV03Match))
        if is_control_flow and (seen_move or _contains_move((statement,))):
            raise UnsupportedOwnershipIR(
                "control-flow moves require path-sensitive ownership-phi extraction"
            )
        if isinstance(statement, IRV03Binding):
            symbol = _sid(statement.symbol_id)
            if isinstance(statement.value, IRV03Borrow):
                events.append({
                    "kind": "borrow",
                    "handle": symbol,
                    "owner": _sid(statement.value.owner_symbol),
                    "mutable": statement.value.mutable,
                })
            else:
                _expression_events(statement.value, events)
                events.append({"kind": "declare", "symbol": symbol})
        elif isinstance(statement, IRV03Assign):
            if isinstance(statement.value, IRV03Borrow):
                raise UnsupportedOwnershipIR("assigning a borrow handle is unsupported")
            _expression_events(statement.value, events)
            events.append({"kind": "assign", "symbol": _sid(statement.symbol_id)})
        elif isinstance(statement, IRV03Assert):
            _expression_events(statement.condition, events)
        elif isinstance(statement, IRV03Release):
            events.append({"kind": "release", "handle": _sid(statement.borrow_symbol)})
        elif isinstance(statement, IRV03Return):
            _expression_events(statement.value, events)
            events.append({"kind": "return"})
        elif isinstance(statement, IRV03If):
            _expression_events(statement.condition, events)
            events.append({
                "kind": "branch",
                "then": [_scoped_events(statement.then_body)],
                "else": [_scoped_events(statement.else_body)],
                "then_moved": [],
                "else_moved": [],
                "merged_moved": [],
            })
        elif isinstance(statement, IRV03While):
            _expression_events(statement.condition, events)
            for invariant in statement.invariants:
                _expression_events(invariant, events)
            events.append({
                "kind": "loop",
                "body": [_scoped_events(statement.body)],
            })
        elif isinstance(statement, IRV03Match):
            _expression_events(statement.subject, events)
            cases = []
            for case in statement.cases:
                cases.append(_scoped_events(
                    case.body,
                    pattern_binders=tuple(getattr(case.pattern, "binders", ())),
                ))
            events.append({"kind": "match", "cases": cases})
        elif isinstance(statement, IRV03OwnershipPhi):
            raise UnsupportedOwnershipIR("ownership phi requires path-sensitive move extraction")
        else:
            raise UnsupportedOwnershipIR(
                f"unsupported ownership statement: {type(statement).__name__}"
            )
        if _contains_move((statement,)):
            seen_move = True
    return events


def extract_function_ownership_trace(
    module: IRV03BodyModule, function_id: int
) -> list[dict[str, Any]]:
    """Reconstruct a straight-line ownership trace from validated typed IR.

    No trace is accepted as input. Unsupported control flow or ownership
    constructs raise UnsupportedOwnershipIR and must remain UNKNOWN.
    """
    diagnostics = validate_body_module(module)
    if diagnostics:
        raise ValueError(f"ownership extraction requires valid IR: {diagnostics[0].message}")
    if type(function_id) is not int or function_id < 0:
        raise ValueError("function_id must be a non-negative integer")
    matches = [item for item in module.bodies if _sid(item.function_id) == function_id]
    if len(matches) != 1:
        raise ValueError("function identity must resolve to exactly one body")
    body: IRV03FunctionBody = matches[0]
    events: list[dict[str, Any]] = []
    for parameter in body.parameter_symbols:
        events.append({"kind": "declare", "symbol": _sid(parameter)})
    events.extend(_structured_events(body.body))
    return events


def extract_and_seal_ownership_trace(
    module: IRV03BodyModule, function_id: int
) -> dict[str, Any]:
    """Extract and seal a trace against the canonical serialized IR module."""
    trace = extract_function_ownership_trace(module, function_id)
    serialized = body_module_v03_to_data(module)
    canonical = json.dumps(
        serialized, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return seal_ownership_trace(trace, ir_sha256=digest, function_id=function_id)
