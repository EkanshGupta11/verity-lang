from __future__ import annotations

import pytest

from verity.frontend.ast import SourceSpan
from verity.ir import SymbolId
from verity.ir_v03 import FunctionId, IRFunctionHeaderV03, IRModuleV03
from verity.ir_v03_body import (
    IRV03Assert,
    IRV03Binding,
    IRV03BodyModule,
    IRV03FunctionBody,
    IRV03Compare,
    IRV03If,
    IRV03Literal,
    IRV03Move,
    IRV03OwnershipPhi,
    IRV03Return,
    IRV03Variable,
)
from verity.types import BOOL, INT
from verity.verification.ownership_extractor import (
    UnsupportedOwnershipIR,
    extract_and_seal_ownership_trace,
    extract_function_ownership_trace,
)
from verity.verification.ownership_proof import check_sealed_ownership_trace

SPAN = SourceSpan(1, 1, 1, 2, 0, 1)


def _module(body):
    declarations = IRModuleV03(
        "ownership",
        (),
        (),
        (
            IRFunctionHeaderV03(
                FunctionId(4), "consume", (), (INT,), INT, frozenset(), SPAN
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
        "then": [{"kind": "read", "symbol": 10}],
        "else": [{"kind": "read", "symbol": 10}],
        "then_moved": [],
        "else_moved": [],
        "merged_moved": [],
    }
    from verity.verification.ownership_proof import check_ownership_trace

    assert check_ownership_trace(trace)


def test_extractor_keeps_control_flow_moves_unknown():
    module = _module((
        IRV03If(
            IRV03Literal(True, BOOL, SPAN),
            (IRV03Binding(
                SymbolId(11), INT, False,
                IRV03Move(SymbolId(10), INT, SPAN), SPAN,
            ),),
            (),
            SPAN,
        ),
        IRV03OwnershipPhi(
            IRV03Literal(True, BOOL, SPAN),
            (SymbolId(10),),
            (),
            (SymbolId(10),),
            SPAN,
        ),
        IRV03Return(IRV03Literal(0, INT, SPAN), SPAN),
    ))
    with pytest.raises(UnsupportedOwnershipIR, match="structured control-flow moves"):
        extract_function_ownership_trace(module, 4)
