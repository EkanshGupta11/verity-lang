from __future__ import annotations

from verity.backend_v03 import generate_python_v03
from verity.frontend.ast import SourceSpan
from verity.ir import SymbolId
from verity.ir_v03 import FunctionId, IRFunctionHeaderV03, IRModuleV03
from verity.ir_v03_body import (
    IRV03Assert,
    IRV03Assign,
    IRV03Binary,
    IRV03Binding,
    IRV03BodyModule,
    IRV03Call,
    IRV03Compare,
    IRV03FunctionBody,
    IRV03If,
    IRV03Literal,
    IRV03Return,
    IRV03Variable,
    IRV03While,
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


def test_translation_validator_fails_closed_on_effectful_functions():
    header = IRFunctionHeaderV03(
        FunctionId(0), "identity", (), (INT,), INT, frozenset({"IO"}), SPAN
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),),
    )
    module = IRV03BodyModule(
        IRModuleV03("translation_effects", (), (), (header,)),
        (body,),
    )
    generated = generate_python_v03(module)
    result = validate_generated_python_v03(module, generated.code)

    assert result.status == "UNKNOWN"
    assert result.unsupported


def test_translation_validator_checks_straight_line_bindings_assignments_and_assertions():
    header = IRFunctionHeaderV03(
        FunctionId(0), "increment", (), (INT,), INT, frozenset(), SPAN
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (
            IRV03Binding(
                SymbolId(1), INT, True,
                IRV03Variable(SymbolId(0), INT, SPAN), SPAN,
            ),
            IRV03Assign(
                SymbolId(1),
                IRV03Binary(
                    "+",
                    IRV03Variable(SymbolId(1), INT, SPAN),
                    IRV03Literal(1, INT, SPAN),
                    INT,
                    SPAN,
                ),
                SPAN,
            ),
            IRV03Assert(
                IRV03Compare(
                    ">=",
                    IRV03Variable(SymbolId(1), INT, SPAN),
                    IRV03Literal(1, INT, SPAN),
                    SPAN,
                ),
                SPAN,
            ),
            IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN),
        ),
    )
    module = IRV03BodyModule(
        IRModuleV03("translation_updates", (), (), (header,)),
        (body,),
    )
    generated = generate_python_v03(module)
    result = validate_generated_python_v03(module, generated.code)

    assert result.status == "CHECKED", result.reason
    assert result.checked_functions == ("increment",)



def test_translation_validator_rejects_tampered_cell_assignment_helper():
    module = _module()
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "        if self.shared or self.mutable:\n"
        "            raise RuntimeError('assignment while borrowed')",
        "        if False:\n"
        "            raise RuntimeError('assignment while borrowed')",
        1,
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "read helper" in (result.reason or "")



def test_translation_validator_checks_nested_conditional_control_flow():
    header = IRFunctionHeaderV03(
        FunctionId(0), "identity_after_check", (), (INT,), INT, frozenset(), SPAN
    )
    condition = IRV03Compare(
        ">=", IRV03Variable(SymbolId(0), INT, SPAN),
        IRV03Literal(0, INT, SPAN), SPAN,
    )
    then_assertion = IRV03Assert(condition, SPAN)
    else_assertion = IRV03Assert(
        IRV03Compare(
            "<", IRV03Variable(SymbolId(0), INT, SPAN),
            IRV03Literal(0, INT, SPAN), SPAN,
        ),
        SPAN,
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (
            IRV03If(condition, (then_assertion,), (else_assertion,), SPAN),
            IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
        ),
    )
    module = IRV03BodyModule(
        IRModuleV03("translation_branches", (), (), (header,)),
        (body,),
    )
    generated = generate_python_v03(module)
    result = validate_generated_python_v03(module, generated.code)

    assert result.status == "CHECKED", result.reason


def test_translation_validator_rejects_tampered_conditional_branch():
    header = IRFunctionHeaderV03(
        FunctionId(0), "identity_after_check", (), (INT,), INT, frozenset(), SPAN
    )
    condition = IRV03Compare(
        ">=", IRV03Variable(SymbolId(0), INT, SPAN),
        IRV03Literal(0, INT, SPAN), SPAN,
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (
            IRV03If(
                condition,
                (IRV03Assert(condition, SPAN),),
                (),
                SPAN,
            ),
            IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),
        ),
    )
    module = IRV03BodyModule(
        IRModuleV03("translation_branch_tamper", (), (), (header,)),
        (body,),
    )
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "__verity_symbol_0.get() >= 0",
        "__verity_symbol_0.get() > 0",
        1,
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "does not match" in (result.reason or "")



def test_translation_validator_accepts_verifier_only_contracts():
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03

    source = (
        "module translation_contracts\n\n"
        "fn identity(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 0\n"
        "    return value\n"
    )
    module = lower_ast_v03(parse_ast(source))
    generated = generate_python_v03(module)
    result = validate_generated_python_v03(module, generated.code)

    assert result.status == "CHECKED", result.reason


def test_translation_validator_checks_invariant_loop_translation():
    header = IRFunctionHeaderV03(
        FunctionId(0), "count_down", (), (INT,), INT, frozenset(), SPAN
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (
            IRV03Binding(
                SymbolId(1), INT, True,
                IRV03Variable(SymbolId(0), INT, SPAN), SPAN,
            ),
            IRV03While(
                IRV03Compare(
                    ">", IRV03Variable(SymbolId(1), INT, SPAN),
                    IRV03Literal(0, INT, SPAN), SPAN,
                ),
                (
                    IRV03Compare(
                        ">=", IRV03Variable(SymbolId(1), INT, SPAN),
                        IRV03Literal(0, INT, SPAN), SPAN,
                    ),
                ),
                (
                    IRV03Assign(
                        SymbolId(1),
                        IRV03Binary(
                            "-", IRV03Variable(SymbolId(1), INT, SPAN),
                            IRV03Literal(1, INT, SPAN), INT, SPAN,
                        ),
                        SPAN,
                    ),
                ),
                SPAN,
            ),
            IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN),
        ),
    )
    module = IRV03BodyModule(
        IRModuleV03("translation_loop", (), (), (header,)), (body,)
    )
    generated = generate_python_v03(module)
    result = validate_generated_python_v03(module, generated.code)

    assert result.status == "CHECKED"
    assert result.checked_functions == ("count_down",)


