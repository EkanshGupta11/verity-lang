# Source-level Python interoperability v0.2

**Status:** source import resolution, typed foreign-call analysis, executable-IR
lowering, Python code generation, and explicit runtime binding are implemented
for the scalar `Int`, `Bool`, and `String` boundary profile (2026-12-22).

## Source syntax

A Verity module imports Python modules using the ordinary module import form:

```verity
module application
import math as m

fn greatest_common_divisor(left: Int, right: Int) -> Int:
    return m.gcd(left, right)
```

A dotted call target is represented as a qualified call expression. The
frontend does not infer a Python signature from runtime introspection. Every
callable must appear in the explicit JSON manifest for that imported module.

## Manifest binding

The CLI binds an import alias to a manifest file:

```sh
verity analyze src/application.vpy \
  --interop-manifest m=interop/math.verity.json

verity ir src/application.vpy \
  --interop-manifest m=interop/math.verity.json

verity compile src/application.vpy -o build/application.py \
  --interop-manifest m=interop/math.verity.json
```

The alias on the command line must exactly match the source import alias (or
the final module component when no alias is declared). The manifest's module
name must exactly match the imported dotted module path. Missing, extra,
duplicate, malformed, and mismatched bindings fail closed.

The manifest retains the v1 schema documented in
`python-interop-v0.1.md`. Example:

```json
{
  "schema": "verity-python-interop",
  "schema_version": "1.0",
  "module": "math",
  "trust": "trusted_interface",
  "dependencies": [],
  "functions": [
    {
      "name": "gcd",
      "parameters": [
        {"name": "left", "type": "Int"},
        {"name": "right", "type": "Int"}
      ],
      "returns": "Int",
      "effect": "pure"
    }
  ]
}
```

## Typed foreign calls

The source AST preserves the full dotted target (for example, `m.gcd`).
When a manifest environment is supplied, semantic analysis checks:

- the source import alias resolves to a manifest for the same Python module;
- the requested function is explicitly declared;
- positional argument count matches the declared parameter list;
- each argument's Verity type matches the declared boundary type (for source
  calls, the boundary type must also be expressible in the current Verity type
  system);
- declared external effects are propagated conservatively; and
- calls with non-pure or unknown effects are rejected in pure contexts.

Unknown effects are conservatively treated as `IO`, `State`, and `Unsafe`.
An external `pure` declaration is a trusted interface assumption, not a
machine-checked fact about the Python implementation.

The current source-level type system supports `Int`, `Bool`, and `String`
as scalar FFI types. The runtime boundary additionally supports `Float`,
`Bytes`, collections, `Optional`, and opaque `Object` handles, but those
additional types are not all yet expressible in Verity source signatures.

The Python API `PythonImportEnvironment.resolve(...)` resolves the manifests
and loads their modules. Its `analyze(root)` method performs typed analysis;
`lower(root)` creates executable typed IR v0.3; `generate(root)` emits Python;
and `execute(root)` runs it with the resolved runtime bindings. The direct
`call("alias.function", ...)` API remains available as well.

## Typed IR and code generation

Each referenced manifest function becomes an external function header in
typed IR v0.3 with a deterministic module-local `FunctionId`, alias, Python
module and symbol, signature, effect set, and trust label. A normal identity-
based `IRV03Call` targets that header. The header is serialized with the IR;
the external implementation is never represented as a Verity function body.

The Python backend requires the caller to inject a
`__verity_externals` dictionary of `PythonModule` objects. At module
initialization it checks module identity, trust label, function name,
parameter/return types, and effect metadata against the IR contract, then
copies the mapping into an immutable proxy. Calls go through
`__verity_external_bindings[alias].call(function, ...)`. It does not emit
unrestricted Python imports or resolve arbitrary attributes. The generated
artifact manifest lists every referenced external contract and explicitly
marks it `UNVERIFIED`. The compile artifact is not a self-contained
dependency installer or sandbox.

The current typed-IR FFI slice supports scalar `Int`, `Bool`, and `String`
contracts. Other runtime boundary types (including `Float`, collections,
`Optional`, and opaque `Object`) require additional typed-IR and ownership
semantics before they can be used in compiled source calls. Unused manifest
functions do not expand the typed-IR boundary.

## Trust boundary and proof behavior

Resolving an environment imports Python modules and therefore executes their
import-time code. This is an explicit external-code trust boundary. Runtime
calls are dispatched only through manifest-declared functions and retain the
manifest trust label. No external implementation becomes VERIFIED.

The verifier explicitly returns `UNKNOWN` for a module containing referenced
external Python functions, even when the interface declares a `pure` effect.
A declared effect is an interface assumption, not a machine-checked fact about
the implementation. Generated Python also remains `UNVERIFIED`.


## External preconditions and postconditions (M5.4 runtime slice)

Function manifest entries may include optional `requires` and `ensures`
arrays. Each entry is a bounded expression over declared parameter names;
postconditions may additionally refer to `result`. Preconditions are checked
after argument type validation and before calling Python. Postconditions are
checked after the returned value has passed the declared return-type boundary.

The expression evaluator is deliberately not Python `eval`. It accepts only
integer, boolean, and string literals; declared names; a restricted set of
arithmetic operators; comparisons; boolean conjunction/disjunction; and
unary `not`/sign operators. Calls, attribute access, indexing, comprehensions,
and arbitrary Python expressions are rejected. Each predicate is limited to
512 characters. An unknown name, non-Boolean predicate, unsupported operation,
or false predicate fails the call with `InteropError`.

Example:

```json
{
  "name": "divide",
  "parameters": [
    {"name": "numerator", "type": "Int"},
    {"name": "denominator", "type": "Int"}
  ],
  "returns": "Int",
  "effect": "pure",
  "requires": ["denominator != 0"],
  "ensures": ["result * denominator == numerator"]
}
```

**Trust and proof boundary:** runtime predicate checks constrain observed calls;
they do not prove the external implementation, establish total correctness,
prove purity, or justify a Verity `VERIFIED` result. In particular, an
`ensures` clause is a runtime-checked interface promise, not a theorem about
all executions. The verifier continues to treat referenced Python
implementations conservatively as external/unverified. Static proof obligations,
contract identity in typed IR, and explicit assumption provenance remain
necessary before external contracts can participate in modular proofs.
