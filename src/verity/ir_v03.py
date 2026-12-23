"""Foundational typed-IR v0.3 declaration model.

This module introduces stable module-level identities and structural function
signatures without changing the executable v0.2 body representation. The
transitional boundary is intentional: unsupported expressions remain
unrepresentable until their validator, verifier, and backend support lands.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from verity.frontend.ast import SourceSpan
from verity.types import (
    DataConstructorInfo,
    TypeAlgebraError,
    TypeConstructorInfo,
    TypeEnvironment,
    TypeExpr,
    type_from_data,
    type_to_data,
    validate_type,
)

IR_V03_SCHEMA_VERSION = "0.3"
KNOWN_EFFECTS = frozenset({"IO", "State", "Network", "Unsafe"})


@dataclass(frozen=True, slots=True, order=True)
class FunctionId:
    value: int

    def __post_init__(self) -> None:
        if self.value < 0:
            raise ValueError("function identity must be non-negative")


@dataclass(frozen=True, slots=True, order=True)
class ConstructorId:
    value: int

    def __post_init__(self) -> None:
        if self.value < 0:
            raise ValueError("constructor identity must be non-negative")


@dataclass(frozen=True, slots=True)
class IRFunctionHeaderV03:
    function_id: FunctionId
    name: str
    type_parameters: tuple[str, ...]
    parameter_types: tuple[TypeExpr, ...]
    result_type: TypeExpr
    effects: frozenset[str]
    span: SourceSpan
    external_module: str | None = None
    external_alias: str | None = None
    external_name: str | None = None
    external_trust: str | None = None
    external_contract_id: str | None = None
    external_requires: tuple[str, ...] | None = None
    external_ensures: tuple[str, ...] | None = None
    external_exceptions: tuple[tuple[str, str], ...] | None = None


@dataclass(frozen=True, slots=True)
class IRConstructorHeaderV03:
    constructor_id: ConstructorId
    name: str
    parent_type: str
    field_types: tuple[TypeExpr, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRModuleV03:
    name: str
    type_constructors: tuple[TypeConstructorInfo, ...]
    data_constructors: tuple[IRConstructorHeaderV03, ...]
    functions: tuple[IRFunctionHeaderV03, ...]
    schema_version: str = IR_V03_SCHEMA_VERSION


@dataclass(frozen=True, slots=True)
class IRV03Diagnostic:
    code: str
    message: str
    span: SourceSpan



def external_contract_fingerprint(
    module: str, alias: str, name: str, trust: str,
    parameter_types: tuple[TypeExpr, ...], result_type: TypeExpr,
    effects: frozenset[str], requires: tuple[str, ...], ensures: tuple[str, ...],
    exceptions: tuple[tuple[str, str], ...] = (),
) -> str:
    """Stable identity for an external interface contract and its assumptions."""
    payload = {
        "module": module, "alias": alias, "name": name, "trust": trust,
        "parameters": [type_to_data(item) for item in parameter_types],
        "result": type_to_data(result_type), "effects": sorted(effects),
        "requires": list(requires), "ensures": list(ensures),
    }
    if exceptions:
        payload["exceptions"] = list(exceptions)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_module_v03(module: IRModuleV03) -> tuple[IRV03Diagnostic, ...]:
    """Validate identity uniqueness, structural types, quantifiers and effects."""
    diagnostics: list[IRV03Diagnostic] = []
    if module.schema_version != IR_V03_SCHEMA_VERSION:
        span = module.functions[0].span if module.functions else SourceSpan(1, 1, 1, 1, 0, 0)
        return (IRV03Diagnostic("V3001", "unsupported IR v0.3 schema version", span),)

    try:
        environment = TypeEnvironment(
            constructors=module.type_constructors,
            data_constructors=tuple(
                DataConstructorInfo(
                    item.name,
                    item.parent_type,
                    (),  # field validation is performed below with each header
                )
                for item in module.data_constructors
            ),
        )
        # Constructor headers are the canonical IR declaration here; validate
        # their parent types and field types against the complete type table.
        known = environment.constructor_map()
        for item in module.data_constructors:
            parent = known.get(item.parent_type)
            if parent is None:
                diagnostics.append(IRV03Diagnostic(
                    "V3002", f"unknown parent type '{item.parent_type}'", item.span
                ))
                continue
            variables = frozenset(parent.type_parameters)
            for field_type in item.field_types:
                validate_type(field_type, known, type_variables=variables)
    except TypeAlgebraError as exc:
        span = module.functions[0].span if module.functions else SourceSpan(1, 1, 1, 1, 0, 0)
        diagnostics.append(IRV03Diagnostic("V3003", str(exc), span))

    function_ids: set[FunctionId] = set()
    function_names: set[str] = set()
    external_symbols: set[tuple[str, str]] = set()
    for function in module.functions:
        if function.function_id in function_ids:
            diagnostics.append(IRV03Diagnostic("V3004", "duplicate function identity", function.span))
        function_ids.add(function.function_id)
        if function.name in function_names:
            diagnostics.append(IRV03Diagnostic("V3005", f"duplicate function name '{function.name}'", function.span))
        function_names.add(function.name)
        if len(set(function.type_parameters)) != len(function.type_parameters):
            diagnostics.append(IRV03Diagnostic("V3006", "duplicate function type parameter", function.span))
        if any(effect not in KNOWN_EFFECTS for effect in function.effects):
            diagnostics.append(IRV03Diagnostic("V3007", "unknown function effect", function.span))
        external_fields = (
            function.external_module,
            function.external_alias,
            function.external_name,
            function.external_trust,
        )
        contract_fields = (
            function.external_contract_id,
            function.external_requires,
            function.external_ensures,
            function.external_exceptions,
        )
        if any(item is not None for item in external_fields):
            if not all(isinstance(item, str) and item for item in external_fields):
                diagnostics.append(IRV03Diagnostic(
                    "V3011", "external function metadata must be complete", function.span
                ))
            elif function.external_trust not in {
                "trusted_interface", "unverified_dependency"
            }:
                diagnostics.append(IRV03Diagnostic(
                    "V3012", "external function has an invalid trust label", function.span
                ))
            elif any(item is not None for item in contract_fields) and (
                not isinstance(function.external_contract_id, str)
                or re.fullmatch(r"[0-9a-f]{64}", function.external_contract_id) is None
                or not isinstance(function.external_requires, tuple)
                or not isinstance(function.external_ensures, tuple)
                or any(not isinstance(item, str) for item in (
                    *function.external_requires, *function.external_ensures
                ))
            ):
                diagnostics.append(IRV03Diagnostic(
                    "V3016", "external contract identity or predicates are malformed",
                    function.span,
                ))
            elif function.external_exceptions is not None and (
                function.external_contract_id is None
                or not isinstance(function.external_exceptions, tuple)
                or any(
                    not isinstance(pair, tuple) or len(pair) != 2
                    or any(not isinstance(value, str) or not value for value in pair)
                    for pair in function.external_exceptions
                )
            ):
                diagnostics.append(IRV03Diagnostic(
                    "V3018", "external exception mapping is malformed", function.span
                ))
            elif function.type_parameters:
                diagnostics.append(IRV03Diagnostic(
                    "V3013", "external function declarations cannot be generic", function.span
                ))
            elif (
                not function.external_alias.isidentifier()
                or not function.external_name.isidentifier()
                or any(
                    not part.isidentifier()
                    for part in function.external_module.split(".")
                )
            ):
                diagnostics.append(IRV03Diagnostic(
                    "V3014", "external function identity contains an invalid Python name",
                    function.span,
                ))
            else:
                external_identity = (
                    function.external_alias, function.external_name
                )
                if external_identity in external_symbols:
                    diagnostics.append(IRV03Diagnostic(
                        "V3015", "duplicate external function identity", function.span
                    ))
                external_symbols.add(external_identity)
                if function.external_contract_id is not None:
                    expected_contract_id = external_contract_fingerprint(
                        function.external_module, function.external_alias,
                        function.external_name, function.external_trust,
                        function.parameter_types, function.result_type, function.effects,
                        function.external_requires, function.external_ensures,
                        function.external_exceptions or (),
                    )
                    if function.external_contract_id != expected_contract_id:
                        diagnostics.append(IRV03Diagnostic(
                            "V3017", "external contract fingerprint does not match its metadata",
                            function.span,
                        ))
        variables = frozenset(function.type_parameters)
        try:
            for item in (*function.parameter_types, function.result_type):
                validate_type(item, environment.constructor_map(), type_variables=variables)
        except TypeAlgebraError as exc:
            diagnostics.append(IRV03Diagnostic("V3008", str(exc), function.span))

    constructor_ids: set[ConstructorId] = set()
    constructor_names: set[str] = set()
    for constructor in module.data_constructors:
        if constructor.constructor_id in constructor_ids:
            diagnostics.append(IRV03Diagnostic("V3009", "duplicate constructor identity", constructor.span))
        constructor_ids.add(constructor.constructor_id)
        if constructor.name in constructor_names:
            diagnostics.append(IRV03Diagnostic("V3010", f"duplicate constructor name '{constructor.name}'", constructor.span))
        constructor_names.add(constructor.name)
    return tuple(diagnostics)



def _span_to_data(span: SourceSpan) -> dict[str, int]:
    return {
        "start_line": span.start_line,
        "start_column": span.start_column,
        "end_line": span.end_line,
        "end_column": span.end_column,
        "start_offset": span.start_offset,
        "end_offset": span.end_offset,
    }


def _span_from_data(value: object) -> SourceSpan:
    keys = {
        "start_line", "start_column", "end_line", "end_column",
        "start_offset", "end_offset",
    }
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError("malformed IR v0.3 source span")
    if any(type(item) is not int for item in value.values()):
        raise ValueError("IR v0.3 source span coordinates must be integers")
    span = SourceSpan(**value)
    if (
        min(span.start_line, span.start_column, span.end_line, span.end_column) < 1
        or span.start_offset < 0
        or span.end_offset < span.start_offset
    ):
        raise ValueError("invalid IR v0.3 source span")
    return span


def module_v03_to_data(module: IRModuleV03) -> dict[str, object]:
    """Return the canonical data tree for a validated IR v0.3 header module."""
    diagnostics = validate_module_v03(module)
    if diagnostics:
        raise ValueError("cannot serialize invalid IR v0.3: " + diagnostics[0].message)
    return {
        "schema_version": module.schema_version,
        "name": module.name,
        "type_constructors": [
            {
                "name": item.name,
                "arity": item.arity,
                "type_parameters": list(item.type_parameters),
            }
            for item in module.type_constructors
        ],
        "data_constructors": [
            {
                "id": item.constructor_id.value,
                "name": item.name,
                "parent_type": item.parent_type,
                "field_types": [type_to_data(field) for field in item.field_types],
                "span": _span_to_data(item.span),
            }
            for item in module.data_constructors
        ],
        "functions": [
            {
                "id": item.function_id.value,
                "name": item.name,
                "type_parameters": list(item.type_parameters),
                "parameter_types": [type_to_data(value) for value in item.parameter_types],
                "result_type": type_to_data(item.result_type),
                "effects": sorted(item.effects),
                "span": _span_to_data(item.span),
                "external_module": item.external_module,
                "external_alias": item.external_alias,
                "external_name": item.external_name,
                "external_trust": item.external_trust,
                "external_contract_id": item.external_contract_id,
                "external_requires": (
                    list(item.external_requires)
                    if item.external_requires is not None else None
                ),
                "external_exceptions": (
                    [list(pair) for pair in item.external_exceptions]
                    if item.external_exceptions is not None else None
                ),
                "external_ensures": (
                    list(item.external_ensures)
                    if item.external_ensures is not None else None
                ),
            }
            for item in module.functions
        ],
    }


def serialize_module_v03(module: IRModuleV03) -> str:
    """Serialize validated IR v0.3 headers as deterministic compact JSON."""
    return json.dumps(
        module_v03_to_data(module),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def module_v03_from_data(value: object) -> IRModuleV03:
    """Decode a strict IR v0.3 header data tree; reject unknown or missing keys."""
    root_keys = {
        "schema_version", "name", "type_constructors", "data_constructors",
        "functions",
    }
    if not isinstance(value, dict) or set(value) != root_keys:
        raise ValueError("malformed IR v0.3 module object")
    if not isinstance(value["schema_version"], str) or not isinstance(value["name"], str):
        raise TypeError("IR v0.3 module name and schema version must be strings")
    for key in ("type_constructors", "data_constructors", "functions"):
        if not isinstance(value[key], list):
            raise TypeError(f"IR v0.3 '{key}' must be an array")

    type_constructors: list[TypeConstructorInfo] = []
    for item in value["type_constructors"]:
        if not isinstance(item, dict) or set(item) != {"name", "arity", "type_parameters"}:
            raise ValueError("malformed IR v0.3 type constructor")
        if (
            not isinstance(item["name"], str)
            or type(item["arity"]) is not int
            or not isinstance(item["type_parameters"], list)
            or any(not isinstance(name, str) for name in item["type_parameters"])
        ):
            raise ValueError("invalid IR v0.3 type constructor fields")
        type_constructors.append(
            TypeConstructorInfo(item["name"], item["arity"], tuple(item["type_parameters"]))
        )

    constructors: list[IRConstructorHeaderV03] = []
    for item in value["data_constructors"]:
        if not isinstance(item, dict) or set(item) != {
            "id", "name", "parent_type", "field_types", "span"
        }:
            raise ValueError("malformed IR v0.3 data constructor")
        if (
            type(item["id"]) is not int
            or not isinstance(item["name"], str)
            or not isinstance(item["parent_type"], str)
            or not isinstance(item["field_types"], list)
        ):
            raise ValueError("invalid IR v0.3 data constructor fields")
        constructors.append(IRConstructorHeaderV03(
            ConstructorId(item["id"]),
            item["name"],
            item["parent_type"],
            tuple(type_from_data(field) for field in item["field_types"]),
            _span_from_data(item["span"]),
        ))

    functions: list[IRFunctionHeaderV03] = []
    for item in value["functions"]:
        legacy_keys = {
            "id", "name", "type_parameters", "parameter_types", "result_type",
            "effects", "span",
        }
        external_keys = legacy_keys | {
            "external_module", "external_alias", "external_name", "external_trust",
        }
        contract_keys = external_keys | {
            "external_contract_id", "external_requires", "external_ensures",
        }
        exception_keys = contract_keys | {"external_exceptions"}
        if not isinstance(item, dict) or set(item) not in (
            legacy_keys, external_keys, contract_keys, exception_keys
        ):
            raise ValueError("malformed IR v0.3 function header")
        exceptions = item.get("external_exceptions")
        if exceptions is not None and (
            not isinstance(exceptions, list)
            or any(not isinstance(pair, list) or len(pair) != 2
                   or any(not isinstance(value, str) or not value for value in pair)
                   for pair in exceptions)
        ):
            raise ValueError("invalid IR v0.3 external exception mapping")
        has_contract_metadata = any(
            item.get(key) is not None
            for key in ("external_contract_id", "external_requires", "external_ensures")
        )
        if set(item) in (contract_keys, exception_keys) and has_contract_metadata and (
            not isinstance(item.get("external_contract_id"), str)
            or not isinstance(item.get("external_requires"), list)
            or any(not isinstance(value, str) for value in item["external_requires"])
            or not isinstance(item.get("external_ensures"), list)
            or any(not isinstance(value, str) for value in item["external_ensures"])
        ):
            raise ValueError("invalid IR v0.3 external contract fields")
        if (
            type(item["id"]) is not int
            or not isinstance(item["name"], str)
            or not isinstance(item["type_parameters"], list)
            or any(not isinstance(name, str) for name in item["type_parameters"])
            or not isinstance(item["parameter_types"], list)
            or not isinstance(item["effects"], list)
            or any(not isinstance(effect, str) for effect in item["effects"])
        ):
            raise ValueError("invalid IR v0.3 function header fields")
        functions.append(IRFunctionHeaderV03(
            FunctionId(item["id"]),
            item["name"],
            tuple(item["type_parameters"]),
            tuple(type_from_data(parameter) for parameter in item["parameter_types"]),
            type_from_data(item["result_type"]),
            frozenset(item["effects"]),
            _span_from_data(item["span"]),
            item.get("external_module"),
            item.get("external_alias"),
            item.get("external_name"),
            item.get("external_trust"),
            item.get("external_contract_id"),
            (
                tuple(item["external_requires"])
                if isinstance(item.get("external_requires"), list) else None
            ),
            (
                tuple(item["external_ensures"])
                if isinstance(item.get("external_ensures"), list) else None
            ),
            tuple(tuple(pair) for pair in exceptions) if exceptions is not None else None,
        ))

    module = IRModuleV03(
        value["name"],
        tuple(type_constructors),
        tuple(constructors),
        tuple(functions),
        value["schema_version"],
    )
    diagnostics = validate_module_v03(module)
    if diagnostics:
        raise ValueError("invalid IR v0.3 module: " + diagnostics[0].message)
    return module


def deserialize_module_v03(payload: str) -> IRModuleV03:
    """Parse and validate a serialized IR v0.3 declaration/header module."""
    try:
        value = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError("invalid IR v0.3 JSON") from exc
    return module_v03_from_data(value)
