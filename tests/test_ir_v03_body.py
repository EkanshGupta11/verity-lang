from __future__ import annotations

import pytest

from verity.frontend.ast import SourceSpan
from verity.ir import SymbolId
from verity.ir_v03 import (
    ConstructorId,
    FunctionId,
    IRConstructorHeaderV03,
    IRFunctionHeaderV03,
    IRModuleV03,
)
from verity.ir_v03_body import (
    IRV03Assert,
    IRV03Assign,
    IRV03Binary,
    IRV03Binding,
    IRV03BodyModule,
    IRV03Borrow,
    IRV03Compare,
    IRV03Constructor,
    IRV03ConstructorPattern,
    IRV03FunctionBody,
    IRV03If,
    IRV03Literal,
    IRV03Match,
    IRV03MatchCase,
    IRV03Move,
    IRV03OwnershipPhi,
    IRV03RefinementCheck,
    IRV03Release,
    IRV03Return,
    IRV03Unary,
    IRV03Variable,
    IRV03While,
    deserialize_body_module_v03,
    serialize_body_module_v03,
    validate_body_module,
)
from verity.types import BOOL, INT, STRING, AppliedType, RefinementType, TypeConstructorInfo

# Source spans are intentionally compact and deterministic in IR unit tests.
SPAN = SourceSpan(1, 1, 1, 2, 0, 1)


def _module(body, parameter_type=INT):
    declarations = IRModuleV03(
        "sample",
        (TypeConstructorInfo("Maybe", 1, ("T",)),),
        (
            IRConstructorHeaderV03(ConstructorId(0), "Nothing", "Maybe", (), SPAN),
            IRConstructorHeaderV03(ConstructorId(1), "Just", "Maybe", (INT,), SPAN),
        ),
        (
            IRFunctionHeaderV03(
                FunctionId(0), "identity", (), (parameter_type,), INT, frozenset(), SPAN
            ),
        ),
    )
    return IRV03BodyModule(
        declarations,
        (IRV03FunctionBody(FunctionId(0), (SymbolId(0),), body),),
    )


def test_validates_typed_binding_and_return_body() -> None:
    body = (
        IRV03Binding(
            SymbolId(1), INT, False,
            IRV03Variable(SymbolId(0), INT, SPAN), SPAN,
        ),
        IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN),
    )
    assert validate_body_module(_module(body)) == ()


def test_rejects_out_of_scope_variable_identity() -> None:
    body = (IRV03Return(IRV03Variable(SymbolId(99), INT, SPAN), SPAN),)
    assert "V3107" in {item.code for item in validate_body_module(_module(body))}


def test_rejects_missing_function_body() -> None:
    module = IRV03BodyModule(_module(()).declarations, ())
    assert "V3103" in {item.code for item in validate_body_module(module)}


def test_accepts_exhaustive_closed_adt_match() -> None:
    subject = IRV03Variable(SymbolId(0), AppliedType("Maybe", (INT,)), SPAN)
    match = IRV03Match(
        subject,
        (
            IRV03MatchCase(
                IRV03ConstructorPattern(ConstructorId(0), (), SPAN),
                (IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),), SPAN,
            ),
            IRV03MatchCase(
                IRV03ConstructorPattern(
                    ConstructorId(1), ((SymbolId(1), INT),), SPAN
                ),
                (IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN),), SPAN,
            ),
        ),
        SPAN,
    )
    assert validate_body_module(_module((match,), AppliedType("Maybe", (INT,)))) == ()


def test_rejects_non_exhaustive_closed_adt_match() -> None:
    subject = IRV03Variable(SymbolId(0), AppliedType("Maybe", (INT,)), SPAN)
    match = IRV03Match(
        subject,
        (IRV03MatchCase(
            IRV03ConstructorPattern(ConstructorId(0), (), SPAN), (), SPAN
        ),),
        SPAN,
    )
    assert "V3122" in {item.code for item in validate_body_module(_module((match,), AppliedType("Maybe", (INT,))))}


def test_rejects_constructor_argument_arity_mismatch() -> None:
    expr = IRV03Constructor(ConstructorId(1), (), AppliedType("Maybe", (INT,)), SPAN)
    body = (IRV03Return(expr, SPAN),)
    assert "V3114" in {item.code for item in validate_body_module(_module(body))}


def test_rejects_literal_with_forged_type() -> None:
    body = (IRV03Return(IRV03Literal(True, INT, SPAN), SPAN),)
    assert "V3124" in {item.code for item in validate_body_module(_module(body))}


def test_rejects_binding_initializer_type_mismatch() -> None:
    body = (
        IRV03Binding(
            SymbolId(1), INT, False,
            IRV03Literal("not an integer", STRING, SPAN),
            SPAN,
        ),
        IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN),
    )
    assert "V3132" in {item.code for item in validate_body_module(_module(body))}


