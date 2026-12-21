from __future__ import annotations

from dataclasses import replace

from verity.frontend.ast import SourceSpan
from verity.frontend.parser import parse_ast
from verity.ir import SymbolId
from verity.ir_v03 import (
    ConstructorId,
    FunctionId,
    IRConstructorHeaderV03,
    IRFunctionHeaderV03,
    IRModuleV03,
)
from verity.ir_v03_body import (
    IRV03Binary,
    IRV03Binding,
    IRV03BodyModule,
    IRV03Borrow,
    IRV03Call,
    IRV03Compare,
    IRV03ConstructorPattern,
    IRV03FunctionBody,
    IRV03Literal,
    IRV03Match,
    IRV03MatchCase,
    IRV03Release,
    IRV03Return,
    IRV03Variable,
)
from verity.ir_v03_lowering import lower_ast_v03
from verity.types import INT, AppliedType, TypeConstructorInfo, TypeVariable
from verity.verification.recursive_v03 import validate_structural_recursion_v03
from verity.verification.smt import _ADTContext, _load_z3, verify_body_module_v03


def _verify(source: str):
    return verify_body_module_v03(lower_ast_v03(parse_ast(source)))


def test_v03_z3_verifies_primitive_contracts() -> None:
    report = _verify(
        """module v03_identity

fn identity(value: Int) -> Int:
    requires value >= 0
    ensures result == value
    return value
"""
    )
    assert report.status == "VERIFIED", (report.to_data(), report.functions[0].unsupported)
    assert report.functions[0].status == "VERIFIED"


def test_v03_z3_finds_false_postcondition_counterexample() -> None:
    report = _verify(
        """module v03_false

fn wrong(value: Int) -> Int:
    ensures result > value
    return value
"""
    )
    function = report.functions[0]
    assert function.status == "FAILED"
    failed = next(
        item for item in function.obligations
        if item.kind == "function_contract"
    )
    assert failed.status == "FAILED"
    assert failed.counterexample
    assert any("symbol 0" in name for name, _ in failed.counterexample)


def test_v03_z3_uses_refined_parameter_types_as_preconditions() -> None:
    report = _verify(
        """module v03_refined_parameter

fn positive(value: Int where value > 0) -> Int:
    requires value > 0
    ensures result > 0
    return value
"""
    )
    assert report.status == "VERIFIED"


def test_v03_z3_discharges_local_refinement_obligations() -> None:
    valid = _verify(
        """module v03_local_refinement

fn positive(value: Int) -> Int:
    requires value > 0
    let checked: Int where value > 0 = value
    return checked
"""
    )
    invalid = _verify(
        """module v03_local_refinement_bad

fn positive(value: Int) -> Int:
    let checked: Int where value > 0 = value
    return checked
"""
    )
    assert valid.status == "VERIFIED"
    assert invalid.status == "FAILED"


def test_v03_z3_proves_invariant_based_mutable_loops() -> None:
    report = _verify(
        """module v03_countdown

fn countdown(value: Int) -> Int:
    requires value >= 0
    var count: Int = value
    while count > 0:
        invariant count >= 0
        count = count - 1
    return count
"""
    )
    assert report.status == "VERIFIED"
    assert {
        item.kind
        for item in report.functions[0].obligations
    } >= {
        "loop_guard_definedness",
        "loop_invariant_preservation",
        "loop_exit",
    }


def test_v03_z3_keeps_calls_and_adt_matches_unknown() -> None:
    call = _verify(
        """module v03_calls

fn increment(value: Int) -> Int:
    return value + 1

fn main(value: Int) -> Int:
    return increment(value)
"""
    )
    match = _verify(
        """module v03_match

type Maybe[T] = Empty | Full(value: T)

fn unwrap(value: Maybe[Int]) -> Int:
    match value:
        case Full(item):
            return item
        case Empty:
            return 0
"""
    )
    assert call.status == "VERIFIED"
    assert match.status == "VERIFIED"


def test_v03_z3_keeps_string_theory_unknown() -> None:
    report = _verify(
        """module v03_string

fn identity(value: String) -> String:
    ensures result == value
    return value
"""
    )
    assert report.status == "UNKNOWN"
    assert not report.functions[0].complete



def test_v03_loop_invariant_definedness_is_rechecked_after_assignment() -> None:
    report = _verify(
        """module v03_loop_definedness

fn break_invariant(value: Int) -> Int:
    requires value > 0
    var divisor: Int = value
    while divisor > 0:
        invariant 10 // divisor >= 0
        divisor = 0
    return divisor
"""
    )
    function = report.functions[0]
    assert function.status == "FAILED"
    failed = [
        item for item in function.obligations
        if item.status == "FAILED"
    ]
    assert failed
    assert any(item.kind == "loop_invariant_preservation" for item in failed)


