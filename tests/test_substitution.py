import pytest

from verity.frontend.parser import parse_ast
from verity.frontend.semantic import VerityType
from verity.ir import IRAssert, IRBinding, IRBinary, IRIf, IRLiteral, IRResult, IRVariable
from verity.ir_lowering import lower_ast
from verity.verification.substitution import SubstitutionError, substitute_expression


def _module(source: str):
    return lower_ast(parse_ast(source))


def test_substitution_uses_symbol_identity_not_source_spelling() -> None:
    module = _module(
        """module shadowing

fn choose(flag: Bool, value: Int) -> Int:
    var total: Int = value
    if flag:
        let total: Int = 10
        assert total > 0
    return total
"""
    )
    function = module.functions[0]
    outer = function.body[0]
    branch = function.body[1]
    assert isinstance(outer, IRBinding)
    assert isinstance(branch, IRIf)
    inner = branch.then_body[0]
    assertion = branch.then_body[1]
    assert isinstance(inner, IRBinding)
    assert isinstance(assertion, IRAssert)
    reference = assertion.condition.left

    assert outer.name == inner.name == reference.name == "total"
    assert outer.symbol_id != inner.symbol_id

    replacement = IRLiteral(99, VerityType.INT, reference.span)
    rewritten = substitute_expression(reference, {outer.symbol_id: replacement})
    assert rewritten == reference

    rewritten_inner = substitute_expression(reference, {inner.symbol_id: replacement})
    assert rewritten_inner == replacement


def test_substitution_is_simultaneous_not_cascading() -> None:
    module = _module(
        """module simultaneous

fn combine(x: Int, y: Int) -> Int:
    return x + y
"""
    )
    function = module.functions[0]
    returned = function.body[0]
    expression = returned.value
    x, y = function.parameters
    replacement_for_x = IRVariable(y.symbol_id, y.name, y.type, x.span)
    replacement_for_y = IRLiteral(7, VerityType.INT, y.span)

    rewritten = substitute_expression(
        expression,
        {
            x.symbol_id: replacement_for_x,
            y.symbol_id: replacement_for_y,
        },
    )
    assert isinstance(rewritten, IRBinary)
    assert rewritten.left == replacement_for_x
    assert rewritten.right == replacement_for_y


def test_substitution_rejects_type_mismatch() -> None:
    module = _module(
        """module typed

fn identity(value: Int) -> Int:
    return value
"""
    )
    parameter = module.functions[0].parameters[0]
    returned = module.functions[0].body[0]
    replacement = IRLiteral(True, VerityType.BOOL, returned.span)

    with pytest.raises(SubstitutionError, match="expected Int"):
        substitute_expression(returned.value, {parameter.symbol_id: replacement})


def test_result_placeholder_has_separate_substitution_channel() -> None:
    module = _module(
        """module result_value

fn identity(value: Int) -> Int:
    ensures result > 0
    return value
"""
    )
    result = module.functions[0].ensures[0].left
    assert isinstance(result, IRResult)
    replacement = IRLiteral(12, VerityType.INT, result.span)

    assert substitute_expression(result, {}) == result
    assert substitute_expression(result, {}, result_replacement=replacement) == replacement