def test_rejects_return_type_mismatch() -> None:
    from verity.types import BOOL

    body = (IRV03Return(IRV03Literal(True, BOOL, SPAN), SPAN),)
    assert "V3133" in {item.code for item in validate_body_module(_module(body))}


def test_rejects_non_boolean_if_condition() -> None:
    from verity.ir_v03_body import IRV03If

    body = (
        IRV03If(IRV03Literal(1, INT, SPAN), (), (), SPAN),
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    )
    assert "V3134" in {item.code for item in validate_body_module(_module(body))}


def test_rejects_pattern_binder_type_mismatch() -> None:
    from verity.types import BOOL

    subject = IRV03Variable(SymbolId(0), AppliedType("Maybe", (INT,)), SPAN)
    match = IRV03Match(
        subject,
        (
            IRV03MatchCase(
                IRV03ConstructorPattern(ConstructorId(0), (), SPAN), (), SPAN
            ),
            IRV03MatchCase(
                IRV03ConstructorPattern(
                    ConstructorId(1), ((SymbolId(1), BOOL),), SPAN
                ),
                (IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),), SPAN,
            ),
        ),
        SPAN,
    )
    assert "V3135" in {
        item.code
        for item in validate_body_module(_module((match,), AppliedType("Maybe", (INT,))))
    }


def test_validates_explicit_generic_call_instantiation() -> None:
    from verity.ir_v03_body import IRV03Call
    from verity.types import TypeVariable

    generic = IRFunctionHeaderV03(
        FunctionId(0), "identity", ("T",), (TypeVariable("T"),),
        TypeVariable("T"), frozenset(), SPAN,
    )
    caller = IRFunctionHeaderV03(
        FunctionId(1), "use_identity", (), (INT,), INT, frozenset(), SPAN
    )
    declarations = IRModuleV03(
        "generic", (), (), (generic, caller)
    )
    call = IRV03Call(
        FunctionId(0), (INT,), (IRV03Variable(SymbolId(1), INT, SPAN),),
        INT, frozenset(), SPAN,
    )
    module = IRV03BodyModule(
        declarations,
        (
            IRV03FunctionBody(FunctionId(0), (SymbolId(0),), (
                IRV03Return(IRV03Variable(SymbolId(0), TypeVariable("T"), SPAN), SPAN),
            )),
            IRV03FunctionBody(FunctionId(1), (SymbolId(1),), (
                IRV03Return(call, SPAN),
            )),
        ),
    )
    assert validate_body_module(module) == ()


def test_rejects_generic_call_with_incompatible_argument() -> None:
    from verity.ir_v03_body import IRV03Call
    from verity.types import BOOL, TypeVariable

    generic = IRFunctionHeaderV03(
        FunctionId(0), "identity", ("T",), (TypeVariable("T"),),
        TypeVariable("T"), frozenset(), SPAN,
    )
    caller = IRFunctionHeaderV03(
        FunctionId(1), "use_identity", (), (INT,), INT, frozenset(), SPAN
    )
    declarations = IRModuleV03("generic", (), (), (generic, caller))
    call = IRV03Call(
        FunctionId(0), (BOOL,), (IRV03Variable(SymbolId(1), INT, SPAN),),
        BOOL, frozenset(), SPAN,
    )
    module = IRV03BodyModule(
        declarations,
        (
            IRV03FunctionBody(FunctionId(0), (SymbolId(0),), (
                IRV03Return(IRV03Variable(SymbolId(0), TypeVariable("T"), SPAN), SPAN),
            )),
            IRV03FunctionBody(FunctionId(1), (SymbolId(1),), (
                IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
                IRV03Return(call, SPAN),
            )),
        ),
    )
    assert "V3127" in {item.code for item in validate_body_module(module)}


def test_rejects_match_cases_after_wildcard() -> None:
    from verity.ir_v03_body import IRV03WildcardPattern

    subject = IRV03Variable(SymbolId(0), AppliedType("Maybe", (INT,)), SPAN)
    match = IRV03Match(
        subject,
        (
            IRV03MatchCase(IRV03WildcardPattern(SPAN), (), SPAN),
            IRV03MatchCase(
                IRV03ConstructorPattern(ConstructorId(0), (), SPAN), (), SPAN
            ),
        ),
        SPAN,
    )
    codes = {item.code for item in validate_body_module(
        _module((match,), AppliedType("Maybe", (INT,)))
    )}
    assert "V3137" in codes

def test_body_module_serialization_is_deterministic_and_round_trips() -> None:
    module = _module((
        IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
    ))
    first = serialize_body_module_v03(module)
    second = serialize_body_module_v03(module)
    assert first == second
    assert deserialize_body_module_v03(first) == module