def test_v03_reports_division_by_zero_as_a_failed_definedness_obligation() -> None:
    report = _verify(
        """module v03_division_definedness

fn quotient(value: Int) -> Int:
    return 10 // value
"""
    )
    function = report.functions[0]
    assert function.status == "FAILED"
    obligation = next(
        item for item in function.obligations
        if item.status == "FAILED"
    )
    assert obligation.counterexample
    assert any(value == 0 for _, value in obligation.counterexample)


def test_v03_short_circuit_definedness_does_not_evaluate_unneeded_rhs() -> None:
    report = _verify(
        """module v03_short_circuit

fn guarded_division(value: Int) -> Bool:
    return value != 0 and 10 // value > 0
"""
    )
    assert report.status == "VERIFIED"


def test_v03_rejects_loop_invariant_that_is_not_established_on_entry() -> None:
    report = _verify(
        """module v03_loop_initialization

fn bad_initial_state(value: Int) -> Int:
    var count: Int = value
    while count > 0:
        invariant count >= 0
        count = count - 1
    return count
"""
    )
    function = report.functions[0]
    assert function.status == "FAILED"
    assert any(
        item.kind == "function_contract" and item.status == "FAILED"
        for item in function.obligations
    )


def test_v03_proves_branch_sensitive_assignments() -> None:
    valid = _verify(
        """module v03_branch_valid

fn choose(value: Int) -> Int:
    ensures result >= 1
    var output: Int = 0
    if value > 0:
        output = 1
    else:
        output = 2
    return output
"""
    )
    invalid = _verify(
        """module v03_branch_invalid

fn choose(value: Int) -> Int:
    ensures result >= 1
    var output: Int = 0
    if value > 0:
        output = 1
    else:
        output = 0
    return output
"""
    )
    assert valid.status == "VERIFIED"
    assert invalid.status == "FAILED"


def test_v03_integer_floor_division_matches_python_negative_operand_semantics() -> None:
    report = _verify(
        """module v03_floor_division

fn negative_division() -> Int:
    ensures result == -4
    return 10 // -3
"""
    )
    assert report.status == "VERIFIED"


def test_v03_modulo_definedness_and_negative_divisor_semantics() -> None:
    report = _verify(
        """module v03_modulo

fn negative_modulo() -> Int:
    ensures result == -2
    return 10 % -3
"""
    )
    assert report.status == "VERIFIED"

def test_v03_verifies_supported_call_expression_contexts_and_fails_assertions() -> None:
    sources = (
        ("""module v03_call_binding

fn helper(value: Int) -> Int:
    ensures result == value + 1
    return value + 1

fn caller(value: Int) -> Int:
    let output: Int = helper(value)
    return output
""", "VERIFIED"),
        ("""module v03_call_assertion

fn helper(value: Int) -> Bool:
    return value > 0

fn caller(value: Int) -> Int:
    assert helper(value)
    return value
""", "FAILED"),
        ("""module v03_call_return

fn helper(value: Int) -> Int:
    return value + 1

fn caller(value: Int) -> Int:
    return helper(value)
""", "VERIFIED"),
        ("""module v03_call_nested

fn helper(value: Int) -> Int:
    return value + 1

fn caller(value: Int) -> Int:
    return helper(value) + 1
""", "VERIFIED"),
    )

    for source, expected in sources:
        report = _verify(source)
        caller = next(item for item in report.functions if item.function == "caller")
        assert caller.status == expected


