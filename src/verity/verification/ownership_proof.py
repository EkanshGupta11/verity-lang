"""Independent checker for finite ownership-state transition traces.

This kernel checks the abstract ownership rules only. A trace is not evidence
about a function until a trusted/independent extractor binds every event to the
hash-bound typed IR body.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

_MAX_EVENTS = 10_000
_MAX_DEPTH = 32


@dataclass
class _OwnershipState:
    owners: set[int] = field(default_factory=set)
    moved: set[int] = field(default_factory=set)
    borrow_owner: dict[int, tuple[int, bool]] = field(default_factory=dict)
    active_borrows: dict[int, dict[int, bool]] = field(default_factory=dict)
    seen_borrow_handles: set[int] = field(default_factory=set)

    def clone(self) -> _OwnershipState:
        return _OwnershipState(
            owners=set(self.owners),
            moved=set(self.moved),
            borrow_owner=dict(self.borrow_owner),
            active_borrows={
                owner: dict(handles) for owner, handles in self.active_borrows.items()
            },
            seen_borrow_handles=set(self.seen_borrow_handles),
        )


def _symbol_id(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a non-negative integer identity")
    return value


def _check_state(
    events: Any, state: _OwnershipState, *, depth: int, budget: list[int]
) -> _OwnershipState:
    if depth > _MAX_DEPTH:
        raise OverflowError("ownership trace nesting limit exceeded")
    if not isinstance(events, list):
        raise TypeError("ownership event sequence must be a list")

    current = state.clone()
    terminated = False
    for event in events:
        if terminated:
            raise ValueError("ownership events continue after function return")
        budget[0] += 1
        if budget[0] > _MAX_EVENTS:
            raise OverflowError("ownership trace event limit exceeded")
        if not isinstance(event, dict) or not isinstance(event.get("kind"), str):
            raise TypeError("ownership event must be an object with a string kind")
        kind = event["kind"]

        if kind == "declare":
            if set(event) != {"kind", "symbol"}:
                raise ValueError("malformed declare event")
            symbol = _symbol_id(event["symbol"], "declared symbol")
            if symbol in current.owners or symbol in current.seen_borrow_handles:
                raise ValueError("owner identity declared more than once")
            current.owners.add(symbol)

        elif kind == "read":
            if set(event) != {"kind", "symbol"}:
                raise ValueError("malformed read event")
            symbol = _symbol_id(event["symbol"], "read symbol")
            if symbol not in current.owners or symbol in current.moved:
                raise ValueError("read requires a live owner")
            if any(current.active_borrows.get(symbol, {}).values()):
                raise ValueError("owner cannot be read during an exclusive borrow")

        elif kind == "move":
            if set(event) != {"kind", "symbol"}:
                raise ValueError("malformed move event")
            symbol = _symbol_id(event["symbol"], "moved symbol")
            if symbol not in current.owners or symbol in current.moved:
                raise ValueError("move requires a live owner")
            if current.active_borrows.get(symbol):
                raise ValueError("cannot move an owner while it is borrowed")
            current.moved.add(symbol)

        elif kind == "assign":
            if set(event) != {"kind", "symbol"}:
                raise ValueError("malformed assign event")
            symbol = _symbol_id(event["symbol"], "assigned symbol")
            if symbol not in current.owners:
                raise ValueError("assignment requires a declared owner")
            if current.active_borrows.get(symbol):
                raise ValueError("cannot assign an owner while it is borrowed")
            current.moved.discard(symbol)

        elif kind == "borrow":
            if set(event) != {"kind", "handle", "owner", "mutable"}:
                raise ValueError("malformed borrow event")
            handle = _symbol_id(event["handle"], "borrow handle")
            owner = _symbol_id(event["owner"], "borrow owner")
            mutable = event["mutable"]
            if type(mutable) is not bool:
                raise ValueError("borrow mutability must be Boolean")
            if owner not in current.owners or owner in current.moved:
                raise ValueError("borrow requires a live owner")
            if (
                handle in current.owners
                or handle in current.seen_borrow_handles
                or handle in current.borrow_owner
            ):
                raise ValueError("borrow handle identity is reused")
            active = current.active_borrows.get(owner, {})
            if mutable and active:
                raise ValueError("exclusive borrow conflicts with existing borrows")
            if not mutable and any(active.values()):
                raise ValueError("shared borrow conflicts with exclusive borrow")
            current.borrow_owner[handle] = (owner, mutable)
            current.active_borrows.setdefault(owner, {})[handle] = mutable
            current.seen_borrow_handles.add(handle)

        elif kind == "release":
            if set(event) != {"kind", "handle"}:
                raise ValueError("malformed release event")
            handle = _symbol_id(event["handle"], "released borrow handle")
            record = current.borrow_owner.get(handle)
            if record is None:
                raise ValueError("release requires a live borrow handle")
            owner, _mutable = record
            active = current.active_borrows.get(owner, {})
            if handle not in active:
                raise ValueError("borrow handle is not active")
            del active[handle]
            if not active:
                del current.active_borrows[owner]
            del current.borrow_owner[handle]

        elif kind == "branch":
            if set(event) != {
                "kind", "then", "else", "then_moved", "else_moved", "merged_moved"
            }:
                raise ValueError("malformed branch ownership event")
            before = current.clone()
            then_state = _check_state(
                event["then"], before, depth=depth + 1, budget=budget
            )
            else_state = _check_state(
                event["else"], before, depth=depth + 1, budget=budget
            )
            if (
                then_state.owners != else_state.owners
                or then_state.borrow_owner != else_state.borrow_owner
                or then_state.active_borrows != else_state.active_borrows
            ):
                raise ValueError("branch ownership states do not join")
            then_moved = sorted(then_state.moved)
            else_moved = sorted(else_state.moved)
            merged = sorted(then_state.moved | else_state.moved)
            if (
                event["then_moved"] != then_moved
                or event["else_moved"] != else_moved
                or event["merged_moved"] != merged
            ):
                raise ValueError("ownership phi does not match branch states")
            current = then_state
            current.seen_borrow_handles |= else_state.seen_borrow_handles
            current.moved = set(merged)

        elif kind == "loop":
            if set(event) != {"kind", "body"}:
                raise ValueError("malformed loop ownership event")
            before = current.clone()
            after = _check_state(
                event["body"], before, depth=depth + 1, budget=budget
            )
            if (
                before.owners != after.owners
                or before.borrow_owner != after.borrow_owner
                or before.active_borrows != after.active_borrows
            ):
                raise ValueError("loop back edge does not restore ownership borrows")
            current = before
            current.seen_borrow_handles |= after.seen_borrow_handles
            current.moved |= after.moved

        elif kind == "match":
            if set(event) != {"kind", "cases"} or not isinstance(event["cases"], list) or not event["cases"]:
                raise ValueError("malformed match ownership event")
            before = current.clone()
            states = [
                _check_state(case, before, depth=depth + 1, budget=budget)
                for case in event["cases"]
            ]
            first = states[0]
            if any(
                item.owners != first.owners
                or item.borrow_owner != first.borrow_owner
                or item.active_borrows != first.active_borrows
                for item in states[1:]
            ):
                raise ValueError("match ownership states do not join")
            current = first
            for item in states[1:]:
                current.moved |= item.moved
                current.seen_borrow_handles |= item.seen_borrow_handles

        elif kind == "scope":
            if set(event) != {"kind", "locals", "body"}:
                raise ValueError("malformed ownership scope event")
            locals_value = event["locals"]
            if not isinstance(locals_value, list):
                raise TypeError("ownership scope locals must be an array")
            locals_ids = [_symbol_id(item, "scope-local symbol") for item in locals_value]
            if locals_ids != sorted(set(locals_ids)):
                raise ValueError("ownership scope locals must be sorted and unique")
            before = current.clone()
            after = _check_state(
                event["body"], before, depth=depth + 1, budget=budget
            )
            local_set = set(locals_ids)
            new_owners = after.owners - before.owners
            if new_owners != local_set or not before.owners.issubset(after.owners):
                raise ValueError("ownership scope declarations do not match local owners")
            new_handles = after.seen_borrow_handles - before.seen_borrow_handles
            if (
                any(handle in after.borrow_owner for handle in new_handles)
                or after.borrow_owner != before.borrow_owner
                or after.active_borrows != before.active_borrows
            ):
                raise ValueError("ownership scope exits with an unbalanced borrow")
            current = after
            current.owners.difference_update(local_set)
            current.moved.difference_update(local_set)
        elif kind == "return":
            if set(event) != {"kind"}:
                raise ValueError("malformed return ownership event")
            if current.active_borrows:
                raise ValueError("function exits with live borrows")
            terminated = True

        else:
            raise ValueError(f"unsupported ownership event kind: {kind}")

    return current


def ownership_trace_moved_symbols(trace: Any) -> tuple[int, ...]:
    """Check a trace and return its final moved-owner set."""
    final_state = _check_state(trace, _OwnershipState(), depth=0, budget=[0])
    return tuple(sorted(final_state.moved))


def check_ownership_trace(trace: Any) -> bool:
    """Check a finite ownership trace under move/borrow/branch/loop rules."""
    final_state = _check_state(trace, _OwnershipState(), depth=0, budget=[0])
    if final_state.active_borrows:
        raise ValueError("ownership trace ends with live borrows")
    return True


def _canonical(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def seal_ownership_trace(
    trace: Any, *, ir_sha256: str, function_id: int
) -> dict[str, Any]:
    """Seal a trace with the identity of the IR body it is intended to describe."""
    check_ownership_trace(trace)
    if (
        not isinstance(ir_sha256, str)
        or len(ir_sha256) != 64
        or any(char not in "0123456789abcdef" for char in ir_sha256)
    ):
        raise ValueError("ir_sha256 must be a lowercase SHA-256 digest")
    function_id = _symbol_id(function_id, "function identity")
    payload = {
        "schema": "verity-ownership-trace",
        "schema_version": 1,
        "ir_sha256": ir_sha256,
        "function_id": function_id,
        "trace": trace,
    }
    return {**payload, "trace_sha256": hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()}


def check_sealed_ownership_trace(
    record: Any, *, expected_ir_sha256: str, expected_function_id: int
) -> bool:
    """Check trace integrity, IR/function identity, and all ownership transitions."""
    if not isinstance(record, dict) or set(record) != {
        "schema", "schema_version", "ir_sha256", "function_id", "trace", "trace_sha256"
    }:
        raise ValueError("malformed sealed ownership trace fields")
    if record["schema"] != "verity-ownership-trace" or type(record["schema_version"]) is not int or record["schema_version"] != 1:
        raise ValueError("unsupported ownership trace schema")
    if (
        not isinstance(expected_ir_sha256, str)
        or len(expected_ir_sha256) != 64
        or any(char not in "0123456789abcdef" for char in expected_ir_sha256)
    ):
        raise ValueError("expected IR digest must be lowercase SHA-256")
    expected_function_id = _symbol_id(expected_function_id, "expected function identity")
    if record["ir_sha256"] != expected_ir_sha256:
        raise ValueError("ownership trace is bound to a different IR module")
    if record["function_id"] != expected_function_id:
        raise ValueError("ownership trace is bound to a different function")
    payload = {key: record[key] for key in (
        "schema", "schema_version", "ir_sha256", "function_id", "trace"
    )}
    digest = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    if record["trace_sha256"] != digest:
        raise ValueError("ownership trace digest mismatch")
    return check_ownership_trace(record["trace"])
