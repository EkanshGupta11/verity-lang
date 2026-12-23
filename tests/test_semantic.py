from __future__ import annotations

from verity.frontend.parser import parse_ast
from verity.frontend.semantic import analyze_ast


def _analyze(source: str):
    return analyze_ast(parse_ast(source, filename="test.vpy"))


def test_accepts_well_typed_function_and_result_contract() -> None:
    result = _analyze(
        """module sample

fn increment(value: Int) -> Int:
    requires value >= 0
    ensures result > value
    return value + 1
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_undefined_names() -> None:
    result = _analyze(
        """module sample

fn broken(value: Int) -> Int:
    return missing + value
"""
    )
    assert any(item.code == "V1001" for item in result.diagnostics)


def test_rejects_type_mismatch_and_immutable_assignment() -> None:
    result = _analyze(
        """module sample

fn broken(value: Int) -> Int:
    let fixed: Int = value
    fixed = 2
    let invalid: Bool = 42
    return fixed
"""
    )
    codes = {item.code for item in result.diagnostics}
    assert "V1006" in codes
    assert "V1007" in codes


def test_accepts_mutable_assignment() -> None:
    result = _analyze(
        """module sample

fn update(value: Int) -> Int:
    var result: Int = value
    result = result + 1
    return result
"""
    )
    assert result.ok, result.diagnostics


def test_checks_boolean_conditions_and_loop_invariants() -> None:
    result = _analyze(
        """module sample

fn broken(value: Int) -> Int:
    if value:
        assert value
    while value:
        invariant value
        value = value - 1
    return value
"""
    )
    assert sum(item.code == "V1003" for item in result.diagnostics) >= 3


def test_requires_both_if_branches_to_return() -> None:
    accepted = _analyze(
        """module sample

fn choose(flag: Bool) -> Int:
    if flag:
        return 1
    else:
        return 2
"""
    )
    rejected = _analyze(
        """module sample

fn maybe(flag: Bool) -> Int:
    if flag:
        return 1
"""
    )
    assert accepted.ok, accepted.diagnostics
    assert any(item.code == "V1012" for item in rejected.diagnostics)


def test_allows_return_following_non_exhaustive_if() -> None:
    result = _analyze(
        """module sample

fn choose(flag: Bool) -> Int:
    if flag:
        return 1
    return 2
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_wrong_return_type() -> None:
    result = _analyze(
        """module sample

fn broken() -> Int:
    return true
"""
    )
    assert any(item.code == "V1010" for item in result.diagnostics)


def test_rejects_result_in_precondition() -> None:
    result = _analyze(
        """module sample

fn broken(value: Int) -> Int:
    requires result > value
    return value
"""
    )
    assert any(item.code == "V1001" for item in result.diagnostics)


def test_rejects_use_of_branch_local_name_outside_branch() -> None:
    result = _analyze(
        """module sample

fn broken(flag: Bool) -> Int:
    if flag:
        let hidden: Int = 7
    return hidden
"""
    )
    assert any(item.code == "V1001" for item in result.diagnostics)


def test_rejects_duplicate_local_declarations() -> None:
    result = _analyze(
        """module sample

fn broken(value: Int) -> Int:
    let item: Int = value
    let item: Int = 2
    return item
"""
    )
    assert any(item.code == "V1002" for item in result.diagnostics)


def test_rejects_unresolved_imports() -> None:
    result = _analyze(
        """module sample
import helpers.math

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert any(item.code == "V1016" for item in result.diagnostics)


def test_unresolved_return_expression_does_not_emit_missing_value_error() -> None:
    result = _analyze(
        """module sample

fn broken() -> Int:
    return unknown
"""
    )
    codes = {item.code for item in result.diagnostics}
    assert "V1001" in codes
    assert "V1009" not in codes



def test_rejects_duplicate_import_aliases() -> None:
    result = _analyze(
        """module sample
import alpha.tools as shared
import beta.tools as shared

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert any(item.code == "V1017" for item in result.diagnostics)


def test_rejects_import_alias_collision_with_function() -> None:
    result = _analyze(
        """module sample
import helpers.math as calculate

fn calculate(value: Int) -> Int:
    return value
"""
    )
    conflicts = [item for item in result.diagnostics if item.code == "V1017"]
    assert len(conflicts) == 1
    assert "calculate" in conflicts[0].message


def test_default_import_binding_uses_final_path_component() -> None:
    result = _analyze(
        """module sample
import alpha.tools
import beta.tools

fn identity(value: Int) -> Int:
    return value
"""
    )
    conflicts = [item for item in result.diagnostics if item.code == "V1017"]
    assert len(conflicts) == 1
    assert "tools" in conflicts[0].message


def test_allows_same_imported_module_under_distinct_aliases() -> None:
    result = _analyze(
        """module sample
import alpha.tools as first
import alpha.tools as second

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert not any(item.code == "V1017" for item in result.diagnostics)


def test_module_namespace_conflicts_follow_source_order() -> None:
    result = _analyze(
        """module sample
import first.shared as shared

fn shared() -> Int:
    return 1

fn later() -> Int:
    return 2

import last.later
"""
    )
    conflicts = [item for item in result.diagnostics if item.code == "V1017"]

    assert [item.span.start_line for item in conflicts] == [4, 10]



def test_accepts_generic_identity_function_signature_and_body() -> None:
    result = _analyze(
        """module generic_identity

fn identity[T](value: T) -> T:
    return value
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_unbound_type_variable_in_generic_function_signature() -> None:
    result = _analyze(
        """module unbound_function_type

fn invalid[T](value: Missing) -> T:
    return value
"""
    )
    assert any(item.code == "V1020" for item in result.diagnostics)


def test_rejects_duplicate_generic_function_type_parameters() -> None:
    result = _analyze(
        """module duplicate_function_parameters

fn invalid[T, T](value: T) -> T:
    return value
"""
    )
    assert any(item.code == "V1022" for item in result.diagnostics)


def test_rejects_generic_function_type_constructor_arity_mismatch() -> None:
    result = _analyze(
        """module generic_function_arity

type Box[T] = Boxed(value: T)

fn invalid[T](value: Box) -> T:
    return value
"""
    )
    assert any(item.code == "V1021" for item in result.diagnostics)


def test_accepts_generic_recursive_adt_declarations() -> None:
    result = _analyze(
        """module lists

type List[T] = Nil | Cons(head: T, tail: List[T])

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert not any(item.code.startswith("V10") and item.code in {
        "V1018", "V1019", "V1020", "V1021", "V1022", "V1023"
    } for item in result.diagnostics), result.diagnostics


def test_rejects_duplicate_adt_type_parameters() -> None:
    result = _analyze(
        """module duplicate_parameters

type Pair[T, T] = PairValue(left: T, right: T)

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert any(item.code == "V1022" for item in result.diagnostics)


def test_rejects_unknown_type_names_in_adt_fields() -> None:
    result = _analyze(
        """module unknown_type

type Wrapper[T] = Wrap(value: Missing[T])

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert any(item.code == "V1020" for item in result.diagnostics)


def test_rejects_wrong_adt_type_constructor_arity() -> None:
    result = _analyze(
        """module wrong_arity

type Box[T] = Boxed(value: T)
type UsesBox = Use(value: Box)

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert any(item.code == "V1021" for item in result.diagnostics)


def test_rejects_duplicate_constructor_fields() -> None:
    result = _analyze(
        """module duplicate_fields

type Pair = PairValue(left: Int, left: Bool)

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert any(item.code == "V1023" for item in result.diagnostics)


def test_rejects_constructor_collisions_with_functions() -> None:
    result = _analyze(
        """module constructor_collision

type State = Ready | Busy

fn Ready() -> Int:
    return 1
"""
    )
    assert any(item.code == "V1019" for item in result.diagnostics)


def test_rejects_duplicate_type_names_and_reserved_names() -> None:
    result = _analyze(
        """module duplicate_types

type State = Ready | Busy
type State = Other

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert any(item.code == "V1018" for item in result.diagnostics)


def test_allows_mutually_recursive_adt_type_references() -> None:
    result = _analyze(
        """module recursive

type Even = EvenNode(next: Odd)
type Odd = OddNode(next: Even)

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert not any(item.code in {"V1020", "V1021"} for item in result.diagnostics)


def test_instantiates_generic_function_type_from_call_arguments() -> None:
    result = _analyze(
        """module generic_calls

fn identity[T](value: T) -> T:
    return value

fn main() -> Int:
    return identity(42)
"""
    )
    assert result.ok, result.diagnostics


def test_instantiates_multiple_generic_parameters_independently() -> None:
    result = _analyze(
        """module generic_pair

fn first[A, B](left: A, right: B) -> A:
    return left

fn main() -> Int:
    return first(42, true)
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_inconsistent_repeated_generic_type_variable() -> None:
    result = _analyze(
        """module generic_mismatch

fn same[T](left: T, right: T) -> T:
    return left

fn main() -> Int:
    return same(1, true)
"""
    )
    assert any(item.code == "V1026" for item in result.diagnostics)


def test_rejects_wrong_function_call_arity() -> None:
    result = _analyze(
        """module call_arity

fn identity[T](value: T) -> T:
    return value

fn main() -> Int:
    return identity()
"""
    )
    assert any(item.code == "V1025" for item in result.diagnostics)


def test_rejects_unknown_function_call() -> None:
    result = _analyze(
        """module unknown_call

fn main() -> Int:
    return missing(1)
"""
    )
    assert any(item.code == "V1024" for item in result.diagnostics)


def test_instantiates_nested_generic_parameter_type() -> None:
    result = _analyze(
        """module nested_generic

fn wrap[T](value: Option[T]) -> Option[T]:
    return value

fn main(value: Option[Int]) -> Option[Int]:
    return wrap(value)
"""
    )
    assert result.ok, result.diagnostics


def test_types_and_checks_non_generic_adt_constructor_calls() -> None:
    result = _analyze(
        """module adt_constructor

type Color = Red | Blue

fn favorite() -> Color:
    return Red()
"""
    )
    assert result.ok, result.diagnostics


def test_infers_generic_adt_constructor_from_field_arguments() -> None:
    result = _analyze(
        """module generic_adt_constructor

type Box[T] = Boxed(value: T)

fn make() -> Box[Int]:
    let item: Box[Int] = Boxed(42)
    return item
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_adt_constructor_field_type_mismatch() -> None:
    result = _analyze(
        """module bad_adt_constructor

type Box = Boxed(value: Int)

fn make() -> Box:
    return Boxed(true)
"""
    )
    assert any(item.code == "V1027" for item in result.diagnostics)


def test_rejects_adt_constructor_wrong_arity() -> None:
    result = _analyze(
        """module adt_constructor_arity

type Pair = PairValue(left: Int, right: Bool)

fn make() -> Pair:
    return PairValue(1)
"""
    )
    assert any(item.code == "V1028" for item in result.diagnostics)


def test_types_option_some_constructor_from_its_value() -> None:
    result = _analyze(
        """module option_some

fn make() -> Option[Int]:
    return Some(42)
"""
    )
    assert result.ok, result.diagnostics


def test_types_result_err_constructor_from_expected_result_type() -> None:
    result = _analyze(
        """module result_err

fn make() -> Result[Int, String]:
    return Err("failure")
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_uninferrable_nullary_generic_adt_constructor() -> None:
    result = _analyze(
        """module empty_generic

type Empty[T] = EmptyValue

fn make() -> Empty[Int]:
    let item = EmptyValue()
    return item
"""
    )
    assert any(item.code == "V1029" for item in result.diagnostics)


def test_infers_nullary_option_constructor_from_expected_type() -> None:
    result = _analyze(
        """module option_none

fn make() -> Option[Int]:
    return None()
"""
    )
    assert result.ok, result.diagnostics


def test_infers_nullary_generic_adt_constructor_from_expected_type() -> None:
    result = _analyze(
        """module empty_generic

type Empty[T] = EmptyValue

fn make() -> Empty[Int]:
    return EmptyValue()
"""
    )
    assert result.ok, result.diagnostics


def test_contextual_constructor_type_still_checks_field_types() -> None:
    result = _analyze(
        """module option_wrong_value

fn make() -> Option[Int]:
    return Some(true)
"""
    )
    assert any(item.code == "V1027" for item in result.diagnostics)


def test_types_result_ok_constructor_using_expected_type() -> None:
    result = _analyze(
        """module result_ok

fn make() -> Result[Int, String]:
    return Ok(42)
"""
    )
    assert result.ok, result.diagnostics


def test_infers_local_binding_type_from_initializer() -> None:
    result = _analyze(
        """module local_inference

fn identity[T](value: T) -> T:
    return value

fn main() -> Int:
    let answer = identity(42)
    return answer
"""
    )
    assert result.ok, result.diagnostics


def test_infers_structural_local_binding_type_from_constructor() -> None:
    result = _analyze(
        """module inferred_option

fn main() -> Option[Int]:
    let answer = Some(42)
    return answer
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_local_binding_when_initializer_type_cannot_be_inferred() -> None:
    result = _analyze(
        """module failed_inference

fn main() -> Int:
    let answer = absent
    return 1
"""
    )
    assert any(item.code == "V1001" for item in result.diagnostics)


def test_accepts_function_calls_with_declared_effects() -> None:
    result = _analyze(
        """module effect_ok

fn emit() -> Int !{IO}:
    return 1

fn wrapper() -> Int !{IO}:
    return emit()
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_undeclared_effect_propagation() -> None:
    result = _analyze(
        """module effect_missing

fn emit() -> Int !{IO}:
    return 1

fn wrapper() -> Int:
    return emit()
"""
    )
    assert any(item.code == "V1031" for item in result.diagnostics)


def test_rejects_unknown_effect_names() -> None:
    result = _analyze(
        """module effect_unknown

fn task() -> Int !{Teleport}:
    return 1
"""
    )
    assert any(item.code == "V1032" for item in result.diagnostics)


def test_rejects_duplicate_effect_annotations() -> None:
    result = _analyze(
        """module effect_duplicate

fn task() -> Int !{IO, IO}:
    return 1
"""
    )
    assert any(item.code == "V1033" for item in result.diagnostics)


def test_contextual_constructor_inference_inside_function_calls() -> None:
    result = _analyze(
        """module nested_context

fn accept(value: Option[Int]) -> Option[Int]:
    return value

fn main() -> Option[Int]:
    return accept(None())
"""
    )
    assert result.ok, result.diagnostics


def test_prior_generic_argument_guides_later_constructor_argument() -> None:
    result = _analyze(
        """module generic_context

fn choose[T](first: T, fallback: T) -> T:
    return first

fn main() -> Option[Int]:
    return choose(Some(1), None())
"""
    )
    assert result.ok, result.diagnostics


def test_infers_generic_function_type_from_expected_return_type() -> None:
    result = _analyze(
        """module return_context

fn make[T](seed: Int) -> Option[T]:
    return None()

fn main() -> Option[Int]:
    return make(0)
"""
    )
    assert result.ok, result.diagnostics


def test_allows_generic_constructor_in_generic_function_body() -> None:
    result = _analyze(
        """module generic_option

fn none[T]() -> Option[T]:
    return None()
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_generic_function_type_variable_without_inference_context() -> None:
    result = _analyze(
        """module unresolved_generic

fn make[T](seed: Int) -> Option[T]:
    return None()

fn main() -> Int:
    let value = make(0)
    return 1
"""
    )
    assert any(item.code == "V1034" for item in result.diagnostics)


def test_accepts_exhaustive_option_match_and_uses_payload_type() -> None:
    result = _analyze(
        """module option_match

fn unwrap(value: Option[Int]) -> Int:
    match value:
        case Some(item):
            return item
        case None():
            return 0
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_non_exhaustive_option_match() -> None:
    result = _analyze(
        """module option_non_exhaustive

fn unwrap(value: Option[Int]) -> Int:
    match value:
        case Some(item):
            return item
"""
    )
    assert any(item.code == "V1038" for item in result.diagnostics)


def test_accepts_exhaustive_result_match() -> None:
    result = _analyze(
        """module result_match

fn unwrap(value: Result[Int, String]) -> Int:
    match value:
        case Ok(item):
            return item
        case Err(message):
            return 0
"""
    )
    assert result.ok, result.diagnostics


def test_accepts_exhaustive_generic_adt_match() -> None:
    result = _analyze(
        """module list_match

type List[T] = Nil | Cons(head: T, tail: List[T])

fn first(value: List[Int]) -> Int:
    match value:
        case Nil():
            return 0
        case Cons(head, tail):
            return head
"""
    )
    assert result.ok, result.diagnostics


def test_wildcard_makes_match_exhaustive() -> None:
    result = _analyze(
        """module wildcard_match

fn unwrap(value: Option[Int]) -> Int:
    match value:
        case Some(item):
            return item
        case _:
            return 0
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_duplicate_match_constructor_cases() -> None:
    result = _analyze(
        """module duplicate_match

fn unwrap(value: Option[Int]) -> Int:
    match value:
        case Some(item):
            return item
        case Some(other):
            return other
        case None():
            return 0
"""
    )
    assert any(item.code == "V1036" for item in result.diagnostics)


def test_rejects_match_pattern_arity_mismatch() -> None:
    result = _analyze(
        """module match_arity

fn unwrap(value: Option[Int]) -> Int:
    match value:
        case Some():
            return 0
        case None():
            return 0
"""
    )
    assert any(item.code == "V1037" for item in result.diagnostics)


def test_rejects_match_on_non_sum_type() -> None:
    result = _analyze(
        """module match_primitive

fn unwrap(value: Int) -> Int:
    match value:
        case Some(item):
            return item
        case _:
            return 0
"""
    )
    assert any(item.code == "V1035" for item in result.diagnostics)


def test_rejects_constructor_case_after_wildcard() -> None:
    result = _analyze(
        """module wildcard_unreachable

fn unwrap(value: Option[Int]) -> Int:
    match value:
        case _:
            return 0
        case Some(item):
            return item
"""
    )
    assert any(item.code == "V1036" for item in result.diagnostics)


def test_expected_result_type_guides_constructor_nested_in_generic_call() -> None:
    result = _analyze(
        """module nested_generic_call

fn forward[T](value: Option[T]) -> Option[T]:
    return value

fn make() -> Option[Int]:
    return forward(None())
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_generic_function_parameter_shadowing_adt_type_name() -> None:
    result = _analyze(
        """module type_name_shadow

type Box[T] = Boxed(value: T)

fn invalid[Box](value: Box) -> Box:
    return value
"""
    )
    assert any(item.code == "V1022" for item in result.diagnostics)


def test_rejects_adt_type_parameter_shadowing_declared_type() -> None:
    result = _analyze(
        """module adt_type_name_shadow

type Box = Empty
type Wrapper[Box] = Wrapped(value: Box)

fn identity(value: Int) -> Int:
    return value
"""
    )
    assert any(item.code == "V1022" for item in result.diagnostics)


def test_refinement_predicates_are_type_checked_and_emit_obligations() -> None:
    result = _analyze(
        """module refinements

fn positive(value: Int where value > 0) -> Int where value > 0:
    return value

fn caller() -> Int:
    let local: Int where value > 0 = 5
    return positive(local)
"""
    )
    assert result.ok, result.diagnostics
    assert {item.kind for item in result.obligations} == {"binding", "argument", "return"}


def test_rejects_non_boolean_refinement_predicate() -> None:
    result = _analyze(
        """module bad_refinement

fn positive(value: Int where value + 1) -> Int:
    return value
"""
    )
    assert any(item.code == "V1041" for item in result.diagnostics)


def test_rejects_effectful_calls_in_refinement_predicates() -> None:
    result = _analyze(
        """module impure_refinement

fn external_check() -> Bool !{IO}:
    return true

fn use(value: Int where external_check()) -> Int:
    return value
"""
    )
    assert any(item.code == "V1040" for item in result.diagnostics)


def test_rejects_nested_refinement_type_arguments_in_current_subset() -> None:
    result = _analyze(
        """module nested_refinement

fn use(value: Option[Int where value > 0]) -> Int:
    return 1
"""
    )
    assert any(item.code == "V1042" for item in result.diagnostics)


def test_rejects_mutable_captures_in_refinement_predicates() -> None:
    result = _analyze(
        """module mutable_refinement_capture

fn check(value: Int) -> Int:
    var threshold: Int = 0
    let checked: Int where value > threshold = value
    return checked
"""
    )
    assert any(item.code == "V1043" for item in result.diagnostics)


def test_move_invalidates_source_binding() -> None:
    result = _analyze(
        """module ownership

fn consume(resource: Int) -> Int:
    let moved = move(resource)
    return resource
"""
    )
    assert any(item.code == "V1050" for item in result.diagnostics)


def test_shared_borrows_coexist_and_can_be_released() -> None:
    result = _analyze(
        """module ownership

fn inspect(resource: Int) -> Int:
    let first = borrow(resource)
    let second = borrow(resource)
    let released_first = release(first)
    let released_second = release(second)
    return resource
"""
    )
    assert result.ok, result.diagnostics


def test_mutable_borrow_excludes_owner_access_and_shared_borrow() -> None:
    result = _analyze(
        """module ownership

fn inspect(resource: Int) -> Int:
    let exclusive = borrow_mut(resource)
    let shared = borrow(resource)
    return resource
"""
    )
    codes = {item.code for item in result.diagnostics}
    assert "V1057" in codes
    assert "V1052" in codes


def test_move_is_rejected_while_borrow_is_live() -> None:
    result = _analyze(
        """module ownership

fn consume(resource: Int) -> Int:
    let reference = borrow(resource)
    let moved = move(resource)
    return 0
"""
    )
    assert any(item.code == "V1055" for item in result.diagnostics)


def test_conditional_move_is_conservatively_moved_after_join() -> None:
    result = _analyze(
        """module ownership

fn consume(flag: Bool, resource: Int) -> Int:
    if flag:
        let moved = move(resource)
    return resource
"""
    )
    assert any(item.code == "V1050" for item in result.diagnostics)


def test_branch_local_borrow_must_not_escape_branch() -> None:
    result = _analyze(
        """module ownership

fn inspect(flag: Bool, resource: Int) -> Int:
    if flag:
        let reference = borrow(resource)
    return resource
"""
    )
    assert any(item.code == "V1061" for item in result.diagnostics)


def test_loop_cannot_change_borrow_state_across_iterations() -> None:
    result = _analyze(
        """module ownership

fn inspect(flag: Bool, resource: Int) -> Int:
    while flag:
        let reference = borrow(resource)
    return resource
"""
    )
    assert any(item.code == "V1062" for item in result.diagnostics)


def test_function_cannot_exit_with_live_borrow() -> None:
    result = _analyze(
        """module ownership

fn inspect(resource: Int) -> Int:
    let reference = borrow(resource)
    return 0
"""
    )
    assert any(item.code == "V1063" for item in result.diagnostics)


def test_borrowed_reference_cannot_be_returned() -> None:
    result = _analyze(
        """module ownership

fn inspect(resource: Int) -> Borrow[Int]:
    let reference = borrow(resource)
    return reference
"""
    )
    assert any(item.code == "V1064" for item in result.diagnostics)


def test_borrow_handles_cannot_be_aliased() -> None:
    result = _analyze(
        """module ownership

fn inspect(resource: Int) -> Int:
    let reference = borrow(resource)
    let alias = reference
    let released = release(reference)
    return resource
"""
    )
    assert any(item.code == "V1065" for item in result.diagnostics)


def test_moved_mutable_binding_can_be_reinitialized() -> None:
    result = _analyze(
        """module ownership

fn replace(resource: Int) -> Int:
    var current: Int = resource
    let moved = move(current)
    current = 42
    return current
"""
    )
    assert result.ok, result.diagnostics


def test_branch_local_borrow_may_be_released_before_join() -> None:
    result = _analyze(
        """module ownership

fn inspect(flag: Bool, resource: Int) -> Int:
    if flag:
        let reference = borrow(resource)
        let released = release(reference)
    return resource
"""
    )
    assert result.ok, result.diagnostics


def test_loop_local_borrow_may_be_released_each_iteration() -> None:
    result = _analyze(
        """module ownership

fn inspect(flag: Bool, resource: Int) -> Int:
    while flag:
        let reference = borrow(resource)
        let released = release(reference)
    return resource
"""
    )
    assert result.ok, result.diagnostics


def test_borrow_must_initialize_immutable_let_binding() -> None:
    result = _analyze(
        """module ownership

fn inspect(resource: Int) -> Int:
    var reference = borrow(resource)
    return 0
"""
    )
    assert any(item.code == "V1066" for item in result.diagnostics)


def test_nested_borrow_expression_cannot_escape_tracking() -> None:
    result = _analyze(
        """module ownership

fn identity(value: Int) -> Int:
    return value

fn inspect(resource: Int) -> Int:
    let result = identity(borrow(resource))
    return 0
"""
    )
    assert any(item.code == "V1066" for item in result.diagnostics)


def test_released_borrow_handle_cannot_be_used_again() -> None:
    result = _analyze(
        """module ownership

fn inspect(resource: Int) -> Int:
    let reference = borrow(resource)
    let released = release(reference)
    let invalid = reference
    return resource
"""
    )
    assert any(item.code == "V1051" for item in result.diagnostics)


def test_borrow_can_be_released_in_both_conditional_branches() -> None:
    result = _analyze(
        """module ownership

fn inspect(flag: Bool, resource: Int) -> Int:
    let reference = borrow(resource)
    if flag:
        let released = release(reference)
    else:
        let released = release(reference)
    return resource
"""
    )
    assert result.ok, result.diagnostics


def test_ownership_operations_are_forbidden_in_refinement_predicates() -> None:
    result = _analyze(
        """module ownership

fn positive(value: Int where move(value) > 0) -> Int:
    return value
"""
    )
    assert any(item.code == "V1067" for item in result.diagnostics)


def test_rejects_effectful_call_in_requires_contract() -> None:
    result = _analyze(
        """module contracts

fn external_check() -> Bool !{IO}:
    return true

fn guarded(value: Int) -> Int:
    requires external_check()
    return value
"""
    )
    assert any(item.code == "V1040" for item in result.diagnostics)


def test_rejects_effectful_call_in_ensures_contract() -> None:
    result = _analyze(
        """module contracts

fn external_check() -> Bool !{Network}:
    return true

fn guarded(value: Int) -> Int:
    ensures external_check()
    return value
"""
    )
    assert any(item.code == "V1040" for item in result.diagnostics)


def test_pure_contract_does_not_add_effect_to_function_effect_set() -> None:
    result = _analyze(
        """module contracts

fn pure_check(value: Int) -> Bool:
    return value > 0

fn guarded(value: Int) -> Int:
    requires pure_check(value)
    return value
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_effectful_call_in_loop_invariant() -> None:
    result = _analyze(
        """module contracts

fn external_check() -> Bool !{IO}:
    return true

fn guarded(value: Int) -> Int:
    while false:
        invariant external_check()
        value = value - 1
    return value
"""
    )
    assert any(item.code == "V1040" for item in result.diagnostics)



def test_match_arms_fork_ownership_state_before_analysis() -> None:
    result = _analyze(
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
    assert result.ok, result.diagnostics


def test_match_ownership_join_conservatively_marks_branch_moves() -> None:
    result = _analyze(
        """module match_ownership

type Maybe[T] = Empty | Full(value: T)

fn invalid(flag: Maybe[Int], item: Int) -> Int:
    match flag:
        case Full(_):
            let moved = move(item)
        case Empty:
            let copied = item
    return item
"""
    )
    assert any(item.code == "V1050" for item in result.diagnostics)


def test_security_generic_types_are_accepted_and_invariant():
    safe = _analyze(
        """module security_types

fn identity(value: Untrusted[String]) -> Untrusted[String]:
    return value

fn render(value: Sanitized[String, HtmlText]) -> Sanitized[String, HtmlText]:
    return value
"""
    )
    assert safe.ok, safe.diagnostics

    forged_trust = _analyze(
        """module security_types

fn upgrade(value: Untrusted[String]) -> Trusted[String, SessionState]:
    return value
"""
    )
    assert not forged_trust.ok
    assert any(item.code == "V1010" for item in forged_trust.diagnostics)

    forged_sanitizer = _analyze(
        """module security_types

fn forge(value: String) -> Sanitized[String, HtmlText]:
    return value
"""
    )
    assert not forged_sanitizer.ok
    assert any(item.code == "V1010" for item in forged_sanitizer.diagnostics)


def test_security_intrinsics_enforce_sanitizer_context_and_sink_types():
    safe = _analyze(
        """module security_intrinsics

fn render(raw: Untrusted[String]) -> Sanitized[String, HtmlText]:
    let escaped = html_escape(raw)
    html_sink(escaped)
    return escaped
"""
    )
    assert safe.ok, safe.diagnostics

    unsafe = _analyze(
        """module security_intrinsics

fn render(raw: Untrusted[String]) -> Untrusted[String]:
    html_sink(raw)
    return raw
"""
    )
    assert any(item.code == "V1075" for item in unsafe.diagnostics)


def test_security_intrinsics_preserve_secret_and_resource_types():
    secret_leak = _analyze(
        """module security_intrinsics

fn publish(token: Secret[String, Credential]) -> Secret[String, Credential]:
    public_sink(token)
    return token
"""
    )
    assert any(item.code == "V1076" for item in secret_leak.diagnostics)

    resource = _analyze(
        """module security_intrinsics

fn lifecycle() -> Capability[FilesystemPath]:
    let handle = open_resource()
    close_resource(handle)
    return handle
"""
    )
    assert resource.ok, resource.diagnostics


def test_declassification_preserves_nested_generic_payload_type():
    result = _analyze(
        """module security_intrinsics

fn release(value: Secret[Option[String], PersonalData]) -> Option[String]:
    let released = declassify(value, "PersonalData", "approved aggregate")
    return released
"""
    )
    assert result.ok, result.diagnostics


def test_object_attribute_syntax_is_parsed_and_rejected_without_nominal_member_declaration():
    result = _analyze(
        """module object_members

fn read(value: Int) -> Int:
    return value.count
"""
    )
    assert not result.ok
    assert any(item.code == "V1078" for item in result.diagnostics)

def test_accepts_nominal_record_fields_and_receiver_typed_methods() -> None:
    result = _analyze(
        """module nominal_semantics

type Point = Point(x: Int, y: Int)

fn sum(self: Point) -> Int:
    return self.x + self.y

fn main() -> Int:
    let point: Point = Point(19, 23)
    return point.sum()
"""
    )
    assert result.ok, result.diagnostics


def test_rejects_unknown_nominal_record_field() -> None:
    result = _analyze(
        """module nominal_bad_field

type Point = Point(x: Int, y: Int)

fn invalid(point: Point) -> Int:
    return point.z
"""
    )
    assert any(item.code == "V1080" for item in result.diagnostics)


def test_rejects_method_not_declared_for_receiver_type() -> None:
    result = _analyze(
        """module nominal_bad_method

type Point = Point(x: Int)

fn magnitude(self: Point) -> Int:
    return self.x

fn invalid(value: Int) -> Int:
    return value.magnitude()
"""
    )
    assert any(item.code == "V1079" for item in result.diagnostics)
