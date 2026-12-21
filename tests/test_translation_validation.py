from __future__ import annotations

from verity.backend_v03 import generate_python_v03
from verity.frontend.ast import SourceSpan
from verity.ir import SymbolId
from verity.ir_v03 import FunctionId, IRFunctionHeaderV03, IRModuleV03
from verity.ir_v03_body import (
    IRV03BodyModule,
    IRV03FunctionBody,
    IRV03Literal,
    IRV03Return,
    IRV03Variable,
)
from verity.types import INT
from verity.verification.translation_validation import validate_generated_python_v03

SPAN = SourceSpan(1, 1, 1, 2, 0, 1)


def _module():
    header = IRFunctionHeaderV03(
        FunctionId(0), "identity", (), (INT,), INT, frozenset(), SPAN
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),),
    )
    return IRV03BodyModule(IRModuleV03("translation", (), (), (header,)), (body,))


def test_translation_validator_checks_supported_function_against_independent_ast():
    module = _module()
    generated = generate_python_v03(module)
    result = validate_generated_python_v03(module, generated.code)

    assert result.status == "CHECKED"
    assert result.checked_functions == ("identity",)


def test_translation_validator_rejects_tampered_function_body():
    module = _module()
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "return __verity_symbol_0.get()",
        "return 999",
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "does not match" in (result.reason or "")


def test_translation_validator_rejects_tampered_runtime_read_helper():
    module = _module()
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "return self.value",
        "return 999",
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "read helper" in (result.reason or "")


def test_translation_validator_fails_closed_on_unsupported_contracts():
    module = _module()
    body = module.bodies[0]
    module = IRV03BodyModule(
        module.declarations,
        (IRV03FunctionBody(
            body.function_id,
            body.parameter_symbols,
            body.body,
            requires=(IRV03Literal(True, __import__("verity.types", fromlist=["BOOL"]).BOOL, SPAN),),
        ),),
    )
    generated = generate_python_v03(module)
    result = validate_generated_python_v03(module, generated.code)

    assert result.status == "UNKNOWN"
    assert result.unsupported
