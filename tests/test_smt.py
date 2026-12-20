from __future__ import annotations

import pytest

from verity.frontend.ast import SourceSpan
from verity.frontend.parser import parse_ast
from verity.ir import IRModule
from verity.ir_lowering import lower_ast
from verity.verification import smt
from verity.verification.smt import (
    SolverUnavailableError,
    verify_function,
    verify_module,
)


def _verify(source: str):
    module = lower_ast(parse_ast(source))
    return module, verify_module(module)


def test_z3_verifies_a_valid_identity_contract() -> None:
    _, report = _verify(
        """module identity

fn identity(value: Int) -> Int:
    requires value >= 0
    ensures result == value
    return value
"""
    )
    assert report.status == "VERIFIED"
    assert report.functions[0].status == "VERIFIED"
    assert all(
        item.status == "VERIFIED"
        for item in report.functions[0].obligations
    )
    metadata = report.to_data()
    assert metadata["proof_profile"] == "verity-int-bool-v0.1"
    assert metadata["solver"] == "Z3"
    assert metadata["solver_version"]
    assert metadata["timeout_ms"] == 5_000


def test_z3_finds_a_counterexample_for_a_false_postcondition() -> None:
    _, report = _verify(
        """module false_postcondition

fn wrong(value: Int) -> Int:
    ensures result > value
    return value
"""
    )
    function = report.functions[0]
    assert report.status == "FAILED"
    assert function.status == "FAILED"
    failed = next(
        item for item in function.obligations
        if item.kind == "function_contract"
    )
    assert failed.status == "FAILED"
    assert failed.counterexample
    assert any("value" in name for name, _ in failed.counterexample)


def test_z3_finds_division_by_zero_counterexample() -> None:
    _, report = _verify(
        """module division

fn divide(left: Int, right: Int) -> Int:
    return left // right
"""
    )
    function = report.functions[0]
    assert function.status == "FAILED"
    definedness = next(
        item for item in function.obligations
        if item.kind == "function_contract"
    )
    assert definedness.status == "FAILED"
    assert any(value == 0 for _, value in definedness.counterexample)


def test_z3_matches_python_floor_division_and_modulo_for_negative_values() -> None:
    _, quotient = _verify(
        """module floor_division

fn quotient(value: Int) -> Int:
    requires value == -5
    ensures result == -3
    return value // 2
"""
    )
    _, remainder = _verify(
        """module floor_modulo

fn remainder(value: Int) -> Int:
    requires value == -5
    ensures result == 1
    return value % 2
"""
    )
    assert quotient.status == "VERIFIED"
    assert remainder.status == "VERIFIED"


def test_unsupported_string_theory_is_unknown_not_verified() -> None:
    _, report = _verify(
        """module strings

fn identity(value: String) -> String:
    ensures result == value
    return value
"""
    )
    assert report.status == "UNKNOWN"
    assert report.functions[0].status == "UNKNOWN"
    assert not report.functions[0].complete
    assert report.functions[0].unsupported


def test_loop_without_invariant_remains_unknown() -> None:
    _, report = _verify(
        """module no_invariant

fn spin(value: Int) -> Int:
    var current: Int = value
    while current > 0:
        current = current - 1
    return current
"""
    )
    assert report.status == "UNKNOWN"
    assert report.functions[0].status == "UNKNOWN"
    assert any("no invariant" in item for item in report.functions[0].unsupported)


def test_empty_module_is_unknown_not_vacuously_verified() -> None:
    module = IRModule("empty", (), SourceSpan(1, 1, 1, 1, 0, 0))
    report = verify_module(module)
    assert report.status == "UNKNOWN"
    assert report.functions == ()


def test_verification_rejects_non_positive_timeouts() -> None:
    module = lower_ast(
        parse_ast(
            """module timeout

fn identity(value: Int) -> Int:
    return value
"""
        )
    )
    with pytest.raises(ValueError, match="positive integer"):
        verify_function(module, module.functions[0], timeout_ms=0)



def test_missing_z3_dependency_is_reported_as_unknown(monkeypatch) -> None:
    module = lower_ast(
        parse_ast(
            """module missing_solver

fn identity(value: Int) -> Int:
    return value
"""
        )
    )

    def unavailable():
        raise SolverUnavailableError("Z3 missing for test")

    monkeypatch.setattr(smt, "_load_z3", unavailable)
    report = verify_module(module)
    assert report.status == "UNKNOWN"
    assert all(item.status == "UNKNOWN" for item in report.functions)
    assert all(
        "Z3 missing for test" in item.unsupported[0]
        for item in report.functions
    )



def test_z3_respects_short_circuit_and_definedness_for_and() -> None:
    _, report = _verify(
        """module short_circuit_and

fn guarded(flag: Bool) -> Bool:
    requires not flag
    ensures result == false
    return flag and (1 // 0 == 0)
"""
    )
    assert report.status == "VERIFIED"


def test_z3_respects_short_circuit_and_definedness_for_or() -> None:
    _, report = _verify(
        """module short_circuit_or

fn guarded(flag: Bool) -> Bool:
    requires flag
    ensures result == true
    return flag or (1 // 0 == 0)
"""
    )
    assert report.status == "VERIFIED"