def test_body_module_deserializer_rejects_unknown_root_fields() -> None:
    import json

    module = _module((
        IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
    ))
    encoded = json.loads(serialize_body_module_v03(module))
    encoded["unchecked"] = True
    with pytest.raises(ValueError, match="malformed IR v0.3 body module"):
        deserialize_body_module_v03(json.dumps(encoded))


def test_body_module_deserializer_rejects_duplicate_json_keys() -> None:
    payload = (
        '{"schema_version":"0.3-body","schema_version":"0.3-body",'
        '"declarations":{},"bodies":[]}'
    )
    with pytest.raises(ValueError, match="duplicate JSON key"):
        deserialize_body_module_v03(payload)


def test_body_module_serializer_refuses_invalid_expression_types() -> None:
    module = _module((IRV03Return(IRV03Literal(True, INT, SPAN), SPAN),))
    with pytest.raises(ValueError, match="cannot serialize invalid IR v0.3 body"):
        serialize_body_module_v03(module)


def test_rejects_constructor_field_type_mismatch() -> None:
    expr = IRV03Constructor(
        ConstructorId(1),
        (IRV03Literal("wrong", STRING, SPAN),),
        AppliedType("Maybe", (INT,)),
        SPAN,
    )
    body = (
        IRV03Binding(SymbolId(1), AppliedType("Maybe", (INT,)), False, expr, SPAN),
        IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
    )
    assert "V3131" in {item.code for item in validate_body_module(_module(body))}


def test_accepts_constructor_with_matching_field_type() -> None:
    expr = IRV03Constructor(
        ConstructorId(1),
        (IRV03Literal(42, INT, SPAN),),
        AppliedType("Maybe", (INT,)),
        SPAN,
    )
    body = (
        IRV03Binding(SymbolId(1), AppliedType("Maybe", (INT,)), False, expr, SPAN),
        IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
    )
    assert validate_body_module(_module(body)) == ()


def test_rejects_function_without_return_on_all_paths() -> None:
    assert "V3139" in {
        item.code for item in validate_body_module(_module(()))
    }


def test_accepts_if_with_return_in_both_branches() -> None:
    body = (
        IRV03If(
            IRV03Literal(True, BOOL, SPAN),
            (IRV03Return(IRV03Literal(1, INT, SPAN), SPAN),),
            (IRV03Return(IRV03Literal(2, INT, SPAN), SPAN),),
            SPAN,
        ),
    )
    assert validate_body_module(_module(body)) == ()


def test_rejects_if_with_one_fallthrough_branch() -> None:
    body = (
        IRV03If(
            IRV03Literal(True, __import__("verity.types", fromlist=["BOOL"]).BOOL, SPAN),
            (IRV03Return(IRV03Literal(1, INT, SPAN), SPAN),),
            (),
            SPAN,
        ),
    )
    assert "V3139" in {
        item.code for item in validate_body_module(_module(body))
    }


def test_rejects_statement_after_return() -> None:
    body = (
        IRV03Return(IRV03Literal(1, INT, SPAN), SPAN),
        IRV03Return(IRV03Literal(2, INT, SPAN), SPAN),
    )
    assert "V3138" in {
        item.code for item in validate_body_module(_module(body))
    }


@pytest.mark.parametrize(
    "module",
    [
        IRV03BodyModule(None, ()),
        IRV03BodyModule(
            _module(()).declarations,
            (IRV03FunctionBody(FunctionId(0), None, ()),),
        ),
        IRV03BodyModule(
            _module(()).declarations,
            (
                IRV03FunctionBody(
                    FunctionId(0), (SymbolId(0),),
                    (IRV03Return(None, SPAN),),
                ),
            ),
        ),
        IRV03BodyModule(
            _module(()).declarations,
            (IRV03FunctionBody(FunctionId(0), (SymbolId(0),), None),),
        ),
    ],
)
def test_malformed_in_memory_body_shapes_fail_closed(module) -> None:
    diagnostics = validate_body_module(module)
    assert diagnostics
    assert diagnostics[0].code == "V3199"
    assert "malformed IR v0.3 body structure" in diagnostics[0].message


