"""Explicit, fail-closed Python interoperability contracts.

A contract checks values crossing the Verity/Python boundary. It does not
verify the implementation of an imported Python function or its dependencies.
"""
from __future__ import annotations

import ast
import builtins
import importlib
import importlib.metadata
import inspect
import operator
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Self

from packaging.markers import InvalidMarker, Marker
from packaging.specifiers import InvalidSpecifier, SpecifierSet


class InteropError(ValueError):
    """Invalid external contract or failed Python boundary check."""


class ExternalCallError(InteropError):
    """A declared, normalized failure returned by an external Python call."""

    def __init__(self, function: str, code: str):
        self.function = function
        self.code = code
        super().__init__(f"external function {function!r} failed with declared error {code!r}")


@dataclass(frozen=True, slots=True)
class ExternalOk:
    """Successful value from an explicitly requested result-style FFI call."""

    value: object


@dataclass(frozen=True, slots=True)
class ExternalErr:
    """Declared external exception, represented by its contract error code."""

    code: str


@dataclass(frozen=True, slots=True)
class TypeSpec:
    name: str
    arguments: tuple[TypeSpec, ...] = ()

    @classmethod
    def parse(cls, value: object) -> TypeSpec:
        if not isinstance(value, str) or not value.strip():
            raise InteropError("type specification must be a non-empty string")
        text = value.strip()
        match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[(.*)\])?", text)
        if match is None:
            raise InteropError(f"invalid type specification: {text!r}")
        name, body = match.groups()
        args: list[TypeSpec] = []
        if body is not None:
            if name == "Object":
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", body.strip()):
                    raise InteropError("Object type argument must be a nominal identifier")
                args.append(cls(body.strip()))
            else:
                depth = 0
                start = 0
                for index, char in enumerate(body):
                    if char == "[":
                        depth += 1
                    elif char == "]":
                        depth -= 1
                        if depth < 0:
                            raise InteropError("unbalanced generic type brackets")
                    elif char == "," and depth == 0:
                        args.append(cls.parse(body[start:index].strip()))
                        start = index + 1
                if depth != 0:
                    raise InteropError("unbalanced generic type brackets")
                args.append(cls.parse(body[start:].strip()))
        arities = {"List": 1, "Tuple": 1, "Dict": 2, "Optional": 1}
        if name in arities and len(args) != arities[name]:
            raise InteropError(f"{name} expects {arities[name]} type argument(s)")
        if name == "Object" and len(args) > 1:
            raise InteropError("Object accepts at most one nominal type argument")
        if name == "Callback" and args:
            raise InteropError("Callback does not accept type arguments")
        if name == "Resource" and args:
            raise InteropError("Resource does not accept type arguments")
        if name not in {*arities, "Any", "Int", "Bool", "String", "Bytes", "Float", "None", "Object", "Callback", "Resource"}:
            raise InteropError(f"unsupported boundary type: {name}")
        if name in {"Any", "Int", "Bool", "String", "Bytes", "Float", "None"} and args:
            raise InteropError(f"{name} does not accept type arguments")
        if name == "Object" and args and not args[0].name.isidentifier():
            raise InteropError("Object type argument must be a declared object type name")
        return cls(name, tuple(args))


def _matches(value: object, spec: TypeSpec, path: str) -> None:
    name = spec.name
    valid = {
        "Any": lambda v: True,
        "Int": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "Bool": lambda v: isinstance(v, bool),
        "String": lambda v: isinstance(v, str),
        "Bytes": lambda v: isinstance(v, bytes),
        "Float": lambda v: isinstance(v, float),
        "None": lambda v: v is None,
        # Object values cross the boundary only through explicit opaque handles.
        # The wrapped Python object and its invariants remain unverified.
        "Object": lambda v: isinstance(v, PythonObjectHandle),
        "Callback": lambda v: isinstance(v, PythonCallbackHandle),
    }
    if name == "Object" and spec.arguments:
        if not isinstance(value, PythonObjectHandle):
            raise InteropError(
                f"{path} expected Object[{spec.arguments[0].name}], got {type(value).__name__}"
            )
        if value.object_type != spec.arguments[0].name:
            raise InteropError(
                f"{path} expected Object[{spec.arguments[0].name}], "
                f"got Object[{value.object_type}]"
            )
        return
    if name == "Resource":
        if not isinstance(value, PythonResourceHandle):
            raise InteropError(f"{path} expected Resource, got {type(value).__name__}")
        value._borrow()
        return
    if name in valid:
        if not valid[name](value):
            raise InteropError(f"{path} expected {name}, got {type(value).__name__}")
        return
    if name == "Optional":
        if value is None:
            return
        _matches(value, spec.arguments[0], path)
        return
    if name == "List":
        if not isinstance(value, list):
            raise InteropError(f"{path} expected List, got {type(value).__name__}")
        for index, item in enumerate(value):
            _matches(item, spec.arguments[0], f"{path}[{index}]")
        return
    if name == "Tuple":
        if not isinstance(value, tuple):
            raise InteropError(f"{path} expected Tuple, got {type(value).__name__}")
        for index, item in enumerate(value):
            _matches(item, spec.arguments[0], f"{path}[{index}]")
        return
    if name == "Dict":
        if not isinstance(value, dict):
            raise InteropError(f"{path} expected Dict, got {type(value).__name__}")
        for key, item in value.items():
            _matches(key, spec.arguments[0], f"{path}.<key>")
            _matches(item, spec.arguments[1], f"{path}[{key!r}]")
        return
    raise InteropError(f"unsupported boundary type: {name}")


@dataclass(frozen=True, slots=True)
class ParameterContract:
    name: str
    type: TypeSpec
    ownership: str = "borrow"


