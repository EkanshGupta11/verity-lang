"""Python code generator for validated typed IR v0.3 bodies.

Generated programs preserve function calls, ADT values, pattern matching,
contracts, assertions, and loop invariants. Generated Python is executable
but remains UNVERIFIED: code generation is not a formal proof.
"""
from __future__ import annotations

import keyword
import re
from collections.abc import Mapping
from dataclasses import dataclass

from verity import __version__
from verity.backend import GeneratedPython, SourceMapEntry
from verity.frontend.ast import SourceSpan
from verity.ir import SymbolId
from verity.ir_v03 import FunctionId
from verity.ir_v03_body import (
    IRV03Assert,
    IRV03Assign,
    IRV03Binary,
    IRV03Binding,
    IRV03BodyModule,
    IRV03Borrow,
    IRV03Call,
    IRV03Compare,
    IRV03Constructor,
    IRV03ObjectMethodCall,
    IRV03ConstructorPattern,
    IRV03FunctionBody,
    IRV03If,
    IRV03Literal,
    IRV03Match,
    IRV03Move,
    IRV03OwnershipPhi,
    IRV03RefinementCheck,
    IRV03Release,
    IRV03Return,
    IRV03Statement,
    IRV03Unary,
    IRV03Variable,
    IRV03While,
    IRV03WildcardPattern,
    body_module_v03_to_data,
    validate_body_module,
)


class CodegenV03Error(ValueError):
    """Raised when validated typed IR v0.3 cannot be represented faithfully."""


@dataclass(frozen=True, slots=True)
class _FunctionSymbols:
    names: Mapping[SymbolId, str]


def _function_names(module: IRV03BodyModule) -> dict[FunctionId, str]:
    declarations = module.declarations.functions
    source_names = [item.name for item in declarations]
    if len(source_names) != len(set(source_names)):
        raise CodegenV03Error("duplicate function names reached code generation")
    result = {}
    reserved = set(source_names)
    allocated = set()
    for item in declarations:
        name = item.name
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is None:
            raise CodegenV03Error(f"invalid function identifier {name!r}")
        if name.isidentifier() and not keyword.iskeyword(name) and not name.startswith("__verity_"):
            candidate = name
        else:
            candidate = f"__verity_fn_{name.encode('utf-8').hex()}"
        while candidate in allocated or (candidate in reserved and candidate != name):
            candidate += "_"
        allocated.add(candidate)
        result[item.function_id] = candidate
    return result


def _symbols(body: IRV03FunctionBody) -> _FunctionSymbols:
    found = set(body.parameter_symbols)
    if body.result_symbol is not None:
        found.add(body.result_symbol)

    def expression_symbols(expression) -> None:
        if isinstance(expression, IRV03RefinementCheck):
            found.add(expression.value_symbol)
            expression_symbols(expression.value)
            expression_symbols(expression.predicate)
        elif isinstance(expression, (IRV03Call, IRV03Constructor)):
            for argument in expression.arguments:
                expression_symbols(argument)
        elif isinstance(expression, IRV03Unary):
            expression_symbols(expression.operand)
        elif isinstance(expression, (IRV03Binary, IRV03Compare)):
            expression_symbols(expression.left)
            expression_symbols(expression.right)

    def visit(nodes: tuple[IRV03Statement, ...]) -> None:
        for node in nodes:
            if isinstance(node, IRV03Binding):
                found.add(node.symbol_id)
                expression_symbols(node.value)
            elif isinstance(node, IRV03Assign):
                expression_symbols(node.value)
            elif isinstance(node, IRV03Assert):
                expression_symbols(node.condition)
            elif isinstance(node, IRV03Return):
                expression_symbols(node.value)
            elif isinstance(node, IRV03If):
                expression_symbols(node.condition)
                visit(node.then_body)
                visit(node.else_body)
            elif isinstance(node, IRV03While):
                expression_symbols(node.condition)
                for invariant in node.invariants:
                    expression_symbols(invariant)
                visit(node.body)
            elif isinstance(node, IRV03Match):
                expression_symbols(node.subject)
                for case in node.cases:
                    if isinstance(case.pattern, IRV03ConstructorPattern):
                        found.update(symbol for symbol, _ in case.pattern.binders)
                    visit(case.body)

    for clause in (*body.requires, *body.ensures):
        expression_symbols(clause)
    visit(body.body)
    return _FunctionSymbols({symbol: f"__verity_symbol_{symbol.value}" for symbol in found})


