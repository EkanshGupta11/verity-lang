from __future__ import annotations

import ast

import pytest

from verity.backend_v03 import CodegenV03Error, generate_python_v03
from verity.frontend.parser import parse_ast
from verity.ir_v03_lowering import lower_ast_v03


def _execute(source: str) -> dict[str, object]:
    module = lower_ast_v03(parse_ast(source))
    generated = generate_python_v03(module)
    ast.parse(generated.code)
    namespace: dict[str, object] = {}
    exec(compile(generated.code, "<verity-generated>", "exec"), namespace)  # noqa: S102
    assert generated.manifest["verification_status"] == "UNVERIFIED"
    return namespace


def test_generates_executable_python_for_arithmetic_and_calls() -> None:
    namespace = _execute(
        """module arithmetic

fn increment(value: Int) -> Int:
    return value + 1

fn main(value: Int) -> Int:
    return increment(value) * 2
"""
    )
    assert namespace["main"](20) == 42


def test_generates_executable_python_for_generic_adt_and_match() -> None:
    namespace = _execute(
        """module option

type Maybe[T] = Nothing | Just(value: T)

fn unwrap(value: Maybe[Int]) -> Int:
    match value:
        case Just(item):
            return item
        case Nothing:
            return 0

fn main(value: Int) -> Int:
    return unwrap(Just(value))
"""
    )
    assert namespace["main"](7) == 7
    assert namespace["unwrap"](namespace["__verity_adt"](0, ())) == 0


def test_generates_contract_and_loop_runtime_checks() -> None:
    namespace = _execute(
        """module checked

fn countdown(value: Int) -> Int:
    requires value >= 0
    ensures result == 0
    var current: Int = value
    while current > 0:
        invariant current >= 0
        current = current - 1
    return current
"""
    )
    assert namespace["countdown"](4) == 0
    with pytest.raises(AssertionError, match="precondition"):
        namespace["countdown"](-1)


def test_codegen_refuses_invalid_typed_ir() -> None:
    module = lower_ast_v03(
        parse_ast(
            """module valid

fn identity(value: Int) -> Int:
    return value
"""
        )
    )
    body = module.bodies[0]
    invalid = type(module)(
        module.declarations,
        (type(body)(body.function_id, body.parameter_symbols, ()),),
    )
    with pytest.raises(CodegenV03Error, match="invalid typed IR"):
        generate_python_v03(invalid)



def test_generated_python_enforces_refinement_obligations() -> None:
    namespace = _execute(
        """module refinements

fn positive(value: Int where value > 0) -> Int where value > 0:
    return value
"""
    )
    assert namespace["positive"](5) == 5
    with pytest.raises(AssertionError, match="refinement"):
        namespace["positive"](0)
