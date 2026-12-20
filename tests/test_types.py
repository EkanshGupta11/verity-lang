from __future__ import annotations

import pytest

from verity.types import (
    BOOL,
    INT,
    STRING,
    AppliedType,
    DataConstructorField,
    DataConstructorInfo,
    FunctionType,
    PrimitiveType,
    RefinementType,
    TypeAlgebraError,
    TypeConstructorInfo,
    TypeEnvironment,
    TypeVariable,
    free_type_variables,
    option_type,
    result_type,
    substitute_type,
    unify_types,
    serialize_type,
    deserialize_type,
    type_from_data,
    validate_type,
)


def test_option_and_result_are_explicit_applied_types() -> None:
    assert option_type(INT) == AppliedType("Option", (INT,))
    assert result_type(INT, STRING) == AppliedType("Result", (INT, STRING))


def test_nested_generic_types_are_structural() -> None:
    nested = option_type(result_type(INT, option_type(STRING)))
    validate_type(nested)


def test_generic_arity_is_checked() -> None:
    with pytest.raises(TypeAlgebraError, match="expects 1 arguments"):
        validate_type(AppliedType("Option", (INT, STRING)))


def test_unknown_type_constructor_is_rejected() -> None:
    with pytest.raises(TypeAlgebraError, match="unknown type constructor"):
        validate_type(AppliedType("Vector", (INT,)))


def test_user_defined_constructor_metadata_can_be_supplied() -> None:
    pair = AppliedType("Pair", (INT, STRING))
    validate_type(pair, {"Pair": TypeConstructorInfo("Pair", 2)})


def test_free_type_variables_include_nested_arguments_and_functions() -> None:
    value = FunctionType(
        (TypeVariable("T"), option_type(TypeVariable("E"))),
        result_type(TypeVariable("T"), TypeVariable("E")),
    )
    assert free_type_variables(value) == frozenset({"T", "E"})


def test_substitution_is_recursive_and_simultaneous() -> None:
    value = result_type(TypeVariable("T"), TypeVariable("U"))
    replaced = substitute_type(
        value, {"T": TypeVariable("U"), "U": INT}
    )
    assert replaced == result_type(TypeVariable("U"), INT)


def test_substitution_preserves_function_effects() -> None:
    value = FunctionType(
        (TypeVariable("T"),),
        option_type(TypeVariable("T")),
        frozenset({"io", "state"}),
    )
    replaced = substitute_type(value, {"T": INT})
    assert replaced == FunctionType(
        (INT,), option_type(INT), frozenset({"io", "state"})
    )


def test_refinement_wraps_a_base_type_without_changing_its_identity() -> None:
    refined = RefinementType(INT, "value >= 0")
    validate_type(refined)
    assert refined.base == INT


def test_empty_refinement_predicate_is_rejected() -> None:
    with pytest.raises(TypeAlgebraError, match="cannot be empty"):
        validate_type(RefinementType(INT, "  "))


@pytest.mark.parametrize("value", [PrimitiveType("Any"), PrimitiveType("Float")])
def test_unknown_primitive_types_are_rejected(value: PrimitiveType) -> None:
    with pytest.raises(TypeAlgebraError, match="unknown primitive"):
        validate_type(value)


def test_function_type_validates_parameter_and_result_types() -> None:
    validate_type(FunctionType((INT, BOOL), STRING, frozenset({"io"})))


def test_empty_effect_names_are_rejected() -> None:
    with pytest.raises(TypeAlgebraError, match="effect names cannot be empty"):
        validate_type(FunctionType((), INT, frozenset({""})))


def test_type_variable_requires_a_name() -> None:
    with pytest.raises(TypeAlgebraError, match="cannot be empty"):
        validate_type(TypeVariable(""))



def test_generic_type_templates_validate_only_with_declared_variables() -> None:
    template = option_type(TypeVariable("T"))
    with pytest.raises(TypeAlgebraError, match="unbound type variable 'T'"):
        validate_type(template)
    validate_type(template, type_variables=frozenset({"T"}))


def test_result_template_requires_both_declared_variables() -> None:
    template = result_type(TypeVariable("T"), TypeVariable("E"))
    validate_type(template, type_variables=frozenset({"T", "E"}))
    with pytest.raises(TypeAlgebraError, match="unbound type variable 'E'"):
        validate_type(template, type_variables=frozenset({"T"}))


