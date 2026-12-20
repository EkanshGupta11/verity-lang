from dataclasses import dataclass, replace

from verity.frontend.ast import SourceSpan
from verity.frontend.parser import parse_ast
from verity.frontend.semantic import VerityType
from verity.ir import IRBinding, IRLiteral, IRResult, IRReturn, IRUnary, IRVariable, SymbolId
from verity.ir_lowering import lower_ast
from verity.verification.ir_validation import validate_ir


def _module():
    return lower_ast(
        parse_ast(
            """module validation

fn compute(value: Int, enabled: Bool) -> Int:
    requires value >= 0
    ensures result >= 0
    var total: Int = value
    if enabled:
        let total: Int = 4
        assert total > 0
    while total > 0:
        invariant total >= 0
        total = total - 1
    return total
"""
        )
    )


def test_accepts_well_formed_typed_ir() -> None:
    assert validate_ir(_module()) == ()


def test_rejects_reference_to_unknown_symbol_identity() -> None:
    module = _module()
    function = module.functions[0]
    returned = function.body[-1]
    assert isinstance(returned, IRReturn)
    broken_return = replace(
        returned,
        value=replace(returned.value, symbol_id=SymbolId(9999)),
    )
    broken_function = replace(function, body=(*function.body[:-1], broken_return))
    diagnostics = validate_ir(replace(module, functions=(broken_function,)))
    assert any(item.code == "V2005" for item in diagnostics)


def test_rejects_reference_metadata_that_disagrees_with_symbol() -> None:
    module = _module()
    function = module.functions[0]
    returned = function.body[-1]
    assert isinstance(returned, IRReturn)
    broken_return = replace(returned, value=replace(returned.value, name="forged"))
    broken_function = replace(function, body=(*function.body[:-1], broken_return))
    diagnostics = validate_ir(replace(module, functions=(broken_function,)))
    assert any(item.code == "V2006" for item in diagnostics)


def test_rejects_postcondition_result_in_executable_body() -> None:
    module = _module()
    function = module.functions[0]
    returned = function.body[-1]
    assert isinstance(returned, IRReturn)
    broken_return = replace(returned, value=IRResult(function.return_type, returned.span))
    broken_function = replace(function, body=(*function.body[:-1], broken_return))
    diagnostics = validate_ir(replace(module, functions=(broken_function,)))
    assert any(item.code == "V2007" for item in diagnostics)


def test_rejects_unsupported_ir_schema() -> None:
    diagnostics = validate_ir(replace(_module(), schema_version="99.0"))
    assert len(diagnostics) == 1
    assert diagnostics[0].code == "V2030"


def test_rejects_non_visible_branch_local_symbol_outside_branch() -> None:
    module = _module()
    function = module.functions[0]
    branch = function.body[1]
    local_binding = branch.then_body[0]
    assert isinstance(local_binding, IRBinding)
    returned = function.body[-1]
    assert isinstance(returned, IRReturn)
    escaped_reference = replace(
        returned,
        value=IRVariable(
            local_binding.symbol_id,
            local_binding.name,
            local_binding.type,
            returned.value.span,
        ),
    )
    broken_function = replace(function, body=(*function.body[:-1], escaped_reference))
    diagnostics = validate_ir(replace(module, functions=(broken_function,)))
    assert any(item.code == "V2005" for item in diagnostics)


def test_rejects_unreachable_statement_after_return() -> None:
    module = _module()
    function = module.functions[0]
    returned = function.body[-1]
    broken_function = replace(function, body=(returned, returned))
    diagnostics = validate_ir(replace(module, functions=(broken_function,)))
    assert any(item.code == "V2034" for item in diagnostics)


def test_rejects_function_with_missing_return_path() -> None:
    module = _module()
    function = module.functions[0]
    broken_function = replace(function, body=())
    diagnostics = validate_ir(replace(module, functions=(broken_function,)))
    assert any(item.code == "V2035" for item in diagnostics)


def test_verifier_rejects_non_boolean_precondition() -> None:
    module = _module()
    function = module.functions[0]
    broken = replace(
        function,
        requires=(IRLiteral(1, VerityType.INT, function.span),),
    )
    diagnostics = validate_ir(replace(module, functions=(broken,)))
    assert any(item.code == "V2032" for item in diagnostics)


def test_verifier_rejects_non_boolean_postcondition() -> None:
    module = _module()
    function = module.functions[0]
    broken = replace(
        function,
        ensures=(IRLiteral(1, VerityType.INT, function.span),),
    )
    diagnostics = validate_ir(replace(module, functions=(broken,)))
    assert any(item.code == "V2033" for item in diagnostics)


def test_verifier_rejects_result_placeholder_in_precondition() -> None:
    module = _module()
    function = module.functions[0]
    broken = replace(
        function,
        requires=(IRResult(function.return_type, function.span),),
    )
    diagnostics = validate_ir(replace(module, functions=(broken,)))
    assert any(item.code == "V2007" for item in diagnostics)



@dataclass(frozen=True, slots=True)
class _UnsupportedEffectExpression:
    span: SourceSpan


def test_verifier_rejects_unsupported_or_effectful_precondition_nodes() -> None:
    module = _module()
    function = module.functions[0]
    unsupported = _UnsupportedEffectExpression(function.span)
    broken = replace(function, requires=(unsupported,))
    diagnostics = validate_ir(replace(module, functions=(broken,)))
    codes = {item.code for item in diagnostics}
    assert "V2018" in codes
    assert "V2036" in codes


def test_verifier_rejects_unsupported_nested_postcondition_nodes() -> None:
    module = _module()
    function = module.functions[0]
    unsupported = _UnsupportedEffectExpression(function.span)
    nested = IRUnary("-", unsupported, VerityType.INT, function.span)
    broken = replace(function, ensures=(nested,))
    diagnostics = validate_ir(replace(module, functions=(broken,)))
    codes = {item.code for item in diagnostics}
    assert "V2018" in codes
    assert "V2037" in codes
