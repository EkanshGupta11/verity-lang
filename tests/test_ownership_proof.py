from __future__ import annotations

import pytest

from verity.verification.ownership_proof import (
    check_ownership_trace,
    check_sealed_ownership_trace,
    seal_ownership_trace,
)


def test_ownership_kernel_accepts_move_then_reinitialization() -> None:
    assert check_ownership_trace(
        [
            {"kind": "declare", "symbol": 1},
            {"kind": "move", "symbol": 1},
            {"kind": "assign", "symbol": 1},
            {"kind": "read", "symbol": 1},
            {"kind": "return"},
        ]
    )


def test_ownership_kernel_accepts_shared_borrows_and_release() -> None:
    assert check_ownership_trace(
        [
            {"kind": "declare", "symbol": 1},
            {"kind": "borrow", "handle": 2, "owner": 1, "mutable": False},
            {"kind": "borrow", "handle": 3, "owner": 1, "mutable": False},
            {"kind": "release", "handle": 2},
            {"kind": "release", "handle": 3},
            {"kind": "move", "symbol": 1},
        ]
    )


@pytest.mark.parametrize(
    "events",
    [
        [
            {"kind": "declare", "symbol": 1},
            {"kind": "move", "symbol": 1},
            {"kind": "read", "symbol": 1},
        ],
        [
            {"kind": "declare", "symbol": 1},
            {"kind": "borrow", "handle": 2, "owner": 1, "mutable": True},
            {"kind": "borrow", "handle": 3, "owner": 1, "mutable": False},
        ],
        [
            {"kind": "declare", "symbol": 1},
            {"kind": "borrow", "handle": 2, "owner": 1, "mutable": False},
            {"kind": "move", "symbol": 1},
        ],
        [
            {"kind": "declare", "symbol": 1},
            {"kind": "borrow", "handle": 2, "owner": 1, "mutable": False},
            {"kind": "return"},
        ],
    ],
)
def test_ownership_kernel_rejects_invalid_transitions(events) -> None:
    with pytest.raises(ValueError):
        check_ownership_trace(events)


def test_ownership_kernel_checks_branch_move_phi() -> None:
    assert check_ownership_trace(
        [
            {"kind": "declare", "symbol": 1},
            {
                "kind": "branch",
                "then": [{"kind": "move", "symbol": 1}],
                "else": [],
                "then_moved": [1],
                "else_moved": [],
                "merged_moved": [1],
            },
        ]
    )


def test_ownership_kernel_rejects_fabricated_branch_phi() -> None:
    trace = [
        {"kind": "declare", "symbol": 1},
        {
            "kind": "branch",
            "then": [{"kind": "move", "symbol": 1}],
            "else": [],
            "then_moved": [],
            "else_moved": [],
            "merged_moved": [],
        },
    ]
    with pytest.raises(ValueError, match="ownership phi"):
        check_ownership_trace(trace)


def test_ownership_kernel_requires_loop_borrow_state_restoration() -> None:
    valid = [
        {"kind": "declare", "symbol": 1},
        {
            "kind": "loop",
            "body": [
                {"kind": "borrow", "handle": 2, "owner": 1, "mutable": False},
                {"kind": "release", "handle": 2},
            ],
        },
    ]
    assert check_ownership_trace(valid)

    invalid = [
        {"kind": "declare", "symbol": 1},
        {
            "kind": "loop",
            "body": [
                {"kind": "borrow", "handle": 2, "owner": 1, "mutable": False}
            ],
        },
    ]
    with pytest.raises(ValueError, match="back edge"):
        check_ownership_trace(invalid)


def test_sealed_ownership_trace_binds_ir_and_function_identity() -> None:
    trace = [
        {"kind": "declare", "symbol": 1},
        {"kind": "move", "symbol": 1},
    ]
    record = seal_ownership_trace(
        trace, ir_sha256="a" * 64, function_id=7
    )
    assert check_sealed_ownership_trace(
        record, expected_ir_sha256="a" * 64, expected_function_id=7
    )
    with pytest.raises(ValueError, match="different IR"):
        check_sealed_ownership_trace(
            record, expected_ir_sha256="b" * 64, expected_function_id=7
        )
    with pytest.raises(ValueError, match="different function"):
        check_sealed_ownership_trace(
            record, expected_ir_sha256="a" * 64, expected_function_id=8
        )


def test_sealed_ownership_trace_rejects_tampering() -> None:
    record = seal_ownership_trace(
        [{"kind": "declare", "symbol": 1}],
        ir_sha256="a" * 64,
        function_id=7,
    )
    record["trace"][0]["symbol"] = 2
    with pytest.raises(ValueError, match="digest mismatch"):
        check_sealed_ownership_trace(
            record, expected_ir_sha256="a" * 64, expected_function_id=7
        )

def test_ownership_kernel_rejects_reusing_a_released_borrow_identity() -> None:
    trace = [
        {"kind": "declare", "symbol": 1},
        {"kind": "borrow", "handle": 2, "owner": 1, "mutable": False},
        {"kind": "release", "handle": 2},
        {"kind": "borrow", "handle": 2, "owner": 1, "mutable": False},
    ]
    with pytest.raises(ValueError, match="identity is reused"):
        check_ownership_trace(trace)


def test_ownership_kernel_joins_branch_local_released_borrows() -> None:
    trace = [
        {"kind": "declare", "symbol": 1},
        {
            "kind": "branch",
            "then": [
                {"kind": "borrow", "handle": 2, "owner": 1, "mutable": False},
                {"kind": "release", "handle": 2},
            ],
            "else": [
                {"kind": "borrow", "handle": 3, "owner": 1, "mutable": False},
                {"kind": "release", "handle": 3},
            ],
            "then_moved": [],
            "else_moved": [],
            "merged_moved": [],
        },
    ]
    assert check_ownership_trace(trace)



def test_ownership_scope_discards_branch_local_owners():
    trace = [
        {"kind": "declare", "symbol": 1},
        {
            "kind": "branch",
            "then": [{
                "kind": "scope",
                "locals": [2],
                "body": [{"kind": "declare", "symbol": 2}],
            }],
            "else": [{
                "kind": "scope",
                "locals": [3],
                "body": [{"kind": "declare", "symbol": 3}],
            }],
            "then_moved": [],
            "else_moved": [],
            "merged_moved": [],
        },
        {"kind": "read", "symbol": 1},
    ]
    assert check_ownership_trace(trace)


def test_ownership_scope_requires_borrows_to_be_released():
    trace = [
        {"kind": "declare", "symbol": 1},
        {
            "kind": "scope",
            "locals": [],
            "body": [
                {"kind": "borrow", "handle": 2, "owner": 1, "mutable": False},
            ],
        },
    ]
    with pytest.raises(ValueError, match="unbalanced borrow"):
        check_ownership_trace(trace)


def test_ownership_scope_requires_exact_local_declarations():
    trace = [
        {
            "kind": "scope",
            "locals": [2],
            "body": [{"kind": "declare", "symbol": 3}],
        },
    ]
    with pytest.raises(ValueError, match="do not match"):
        check_ownership_trace(trace)
