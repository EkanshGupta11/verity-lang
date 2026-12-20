# Python Backend v0.1

The Python backend translates the validated typed-IR subset into readable Python
source. It is a compatibility backend, not a proof-producing compiler.

## Runtime behavior

- Verity parameters and local bindings are emitted under a compiler-owned
  prefix to avoid collisions with generated implementation details.
- Ordinary Python-compatible function names are preserved for convenient
  interoperability. Python keywords and names in the reserved
  `__verity_fn_` namespace are deterministically encoded.
- The function-name allocator checks collisions against all source function
  names before emitting code. Duplicate function symbols in malformed IR are
  rejected rather than silently overwriting one another.
- Preconditions are checked at function entry.
- Postconditions are checked at every explicit normal return, with
  `result` bound to the value being returned.
- Loop invariants are checked before entering a loop and after each completed
  iteration. These checks do not establish invariant initiation or
  preservation for all possible executions.
- Verity assertions become explicit conditional raises and therefore remain
  active when Python is run with optimization enabled.
- Integer arithmetic follows Python's arbitrary-precision integer behavior.
  Floor division and modulo follow Python's negative-operand semantics.
- A failed runtime contract, invariant, or assertion raises `AssertionError`.

## Artifacts

The compiler emits:

- Python source (`.py`).
- A build manifest (`.manifest.json`) identifying the compiler, backend,
  IR schema, source module, contract mode, and verification status.
- An optional source map (`.map.json`) mapping generated lines to Verity
  source spans.

The manifest reports `UNVERIFIED`. Runtime checks are not formal proofs.
Generated Python executes with the privileges of its host process and is not
sandboxed. Do not run untrusted generated code as a security boundary.

## Current limitations

The backend accepts only the constructs represented by the current typed IR.
Function calls, resolved imports, exceptions, classes, collections, I/O,
concurrency, and Python FFI are not implemented. Division by zero follows
Python's runtime exception behavior. The backend does not prove termination,
contract purity, memory safety, or security properties.
