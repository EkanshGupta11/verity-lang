"""Independent, fail-closed validation for a small generated-Python profile.

The validator does not trust the backend's manifest or source map. It parses
Python independently and compares supported IR functions with a separately
constructed Python AST. Unsupported IR remains UNKNOWN.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any

from verity.ir_v03_body import (
    IRV03Assert,
    IRV03Assign,
    IRV03Binary,
    IRV03Binding,
    IRV03BodyModule,
    IRV03Call,
    IRV03Compare,
    IRV03If,
    IRV03Literal,
    IRV03Return,
    IRV03Unary,
    IRV03Variable,
    IRV03While,
    validate_body_module,
)


@dataclass(frozen=True, slots=True)
class TranslationValidationResult:
    status: str
    checked_functions: tuple[str, ...] = ()
    unsupported: tuple[str, ...] = ()
    reason: str | None = None


class _UnsupportedTranslation(Exception):
    pass


def _function_name(name: str) -> str:
    import keyword
    import re

    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is None:
        raise _UnsupportedTranslation("non-identifier function names are not in this profile")
    if keyword.iskeyword(name) or name.startswith("_verity_"):
        raise _UnsupportedTranslation("mangled function names are not in this profile")
    return name


def _expression_source(
    expression: Any,
    names: dict[object, str],
    function_names: dict[object, str] | None = None,
) -> str:
    if isinstance(expression, IRV03Literal):
        if type(expression.value) not in {int, bool, str}:
            raise _UnsupportedTranslation("unsupported literal")
        return repr(expression.value)
    if isinstance(expression, IRV03Variable):
        try:
            return f"{names[expression.symbol_id]}.get()"
        except KeyError as exc:
            raise _UnsupportedTranslation("expression references an unbound symbol") from exc
    if isinstance(expression, IRV03Unary):
        if expression.operator not in {"not", "-", "+"}:
            raise _UnsupportedTranslation("unsupported unary operator")
        token = "not " if expression.operator == "not" else expression.operator
        return f"({token}{_expression_source(expression.operand, names, function_names)})"
    if isinstance(expression, IRV03Binary):
        if expression.operator not in {"+", "-", "*", "//", "%"}:
            raise _UnsupportedTranslation("unsupported binary operator")
        return (
            f"({_expression_source(expression.left, names, function_names)} {expression.operator} "
            f"{_expression_source(expression.right, names, function_names)})"
        )
    if isinstance(expression, IRV03Compare):
        if expression.operator not in {"==", "!=", "<", "<=", ">", ">="}:
            raise _UnsupportedTranslation("unsupported comparison operator")
        return (
            f"({_expression_source(expression.left, names, function_names)} {expression.operator} "
            f"{_expression_source(expression.right, names, function_names)})"
        )
    if isinstance(expression, IRV03Call):
        if expression.effects:
            raise _UnsupportedTranslation("effectful calls are outside this translation profile")
        target = (function_names or {}).get(expression.function_id)
        if target is None:
            raise _UnsupportedTranslation("call target is not an independently validated pure function")
        arguments = ", ".join(
            _expression_source(argument, names, function_names)
            for argument in expression.arguments
        )
        return f"{target}({arguments})"
    raise _UnsupportedTranslation(f"unsupported expression {type(expression).__name__}")


def _nested_statements(statements: tuple[Any, ...]):
    pending = list(reversed(statements))
    visited = 0
    while pending:
        statement = pending.pop()
        visited += 1
        if visited > 10_000:
            raise _UnsupportedTranslation("translation IR statement limit exceeded")
        yield statement
        if isinstance(statement, IRV03If):
            pending.extend(reversed(statement.else_body))
            pending.extend(reversed(statement.then_body))
        elif isinstance(statement, IRV03While):
            pending.extend(reversed(statement.body))


def _render_statements(
    statements: tuple[Any, ...],
    symbols: dict[object, str],
    *,
    indent: int = 1,
    ensures: tuple[Any, ...] = (),
    function_names: dict[object, str] | None = None,
) -> list[str]:
    if indent > 64:
        raise _UnsupportedTranslation("translation branch nesting limit exceeded")
    lines: list[str] = []
    prefix = "    " * indent
    for statement in statements:
        if isinstance(statement, IRV03Binding):
            lines.append(
                f"{prefix}{symbols[statement.symbol_id]} = "
                f"_VerityCell({_expression_source(statement.value, symbols, function_names)})"
            )
        elif isinstance(statement, IRV03Assign):
            try:
                target = symbols[statement.symbol_id]
            except KeyError as exc:
                raise _UnsupportedTranslation("assignment target is unbound") from exc
            lines.append(
                f"{prefix}{target}.set({_expression_source(statement.value, symbols, function_names)})"
            )
        elif isinstance(statement, IRV03Assert):
            lines.append(
                f"{prefix}if not ("
                + _expression_source(statement.condition, symbols, function_names)
                + "): raise AssertionError('Verity assertion failed')"
            )
        elif isinstance(statement, IRV03If):
            lines.append(
                f"{prefix}if "
                + _expression_source(statement.condition, symbols, function_names)
                + ":"
            )
            then_lines = _render_statements(
                statement.then_body, symbols, indent=indent + 1, ensures=ensures,
                function_names=function_names,
            )
            else_lines = _render_statements(
                statement.else_body, symbols, indent=indent + 1, ensures=ensures,
                function_names=function_names,
            )
            lines.extend(then_lines or [f"{prefix}    pass"])
            if else_lines:
                lines.append(f"{prefix}else:")
                lines.extend(else_lines)
        elif isinstance(statement, IRV03While):
            for invariant in statement.invariants:
                lines.append(
                    f"{prefix}if not ({_expression_source(invariant, symbols, function_names)}): "
                    "raise AssertionError('Verity loop invariant failed before loop')"
                )
            lines.append(
                f"{prefix}while {_expression_source(statement.condition, symbols, function_names)}:"
            )
            if not statement.body:
                lines.append(f"{prefix}    pass")
            else:
                for invariant in statement.invariants:
                    lines.append(
                        f"{prefix}    if not ({_expression_source(invariant, symbols, function_names)}): "
                        "raise AssertionError('Verity loop invariant failed at loop head')"
                    )
                lines.extend(
                    _render_statements(
                        statement.body, symbols, indent=indent + 1, ensures=ensures,
                        function_names=function_names,
                    )
                )
                for invariant in statement.invariants:
                    lines.append(
                        f"{prefix}    if not ({_expression_source(invariant, symbols, function_names)}): "
                        "raise AssertionError('Verity loop invariant failed after iteration')"
                    )
        elif isinstance(statement, IRV03Return):
            value = _expression_source(statement.value, symbols, function_names)
            if ensures:
                lines.append(f"{prefix}__verity_result = _VerityCell({value})")
                for clause in ensures:
                    lines.append(
                        f"{prefix}if not ({_expression_source(clause, symbols, function_names)}): "
                        "raise AssertionError('Verity postcondition failed')"
                    )
                lines.append(f"{prefix}return __verity_result.get()")
            else:
                lines.append(f"{prefix}return {value}")
        else:
            raise _UnsupportedTranslation(
                f"unsupported statement {type(statement).__name__}"
            )
    return lines


def _expected_function(
    module: IRV03BodyModule,
    body: Any,
    header: Any,
    function_names: dict[object, str],
) -> ast.FunctionDef:
    if header.effects:
        raise _UnsupportedTranslation("effectful functions are outside this translation profile")
    if not body.body or not isinstance(body.body[-1], IRV03Return):
        raise _UnsupportedTranslation("function must end with one return")
    supported = (IRV03Binding, IRV03Assign, IRV03Assert, IRV03If, IRV03While, IRV03Return)
    if any(not isinstance(item, supported) for item in _nested_statements(body.body)):
        raise _UnsupportedTranslation(
            "only bindings, assignments, assertions, inequality branches, and return are supported"
        )
    if sum(isinstance(item, IRV03Return) for item in _nested_statements(body.body)) != 1:
        raise _UnsupportedTranslation("exactly one terminal return is required")
    name = _function_name(header.name)
    symbols = {
        symbol: f"__verity_symbol_{symbol.value}"
        for symbol in body.parameter_symbols
    }
    for statement in _nested_statements(body.body):
        if isinstance(statement, IRV03Binding):
            symbols[statement.symbol_id] = f"__verity_symbol_{statement.symbol_id.value}"
    if body.ensures:
        if body.result_symbol is None:
            raise _UnsupportedTranslation("postconditions require a result symbol")
        symbols[body.result_symbol] = "__verity_result"
    args = [f"__verity_arg_{index}" for index, _ in enumerate(body.parameter_symbols)]
    lines = [
        f"    {symbols[symbol]} = _VerityCell({argument})"
        for symbol, argument in zip(body.parameter_symbols, args)
    ]
    for clause in body.requires:
        lines.append(
            "    if not ("
            + _expression_source(clause, symbols, function_names)
            + "): raise AssertionError('Verity precondition failed')"
        )
    lines.extend(_render_statements(
        body.body, symbols, ensures=body.ensures, function_names=function_names
    ))
    source = (
        f"def {name}({', '.join(args)}):\n"
        + "".join(f"{line}\n" for line in lines)
    )
    return ast.parse(source).body[0]


def _validate_cell_get(module: ast.Module) -> bool:
    cell = next(
        (item for item in module.body if isinstance(item, ast.ClassDef) and item.name == "_VerityCell"),
        None,
    )
    if cell is None or any(not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) for item in cell.body):
        return False
    expected_get = ast.parse(
        "def get(self):\n"
        "    if not self.live:\n"
        "        raise RuntimeError('use after move')\n"
        "    if self.mutable:\n"
        "        raise RuntimeError('owner accessed while mutably borrowed')\n"
        "    return self.value\n"
    ).body[0]
    expected_init = ast.parse(
        "def __init__(self, value):\n"
        "    self.value = value\n"
        "    self.live = True\n"
        "    self.shared = 0\n"
        "    self.mutable = False\n"
    ).body[0]
    expected_set = ast.parse(
        "def set(self, value):\n"
        "    if self.shared or self.mutable:\n"
        "        raise RuntimeError('assignment while borrowed')\n"
        "    self.value = value\n"
        "    self.live = True\n"
    ).body[0]
    expected_take = ast.parse(
        "def take(self):\n"
        "    if not self.live:\n"
        "        raise RuntimeError('use after move')\n"
        "    if self.shared or self.mutable:\n"
        "        raise RuntimeError('move while borrowed')\n"
        "    self.live = False\n"
        "    return self.value\n"
    ).body[0]
    expected_borrow = ast.parse(
        "def borrow(self, mutable):\n"
        "    if not self.live:\n"
        "        raise RuntimeError('borrow after move')\n"
        "    if mutable and (self.shared or self.mutable):\n"
        "        raise RuntimeError('conflicting mutable borrow')\n"
        "    if not mutable and self.mutable:\n"
        "        raise RuntimeError('shared borrow conflicts with mutable borrow')\n"
        "    if mutable:\n"
        "        self.mutable = True\n"
        "    else:\n"
        "        self.shared += 1\n"
        "    return _VerityBorrowHandle(self, mutable)\n"
    ).body[0]
    expected_release = ast.parse(
        "def _release(self, mutable):\n"
        "    if mutable:\n"
        "        if not self.mutable:\n"
        "            raise RuntimeError('invalid mutable borrow release')\n"
        "        self.mutable = False\n"
        "    else:\n"
        "        if self.shared <= 0:\n"
        "            raise RuntimeError('invalid shared borrow release')\n"
        "        self.shared -= 1\n"
    ).body[0]
    methods = {
        item.name: item for item in cell.body
        if isinstance(item, ast.FunctionDef)
    }
    expected_methods = {
        "__init__": expected_init,
        "get": expected_get,
        "take": expected_take,
        "set": expected_set,
        "borrow": expected_borrow,
        "_release": expected_release,
    }
    return (
        set(methods) == set(expected_methods)
        and all(
            ast.dump(methods[name], include_attributes=False)
            == ast.dump(expected, include_attributes=False)
            for name, expected in expected_methods.items()
        )
    )


def _validate_borrow_handle(module: ast.Module) -> bool:
    handle = next(
        (
            item for item in module.body
            if isinstance(item, ast.ClassDef)
            and item.name == "_VerityBorrowHandle"
        ),
        None,
    )
    if handle is None:
        return False
    expected = ast.parse(
        "class _VerityBorrowHandle:\n"
        "    def __init__(self, owner, mutable):\n"
        "        self.owner = owner\n"
        "        self.mutable = mutable\n"
        "        self.live = True\n"
        "    def release(self):\n"
        "        if not self.live:\n"
        "            raise RuntimeError('borrow already released')\n"
        "        self.owner._release(self.mutable)\n"
        "        self.live = False\n"
    ).body[0]
    return ast.dump(handle, include_attributes=False) == ast.dump(
        expected, include_attributes=False
    )


def _validate_module_shell(module: ast.Module, expected_functions: set[str]) -> bool:
    names: list[str] = []
    for item in module.body:
        if isinstance(item, ast.ImportFrom):
            if (
                item.module != "dataclasses"
                or item.level != 0
                or [(alias.name, alias.asname) for alias in item.names]
                != [("dataclass", "__verity_dataclass")]
            ):
                return False
            names.append("__dataclasses_import__")
        elif isinstance(item, ast.ClassDef):
            names.append(item.name)
            if item.name in {"_VerityBorrowHandle", "_VerityCell"}:
                if (
                    item.bases
                    or item.keywords
                    or item.decorator_list
                    or any(
                        not isinstance(child, ast.FunctionDef) or child.decorator_list
                        for child in item.body
                    )
                ):
                    return False
            elif item.name == "_VerityADT":
                expected_adt = ast.parse(
                    "@__verity_dataclass(frozen=True, slots=True)\n"
                    "class _VerityADT:\n"
                    "    constructor_id: int\n"
                    "    fields: tuple\n"
                ).body[0]
                if ast.dump(item, include_attributes=False) != ast.dump(
                    expected_adt, include_attributes=False
                ):
                    return False
            else:
                return False
        elif isinstance(item, ast.FunctionDef):
            names.append(item.name)
            if item.name == "_verity_refine":
                expected_refine = ast.parse(
                    "def _verity_refine(value, predicate):\n"
                    "    cell = _VerityCell(value)\n"
                    "    if not predicate(cell):\n"
                    "        raise AssertionError('Verity refinement obligation failed')\n"
                    "    return cell.get()\n"
                ).body[0]
                if ast.dump(item, include_attributes=False) != ast.dump(
                    expected_refine, include_attributes=False
                ):
                    return False
            elif item.name not in expected_functions:
                return False
            if item.decorator_list:
                return False
        else:
            # No module-level assignments, expressions, control flow, or calls.
            return False
    required = {
        "__dataclasses_import__",
        "_VerityBorrowHandle",
        "_VerityCell",
        "_verity_refine",
        "_VerityADT",
        *expected_functions,
    }
    return len(names) == len(required) and set(names) == required


def validate_generated_python_v03(
    module: IRV03BodyModule,
    generated_python: str,
    *,
    max_bytes: int = 2_000_000,
) -> TranslationValidationResult:
    """Validate a bounded generated-Python subset against independently built AST."""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    if not isinstance(generated_python, str):
        return TranslationValidationResult("REJECTED", reason="generated Python must be text")
    if len(generated_python.encode("utf-8", errors="replace")) > max_bytes:
        return TranslationValidationResult("UNKNOWN", reason="generated Python exceeds byte limit")
    diagnostics = validate_body_module(module)
    if diagnostics:
        return TranslationValidationResult("REJECTED", reason=diagnostics[0].message)
    try:
        parsed = ast.parse(generated_python, mode="exec")
    except (SyntaxError, ValueError, TypeError) as exc:
        return TranslationValidationResult("REJECTED", reason=f"generated Python does not parse: {exc}")

    expected: dict[str, ast.FunctionDef] = {}
    unsupported: list[str] = []
    bodies = {item.function_id: item for item in module.bodies}
    function_names: dict[object, str] = {}
    for declaration in module.declarations.functions:
        if declaration.effects:
            continue
        try:
            function_names[declaration.function_id] = _function_name(declaration.name)
        except _UnsupportedTranslation:
            continue
    for header in module.declarations.functions:
        body = bodies[header.function_id]
        try:
            expected[header.name] = _expected_function(
                module, body, header, function_names
            )
        except _UnsupportedTranslation as exc:
            unsupported.append(f"{header.name}: {exc}")
    if unsupported:
        return TranslationValidationResult(
            "UNKNOWN", unsupported=tuple(unsupported),
            reason="one or more functions are outside the independently validated translation profile",
        )

    if not _validate_module_shell(parsed, set(expected)):
        return TranslationValidationResult(
            "REJECTED", reason="generated module contains unexpected or modified runtime structure"
        )
    actual_functions = {
        item.name: item for item in parsed.body if isinstance(item, ast.FunctionDef)
        and item.name in expected
    }
    if set(actual_functions) != set(expected):
        return TranslationValidationResult("REJECTED", reason="generated function set differs from typed IR")
    for name, expected_node in expected.items():
        if ast.dump(actual_functions[name], include_attributes=False) != ast.dump(
            expected_node, include_attributes=False
        ):
            return TranslationValidationResult(
                "REJECTED", reason=f"generated function {name!r} does not match its typed IR translation"
            )
    if not _validate_cell_get(parsed):
        return TranslationValidationResult(
            "REJECTED", reason="generated ownership cell read helper and move/borrow/release/assignment helpers do not preserve checked semantics"
        )
    if not _validate_borrow_handle(parsed):
        return TranslationValidationResult(
            "REJECTED", reason="generated ownership borrow-handle helper does not preserve checked release semantics"
        )
    return TranslationValidationResult(
        "CHECKED", checked_functions=tuple(sorted(expected)),
        reason="all functions match the independently validated Python translation profile",
    )
