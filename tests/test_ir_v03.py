# ruff: noqa: I001
import json
import pytest

from verity.frontend.ast import SourceSpan
from verity.ir_v03 import (
    ConstructorId,
    FunctionId,
    IRConstructorHeaderV03,
    IRFunctionHeaderV03,
    IRModuleV03,
    deserialize_module_v03,
    serialize_module_v03,
    validate_module_v03,
    external_contract_fingerprint,
)
from verity.types import INT, AppliedType, TypeConstructorInfo, TypeVariable


SPAN = SourceSpan(1, 1, 1, 2, 0, 1)


def test_validates_generic_function_header_with_structural_types() -> None:
    module = IRModuleV03(
        "sample",
        (TypeConstructorInfo("Box", 1, ("T",)),),
        (IRConstructorHeaderV03(ConstructorId(0), "Boxed", "Box", (TypeVariable("T"),), SPAN),),
        (IRFunctionHeaderV03(
            FunctionId(0), "identity", ("T",), (TypeVariable("T"),),
            TypeVariable("T"), frozenset(), SPAN
        ),),
    )
    assert validate_module_v03(module) == ()


def test_rejects_unbound_function_type_variable() -> None:
    module = IRModuleV03(
        "sample", (), (),
        (IRFunctionHeaderV03(
            FunctionId(0), "broken", (), (TypeVariable("T"),), INT,
            frozenset(), SPAN
        ),),
    )
    assert any(item.code == "V3008" for item in validate_module_v03(module))


def test_rejects_wrong_generic_constructor_arity() -> None:
    module = IRModuleV03(
        "sample", (TypeConstructorInfo("Box", 1, ("T",)),), (),
        (IRFunctionHeaderV03(
            FunctionId(0), "broken", (), (AppliedType("Box", ()),), INT,
            frozenset(), SPAN
        ),),
    )
    assert any(item.code == "V3008" for item in validate_module_v03(module))


def test_rejects_unknown_effects() -> None:
    module = IRModuleV03(
        "sample", (), (),
        (IRFunctionHeaderV03(
            FunctionId(0), "broken", (), (), INT, frozenset({"Magic"}), SPAN
        ),),
    )
    assert any(item.code == "V3007" for item in validate_module_v03(module))


def test_rejects_duplicate_function_and_constructor_ids() -> None:
    functions = (
        IRFunctionHeaderV03(FunctionId(0), "first", (), (), INT, frozenset(), SPAN),
        IRFunctionHeaderV03(FunctionId(0), "second", (), (), INT, frozenset(), SPAN),
    )
    constructors = (
        IRConstructorHeaderV03(ConstructorId(0), "A", "Option", (), SPAN),
        IRConstructorHeaderV03(ConstructorId(0), "B", "Option", (), SPAN),
    )
    module = IRModuleV03("sample", (), constructors, functions)
    codes = {item.code for item in validate_module_v03(module)}
    assert "V3004" in codes
    assert "V3009" in codes


def test_rejects_duplicate_function_names_and_type_parameters() -> None:
    functions = (
        IRFunctionHeaderV03(FunctionId(0), "same", ("T", "T"), (), INT, frozenset(), SPAN),
        IRFunctionHeaderV03(FunctionId(1), "same", (), (), INT, frozenset(), SPAN),
    )
    codes = {item.code for item in validate_module_v03(IRModuleV03("sample", (), (), functions))}
    assert "V3005" in codes
    assert "V3006" in codes



def test_ir_v03_header_serialization_is_deterministic_and_round_trips() -> None:
    module = IRModuleV03(
        "sample",
        (TypeConstructorInfo("Box", 1, ("T",)),),
        (IRConstructorHeaderV03(
            ConstructorId(0), "Boxed", "Box", (TypeVariable("T"),), SPAN
        ),),
        (IRFunctionHeaderV03(
            FunctionId(0), "identity", ("T",), (TypeVariable("T"),),
            TypeVariable("T"), frozenset({"Network", "IO"}), SPAN
        ),),
    )
    encoded = serialize_module_v03(module)
    assert encoded == serialize_module_v03(module)
    assert deserialize_module_v03(encoded) == module


