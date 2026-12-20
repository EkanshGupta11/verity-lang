# Python Backend v0.1

**Status:** restricted prototype backend. Generated output is executable Python,
not verified code.

## Supported IR

The backend accepts the current typed IR:
- primitive integer, Boolean, and string literals;
- local variables and typed arithmetic/Boolean/comparison operations;
- immutable and mutable bindings (mutability is enforced before lowering);
- assignments, returns, and explicit assertions;
- conditionals and while loops with invariants;
- function preconditions and postconditions.

Unsupported IR nodes raise `CodegenError`. The CLI refuses source programs that
fail static analysis or contain imports that the analyzer cannot resolve.

## Runtime contract behavior

The generated backend uses explicit conditional checks that raise
`AssertionError`; it does not use Python's `assert` statement, which can be
removed by optimized execution.

- Preconditions are checked before the function body.
- Postconditions are checked on each normal return, with `result` bound to
  the value being returned.
- Loop invariants are checked before the first iteration and after each
  completed body execution.
- Explicit Verity assertions become runtime checks at their source position.

These are runtime checks, not proofs. They test only the executions that occur.
They do not establish that a contract holds for all possible inputs or states.

## Generated artifacts

For example:

```bash
verity compile examples/arithmetic.vpy -o build/arithmetic.py --source-map
```

The command writes:
- the generated Python file;
- a `.manifest.json` file with compiler/backend versions, source module,
  source path, source SHA-256, output path, Python target, contract mode, and
  verification status;
- a `.map.json` file when `--source-map` is requested.

The manifest always records `verification_status: UNVERIFIED`. The compiler
never treats successful code generation as formal verification.

## Identifier mapping

Source function names are preserved when they are valid non-keyword Python
identifiers. Python keywords are prefixed. Parameters and local variables are
mangled into a private `__verity_user_...` namespace to avoid collisions with
backend-generated names.

## Known limitations

- Imports, function calls, exceptions, classes, and external Python interfaces
  are not supported.
- Integer division and modulo use Python's `//` and `%` runtime behavior.
  Division-by-zero raises Python's `ZeroDivisionError`.
- There is no verified translation from Verity IR to Python.
- Source maps currently map generated lines to source spans; they do not yet
  support debugger stepping or bidirectional expression-level mapping.
- Generated code has no sandboxing or runtime security guarantees.

The backend must remain fail-closed as the IR grows. New IR nodes require
explicit code generation and tests before they are accepted.