def test_v03_keeps_calls_in_loop_invariants_unknown() -> None:
    report = _verify(
        """module v03_call_loop_invariant

fn helper(value: Int) -> Bool:
    return value >= 0

fn caller(value: Int) -> Int:
    var count: Int = value
    while count > 0:
        invariant helper(count)
        count = count - 1
    return count
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "UNKNOWN"
    assert not caller.complete
    assert caller.unsupported
    assert any("unambiguous equality determining the call result" in item for item in caller.unsupported)


def test_v03_checks_call_preconditions_in_loop_guards() -> None:
    report = _verify(
        """module v03_loop_guard_call_precondition

fn positive(value: Int) -> Bool:
    requires value > 0
    return true

fn caller(value: Int) -> Int:
    requires value >= 0
    var count: Int = value
    while positive(count):
        invariant count >= 0
        count = count - 1
    return count
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "FAILED"
    assert any(
        item.kind == "loop_guard_definedness" and item.status == "FAILED"
        for item in caller.obligations
    )


def test_v03_does_not_trust_a_failed_callee_contract_as_an_axiom() -> None:
    report = _verify(
        """module v03_failed_callee

fn helper(value: Int) -> Int:
    ensures result == value + 1
    return value

fn caller(value: Int) -> Int:
    ensures result > value
    return helper(value)
"""
    )
    helper = next(item for item in report.functions if item.function == "helper")
    caller = next(item for item in report.functions if item.function == "caller")
    assert helper.status == "FAILED"
    assert caller.status == "UNKNOWN"
    assert report.status == "FAILED"


def test_v03_keeps_recursive_and_mutually_recursive_calls_unknown() -> None:
    recursive = _verify(
        """module v03_recursive

fn countdown(value: Int) -> Int:
    requires value >= 0
    ensures result >= 0
    if value == 0:
        return 0
    else:
        return countdown(value - 1)
"""
    )
    mutual = _verify(
        """module v03_mutual

fn left(value: Int) -> Int:
    return right(value)

fn right(value: Int) -> Int:
    return left(value)
"""
    )
    for report in (recursive, mutual):
        assert report.status == "UNKNOWN"
        assert all(item.status == "UNKNOWN" for item in report.functions)



def test_v03_z3_composes_verified_pure_call_preconditions_and_postconditions() -> None:
    report = _verify(
        """module v03_modular_calls

fn positive(value: Int) -> Int:
    requires value > 0
    ensures result > 0
    return value

fn caller(value: Int) -> Int:
    requires value > 0
    ensures result > 0
    return positive(value)
"""
    )
    assert report.status == "VERIFIED"
    assert {item.function for item in report.functions} == {"positive", "caller"}
    assert all(item.status == "VERIFIED" for item in report.functions)


def test_v03_z3_does_not_assume_a_callee_precondition_without_proving_it() -> None:
    report = _verify(
        """module v03_unproved_call_precondition

fn positive(value: Int) -> Int:
    requires value > 0
    ensures result > 0
    return value

fn caller(value: Int) -> Int:
    ensures result > 0
    return positive(value)
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "FAILED"
    assert any(item.status == "FAILED" for item in caller.obligations)


def test_v03_z3_keeps_recursive_modular_calls_unknown() -> None:
    report = _verify(
        """module v03_recursive_call

fn recursive(value: Int) -> Int:
    requires value >= 0
    ensures result >= 0
    if value == 0:
        return 0
    else:
        return recursive(value - 1)
"""
    )
    assert report.status == "UNKNOWN"
    assert report.functions[0].status == "UNKNOWN"
    assert any("recursive" in item for item in report.functions[0].unsupported)


def test_v03_modular_calls_do_not_strengthen_weak_callee_postconditions() -> None:
    report = _verify(
        """module v03_weak_callee_contract

fn helper(value: Int) -> Int:
    ensures result >= value
    return value + 1

fn caller(value: Int) -> Int:
    ensures result > value
    return helper(value)
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "FAILED"
    assert any(item.status == "FAILED" for item in caller.obligations)


def test_v03_modular_calls_allocate_distinct_results_and_compose_nested_calls() -> None:
    report = _verify(
        """module v03_distinct_call_results

fn increment(value: Int) -> Int:
    ensures result == value + 1
    return value + 1

fn caller(value: Int) -> Int:
    ensures result == value + 3
    let first: Int = increment(value)
    let second: Int = increment(first)
    return increment(second)
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "VERIFIED"


def test_v03_modular_calls_check_argument_definedness() -> None:
    report = _verify(
        """module v03_call_argument_definedness

fn identity(value: Int) -> Int:
    return value

fn caller(value: Int) -> Int:
    return identity(10 // value)
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "FAILED"
    assert any(item.status == "FAILED" for item in caller.obligations)



def test_v03_z3_verifies_adt_constructor_and_exhaustive_match_contracts() -> None:
    report = _verify(
        """module v03_adt_match_proof

type Maybe[T] = Empty | Full(value: T)

fn unwrap_five(value: Maybe[Int]) -> Int:
    requires value == Full(5)
    ensures result == 5
    match value:
        case Full(item):
            return item
        case Empty:
            return 0
"""
    )
    assert report.status == "VERIFIED", report.to_data()
    assert report.functions[0].status == "VERIFIED"


def test_v03_z3_verifies_builtin_option_constructor_and_match_contracts() -> None:
    report = _verify(
        """module v03_option_match_proof

fn unwrap_four(value: Option[Int]) -> Int:
    requires value == Some(4)
    ensures result == 4
    match value:
        case Some(item):
            return item
        case None:
            return 0
"""
    )
    assert report.status == "VERIFIED", report.to_data()



def test_v03_verifies_generic_pure_calls_for_concrete_instantiations() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    type_parameter = TypeVariable("T")
    identity_header = IRFunctionHeaderV03(
        FunctionId(0),
        "identity",
        ("T",),
        (type_parameter,),
        type_parameter,
        frozenset(),
        span,
    )
    caller_header = IRFunctionHeaderV03(
        FunctionId(1), "caller", (), (INT,), INT, frozenset(), span
    )
    identity_body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (IRV03Return(IRV03Variable(SymbolId(0), type_parameter, span), span),),
        ensures=(
            IRV03Compare(
                "==",
                IRV03Variable(SymbolId(1), type_parameter, span),
                IRV03Variable(SymbolId(0), type_parameter, span),
                span,
            ),
        ),
        result_symbol=SymbolId(1),
    )
    call = IRV03Call(
        FunctionId(0),
        (INT,),
        (IRV03Variable(SymbolId(2), INT, span),),
        INT,
        frozenset(),
        span,
    )
    caller_body = IRV03FunctionBody(
        FunctionId(1),
        (SymbolId(2),),
        (IRV03Return(call, span),),
        ensures=(
            IRV03Compare(
                "==",
                IRV03Variable(SymbolId(3), INT, span),
                IRV03Variable(SymbolId(2), INT, span),
                span,
            ),
        ),
        result_symbol=SymbolId(3),
    )
    module = IRV03BodyModule(
        IRModuleV03(
            "generic_call_test",
            (),
            (),
            (identity_header, caller_header),
        ),
        (identity_body, caller_body),
    )

    report = verify_body_module_v03(module)

    assert report.status == "VERIFIED", [
        (item.function, item.status, item.unsupported) for item in report.functions
    ]
    assert all(item.status == "VERIFIED" for item in report.functions)



def test_v03_verifier_reports_validated_ownership_state_checks() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    borrow_type = AppliedType("Borrow", (INT,))
    header = IRFunctionHeaderV03(
        FunctionId(0), "borrow_then_release", (), (INT,), INT, frozenset(), span
    )
    body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (
            IRV03Binding(
                SymbolId(1),
                borrow_type,
                False,
                IRV03Borrow(SymbolId(0), False, borrow_type, span),
                span,
            ),
            IRV03Release(SymbolId(1), span),
            IRV03Return(IRV03Variable(SymbolId(0), INT, span), span),
        ),
        result_symbol=SymbolId(2),
    )
    module = IRV03BodyModule(
        IRModuleV03("ownership_proof", (), (), (header,)),
        (body,),
    )

    report = verify_body_module_v03(module)

    assert report.status == "VERIFIED", report.to_data()
    ownership = [
        item for item in report.functions[0].obligations
        if item.kind == "ownership_state"
    ]
    assert len(ownership) == 1
    assert ownership[0].status == "VERIFIED"


def test_v03_verifies_scalar_effectful_calls_with_declared_effect_rows() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    io_effects = frozenset({"IO"})
    helper_header = IRFunctionHeaderV03(
        FunctionId(0), "io_identity", (), (INT,), INT, io_effects, span
    )
    caller_header = IRFunctionHeaderV03(
        FunctionId(1), "io_caller", (), (INT,), INT, io_effects, span
    )
    helper_body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (IRV03Return(IRV03Variable(SymbolId(0), INT, span), span),),
        ensures=(
            IRV03Compare(
                "==",
                IRV03Variable(SymbolId(1), INT, span),
                IRV03Variable(SymbolId(0), INT, span),
                span,
            ),
        ),
        result_symbol=SymbolId(1),
    )
    call = IRV03Call(
        FunctionId(0),
        (),
        (IRV03Variable(SymbolId(2), INT, span),),
        INT,
        io_effects,
        span,
    )
    caller_body = IRV03FunctionBody(
        FunctionId(1),
        (SymbolId(2),),
        (IRV03Return(call, span),),
        ensures=(
            IRV03Compare(
                "==",
                IRV03Variable(SymbolId(3), INT, span),
                IRV03Variable(SymbolId(2), INT, span),
                span,
            ),
        ),
        result_symbol=SymbolId(3),
    )
    module = IRV03BodyModule(
        IRModuleV03(
            "effectful_scalar_call",
            (),
            (),
            (helper_header, caller_header),
        ),
        (helper_body, caller_body),
    )

    report = verify_body_module_v03(module)

    assert report.status == "VERIFIED", report.to_data()
    assert all(item.status == "VERIFIED" for item in report.functions)
    caller = next(item for item in report.functions if item.function == "io_caller")
    assert any(item.kind == "effect_row" for item in caller.obligations)


def test_v03_verifies_transitive_generic_call_specializations() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    type_parameter = TypeVariable("T")
    identity_header = IRFunctionHeaderV03(
        FunctionId(0), "identity", ("T",), (type_parameter,),
        type_parameter, frozenset(), span
    )
    relay_header = IRFunctionHeaderV03(
        FunctionId(1), "relay", ("T",), (type_parameter,),
        type_parameter, frozenset(), span
    )
    caller_header = IRFunctionHeaderV03(
        FunctionId(2), "caller", (), (INT,), INT, frozenset(), span
    )
    identity_body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (IRV03Return(IRV03Variable(SymbolId(0), type_parameter, span), span),),
        ensures=(
            IRV03Compare(
                "==",
                IRV03Variable(SymbolId(1), type_parameter, span),
                IRV03Variable(SymbolId(0), type_parameter, span),
                span,
            ),
        ),
        result_symbol=SymbolId(1),
    )
    relay_call = IRV03Call(
        FunctionId(0),
        (type_parameter,),
        (IRV03Variable(SymbolId(2), type_parameter, span),),
        type_parameter,
        frozenset(),
        span,
    )
    relay_body = IRV03FunctionBody(
        FunctionId(1),
        (SymbolId(2),),
        (IRV03Return(relay_call, span),),
        ensures=(
            IRV03Compare(
                "==",
                IRV03Variable(SymbolId(3), type_parameter, span),
                IRV03Variable(SymbolId(2), type_parameter, span),
                span,
            ),
        ),
        result_symbol=SymbolId(3),
    )
    caller_call = IRV03Call(
        FunctionId(1),
        (INT,),
        (IRV03Variable(SymbolId(4), INT, span),),
        INT,
        frozenset(),
        span,
    )
    caller_body = IRV03FunctionBody(
        FunctionId(2),
        (SymbolId(4),),
        (IRV03Return(caller_call, span),),
        ensures=(
            IRV03Compare(
                "==",
                IRV03Variable(SymbolId(5), INT, span),
                IRV03Variable(SymbolId(4), INT, span),
                span,
            ),
        ),
        result_symbol=SymbolId(5),
    )
    module = IRV03BodyModule(
        IRModuleV03(
            "transitive_generic_call",
            (),
            (),
            (identity_header, relay_header, caller_header),
        ),
        (identity_body, relay_body, caller_body),
    )

    report = verify_body_module_v03(module)

    assert report.status == "VERIFIED", [
        (item.function, item.status, item.unsupported) for item in report.functions
    ]


