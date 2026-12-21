# Source-level Python interoperability v0.2

**Status:** source import resolution, typed foreign-call analysis, and runtime
dispatch are implemented. Typed executable-IR/code-generation integration
remains a separate M5 follow-up.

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
  --interop-manifest np=interop/numpy.verity.json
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
and loads their modules. Its `analyze(root)` method performs the same typed
analysis, and `call("alias.function", ...)` dispatches through the runtime
argument/return checks in `verity.interop`.

## Trust boundary and current limitation

Resolving an environment imports Python modules and therefore executes their
import-time code. This is an explicit external-code trust boundary. Runtime
calls are dispatched only through manifest-declared functions and retain the
manifest trust label. No external implementation becomes VERIFIED.

This stage does **not** yet lower a foreign call into typed executable IR or
emit a self-contained compiled artifact. The current executable IR v0.3
lowerer intentionally rejects modules containing imports. That compiler
integration, external contract assumptions/guarantees, and proof-boundary
preservation are still required before M5 can pass its exit gate.