@pytest.mark.parametrize(
    ("binder_type", "expected_codes"),
    [
        (STRING, set()),
        (INT, {"V3126", "V3135"}),
    ],
)
def test_generic_adt_pattern_binders_use_instantiated_field_types(
    binder_type, expected_codes
) -> None:
    from verity.types import TypeVariable

    box_type = AppliedType("Box", (STRING,))
    declarations = IRModuleV03(
        "generic_adt",
        (TypeConstructorInfo("Box", 1, ("T",)),),
        (
            IRConstructorHeaderV03(
                ConstructorId(0), "Wrap", "Box", (TypeVariable("T"),), SPAN
            ),
        ),
        (
            IRFunctionHeaderV03(
                FunctionId(0), "unwrap", (), (box_type,), STRING,
                frozenset(), SPAN,
            ),
        ),
    )
    match = IRV03Match(
        IRV03Variable(SymbolId(0), box_type, SPAN),
        (
            IRV03MatchCase(
                IRV03ConstructorPattern(
                    ConstructorId(0), ((SymbolId(1), binder_type),), SPAN
                ),
                (
                    IRV03Return(
                        IRV03Variable(SymbolId(1), binder_type, SPAN), SPAN
                    ),
                ),
                SPAN,
            ),
        ),
        SPAN,
    )
    module = IRV03BodyModule(
        declarations,
        (
            IRV03FunctionBody(
                FunctionId(0), (SymbolId(0),), (match,)
            ),
        ),
    )
    assert {item.code for item in validate_body_module(module)} == expected_codes


@pytest.mark.parametrize(
    ("call_effects", "expected_code"),
    [
        (frozenset(), "V3111"),
        (frozenset({"IO"}), "V3112"),
    ],
)
def test_nested_call_effects_must_match_and_fit_enclosing_function(
    call_effects, expected_code
) -> None:
    from verity.ir_v03_body import IRV03Call

    callee = IRFunctionHeaderV03(
        FunctionId(0), "read_value", (), (INT,), INT,
        frozenset({"IO"}), SPAN,
    )
    caller = IRFunctionHeaderV03(
        FunctionId(1), "caller", (), (INT,), INT,
        frozenset(), SPAN,
    )
    declarations = IRModuleV03("effects", (), (), (callee, caller))
    call = IRV03Call(
        FunctionId(0), (), (IRV03Variable(SymbolId(1), INT, SPAN),),
        INT, call_effects, SPAN,
    )
    nested = IRV03If(
        IRV03Literal(True, BOOL, SPAN),
        (IRV03Return(call, SPAN),),
        (IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),),
        SPAN,
    )
    module = IRV03BodyModule(
        declarations,
        (
            IRV03FunctionBody(
                FunctionId(0), (SymbolId(0),),
                (IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),),
            ),
            IRV03FunctionBody(
                FunctionId(1), (SymbolId(1),), (nested,)
            ),
        ),
    )
    assert expected_code in {
        item.code for item in validate_body_module(module)
    }


def test_nested_exhaustive_match_counts_as_returning_control_flow() -> None:
    from verity.ir_v03_body import IRV03WildcardPattern

    nested_match = IRV03Match(
        IRV03Variable(SymbolId(0), INT, SPAN),
        (
            IRV03MatchCase(
                IRV03WildcardPattern(SPAN),
                (IRV03Return(IRV03Literal(7, INT, SPAN), SPAN),),
                SPAN,
            ),
        ),
        SPAN,
    )
    body = (
        IRV03If(
            IRV03Literal(True, BOOL, SPAN),
            (nested_match,),
            (IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),),
            SPAN,
        ),
    )
    assert validate_body_module(_module(body)) == ()


def test_non_exhaustive_nested_match_does_not_prove_return_coverage() -> None:
    from verity.ir_v03_body import IRV03ConstructorPattern

    # A constructor pattern over a primitive subject cannot establish exhaustive
    # coverage, even if its only branch returns.
    nested_match = IRV03Match(
        IRV03Variable(SymbolId(0), INT, SPAN),
        (
            IRV03MatchCase(
                IRV03ConstructorPattern(ConstructorId(0), (), SPAN),
                (IRV03Return(IRV03Literal(7, INT, SPAN), SPAN),),
                SPAN,
            ),
        ),
        SPAN,
    )
    codes = {item.code for item in validate_body_module(_module((nested_match,)))}
    assert "V3139" in codes



def test_validates_and_round_trips_unary_and_binary_expressions() -> None:
    expression = IRV03Binary(
        "+",
        IRV03Unary("-", IRV03Variable(SymbolId(0), INT, SPAN), INT, SPAN),
        IRV03Literal(2, INT, SPAN),
        INT,
        SPAN,
    )
    module = _module((IRV03Return(expression, SPAN),))
    assert validate_body_module(module) == ()
    assert deserialize_body_module_v03(serialize_body_module_v03(module)) == module


def test_rejects_invalid_operator_and_operand_types() -> None:
    invalid = IRV03Binary(
        "+",
        IRV03Literal(True, BOOL, SPAN),
        IRV03Literal(2, INT, SPAN),
        INT,
        SPAN,
    )
    module = _module((IRV03Return(invalid, SPAN),))
    codes = {item.code for item in validate_body_module(module)}
    assert "V3144" in codes

    unsupported = IRV03Unary(
        "bitwise-not",
        IRV03Literal(1, INT, SPAN),
        INT,
        SPAN,
    )
    module = _module((IRV03Return(unsupported, SPAN),))
    assert "V3140" in {item.code for item in validate_body_module(module)}



