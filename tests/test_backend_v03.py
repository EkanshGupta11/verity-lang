from __future__ import annotations

import ast
import json
import sys
import types
from pathlib import Path

import pytest

from verity.backend_v03 import CodegenV03Error, generate_python_v03
from verity.frontend.parser import parse_ast
from verity.ir_v03_lowering import lower_ast_v03


def _execute(source: str) -> dict[str, object]:
    module = lower_ast_v03(parse_ast(source))
    generated = generate_python_v03(module)
    ast.parse(generated.code)
    namespace: dict[str, object] = {}
    exec(compile(generated.code, "<verity-generated>", "exec"), namespace)  # noqa: S102
    assert generated.manifest["verification_status"] == "UNVERIFIED"
    return namespace


def test_generates_executable_python_for_arithmetic_and_calls() -> None:
    namespace = _execute(
        """module arithmetic

fn increment(value: Int) -> Int:
    return value + 1

fn main(value: Int) -> Int:
    return increment(value) * 2
"""
    )
    assert namespace["main"](20) == 42


def test_generates_executable_python_for_generic_adt_and_match() -> None:
    namespace = _execute(
        """module option

type Maybe[T] = Nothing | Just(value: T)

fn unwrap(value: Maybe[Int]) -> Int:
    match value:
        case Just(item):
            return item
        case Nothing:
            return 0

fn main(value: Int) -> Int:
    return unwrap(Just(value))
"""
    )
    assert namespace["main"](7) == 7
    assert namespace["unwrap"](namespace["_VerityADT"](0, ())) == 0


def test_generates_contract_and_loop_runtime_checks() -> None:
    namespace = _execute(
        """module checked

fn countdown(value: Int) -> Int:
    requires value >= 0
    ensures result == 0
    var current: Int = value
    while current > 0:
        invariant current >= 0
        current = current - 1
    return current
"""
    )
    assert namespace["countdown"](4) == 0
    with pytest.raises(AssertionError, match="precondition"):
        namespace["countdown"](-1)


def test_codegen_refuses_invalid_typed_ir() -> None:
    module = lower_ast_v03(
        parse_ast(
            """module valid

fn identity(value: Int) -> Int:
    return value
"""
        )
    )
    body = module.bodies[0]
    invalid = type(module)(
        module.declarations,
        (type(body)(body.function_id, body.parameter_symbols, ()),),
    )
    with pytest.raises(CodegenV03Error, match="invalid typed IR"):
        generate_python_v03(invalid)



def test_generated_python_enforces_refinement_obligations() -> None:
    namespace = _execute(
        """module refinements

fn positive(value: Int where value > 0) -> Int where value > 0:
    return value
"""
    )
    assert namespace["positive"](5) == 5
    with pytest.raises(AssertionError, match="refinement"):
        namespace["positive"](0)



def test_generated_python_enforces_move_borrow_and_release_semantics() -> None:
    namespace = _execute(
        """module ownership

fn transfer(value: Int) -> Int:
    let moved = move(value)
    return moved

fn borrowed(value: Int) -> Int:
    let reference = borrow_mut(value)
    release(reference)
    return value
"""
    )
    assert namespace["transfer"](19) == 19
    assert namespace["borrowed"](23) == 23
    owner = namespace["_VerityCell"](5)
    handle = owner.borrow(True)
    with pytest.raises(RuntimeError, match="mutably borrowed"):
        owner.get()
    with pytest.raises(RuntimeError, match="move while borrowed"):
        owner.take()
    handle.release()
    assert owner.get() == 5
    with pytest.raises(RuntimeError, match="already released"):
        handle.release()



def test_generated_python_executes_branch_dependent_ownership_moves() -> None:
    namespace = _execute(
        """module ownership_phi

fn choose(condition: Bool, left: Int, right: Int) -> Int:
    var selected: Int = 0
    if condition:
        selected = move(left)
    else:
        selected = move(right)
    return selected
"""
    )
    assert namespace["choose"](True, 13, 17) == 13
    assert namespace["choose"](False, 13, 17) == 17



def test_generates_executable_python_for_generic_functions_and_nested_types() -> None:
    namespace = _execute(
        """module generic_calls

type Box[T] = Empty | Full(value: T)

fn identity[T](value: T) -> T:
    return value

fn box[T](value: T) -> Box[T]:
    return Full(identity(value))

fn main(value: Int) -> Int:
    match box(value):
        case Full(item):
            return item
        case Empty:
            return 0
"""
    )
    assert namespace["main"](41) == 41