@dataclass(frozen=True, slots=True)
class ExternalFunctionContract:
    name: str
    parameters: tuple[ParameterContract, ...]
    returns: TypeSpec
    effect: str = "unknown"
    requires: tuple[str, ...] = ()
    ensures: tuple[str, ...] = ()
    exceptions: tuple[tuple[str, str], ...] = ()
    object_type: str | None = None
    async_call: bool = False

    @classmethod
    def from_data(cls, data: object) -> ExternalFunctionContract:
        if not isinstance(data, Mapping):
            raise InteropError("function contract must be an object")
        if set(data) - {"name", "parameters", "returns", "effect", "requires", "ensures", "exceptions", "object_type", "async"}:
            raise InteropError("function contract contains unknown fields")
        name = data.get("name")
        params = data.get("parameters")
        if not isinstance(name, str) or not name.isidentifier():
            raise InteropError("function contract name must be a Python identifier")
        if not isinstance(params, list):
            raise InteropError("function contract parameters must be a list")
        parsed: list[ParameterContract] = []
        seen: set[str] = set()
        for item in params:
            if not isinstance(item, Mapping) or set(item) - {"name", "type", "ownership"} or not {"name", "type"} <= set(item):
                raise InteropError("each parameter requires name and type, with optional ownership")
            param_name = item["name"]
            if not isinstance(param_name, str) or not param_name.isidentifier() or param_name in seen:
                raise InteropError("parameter names must be unique Python identifiers")
            seen.add(param_name)
            param_type = TypeSpec.parse(item["type"])
            ownership = item.get("ownership", "borrow")
            if ownership not in {"borrow", "consume"} or (ownership == "consume" and param_type.name != "Resource"):
                raise InteropError("ownership must be borrow, or consume for Resource parameters")
            parsed.append(ParameterContract(param_name, param_type, ownership))
        if "returns" not in data:
            raise InteropError("function contract requires a return type")
        effect = data.get("effect", "unknown")
        if effect not in {"pure", "io", "state", "unknown"}:
            raise InteropError("effect must be pure, io, state, or unknown")
        requires = _parse_predicates(data.get("requires", []), "requires")
        ensures = _parse_predicates(data.get("ensures", []), "ensures")
        raw_exceptions = data.get("exceptions", {})
        if not isinstance(raw_exceptions, Mapping):
            raise InteropError("exceptions must map Python exception class names to stable error codes")
        exceptions: list[tuple[str, str]] = []
        for exception_name, error_code in raw_exceptions.items():
            exception_type = (
                getattr(builtins, exception_name, None)
                if isinstance(exception_name, str) and exception_name.isidentifier()
                else None
            )
            if (not isinstance(exception_type, type)
                    or not issubclass(exception_type, Exception)
                    or not isinstance(error_code, str)
                    or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", error_code)):
                raise InteropError(
                    "exception mappings require built-in Exception subclasses "
                    "and stable uppercase error codes"
                )
            exceptions.append((exception_name, error_code))
        parameter_names = {item.name for item in parsed}
        for phase, predicates, allowed in (
            ("requires", requires, parameter_names),
            ("ensures", ensures, parameter_names | {"result"}),
        ):
            for expression in predicates:
                names = _predicate_names(ast.parse(expression, mode="eval").body)
                unknown = names - allowed
                if unknown:
                    raise InteropError(
                        f"{phase} expression references unknown name(s): {', '.join(sorted(unknown))}"
                    )
        returns = TypeSpec.parse(data["returns"])
        object_type = data.get("object_type")
        async_call = data.get("async", False)
        if not isinstance(async_call, bool):
            raise InteropError("async must be a boolean")
        if object_type is None and returns.name == "Object" and returns.arguments:
            object_type = returns.arguments[0].name
        if object_type is not None and (
            not isinstance(object_type, str) or not object_type.isidentifier() or returns.name != "Object"
        ):
            raise InteropError("object_type requires an Object return and a valid type name")
        if returns.name == "Object" and returns.arguments and object_type != returns.arguments[0].name:
            raise InteropError("object_type must match the Object return's nominal type")
        return cls(name, tuple(parsed), returns, effect, requires, ensures, tuple(exceptions), object_type, async_call)

 
_BINARY_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                     ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
_COMPARE_OPERATORS = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
                      ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}


def _parse_predicates(value: object, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() or len(x) > 512 for x in value):
        raise InteropError(f"{field} must be a list of non-empty expressions (max 512 chars)")
    result = []
    for expression in value:
        try:
            node = ast.parse(expression, mode="eval").body
        except SyntaxError as exc:
            raise InteropError(f"invalid {field} expression: {expression!r}") from exc
        _validate_predicate_node(node)
        result.append(expression)
    return tuple(result)


def _predicate_names(node: ast.expr) -> set[str]:
    if isinstance(node, ast.Name):
        return {node.id}
    names: set[str] = set()
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.expr):
            names.update(_predicate_names(child))
    return names


def _validate_predicate_node(node: ast.expr) -> None:
    if isinstance(node, ast.Constant) and type(node.value) in {int, bool, str}:
        return
    if isinstance(node, ast.Name) and node.id.isidentifier() and not node.id.startswith("_"):
        return
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        _validate_predicate_node(node.left)
        _validate_predicate_node(node.right)
        return
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub, ast.UAdd)):
        _validate_predicate_node(node.operand)
        return
    if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
        for item in node.values:
            _validate_predicate_node(item)
        return
    if isinstance(node, ast.Compare) and all(type(op) in _COMPARE_OPERATORS for op in node.ops):
        _validate_predicate_node(node.left)
        for item in node.comparators:
            _validate_predicate_node(item)
        return
    raise InteropError("contract expression uses an unsupported or unsafe operation")


def _bounded_predicate_value(value: object) -> object:
    if type(value) is int and value.bit_length() > 4096:
        raise InteropError("contract integer exceeds the 4096-bit evaluation limit")
    if isinstance(value, str) and len(value) > 1_000_000:
        raise InteropError("contract string exceeds the 1 MiB evaluation limit")
    return value