def test_ir_v03_deserializer_rejects_unknown_fields() -> None:
    module = IRModuleV03("sample", (), (), ())
    data = json.loads(serialize_module_v03(module))
    data["unchecked"] = True
    with pytest.raises(ValueError, match="malformed"):
        deserialize_module_v03(json.dumps(data))


def test_ir_v03_deserializer_rejects_invalid_source_spans() -> None:
    module = IRModuleV03(
        "sample", (), (),
        (IRFunctionHeaderV03(
            FunctionId(0), "main", (), (), INT, frozenset(), SPAN
        ),),
    )
    data = json.loads(serialize_module_v03(module))
    data["functions"][0]["span"]["start_line"] = 0
    with pytest.raises(ValueError, match="source span"):
        deserialize_module_v03(json.dumps(data))


def test_external_contract_metadata_is_identity_bound_and_round_trips():
    requires = ("right != 0",)
    ensures = ("result >= 0",)
    contract_id = external_contract_fingerprint(
        "math", "m", "gcd", "trusted_interface",
        (INT, INT), INT, frozenset(), requires, ensures,
    )
    header = IRFunctionHeaderV03(
        FunctionId(0), "__verity_external_0", (), (INT, INT), INT,
        frozenset(), SPAN, "math", "m", "gcd", "trusted_interface",
        contract_id, requires, ensures,
    )
    module = IRModuleV03("consumer", (), (), (header,))
    assert validate_module_v03(module) == ()
    assert deserialize_module_v03(serialize_module_v03(module)) == module

    data = json.loads(serialize_module_v03(module))
    data["functions"][0]["external_ensures"] = ["result == 0"]
    with pytest.raises(ValueError, match="fingerprint"):
        deserialize_module_v03(json.dumps(data))


def test_external_contract_ir_rejects_malformed_contract_fields():
    data = {
        "schema_version": "0.3",
        "name": "consumer",
        "type_constructors": [],
        "data_constructors": [],
        "functions": [{
            "id": 0, "name": "__verity_external_0", "type_parameters": [],
            "parameter_types": [{"kind": "primitive", "name": "Int"}],
            "result_type": {"kind": "primitive", "name": "Int"},
            "effects": [], "span": {
                "start_line": 1, "start_column": 1, "end_line": 1,
                "end_column": 2, "start_offset": 0, "end_offset": 1,
            },
            "external_module": "math", "external_alias": "m",
            "external_name": "gcd", "external_trust": "trusted_interface",
            "external_contract_id": "0" * 64,
            "external_requires": "not-a-list", "external_ensures": [],
        }],
    }
    with pytest.raises(ValueError, match="external contract fields"):
        deserialize_module_v03(json.dumps(data))


def test_external_exception_mapping_is_fingerprinted_and_round_trips():
    exceptions = (("ValueError", "BAD_VALUE"),)
    contract_id = external_contract_fingerprint(
        "example", "ext", "parse", "trusted_interface",
        (INT,), INT, frozenset(), (), (), exceptions,
    )
    header = IRFunctionHeaderV03(
        FunctionId(0), "__verity_external_0", (), (INT,), INT,
        frozenset(), SPAN, "example", "ext", "parse", "trusted_interface",
        contract_id, (), (), exceptions,
    )
    module = IRModuleV03("consumer", (), (), (header,))
    encoded = serialize_module_v03(module)
    assert deserialize_module_v03(encoded) == module
    data = json.loads(encoded)
    data["functions"][0]["external_exceptions"] = [["ValueError", "OTHER"]]
    with pytest.raises(ValueError, match="fingerprint"):
        deserialize_module_v03(json.dumps(data))