def test_generates_executable_python_for_option_and_result() -> None:
    namespace = _execute(
        """module standard_sum_types

fn maybe(value: Int) -> Option[Int]:
    return Some(value)

fn absent() -> Option[Int]:
    return None()

fn unwrap(value: Option[Int]) -> Int:
    match value:
        case Some(item):
            return item
        case None:
            return 0

fn success(value: Int) -> Result[Int, String]:
    return Ok(value)

fn failure() -> Result[Int, String]:
    return Err("failure")

fn result_value(value: Result[Int, String]) -> Int:
    match value:
        case Ok(item):
            return item
        case Err(error):
            return 0

fn main(value: Int) -> Int:
    return unwrap(maybe(result_value(success(value))))

fn main_absent() -> Int:
    return unwrap(absent())

fn main_failure() -> Int:
    return result_value(failure())
"""
    )
    assert namespace["main"](37) == 37
    assert namespace["main_absent"]() == 0
    assert namespace["main_failure"]() == 0



def test_generated_match_arms_preserve_branch_local_move_behavior() -> None:
    namespace = _execute(
        """module match_ownership

type Maybe[T] = Empty | Full(value: T)

fn choose(flag: Maybe[Int], item: Int) -> Int:
    match flag:
        case Full(_):
            let moved = move(item)
            return moved
        case Empty:
            return item
"""
    )
    full = namespace["main"] if "main" in namespace else namespace["choose"]
    assert full(namespace["_VerityADT"](1, (101,)), 29) == 29
    assert full(namespace["_VerityADT"](0, ()), 31) == 31



def test_generates_executable_python_for_repeated_ignored_pattern_fields() -> None:
    namespace = _execute(
        """module ignored_fields

type Pair[T] = Empty | Pair2(left: T, right: T)

fn count(value: Pair[Int]) -> Int:
    match value:
        case Pair2(_, _):
            return 2
        case Empty:
            return 0

fn main(value: Int) -> Int:
    return count(Pair2(value, value))
"""
    )
    assert namespace["main"](7) == 2



def test_manifest_preserves_declared_effects_and_unverified_refinements() -> None:
    module = lower_ast_v03(
        parse_ast(
            """module manifest_metadata

fn emit() -> Int !{IO}:
    return 1

fn positive(value: Int where value > 0) -> Int where value > 0:
    requires value > 0
    ensures result > 0
    return value
"""
        )
    )
    generated = generate_python_v03(module)
    assert generated.manifest["function_effects"] == [
        {"function_id": 0, "name": "emit", "effects": ["IO"]},
        {"function_id": 1, "name": "positive", "effects": []},
    ]
    obligations = generated.manifest["proof_obligations"]
    assert obligations
    assert all(item["status"] == "UNVERIFIED" for item in obligations)
    assert all(item["kind"] == "refinement" for item in obligations)
    assert any(item["predicate"] == "(value > 0)" for item in obligations)



def test_repository_advanced_m2_example_compiles_and_runs() -> None:
    source = (Path(__file__).parents[1] / "examples" / "advanced_types.vpy").read_text(
        encoding="utf-8"
    )
    module = lower_ast_v03(parse_ast(source))
    generated = generate_python_v03(module)
    namespace: dict[str, object] = {}
    exec(compile(generated.code, "advanced_types.py", "exec"), namespace)  # noqa: S102
    assert namespace["use"]() == 7
    assert namespace["network_wrapper"]() == 1