def test_type_environment_combines_builtin_and_user_constructors() -> None:
    environment = TypeEnvironment(
        constructors=(TypeConstructorInfo("Pair", 2, ("A", "B")),),
        type_variables=frozenset({"T"}),
    )
    constructors = environment.constructor_map()
    validate_type(AppliedType("Pair", (INT, option_type(TypeVariable("T")))),
                  constructors, type_variables=environment.type_variables)


def test_type_constructor_metadata_rejects_invalid_parameters() -> None:
    with pytest.raises(TypeAlgebraError, match="must be unique"):
        TypeConstructorInfo("Pair", 2, ("T", "T"))
    with pytest.raises(TypeAlgebraError, match="must match its arity"):
        TypeConstructorInfo("Pair", 2, ("T",))


def test_type_environment_rejects_duplicate_constructor_names() -> None:
    with pytest.raises(TypeAlgebraError, match="must be unique"):
        TypeEnvironment(
            constructors=(
                TypeConstructorInfo("Pair", 2, ("A", "B")),
                TypeConstructorInfo("Pair", 2, ("A", "B")),
            )
        )


def test_type_variable_names_must_be_valid_identifiers() -> None:
    with pytest.raises(TypeAlgebraError, match="invalid type variable"):
        validate_type(TypeVariable("T-name"), type_variables=frozenset({"T-name"}))



def test_generic_adt_environment_validates_recursive_constructor_fields() -> None:
    environment = TypeEnvironment(
        constructors=(TypeConstructorInfo("List", 1, ("T",)),),
        data_constructors=(
            DataConstructorInfo("Nil", "List"),
            DataConstructorInfo(
                "Cons",
                "List",
                (
                    DataConstructorField("head", TypeVariable("T")),
                    DataConstructorField(
                        "tail", AppliedType("List", (TypeVariable("T"),))
                    ),
                ),
            ),
        ),
    )
    environment.validate()


def test_adt_constructor_signature_preserves_generic_parameters() -> None:
    environment = TypeEnvironment(
        constructors=(TypeConstructorInfo("Box", 1, ("T",)),),
        data_constructors=(
            DataConstructorInfo(
                "Boxed", "Box", (DataConstructorField("value", TypeVariable("T")),)
            ),
        ),
    )
    assert environment.constructor_signature("Boxed") == FunctionType(
        (TypeVariable("T"),),
        AppliedType("Box", (TypeVariable("T"),)),
    )


def test_adt_environment_rejects_duplicate_variant_names() -> None:
    with pytest.raises(TypeAlgebraError, match="data constructor names must be unique"):
        TypeEnvironment(
            constructors=(TypeConstructorInfo("State", 0),),
            data_constructors=(
                DataConstructorInfo("Ready", "State"),
                DataConstructorInfo("Ready", "State"),
            ),
        )


def test_adt_environment_rejects_unknown_parent_and_field_types() -> None:
    unknown_parent = TypeEnvironment(
        data_constructors=(DataConstructorInfo("SomeVariant", "Missing"),)
    )
    with pytest.raises(TypeAlgebraError, match="unknown parent type"):
        unknown_parent.validate()

    unknown_field = TypeEnvironment(
        constructors=(TypeConstructorInfo("Container", 0),),
        data_constructors=(
            DataConstructorInfo(
                "Wrap", "Container", (DataConstructorField("value", PrimitiveType("Float")),)
            ),
        ),
    )
    with pytest.raises(TypeAlgebraError, match="unknown primitive"):
        unknown_field.validate()


def test_adt_environment_rejects_builtin_constructor_shadowing() -> None:
    with pytest.raises(TypeAlgebraError, match="cannot be redeclared"):
        TypeEnvironment(constructors=(TypeConstructorInfo("Option", 1, ("T",)),))



@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("None", FunctionType((), AppliedType("Option", (TypeVariable("T"),)))),
        (
            "Some",
            FunctionType(
                (TypeVariable("T"),), AppliedType("Option", (TypeVariable("T"),))
            ),
        ),
        (
            "Ok",
            FunctionType(
                (TypeVariable("T"),),
                AppliedType("Result", (TypeVariable("T"), TypeVariable("E"))),
            ),
        ),
        (
            "Err",
            FunctionType(
                (TypeVariable("E"),),
                AppliedType("Result", (TypeVariable("T"), TypeVariable("E"))),
            ),
        ),
    ],
)
def test_builtin_option_and_result_constructor_signatures(name, expected) -> None:
    assert TypeEnvironment().constructor_signature(name) == expected


