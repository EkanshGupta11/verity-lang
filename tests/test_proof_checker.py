from __future__ import annotations

import pytest

from verity.verification.proof_checker import (
    check_farkas_certificate,
    check_farkas_certificate_json,
)


def _contradiction_certificate() -> dict[str, object]:
    # x <= 0 and -x <= -1 imply 0 <= -1.
    return {
        "kind": "farkas-linear-rational-v1",
        "variables": ["x"],
        "constraints": [
            {"coefficients": {"x": [1, 1]}, "bound": [0, 1]},
            {"coefficients": {"x": [-1, 1]}, "bound": [-1, 1]},
        ],
        "multipliers": [[1, 1], [1, 1]],
    }


def test_independent_checker_accepts_exact_farkas_contradiction() -> None:
    assert check_farkas_certificate(_contradiction_certificate()) is True


def test_independent_checker_accepts_rational_nonnegative_multipliers() -> None:
    certificate = _contradiction_certificate()
    certificate["multipliers"] = [[2, 3], [2, 3]]
    assert check_farkas_certificate(certificate) is True


def test_independent_checker_rejects_negative_multiplier() -> None:
    certificate = _contradiction_certificate()
    certificate["multipliers"] = [[1, 1], [-1, 1]]
    with pytest.raises(ValueError, match="non-negative"):
        check_farkas_certificate(certificate)


def test_independent_checker_rejects_non_contradictory_combination() -> None:
    certificate = _contradiction_certificate()
    certificate["constraints"][1]["bound"] = [0, 1]  # type: ignore[index]
    with pytest.raises(ValueError, match="contradiction"):
        check_farkas_certificate(certificate)


def test_independent_checker_rejects_uneliminated_variable() -> None:
    certificate = _contradiction_certificate()
    certificate["multipliers"] = [[1, 1], [0, 1]]
    with pytest.raises(ValueError, match="eliminate"):
        check_farkas_certificate(certificate)


@pytest.mark.parametrize(
    "bad_fraction",
    ([1, 0], [1], [True, 1], [1, 1, 1], "1/1"),
)
def test_independent_checker_rejects_malformed_exact_fractions(bad_fraction) -> None:
    certificate = _contradiction_certificate()
    certificate["multipliers"][0] = bad_fraction  # type: ignore[index]
    with pytest.raises(ValueError):
        check_farkas_certificate(certificate)


def test_independent_checker_rejects_unknown_fields() -> None:
    certificate = _contradiction_certificate()
    certificate["solver_says_unsat"] = True
    with pytest.raises(ValueError, match="fields"):
        check_farkas_certificate(certificate)


def test_independent_checker_does_not_accept_a_solver_claim_as_a_proof() -> None:
    with pytest.raises(ValueError, match="fields"):
        check_farkas_certificate({"solver_status": "unsat"})

def test_sealed_farkas_certificate_is_canonical_and_checkable() -> None:
    from verity.verification.proof_checker import (
        check_sealed_farkas_certificate,
        seal_farkas_certificate,
    )

    certificate = _contradiction_certificate()
    record = seal_farkas_certificate(certificate)
    assert check_sealed_farkas_certificate(record) is True
    assert record["certificate_sha256"] == seal_farkas_certificate(
        dict(reversed(list(certificate.items())))
    )["certificate_sha256"]


def test_sealed_farkas_certificate_rejects_tampered_certificate() -> None:
    from verity.verification.proof_checker import (
        check_sealed_farkas_certificate,
        seal_farkas_certificate,
    )

    record = seal_farkas_certificate(_contradiction_certificate())
    record["certificate"]["constraints"][0]["bound"] = [1, 1]  # type: ignore[index]
    with pytest.raises(ValueError, match="digest mismatch"):
        check_sealed_farkas_certificate(record)


def test_sealed_farkas_certificate_rejects_malformed_digest() -> None:
    from verity.verification.proof_checker import (
        check_sealed_farkas_certificate,
        seal_farkas_certificate,
    )

    record = seal_farkas_certificate(_contradiction_certificate())
    record["certificate_sha256"] = "g" * 64
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        check_sealed_farkas_certificate(record)


def test_sealed_farkas_certificate_rejects_unknown_record_fields() -> None:
    from verity.verification.proof_checker import (
        check_sealed_farkas_certificate,
        seal_farkas_certificate,
    )

    record = seal_farkas_certificate(_contradiction_certificate())
    record["solver_status"] = "unsat"
    with pytest.raises(ValueError, match="fields"):
        check_sealed_farkas_certificate(record)