def test_compiles_and_executes_manifest_backed_python_foreign_call(
    tmp_path, monkeypatch
) -> None:
    from verity.frontend.parser import parse_ast
    from verity.interop_source import PythonImportEnvironment
    from verity.ir_v03_body import (
        deserialize_body_module_v03,
        serialize_body_module_v03,
    )

    python_module = types.ModuleType("typed_ir_python_fixture")
    python_module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "typed_ir_python_fixture", python_module)

    manifest_path = tmp_path / "typed_ir_python_fixture.verity.json"
    manifest_path.write_text(json.dumps({
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "typed_ir_python_fixture",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "add",
            "parameters": [
                {"name": "left", "type": "Int"},
                {"name": "right", "type": "Int"},
            ],
            "returns": "Int",
            "effect": "pure",
        }],
    }), encoding="utf-8")
    root = parse_ast(
        """module typed_interop
import typed_ir_python_fixture as ext

fn calculate() -> Int:
    return ext.add(20, 22)
"""
    )
    environment = PythonImportEnvironment.resolve(
        root, {"ext": manifest_path}, check_dependencies=False
    )

    typed_ir = environment.lower(root)
    external_headers = [
        item for item in typed_ir.declarations.functions
        if item.external_alias is not None
    ]
    assert len(external_headers) == 1
    assert external_headers[0].external_alias == "ext"
    assert external_headers[0].external_module == "typed_ir_python_fixture"
    assert external_headers[0].external_name == "add"
    assert external_headers[0].external_trust == "unverified_dependency"
    assert deserialize_body_module_v03(serialize_body_module_v03(typed_ir)) == typed_ir

    generated = environment.generate(root)
    assert generated.manifest["verification_status"] == "UNVERIFIED"
    assert generated.manifest["external_contracts"] == [{
        "function_id": external_headers[0].function_id.value,
        "contract_id": external_headers[0].external_contract_id,
        "alias": "ext",
        "module": "typed_ir_python_fixture",
        "function": "add",
        "trust": "unverified_dependency",
        "parameter_types": ["Int", "Int"],
        "result_type": "Int",
        "effects": [],
        "requires": [],
        "ensures": [],
        "assumption_provenance": "external_interface_assumption_not_proof",
        "verification_status": "UNVERIFIED",
    }]
    namespace = environment.execution_globals()
    exec(compile(generated.code, "<verity-generated>", "exec"), namespace)  # noqa: S102
    assert namespace["calculate"]() == 42

    mismatched_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    mismatched_manifest["trust"] = "trusted_interface"
    mismatched_path = tmp_path / "mismatched.verity.json"
    mismatched_path.write_text(json.dumps(mismatched_manifest), encoding="utf-8")
    mismatched_environment = PythonImportEnvironment.resolve(
        root, {"ext": mismatched_path}, check_dependencies=False
    )
    with pytest.raises(RuntimeError, match="identity/trust mismatch"):
        exec(  # noqa: S102
            compile(generated.code, "<verity-generated-mismatch>", "exec"),
            mismatched_environment.execution_globals(),
        )

    mismatched_signature = json.loads(manifest_path.read_text(encoding="utf-8"))
    mismatched_signature["functions"][0]["parameters"][0]["type"] = "String"
    signature_path = tmp_path / "mismatched-signature.verity.json"
    signature_path.write_text(json.dumps(mismatched_signature), encoding="utf-8")
    signature_environment = PythonImportEnvironment.resolve(
        root, {"ext": signature_path}, check_dependencies=False
    )
    with pytest.raises(RuntimeError, match="parameter contract mismatch"):
        exec(  # noqa: S102
            compile(generated.code, "<verity-generated-signature-mismatch>", "exec"),
            signature_environment.execution_globals(),
        )

    from verity.verification.smt import verify_body_module_v03

    report = verify_body_module_v03(typed_ir)
    assert report.status == "UNKNOWN"
    assert all(
        "external Python implementations are outside the verified proof profile"
        in reason
        for item in report.functions
        for reason in item.unsupported
    )
    assert len(report.external_assumptions) == 1
    assumption = report.to_data()["external_assumptions"][0]
    assert assumption["contract_id"] == external_headers[0].external_contract_id
    assert assumption["caller_preconditions"] == "NOT_DISCHARGED"
    assert assumption["callee_guarantees"] == "ASSUMED_NOT_PROVED"
    assert assumption["implementation_status"] == "UNVERIFIED"


def test_unused_manifest_functions_do_not_expand_typed_ir_boundary(
    tmp_path, monkeypatch
) -> None:
    from verity.frontend.parser import parse_ast
    from verity.interop_source import PythonImportEnvironment
    python_module = types.ModuleType("typed_ir_float_fixture")
    python_module.identity = lambda value: value
    monkeypatch.setitem(sys.modules, "typed_ir_float_fixture", python_module)
    manifest_path = tmp_path / "typed_ir_float_fixture.verity.json"
    manifest_path.write_text(json.dumps({
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "typed_ir_float_fixture",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "identity",
            "parameters": [{"name": "value", "type": "Float"}],
            "returns": "Float",
            "effect": "pure",
        }],
    }), encoding="utf-8")
    root = parse_ast(
        """module typed_interop_float
import typed_ir_float_fixture as ext

fn calculate(value: Int) -> Int:
    return value
"""
    )
    environment = PythonImportEnvironment.resolve(
        root, {"ext": manifest_path}, check_dependencies=False
    )
    lowered = environment.lower(root)
    assert not any(
        item.external_alias is not None
        for item in lowered.declarations.functions
    )