def test_comparison_expression_checks_operand_types_and_round_trips() -> None:
    expression = IRV03Compare(
        ">",
        IRV03Variable(SymbolId(0), INT, SPAN),
        IRV03Literal(0, INT, SPAN),
        SPAN,
    )
    module = _module((IRV03Return(expression, SPAN),), parameter_type=INT)
    from dataclasses import replace

    function = replace(module.declarations.functions[0], result_type=BOOL)
    declarations = replace(module.declarations, functions=(function,))
    module = replace(module, declarations=declarations)
    assert validate_body_module(module) == ()
    assert deserialize_body_module_v03(serialize_body_module_v03(module)) == module

    invalid = IRV03Compare(
        "<",
        IRV03Literal(True, BOOL, SPAN),
        IRV03Literal(False, BOOL, SPAN),
        SPAN,
    )
    codes = {
        item.code
        for item in validate_body_module(
            _module((IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
                     IRV03Binding(SymbolId(1), BOOL, False, invalid, SPAN),
                     IRV03Return(IRV03Literal(0, INT, SPAN), SPAN)))
        )
    }
    assert "V3149" in codes



def test_validates_mutable_assignment_and_round_trips() -> None:
    from verity.ir_v03_body import deserialize_body_module_v03, serialize_body_module_v03

    assignment = IRV03Assign(
        SymbolId(1), IRV03Literal(7, INT, SPAN), SPAN
    )
    module = _module((
        IRV03Binding(
            SymbolId(1), INT, True,
            IRV03Variable(SymbolId(0), INT, SPAN), SPAN,
        ),
        assignment,
        IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN),
    ))
    assert validate_body_module(module) == ()
    assert deserialize_body_module_v03(serialize_body_module_v03(module)) == module


def test_rejects_assignment_to_immutable_ir_binding() -> None:
    module = _module((
        IRV03Binding(
            SymbolId(1), INT, False,
            IRV03Variable(SymbolId(0), INT, SPAN), SPAN,
        ),
        IRV03Assign(SymbolId(1), IRV03Literal(2, INT, SPAN), SPAN),
        IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN),
    ))
    assert "V3151" in {item.code for item in validate_body_module(module)}


def test_rejects_assignment_to_unknown_symbol() -> None:
    module = _module((
        IRV03Assign(SymbolId(99), IRV03Literal(2, INT, SPAN), SPAN),
        IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
    ))
    assert "V3150" in {item.code for item in validate_body_module(module)}


def test_rejects_assignment_value_type_mismatch() -> None:
    module = _module((
        IRV03Binding(
            SymbolId(1), INT, True,
            IRV03Variable(SymbolId(0), INT, SPAN), SPAN,
        ),
        IRV03Assign(SymbolId(1), IRV03Literal("wrong", STRING, SPAN), SPAN),
        IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN),
    ))
    assert "V3152" in {item.code for item in validate_body_module(module)}



def test_validates_loop_condition_invariants_and_round_trips() -> None:
    from verity.ir_v03_body import deserialize_body_module_v03, serialize_body_module_v03

    loop = IRV03While(
        IRV03Compare(
            ">", IRV03Variable(SymbolId(1), INT, SPAN),
            IRV03Literal(0, INT, SPAN), SPAN,
        ),
        (IRV03Compare(
            ">=", IRV03Variable(SymbolId(1), INT, SPAN),
            IRV03Literal(0, INT, SPAN), SPAN,
        ),),
        (IRV03Assign(
            SymbolId(1),
            IRV03Binary(
                "-", IRV03Variable(SymbolId(1), INT, SPAN),
                IRV03Literal(1, INT, SPAN), INT, SPAN,
            ), SPAN,
        ),),
        SPAN,
    )
    module = _module((
        IRV03Binding(
            SymbolId(1), INT, True,
            IRV03Variable(SymbolId(0), INT, SPAN), SPAN,
        ),
        loop,
        IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN),
    ))
    assert validate_body_module(module) == ()
    assert deserialize_body_module_v03(serialize_body_module_v03(module)) == module


def test_rejects_non_boolean_loop_condition_and_invariant() -> None:
    loop = IRV03While(
        IRV03Literal(1, INT, SPAN),
        (IRV03Literal(0, INT, SPAN),),
        (),
        SPAN,
    )
    module = _module((
        loop,
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    ))
    codes = {item.code for item in validate_body_module(module)}
    assert {"V3153", "V3154"} <= codes



def test_validates_assertion_condition_and_round_trips() -> None:
    from verity.ir_v03_body import deserialize_body_module_v03, serialize_body_module_v03

    module = _module((
        IRV03Assert(
            IRV03Compare(
                ">", IRV03Variable(SymbolId(0), INT, SPAN),
                IRV03Literal(0, INT, SPAN), SPAN,
            ),
            SPAN,
        ),
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    ))
    assert validate_body_module(module) == ()
    assert deserialize_body_module_v03(serialize_body_module_v03(module)) == module