def _evaluate_predicate(node: ast.expr, env: Mapping[str, object]) -> object:
    if isinstance(node, ast.Constant):
        return _bounded_predicate_value(node.value)
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise InteropError(f"contract expression references unknown name {node.id!r}")
        return _bounded_predicate_value(env[node.id])
    if isinstance(node, ast.BinOp):
        left, right = _evaluate_predicate(node.left, env), _evaluate_predicate(node.right, env)
        if type(left) not in {int, str} or type(right) is not type(left):
            raise InteropError("contract arithmetic requires matching Int or String operands")
        if isinstance(node.op, (ast.FloorDiv, ast.Mod)) and right == 0:
            raise InteropError("contract expression divides by zero")
        # Bound allocations before executing operations: checking the result
        # afterwards is too late for large integer products/string concatenations.
        if isinstance(node.op, ast.Add) and isinstance(left, str) and len(left) + len(right) > 1_000_000:
            raise InteropError("contract string exceeds the 1 MiB evaluation limit")
        if isinstance(node.op, ast.Add) and type(left) is int and max(left.bit_length(), right.bit_length()) > 4096:
            raise InteropError("contract integer exceeds the 4096-bit evaluation limit")
        if isinstance(node.op, ast.Mult) and type(left) is int and left and right and left.bit_length() + right.bit_length() > 4097:
            raise InteropError("contract integer exceeds the 4096-bit evaluation limit")
        try:
            result = _BINARY_OPERATORS[type(node.op)](left, right)
        except (ArithmeticError, TypeError, ValueError) as exc:
            raise InteropError(f"contract arithmetic failed: {type(exc).__name__}") from exc
        return _bounded_predicate_value(result)
    if isinstance(node, ast.UnaryOp):
        value = _evaluate_predicate(node.operand, env)
        if isinstance(node.op, ast.Not):
            if type(value) is not bool:
                raise InteropError("contract 'not' requires Bool")
            return not value
        if type(value) is not int:
            raise InteropError("contract unary arithmetic requires Int")
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BoolOp):
        # Match Python's short-circuit semantics. Apart from being surprising,
        # eager evaluation can turn a valid guarded predicate into a runtime
        # error (for example: x != 0 and 10 // x > 1).
        is_and = isinstance(node.op, ast.And)
        for item in node.values:
            value = _evaluate_predicate(item, env)
            if type(value) is not bool:
                raise InteropError("contract boolean operators require Bool operands")
            if is_and and not value:
                return False
            if not is_and and value:
                return True
        return is_and
    if isinstance(node, ast.Compare):
        left = _evaluate_predicate(node.left, env)
        for op, expr in zip(node.ops, node.comparators):
            right = _evaluate_predicate(expr, env)
            if type(left) is not type(right) or not _COMPARE_OPERATORS[type(op)](left, right):
                return False
            left = right
        return True
    raise InteropError("unsupported contract expression")


def _check_predicates(expressions: tuple[str, ...], env: Mapping[str, object],
                      phase: str, name: str) -> None:
    for expression in expressions:
        try:
            result = _evaluate_predicate(ast.parse(expression, mode="eval").body, env)
        except InteropError as exc:
            raise InteropError(f"{name} {phase} could not be checked: {exc}") from exc
        if type(result) is not bool:
            raise InteropError(f"{name} {phase} must evaluate to Bool: {expression}")
        if not result:
            raise InteropError(f"{name} {phase} failed: {expression}")


@dataclass(frozen=True, slots=True)
class PythonDependency:
    distribution: str
    version: str
    module: str
    marker: str | None = None

    def applies_to_current_environment(self) -> bool:
        return self.marker is None or Marker(self.marker).evaluate()

    @classmethod
    def from_data(cls, data: object) -> PythonDependency:
        if (not isinstance(data, Mapping)
                or set(data) - {"distribution", "version", "module", "marker"}
                or not {"distribution", "version", "module"} <= set(data)):
            raise InteropError("dependency requires distribution, version, and module, with optional marker")
        distribution, version, module = (data[k] for k in ("distribution", "version", "module"))
        marker = data.get("marker")
        if marker is not None:
            if not isinstance(marker, str) or not marker.strip():
                raise InteropError("dependency marker must be a non-empty PEP 508 marker string")
            try:
                Marker(marker)
            except InvalidMarker as exc:
                raise InteropError("invalid dependency platform marker") from exc
        if not all(isinstance(v, str) and v.strip() for v in (distribution, version, module)):
            raise InteropError("dependency fields must be non-empty strings")
        if not re.fullmatch(r"(?:==|>=|~=)[A-Za-z0-9.*+!-]+", version):
            raise InteropError("dependency version must use an explicit ==, >=, or ~= constraint")
        try:
            SpecifierSet(version)
        except InvalidSpecifier as exc:
            raise InteropError(f"invalid dependency version constraint: {version}") from exc
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", module):
            raise InteropError("dependency module must be a dotted Python module name")
        return cls(distribution, version, module, marker)


@dataclass(frozen=True, slots=True)
class PythonDependencyLock:
    """Deterministic exact-version lock for one manifest's declared distributions."""

    module: str
    dependencies: tuple[PythonDependency, ...]

    @classmethod
    def from_data(cls, data: object) -> PythonDependencyLock:
        if not isinstance(data, Mapping) or set(data) != {
            "schema", "schema_version", "module", "dependencies"
        }:
            raise InteropError("dependency lock has an invalid shape")
        if data.get("schema") != "verity-python-lock" or data.get("schema_version") != "1.0":
            raise InteropError("unsupported Python dependency lock schema")
        module = data.get("module")
        raw_dependencies = data.get("dependencies")
        if (not isinstance(module, str)
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", module)
                or not isinstance(raw_dependencies, list)):
            raise InteropError("dependency lock module or dependencies are invalid")
        dependencies = tuple(PythonDependency.from_data(item) for item in raw_dependencies)
        if any(not item.version.startswith("==") for item in dependencies):
            raise InteropError("dependency lock entries must pin exact versions with ==")
        if any(item.module != module for item in dependencies):
            raise InteropError("dependency lock entries must match the locked module")
        keys = [(item.distribution.casefold(), item.module) for item in dependencies]
        if len(keys) != len(set(keys)):
            raise InteropError("dependency lock contains duplicate distributions")
        if tuple(sorted(dependencies, key=lambda item: (item.distribution.casefold(), item.module))) != dependencies:
            raise InteropError("dependency lock entries must be sorted deterministically")
        return cls(module, dependencies)

    def to_data(self) -> dict[str, object]:
        return {
            "schema": "verity-python-lock",
            "schema_version": "1.0",
            "module": self.module,
            "dependencies": [
                {"distribution": item.distribution, "version": item.version, "module": item.module,
                 **({"marker": item.marker} if item.marker is not None else {})}
                for item in self.dependencies
            ],
        }