def test_independent_checker_accepts_strict_json_certificate() -> None:
    import json

    assert check_farkas_certificate_json(
        json.dumps(_contradiction_certificate()).encode("utf-8")
    ) is True


def test_independent_checker_rejects_duplicate_json_keys() -> None:
    raw = (
        '{"kind":"farkas-linear-rational-v1","kind":"farkas-linear-rational-v1",'
        '"variables":[],"constraints":[{"coefficients":{},"bound":[-1,1]}],'
        '"multipliers":[[1,1]]}'
    )
    with pytest.raises(ValueError, match="duplicate JSON"):
        check_farkas_certificate_json(raw)


def test_independent_checker_enforces_json_byte_limit() -> None:
    with pytest.raises(OverflowError, match="byte limit"):
        check_farkas_certificate_json(" " * 32, max_bytes=16)


def test_independent_checker_enforces_json_nesting_limit() -> None:
    raw = (
        '{"kind":"farkas-linear-rational-v1","variables":[],"constraints":['
        '{"coefficients":{},"bound":[-1,1]}],"multipliers":[[[[1]]]]}'
    )
    with pytest.raises(OverflowError, match="nesting limit"):
        check_farkas_certificate_json(raw, max_depth=4)


def test_independent_checker_rejects_nonstandard_json_constants() -> None:
    raw = (
        '{"kind":"farkas-linear-rational-v1","variables":[],"constraints":['
        '{"coefficients":{},"bound":[NaN,1]}],"multipliers":[[1,1]]}'
    )
    with pytest.raises(ValueError, match="non-standard JSON"):
        check_farkas_certificate_json(raw)

def test_independent_checker_requires_text_or_bytes_json_input() -> None:
    with pytest.raises(TypeError, match="text or bytes"):
        check_farkas_certificate_json(123)  # type: ignore[arg-type]


def _linear_obligation() -> dict[str, object]:
    return {
        "schema": "verity-linear-obligation",
        "schema_version": 1,
        "condition_sha256": "a" * 64,
        "variables": ["x"],
        "constraints": [
            {"coefficients": {"x": [1, 1]}, "bound": [0, 1]},
            {"coefficients": {"x": [-1, 1]}, "bound": [-1, 1]},
        ],
    }


def test_bound_farkas_proof_checks_obligation_and_condition_binding() -> None:
    from verity.verification.proof_checker import (
        check_bound_farkas_obligation,
        seal_farkas_obligation,
    )

    record = seal_farkas_obligation(_linear_obligation(), _contradiction_certificate())
    assert check_bound_farkas_obligation(
        record, expected_condition_sha256="a" * 64
    ) is True


def test_bound_farkas_proof_rejects_wrong_condition_digest() -> None:
    from verity.verification.proof_checker import (
        check_bound_farkas_obligation,
        seal_farkas_obligation,
    )

    record = seal_farkas_obligation(_linear_obligation(), _contradiction_certificate())
    with pytest.raises(ValueError, match="different condition"):
        check_bound_farkas_obligation(record, expected_condition_sha256="b" * 64)


def test_bound_farkas_proof_rejects_detached_certificate_constraints() -> None:
    from verity.verification.proof_checker import (
        check_bound_farkas_obligation,
        seal_farkas_obligation,
    )

    record = seal_farkas_obligation(_linear_obligation(), _contradiction_certificate())
    record["certificate"]["constraints"][0]["bound"] = [1, 1]  # type: ignore[index]
    with pytest.raises(ValueError, match="certificate digest mismatch"):
        check_bound_farkas_obligation(record, expected_condition_sha256="a" * 64)


def test_bound_farkas_proof_rejects_modified_obligation() -> None:
    from verity.verification.proof_checker import (
        check_bound_farkas_obligation,
        seal_farkas_obligation,
    )

    record = seal_farkas_obligation(_linear_obligation(), _contradiction_certificate())
    record["obligation"]["constraints"][0]["bound"] = [1, 1]  # type: ignore[index]
    with pytest.raises(ValueError, match="obligation digest mismatch"):
        check_bound_farkas_obligation(record, expected_condition_sha256="a" * 64)


def test_bound_farkas_proof_rejects_certificate_not_matching_obligation() -> None:
    from verity.verification.proof_checker import seal_farkas_obligation

    certificate = _contradiction_certificate()
    certificate["constraints"][0]["bound"] = [1, 1]  # type: ignore[index]
    with pytest.raises(ValueError, match="do not match obligation"):
        seal_farkas_obligation(_linear_obligation(), certificate)

