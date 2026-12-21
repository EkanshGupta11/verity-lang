from __future__ import annotations

import hashlib
import json

import pytest

from verity.verification.evidence import validate_evidence_envelope


def _artifact() -> dict[str, object]:
    ir = {
        "schema_version": "0.3",
        "declarations": {"functions": []},
        "bodies": [],
    }
    canonical_ir = json.dumps(
        ir, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return {
        "schema": "verity-proof-evidence",
        "schema_version": "1.0",
        "profile": "verity-v0.3-int-bool-adt-pure-calls-v0.2",
        "logic": "SMT-LIB Int, Bool, and finite algebraic datatypes",
        "module": {
            "name": "test",
            "ir_version": "0.3",
            "ir_sha256": hashlib.sha256(canonical_ir.encode("utf-8")).hexdigest(),
            "ir": ir,
        },
        "source": {
            "sha256": hashlib.sha256(b"source").hexdigest(),
            "encoding": "utf-8",
        },
        "functions": [],
        "assumptions": [],
        "producer": {"name": "verity", "version": "0.1.0a0", "solver": "Z3"},
    }


def test_valid_evidence_envelope_remains_unknown_until_independent_checker_exists() -> None:
    result = validate_evidence_envelope(json.dumps(_artifact()))

    assert result.status == "UNKNOWN"
    assert result.artifact is not None
    assert "no supported independent proof object" in (result.reason or "")


def test_evidence_reader_rejects_duplicate_json_keys() -> None:
    result = validate_evidence_envelope(
        '{"schema":"verity-proof-evidence","schema":"verity-proof-evidence"}'
    )

    assert result.status == "REJECTED"
    assert "duplicate" in (result.reason or "")


def test_evidence_reader_rejects_missing_or_unknown_envelope_fields() -> None:
    artifact = _artifact()
    artifact["solver_status"] = "unsat"

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "exactly" in (result.reason or "")


def test_evidence_reader_rejects_invalid_digest() -> None:
    artifact = _artifact()
    artifact["source"] = {"sha256": "not-a-digest"}

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "SHA-256" in (result.reason or "")


def test_evidence_reader_returns_unknown_on_size_limit() -> None:
    result = validate_evidence_envelope(" " * 100, max_bytes=10)

    assert result.status == "UNKNOWN"
    assert "byte limit" in (result.reason or "")


def test_evidence_reader_rejects_non_standard_json_constants() -> None:
    result = validate_evidence_envelope('{"schema":"verity-proof-evidence","value":NaN}')

    assert result.status == "REJECTED"
    assert "non-standard" in (result.reason or "")



def test_evidence_reader_rejects_tampered_ir_even_when_json_is_well_formed() -> None:
    artifact = _artifact()
    artifact["module"]["ir"]["name"] = "tampered"  # type: ignore[index]

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "IR hash mismatch" in (result.reason or "")


def test_evidence_reader_checks_source_hash_when_source_is_supplied() -> None:
    artifact = _artifact()
    result = validate_evidence_envelope(
        json.dumps(artifact), source_text="different source"
    )

    assert result.status == "REJECTED"
    assert "source hash" in (result.reason or "")



def test_evidence_reader_rejects_omitted_ir_function() -> None:
    artifact = _artifact()
    ir = artifact["module"]["ir"]
    ir["declarations"]["functions"] = [{"id": 7, "name": "f"}]
    ir["bodies"] = [{"function_id": 7}]
    canonical_ir = json.dumps(
        ir, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    artifact["module"]["ir_sha256"] = hashlib.sha256(
        canonical_ir.encode("utf-8")
    ).hexdigest()

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "cover every IR function" in (result.reason or "")


def test_evidence_reader_rejects_duplicate_ir_function_identity() -> None:
    artifact = _artifact()
    ir = artifact["module"]["ir"]
    ir["declarations"]["functions"] = [
        {"id": 7, "name": "f"},
        {"id": 7, "name": "g"},
    ]
    ir["bodies"] = [{"function_id": 7}]
    canonical_ir = json.dumps(
        ir, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    artifact["module"]["ir_sha256"] = hashlib.sha256(
        canonical_ir.encode("utf-8")
    ).hexdigest()

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "duplicate function identity" in (result.reason or "")

def _artifact_with_linear_proof() -> dict[str, object]:
    from verity.verification.proof_checker import (
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    variable = {"kind": "var", "name": "x"}
    formula = seal_linear_vc(
        ["x"],
        [{"op": "le", "left": variable, "right": {"kind": "int", "value": 0}}],
        {"op": "lt", "left": variable, "right": {"kind": "int", "value": 1}},
    )
    certificate = generate_linear_vc_certificate(formula)
    assert certificate is not None
    signature = {
        "id": 1,
        "name": "f",
        "effects": [],
        "result_type": {"kind": "primitive", "name": "Int"},
    }
    body = [{"kind": "return", "value": {"kind": "literal", "type": signature["result_type"], "value": 0}}]
    body_record = {
        "function_id": 1,
        "body": body,
        "requires": [],
        "ensures": [],
        "result_symbol": None,
    }
    contract = {"requires": [], "ensures": [], "result_symbol": None}
    def canonical(value: object) -> str:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
    ir = {
        "schema_version": "0.3",
        "declarations": {"functions": [signature]},
        "bodies": [body_record],
    }
    formula_hash = hashlib.sha256(canonical(formula).encode("utf-8")).hexdigest()
    return {
        "schema": "verity-proof-evidence",
        "schema_version": "1.0",
        "profile": "verity-v0.3-int-bool-adt-pure-calls-v0.2",
        "logic": "SMT-LIB Int, Bool, and finite algebraic datatypes",
        "module": {
            "name": "test",
            "ir_version": "0.3",
            "ir_sha256": hashlib.sha256(canonical(ir).encode("utf-8")).hexdigest(),
            "ir": ir,
        },
        "source": {"sha256": hashlib.sha256(b"source").hexdigest(), "encoding": "utf-8"},
        "functions": [
            {
                "function_id": 1,
                "name": "f",
                "signature_sha256": hashlib.sha256(canonical(signature).encode("utf-8")).hexdigest(),
                "body_sha256": hashlib.sha256(canonical(body).encode("utf-8")).hexdigest(),
                "contract_sha256": hashlib.sha256(canonical(contract).encode("utf-8")).hexdigest(),
                "signature": signature,
                "body": body,
                "contract": contract,
                "solver_status": "VERIFIED",
                "complete": True,
                "obligations": [
                    {
                        "kind": "postcondition",
                        "status": "VERIFIED",
                        "span": {"start_line": 1, "start_column": 1, "end_line": 1, "end_column": 1},
                        "formula": formula,
                        "formula_sha256": formula_hash,
                        "proof_object": {
                            "kind": "linear-farkas-v1",
                            "formula_sha256": formula_hash,
                            "certificate": certificate,
                        },
                    }
                ],
                "unsupported": [],
                "proof_object": None,
            }
        ],
        "assumptions": [],
        "producer": {"name": "verity", "version": "0.1.0a0", "solver": "Z3"},
    }


def test_evidence_reader_checks_linear_proof_but_keeps_function_unknown() -> None:
    result = validate_evidence_envelope(json.dumps(_artifact_with_linear_proof()))

    assert result.status == "UNKNOWN"
    assert "linear arithmetic proof objects passed independent checking" in (result.reason or "")
    assert "outside the supported IR reconstruction profile" in (result.reason or "")


def test_evidence_reader_rejects_tampered_linear_certificate() -> None:
    artifact = _artifact_with_linear_proof()
    proof = artifact["functions"][0]["obligations"][0]["proof_object"]
    proof["certificate"]["constraints"][0]["bound"] = [1, 1]  # type: ignore[index]

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "proof formula digest" in (result.reason or "") or "invalid linear Farkas proof" in (result.reason or "")


def test_evidence_reader_returns_unknown_for_unsupported_linear_logic() -> None:
    from verity.verification.proof_checker import canonical_linear_vc_body

    artifact = _artifact_with_linear_proof()
    formula = artifact["functions"][0]["obligations"][0]["formula"]
    formula["goal"]["op"] = "ne"  # type: ignore[index]
    vc_body = canonical_linear_vc_body(formula)
    formula["condition_sha256"] = hashlib.sha256(vc_body.encode("utf-8")).hexdigest()
    canonical_formula = json.dumps(
        formula, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    formula_hash = hashlib.sha256(canonical_formula.encode("utf-8")).hexdigest()
    artifact["functions"][0]["obligations"][0]["formula_sha256"] = formula_hash  # type: ignore[index]
    proof = artifact["functions"][0]["obligations"][0]["proof_object"]  # type: ignore[index]
    proof["formula_sha256"] = formula_hash  # type: ignore[index]

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "UNKNOWN"
    assert "unsupported proof logic" in (result.reason or "")




def test_evidence_reader_reconstructs_and_rejects_tampered_ownership_trace() -> None:
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03
    from verity.verification.evidence import serialize_evidence_envelope
    from verity.verification.smt import verify_body_module_v03

    source = (
        "module ownership_evidence\n\n"
        "fn identity(value: Int) -> Int:\n"
        "    return value\n"
    )
    module = lower_ast_v03(parse_ast(source))
    report = verify_body_module_v03(module)
    artifact = json.loads(
        serialize_evidence_envelope(
            module, source, report, producer_version="test"
        )
    )
    ownership = artifact["functions"][0]["ownership_trace"]
    assert ownership is not None

    ownership["trace"][0]["symbol"] = 999
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "ownership trace" in (result.reason or "")


def _linear_ir_evidence_artifact(source: str | None = None) -> dict[str, object]:
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03
    from verity.verification.evidence import build_evidence_envelope
    from verity.verification.smt import verify_body_module_v03

    source = source or (
        "module independent_linear_ir\n\n"
        "fn nonnegative(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 0\n"
        "    return value\n"
    )
    module = lower_ast_v03(parse_ast(source))
    report = verify_body_module_v03(module)
    assert report.status == "VERIFIED", report.to_data()
    return build_evidence_envelope(
        module, source, report, producer_version="test"
    )


def test_evidence_reader_checks_linear_vc_against_bound_ir() -> None:
    artifact = _linear_ir_evidence_artifact()
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "CHECKED", result.reason
    obligation = next(
        item for item in artifact["functions"][0]["obligations"]
        if item["kind"] == "function_contract"
    )
    assert obligation["proof_object"]["kind"] == "linear-farkas-v1"


def test_evidence_reader_rejects_valid_certificate_for_wrong_ir_condition() -> None:
    from verity.verification.proof_checker import (
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    artifact = _linear_ir_evidence_artifact()
    obligation = next(
        item for item in artifact["functions"][0]["obligations"]
        if item["kind"] == "function_contract"
    )
    original = obligation["formula"]
    variable_name = original["variables"][0]
    variable = {"kind": "var", "name": variable_name}
    wrong_formula = seal_linear_vc(
        original["variables"],
        [{
            "op": "ge",
            "left": variable,
            "right": {"kind": "int", "value": 1},
        }],
        original["goal"],
    )
    wrong_certificate = generate_linear_vc_certificate(wrong_formula)
    assert wrong_certificate is not None
    wrong_hash = hashlib.sha256(
        json.dumps(
            wrong_formula, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()
    obligation["formula"] = wrong_formula
    obligation["formula_sha256"] = wrong_hash
    obligation["proof_object"] = {
        "kind": "linear-farkas-v1",
        "formula_sha256": wrong_hash,
        "certificate": wrong_certificate,
    }

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "does not match independently reconstructed IR" in (result.reason or "")



def test_evidence_reconstructs_linear_vc_through_immutable_local_binding() -> None:
    source = (
        "module independent_linear_local\n\n"
        "fn increment(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 1\n"
        "    let adjusted: Int = value + 1\n"
        "    return adjusted\n"
    )
    artifact = _linear_ir_evidence_artifact(source)
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "CHECKED", result.reason


def test_evidence_reconstructs_linear_vc_through_mutable_assignment() -> None:
    source = (
        "module independent_linear_assignment\n\n"
        "fn increment(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 1\n"
        "    var current: Int = value\n"
        "    current = current + 1\n"
        "    return current\n"
    )
    artifact = _linear_ir_evidence_artifact(source)
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "CHECKED", result.reason



def test_evidence_reconstructs_linear_vc_with_assertion_assumptions() -> None:
    source = (
        "module independent_linear_assert\n\n"
        "fn bounded(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 1\n"
        "    let adjusted: Int = value + 1\n"
        "    assert adjusted >= 1\n"
        "    return adjusted\n"
    )
    artifact = _linear_ir_evidence_artifact(source)
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "CHECKED", (
        result.reason, artifact["functions"][0]["obligations"]
    )



def test_evidence_checks_each_postcondition_from_bound_ir() -> None:
    source = (
        "module independent_multiple_postconditions\n\n"
        "fn increment(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 1\n"
        "    ensures result <= value + 1\n"
        "    let adjusted: Int = value + 1\n"
        "    return adjusted\n"
    )
    artifact = _linear_ir_evidence_artifact(source)
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "CHECKED", result.reason
    contract_proofs = [
        item for item in artifact["functions"][0]["obligations"]
        if item["kind"] == "function_contract"
    ]
    assert len(contract_proofs) == 2
    assert all(item["proof_object"] is not None for item in contract_proofs)



def test_evidence_does_not_check_function_with_unproved_assertion() -> None:
    source = (
        "module independent_unproved_assertion\n\n"
        "fn bounded(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 0\n"
        "    assert value > 10\n"
        "    return value\n"
    )
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03
    from verity.verification.evidence import build_evidence_envelope
    from verity.verification.smt import verify_body_module_v03

    module = lower_ast_v03(parse_ast(source))
    report = verify_body_module_v03(module)
    assert report.status == "FAILED", report.to_data()
    artifact = build_evidence_envelope(
        module, source, report, producer_version="test"
    )
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "UNKNOWN", result.reason



def test_evidence_reconstructs_linear_vcs_for_assertion_only_branches() -> None:
    source = (
        "module independent_linear_branches\n\n"
        "fn nonnegative(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 0\n"
        "    if value >= 0:\n"
        "        assert value >= 0\n"
        "    else:\n"
        "        assert value < 0\n"
        "    return value\n"
    )
    artifact = _linear_ir_evidence_artifact(source)
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "CHECKED", (
        result.reason, artifact["functions"][0]["obligations"]
    )





def test_evidence_independently_checks_modular_call_preconditions() -> None:
    source = (
        "module independent_modular_call_preconditions\n\n"
        "fn positive(value: Int) -> Int:\n"
        "    requires value > 0\n"
        "    ensures result == value\n"
        "    ensures result > 0\n"
        "    return value\n\n"
        "fn caller(value: Int) -> Int:\n"
        "    requires value > 0\n"
        "    ensures result > 0\n"
        "    return positive(value)\n"
    )
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03
    from verity.verification.ir_linear_vc import reconstruct_linear_obligations_from_ir

    module = lower_ast_v03(parse_ast(source))
    caller_header = next(
        item for item in module.declarations.functions if item.name == "caller"
    )
    reconstructed = reconstruct_linear_obligations_from_ir(
        module, caller_header.function_id.value
    )
    assert any(kind == "call_precondition" for kind, _formula in reconstructed)
    from verity.verification.proof_checker import generate_linear_vc_certificate
    certificates = [
        (kind, generate_linear_vc_certificate(formula))
        for kind, formula in reconstructed
    ]
    assert all(certificate for _kind, certificate in certificates), certificates
    artifact = _linear_ir_evidence_artifact(source)
    caller = next(
        item for item in artifact["functions"] if item["name"] == "caller"
    )
    result = validate_evidence_envelope(json.dumps(artifact))

    obligation_summary = [
        (
            item.get("kind"), item.get("status"),
            (item.get("proof_object") or {}).get("kind"),
            item.get("formula_sha256"),
        )
        for item in caller["obligations"]
    ]
    assert result.status == "CHECKED", (
        result.reason, obligation_summary, caller["unsupported"]
    )
    assert any(
        item["kind"] == "call_precondition"
        and item["proof_object"] is not None
        for item in caller["obligations"]
    )


def test_evidence_does_not_check_unproved_modular_call_preconditions() -> None:
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03
    from verity.verification.evidence import build_evidence_envelope
    from verity.verification.smt import verify_body_module_v03

    source = (
        "module independent_unproved_modular_call\n\n"
        "fn positive(value: Int) -> Int:\n"
        "    requires value > 0\n"
        "    ensures result == value\n"
        "    ensures result > 0\n"
        "    return value\n\n"
        "fn caller(value: Int) -> Int:\n"
        "    ensures result > 0\n"
        "    return positive(value)\n"
    )
    module = lower_ast_v03(parse_ast(source))
    report = verify_body_module_v03(module)
    assert report.status == "FAILED"
    artifact = build_evidence_envelope(
        module, source, report, producer_version="test"
    )
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "UNKNOWN"

def test_evidence_composes_value_proof_with_ir_bound_ownership_trace() -> None:
    source = (
        "module independent_ownership_evidence\n\n"
        "fn preserve(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 0\n"
        "    let borrowed = borrow(value)\n"
        "    release(borrowed)\n"
        "    return value\n"
    )
    artifact = _linear_ir_evidence_artifact(source)
    function = artifact["functions"][0]
    ownership = next(
        item for item in function["obligations"]
        if item["kind"] == "ownership_state"
    )
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "CHECKED", (result.reason, function["obligations"])
    assert ownership["proof_object"]["kind"] == "ownership-trace-v1"
    assert ownership["proof_object"]["trace_sha256"] == function["ownership_trace"]["trace_sha256"]


def test_evidence_rejects_tampered_ownership_proof_object() -> None:
    source = (
        "module tampered_ownership_evidence\n\n"
        "fn preserve(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 0\n"
        "    let borrowed = borrow(value)\n"
        "    release(borrowed)\n"
        "    return value\n"
    )
    artifact = _linear_ir_evidence_artifact(source)
    ownership = next(
        item for item in artifact["functions"][0]["obligations"]
        if item["kind"] == "ownership_state"
    )
    ownership["proof_object"]["trace_sha256"] = "0" * 64

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "ownership proof object" in (result.reason or "")


def test_evidence_reconstructs_conjunctive_linear_contract_clauses() -> None:
    source = (
        "module independent_linear_conjunctions\n\n"
        "fn add_nonnegative(left: Int, right: Int) -> Int:\n"
        "    requires left >= 0 and right >= 0\n"
        "    ensures result >= 0 and result >= left\n"
        "    return left + right\n"
    )
    artifact = _linear_ir_evidence_artifact(source)
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "CHECKED", result.reason
    assert len([
        item for item in artifact["functions"][0]["obligations"]
        if item["kind"] == "function_contract"
    ]) == 2



def test_independent_linear_reconstruction_bounds_branch_path_explosion() -> None:
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03
    from verity.verification.ir_linear_vc import (
        UnsupportedIRLinearVC,
        reconstruct_linear_obligations_from_ir,
    )

    branches = "\n".join(
        "    if value >= 0:\n"
        "        assert value >= 0\n"
        "    else:\n"
        "        assert value < 0"
        for _ in range(8)
    )
    source = (
        "module independent_linear_path_limit\n\n"
        "fn zero(value: Int) -> Int:\n"
        "    ensures result == 0\n"
        + branches
        + "\n    return 0\n"
    )
    module = lower_ast_v03(parse_ast(source))

    with pytest.raises(UnsupportedIRLinearVC, match="path expansion"):
        reconstruct_linear_obligations_from_ir(module, 0)



def test_independent_linear_reconstruction_inlines_acyclic_pure_int_calls() -> None:
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03
    from verity.verification.ir_linear_vc import (
        reconstruct_linear_obligations_from_ir,
    )

    source = (
        "module independent_pure_call\n\n"
        "fn plus_one(value: Int) -> Int:\n"
        "    ensures result == value + 1\n"
        "    return value + 1\n\n"
        "fn increment(value: Int) -> Int:\n"
        "    requires value >= 0\n"
        "    ensures result >= 1\n"
        "    return plus_one(value)\n"
    )
    module = lower_ast_v03(parse_ast(source))
    caller = next(
        item for item in module.declarations.functions
        if item.name == "increment"
    )
    obligations = reconstruct_linear_obligations_from_ir(
        module, caller.function_id.value
    )

    assert len(obligations) == 1
    kind, formula = obligations[0]
    assert kind == "function_contract"
    assert formula["assumptions"] == [{
        "op": "ge",
        "left": {"kind": "var", "name": f"s{module.bodies[1].parameter_symbols[0].value}"},
        "right": {"kind": "int", "value": 0},
    }]
    assert formula["goal"] == {
        "op": "ge",
        "left": {
            "kind": "add",
            "left": {
                "kind": "var",
                "name": f"s{module.bodies[1].parameter_symbols[0].value}",
            },
            "right": {"kind": "int", "value": 1},
        },
        "right": {"kind": "int", "value": 1},
    }

def test_linear_reconstruction_accepts_pure_calls_with_additional_callee_postconditions() -> None:
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03
    from verity.verification.ir_linear_vc import (
        reconstruct_linear_obligations_from_ir,
    )

    source = (
        "module modular_multiple_guarantees\n\n"
        "fn identity(value: Int) -> Int:\n"
        "    ensures result == value\n"
        "    ensures result >= value\n"
        "    return value\n\n"
        "fn caller(value: Int) -> Int:\n"
        "    ensures result == identity(value)\n"
        "    let copied: Int = identity(value)\n"
        "    return copied\n"
    )
    module = lower_ast_v03(parse_ast(source))
    caller = next(
        item for item in module.declarations.functions if item.name == "caller"
    )
    obligations = reconstruct_linear_obligations_from_ir(
        module, caller.function_id.value
    )

    assert len(obligations) == 2
    assert all(kind == "function_contract" for kind, _formula in obligations)
    assert {formula["goal"]["op"] for _kind, formula in obligations} == {"le", "ge"}



def test_contract_call_precondition_uses_actual_caller_return_value() -> None:
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03
    from verity.verification.ir_linear_vc import reconstruct_linear_obligations_from_ir
    from verity.verification.proof_checker import generate_linear_vc_certificate

    source = (
        "module result_dependent_call_precondition\\n\\n"
        "fn nonpositive(value: Int) -> Int:\\n"
        "    requires value <= 0\\n"
        "    ensures result == value\\n"
        "    return value\\n\\n"
        "fn caller(value: Int) -> Int:\\n"
        "    ensures nonpositive(result) == 1\\n"
        "    return 1\\n"
    )
    module = lower_ast_v03(parse_ast(source))
    caller = next(
        item for item in module.declarations.functions if item.name == "caller"
    )
    obligations = reconstruct_linear_obligations_from_ir(
        module, caller.function_id.value
    )
    call_precondition = next(
        formula for kind, formula in obligations if kind == "call_precondition"
    )

    assert call_precondition["goal"] == {
        "op": "le",
        "left": {"kind": "int", "value": 1},
        "right": {"kind": "int", "value": 0},
    }
    assert generate_linear_vc_certificate(call_precondition) is None


def test_linear_reconstruction_emits_call_precondition_vcs_without_assuming_them() -> None:
    from verity.frontend.parser import parse_ast
    from verity.ir_v03_lowering import lower_ast_v03
    from verity.verification.ir_linear_vc import (
        reconstruct_linear_obligations_from_ir,
    )

    source = (
        "module modular_call_requires\n\n"
        "fn positive_only(value: Int) -> Int:\n"
        "    requires value > 0\n"
        "    ensures result == value\n"
        "    return value\n\n"
        "fn caller(value: Int) -> Int:\n"
        "    ensures result == positive_only(value)\n"
        "    return positive_only(value)\n"
    )
    module = lower_ast_v03(parse_ast(source))
    caller = next(
        item for item in module.declarations.functions if item.name == "caller"
    )

    obligations = reconstruct_linear_obligations_from_ir(
        module, caller.function_id.value
    )
    call_preconditions = [
        formula for kind, formula in obligations if kind == "call_precondition"
    ]
    assert len(call_preconditions) == 2
    assert all(item["assumptions"] == [] for item in call_preconditions)
    assert all(item["goal"]["op"] == "gt" for item in call_preconditions)



def test_evidence_independently_checks_each_linear_branch_path() -> None:
    source = (
        "module independent_linear_branch_evidence\n\n"
        "fn absolute(value: Int) -> Int:\n"
        "    ensures result >= 0\n"
        "    if value >= 0:\n"
        "        assert value >= 0\n"
        "    else:\n"
        "        assert value < 0\n"
        "    return 0\n"
    )
    artifact = _linear_ir_evidence_artifact(source)
    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "CHECKED", (
        result.reason, artifact["functions"][0]["obligations"]
    )
    contract_proofs = [
        item for item in artifact["functions"][0]["obligations"]
        if item["kind"] == "function_contract"
        and item.get("proof_object", {}).get("kind") == "linear-farkas-v1"
    ]
    assert len(contract_proofs) == 2