def create_dependency_lock(manifest: InteropManifest) -> PythonDependencyLock:
    """Pin each declared distribution to its installed version; never resolves or installs packages."""
    pinned: list[PythonDependency] = []
    for dependency in manifest.dependencies:
        if not dependency.applies_to_current_environment():
            continue
        try:
            installed = importlib.metadata.version(dependency.distribution)
        except importlib.metadata.PackageNotFoundError as exc:
            raise InteropError(
                f"dependency {dependency.distribution!r} is not installed"
            ) from exc
        if installed not in SpecifierSet(dependency.version):
            raise InteropError(
                f"dependency {dependency.distribution} {installed} does not satisfy {dependency.version}"
            )
        pinned.append(PythonDependency(dependency.distribution, f"=={installed}", dependency.module, dependency.marker))
    pinned.sort(key=lambda item: (item.distribution.casefold(), item.module))
    return PythonDependencyLock(manifest.module, tuple(pinned))


def _check_dependency_lock(
    manifest: InteropManifest, lock: PythonDependencyLock
) -> None:
    if lock.module != manifest.module:
        raise InteropError("dependency lock module does not match the interop manifest")
    expected = {
        (item.distribution.casefold(), item.module): item.version
        for item in manifest.dependencies if item.applies_to_current_environment()
    }
    actual = {
        (item.distribution.casefold(), item.module): item.version
        for item in lock.dependencies
    }
    if set(expected) != set(actual):
        raise InteropError("dependency lock entries do not match the interop manifest")
    expected_markers = {
        (item.distribution.casefold(), item.module): item.marker
        for item in manifest.dependencies if item.applies_to_current_environment()
    }
    actual_markers = {
        (item.distribution.casefold(), item.module): item.marker
        for item in lock.dependencies
    }
    if expected_markers != actual_markers:
        raise InteropError("dependency lock platform markers do not match the interop manifest")
    for dependency in manifest.dependencies:
        if not dependency.applies_to_current_environment():
            continue
        key = (dependency.distribution.casefold(), dependency.module)
        locked_version = actual[key]
        exact_version = locked_version[2:]
        if not locked_version.startswith("==") or exact_version not in SpecifierSet(dependency.version):
            raise InteropError(
                f"locked version for {dependency.distribution} violates manifest constraint"
            )
        try:
            installed = importlib.metadata.version(dependency.distribution)
        except importlib.metadata.PackageNotFoundError as exc:
            raise InteropError(
                f"dependency {dependency.distribution!r} is not installed"
            ) from exc
        if installed != exact_version:
            raise InteropError(
                f"dependency {dependency.distribution} {installed} does not match locked version {exact_version}"
            )


