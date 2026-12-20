from __future__ import annotations

import json

import pytest

from verity.backend import CodegenError, generate_python, source_map_json
from verity.frontend.ast import SourceSpan
from verity.frontend.parser import parse_ast
from verity.frontend.semantic import VerityType
from verity.ir import IRBinding, IRFunction, IRLiteral, IRModule, IRReturn, IRVariable, SymbolId
from verity.ir_lowering import lower_ast


def _generate(source: str):
    return generate_python(lower_ast(parse_ast(source, filename="backend.vpy")))


def _execute(source: str) -> dict[str, object]:
    generated = _generate(source)
    namespace: dict[str, object] = {}
    exec(compile(generated.code, "<generated>", "exec"), namespace)  # noqa: S102
    return namespace


def test_generates_executable_python_and_runtime_contract_checks() -> None:
    namespace = _execute(
        """module arithmetic

fn increment(value: Int) -> Int:
    requires value >= 0
    ensures result > value
    return value + 1
"""
    )
    function = namespace["increment"]
    assert function(4) == 5
    with pytest.raises(AssertionError, match="precondition"):
        function(-1)


def test_postconditions_are_checked_at_runtime() -> None:
    namespace = _execute(
        """module arithmetic

fn identity(value: Int) -> Int:
    ensures result > value
    return value
"""
    )
    with pytest.raises(AssertionError, match="postcondition"):
        namespace["identity"](4)


def test_generates_control_flow_and_loop_invariant_checks() -> None:
    namespace = _execute(
        """module control

fn countdown(flag: Bool, count: Int) -> Int:
    var total: Int = count
    if flag:
        total = total + 1
    else:
        total = total - 1
    while total > 0:
        invariant total >= 0
        total = total - 1
    return total
"""
    )
    assert namespace["countdown"](True, 2) == 0


def test_loop_invariant_failure_is_not_silently_ignored() -> None:
    namespace = _execute(
        """module control

fn broken(count: Int) -> Int:
    var value: Int = count
    while value > 0:
        invariant value >= 0
        value = value - 2
    return value
"""
    )
    with pytest.raises(AssertionError, match="loop invariant"):
        namespace["broken"](1)


def test_python_keyword_and_reserved_prefix_function_names_do_not_collide() -> None:
    namespace = _execute(
        """module names

fn class() -> Int:
    return 1

fn __verity_fn_636c617373() -> Int:
    return 2
"""
    )
    generated_names = {
        name for name in namespace if name.startswith("__verity_fn_")
    }
    assert len(generated_names) == 2
    assert sorted(namespace[name]() for name in generated_names) == [1, 2]


def test_negative_floor_division_and_modulo_match_python_integer_semantics() -> None:
    namespace = _execute(
        """module arithmetic

fn quotient(value: Int) -> Int:
    return value // 3

fn remainder(value: Int) -> Int:
    return value % 3
"""
    )
    assert namespace["quotient"](-4) == -2
    assert namespace["remainder"](-4) == 2


def test_multiple_returns_each_check_postconditions() -> None:
    namespace = _execute(
        """module branches

fn absolute(value: Int) -> Int:
    ensures result >= 0
    if value < 0:
        return -value
    else:
        return value
"""
    )
    assert namespace["absolute"](-5) == 5
    assert namespace["absolute"](5) == 5


def test_backend_preserves_lexical_shadowing() -> None:
    namespace = _execute(
        """module shadowing

fn choose(flag: Bool, value: Int) -> Int:
    var total: Int = value
    if flag:
        let total: Int = 10
        assert total > 0
    else:
        let total: Int = 20
        assert total > 0
    total = total + 1
    return total
"""
    )
    assert namespace["choose"](True, 4) == 5
    assert namespace["choose"](False, 4) == 5