def test_v03_verifies_direct_recursive_adt_matching() -> None:
    report = _verify(
        """module v03_recursive_list_match

type List[T] = Nil | Cons(head: T, tail: List[T])

fn head_of_five(value: List[Int], tail: List[Int]) -> Int:
    requires value == Cons(5, tail)
    ensures result == 5
    match value:
        case Cons(item, rest):
            return item
        case Nil:
            return 0
"""
    )
    assert report.status == "VERIFIED", report.to_data()
    assert report.functions[0].status == "VERIFIED"


def test_v03_verifies_calls_in_loop_guards_under_loop_invariants() -> None:
    report = _verify(
        """module v03_call_loop_guard

fn is_positive(value: Int) -> Bool:
    ensures result == (value > 0)
    return value > 0

fn count_down(value: Int) -> Int:
    requires value >= 0
    var count: Int = value
    while is_positive(count):
        invariant count >= 0
        count = count - 1
    return count
"""
    )
    assert report.status == "VERIFIED", (
        report.functions[0].unsupported,
        [
            (item.kind, item.status, item.counterexample, item.reason)
            for item in report.functions[0].obligations
        ],
    )
    caller = next(item for item in report.functions if item.function == "count_down")
    assert caller.status == "VERIFIED"
    assert any(item.kind == "loop_guard_definedness" for item in caller.obligations)


