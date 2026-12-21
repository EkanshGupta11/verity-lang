"""Strict, fail-closed reader and narrow independent checker for M3 evidence.

The reader validates the hash-bound envelope and independently checks the
trivial-return, Boolean-constant, and restricted IR-bound linear profiles.
Unsupported well-formed artifacts remain UNKNOWN; solver claims are never
upgraded to CHECKED.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from typing import Any

from verity.ir_v03_body import deserialize_body_module_v03
from verity.verification.ir_linear_vc import (
    UnsupportedIRLinearVC,
    reconstruct_linear_obligations_from_ir,
)
from verity.verification.ownership_extractor import (
    UnsupportedOwnershipIR,
    extract_and_seal_ownership_trace,
)
from verity.verification.ownership_proof import check_sealed_ownership_trace

_REQUIRED_KEYS = {
    "schema",
    "schema_version",
    "profile",
    "logic",
    "module",
    "source",
    "functions",
    "assumptions",
    "producer",
}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def build_evidence_envelope(
    module,
    source_text: str,
    report,
    *,
    producer_version: str,
) -> dict[str, Any]:
    """Build a hash-bound solver report envelope; it is not a proof certificate."""
    from verity.ir_v03_body import body_module_v03_to_data, serialize_body_module_v03

    if not isinstance(source_text, str):
        raise TypeError("source_text must be a string")
    if not isinstance(producer_version, str) or not producer_version:
        raise ValueError("producer_version must be a non-empty string")

    module_data = body_module_v03_to_data(module)
    serialized_ir = serialize_body_module_v03(module)
    declaration_data = module_data["declarations"]
    body_data = module_data["bodies"]
    if not isinstance(declaration_data, dict) or not isinstance(body_data, list):
        raise TypeError("validated IR serializer returned an unexpected shape")

    reports = {item.function: item for item in report.functions}
    bodies = {
        item["function_id"]: item
        for item in body_data
        if isinstance(item, dict) and type(item.get("function_id")) is int
    }
    functions: list[dict[str, Any]] = []
    for header in declaration_data["functions"]:
        try:
            ownership_trace = extract_and_seal_ownership_trace(
                module, function_id=header["id"]
            )
        except UnsupportedOwnershipIR:
            ownership_trace = None
        if not isinstance(header, dict):
            raise TypeError("validated IR function header has an unexpected shape")
        function_id = header["id"]
        body = bodies.get(function_id)
        if body is None:
            raise ValueError(f"missing serialized body for function identity {function_id}")
        function_report = reports.get(header["name"])
        if function_report is None:
            solver_status = "UNKNOWN"
            complete = False
            obligations: list[dict[str, Any]] = []
            unsupported = ["function has no solver report"]
        else:
            solver_status = function_report.status
            complete = function_report.complete
            obligations = [item.to_data() for item in function_report.obligations]
            unsupported = list(function_report.unsupported)

        if ownership_trace is not None:
            ownership_formula = {
                "kind": "ownership_trace",
                "ir_sha256": ownership_trace["ir_sha256"],
                "function_id": function_id,
                "trace_sha256": ownership_trace["trace_sha256"],
            }
            ownership_formula_hash = hashlib.sha256(
                _canonical_json(ownership_formula).encode("utf-8")
            ).hexdigest()
            for obligation in obligations:
                if (
                    obligation.get("kind") == "ownership_state"
                    and obligation.get("status") == "VERIFIED"
                ):
                    obligation["formula"] = ownership_formula
                    obligation["formula_sha256"] = ownership_formula_hash
                    obligation["proof_object"] = {
                        "kind": "ownership-trace-v1",
                        "formula_sha256": ownership_formula_hash,
                        "ir_sha256": ownership_trace["ir_sha256"],
                        "function_id": function_id,
                        "trace_sha256": ownership_trace["trace_sha256"],
                    }

        contract = {
            "requires": body["requires"],
            "ensures": body["ensures"],
            "result_symbol": body["result_symbol"],
        }
        if (
            function_report is not None
            and solver_status == "VERIFIED"
            and complete
            and not unsupported
        ):
            try:
                linear_obligations = reconstruct_linear_obligations_from_ir(
                    module, function_id
                )
            except UnsupportedIRLinearVC:
                linear_obligations = ()
            if linear_obligations:
                from verity.verification.proof_checker import (
                    UnsupportedProofFragment,
                    generate_linear_vc_certificate,
                )

                certificates = []
                for _kind, linear_vc in linear_obligations:
                    try:
                        certificates.append(
                            generate_linear_vc_certificate(linear_vc)
                        )
                    except (UnsupportedProofFragment, ValueError, OverflowError):
                        certificates.append(None)
                contract_obligations = [
                    item for item in obligations
                    if item.get("kind") == "function_contract"
                    and item.get("status") == "VERIFIED"
                ]
                if (
                    bool(contract_obligations)
                    and all(item is not None for item in certificates)
                ):
                    # A VERIFIED complete function report proves every WP
                    # condition, including call-site preconditions. The
                    # independent checker reconstructs the exact arithmetic
                    # formulas from bound IR and supplies a separate
                    # certificate for each one.
                    base_obligation = contract_obligations[0]
                    expanded = []
                    for (obligation_kind, linear_vc), certificate in zip(
                        linear_obligations, certificates, strict=True
                    ):
                        formula_hash = hashlib.sha256(
                            _canonical_json(linear_vc).encode("utf-8")
                        ).hexdigest()
                        proof_obligation = dict(base_obligation)
                        proof_obligation["kind"] = obligation_kind
                        proof_obligation["formula"] = linear_vc
                        proof_obligation["formula_sha256"] = formula_hash
                        proof_obligation["proof_object"] = {
                            "kind": "linear-farkas-v1",
                            "formula_sha256": formula_hash,
                            "certificate": certificate,
                        }
                        expanded.append(proof_obligation)
                    # WP emits one contract condition per call-site
                    # requirement and postcondition. Replace every such
                    # solver-side placeholder; leaving even one unbound
                    # placeholder would make the envelope incomplete.
                    replaced = False
                    rewritten_obligations = []
                    for item in obligations:
                        if item in contract_obligations:
                            if not replaced:
                                rewritten_obligations.extend(expanded)
                                replaced = True
                        else:
                            rewritten_obligations.append(item)
                    obligations = rewritten_obligations
        functions.append(
            {
                "function_id": function_id,
                "name": header["name"],
                "signature_sha256": hashlib.sha256(
                    _canonical_json(header).encode("utf-8")
                ).hexdigest(),
                "body_sha256": hashlib.sha256(
                    _canonical_json(body["body"]).encode("utf-8")
                ).hexdigest(),
                "contract_sha256": hashlib.sha256(
                    _canonical_json(contract).encode("utf-8")
                ).hexdigest(),
                "signature": header,
                "body": body["body"],
                "contract": contract,
                "solver_status": solver_status,
                "complete": complete,
                "obligations": obligations,
                "unsupported": unsupported,
                "proof_object": None,
                "ownership_trace": ownership_trace,
            }
        )

    return {
        "schema": "verity-proof-evidence",
        "schema_version": "1.0",
        "profile": "verity-v0.3-int-bool-adt-pure-calls-v0.2",
        "logic": "SMT-LIB Int, Bool, and finite algebraic datatypes",
        "module": {
            "name": module.declarations.name,
            "ir_version": "0.3",
            "ir_sha256": hashlib.sha256(serialized_ir.encode("utf-8")).hexdigest(),
            "ir": module_data,
        },
        "source": {
            "sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
            "encoding": "utf-8",
        },
        "functions": functions,
        "assumptions": [],
        "producer": {
            "name": "verity",
            "version": producer_version,
            "solver": report.solver_version,
        },
    }


def serialize_evidence_envelope(
    module,
    source_text: str,
    report,
    *,
    producer_version: str,
) -> str:
    """Return deterministic JSON for a solver-report evidence envelope."""
    return _canonical_json(
        build_evidence_envelope(
            module,
            source_text,
            report,
            producer_version=producer_version,
        )
    )


@dataclasses.dataclass(frozen=True, slots=True)
class EvidenceEnvelopeResult:
    status: str
    artifact: dict[str, Any] | None = None
    reason: str | None = None


class _DuplicateKeyError(ValueError):
    pass


def _object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON numeric constant: {value}")


def _depth(value: Any, current: int = 0) -> int:
    if isinstance(value, dict):
        return max(
            [current, *(_depth(key, current + 1) for key in value),
             *(_depth(item, current + 1) for item in value.values())]
        )
    if isinstance(value, list):
        return max([current, *(_depth(item, current + 1) for item in value)])
    return current


def validate_evidence_envelope(
    raw: str | bytes,
    *,
    source_text: str | None = None,
    max_bytes: int = 1_000_000,
    max_depth: int = 64,
) -> EvidenceEnvelopeResult:
    """Validate the v0.1 envelope; valid evidence remains UNKNOWN."""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    if type(max_depth) is not int or max_depth <= 0:
        raise ValueError("max_depth must be a positive integer")
    if isinstance(raw, bytes):
        encoded = raw
        try:
            source = raw.decode("utf-8")
        except UnicodeDecodeError:
            return EvidenceEnvelopeResult("REJECTED", reason="artifact is not valid UTF-8")
    elif isinstance(raw, str):
        source = raw
        try:
            encoded = raw.encode("utf-8")
        except UnicodeEncodeError:
            return EvidenceEnvelopeResult("REJECTED", reason="artifact is not valid UTF-8")
    else:
        return EvidenceEnvelopeResult("REJECTED", reason="artifact must be UTF-8 text or bytes")
    if len(encoded) > max_bytes:
        return EvidenceEnvelopeResult("UNKNOWN", reason="artifact exceeds configured byte limit")

    try:
        value = json.loads(
            source,
            object_pairs_hook=_object_without_duplicates,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, _DuplicateKeyError, RecursionError, ValueError) as exc:
        return EvidenceEnvelopeResult("REJECTED", reason=f"invalid evidence JSON: {exc}")
    if not isinstance(value, dict) or set(value) != _REQUIRED_KEYS:
        return EvidenceEnvelopeResult(
            "REJECTED",
            reason="artifact must contain exactly the required v0.1 envelope fields",
        )
    try:
        actual_depth = _depth(value)
    except RecursionError:
        return EvidenceEnvelopeResult("UNKNOWN", reason="artifact exceeds configured nesting limit")
    if actual_depth > max_depth:
        return EvidenceEnvelopeResult("UNKNOWN", reason="artifact exceeds configured nesting limit")
    if value["schema"] != "verity-proof-evidence":
        return EvidenceEnvelopeResult("REJECTED", reason="unknown evidence schema")
    if not isinstance(value["schema_version"], str) or not value["schema_version"]:
        return EvidenceEnvelopeResult("REJECTED", reason="schema_version must be a non-empty string")
    if not isinstance(value["profile"], str) or not value["profile"]:
        return EvidenceEnvelopeResult("REJECTED", reason="profile must be a non-empty string")
    if not isinstance(value["logic"], str) or not value["logic"]:
        return EvidenceEnvelopeResult("REJECTED", reason="logic must be a non-empty string")
    if not isinstance(value["module"], dict) or not isinstance(value["source"], dict):
        return EvidenceEnvelopeResult("REJECTED", reason="module and source must be objects")
    if not isinstance(value["functions"], list) or not isinstance(value["assumptions"], list):
        return EvidenceEnvelopeResult("REJECTED", reason="functions and assumptions must be arrays")
    if not isinstance(value["producer"], dict):
        return EvidenceEnvelopeResult("REJECTED", reason="producer must be an object")

    module_hash = value["module"].get("ir_sha256")
    source_hash = value["source"].get("sha256")
    if not isinstance(module_hash, str) or not _SHA256.fullmatch(module_hash):
        return EvidenceEnvelopeResult("REJECTED", reason="module.ir_sha256 must be lowercase SHA-256")
    if not isinstance(source_hash, str) or not _SHA256.fullmatch(source_hash):
        return EvidenceEnvelopeResult("REJECTED", reason="source.sha256 must be lowercase SHA-256")
    if source_text is not None:
        if not isinstance(source_text, str):
            return EvidenceEnvelopeResult("REJECTED", reason="source_text must be a string")
        actual_source_hash = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
        if actual_source_hash != source_hash:
            return EvidenceEnvelopeResult("REJECTED", reason="source hash does not match supplied source")

    ir_data = value["module"].get("ir")
    if not isinstance(ir_data, dict):
        return EvidenceEnvelopeResult("REJECTED", reason="module.ir must contain the serialized IR object")
    actual_module_hash = hashlib.sha256(_canonical_json(ir_data).encode("utf-8")).hexdigest()
    if actual_module_hash != module_hash:
        return EvidenceEnvelopeResult("REJECTED", reason="module IR hash mismatch")

    declarations = ir_data.get("declarations")
    bodies = ir_data.get("bodies")
    if not isinstance(declarations, dict) or not isinstance(declarations.get("functions"), list):
        return EvidenceEnvelopeResult("REJECTED", reason="module IR has malformed function declarations")
    if not isinstance(bodies, list):
        return EvidenceEnvelopeResult("REJECTED", reason="module IR has malformed function bodies")
    if any(
        not isinstance(item, dict) or type(item.get("id")) is not int
        for item in declarations["functions"]
    ):
        return EvidenceEnvelopeResult("REJECTED", reason="malformed IR function declaration")
    if any(
        not isinstance(item, dict) or type(item.get("function_id")) is not int
        for item in bodies
    ):
        return EvidenceEnvelopeResult("REJECTED", reason="malformed IR function body record")
    header_ids = [item["id"] for item in declarations["functions"]]
    body_ids = [item["function_id"] for item in bodies]
    if len(set(header_ids)) != len(header_ids) or len(set(body_ids)) != len(body_ids):
        return EvidenceEnvelopeResult("REJECTED", reason="duplicate function identity in bound IR")
    header_by_id = {item["id"]: item for item in declarations["functions"]}
    body_by_id = {item["function_id"]: item for item in bodies}
    evidence_ids = [
        item.get("function_id") if isinstance(item, dict) else None
        for item in value["functions"]
    ]
    if any(type(item) is not int or item < 0 for item in evidence_ids):
        return EvidenceEnvelopeResult(
            "REJECTED", reason="evidence function identities must be non-negative integers"
        )
    if (
        len(evidence_ids) != len(set(evidence_ids))
        or set(evidence_ids) != set(header_ids)
        or set(body_ids) != set(header_ids)
    ):
        return EvidenceEnvelopeResult(
            "REJECTED",
            reason="evidence must cover every IR function and body exactly once",
        )
    function_keys = {
        "function_id", "name", "signature_sha256", "body_sha256",
        "contract_sha256", "signature", "body", "contract",
        "solver_status", "complete", "obligations", "unsupported", "proof_object",
    }
    function_keys_with_ownership = function_keys | {"ownership_trace"}
    all_functions_checked = bool(value["functions"])
    linear_proof_checked = False
    linear_vc_reconstructed_any = False
    unsupported_proof_fragment = False
    for function in value["functions"]:
        if not isinstance(function, dict) or set(function) not in {frozenset(function_keys), frozenset(function_keys_with_ownership)}:
            return EvidenceEnvelopeResult("REJECTED", reason="malformed evidence function record")
        function_id = function["function_id"]
        if type(function_id) is not int or function_id < 0:
            return EvidenceEnvelopeResult("REJECTED", reason="function_id must be a non-negative integer")
        if not isinstance(function["name"], str) or not function["name"]:
            return EvidenceEnvelopeResult("REJECTED", reason="function name must be non-empty")
        if function["solver_status"] not in {"VERIFIED", "FAILED", "UNKNOWN"}:
            return EvidenceEnvelopeResult("REJECTED", reason="invalid solver_status")
        if type(function["complete"]) is not bool:
            return EvidenceEnvelopeResult("REJECTED", reason="function complete field must be boolean")
        if not isinstance(function["obligations"], list) or not isinstance(function["unsupported"], list):
            return EvidenceEnvelopeResult("REJECTED", reason="function obligations and unsupported must be arrays")
        if function["proof_object"] is not None and not isinstance(function["proof_object"], dict):
            return EvidenceEnvelopeResult("REJECTED", reason="proof_object must be an object or null")
        if function.get("ownership_trace") is not None and not isinstance(function["ownership_trace"], dict):
            return EvidenceEnvelopeResult("REJECTED", reason="ownership_trace must be an object or null")

        function_linear_vc_reconstructed = False
        function_expected_linear_obligations = None
        function_matched_linear_vcs: set[int] = set()
        function_checked = (
            function["solver_status"] == "VERIFIED"
            and function["complete"]
            and not function["unsupported"]
            and function["proof_object"] is None
            and bool(function["obligations"])
        )
        for obligation in function["obligations"]:
            if not isinstance(obligation, dict):
                return EvidenceEnvelopeResult("REJECTED", reason="malformed proof obligation")
            proof = obligation.get("proof_object")
            formula = obligation.get("formula")
            formula_hash = obligation.get("formula_sha256")
            if proof is None:
                function_checked = False
                continue
            if not isinstance(proof, dict) or not isinstance(formula, dict):
                return EvidenceEnvelopeResult(
                    "REJECTED", reason="independent proof and formula must be objects"
                )
            if not isinstance(formula_hash, str) or not _SHA256.fullmatch(formula_hash):
                return EvidenceEnvelopeResult(
                    "REJECTED", reason="formula_sha256 must be lowercase SHA-256"
                )
            expected_formula_hash = hashlib.sha256(
                _canonical_json(formula).encode("utf-8")
            ).hexdigest()
            if formula_hash != expected_formula_hash:
                return EvidenceEnvelopeResult(
                    "REJECTED", reason="proof formula digest does not match formula"
                )
            if proof.get("kind") == "boolean-constant":
                if (
                    obligation.get("status") != "VERIFIED"
                    or formula != {"kind": "boolean_constant", "value": True}
                    or set(proof) != {"kind", "formula_sha256"}
                    or proof.get("formula_sha256") != formula_hash
                ):
                    return EvidenceEnvelopeResult(
                        "REJECTED", reason="boolean proof object does not match its formula"
                    )
            elif proof.get("kind") == "ownership-trace-v1":
                trace = function.get("ownership_trace")
                expected_ownership_formula = (
                    {
                        "kind": "ownership_trace",
                        "ir_sha256": trace.get("ir_sha256"),
                        "function_id": function_id,
                        "trace_sha256": trace.get("trace_sha256"),
                    }
                    if isinstance(trace, dict) else None
                )
                if (
                    obligation.get("kind") != "ownership_state"
                    or obligation.get("status") != "VERIFIED"
                    or expected_ownership_formula is None
                    or formula != expected_ownership_formula
                    or set(proof) != {
                        "kind", "formula_sha256", "ir_sha256",
                        "function_id", "trace_sha256",
                    }
                    or proof.get("formula_sha256") != formula_hash
                    or proof.get("ir_sha256") != trace.get("ir_sha256")
                    or proof.get("function_id") != function_id
                    or proof.get("trace_sha256") != trace.get("trace_sha256")
                ):
                    return EvidenceEnvelopeResult(
                        "REJECTED",
                        reason="ownership proof object does not match its IR-bound trace",
                    )
            elif proof.get("kind") == "linear-farkas-v1":
                if (
                    obligation.get("status") != "VERIFIED"
                    or set(proof) != {"kind", "formula_sha256", "certificate"}
                    or proof.get("formula_sha256") != formula_hash
                ):
                    return EvidenceEnvelopeResult(
                        "REJECTED", reason="malformed linear Farkas proof object"
                    )
                from verity.verification.proof_checker import (
                    UnsupportedProofFragment,
                    check_linear_vc_proof,
                )

                try:
                    check_linear_vc_proof(formula, proof["certificate"])
                except UnsupportedProofFragment:
                    function_checked = False
                    unsupported_proof_fragment = True
                except OverflowError:
                    function_checked = False
                    unsupported_proof_fragment = True
                except (TypeError, ValueError) as exc:
                    return EvidenceEnvelopeResult(
                        "REJECTED", reason=f"invalid linear Farkas proof: {exc}"
                    )
                else:
                    linear_proof_checked = True
                    if (
                        obligation.get("kind") in {
                            "assertion", "function_contract", "call_precondition"
                        }
                        and value["module"]["ir"].get("schema_version") == "0.3-body"
                    ):
                        if function_expected_linear_obligations is None:
                            try:
                                bound_module = deserialize_body_module_v03(
                                    _canonical_json(value["module"]["ir"])
                                )
                                function_expected_linear_obligations = (
                                    reconstruct_linear_obligations_from_ir(
                                        bound_module, function_id
                                    )
                                )
                            except UnsupportedIRLinearVC:
                                function_expected_linear_obligations = ()
                            except (TypeError, ValueError, KeyError, OverflowError) as exc:
                                return EvidenceEnvelopeResult(
                                    "REJECTED",
                                    reason=f"cannot reconstruct linear VC from bound IR: {exc}",
                                )
                        if function_expected_linear_obligations:
                            matches = [
                                index
                                for index, (expected_kind, expected_vc) in enumerate(
                                    function_expected_linear_obligations
                                )
                                if formula == expected_vc
                                and obligation.get("kind") == expected_kind
                                and index not in function_matched_linear_vcs
                            ]
                            if not matches:
                                return EvidenceEnvelopeResult(
                                    "REJECTED",
                                    reason="linear proof formula does not match independently reconstructed IR condition or duplicates a matched condition",
                                )
                            function_matched_linear_vcs.add(matches[0])
                            linear_vc_reconstructed_any = True
                        else:
                            function_checked = False
                    else:
                        function_checked = False
            else:
                function_checked = False
                unsupported_proof_fragment = True
        if function_expected_linear_obligations:
            function_linear_vc_reconstructed = (
                function_matched_linear_vcs
                == set(range(len(function_expected_linear_obligations)))
            )
            if not function_linear_vc_reconstructed:
                function_checked = False
        signature = header_by_id.get(function_id)
        body_record = body_by_id.get(function_id)
        if signature is None or body_record is None:
            return EvidenceEnvelopeResult("REJECTED", reason="function record references missing IR")
        contract = {
            "requires": body_record.get("requires"),
            "ensures": body_record.get("ensures"),
            "result_symbol": body_record.get("result_symbol"),
        }
        if (
            function["signature"] != signature
            or function["body"] != body_record.get("body")
            or function["contract"] != contract
        ):
            return EvidenceEnvelopeResult("REJECTED", reason="function record does not match bound IR")
        # A present ownership trace is always reconstructed from bound IR.
        # Null means the producer deliberately made no ownership-proof claim.
        if function.get("ownership_trace") is not None:
            try:
                bound_module = deserialize_body_module_v03(_canonical_json(value["module"]["ir"]))
                expected_trace = extract_and_seal_ownership_trace(bound_module, function_id)
                if function["ownership_trace"] != expected_trace:
                    return EvidenceEnvelopeResult(
                        "REJECTED", reason="ownership trace does not match independently extracted IR events"
                    )
                check_sealed_ownership_trace(
                    expected_trace,
                    expected_ir_sha256=value["module"]["ir_sha256"],
                    expected_function_id=function_id,
                )
            except (TypeError, ValueError, KeyError, OverflowError) as exc:
                return EvidenceEnvelopeResult("REJECTED", reason=f"invalid ownership proof trace: {exc}")
        literal_body = function["body"]
        trivial_function = (
            function["solver_status"] == "VERIFIED"
            and function["complete"]
            and not function["unsupported"]
            and function["contract"]["requires"] == []
            and function["contract"]["ensures"] == []
            and signature.get("effects") == []
            and isinstance(literal_body, list)
            and len(literal_body) == 1
            and isinstance(literal_body[0], dict)
            and literal_body[0].get("kind") == "return"
            and isinstance(literal_body[0].get("value"), dict)
            and literal_body[0]["value"].get("kind") == "literal"
            and literal_body[0]["value"].get("type") == signature.get("result_type")
            and signature.get("result_type")
            in (
                {"kind": "primitive", "name": "Int"},
                {"kind": "primitive", "name": "Bool"},
            )
            and (
                type(literal_body[0]["value"].get("value")) is int
                if signature.get("result_type") == {"kind": "primitive", "name": "Int"}
                else type(literal_body[0]["value"].get("value")) is bool
            )
        )
        obligation_kinds = [
            item.get("kind") for item in function["obligations"]
            if isinstance(item, dict)
        ]
        linear_function = (
            function_linear_vc_reconstructed
            and obligation_kinds.count("precondition_definedness") >= 1
            and obligation_kinds.count("function_contract")
            == sum(
                kind == "function_contract"
                for kind, _formula in (function_expected_linear_obligations or ())
            )
            and obligation_kinds.count("assertion")
            == sum(
                kind == "assertion"
                for kind, _formula in (function_expected_linear_obligations or ())
            )
            and obligation_kinds.count("call_precondition")
            == sum(
                kind == "call_precondition"
                for kind, _formula in (function_expected_linear_obligations or ())
            )
            and set(obligation_kinds)
            == {
                "precondition_definedness", "function_contract",
                *(
                    {"assertion"} if "assertion" in obligation_kinds else set()
                ),
                *(
                    {"call_precondition"}
                    if "call_precondition" in obligation_kinds else set()
                ),
                *(
                    {"ownership_state"}
                    if "ownership_state" in obligation_kinds else set()
                ),
            }
            and obligation_kinds.count("ownership_state") in {0, 1}
            and all(
                isinstance(item, dict)
                and item.get("status") == "VERIFIED"
                and item.get("proof_object") is not None
                for item in function["obligations"]
            )
        )
        all_functions_checked = (
            all_functions_checked and function_checked and (trivial_function or linear_function)
        )
        expected_hashes = {
            "signature_sha256": hashlib.sha256(_canonical_json(signature).encode("utf-8")).hexdigest(),
            "body_sha256": hashlib.sha256(_canonical_json(function["body"]).encode("utf-8")).hexdigest(),
            "contract_sha256": hashlib.sha256(_canonical_json(contract).encode("utf-8")).hexdigest(),
        }
        if any(function[key] != digest for key, digest in expected_hashes.items()):
            return EvidenceEnvelopeResult("REJECTED", reason="function evidence hash mismatch")

    if all_functions_checked:
        return EvidenceEnvelopeResult(
            "CHECKED",
            artifact=value,
            reason="all trivial functions or supported linear functions passed independent IR-bound checking",
        )
    if linear_proof_checked and linear_vc_reconstructed_any:
        reason = (
            "supported linear proof objects and their verification conditions passed "
            "independent reconstruction from bound typed IR; other evidence remains UNKNOWN"
        )
    elif linear_proof_checked:
        reason = (
            "linear arithmetic proof objects passed independent checking, but their "
            "verification conditions are outside the supported IR reconstruction profile"
        )
    elif unsupported_proof_fragment:
        reason = (
            "evidence is structurally valid but contains unsupported proof logic; "
            "independent function verification remains UNKNOWN"
        )
    else:
        reason = (
            "IR and function hashes verified; no supported independent proof object "
            "covers every obligation"
        )
    return EvidenceEnvelopeResult("UNKNOWN", artifact=value, reason=reason)
