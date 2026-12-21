# Python Interoperability Contract v0.1

**Status:** runtime foundation; not yet integrated into Verity source syntax or
the typed executable IR.

## Trust model

A Python import executes external code. Import-time side effects, the imported
module, its dependencies, and all function implementations remain outside
Verity's proof boundary.

Verity distinguishes:

- **Verified Verity code:** source and IR accepted by the supported verifier
  profile, with a proof result scoped to that profile.
- **Trusted Python interface:** a caller-selected interface whose declared
  contract is accepted as an assumption. This label does not verify the
  implementation.
- **Unverified dependency:** external code for which no implementation trust
  is assumed. Boundary checks still validate values.

A manifest label is metadata and an explicit trust decision, not proof
evidence. Neither Python trust label may be converted into VERIFIED.

## Manifest v1

The runtime API accepts a strict JSON object with:

- schema `verity-python-interop` and version `1.0`;
- one dotted Python module name;
- trust label `trusted_interface` or `unverified_dependency`;
- explicit distribution/version/module dependency records;
- a closed list of external function contracts.

Unknown fields, duplicate function names, undeclared functions, malformed
types, unsupported effects, and unconstrained dependency versions are
rejected. Dependency constraints are parsed using PEP 440.

A dependency's distribution name and import module name are separate fields.
The current v1 manifest associates each dependency record with the declared
module; multi-module dependency sets and lockfiles remain future work.

## Boundary types

The runtime boundary currently supports:

- `Int` (Python bool is not accepted as an integer);
- `Bool`, `String`, `Bytes`, `Float`, and `None`;
- `List[T]`, homogeneous `Tuple[T]`, `Dict[K, V]`, and
  `Optional[T]`;
- opaque `Object` handles.

An `Object` return is wrapped in a `PythonObjectHandle`. A handle carries the
external trust label and intentionally provides no attribute or method
forwarding. It can be passed back only through another declared function
whose parameter contract accepts `Object`. Raw Python objects cannot be
supplied as Verity-side object values. Use `Optional[Object]` for nullable
object returns.

The handle is an opaque reference, not a sandbox: the external function still
receives the underlying Python object and can mutate it or invoke its methods.
Object invariants, identity-sensitive behavior, lifetime, thread safety, and
resource ownership are not verified by this API.

## Function contracts

Each function declares ordered named parameters, a return type, and an effect
classification (`pure`, `io`, `state`, or `unknown`). Runtime checks validate
argument binding, argument values, and the returned value. Exceptions raised
by external functions are converted to `InteropError` at the boundary.

The effect declaration is an interface assumption. Runtime checks cannot
establish purity, side-effect freedom, termination, exception freedom, or
postconditions about hidden Python state. Preconditions and postconditions
are not yet represented in manifest v1.

## Explicit limitations

This runtime API is directly usable from Python. It does not yet mean that
`.vpy` source can import a Python module or issue a typed foreign call.
Source-level import resolution, foreign-call AST/IR nodes, external contract
proof rules, callbacks, async calls, exception types, lockfiles, and resource
ownership transfer remain M5 work.

Generated Python and imported Python implementations remain UNVERIFIED unless
a separate, supported proof process establishes a narrowly scoped claim.
