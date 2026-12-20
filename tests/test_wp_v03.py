from __future__ import annotations

import pytest

from verity.frontend.parser import parse_ast
from verity.ir_v03_lowering import lower_ast_v03
from verity.verification.wp import WPGenerationError
from verity.verification.wp_v03 import generate_weakest_preconditions_v03


def _wp(source: str):
    module = lower_ast_v03(parse_ast(source))
    return module, generate_weakest_preconditions_v03(module, module.bodies[-1])


def test_v03_wp_builds_contract_and_definedness_conditions() -> None:
    _, result = _wp(
        """module wp_contract

fn identity(value: Int) -> Int:
    requires value >= 0
    ensures result == value
    return value
"""
    )

    assert result.complete
    assert result.unsupported == ()
    assert {item.kind for item in result.conditions} >= {
        "precondition_definedness",
        "function_contract",
    }


def test_v03_wp_models_branch_paths_without_solving_them() -> None:
    _, result = _wp(
        """module wp_branch

fn choose(flag: Bool, value: Int) -> Int:
    ensures result >= 0
    var output: Int = 0
    if flag:
        output = value
    else:
        output = 1
    return output
"""
    )

    assert result.complete
    assert any(item.kind == "function_contract" for item in result.conditions)


def test_v03_wp_marks_calls_incomplete_instead_of_erasing_them() -> None:
    _, result = _wp(
        """module wp_call

fn increment(value: Int) -> Int:
    return value + 1

fn caller(value: Int) -> Int:
    return increment(value)
"""
    )

    assert not result.complete
    assert any("IRV03Call" in item for item in result.unsupported)


def test_v03_wp_rejects_a_body_from_another_module() -> None:
    first = lower_ast_v03(
        parse_ast(
            """module wp_first
fn value() -> Int:
    return 1
"""
        )
    )
    second = lower_ast_v03(
        parse_ast(
            """module wp_second
fn value() -> Int:
    return 2
"""
        )
    )

    with pytest.raises(WPGenerationError, match="does not belong"):
        generate_weakest_preconditions_v03(first, second.bodies[0])
