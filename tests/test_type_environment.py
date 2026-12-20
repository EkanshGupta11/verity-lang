from __future__ import annotations

import pytest

from verity.frontend.ast import module_from_ast
from verity.frontend.parser import parse_ast
from verity.frontend.type_environment import (
    function_types_from_module,
    type_environment_from_ast,
)
from verity.types import (
    INT,
    AppliedType,
    FunctionType,
    RefinementType,
    TypeAlgebraError,
    TypeVariable,
)


def test_source_adt_declarations_build_generic_type_environment() -> None:
    source = """module linked_list

type List[T] = Nil | Cons(head: T, tail: List[T])

fn identity(value: Int) -> Int:
    return value
"""
    environment = type_environment_from_ast(parse_ast(source))
    assert environment.constructor_signature("Cons") == FunctionType(
        (
            TypeVariable("T"),
            AppliedType("List", (TypeVariable("T"),)),
        ),
        AppliedType("List", (TypeVariable("T"),)),
    )


def test_source_adt_environment_preserves_multiple_variants() -> None:
    source = """module result

type Outcome[T, E] = Success(value: T) | Failure(error: E)

fn identity(value: Int) -> Int:
    return value
"""
    environment = type_environment_from_ast(parse_ast(source))
    assert environment.constructor_signature("Success").parameters == (
        TypeVariable("T"),
    )
    assert environment.constructor_signature("Failure").parameters == (
        TypeVariable("E"),
    )


def test_source_adt_environment_rejects_unknown_nested_types() -> None:
    source = """module invalid

type Box[T] = Boxed(value: Missing[T])

fn identity(value: Int) -> Int:
    return value
"""
    with pytest.raises(TypeAlgebraError, match="unknown type constructor"):
        type_environment_from_ast(parse_ast(source))


def test_source_adt_environment_preserves_refined_field_types() -> None:
    source = """module refined_field

type Positive = PositiveValue(value: Int where value > 0)

fn identity(value: Int) -> Int:
    return value
"""
    environment = type_environment_from_ast(parse_ast(source))
    signature = environment.constructor_signature("PositiveValue")
    assert signature.parameters == (
        RefinementType(INT, "(value > 0)"),
    )


def test_source_function_signatures_preserve_generics_and_effects() -> None:
    source = """module signatures

fn identity[T](value: T) -> T !{IO}:
    return value
"""
    signatures = function_types_from_module(
        module_from_ast(parse_ast(source))
    )
    assert signatures["identity"] == FunctionType(
        (TypeVariable("T"),),
        TypeVariable("T"),
        frozenset({"IO"}),
    )


def test_source_function_signatures_preserve_refinement_types() -> None:
    source = """module refined_signatures

fn positive(value: Int where value > 0) -> Int:
    return value
"""
    signatures = function_types_from_module(
        module_from_ast(parse_ast(source))
    )
    assert signatures["positive"].parameters == (
        RefinementType(INT, "(value > 0)"),
    )