def test_v03_composes_calls_inside_function_contracts_with_result_definitions() -> None:
    report = _verify(
        """module v03_contract_calls

fn is_positive(value: Int) -> Bool:
    ensures result == (value > 0)
    return value > 0

fn positive_identity(value: Int) -> Int:
    requires is_positive(value)
    ensures is_positive(result)
    return value

fn caller(value: Int) -> Int:
    requires value > 0
    ensures is_positive(result)
    return positive_identity(value)
"""
    )
    assert report.status == "VERIFIED", report.to_data()
    positive_identity = next(
        item for item in report.functions if item.function == "positive_identity"
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert positive_identity.status == "VERIFIED", positive_identity.to_data()
    assert caller.status == "VERIFIED", caller.to_data()

def test_v03_solver_emits_independent_linear_farkas_proof_for_contract() -> None:
    report = _verify(
        """module v03_linear_certificate

fn nonnegative(value: Int) -> Int:
    requires value >= 0
    ensures result >= 0
    return value
"""
    )
    function = report.functions[0]
    obligation = next(
        item for item in function.obligations
        if item.kind == "function_contract"
    )
    assert obligation.status == "VERIFIED"
    assert obligation.proof_object is not None
    assert obligation.proof_object["kind"] == "linear-farkas-v1"

def test_v03_composes_verified_calls_inside_function_requires() -> None:
    report = _verify(
        """module v03_call_in_requires

fn is_nonnegative(value: Int) -> Bool:
    requires value >= 0
    ensures result == true
    return true

fn caller(value: Int) -> Int:
    requires is_nonnegative(value)
    ensures result >= 0
    return value
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "VERIFIED", caller.to_data()


def test_v03_composes_verified_calls_inside_function_ensures() -> None:
    report = _verify(
        """module v03_call_in_ensures

fn is_nonnegative(value: Int) -> Bool:
    requires value >= 0
    ensures result == true
    return true

fn caller(value: Int) -> Int:
    requires value >= 0
    ensures is_nonnegative(value)
    return value
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "VERIFIED", caller.to_data()


def test_v03_checks_callee_preconditions_inside_function_ensures() -> None:
    report = _verify(
        """module v03_call_ensures_precondition

fn is_positive(value: Int) -> Bool:
    requires value > 0
    ensures result == true
    return true

fn caller(value: Int) -> Int:
    requires value >= 0
    ensures is_positive(value)
    return value
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "FAILED"
    assert any(
        item.kind == "function_contract" and item.status == "FAILED"
        for item in caller.obligations
    )


def test_v03_composes_verified_calls_inside_stable_loop_invariants() -> None:
    report = _verify(
        """module v03_call_in_loop_invariant

fn is_nonnegative(value: Int) -> Bool:
    requires value >= 0
    ensures result == true
    return true

fn caller(value: Int) -> Int:
    requires value >= 0
    var count: Int = value
    while count > 0:
        invariant is_nonnegative(value)
        count = count - 1
    return count
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "VERIFIED", caller.to_data()


def test_v03_rechecks_result_determined_calls_with_mutated_loop_arguments() -> None:
    report = _verify(
        """module v03_mutating_call_invariant

fn is_nonnegative(value: Int) -> Bool:
    requires value >= 0
    ensures result == true
    return true

fn caller(value: Int) -> Int:
    requires value >= 0
    var count: Int = value
    while count > 0:
        invariant is_nonnegative(count)
        count = count - 1
    return count
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "VERIFIED", caller.to_data()

def test_v03_consumes_verified_nested_specification_calls() -> None:
    report = _verify(
        """module v03_nested_specification_calls

fn inner(value: Int) -> Bool:
    ensures result == true
    return true

fn outer(value: Int) -> Bool:
    ensures result == inner(value)
    return true

fn caller(value: Int) -> Bool:
    ensures outer(value)
    return true
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "VERIFIED", caller.to_data()

def test_v03_includes_callee_preconditions_in_caller_requires() -> None:
    report = _verify(
        """module v03_contract_requires_precondition

fn is_positive(value: Int) -> Bool:
    requires value > 0
    ensures result == true
    return true

fn caller(value: Int) -> Int:
    requires is_positive(value)
    ensures result > 0
    return value
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "VERIFIED", caller.to_data()


def test_v03_rejects_weak_specification_call_for_stronger_claim() -> None:
    report = _verify(
        """module v03_weak_specification_call

fn at_least(value: Int) -> Int:
    ensures result >= value
    return value

fn caller(value: Int) -> Int:
    ensures at_least(value) > value
    return value
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "FAILED", caller.to_data()
    assert any(
        item.kind == "function_contract" and item.status == "FAILED"
        for item in caller.obligations
    )




def test_smt_encodes_mutually_recursive_adt_groups() -> None:
    span = SourceSpan(1, 1, 1, 2, 0, 1)
    declarations = IRModuleV03(
        "mutually_recursive_adts",
        (
            TypeConstructorInfo("A", 0, ()),
            TypeConstructorInfo("B", 0, ()),
        ),
        (
            IRConstructorHeaderV03(ConstructorId(0), "AEnd", "A", (), span),
            IRConstructorHeaderV03(
                ConstructorId(1), "AToB", "A", (AppliedType("B", ()),), span
            ),
            IRConstructorHeaderV03(ConstructorId(2), "BEnd", "B", (), span),
            IRConstructorHeaderV03(
                ConstructorId(3), "BToA", "B", (AppliedType("A", ()),), span
            ),
        ),
        (),
    )
    context = _ADTContext(IRV03BodyModule(declarations, ()), _load_z3())
    sort_a = context.sort_for(AppliedType("A", ()))
    sort_b = context.sort_for(AppliedType("B", ()))

    assert sort_a != sort_b
    assert context.operations(AppliedType("A", ()), ConstructorId(1)).accessors
    assert context.operations(AppliedType("B", ()), ConstructorId(3)).accessors



def test_v03_verifies_structural_recursion_over_recursive_adt_fields() -> None:
    report = _verify(
        """module v03_structural_recursion

type List[T] = Nil | Cons(head: T, tail: List[T])

fn size(value: List[Int]) -> Int:
    ensures result >= 0
    match value:
        case Nil:
            return 0
        case Cons(item, rest):
            return size(rest)
"""
    )
    assert report.status == "VERIFIED", (report.to_data(), report.functions[0].unsupported)
    function = report.functions[0]
    assert function.status == "VERIFIED"
    assert any(item.kind == "structural_recursion" and item.status == "VERIFIED" for item in function.obligations)


def test_v03_verifies_mutually_recursive_functions_over_mutually_recursive_adts() -> None:
    report = _verify(
        """module v03_mutual_structural_recursion

type A = AEnd | AToB(value: B)
type B = BEnd | BToA(value: A)

fn from_a(value: A) -> Int:
    ensures result >= 0
    match value:
        case AEnd:
            return 0
        case AToB(other):
            return from_b(other)

fn from_b(value: B) -> Int:
    ensures result >= 0
    match value:
        case BEnd:
            return 0
        case BToA(other):
            return from_a(other)
"""
    )
    assert report.status == "VERIFIED", (report.to_data(), [item.unsupported for item in report.functions])
    assert {item.function for item in report.functions} == {"from_a", "from_b"}
    assert all(item.status == "VERIFIED" for item in report.functions)



def test_v03_rejects_recursive_call_that_reuses_original_adt_parameter() -> None:
    report = _verify(
        """module v03_non_structural_recursion

type List[T] = Nil | Cons(head: T, tail: List[T])

fn bad(value: List[Int]) -> Int:
    ensures result >= 0
    match value:
        case Nil:
            return 0
        case Cons(item, rest):
            return bad(value)
"""
    )
    assert report.status == "UNKNOWN"
    assert any(
        "pattern-bound recursive field" in reason
        for reason in report.functions[0].unsupported
    )



def test_v03_composes_nested_verified_calls_inside_callee_preconditions() -> None:
    report = _verify(
        """module v03_nested_specification_preconditions

fn inner(value: Int) -> Bool:
    ensures result == true
    return true

fn outer(value: Int) -> Bool:
    requires inner(value)
    ensures result == inner(value)
    return true

fn caller(value: Int) -> Int:
    requires value >= 0 and outer(value)
    ensures result >= 0
    return value
"""
    )
    caller = next(item for item in report.functions if item.function == "caller")
    assert caller.status == "VERIFIED", caller.to_data()



def test_v03_verifies_generic_structural_recursion_after_concrete_specialization() -> None:
    span = SourceSpan(1, 1, 1, 1, 0, 0)
    type_parameter = TypeVariable("T")
    list_type = AppliedType("List", (type_parameter,))
    int_list_type = AppliedType("List", (INT,))
    length_header = IRFunctionHeaderV03(
        FunctionId(0), "length", ("T",), (list_type,), INT, frozenset(), span
    )
    caller_header = IRFunctionHeaderV03(
        FunctionId(1), "length_int", (), (int_list_type,), INT, frozenset(), span
    )
    recursive_call = IRV03Call(
        FunctionId(0),
        (type_parameter,),
        (IRV03Variable(SymbolId(3), list_type, span),),
        INT,
        frozenset(),
        span,
    )
    length_body = IRV03FunctionBody(
        FunctionId(0),
        (SymbolId(0),),
        (
            IRV03Match(
                IRV03Variable(SymbolId(0), list_type, span),
                (
                    IRV03MatchCase(
                        IRV03ConstructorPattern(ConstructorId(0), (), span),
                        (IRV03Return(IRV03Literal(0, INT, span), span),),
                        span,
                    ),
                    IRV03MatchCase(
                        IRV03ConstructorPattern(
                            ConstructorId(1),
                            ((SymbolId(2), type_parameter), (SymbolId(3), list_type)),
                            span,
                        ),
                        (
                            IRV03Return(
                                IRV03Binary(
                                    "+",
                                    IRV03Literal(1, INT, span),
                                    recursive_call,
                                    INT,
                                    span,
                                ),
                                span,
                            ),
                        ),
                        span,
                    ),
                ),
                span,
            ),
        ),
        ensures=(
            IRV03Compare(
                ">=",
                IRV03Variable(SymbolId(1), INT, span),
                IRV03Literal(0, INT, span),
                span,
            ),
        ),
        result_symbol=SymbolId(1),
    )
    caller_call = IRV03Call(
        FunctionId(0),
        (INT,),
        (IRV03Variable(SymbolId(4), int_list_type, span),),
        INT,
        frozenset(),
        span,
    )
    caller_body = IRV03FunctionBody(
        FunctionId(1),
        (SymbolId(4),),
        (IRV03Return(caller_call, span),),
        ensures=(
            IRV03Compare(
                ">=",
                IRV03Variable(SymbolId(5), INT, span),
                IRV03Literal(0, INT, span),
                span,
            ),
        ),
        result_symbol=SymbolId(5),
    )
    module = IRV03BodyModule(
        IRModuleV03(
            "generic_structural_recursion",
            (TypeConstructorInfo("List", 1, ("T",)),),
            (
                IRConstructorHeaderV03(ConstructorId(0), "Nil", "List", (), span),
                IRConstructorHeaderV03(
                    ConstructorId(1), "Cons", "List", (type_parameter, list_type), span
                ),
            ),
            (length_header, caller_header),
        ),
        (length_body, caller_body),
    )

    report = verify_body_module_v03(module)

    assert report.status == "VERIFIED", report.to_data()
    length_report = next(item for item in report.functions if item.function == "length")
    assert length_report.status == "VERIFIED", length_report.to_data()
    assert any(item.kind == "structural_recursion" for item in length_report.obligations)



def _recursive_list_module_for_termination_test():
    return lower_ast_v03(parse_ast(
        """module recursive_termination_exhaustiveness

type List = Nil | Cons(head: Int, tail: List)

fn total(items: List) -> Int:
    match items:
        case Nil:
            return 0
        case Cons(head, tail):
            return total(tail)
"""
    ))


def test_structural_recursion_rejects_unhandled_statement_nodes() -> None:
    module = _recursive_list_module_for_termination_test()
    body = module.bodies[0]
    malformed_body = replace(body, body=(object(),))
    malformed_module = replace(module, bodies=(malformed_body,))

    reasons = validate_structural_recursion_v03(
        malformed_module, (body.function_id,)
    )

    assert any("unsupported statement" in reason for reason in reasons)


def test_structural_recursion_rejects_unhandled_expression_nodes() -> None:
    module = _recursive_list_module_for_termination_test()
    body = module.bodies[0]
    malformed_body = replace(
        body,
        body=(IRV03Return(object(), body.body[0].span),),
    )
    malformed_module = replace(module, bodies=(malformed_body,))

    reasons = validate_structural_recursion_v03(
        malformed_module, (body.function_id,)
    )

    assert any("unsupported expression" in reason for reason in reasons)


def test_v03_verifies_position_preserving_multi_parameter_structural_recursion() -> None:
    report = _verify(
        """module v03_multi_parameter_structural_recursion

type List = Nil | Cons(head: Int, tail: List)

fn paired(left: List, right: List) -> Int:
    ensures result >= 0
    match left:
        case Nil:
            return 0
        case Cons(left_head, left_tail):
            match right:
                case Nil:
                    return 0
                case Cons(right_head, right_tail):
                    return paired(left_tail, right_tail)
"""
    )
    assert report.status == "VERIFIED", (report.to_data(), report.functions[0].unsupported)
    assert any(
        item.kind == "structural_recursion" and item.status == "VERIFIED"
        for item in report.functions[0].obligations
    )


def test_v03_rejects_crossed_multi_parameter_structural_descent() -> None:
    report = _verify(
        """module v03_crossed_multi_parameter_structural_recursion

type List = Nil | Cons(head: Int, tail: List)

fn paired(left: List, right: List) -> Int:
    ensures result >= 0
    match left:
        case Nil:
            return 0
        case Cons(left_head, left_tail):
            match right:
                case Nil:
                    return 0
                case Cons(right_head, right_tail):
                    return paired(right_tail, left_tail)
"""
    )
    assert report.status == "UNKNOWN"
    assert any(
        "corresponding structural parameter" in reason
        for reason in report.functions[0].unsupported
    )