def test_type_environment_requires_named_generic_parameters() -> None:
    with pytest.raises(TypeAlgebraError, match="parameter count must match"):
        TypeEnvironment(constructors=(TypeConstructorInfo("Pair", 2),))



def test_adt_environment_rejects_builtin_sum_constructor_shadowing() -> None:
    with pytest.raises(TypeAlgebraError, match="cannot be redeclared"):
        TypeEnvironment(
            constructors=(TypeConstructorInfo("Maybe", 0, ()),),
            data_constructors=(DataConstructorInfo("Some", "Maybe"),),
        )


def test_unification_infers_nested_generic_type_variables() -> None:
    inferred = unify_types(
        option_type(TypeVariable("T")),
        option_type(INT),
    )
    assert inferred == {"T": INT}


def test_unification_resolves_chained_type_variable_constraints() -> None:
    inferred = unify_types(
        FunctionType((TypeVariable("T"),), TypeVariable("U")),
        FunctionType((TypeVariable("U"),), INT),
    )
    assert inferred["T"] == INT
    assert inferred["U"] == INT


def test_unification_rejects_occurs_check_cycle() -> None:
    with pytest.raises(TypeAlgebraError, match="occurs check"):
        unify_types(TypeVariable("T"), option_type(TypeVariable("T")))


def test_unification_rejects_incompatible_primitives() -> None:
    with pytest.raises(TypeAlgebraError, match="cannot unify primitive"):
        unify_types(INT, BOOL)


def test_unification_requires_matching_function_effects() -> None:
    with pytest.raises(TypeAlgebraError, match="different effect sets"):
        unify_types(
            FunctionType((INT,), BOOL, frozenset({"io"})),
            FunctionType((INT,), BOOL, frozenset()),
        )


def test_unification_does_not_mutate_input_substitutions() -> None:
    initial = {"T": TypeVariable("U")}
    inferred = unify_types(TypeVariable("U"), INT, initial)
    assert initial == {"T": TypeVariable("U")}
    assert inferred == {"T": INT, "U": INT}


def test_unification_rejects_cyclic_initial_substitution() -> None:
    with pytest.raises(TypeAlgebraError, match="cyclic type substitution"):
        unify_types(INT, INT, {"T": option_type(TypeVariable("T"))})


def test_structural_type_serialization_round_trips_nested_types() -> None:
    value = FunctionType(
        (option_type(TypeVariable("T")),),
        result_type(
            RefinementType(INT, "(value > 0)"),
            option_type(TypeVariable("E")),
        ),
        frozenset({"Network", "IO"}),
    )
    encoded = serialize_type(value)
    assert deserialize_type(encoded) == value
    assert serialize_type(deserialize_type(encoded)) == encoded


def test_structural_type_serialization_is_deterministic_for_effect_sets() -> None:
    first = FunctionType((), INT, frozenset({"Network", "IO"}))
    second = FunctionType((), INT, frozenset({"IO", "Network"}))
    assert serialize_type(first) == serialize_type(second)


def test_type_decoder_rejects_unknown_fields() -> None:
    with pytest.raises(TypeAlgebraError, match="invalid fields"):
        type_from_data({"kind": "primitive", "name": "Int", "extra": True})


def test_type_decoder_rejects_unknown_node_kinds() -> None:
    with pytest.raises(TypeAlgebraError, match="unknown type encoding kind"):
        type_from_data({"kind": "dynamic"})


def test_type_decoder_rejects_duplicate_effect_entries() -> None:
    with pytest.raises(TypeAlgebraError, match="duplicates"):
        type_from_data(
            {
                "kind": "function",
                "parameters": [],
                "result": {"kind": "primitive", "name": "Int"},
                "effects": ["IO", "IO"],
            }
        )


def test_type_decoder_rejects_invalid_json() -> None:
    with pytest.raises(TypeAlgebraError, match="invalid JSON"):
        deserialize_type("{")