def test_fourier_motzkin_generates_checkable_farkas_certificate() -> None:
    from verity.verification.proof_checker import generate_farkas_certificate

    constraints = [
        {"coefficients": {"x": [1, 1], "y": [1, 1]}, "bound": [0, 1]},
        {"coefficients": {"x": [-1, 1]}, "bound": [-1, 1]},
        {"coefficients": {"y": [-1, 1]}, "bound": [-1, 1]},
    ]
    certificate = generate_farkas_certificate(["x", "y"], constraints)
    assert certificate is not None
    assert check_farkas_certificate(certificate) is True


def test_fourier_motzkin_returns_none_for_feasible_system() -> None:
    from verity.verification.proof_checker import generate_farkas_certificate

    constraints = [
        {"coefficients": {"x": [1, 1]}, "bound": [2, 1]},
        {"coefficients": {"x": [-1, 1]}, "bound": [2, 1]},
    ]
    assert generate_farkas_certificate(["x"], constraints) is None


def test_fourier_motzkin_enforces_intermediate_row_limit() -> None:
    from verity.verification.proof_checker import generate_farkas_certificate

    constraints = [
        {"coefficients": {"x": [1, 1], "y": [1, 1]}, "bound": [0, 1]},
        {"coefficients": {"x": [1, 1], "z": [1, 1]}, "bound": [0, 1]},
        {"coefficients": {"x": [-1, 1]}, "bound": [0, 1]},
        {"coefficients": {"x": [-1, 1], "z": [-1, 1]}, "bound": [0, 1]},
    ]
    with pytest.raises(OverflowError, match="row limit"):
        generate_farkas_certificate(["x", "y", "z"], constraints, max_rows=1)

