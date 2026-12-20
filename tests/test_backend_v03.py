from __future__ import annotations

import ast
from pathlib import Path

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
    assert namespace["unwrap"](namespace["_VerityADT"](0, ())) == 0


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



def test_generated_python_enforces_move_borrow_and_release_semantics() -> None:
    namespace = _execute(
        """module ownership

fn transfer(value: Int) -> Int:
    let moved = move(value)
    return moved

fn borrowed(value: Int) -> Int:
    let reference = borrow_mut(value)
    release(reference)
    return value
"""
    )
    assert namespace["transfer"](19) == 19
    assert namespace["borrowed"](23) == 23
    owner = namespace["_VerityCell"](5)
    handle = owner.borrow(True)
    with pytest.raises(RuntimeError, match="mutably borrowed"):
        owner.get()
    with pytest.raises(RuntimeError, match="move while borrowed"):
        owner.take()
    handle.release()
    assert owner.get() == 5
    with pytest.raises(RuntimeError, match="already released"):
        handle.release()



def test_generated_python_executes_branch_dependent_ownership_moves() -> None:
    namespace = _execute(
        """module ownership_phi

fn choose(condition: Bool, left: Int, right: Int) -> Int:
    var selected: Int = 0
    if condition:
        selected = move(left)
    else:
        selected = move(right)
    return selected
"""
    )
    assert namespace["choose"](True, 13, 17) == 13
    assert namespace["choose"](False, 13, 17) == 17



def test_generates_executable_python_for_generic_functions_and_nested_types() -> None:
    namespace = _execute(
        """module generic_calls

type Box[T] = Empty | Full(value: T)

fn identity[T](value: T) -> T:
    return value

fn box[T](value: T) -> Box[T]:
    return Full(identity(value))

fn main(value: Int) -> Int:
    match box(value):
        case Full(item):
            return item
        case Empty:
            return 0
"""
    )
    assert namespace["main"](41) == 41


def test_generates_executable_python_for_option_and_result() -> None:
    namespace = _execute(
        """module standard_sum_types

fn maybe(value: Int) -> Option[Int]:
    return Some(value)

fn absent() -> Option[Int]:
    return None()

fn unwrap(value: Option[Int]) -> Int:
    match value:
        case Some(item):
            return item
        case None:
            return 0

fn success(value: Int) -> Result[Int, String]:
    return Ok(value)

fn failure() -> Result[Int, String]:
    return Err("failure")

fn result_value(value: Result[Int, String]) -> Int:
    match value:
        case Ok(item):
            return item
        case Err(error):
            return 0

fn main(value: Int) -> Int:
    return unwrap(maybe(result_value(success(value))))

fn main_absent() -> Int:
    return unwrap(absent())

fn main_failure() -> Int:
    return result_value(failure())
"""
    )
    assert namespace["main"](37) == 37
    assert namespace["main_absent"]() == 0
    assert namespace["main_failure"]() == 0



def test_generated_match_arms_preserve_branch_local_move_behavior() -> None:
    namespace = _execute(
        """module match_ownership

type Maybe[T] = Empty | Full(value: T)

fn choose(flag: Maybe[Int], item: Int) -> Int:
    match flag:
        case Full(_):
            let moved = move(item)
            return moved
        case Empty:
            return item
"""
    )
    full = namespace["main"] if "main" in namespace else namespace["choose"]
    assert full(namespace["_VerityADT"](1, (101,)), 29) == 29
    assert full(namespace["_VerityADT"](0, ()), 31) == 31



def test_generates_executable_python_for_repeated_ignored_pattern_fields() -> None:
    namespace = _execute(
        """module ignored_fields

type Pair[T] = Empty | Pair2(left: T, right: T)

fn count(value: Pair[Int]) -> Int:
    match value:
        case Pair2(_, _):
            return 2
        case Empty:
            return 0

fn main(value: Int) -> Int:
    return count(Pair2(value, value))
"""
    )
    assert namespace["main"](7) == 2



def test_manifest_preserves_declared_effects_and_unverified_refinements() -> None:
    module = lower_ast_v03(
        parse_ast(
            """module manifest_metadata

fn emit() -> Int !{IO}:
    return 1

fn positive(value: Int where value > 0) -> Int where value > 0:
    requires value > 0
    ensures result > 0
    return value
"""
        )
    )
    generated = generate_python_v03(module)
    assert generated.manifest["function_effects"] == [
        {"function_id": 0, "name": "emit", "effects": ["IO"]},
        {"function_id": 1, "name": "positive", "effects": []},
    ]
    obligations = generated.manifest["proof_obligations"]
    assert obligations
    assert all(item["status"] == "UNVERIFIED" for item in obligations)
    assert all(item["kind"] == "refinement" for item in obligations)
    assert any(item["predicate"] == "(value > 0)" for item in obligations)



def test_repository_advanced_m2_example_compiles_and_runs() -> None:
    source = (Path(__file__).parents[1] / "examples" / "advanced_types.vpy").read_text(
        encoding="utf-8"
    )
    module = lower_ast_v03(parse_ast(source))
    generated = generate_python_v03(module)
    namespace: dict[str, object] = {}
    exec(compile(generated.code, "advanced_types.py", "exec"), namespace)  # noqa: S102
    assert namespace["use"]() == 7
    assert namespace["network_wrapper"]() == 1