@dataclass(frozen=True, slots=True)
class InteropManifest:
    schema_version: str
    module: str
    trust: str
    dependencies: tuple[PythonDependency, ...]
    functions: tuple[ExternalFunctionContract, ...]
    objects: Mapping[str, tuple[ExternalFunctionContract, ...]]

    @classmethod
    def from_data(cls, data: object) -> InteropManifest:
        if not isinstance(data, Mapping):
            raise InteropError("interop manifest must be an object")
        allowed = {"schema", "schema_version", "module", "trust", "dependencies", "functions", "objects"}
        if set(data) - allowed:
            raise InteropError("interop manifest contains unknown fields")
        if data.get("schema") != "verity-python-interop":
            raise InteropError("unsupported interop manifest schema")
        if data.get("schema_version") != "1.0":
            raise InteropError("unsupported interop manifest version")
        module = data.get("module")
        if not isinstance(module, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", module):
            raise InteropError("module must be a dotted Python module name")
        trust = data.get("trust")
        if trust not in {"trusted_interface", "unverified_dependency"}:
            raise InteropError("trust must be trusted_interface or unverified_dependency")
        dependencies = data.get("dependencies", [])
        functions = data.get("functions")
        objects = data.get("objects", [])
        if not isinstance(dependencies, list) or not isinstance(functions, list) or not isinstance(objects, list):
            raise InteropError("dependencies, functions, and objects must be lists")
        parsed_deps = tuple(PythonDependency.from_data(item) for item in dependencies)
        parsed_functions = tuple(ExternalFunctionContract.from_data(item) for item in functions)
        parsed_objects: dict[str, tuple[ExternalFunctionContract, ...]] = {}
        for raw_object in objects:
            if not isinstance(raw_object, Mapping) or set(raw_object) != {"name", "methods"}:
                raise InteropError("each object contract requires exactly name and methods")
            object_name, raw_methods = raw_object["name"], raw_object["methods"]
            if not isinstance(object_name, str) or not object_name.isidentifier() or object_name in parsed_objects:
                raise InteropError("object contract names must be unique identifiers")
            if not isinstance(raw_methods, list):
                raise InteropError("object methods must be a list")
            methods = tuple(ExternalFunctionContract.from_data(item) for item in raw_methods)
            if len({method.name for method in methods}) != len(methods):
                raise InteropError(f"duplicate method in Object[{object_name}]")
            parsed_objects[object_name] = methods
        def validate_object_references(contract: ExternalFunctionContract) -> None:
            specs = [parameter.type for parameter in contract.parameters] + [contract.returns]
            pending = list(specs)
            while pending:
                spec = pending.pop()
                if spec.name == "Object" and spec.arguments and spec.arguments[0].name not in parsed_objects:
                    raise InteropError(f"{contract.name} references undeclared object type {spec.arguments[0].name}")
                pending.extend(spec.arguments)
            if contract.object_type is not None and contract.object_type not in parsed_objects:
                raise InteropError(f"function {contract.name} references undeclared object type {contract.object_type}")
        for function in parsed_functions:
            validate_object_references(function)
        for methods in parsed_objects.values():
            for method in methods:
                validate_object_references(method)
        names = [item.name for item in parsed_functions]
        if len(names) != len(set(names)):
            raise InteropError("external function names must be unique")
        return cls("1.0", module, trust, parsed_deps, parsed_functions, MappingProxyType(parsed_objects))


class PythonResourceHandle:
    """Runtime-owned resource with explicit close and single-consumer transfer."""

    __slots__ = ("_closer", "_state", "_value")

    def __init__(self, value: object, closer: object):
        if not callable(closer):
            raise InteropError("resource closer must be callable")
        self._value = value
        self._closer = closer
        self._state = "owned"

    @property
    def state(self) -> str:
        return self._state

    def _borrow(self) -> object:
        if self._state != "owned":
            raise InteropError(f"resource is {self._state}")
        return self._value

    def _move(self) -> None:
        if self._state != "owned":
            raise InteropError(f"resource is {self._state}")
        self._state = "moved"

    def close(self) -> None:
        if self._state == "closed":
            return
        if self._state != "owned":
            raise InteropError(f"cannot close resource after ownership was {self._state}")
        try:
            self._closer(self._value)
        finally:
            self._state = "closed"

    def __enter__(self) -> Self:
        self._borrow()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()


def create_python_resource(value: object, close: object | None = None) -> PythonResourceHandle:
    """Wrap a resource; consume parameters transfer ownership to the external callee."""
    closer = close if close is not None else getattr(value, "close", None)
    if not callable(closer):
        raise InteropError("resource requires an explicit callable close operation")
    if close is not None:
        return PythonResourceHandle(value, close)
    return PythonResourceHandle(value, lambda resource: closer())


class PythonResourceScope:
    """Lexical owner for resources; closes still-owned handles in reverse order.

    A resource transferred with the FFI `consume` contract is no longer owned
    by this scope and is deliberately skipped. The foreign callee is then
    responsible for its lifetime. Cleanup attempts every remaining resource;
    the first cleanup failure is reported only after the rest have been tried.
    """

    __slots__ = ("_closed", "_resources")

    def __init__(self) -> None:
        self._resources: list[PythonResourceHandle] = []
        self._closed = False

    def own(self, resource: PythonResourceHandle) -> PythonResourceHandle:
        if self._closed:
            raise InteropError("resource scope is closed")
        if not isinstance(resource, PythonResourceHandle):
            raise InteropError("resource scope accepts only PythonResourceHandle values")
        resource._borrow()
        if any(item is resource for item in self._resources):
            raise InteropError("resource is already owned by this scope")
        self._resources.append(resource)
        return resource

    def adopt(self, value: object, close: object | None = None) -> PythonResourceHandle:
        """Wrap and register a newly acquired resource in this lexical scope."""
        return self.own(create_python_resource(value, close))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        first_error: Exception | None = None
        for resource in reversed(self._resources):
            if resource.state != "owned":
                continue
            try:
                resource.close()
            except Exception as exc:  # noqa: BLE001 - cleanup must continue
                if first_error is None:
                    first_error = exc
        self._resources.clear()
        if first_error is not None:
            raise InteropError(
                f"resource scope cleanup failed ({type(first_error).__name__})"
            ) from None

    def __enter__(self) -> Self:
        if self._closed:
            raise InteropError("resource scope is closed")
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()


class PythonCallbackHandle:
    """Typed callable crossing into Python with an explicit closeable lifetime."""

    __slots__ = ("_closed", "_function", "parameters", "returns", "trust")

    def __init__(self, function: object, parameters: tuple[TypeSpec, ...], returns: TypeSpec, trust: str):
        if not callable(function):
            raise InteropError("callback target must be callable")
        self._function = function
        self.parameters = parameters
        self.returns = returns
        self.trust = trust
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        self._closed = True

    def __enter__(self) -> Self:
        if self._closed:
            raise InteropError("callback is closed")
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def __call__(self, *args: object) -> object:
        if self._closed:
            raise InteropError("callback is closed")
        if len(args) != len(self.parameters):
            raise InteropError("callback received the wrong number of arguments")
        for index, (value, spec) in enumerate(zip(args, self.parameters)):
            _matches(value, spec, f"callback.arg{index}")
        try:
            result = self._function(*args)
        except Exception as exc:  # noqa: BLE001 - normalize callback exceptions
            raise InteropError(f"Verity callback raised {type(exc).__name__}") from None
        _matches(result, self.returns, "callback.return")
        return result


def create_python_callback(
    function: object, parameter_types: tuple[str, ...], return_type: str,
    *, trust: str = "trusted_interface",
) -> PythonCallbackHandle:
    """Create a typed callback; the caller must close it after Python stops retaining it."""
    if trust not in {"trusted_interface", "unverified_dependency"}:
        raise InteropError("invalid callback trust label")
    return PythonCallbackHandle(
        function, tuple(TypeSpec.parse(item) for item in parameter_types),
        TypeSpec.parse(return_type), trust,
    )



class PythonCallbackScope:
    """Lexical owner for callbacks exposed to Python.

    Closing the scope invalidates every callback created or adopted by it,
    in reverse registration order. This is a runtime lifetime guard; it does
    not prove that foreign Python code stopped retaining a callback earlier.
    """

    __slots__ = ("_callbacks", "_closed")

    def __init__(self) -> None:
        self._callbacks: list[PythonCallbackHandle] = []
        self._closed = False

    def own(self, callback: PythonCallbackHandle) -> PythonCallbackHandle:
        if self._closed:
            raise InteropError("callback scope is closed")
        if not isinstance(callback, PythonCallbackHandle):
            raise InteropError("callback scope accepts only PythonCallbackHandle values")
        if callback.closed:
            raise InteropError("cannot adopt a closed callback")
        if any(item is callback for item in self._callbacks):
            raise InteropError("callback is already owned by this scope")
        self._callbacks.append(callback)
        return callback

    def create(
        self,
        function: object,
        parameter_types: tuple[str, ...],
        return_type: str,
        *,
        trust: str = "trusted_interface",
    ) -> PythonCallbackHandle:
        """Create and register a checked callback in this lexical scope."""
        callback = create_python_callback(
            function, parameter_types, return_type, trust=trust
        )
        return self.own(callback)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for callback in reversed(self._callbacks):
            callback.close()
        self._callbacks.clear()

    def __enter__(self) -> Self:
        if self._closed:
            raise InteropError("callback scope is closed")
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()


@dataclass(frozen=True, slots=True, eq=False)
class PythonObjectHandle:
    """Opaque reference to a Python object crossing a declared FFI boundary.

    The handle exposes no attribute forwarding. It can only be passed to
    another explicitly contracted foreign function.
    """
    _value: object
    trust: str
    object_type: str = "Object"
    _methods: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))

    def call_method(self, name: str, *args: object, **kwargs: object) -> object:
        """Invoke only a method explicitly declared for this opaque object type."""
        try:
            method = self._methods[name]
        except KeyError as exc:
            raise InteropError(f"method {name!r} is not declared for Object[{self.object_type}]") from exc
        return method(*args, **kwargs)

    def __repr__(self) -> str:
        return f"PythonObjectHandle(type={self.object_type!r}, trust={self.trust!r})"


