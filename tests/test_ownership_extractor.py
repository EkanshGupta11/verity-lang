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
    IRV03Binding,
    IRV03BodyModule,
    IRV03Compare,
    IRV03ConstructorPattern,
    IRV03FunctionBody,
    IRV03If,
    IRV03Literal,
    IRV03Match,
    IRV03MatchCase,
    IRV03Move,
    IRV03OwnershipPhi,
    IRV03Return,
    IRV03Variable,
    IRV03While,
)
from verity.types import BOOL, INT, AppliedType, TypeConstructorInfo
from verity.verification.ownership_extractor import (
    extract_and_seal_ownership_trace,
    extract_function_ownership_trace,
)
from verity.verification.ownership_proof import check_sealed_ownership_trace

SPAN = SourceSpan(1, 1, 1, 2, 0, 1)


def _module(body, parameter_type=INT):
    declarations = IRModuleV03(
        "ownership",
        (TypeConstructorInfo("Maybe", 1, ("T",)),),
        (
            IRConstructorHeaderV03(ConstructorId(0), "Nothing", "Maybe", (), SPAN),
            IRConstructorHeaderV03(ConstructorId(1), "Just", "Maybe", (INT,), SPAN),
        ),
        (
            IRFunctionHeaderV03(
                FunctionId(4), "consume", (), (parameter_type,), INT, frozenset(), SPAN
            ),
        ),
    )
    return IRV03BodyModule(
        declarations,
        (IRV03FunctionBody(FunctionId(4), (SymbolId(10),), body),),
    )


def test_extractor_reconstructs_reads_and_local_declarations_from_ir():
    module = _module((
        IRV03Binding(
            SymbolId(11), INT, False,
            IRV03Variable(SymbolId(10), INT, SPAN), SPAN,
        ),
        IRV03Return(IRV03Variable(SymbolId(11), INT, SPAN), SPAN),
    ))
    assert extract_function_ownership_trace(module, 4) == [
        {"kind": "declare", "symbol": 10},
        {"kind": "read", "symbol": 10},
        {"kind": "declare", "symbol": 11},
        {"kind": "read", "symbol": 11},
        {"kind": "return"},
    ]


def test_extractor_tracks_move_and_binds_sealed_trace_to_ir():
    module = _module((
        IRV03Binding(
            SymbolId(11), INT, False,
            IRV03Move(SymbolId(10), INT, SPAN), SPAN,
        ),
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    ))
    record = extract_and_seal_ownership_trace(module, 4)
    assert check_sealed_ownership_trace(
        record, expected_ir_sha256=record["ir_sha256"], expected_function_id=4
    )


def test_extractor_reconstructs_branch_events_without_scope_or_move_changes():
    module = _module((
        IRV03If(
            IRV03Literal(True, BOOL, SPAN),
            (IRV03Assert(IRV03Compare(">", IRV03Variable(SymbolId(10), INT, SPAN), IRV03Literal(0, INT, SPAN), SPAN), SPAN),),
            (IRV03Assert(IRV03Compare(">", IRV03Variable(SymbolId(10), INT, SPAN), IRV03Literal(0, INT, SPAN), SPAN), SPAN),),
            SPAN,
        ),
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    ))
    trace = extract_function_ownership_trace(module, 4)
    assert trace[1] == {
        "kind": "branch",
        "then": [{
            "kind": "scope",
            "locals": [],
            "body": [{"kind": "read", "symbol": 10}],
        }],
        "else": [{
            "kind": "scope",
            "locals": [],
            "body": [{"kind": "read", "symbol": 10}],
        }],
        "then_moved": [],
        "else_moved": [],
        "merged_moved": [],
    }
    from verity.verification.ownership_proof import check_ownership_trace

    assert check_ownership_trace(trace)


def test_extractor_preserves_control_flow_before_a_straight_line_move():
    module = _module((
        IRV03If(
            IRV03Literal(True, BOOL, SPAN),
            (),
            (),
            SPAN,
        ),
        IRV03Binding(
            SymbolId(11), INT, False,
            IRV03Move(SymbolId(10), INT, SPAN), SPAN,
        ),
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    ))
    trace = extract_function_ownership_trace(module, 4)
    from verity.verification.ownership_proof import check_ownership_trace

    assert check_ownership_trace(trace)



def test_extractor_tracks_and_closes_branch_local_owners():
    module = _module((
        IRV03If(
            IRV03Literal(True, BOOL, SPAN),
            (IRV03Binding(
                SymbolId(11), INT, False,
                IRV03Variable(SymbolId(10), INT, SPAN), SPAN,
            ),),
            (IRV03Binding(
                SymbolId(12), INT, False,
                IRV03Variable(SymbolId(10), INT, SPAN), SPAN,
            ),),
            SPAN,
        ),
        IRV03Return(IRV03Variable(SymbolId(10), INT, SPAN), SPAN),
    ))
    trace = extract_function_ownership_trace(module, 4)
    from verity.verification.ownership_proof import check_ownership_trace

    assert check_ownership_trace(trace)
    branch = trace[1]
    assert branch["then"][0]["locals"] == [11]
    assert branch["else"][0]["locals"] == [12]



