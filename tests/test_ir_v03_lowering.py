from __future__ import annotations

import pytest

from verity.frontend.parser import parse_ast
from verity.ir_v03_body import IRV03If, IRV03Return, validate_body_module
from verity.ir_v03_lowering import IRV03LoweringError, lower_ast_v03
from verity.types import BOOL, INT


def test_lowers_primitive_function_to_valid_typed_ir_v03() -> None:
    source = """module identity

fn identity(value: Int) -> Int:
    let copied: Int = value
    return copied
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    assert module.declarations.functions[0].name == "identity"
    assert module.declarations.functions[0].parameter_types == (INT,)
    assert isinstance(module.bodies[0].body[0], __import__(
        "verity.ir_v03_body", fromlist=["IRV03Binding"]
    ).IRV03Binding)
    assert isinstance(module.bodies[0].body[1], IRV03Return)


def test_lowers_boolean_conditional_with_branch_local_scopes() -> None:
    source = """module choose

fn choose(flag: Bool, value: Int) -> Int:
    if flag:
        let selected: Int = value
        return selected
    else:
        return value
"""
    module = lower_ast_v03(parse_ast(source))
    assert validate_body_module(module) == ()
    assert isinstance(module.bodies[0].body[0], IRV03If)


def test_rejects_binary_expression_instead_of_erasing_it() -> None:
    source = """module arithmetic

fn add_one(value: Int) -> Int:
    return value + 1
"""
    with pytest.raises(IRV03LoweringError, match="BinaryExpression"):
        lower_ast_v03(parse_ast(source))


def test_rejects_contracts_until_body_ir_preserves_them() -> None:
    source = """module contracted

fn positive(value: Int) -> Int:
    requires value > 0
    ensures result > 0
    return value
"""
    with pytest.raises(IRV03LoweringError, match="contracts"):
        lower_ast_v03(parse_ast(source))


def test_rejects_generic_and_adt_modules_fail_closed() -> None:
    generic = """module generic

fn identity[T](value: T) -> T:
    return value
"""
    with pytest.raises(IRV03LoweringError, match="generics or effects"):
        lower_ast_v03(parse_ast(generic))

    adt = """module maybe

type Maybe[T] = Nothing | Just(value: T)

fn identity(value: Int) -> Int:
    return value
"""
    with pytest.raises(IRV03LoweringError, match="ADT declarations"):
        lower_ast_v03(parse_ast(adt))
