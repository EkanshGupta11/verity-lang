from __future__ import annotations

from dataclasses import replace

import pytest

from verity.frontend.ast import SourceSpan
from verity.ir import SymbolId
from verity.ir_v03 import FunctionId, IRFunctionHeaderV03, IRModuleV03
from verity.ir_v03_body import (
    IRV03BodyModule,
    IRV03Call,
    IRV03Compare,
    IRV03FunctionBody,
    IRV03Literal,
    IRV03Move,
    IRV03Return,
    IRV03Variable,
)
from verity.types import PrimitiveType
from verity.verification.call_contracts_v03 import (
    instantiate_pure_call_contract_v03,
)

SPAN = SourceSpan(1, 1, 1, 1, 0, 0)
INT = PrimitiveType("Int")


def _module() -> tuple[IRV03BodyModule, SymbolId]:
    parameter = SymbolId(1)
    result = SymbolId(2)
    header = IRFunctionHeaderV03(
        FunctionId(10), "positive_identity", (), (INT,), INT, frozenset(), SPAN
    )
    declarations = IRModuleV03("contracts", (), (), (header,))
    body = IRV03FunctionBody(
        header.function_id,
        (parameter,),
        (
            IRV03Return(
                IRV03Variable(parameter, INT, SPAN),
                SPAN,
            ),
        ),
        requires=(
            IRV03Compare(
                ">", IRV03Variable(parameter, INT, SPAN),
                IRV03Literal(0, INT, SPAN), SPAN
            ),
        ),
        ensures=(
            IRV03Compare(
                ">", IRV03Variable(result, INT, SPAN),
                IRV03Literal(0, INT, SPAN), SPAN
            ),
        ),
        result_symbol=result,
    )
    return IRV03BodyModule(declarations, (body,)), parameter


def test_instantiates_pre_and_postconditions_by_symbol_identity() -> None:
    module, _ = _module()
    argument = IRV03Literal(7, INT, SPAN)
    call = IRV03Call(
        FunctionId(10), (), (argument,), INT, frozenset(), SPAN
    )

    contract = instantiate_pure_call_contract_v03(module, call)

    assert len(contract.requires) == 1
    assert isinstance(contract.requires[0], IRV03Compare)
    assert contract.requires[0].left == argument
    assert len(contract.ensures) == 1
    assert isinstance(contract.ensures[0], IRV03Compare)
    assert contract.ensures[0].left == call


def test_rejects_mismatched_call_effect_metadata() -> None:
    module, _ = _module()
    call = IRV03Call(
        FunctionId(10), (), (IRV03Literal(7, INT, SPAN),),
        INT, frozenset({"IO"}), SPAN
    )

    with pytest.raises(ValueError, match="effect metadata"):
        instantiate_pure_call_contract_v03(module, call)


def test_rejects_call_signature_mismatch() -> None:
    module, _ = _module()
    call = IRV03Call(
        FunctionId(10), (), (), INT, frozenset(), SPAN
    )

    with pytest.raises(ValueError, match="argument count"):
        instantiate_pure_call_contract_v03(module, call)


def test_rejects_contract_expression_outside_supported_fragment() -> None:
    module, _ = _module()
    header = module.declarations.functions[0]
    body = module.bodies[0]
    unsupported_move = IRV03Move(SymbolId(1), INT, SPAN)
    changed_body = replace(
        body,
        requires=(IRV03Compare(">", unsupported_move, IRV03Literal(0, INT, SPAN), SPAN),),
    )
    changed_module = replace(module, bodies=(changed_body,))
    call = IRV03Call(
        header.function_id, (), (IRV03Literal(7, INT, SPAN),),
        INT, frozenset(), SPAN
    )

    with pytest.raises(ValueError, match="unsupported expression"):
        instantiate_pure_call_contract_v03(changed_module, call)


def test_rejects_call_argument_type_mismatch() -> None:
    module, _ = _module()
    call = IRV03Call(
        FunctionId(10),
        (),
        (IRV03Literal(True, PrimitiveType("Bool"), SPAN),),
        INT,
        frozenset(),
        SPAN,
    )

    with pytest.raises(ValueError, match="argument 0"):
        instantiate_pure_call_contract_v03(module, call)