def _proof_metadata(module: IRV03BodyModule) -> list[dict[str, object]]:
    """Preserve refinement obligations in generated, explicitly unverified artifacts."""
    data = body_module_v03_to_data(module)
    obligations: list[dict[str, object]] = []

    def visit(value: object, function_id: int) -> None:
        if isinstance(value, dict):
            if value.get("kind") == "refinement_check":
                result_type = value.get("result_type")
                predicate = result_type.get("predicate") if isinstance(result_type, dict) else None
                obligations.append({
                    "function_id": function_id,
                    "kind": "refinement",
                    "predicate": predicate,
                    "value": value.get("value"),
                    "status": "UNVERIFIED",
                    "span": value.get("span"),
                })
            for child in value.values():
                visit(child, function_id)
        elif isinstance(value, list):
            for child in value:
                visit(child, function_id)

    for body in data["bodies"]:
        visit(body, body["function_id"])
    return obligations


class _Emitter:
    def __init__(self, module: IRV03BodyModule) -> None:
        self.module = module
        self.lines: list[str] = []
        self.source_map: list[SourceMapEntry] = []
        self.function_names = _function_names(module)
        self.function_headers = {
            item.function_id: item for item in module.declarations.functions
        }
        self.constructor_names = {
            item.constructor_id: item.name
            for item in module.declarations.data_constructors
        }
        self._temporary = 0

    def emit(self, text: str, depth: int = 0, span: SourceSpan | None = None) -> None:
        self.lines.append(f"{'    ' * depth}{text}")
        if span is not None:
            self.source_map.append(SourceMapEntry(len(self.lines), span))

    def symbol(self, symbols: _FunctionSymbols, symbol_id: SymbolId) -> str:
        try:
            return symbols.names[symbol_id]
        except KeyError as exc:
            raise CodegenV03Error(
                f"missing generated name for symbol identity {symbol_id.value}"
            ) from exc

    def expression(self, node, symbols: _FunctionSymbols) -> str:
        if isinstance(node, IRV03Literal):
            if isinstance(node.value, bool):
                return "True" if node.value else "False"
            return repr(node.value)
        if isinstance(node, IRV03Variable):
            return f"{self.symbol(symbols, node.symbol_id)}.get()"
        if isinstance(node, IRV03Unary):
            operator = "not " if node.operator == "not" else node.operator
            return f"({operator}{self.expression(node.operand, symbols)})"
        if isinstance(node, IRV03Binary):
            left = self.expression(node.left, symbols)
            right = self.expression(node.right, symbols)
            return f"({left} {node.operator} {right})"
        if isinstance(node, IRV03Compare):
            left = self.expression(node.left, symbols)
            right = self.expression(node.right, symbols)
            return f"({left} {node.operator} {right})"
        if isinstance(node, IRV03Call):
            header = self.function_headers.get(node.function_id)
            if header is None:
                raise CodegenV03Error("call references an unknown function identity")
            arguments = ", ".join(self.expression(item, symbols) for item in node.arguments)
            if header.external_alias is not None:
                return (
                    f"__verity_external_bindings[{header.external_alias!r}].call("
                    f"{header.external_name!r}{', ' if arguments else ''}{arguments})"
                )
            target = self.function_names.get(node.function_id)
            if target is None:
                raise CodegenV03Error("call references an unknown function identity")
            return f"{target}({arguments})"
        if isinstance(node, IRV03ObjectMethodCall):
            receiver = self.expression(node.receiver, symbols)
            arguments = ", ".join(self.expression(item, symbols) for item in node.arguments)
            if arguments:
                return f"{receiver}.call_method({node.method_name!r}, {arguments})"
            return f"{receiver}.call_method({node.method_name!r})"
        if isinstance(node, IRV03Constructor):
            arguments = ", ".join(self.expression(item, symbols) for item in node.arguments)
            if len(node.arguments) == 1:
                arguments += ","
            return f"_VerityADT({node.constructor_id.value}, ({arguments}))"
        if isinstance(node, IRV03Move):
            return f"{self.symbol(symbols, node.source_symbol)}.take()"
        if isinstance(node, IRV03Borrow):
            return f"{self.symbol(symbols, node.owner_symbol)}.borrow({node.mutable!r})"
        if isinstance(node, IRV03RefinementCheck):
            value = self.expression(node.value, symbols)
            original = symbols.names.get(node.value_symbol)
            symbols.names[node.value_symbol] = "_verity_refinement_value"
            predicate = self.expression(node.predicate, symbols)
            if original is None:
                symbols.names.pop(node.value_symbol, None)
            else:
                symbols.names[node.value_symbol] = original
            return (
                f"_verity_refine({value}, "
                f"lambda _verity_refinement_value: {predicate})"
            )
        raise CodegenV03Error(f"unsupported typed IR expression {type(node).__name__}")

    def check(self, expression, symbols: _FunctionSymbols, depth: int, message: str, span: SourceSpan) -> None:
        rendered = self.expression(expression, symbols)
        self.emit(
            f"if not ({rendered}): raise AssertionError({message!r})",
            depth,
            span,
        )

    def statements(
        self,
        nodes: tuple[IRV03Statement, ...],
        symbols: _FunctionSymbols,
        depth: int,
        ensures=(),
    ) -> None:
        for node in nodes:
            if isinstance(node, IRV03Binding):
                self.emit(
                    f"{self.symbol(symbols, node.symbol_id)} = _VerityCell({self.expression(node.value, symbols)})",
                    depth,
                    node.span,
                )
            elif isinstance(node, IRV03Assign):
                self.emit(
                    f"{self.symbol(symbols, node.symbol_id)}.set({self.expression(node.value, symbols)})",
                    depth,
                    node.span,
                )
            elif isinstance(node, IRV03Assert):
                self.check(node.condition, symbols, depth, "Verity assertion failed", node.span)
            elif isinstance(node, IRV03Release):
                self.emit(
                    f"{self.symbol(symbols, node.borrow_symbol)}.get().release()",
                    depth,
                    node.span,
                )
            elif isinstance(node, IRV03OwnershipPhi):
                self.emit("pass", depth, node.span)
            elif isinstance(node, IRV03Return):
                if ensures:
                    self.emit(
                        f"__verity_result = _VerityCell({self.expression(node.value, symbols)})",
                        depth,
                        node.span,
                    )
                    for clause in ensures:
                        self.check(
                            clause, symbols, depth,
                            "Verity postcondition failed", clause.span,
                        )
                    self.emit("return __verity_result.get()", depth, node.span)
                else:
                    self.emit(
                        f"return {self.expression(node.value, symbols)}",
                        depth,
                        node.span,
                    )
            elif isinstance(node, IRV03If):
                self.emit(
                    f"if {self.expression(node.condition, symbols)}:",
                    depth,
                    node.span,
                )
                if node.then_body:
                    self.statements(node.then_body, symbols, depth + 1, ensures)
                else:
                    self.emit("pass", depth + 1, node.span)
                if node.else_body:
                    self.emit("else:", depth, node.span)
                    self.statements(node.else_body, symbols, depth + 1, ensures)
            elif isinstance(node, IRV03While):
                for invariant in node.invariants:
                    self.check(
                        invariant, symbols, depth,
                        "Verity loop invariant failed before loop", invariant.span,
                    )
                self.emit(
                    f"while {self.expression(node.condition, symbols)}:",
                    depth,
                    node.span,
                )
                if not node.body:
                    self.emit("pass", depth + 1, node.span)
                else:
                    for invariant in node.invariants:
                        self.check(
                            invariant, symbols, depth + 1,
                            "Verity loop invariant failed at loop head", invariant.span,
                        )
                    self.statements(node.body, symbols, depth + 1, ensures)
                    for invariant in node.invariants:
                        self.check(
                            invariant, symbols, depth + 1,
                            "Verity loop invariant failed after iteration", invariant.span,
                        )
            elif isinstance(node, IRV03Match):
                temporary = f"__verity_match_{self._temporary}"
                self._temporary += 1
                self.emit(
                    f"{temporary} = {self.expression(node.subject, symbols)}",
                    depth,
                    node.span,
                )
                has_wildcard = any(
                    isinstance(case.pattern, IRV03WildcardPattern)
                    for case in node.cases
                )
                for index, case in enumerate(node.cases):
                    if isinstance(case.pattern, IRV03WildcardPattern):
                        keyword_text = "if True:" if index == 0 else "else:"
                    else:
                        pattern = case.pattern
                        keyword_text = (
                            f"{'if' if index == 0 else 'elif'} "
                            f"{temporary}.constructor_id == {pattern.constructor_id.value}:"
                        )
                    self.emit(keyword_text, depth, case.span)
                    if isinstance(case.pattern, IRV03ConstructorPattern):
                        for field_index, (symbol_id, _field_type) in enumerate(case.pattern.binders):
                            self.emit(
                                f"{self.symbol(symbols, symbol_id)} = _VerityCell({temporary}.fields[{field_index}])",
                                depth + 1,
                                case.pattern.span,
                            )
                    if case.body:
                        self.statements(case.body, symbols, depth + 1, ensures)
                    else:
                        self.emit("pass", depth + 1, case.span)
                if not has_wildcard:
                    self.emit("else:", depth, node.span)
                    self.emit(
                        "raise AssertionError('invalid closed-ADT constructor tag')",
                        depth + 1,
                        node.span,
                    )
            else:
                raise CodegenV03Error(f"unsupported typed IR statement {type(node).__name__}")

    def function(self, body: IRV03FunctionBody) -> None:
        header = next(
            item for item in self.module.declarations.functions
            if item.function_id == body.function_id
        )
        symbols = _symbols(body)
        name = self.function_names[body.function_id]
        argument_names = [
            f"__verity_arg_{index}" for index, _ in enumerate(body.parameter_symbols)
        ]
        parameters = ", ".join(argument_names)
        self.emit(f"def {name}({parameters}):", span=header.span)
        for symbol_id, argument_name in zip(body.parameter_symbols, argument_names):
            self.emit(
                f"{self.symbol(symbols, symbol_id)} = _VerityCell({argument_name})",
                1,
                header.span,
            )
        if body.requires:
            for clause in body.requires:
                self.check(
                    clause, symbols, 1,
                    "Verity precondition failed", clause.span,
                )
        if body.ensures and body.result_symbol is not None:
            symbols.names[body.result_symbol] = "__verity_result"
        if body.body:
            self.statements(body.body, symbols, 1, body.ensures)
        else:
            self.emit("raise AssertionError('empty function body')", 1, header.span)

    def generate(self) -> GeneratedPython:
        diagnostics = validate_body_module(self.module)
        if diagnostics:
            raise CodegenV03Error(
                f"cannot generate Python from invalid typed IR v0.3: {diagnostics[0].code}: {diagnostics[0].message}"
            )
        external_headers = [
            item for item in self.module.declarations.functions
            if item.external_alias is not None
        ]
        if external_headers:
            self.emit("from types import MappingProxyType as __verity_mapping_proxy")
            self.emit(
                "from verity.interop import PythonModule as __VerityPythonModule"
            )
            self.emit(
                "if not isinstance(globals().get('__verity_externals'), dict):"
            )
            self.emit(
                "    raise RuntimeError('generated module requires __verity_externals dict')"
            )
            self.emit(
                "__verity_external_bindings = "
                "__verity_mapping_proxy(dict(__verity_externals))"
            )
            for header in external_headers:
                effect_names = {
                    frozenset(): "pure",
                    frozenset({"IO"}): "io",
                    frozenset({"State"}): "state",
                    frozenset({"IO", "State", "Unsafe"}): "unknown",
                }
                effect_name = effect_names.get(header.effects)
                if effect_name is None:
                    raise CodegenV03Error(
                        "external function has an unsupported effect mapping"
                    )
                expected_parameters = tuple(
                    (getattr(item, "name", ""), 0)
                    for item in header.parameter_types
                )
                expected_result = (getattr(header.result_type, "name", ""), 0)
                self.emit(
                    f"__verity_binding = "
                    f"__verity_external_bindings.get({header.external_alias!r})"
                )
                self.emit(
                    "if not isinstance(__verity_binding, __VerityPythonModule):"
                )
                self.emit(
                    "    raise TypeError('external binding must be a Verity PythonModule')"
                )
                self.emit(
                    f"if (__verity_binding.manifest.module != {header.external_module!r} "
                    f"or __verity_binding.manifest.trust != {header.external_trust!r}):"
                )
                self.emit(
                    "    raise RuntimeError('external module identity/trust mismatch')"
                )
                self.emit(
                    f"__verity_callable = "
                    f"__verity_binding.functions.get({header.external_name!r})"
                )
                self.emit("if __verity_callable is None:")
                self.emit(
                    "    raise RuntimeError("
                    "'external function is not declared by runtime manifest')"
                )
                self.emit(
                    "if tuple((item.type.name, len(item.type.arguments)) "
                    "for item in __verity_callable.contract.parameters) "
                    f"!= {expected_parameters!r}:"
                )
                self.emit(
                    "    raise RuntimeError('external parameter contract mismatch')"
                )
                self.emit(
                    "if (__verity_callable.contract.returns.name, "
                    "len(__verity_callable.contract.returns.arguments)) "
                    f"!= {expected_result!r}:"
                )
                self.emit(
                    "    raise RuntimeError('external return contract mismatch')"
                )
                self.emit(
                    f"if __verity_callable.contract.effect != {effect_name!r}:"
                )
                self.emit(
                    "    raise RuntimeError('external effect contract mismatch')"
                )
                self.emit(
                    f"if __verity_callable.trust != {header.external_trust!r}:"
                )
                self.emit(
                    "    raise RuntimeError('external function trust mismatch')"
                )
                self.emit(
                    f"if __verity_callable.contract.requires != {header.external_requires!r}:"
                )
                self.emit(
                    "    raise RuntimeError('external precondition contract mismatch')"
                )
                self.emit(
                    f"if __verity_callable.contract.ensures != {header.external_ensures!r}:"
                )
                self.emit(
                    "    raise RuntimeError('external postcondition contract mismatch')"
                )
                if header.external_exceptions is not None:
                    self.emit(
                        f"if __verity_callable.contract.exceptions != {header.external_exceptions!r}:"
                    )
                    self.emit(
                        "    raise RuntimeError('external exception contract mismatch')"
                    )
        self.emit("from dataclasses import dataclass as __verity_dataclass")
        self.emit("")
        self.emit("class _VerityBorrowHandle:")
        self.emit("    def __init__(self, owner, mutable):")
        self.emit("        self.owner = owner")
        self.emit("        self.mutable = mutable")
        self.emit("        self.live = True")
        self.emit("    def release(self):")
        self.emit("        if not self.live:")
        self.emit("            raise RuntimeError('borrow already released')")
        self.emit("        self.owner._release(self.mutable)")
        self.emit("        self.live = False")
        self.emit("")
        self.emit("class _VerityCell:")
        self.emit("    def __init__(self, value):")
        self.emit("        self.value = value")
        self.emit("        self.live = True")
        self.emit("        self.shared = 0")
        self.emit("        self.mutable = False")
        self.emit("    def get(self):")
        self.emit("        if not self.live:")
        self.emit("            raise RuntimeError('use after move')")
        self.emit("        if self.mutable:")
        self.emit("            raise RuntimeError('owner accessed while mutably borrowed')")
        self.emit("        return self.value")
        self.emit("    def take(self):")
        self.emit("        if not self.live:")
        self.emit("            raise RuntimeError('use after move')")
        self.emit("        if self.shared or self.mutable:")
        self.emit("            raise RuntimeError('move while borrowed')")
        self.emit("        self.live = False")
        self.emit("        return self.value")
        self.emit("    def set(self, value):")
        self.emit("        if self.shared or self.mutable:")
        self.emit("            raise RuntimeError('assignment while borrowed')")
        self.emit("        self.value = value")
        self.emit("        self.live = True")
        self.emit("    def borrow(self, mutable):")
        self.emit("        if not self.live:")
        self.emit("            raise RuntimeError('borrow after move')")
        self.emit("        if mutable and (self.shared or self.mutable):")
        self.emit("            raise RuntimeError('conflicting mutable borrow')")
        self.emit("        if not mutable and self.mutable:")
        self.emit("            raise RuntimeError('shared borrow conflicts with mutable borrow')")
        self.emit("        if mutable:")
        self.emit("            self.mutable = True")
        self.emit("        else:")
        self.emit("            self.shared += 1")
        self.emit("        return _VerityBorrowHandle(self, mutable)")
        self.emit("    def _release(self, mutable):")
        self.emit("        if mutable:")
        self.emit("            if not self.mutable:")
        self.emit("                raise RuntimeError('invalid mutable borrow release')")
        self.emit("            self.mutable = False")
        self.emit("        else:")
        self.emit("            if self.shared <= 0:")
        self.emit("                raise RuntimeError('invalid shared borrow release')")
        self.emit("            self.shared -= 1")
        self.emit("")
        self.emit("def _verity_refine(value, predicate):")
        self.emit("    cell = _VerityCell(value)")
        self.emit("    if not predicate(cell):")
        self.emit("        raise AssertionError('Verity refinement obligation failed')")
        self.emit("    return cell.get()")
        self.emit("")
        self.emit("@__verity_dataclass(frozen=True, slots=True)")
        self.emit("class _VerityADT:")
        self.emit("    constructor_id: int")
        self.emit("    fields: tuple")
        self.emit("")
        for index, body in enumerate(self.module.bodies):
            if index:
                self.emit("")
            self.function(body)
        code = "\n".join(self.lines) + "\n"
        manifest = {
            "compiler": f"verity {__version__}",
            "ir_schema": self.module.declarations.schema_version,
            "module": self.module.declarations.name,
            "target": "python",
            "verification_status": "UNVERIFIED",
            "backend": "typed-ir-v0.3",
            "function_effects": [
                {
                    "function_id": item.function_id.value,
                    "name": item.name,
                    "effects": sorted(item.effects),
                }
                for item in self.module.declarations.functions
                if item.external_alias is None
            ],
            "external_contracts": [
                {
                    "function_id": item.function_id.value,
                    "contract_id": item.external_contract_id,
                    "alias": item.external_alias,
                    "module": item.external_module,
                    "function": item.external_name,
                    "trust": item.external_trust,
                    "parameter_types": [
                        getattr(value, "name", str(value))
                        for value in item.parameter_types
                    ],
                    "result_type": getattr(
                        item.result_type, "name", str(item.result_type)
                    ),
                    "effects": sorted(item.effects),
                    "requires": list(item.external_requires or ()),
                    "ensures": list(item.external_ensures or ()),
                    "assumption_provenance": "external_interface_assumption_not_proof",
                    "verification_status": "UNVERIFIED",
                }
                for item in self.module.declarations.functions
                if item.external_alias is not None
            ],
            "proof_obligations": _proof_metadata(self.module),
        }
        return GeneratedPython(code, tuple(self.source_map), manifest)


def generate_python_v03(module: IRV03BodyModule) -> GeneratedPython:
    """Validate and generate Python from typed executable IR v0.3."""
    return _Emitter(module).generate()