def _unwrap(value: object, spec: TypeSpec) -> object:
    if spec.name == "Object":
        assert isinstance(value, PythonObjectHandle)
        return value._value
    if spec.name == "Resource":
        assert isinstance(value, PythonResourceHandle)
        return value._borrow()
    if spec.name == "Optional":
        return None if value is None else _unwrap(value, spec.arguments[0])
    if spec.name == "List":
        return [_unwrap(item, spec.arguments[0]) for item in value]
    if spec.name == "Tuple":
        return tuple(_unwrap(item, spec.arguments[0]) for item in value)
    if spec.name == "Dict":
        return {
            _unwrap(key, spec.arguments[0]): _unwrap(item, spec.arguments[1])
            for key, item in value.items()
        }
    return value


def _wrap(value: object, spec: TypeSpec, trust: str, object_types: Mapping[str, tuple[ExternalFunctionContract, ...]] | None = None, object_type: str | None = None) -> object:
    if spec.name == "Resource":
        if isinstance(value, PythonResourceHandle):
            value._borrow()
            return value
        return create_python_resource(value)
    if spec.name == "Object":
        selected_type = object_type or (
            spec.arguments[0].name if spec.arguments else "Object"
        )
        if isinstance(value, PythonObjectHandle):
            if selected_type != "Object" and value.object_type != selected_type:
                raise InteropError(
                    f"expected Object[{selected_type}], got Object[{value.object_type}]"
                )
            return value
        if value is None:
            raise InteropError("Python Object return cannot be None; declare Optional[Object]")
        methods: dict[str, object] = {}
        for method_contract in (object_types or {}).get(selected_type, ()):
            method_value = getattr(value, method_contract.name, None)
            if not callable(method_value):
                raise InteropError(f"external object lacks declared method {method_contract.name!r}")
            methods[method_contract.name] = ExternalPythonFunction(
                method_value, method_contract, trust, object_types
            )
        return PythonObjectHandle(value, trust, selected_type, MappingProxyType(methods))
    if spec.name == "Optional":
        return None if value is None else _wrap(value, spec.arguments[0], trust, object_types)
    if spec.name == "List":
        return [_wrap(item, spec.arguments[0], trust, object_types) for item in value]
    if spec.name == "Tuple":
        return tuple(_wrap(item, spec.arguments[0], trust, object_types) for item in value)
    if spec.name == "Dict":
        return {
            _wrap(key, spec.arguments[0], trust, object_types): _wrap(item, spec.arguments[1], trust, object_types)
            for key, item in value.items()
        }
    return value