def test_rejects_non_boolean_assertion_condition() -> None:
    module = _module((
        IRV03Assert(IRV03Literal(1, INT, SPAN), SPAN),
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    ))
    assert "V3155" in {item.code for item in validate_body_module(module)}



def test_validates_and_round_trips_pure_contracts() -> None:
    from verity.ir_v03_body import deserialize_body_module_v03, serialize_body_module_v03

    base = _module((IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),))
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        base.bodies[0].body,
        (IRV03Compare(
            ">", IRV03Variable(SymbolId(0), INT, SPAN),
            IRV03Literal(0, INT, SPAN), SPAN,
        ),),
        (IRV03Compare(
            ">", IRV03Variable(SymbolId(1), INT, SPAN),
            IRV03Variable(SymbolId(0), INT, SPAN), SPAN,
        ),),
        SymbolId(1),
    )
    module = IRV03BodyModule(base.declarations, (body,))
    assert validate_body_module(module) == ()
    assert deserialize_body_module_v03(serialize_body_module_v03(module)) == module


def test_rejects_non_boolean_contracts_and_missing_result_identity() -> None:
    base = _module((IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),))
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        base.bodies[0].body,
        (IRV03Literal(1, INT, SPAN),),
        (IRV03Literal(True, BOOL, SPAN),),
        None,
    )
    codes = {item.code for item in validate_body_module(
        IRV03BodyModule(base.declarations, (body,))
    )}
    assert {"V3157", "V3158"} <= codes



def test_rejects_ownership_operations_in_contract_predicates() -> None:
    module = _module(
        (IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),),
        parameter_type=BOOL,
    )
    body = module.bodies[0]
    impure = IRV03FunctionBody(
        body.function_id,
        body.parameter_symbols,
        body.body,
        requires=(IRV03Move(SymbolId(0), BOOL, SPAN),),
    )
    malformed = IRV03BodyModule(module.declarations, (impure,))
    assert "V3159" in {item.code for item in validate_body_module(malformed)}


def test_rejects_ownership_operations_in_refinement_predicates() -> None:
    refined = RefinementType(INT, "value > 0")
    module = _module(
        (
            IRV03Binding(
                SymbolId(1),
                refined,
                False,
                IRV03RefinementCheck(
                    IRV03Literal(1, INT, SPAN),
                    IRV03Move(SymbolId(0), BOOL, SPAN),
                    SymbolId(2),
                    refined,
                    SPAN,
                ),
                SPAN,
            ),
            IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
        ),
        parameter_type=BOOL,
    )
    assert "V3165" in {item.code for item in validate_body_module(module)}



def test_validates_move_use_after_move_and_mutable_reinitialization() -> None:
    moved = _module(
        (
            IRV03Binding(
                SymbolId(1), INT, False,
                IRV03Move(SymbolId(0), INT, SPAN), SPAN,
            ),
            IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
        )
    )
    assert "V3170" in {item.code for item in validate_body_module(moved)}

    reinitialized = _module(
        (
            IRV03Binding(
                SymbolId(1), INT, False,
                IRV03Move(SymbolId(0), INT, SPAN), SPAN,
            ),
            IRV03Assign(SymbolId(0), IRV03Literal(9, INT, SPAN), SPAN),
            IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
        )
    )
    mutable_module = IRV03BodyModule(
        reinitialized.declarations,
        (
            IRV03FunctionBody(
                FunctionId(0), (SymbolId(0),),
                (
                    IRV03Binding(
                        SymbolId(9), INT, True,
                        IRV03Literal(1, INT, SPAN), SPAN,
                    ),
                    IRV03Binding(
                        SymbolId(1), INT, False,
                        IRV03Move(SymbolId(9), INT, SPAN), SPAN,
                    ),
                    IRV03Assign(SymbolId(9), IRV03Literal(9, INT, SPAN), SPAN),
                    IRV03Return(IRV03Variable(SymbolId(9), INT, SPAN), SPAN),
                ),
            ),
        ),
    )
    assert validate_body_module(mutable_module) == ()