def test_source_map_and_manifest_are_emitted() -> None:
    generated = _generate(
        """module sample

fn identity(value: Int) -> Int:
    return value
"""
    )
    source_map = json.loads(source_map_json(generated))
    assert source_map
    assert source_map[0]["generated_line"] == 4
    assert generated.manifest["verification_status"] == "UNVERIFIED"
    assert generated.manifest["contract_mode"] == "runtime-checks"
    assert generated.manifest["ir_schema"] == "0.2"


def test_backend_rejects_duplicate_function_symbols_in_malformed_ir() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    function = IRFunction("duplicate", (), VerityType.INT, (), (), (), span)
    malformed = IRModule("sample", (function, function), span)
    with pytest.raises(CodegenError, match="duplicate function names"):
        generate_python(malformed)


def test_backend_rejects_unknown_ir_nodes() -> None:
    class Unknown:
        pass

    span = SourceSpan(1, 1, 1, 1, 0, 0)
    malformed = IRModule(
        "sample",
        (
            IRFunction(
                "broken",
                (),
                VerityType.INT,
                (),
                (),
                (IRReturn(Unknown(), span),),
                span,
            ),
        ),
        span,
    )
    with pytest.raises(CodegenError, match="unsupported IR expression"):
        generate_python(malformed)


def test_backend_rejects_malformed_module_metadata() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    malformed = IRModule("sample\\nraise RuntimeError('injected')", (), span)
    with pytest.raises(CodegenError, match="invalid Verity module name"):
        generate_python(malformed)


def test_backend_rejects_unknown_ir_schema_version() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    malformed = IRModule("sample", (), span, schema_version="0.1")
    with pytest.raises(CodegenError, match="unsupported IR schema"):
        generate_python(malformed)


def test_backend_rejects_duplicate_symbol_identities() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    shared = SymbolId(7)
    function = IRFunction(
        "broken",
        (),
        VerityType.INT,
        (),
        (),
        (
            # Two declarations cannot own the same identity.
            IRBinding(
                shared, "left", VerityType.INT, False,
                IRLiteral(1, VerityType.INT, span), span,
            ),
            IRBinding(
                shared, "right", VerityType.INT, False,
                IRLiteral(2, VerityType.INT, span), span,
            ),
            IRReturn(IRLiteral(0, VerityType.INT, span), span),
        ),
        span,
    )
    with pytest.raises(CodegenError, match="duplicate symbol identity"):
        generate_python(IRModule("sample", (function,), span))


def test_backend_rejects_variable_reference_to_unknown_identity() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    function = IRFunction(
        "broken",
        (),
        VerityType.INT,
        (),
        (),
        (IRReturn(IRVariable(SymbolId(99), "missing", VerityType.INT, span), span),),
        span,
    )
    with pytest.raises(CodegenError, match="undeclared symbol identity"):
        generate_python(IRModule("sample", (function,), span))



def test_backend_rejects_symbol_identity_reuse_across_functions() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    shared = SymbolId(4)
    first = IRFunction(
        "first",
        (),
        VerityType.INT,
        (),
        (),
        (
            IRBinding(shared, "value", VerityType.INT, False, IRLiteral(1, VerityType.INT, span), span),
            IRReturn(IRLiteral(1, VerityType.INT, span), span),
        ),
        span,
    )
    second = IRFunction(
        "second",
        (),
        VerityType.INT,
        (),
        (),
        (
            IRBinding(shared, "other", VerityType.INT, False, IRLiteral(2, VerityType.INT, span), span),
            IRReturn(IRLiteral(2, VerityType.INT, span), span),
        ),
        span,
    )
    with pytest.raises(CodegenError, match="unique across the module"):
        generate_python(IRModule("sample", (first, second), span))



def test_postcondition_result_does_not_alias_parameter_named_result() -> None:
    namespace = _execute(
        """module result_binding

fn identity(result: Int) -> Int:
    ensures result > 0
    return result
"""
    )
    assert namespace["identity"](3) == 3
    with pytest.raises(AssertionError, match="postcondition"):
        namespace["identity"](-3)
