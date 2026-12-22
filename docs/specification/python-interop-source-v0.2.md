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
module and symbol, signature, effect set, trust label, and (for M5.4
contracts) a SHA-256 contract fingerprint. The fingerprint binds the module,
alias, symbol, trust label, signature, effects, and exact ordered
precondition/postcondition expressions. A normal identity-based
`IRV03Call` targets that header. The header and contract predicates are
serialized with the IR; the external implementation is never represented as
a Verity function body.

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

External Python exceptions are normalized without forwarding original exception
messages across the boundary; dependency messages can contain secrets,
filesystem paths, or query data. By default, the caller receives a generic
`InteropError` naming only the declared function and exception class. A manifest
may explicitly map a built-in `Exception` subclass to a stable uppercase error
code, for example `{"KeyError": "NOT_FOUND"}`. The runtime then raises
`ExternalCallError` carrying the function name and stable code, never the raw
exception message. Custom exception classes are not loadable through this
mapping yet. This is error normalization, not proof that the dependency raises
only the declared errors.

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
512 characters. Boolean `and`/`or` use short-circuit evaluation, matching
Python semantics, so guarded expressions such as `denominator != 0 and
numerator // denominator > 1` do not evaluate the division when the guard is
false. Integer and string intermediate values are bounded before potentially
large multiplication or concatenation allocations, as well as after
operations. An unknown name, non-Boolean predicate, unsupported operation,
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


## M5.4 contract identity and proof-report semantics

The manifest-level `requires` and `ensures` predicates are preserved in the
external function header as `external_requires` and `external_ensures`.
Each referenced external declaration carries `external_contract_id`, a
SHA-256 fingerprint over its canonical interface metadata. The IR validator
recomputes the fingerprint and rejects altered predicates or metadata.
Deserialization rejects malformed contract fields. Older IR v0.3 headers
without M5.4 metadata remain readable; newly lowered external declarations
always carry the complete fingerprint and predicate tuples.

Generated Python checks that the injected `PythonModule` matches the complete
interface: module identity, trust, parameter and return types, effects, and
exact precondition/postcondition tuples. The generated artifact manifest
records the fingerprint, predicates, and
`external_interface_assumption_not_proof` provenance. A runtime manifest
whose predicates differ from the compiled IR is rejected before user code
runs.

`verity verify` accepts the same `--interop-manifest ALIAS=PATH` bindings
as `analyze`, `ir`, and `compile`. When a referenced external declaration
is present, verification returns `UNKNOWN` and includes an
`external_assumptions` record with the contract identity, trust, effects,
preconditions, postconditions, and explicit states:

- `caller_preconditions: NOT_DISCHARGED`
- `callee_guarantees: ASSUMED_NOT_PROVED`
- `implementation_status: UNVERIFIED`

This is intentionally conservative. The current verifier does not use
external postconditions as axioms, does not discharge caller obligations, and
does not claim to prove Python implementations. The record is an auditable
assumption ledger, not proof evidence. Modular external-contract reasoning
must remain disabled until the verifier has a sound rule for caller obligations,
assumption provenance, and proof composition. This preserves the M3 rule that
an unsupported or untrusted proof dependency yields `UNKNOWN`, never
`VERIFIED`.


## Exact dependency locks (M5)

A manifest may retain portable version constraints (for example `>=1.4`).
For reproducible deployments, the runtime API can create a separate exact
lockfile from the currently installed environment:

```python
from verity.interop import create_dependency_lock, load_python_module

lock = create_dependency_lock(manifest)
lock_data = lock.to_data()
# Persist lock_data as JSON under version control or deployment control.
loaded = load_python_module(manifest, dependency_lock=lock)
```

The lock format is `verity-python-lock` version `1.0`. It pins every
declared distribution to an exact installed version, sorts entries
deterministically, checks that lock entries match the manifest, and rejects
runtime environments whose installed versions differ. Lock creation does not
resolve, download, or install packages. A lockfile is not a full transitive
environment lock: transitive dependencies must be declared/locked by the
deployment's package manager, and artifact hashes/platform markers are not
currently represented.


## Opaque object method contracts (runtime API)

A manifest may declare nominal object types and the methods that are exposed
for values returned by a factory function. A factory declares
`"returns": "Object[Counter]"`; the object table declares only the permitted
methods and their parameter, result, effect, and predicate contracts. The
runtime wraps the returned value in an opaque handle. Callers use
`handle.call_method("increment", 1)`; undeclared methods are inaccessible,
and each method call receives the same boundary checks as a module-level
external function. Object identity is preserved by the handle, and passing
`Object[Counter]` to another contracted function unwraps the same underlying
Python object.

This is a runtime API, not source-language attribute or method syntax. Verity
source still cannot write `counter.increment(1)`. Mutation performed by
external methods is an external side effect and is not verified by the
contract. The method surface is an allowlist, not a sandbox.


## Async calls and callbacks (runtime API)

Manifest functions may set `"async": true`. Such functions are callable only
through `await PythonModule.call_async(name, ...)`; synchronous dispatch rejects
them. Argument checks and preconditions run before invocation, result checks and
postconditions run after awaiting, declared exception codes are normalized, and
task cancellation is allowed to propagate. This does not add `await` syntax to
Verity source or make async external code verified.

A host may create a typed callback with `create_python_callback(function,
parameter_types, return_type)` and pass it to a manifest parameter typed
`Callback`. Callback arguments and results are checked, callback exceptions
are redacted at the foreign boundary, and the handle must be closed once the
Python side no longer retains it. The API does not yet provide source-level
closure capture, callback registration syntax, or automatic lifetime analysis.


## Resource ownership at the runtime boundary

The runtime API provides `PythonResourceHandle` for host-owned resources.
A manifest parameter typed `Resource` may declare `"ownership": "borrow"`
(the default) or `"ownership": "consume"`. Borrowed handles remain owned by
the caller after the call. A consumed handle transitions to `moved` before
foreign code executes, including when that code raises; the caller can no
longer borrow or close it. Passing the same resource through multiple
parameters in one call is rejected. Locally owned handles can be closed
idempotently or managed with a context manager.

This is runtime enforcement for host-created resource handles. It does not
provide source-level ownership inference, return-of-resource adoption, async
resource scopes, or proof that the consuming Python implementation releases
the resource. The external callee becomes responsible for cleanup after
consumption.
