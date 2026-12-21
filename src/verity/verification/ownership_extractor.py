"""Fail-closed ownership trace extraction from validated typed IR v0.3.

This first extractor deliberately supports only straight-line ownership flow.
Control-flow joins are left UNKNOWN until the extractor can bind branch/loop
scope and ownership-phi semantics without trusting caller-supplied traces.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from verity.ir_v03_body import (\n    IRV03Assert,\n    IRV03Assign,\n    IRV03Binary,\n    IRV03Binding,\n    IRV03BodyModule,\n    IRV03Borrow,\n    IRV03Call,\n    IRV03Compare,\n    IRV03Constructor,\n    IRV03FunctionBody,\n    IRV03If,\n    IRV03Literal,\n    IRV03Match,\n    IRV03Move,\n    IRV03RefinementCheck,\n    IRV03Release,\n    IRV03Return,\n    IRV03Unary,\n    IRV03Variable,\n    IRV03While,\n    body_module_v03_to_data,\n    validate_body_module,\n)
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

    terminated = False
    for statement in body.body:
        if terminated:
            raise ValueError("validated IR unexpectedly contains statements after return")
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
            symbol = _sid(statement.symbol_id)
            if isinstance(statement.value, IRV03Borrow):
                raise UnsupportedOwnershipIR("assigning a borrow handle is unsupported")
            _expression_events(statement.value, events)
            events.append({"kind": "assign", "symbol": symbol})
        elif isinstance(statement, IRV03Assert):
            _expression_events(statement.condition, events)
        elif isinstance(statement, IRV03Release):
            events.append({"kind": "release", "handle": _sid(statement.borrow_symbol)})
        elif isinstance(statement, IRV03Return):
            _expression_events(statement.value, events)
            events.append({"kind": "return"})
            terminated = True
        elif isinstance(statement, (IRV03If, IRV03While, IRV03Match)):
            raise UnsupportedOwnershipIR(
                f"{type(statement).__name__} requires independently checked scope/join extraction"
            )
        else:
            # OwnershipPhi without the corresponding structured branch is
            # never a valid standalone transition.
            raise UnsupportedOwnershipIR(
                f"unsupported ownership statement: {type(statement).__name__}"
            )
    return events


def extract_and_seal_ownership_trace(
    module: IRV03BodyModule, function_id: int
) -> dict[str, Any]:
    """Extract and seal a trace against the canonical serialized IR module."""
    trace = extract_function_ownership_trace(module, function_id)
    serialized = body_module_v03_to_data(module)
    import json
    canonical = json.dumps(
        serialized, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return seal_ownership_trace(trace, ir_sha256=digest, function_id=function_id)