@dataclass(frozen=True, slots=True, init=False)
class ExternalPythonFunction:
    """Immutable runtime-checked callable; implementation remains external/unverified."""

    _function: object
    contract: ExternalFunctionContract
    trust: str
    _object_types: Mapping[str, tuple[ExternalFunctionContract, ...]]

    def __init__(
        self, function: object, contract: ExternalFunctionContract, trust: str,
        object_types: Mapping[str, tuple[ExternalFunctionContract, ...]] | None = None,
    ) -> None:
        if not callable(function):
            raise InteropError(f"external symbol {contract.name!r} is not callable")
        object.__setattr__(self, "_function", function)
        object.__setattr__(self, "contract", contract)
        object.__setattr__(self, "trust", trust)
        object.__setattr__(self, "_object_types", object_types or {})

    def _transfer_consumed_resources(self, bound: Mapping[str, object]) -> None:
        resources = [
            bound[parameter.name]
            for parameter in self.contract.parameters
            if parameter.type.name == "Resource"
        ]
        if len({id(item) for item in resources}) != len(resources):
            raise InteropError("the same resource cannot be passed to multiple parameters")
        for parameter in self.contract.parameters:
            if parameter.ownership == "consume":
                resource = bound[parameter.name]
                assert isinstance(resource, PythonResourceHandle)
                resource._move()

    def __call__(self, *args: object, **kwargs: object) -> object:
        if self.contract.async_call:
            raise InteropError(f"{self.contract.name} is asynchronous; use call_async")
        if len(args) > len(self.contract.parameters):
            raise InteropError(f"{self.contract.name} received too many positional arguments")
        bound: dict[str, object] = {}
        for parameter, value in zip(self.contract.parameters, args):
            bound[parameter.name] = value
        for key, value in kwargs.items():
            if key not in {p.name for p in self.contract.parameters} or key in bound:
                raise InteropError(f"{self.contract.name} received unexpected or duplicate argument {key!r}")
            bound[key] = value
        missing = [p.name for p in self.contract.parameters if p.name not in bound]
        if missing:
            raise InteropError(f"{self.contract.name} missing argument(s): {', '.join(missing)}")
        for parameter in self.contract.parameters:
            _matches(bound[parameter.name], parameter.type, f"{self.contract.name}.{parameter.name}")
        _check_predicates(self.contract.requires, bound, "precondition", self.contract.name)
        converted_args = tuple(
            _unwrap(value, parameter.type)
            for value, parameter in zip(args, self.contract.parameters)
        )
        parameters_by_name = {parameter.name: parameter for parameter in self.contract.parameters}
        converted_kwargs = {
            key: _unwrap(value, parameters_by_name[key].type)
            for key, value in kwargs.items()
        }
        self._transfer_consumed_resources(bound)
        try:
            result = self._function(*converted_args, **converted_kwargs)
        except Exception as exc:  # noqa: BLE001 - normalize arbitrary foreign exceptions
            # Only explicitly mapped built-in exception classes cross as stable codes.
            for exception_name, error_code in self.contract.exceptions:
                exception_type = getattr(builtins, exception_name, None)
                if (isinstance(exception_type, type)
                        and issubclass(exception_type, BaseException)
                        and isinstance(exc, exception_type)):
                    raise ExternalCallError(self.contract.name, error_code) from None
            raise InteropError(
                f"external function {self.contract.name!r} raised {type(exc).__name__}"
            ) from None
        result = _wrap(result, self.contract.returns, self.trust, self._object_types, self.contract.object_type)
        _matches(result, self.contract.returns, f"{self.contract.name}.return")
        _check_predicates(self.contract.ensures, {**bound, "result": result}, "postcondition", self.contract.name)
        return result

    def call_result(self, *args: object, **kwargs: object) -> ExternalOk | ExternalErr:
        """Convert only declared foreign exceptions to values.

        Boundary validation failures and undeclared exceptions still raise.
        This is a runtime API; source-level Result lowering is separate.
        """
        try:
            return ExternalOk(self(*args, **kwargs))
        except ExternalCallError as exc:
            return ExternalErr(exc.code)

    async def call_async_result(self, *args: object, **kwargs: object) -> ExternalOk | ExternalErr:
        """Async counterpart of call_result, including failures during await."""
        try:
            return ExternalOk(await self.call_async(*args, **kwargs))
        except ExternalCallError as exc:
            return ExternalErr(exc.code)

    async def call_async(self, *args: object, **kwargs: object) -> object:
        """Invoke an explicitly asynchronous external function with checked boundaries."""
        if not self.contract.async_call:
            raise InteropError(f"{self.contract.name} is not declared asynchronous")
        if len(args) > len(self.contract.parameters):
            raise InteropError(f"{self.contract.name} received too many positional arguments")
        bound: dict[str, object] = {}
        for parameter, value in zip(self.contract.parameters, args):
            bound[parameter.name] = value
        for key, value in kwargs.items():
            if key not in {p.name for p in self.contract.parameters} or key in bound:
                raise InteropError(f"{self.contract.name} received unexpected or duplicate argument {key!r}")
            bound[key] = value
        missing = [p.name for p in self.contract.parameters if p.name not in bound]
        if missing:
            raise InteropError(f"{self.contract.name} missing argument(s): {', '.join(missing)}")
        for parameter in self.contract.parameters:
            _matches(bound[parameter.name], parameter.type, f"{self.contract.name}.{parameter.name}")
        _check_predicates(self.contract.requires, bound, "precondition", self.contract.name)
        by_name = {parameter.name: parameter for parameter in self.contract.parameters}
        converted_args = tuple(_unwrap(value, parameter.type) for value, parameter in zip(args, self.contract.parameters))
        converted_kwargs = {key: _unwrap(value, by_name[key].type) for key, value in kwargs.items()}
        self._transfer_consumed_resources(bound)
        try:
            pending = self._function(*converted_args, **converted_kwargs)
        except Exception as exc:  # noqa: BLE001 - normalize external exceptions
            for exception_name, error_code in self.contract.exceptions:
                exception_type = getattr(builtins, exception_name, None)
                if isinstance(exception_type, type) and issubclass(exception_type, Exception) and isinstance(exc, exception_type):
                    raise ExternalCallError(self.contract.name, error_code) from None
            raise InteropError(
                f"external function {self.contract.name!r} raised {type(exc).__name__}"
            ) from None
        if not inspect.isawaitable(pending):
            raise InteropError(f"{self.contract.name} did not return an awaitable")
        try:
            result = await pending
        except Exception as exc:  # noqa: BLE001 - normalize async external exceptions
            for exception_name, error_code in self.contract.exceptions:
                exception_type = getattr(builtins, exception_name, None)
                if isinstance(exception_type, type) and issubclass(exception_type, Exception) and isinstance(exc, exception_type):
                    raise ExternalCallError(self.contract.name, error_code) from None
            raise InteropError(
                f"external function {self.contract.name!r} raised {type(exc).__name__}"
            ) from None
        result = _wrap(result, self.contract.returns, self.trust, self._object_types, self.contract.object_type)
        _matches(result, self.contract.returns, f"{self.contract.name}.return")
        _check_predicates(self.contract.ensures, {**bound, "result": result}, "postcondition", self.contract.name)
        return result