def test_translation_validator_rejects_tampered_loop_invariant_checks():
    header = IRFunctionHeaderV03(
        FunctionId(0), "count_down", (), (INT,), INT, frozenset(), SPAN
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (
            IRV03Binding(
                SymbolId(1), INT, True,
                IRV03Variable(SymbolId(0), INT, SPAN), SPAN,
            ),
            IRV03While(
                IRV03Compare(
                    ">", IRV03Variable(SymbolId(1), INT, SPAN),
                    IRV03Literal(0, INT, SPAN), SPAN,
                ),
                (
                    IRV03Compare(
                        ">=", IRV03Variable(SymbolId(1), INT, SPAN),
                        IRV03Literal(0, INT, SPAN), SPAN,
                    ),
                ),
                (
                    IRV03Assign(
                        SymbolId(1),
                        IRV03Binary(
                            "-", IRV03Variable(SymbolId(1), INT, SPAN),
                            IRV03Literal(1, INT, SPAN), INT, SPAN,
                        ),
                        SPAN,
                    ),
                ),
                SPAN,
            ),
            IRV03Return(IRV03Variable(SymbolId(1), INT, SPAN), SPAN),
        ),
    )
    module = IRV03BodyModule(
        IRModuleV03("translation_loop", (), (), (header,)), (body,)
    )
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "Verity loop invariant failed after iteration",
        "Verity loop invariant silently ignored",
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "does not match" in (result.reason or "")


def test_translation_validator_checks_pure_direct_function_calls():
    helper_header = IRFunctionHeaderV03(
        FunctionId(0), "double_value", (), (INT,), INT, frozenset(), SPAN
    )
    caller_header = IRFunctionHeaderV03(
        FunctionId(1), "call_helper", (), (INT,), INT, frozenset(), SPAN
    )
    helper_body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),),
    )
    caller_body = IRV03FunctionBody(
        FunctionId(1),
        (SymbolId(1),),
        (
            IRV03Binding(
                SymbolId(2), INT, False,
                IRV03Call(
                    FunctionId(0), (),
                    (IRV03Variable(SymbolId(1), INT, SPAN),),
                    INT, frozenset(), SPAN,
                ),
                SPAN,
            ),
            IRV03Return(IRV03Variable(SymbolId(2), INT, SPAN), SPAN),
        ),
    )
    module = IRV03BodyModule(
        IRModuleV03(
            "translation_calls", (), (), (helper_header, caller_header)
        ),
        (helper_body, caller_body),
    )
    generated = generate_python_v03(module)
    result = validate_generated_python_v03(module, generated.code)

    assert result.status == "CHECKED"
    assert result.checked_functions == ("call_helper", "double_value")


def test_translation_validator_rejects_tampered_direct_call_target():
    helper_header = IRFunctionHeaderV03(
        FunctionId(0), "double_value", (), (INT,), INT, frozenset(), SPAN
    )
    caller_header = IRFunctionHeaderV03(
        FunctionId(1), "call_helper", (), (INT,), INT, frozenset(), SPAN
    )
    helper_body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (IRV03Return(IRV03Variable(SymbolId(0), INT, SPAN), SPAN),),
    )
    caller_body = IRV03FunctionBody(
        FunctionId(1),
        (SymbolId(1),),
        (
            IRV03Binding(
                SymbolId(2), INT, False,
                IRV03Call(
                    FunctionId(0), (),
                    (IRV03Variable(SymbolId(1), INT, SPAN),),
                    INT, frozenset(), SPAN,
                ),
                SPAN,
            ),
            IRV03Return(IRV03Variable(SymbolId(2), INT, SPAN), SPAN),
        ),
    )
    module = IRV03BodyModule(
        IRModuleV03(
            "translation_calls", (), (), (helper_header, caller_header)
        ),
        (helper_body, caller_body),
    )
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "double_value(__verity_symbol_1.get())",
        "call_helper(__verity_symbol_1.get())",
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "does not match" in (result.reason or "")


def test_translation_validator_rejects_tampered_borrow_handle_release():
    module = _module()
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "        self.owner._release(self.mutable)",
        "        pass",
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "borrow-handle helper" in (result.reason or "")


def test_translation_validator_rejects_tampered_cell_borrow_accounting():
    module = _module()
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "            self.shared += 1",
        "            self.shared = 0",
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "read helper" in (result.reason or "")


def test_translation_validator_rejects_tampered_refinement_runtime_helper():
    module = _module()
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "    return cell.get()",
        "    return value",
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "runtime structure" in (result.reason or "")


def test_translation_validator_rejects_tampered_adt_runtime_layout():
    module = _module()
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "    constructor_id: int",
        "    constructor_id: str",
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "runtime structure" in (result.reason or "")


def test_translation_validator_rejects_modified_ownership_runtime_class_shell():
    module = _module()
    generated = generate_python_v03(module)
    tampered = generated.code.replace(
        "class _VerityCell:",
        "class _VerityCell(object):",
    )
    result = validate_generated_python_v03(module, tampered)

    assert result.status == "REJECTED"
    assert "runtime structure" in (result.reason or "")