def test_validates_shared_and_exclusive_borrow_lifetimes() -> None:
    borrow_type = AppliedType("Borrow", (INT,))
    shared = _module(
        (
            IRV03Binding(
                SymbolId(1), borrow_type, False,
                IRV03Borrow(SymbolId(0), False, borrow_type, SPAN), SPAN,
            ),
            IRV03Binding(
                SymbolId(2), borrow_type, False,
                IRV03Borrow(SymbolId(0), False, borrow_type, SPAN), SPAN,
            ),
            IRV03Release(SymbolId(1), SPAN),
            IRV03Release(SymbolId(2), SPAN),
            IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
        )
    )
    assert validate_body_module(shared) == ()
    assert deserialize_body_module_v03(serialize_body_module_v03(shared)) == shared

    exclusive_conflict = _module(
        (
            IRV03Binding(
                SymbolId(1), borrow_type, False,
                IRV03Borrow(SymbolId(0), True, borrow_type, SPAN), SPAN,
            ),
            IRV03Binding(
                SymbolId(2), borrow_type, False,
                IRV03Borrow(SymbolId(0), False, borrow_type, SPAN), SPAN,
            ),
            IRV03Release(SymbolId(1), SPAN),
            IRV03Release(SymbolId(2), SPAN),
            IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
        )
    )
    assert "V3184" in {
        item.code for item in validate_body_module(exclusive_conflict)
    }


def test_rejects_owner_access_and_move_while_mutably_borrowed() -> None:
    borrow_type = AppliedType("Borrow", (INT,))
    owner_access = _module(
        (
            IRV03Binding(
                SymbolId(1), borrow_type, False,
                IRV03Borrow(SymbolId(0), True, borrow_type, SPAN), SPAN,
            ),
            IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
        )
    )
    assert "V3176" in {item.code for item in validate_body_module(owner_access)}

    move_while_borrowed = _module(
        (
            IRV03Binding(
                SymbolId(1), borrow_type, False,
                IRV03Borrow(SymbolId(0), True, borrow_type, SPAN), SPAN,
            ),
            IRV03Binding(
                SymbolId(2), INT, False,
                IRV03Move(SymbolId(0), INT, SPAN), SPAN,
            ),
            IRV03Release(SymbolId(1), SPAN),
            IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
        )
    )
    assert "V3180" in {
        item.code for item in validate_body_module(move_while_borrowed)
    }


def test_requires_correct_ownership_phi_after_branch_dependent_moves() -> None:
    declarations = IRModuleV03(
        "ownership_phi",
        (),
        (),
        (
            IRFunctionHeaderV03(
                FunctionId(0), "choose", (), (BOOL, INT, INT), INT,
                frozenset(), SPAN,
            ),
        ),
    )
    condition = IRV03Variable(SymbolId(0), BOOL, SPAN)
    branch = IRV03If(
        condition,
        (
            IRV03Binding(
                SymbolId(3), INT, False,
                IRV03Move(SymbolId(1), INT, SPAN), SPAN,
            ),
        ),
        (
            IRV03Binding(
                SymbolId(4), INT, False,
                IRV03Move(SymbolId(2), INT, SPAN), SPAN,
            ),
        ),
        SPAN,
    )
    valid_phi = IRV03OwnershipPhi(
        condition,
        (SymbolId(1),),
        (SymbolId(2),),
        (SymbolId(1), SymbolId(2)),
        SPAN,
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0), SymbolId(1), SymbolId(2)),
        (branch, valid_phi, IRV03Return(IRV03Literal(0, INT, SPAN), SPAN)),
    )
    valid_module = IRV03BodyModule(declarations, (body,))
    assert validate_body_module(valid_module) == ()
    assert deserialize_body_module_v03(serialize_body_module_v03(valid_module)) == valid_module

    invalid_phi = IRV03OwnershipPhi(
        condition,
        (SymbolId(1),),
        (SymbolId(2),),
        (SymbolId(1),),
        SPAN,
    )
    malformed = IRV03BodyModule(
        declarations,
        (
            IRV03FunctionBody(
                FunctionId(0),
                (SymbolId(0), SymbolId(1), SymbolId(2)),
                (branch, invalid_phi, IRV03Return(IRV03Literal(0, INT, SPAN), SPAN)),
            ),
        ),
    )
    assert "V3197" in {item.code for item in validate_body_module(malformed)}



def test_comparisons_accept_refined_values_with_matching_base_types() -> None:
    refined = RefinementType(INT, "value > 0")
    module = _module(
        (
            IRV03Assert(
                IRV03Compare(
                    ">",
                    IRV03Variable(SymbolId(0), refined, SPAN),
                    IRV03Literal(0, INT, SPAN),
                    SPAN,
                ),
                SPAN,
            ),
            IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
        ),
        parameter_type=refined,
    )
    assert validate_body_module(module) == ()



def test_borrow_handles_cannot_be_copied_into_other_values() -> None:
    borrow_type = AppliedType("Borrow", (INT,))
    module = _module(
        (
            IRV03Binding(
                SymbolId(1), borrow_type, False,
                IRV03Borrow(SymbolId(0), False, borrow_type, SPAN), SPAN,
            ),
            IRV03Binding(
                SymbolId(2), borrow_type, False,
                IRV03Variable(SymbolId(1), borrow_type, SPAN), SPAN,
            ),
            IRV03Release(SymbolId(1), SPAN),
            IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
        )
    )
    assert "V3186" in {item.code for item in validate_body_module(module)}



