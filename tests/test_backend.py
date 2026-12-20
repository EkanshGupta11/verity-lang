from __future__ import annotations

import json

import pytest

from verity.backend import CodegenError, generate_python, source_map_json
from verity.frontend.ast import SourceSpan
from verity.frontend.parser import parse_ast
from verity.frontend.semantic import VerityType
from verity.ir import IRFunction, IRModule, IRReturn
from verity.ir_lowering import lower_ast


def _generate(source: str):
    return generate_python(lower_ast(parse_ast(source, filename="backend.vpy")))


def test_generates_executable_python_and_runtime_contract_checks() -> None:
    generated = _generate(
        """module arithmetic

fn increment(value: Int) -> Int:
    requires value >= 0
    ensures result > value
    return value + 1
"""
    )
    namespace: dict[str, object] = {}
    exec(compile(generated.code, "<generated>", "exec"), namespace)  # noqa: S102
    function = namespace["increment"]
    assert function(4) == 5
    with pytest.raises(AssertionError, match="precondition"):
        function(-1)


def test_postconditions_are_checked_at_runtime() -> None:
    generated = _generate(
        """module arithmetic

fn identity(value: Int) -> Int:
    ensures result > value
    return value
"""
    )
    namespace: dict[str, object] = {}
    exec(generated.code, namespace)  # noqa: S102  # noqa: S102
    with pytest.raises(AssertionError, match="postcondition"):
        namespace["identity"](4)


def test_generates_control_flow_and_loop_invariant_checks() -> None:
    generated = _generate(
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
    namespace: dict[str, object] = {}
    exec(generated.code, namespace)  # noqa: S102
    assert namespace["countdown"](True, 2) == 0
    assert "loop invariant" in generated.code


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