def test_linear_vc_reconstructs_negated_goal_and_checks_farkas_proof() -> None:
    from verity.verification.proof_checker import (
        check_linear_vc_proof,
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    variable = {"kind": "var", "name": "x"}
    zero = {"kind": "int", "value": 0}
    one = {"kind": "int", "value": 1}
    vc = seal_linear_vc(
        ["x"],
        [{"op": "le", "left": variable, "right": zero}],
        {"op": "lt", "left": variable, "right": one},
    )
    certificate = generate_linear_vc_certificate(vc)
    assert certificate is not None
    assert check_linear_vc_proof(vc, certificate) is True


def test_linear_vc_proves_closed_integer_arithmetic_tautology() -> None:
    from verity.verification.proof_checker import (
        check_linear_vc_proof,
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    variable = {"kind": "var", "name": "x"}
    successor = {
        "kind": "add",
        "left": variable,
        "right": {"kind": "int", "value": 1},
    }
    vc = seal_linear_vc(
        ["x"], [], {"op": "lt", "left": variable, "right": successor}
    )
    certificate = generate_linear_vc_certificate(vc)
    assert certificate is not None
    assert check_linear_vc_proof(vc, certificate) is True


def test_linear_vc_returns_no_certificate_for_false_goal() -> None:
    from verity.verification.proof_checker import (
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    variable = {"kind": "var", "name": "x"}
    zero = {"kind": "int", "value": 0}
    vc = seal_linear_vc(
        ["x"],
        [{"op": "le", "left": variable, "right": zero}],
        {"op": "lt", "left": variable, "right": zero},
    )
    assert generate_linear_vc_certificate(vc) is None


def test_linear_vc_rejects_mutated_condition_digest() -> None:
    from verity.verification.proof_checker import (
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    variable = {"kind": "var", "name": "x"}
    vc = seal_linear_vc(
        ["x"], [], {"op": "lt", "left": variable, "right": {"kind": "int", "value": 1}}
    )
    vc["goal"] = {"op": "gt", "left": variable, "right": {"kind": "int", "value": 1}}
    with pytest.raises(ValueError, match="condition digest mismatch"):
        generate_linear_vc_certificate(vc)


def test_linear_vc_rejects_certificate_for_different_formula() -> None:
    from verity.verification.proof_checker import (
        check_linear_vc_proof,
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    variable = {"kind": "var", "name": "x"}
    vc = seal_linear_vc(
        ["x"],
        [{"op": "le", "left": variable, "right": {"kind": "int", "value": 0}}],
        {"op": "lt", "left": variable, "right": {"kind": "int", "value": 1}},
    )
    certificate = generate_linear_vc_certificate(vc)
    assert certificate is not None
    certificate["constraints"][0]["bound"] = [1, 1]  # type: ignore[index]
    with pytest.raises(ValueError, match="do not prove this linear VC"):
        check_linear_vc_proof(vc, certificate)


def test_linear_vc_rejects_undeclared_and_nonlinear_expressions() -> None:
    from verity.verification.proof_checker import (
        linear_vc_constraints,
        seal_linear_vc,
    )

    undeclared = seal_linear_vc(
        ["x"], [],
        {"op": "le", "left": {"kind": "var", "name": "y"}, "right": {"kind": "int", "value": 0}},
    )
    with pytest.raises(ValueError, match="undeclared"):
        linear_vc_constraints(undeclared)

    nonlinear = seal_linear_vc(
        ["x"], [],
        {
            "op": "le",
            "left": {
                "kind": "mul",
                "left": {"kind": "var", "name": "x"},
                "right": {"kind": "var", "name": "x"},
            },
            "right": {"kind": "int", "value": 0},
        },
    )
    with pytest.raises(ValueError, match="unsupported linear expression"):
        linear_vc_constraints(nonlinear)

def test_linear_vc_generates_certificate_for_closed_true_comparison() -> None:
    from verity.verification.proof_checker import (
        check_linear_vc_proof,
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    vc = seal_linear_vc(
        [],
        [],
        {
            "op": "lt",
            "left": {"kind": "int", "value": 1},
            "right": {"kind": "int", "value": 2},
        },
    )
    certificate = generate_linear_vc_certificate(vc)
    assert certificate is not None
    assert check_linear_vc_proof(vc, certificate) is True

def test_linear_vc_proof_json_entrypoint_checks_certificate() -> None:
    import json

    from verity.verification.proof_checker import (
        check_linear_vc_proof_json,
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    variable = {"kind": "var", "name": "x"}
    vc = seal_linear_vc(
        ["x"],
        [{"op": "le", "left": variable, "right": {"kind": "int", "value": 0}}],
        {"op": "lt", "left": variable, "right": {"kind": "int", "value": 1}},
    )
    certificate = generate_linear_vc_certificate(vc)
    assert certificate is not None
    payload = json.dumps({"vc": vc, "certificate": certificate})
    assert check_linear_vc_proof_json(payload) is True


def test_linear_vc_proof_json_rejects_duplicate_keys() -> None:
    from verity.verification.proof_checker import check_linear_vc_proof_json

    with pytest.raises(ValueError, match="duplicate JSON"):
        check_linear_vc_proof_json('{"vc":{},"vc":{},"certificate":{}}')


def test_linear_vc_proof_json_enforces_size_and_depth_limits() -> None:
    from verity.verification.proof_checker import check_linear_vc_proof_json

    with pytest.raises(OverflowError, match="byte limit"):
        check_linear_vc_proof_json(" " * 32, max_bytes=16)
    with pytest.raises(OverflowError, match="nesting limit"):
        check_linear_vc_proof_json('{"vc":{"x":{"y":1}},"certificate":{}}', max_depth=2)


def test_bound_farkas_proof_json_entrypoint_checks_condition_binding() -> None:
    import json

    from verity.verification.proof_checker import (
        check_bound_farkas_obligation_json,
        seal_farkas_obligation,
    )

    record = seal_farkas_obligation(_linear_obligation(), _contradiction_certificate())
    assert check_bound_farkas_obligation_json(
        json.dumps(record),
        expected_condition_sha256="a" * 64,
    ) is True


def test_bound_farkas_proof_json_rejects_duplicate_keys() -> None:
    from verity.verification.proof_checker import check_bound_farkas_obligation_json

    raw = '{"schema":"verity-bound-farkas-proof","schema":"verity-bound-farkas-proof"}'
    with pytest.raises(ValueError, match="duplicate JSON"):
        check_bound_farkas_obligation_json(
            raw, expected_condition_sha256="a" * 64
        )


def test_bound_farkas_proof_json_enforces_size_and_depth_limits() -> None:
    from verity.verification.proof_checker import check_bound_farkas_obligation_json

    with pytest.raises(OverflowError, match="byte limit"):
        check_bound_farkas_obligation_json(
            " " * 32, expected_condition_sha256="a" * 64, max_bytes=16
        )
    with pytest.raises(OverflowError, match="nesting limit"):
        check_bound_farkas_obligation_json(
            '{"outer":{"inner":{"deep":1}}}',
            expected_condition_sha256="a" * 64,
            max_depth=2,
        )


def test_bound_farkas_proof_json_rejects_invalid_utf8() -> None:
    from verity.verification.proof_checker import check_bound_farkas_obligation_json

    with pytest.raises(ValueError, match="UTF-8"):
        check_bound_farkas_obligation_json(
            b"\xff", expected_condition_sha256="a" * 64
        )


def test_independent_checker_bounds_intermediate_fraction_growth() -> None:
    certificate = _contradiction_certificate()
    huge = 1 << 3000
    certificate["constraints"][0]["coefficients"]["x"] = [huge, 1]  # type: ignore[index]
    certificate["multipliers"][0] = [huge, 1]  # type: ignore[index]
    with pytest.raises(OverflowError, match="combined coefficient"):
        check_farkas_certificate(certificate)


def test_fourier_motzkin_bounds_intermediate_fraction_growth() -> None:
    from verity.verification.proof_checker import generate_farkas_certificate

    huge = 1 << 3000
    constraints = [
        {
            "coefficients": {"x": [huge, 1], "y": [huge, 1]},
            "bound": [0, 1],
        },
        {
            "coefficients": {"x": [-huge, 1], "y": [huge, 1]},
            "bound": [0, 1],
        },
    ]
    with pytest.raises(OverflowError, match="Fourier-Motzkin coefficient"):
        generate_farkas_certificate(["x", "y"], constraints)


def test_linear_expression_bounds_intermediate_fraction_growth() -> None:
    from verity.verification.proof_checker import linear_vc_constraints, seal_linear_vc

    huge = 1 << 3000
    expression = {
        "kind": "scale",
        "factor": huge,
        "value": {
            "kind": "scale",
            "factor": huge,
            "value": {"kind": "var", "name": "x"},
        },
    }
    vc = seal_linear_vc(
        ["x"],
        [],
        {"op": "le", "left": expression, "right": {"kind": "int", "value": 0}},
    )
    with pytest.raises(OverflowError, match="scaled linear coefficient"):
        linear_vc_constraints(vc)


def test_comparison_normalization_bounds_fraction_growth() -> None:
    from verity.verification.proof_checker import linear_vc_constraints, seal_linear_vc

    huge = 1 << 4095
    left = {
        "kind": "scale",
        "factor": huge,
        "value": {"kind": "var", "name": "x"},
    }
    right = {
        "kind": "scale",
        "factor": -huge,
        "value": {"kind": "var", "name": "x"},
    }
    vc = seal_linear_vc(["x"], [], {"op": "le", "left": left, "right": right})
    with pytest.raises(OverflowError, match="comparison coefficient"):
        linear_vc_constraints(vc)



def test_linear_vc_certificate_mutation_matrix_is_fail_closed() -> None:
    from copy import deepcopy

    from verity.verification.proof_checker import (
        check_linear_vc_proof,
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    variable = {"kind": "var", "name": "x"}
    vc = seal_linear_vc(
        ["x"],
        [{"op": "le", "left": variable, "right": {"kind": "int", "value": 0}}],
        {"op": "lt", "left": variable, "right": {"kind": "int", "value": 1}},
    )
    original = generate_linear_vc_certificate(vc)
    assert original is not None
    assert check_linear_vc_proof(vc, original)

    mutations = []
    changed = deepcopy(original)
    changed["kind"] = "forged-farkas"
    mutations.append(changed)

    changed = deepcopy(original)
    changed["variables"] = []
    mutations.append(changed)

    changed = deepcopy(original)
    changed["constraints"][0]["bound"] = [1, 1]
    mutations.append(changed)

    changed = deepcopy(original)
    changed["multipliers"][0] = [0, 1]
    mutations.append(changed)

    for forged in mutations:
        with pytest.raises((TypeError, ValueError)):
            check_linear_vc_proof(vc, forged)



def test_linear_vc_json_entrypoint_survives_deterministic_mutation_fuzz() -> None:
    import json

    from verity.verification.proof_checker import (
        check_linear_vc_proof_json,
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    variable = {"kind": "var", "name": "x"}
    vc = seal_linear_vc(
        ["x"],
        [{"op": "le", "left": variable, "right": {"kind": "int", "value": 0}}],
        {"op": "lt", "left": variable, "right": {"kind": "int", "value": 1}},
    )
    certificate = generate_linear_vc_certificate(vc)
    assert certificate is not None
    raw = json.dumps({"vc": vc, "certificate": certificate}, separators=(",", ":"))
    assert check_linear_vc_proof_json(raw)

    step = max(1, len(raw) // 64)
    mutations = [
        raw[:index] + replacement + raw[index + 1:]
        for index in range(0, len(raw), step)
        for replacement in ("!", "0", "x")
    ]
    for mutated in mutations:
        try:
            result = check_linear_vc_proof_json(mutated)
        except (TypeError, ValueError, OverflowError, RecursionError):
            continue
        assert type(result) is bool