def test_borrow_handles_cannot_escape_inside_constructed_adts() -> None:
    borrow_type = AppliedType("Borrow", (INT,))
    box_type = AppliedType("Box", (borrow_type,))
    declarations = IRModuleV03(
        "borrow_escape",
        (TypeConstructorInfo("Box", 1, ("T",)),),
        (
            IRConstructorHeaderV03(
                ConstructorId(0), "Wrap", "Box", (borrow_type,), SPAN,
            ),
        ),
        (
            IRFunctionHeaderV03(
                FunctionId(0), "leak", (), (INT,), box_type,
                frozenset(), SPAN,
            ),
        ),
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (
            IRV03Binding(
                SymbolId(1), borrow_type, False,
                IRV03Borrow(SymbolId(0), False, borrow_type, SPAN), SPAN,
            ),
            IRV03Return(
                IRV03Constructor(
                    ConstructorId(0),
                    (IRV03Variable(SymbolId(1), borrow_type, SPAN),),
                    box_type,
                    SPAN,
                ),
                SPAN,
            ),
        ),
    )
    codes = {
        item.code
        for item in validate_body_module(IRV03BodyModule(declarations, (body,)))
    }
    assert "V3186" in codes
    assert "V3191" in codes



def test_validates_borrow_state_at_conditional_and_loop_joins() -> None:
    borrow_type = AppliedType("Borrow", (INT,))
    declarations = IRModuleV03(
        "borrow_flow",
        (),
        (),
        (
            IRFunctionHeaderV03(
                FunctionId(0), "check", (), (BOOL, INT), INT,
                frozenset(), SPAN,
            ),
        ),
    )
    condition = IRV03Variable(SymbolId(0), BOOL, SPAN)
    branch_borrow = IRV03Binding(
        SymbolId(2), borrow_type, False,
        IRV03Borrow(SymbolId(1), False, borrow_type, SPAN), SPAN,
    )
    divergent_if = IRV03If(condition, (branch_borrow,), (), SPAN)
    if_body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0), SymbolId(1)),
        (divergent_if, IRV03Return(IRV03Literal(0, INT, SPAN), SPAN)),
    )
    if_codes = {
        item.code
        for item in validate_body_module(IRV03BodyModule(declarations, (if_body,)))
    }
    assert "V3193" in if_codes

    loop_borrow = IRV03Binding(
        SymbolId(3), borrow_type, False,
        IRV03Borrow(SymbolId(1), False, borrow_type, SPAN), SPAN,
    )
    loop = IRV03While(condition, (), (loop_borrow,), SPAN)
    loop_body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0), SymbolId(1)),
        (loop, IRV03Return(IRV03Literal(0, INT, SPAN), SPAN)),
    )
    loop_codes = {
        item.code
        for item in validate_body_module(IRV03BodyModule(declarations, (loop_body,)))
    }
    assert "V3194" in loop_codes


def test_accepts_branch_local_borrows_released_before_join() -> None:
    borrow_type = AppliedType("Borrow", (INT,))
    declarations = IRModuleV03(
        "borrow_branch_release",
        (),
        (),
        (
            IRFunctionHeaderV03(
                FunctionId(0), "check", (), (BOOL, INT), INT,
                frozenset(), SPAN,
            ),
        ),
    )
    condition = IRV03Variable(SymbolId(0), BOOL, SPAN)

    def borrow_and_release(symbol: int):
        return (
            IRV03Binding(
                SymbolId(symbol), borrow_type, False,
                IRV03Borrow(SymbolId(1), False, borrow_type, SPAN), SPAN,
            ),
            IRV03Release(SymbolId(symbol), SPAN),
        )

    branch = IRV03If(
        condition,
        borrow_and_release(2),
        borrow_and_release(3),
        SPAN,
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0), SymbolId(1)),
        (branch, IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN)),
    )
    assert validate_body_module(IRV03BodyModule(declarations, (body,))) == ()



def test_external_ir_declarations_cannot_have_verity_function_bodies() -> None:
    base = _module((
        IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
    ))
    external = IRFunctionHeaderV03(
        FunctionId(0),
        "__verity_external_0",
        (),
        (INT,),
        INT,
        frozenset(),
        SPAN,
        "math",
        "m",
        "gcd",
        "trusted_interface",
    )
    declarations = IRModuleV03(
        base.declarations.name,
        base.declarations.type_constructors,
        base.declarations.data_constructors,
        (external,),
    )
    malformed = IRV03BodyModule(declarations, base.bodies)
    assert "V3200" in {
        item.code for item in validate_body_module(malformed)
    }