def test_extractor_scopes_match_binders():
    module = _module(
        (
            IRV03Match(
                IRV03Variable(SymbolId(10), AppliedType("Maybe", (INT,)), SPAN),
                (
                    IRV03MatchCase(
                        IRV03ConstructorPattern(ConstructorId(0), (), SPAN),
                        (IRV03Assert(IRV03Literal(True, BOOL, SPAN), SPAN),),
                        SPAN,
                    ),
                    IRV03MatchCase(
                        IRV03ConstructorPattern(
                            ConstructorId(1), ((SymbolId(11), INT),), SPAN
                        ),
                        (IRV03Assert(
                            IRV03Compare(
                                ">", IRV03Variable(SymbolId(11), INT, SPAN),
                                IRV03Literal(0, INT, SPAN), SPAN
                            ), SPAN
                        ),),
                        SPAN,
                    ),
                ),
                SPAN,
            ),
            IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
        ),
        parameter_type=AppliedType("Maybe", (INT,)),
    )
    trace = extract_function_ownership_trace(module, 4)
    from verity.verification.ownership_proof import check_ownership_trace

    assert check_ownership_trace(trace)
    assert trace[2]["cases"][1][0]["locals"] == [11]


def test_extractor_scopes_loop_local_owners():
    module = _module((
        IRV03While(
            IRV03Literal(False, BOOL, SPAN),
            (),
            (IRV03Binding(
                SymbolId(11), INT, False,
                IRV03Variable(SymbolId(10), INT, SPAN), SPAN,
            ),),
            SPAN,
        ),
        IRV03Return(IRV03Variable(SymbolId(10), INT, SPAN), SPAN),
    ))
    trace = extract_function_ownership_trace(module, 4)
    from verity.verification.ownership_proof import check_ownership_trace

    assert check_ownership_trace(trace)
    assert trace[1]["body"][0]["locals"] == [11]



def test_extractor_reconstructs_and_checks_branch_ownership_phi():
    condition = IRV03Literal(True, BOOL, SPAN)
    module = _module((
        IRV03If(
            condition,
            (IRV03Binding(
                SymbolId(11), INT, False,
                IRV03Move(SymbolId(10), INT, SPAN), SPAN,
            ),),
            (),
            SPAN,
        ),
        IRV03OwnershipPhi(
            condition,
            (SymbolId(10),),
            (),
            (SymbolId(10),),
            SPAN,
        ),
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    ))
    trace = extract_function_ownership_trace(module, 4)
    from verity.verification.ownership_proof import check_ownership_trace

    assert trace[1]["then_moved"] == [10]
    assert trace[1]["else_moved"] == []
    assert trace[1]["merged_moved"] == [10]
    assert check_ownership_trace(trace)



def test_extractor_reconstructs_nested_branch_moves_with_nested_phi_records():
    outer_condition = IRV03Literal(True, BOOL, SPAN)
    inner_condition = IRV03Literal(False, BOOL, SPAN)
    nested = IRV03If(
        inner_condition,
        (IRV03Binding(
            SymbolId(11), INT, False,
            IRV03Move(SymbolId(10), INT, SPAN), SPAN,
        ),),
        (),
        SPAN,
    )
    module = _module((
        IRV03If(
            outer_condition,
            (
                nested,
                IRV03OwnershipPhi(
                    inner_condition,
                    (SymbolId(10),),
                    (),
                    (SymbolId(10),),
                    SPAN,
                ),
            ),
            (),
            SPAN,
        ),
        IRV03OwnershipPhi(
            outer_condition,
            (SymbolId(10),),
            (),
            (SymbolId(10),),
            SPAN,
        ),
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    ))
    trace = extract_function_ownership_trace(module, 4)
    from verity.verification.ownership_proof import check_ownership_trace

    assert trace[1]["then_moved"] == [10]
    assert trace[1]["then"][0]["body"][0]["then_moved"] == [10]
    assert check_ownership_trace(trace)



def test_extractor_rejects_forged_nested_ownership_phi_summary():
    outer_condition = IRV03Literal(True, BOOL, SPAN)
    inner_condition = IRV03Literal(False, BOOL, SPAN)
    module = _module((
        IRV03If(
            outer_condition,
            (
                IRV03If(
                    inner_condition,
                    (IRV03Binding(
                        SymbolId(11), INT, False,
                        IRV03Move(SymbolId(10), INT, SPAN), SPAN,
                    ),),
                    (),
                    SPAN,
                ),
                IRV03OwnershipPhi(
                    inner_condition, (SymbolId(10),), (), (), SPAN
                ),
            ),
            (),
            SPAN,
        ),
        IRV03OwnershipPhi(
            outer_condition, (SymbolId(10),), (), (SymbolId(10),), SPAN
        ),
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    ))

    with pytest.raises(ValueError, match="ownership phi"):
        extract_function_ownership_trace(module, 4)



def test_extractor_tracks_move_state_across_match_arm_scopes():
    maybe_type = AppliedType("Maybe", (INT,))
    module = _module(
        (
            IRV03Match(
                IRV03Variable(SymbolId(10), maybe_type, SPAN),
                (
                    IRV03MatchCase(
                        IRV03ConstructorPattern(ConstructorId(0), (), SPAN),
                        (),
                        SPAN,
                    ),
                    IRV03MatchCase(
                        IRV03ConstructorPattern(
                            ConstructorId(1), ((SymbolId(11), INT),), SPAN
                        ),
                        (IRV03Binding(
                            SymbolId(12), maybe_type, False,
                            IRV03Move(SymbolId(10), maybe_type, SPAN), SPAN,
                        ),),
                        SPAN,
                    ),
                ),
                SPAN,
            ),
            IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
        ),
        parameter_type=maybe_type,
    )
    trace = extract_function_ownership_trace(module, 4)
    from verity.verification.ownership_proof import check_ownership_trace

    assert check_ownership_trace(trace)
    assert trace[1]["kind"] == "match"