@dataclass(frozen=True, slots=True, init=False)
class PythonModule:
    """Immutable loaded module with an explicit, trust-labelled contract surface."""

    manifest: InteropManifest
    _module: object
    functions: Mapping[str, ExternalPythonFunction]

    def __init__(self, manifest: InteropManifest, module_object: object) -> None:
        functions = {
            contract.name: ExternalPythonFunction(
                getattr(module_object, contract.name, None), contract, manifest.trust, manifest.objects
            )
            for contract in manifest.functions
        }
        object.__setattr__(self, "manifest", manifest)
        object.__setattr__(self, "_module", module_object)
        object.__setattr__(self, "functions", MappingProxyType(functions))

    def call(self, name: str, *args: object, **kwargs: object) -> object:
        try:
            function = self.functions[name]
        except KeyError as exc:
            raise InteropError(f"{name!r} is not declared in the external contract") from exc
        return function(*args, **kwargs)

    async def call_async(self, name: str, *args: object, **kwargs: object) -> object:
        try:
            function = self.functions[name]
        except KeyError as exc:
            raise InteropError(f"{name!r} is not declared in the external contract") from exc
        return await function.call_async(*args, **kwargs)


def load_python_module(
    manifest: InteropManifest,
    *,
    check_dependencies: bool = True,
    dependency_lock: PythonDependencyLock | None = None,
) -> PythonModule:
    """Import the declared module. Import execution itself is an external trust boundary."""
    if dependency_lock is not None:
        _check_dependency_lock(manifest, dependency_lock)
    elif check_dependencies:
        for dependency in manifest.dependencies:
            if not dependency.applies_to_current_environment():
                continue
            try:
                installed = importlib.metadata.version(dependency.distribution)
            except importlib.metadata.PackageNotFoundError as exc:
                raise InteropError(f"dependency {dependency.distribution!r} is not installed") from exc
            if installed not in SpecifierSet(dependency.version):
                raise InteropError(
                    f"dependency {dependency.distribution} {installed} does not satisfy {dependency.version}"
                )
    try:
        module = importlib.import_module(manifest.module)
    except Exception as exc:  # noqa: BLE001 - imported code is an untrusted boundary
        raise InteropError(
            f"failed to import external module {manifest.module!r} "
            f"({type(exc).__name__})"
        ) from None
    return PythonModule(manifest, module)


def inspect_python_callable(value: object) -> dict[str, object]:
    """Return descriptive metadata only; introspection is not a verified contract."""
    if not callable(value):
        raise InteropError("value is not callable")
    try:
        signature = str(inspect.signature(value))
    except (TypeError, ValueError):
        signature = None
    return {"name": getattr(value, "__qualname__", type(value).__name__),
            "signature": signature, "verification_status": "UNVERIFIED"}


class PythonCallbackScope:
    """Lexical owner for callbacks retained by external Python code.

    Closing a scope invalidates callbacks in reverse registration order.
    This runtime guard complements, but does not replace, compiler lifetime
    analysis for Verity closures.
    """

    __slots__ = ("_callbacks", "_closed")

    def __init__(self) -> None:
        self._callbacks: list[PythonCallbackHandle] = []
        self._closed = False

    def own(self, callback: PythonCallbackHandle) -> PythonCallbackHandle:
        if self._closed:
            raise InteropError("callback scope is closed")
        if not isinstance(callback, PythonCallbackHandle):
            raise InteropError("callback scope can own only typed Python callbacks")
        if callback.closed:
            raise InteropError("cannot register a closed callback")
        if any(item is callback for item in self._callbacks):
            raise InteropError("callback is already registered in this scope")
        self._callbacks.append(callback)
        return callback

    def create(
        self, function: object, parameter_types: tuple[str, ...], return_type: str,
        *, trust: str = "trusted_interface",
    ) -> PythonCallbackHandle:
        return self.own(create_python_callback(
            function, parameter_types, return_type, trust=trust
        ))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        failure = False
        for callback in reversed(self._callbacks):
            try:
                callback.close()
            except Exception:  # noqa: BLE001 - attempt every invalidation
                failure = True
        self._callbacks.clear()
        if failure:
            raise InteropError("one or more callbacks could not be invalidated")

    def __enter__(self) -> Self:
        if self._closed:
            raise InteropError("callback scope is closed")
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()


class PythonTaskScope:
    """Structured owner for async tasks started across a Python FFI boundary.

    Tasks created in this scope are children of one asyncio.TaskGroup: leaving
    the scope waits for successful children, propagates failures, and cancels
    sibling tasks on failure or parent cancellation. This runtime primitive
    does not imply source-level Verity async/await or static task analysis.
    """

    __slots__ = ("_closed", "_entered", "_group", "_tasks")

    def __init__(self) -> None:
        from asyncio import TaskGroup

        self._group = TaskGroup()
        self._entered = False
        self._closed = False
        self._tasks: set[object] = set()

    async def __aenter__(self) -> Self:
        if self._entered or self._closed:
            raise InteropError("task scope cannot be entered more than once")
        await self._group.__aenter__()
        self._entered = True
        return self

    def create_task(self, coroutine: object, *, name: str | None = None):
        """Start one child coroutine; detached or post-scope tasks are rejected."""
        import inspect

        if not self._entered or self._closed:
            if inspect.iscoroutine(coroutine):
                coroutine.close()
            raise InteropError("task scope is not active")
        if not inspect.iscoroutine(coroutine):
            raise InteropError("task scope accepts coroutine objects only")
        task = self._group.create_task(coroutine, name=name)
        self._tasks.add(task)
        return task

    def cancel(self) -> None:
        """Request cancellation of every currently running child task."""
        if not self._entered or self._closed:
            raise InteropError("task scope is not active")
        for task in tuple(self._tasks):
            if not task.done():
                task.cancel()

    async def __aexit__(self, exc_type: object, exc: object, traceback: object) -> bool:
        if not self._entered or self._closed:
            raise InteropError("task scope is not active")
        self._closed = True
        try:
            return await self._group.__aexit__(exc_type, exc, traceback)
        finally:
            self._tasks.clear()