def test_external_contract_predicates_survive_ir_and_bind_generated_runtime(
    tmp_path, monkeypatch
) -> None:
    from verity.interop_source import PythonImportEnvironment
    from verity.ir_v03_body import deserialize_body_module_v03, serialize_body_module_v03
    from verity.verification.smt import verify_body_module_v03

    python_module = types.ModuleType("typed_ir_contract_fixture")
    python_module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "typed_ir_contract_fixture", python_module)
    manifest_path = tmp_path / "contract.verity.json"
    manifest = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "typed_ir_contract_fixture",
        "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "add",
            "parameters": [
                {"name": "left", "type": "Int"},
                {"name": "right", "type": "Int"},
            ],
            "returns": "Int",
            "effect": "pure",
            "requires": ["left >= 0", "right >= 0"],
            "ensures": ["result == left + right"],
        }],
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    root = parse_ast(
        """module contract_consumer
import typed_ir_contract_fixture as ext

fn calculate(left: Int, right: Int) -> Int:
    return ext.add(left, right)
"""
    )
    environment = PythonImportEnvironment.resolve(
        root, {"ext": manifest_path}, check_dependencies=False
    )
    typed_ir = environment.lower(root)
    header = next(
        item for item in typed_ir.declarations.functions
        if item.external_alias == "ext"
    )
    assert header.external_contract_id
    assert header.external_requires == ("left >= 0", "right >= 0")
    assert header.external_ensures == ("result == left + right",)
    assert deserialize_body_module_v03(serialize_body_module_v03(typed_ir)) == typed_ir

    generated = environment.generate(root)
    contract_metadata = generated.manifest["external_contracts"][0]
    assert contract_metadata["contract_id"] == header.external_contract_id
    assert contract_metadata["requires"] == ["left >= 0", "right >= 0"]
    assert contract_metadata["ensures"] == ["result == left + right"]
    assert contract_metadata["assumption_provenance"] == (
        "external_interface_assumption_not_proof"
    )
    namespace = environment.execution_globals()
    exec(compile(generated.code, "<verity-contract>", "exec"), namespace)  # noqa: S102
    assert namespace["calculate"](3, 4) == 7
    with pytest.raises(Exception, match="precondition failed"):
        namespace["calculate"](-1, 4)

    altered = json.loads(json.dumps(manifest))
    altered["functions"][0]["ensures"] = ["result == left - right"]
    altered_path = tmp_path / "altered.verity.json"
    altered_path.write_text(json.dumps(altered), encoding="utf-8")
    altered_environment = PythonImportEnvironment.resolve(
        root, {"ext": altered_path}, check_dependencies=False
    )
    with pytest.raises(RuntimeError, match="postcondition contract mismatch"):
        exec(  # noqa: S102
            compile(generated.code, "<verity-altered-contract>", "exec"),
            altered_environment.execution_globals(),
        )

    report = verify_body_module_v03(typed_ir)
    assert report.status == "UNKNOWN"
    assert all(
        "external Python implementations are outside the verified proof profile"
        in reason
        for item in report.functions
        for reason in item.unsupported
    )


def test_external_manifest_rejects_contract_names_outside_signature():
    from verity.interop import InteropError, InteropManifest

    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "contract_names",
        "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "identity",
            "parameters": [{"name": "value", "type": "Int"}],
            "returns": "Int",
            "requires": ["missing > 0"],
        }],
    }
    with pytest.raises(InteropError, match="unknown name"):
        InteropManifest.from_data(data)

def test_generates_executable_python_for_nominal_record_fields_and_methods() -> None:
    namespace = _execute(
        """module nominal_runtime

type Point = Point(x: Int, y: Int)

fn sum(self: Point) -> Int:
    return self.x + self.y

fn translated(self: Point, dx: Int) -> Point:
    return Point(self.x + dx, self.y)

fn main() -> Int:
    let point: Point = Point(19, 23)
    let shifted: Point = point.translated(5)
    return shifted.sum()
"""
    )
    assert namespace["main"]() == 47

def test_generates_executable_python_for_generic_nominal_record_fields() -> None:
    namespace = _execute(
        """module generic_nominal_runtime

type Box[T] = Box(value: T)

fn extract(box: Box[Int]) -> Int:
    return box.value

fn main() -> Int:
    let box: Box[Int] = Box(42)
    return extract(box)
"""
    )
    assert namespace["main"]() == 42

def test_generates_executable_python_for_chained_nominal_field_access() -> None:
    namespace = _execute(
        """module chained_nominal_runtime

type Inner = Inner(value: Int)
type Outer = Outer(inner: Inner)

fn main() -> Int:
    let outer: Outer = Outer(Inner(42))
    return outer.inner.value
"""
    )
    assert namespace["main"]() == 42

