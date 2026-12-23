# M5 acceptance audit — Python interoperability

**Decision: M5 is NOT complete.** The repository has a usable, bounded Python
interop core and a package-artifact workflow, but the six requested source-
language and lifecycle expansions are not implemented end-to-end.

This audit supersedes the earlier bounded-core acceptance wording. A runtime
helper or manifest API does not satisfy a source-language/compiler requirement.

## Acceptance matrix

| Requirement | Current result | Remaining acceptance evidence |
|---|---|---|
| Python module imports and function calls | PASS for manifest-bound scalar FFI | Preserve current fail-closed resolution and tests. |
| Typed foreign-function interfaces | PARTIAL | Source-level nominal object, callback, resource, and async types must lower through typed IR and backend; current source FFI is scalar-bounded. |
| External contracts and trust labels | PASS for bounded runtime checks | Continue treating foreign implementations as UNVERIFIED assumptions, never proof axioms. |
| Source object attribute/method syntax | NOT IMPLEMENTED | Parse member expressions; typecheck only manifest-declared fields/methods; lower to validated typed IR; backend must use opaque handle APIs, never unrestricted getattr. |
| Verity closures as Python callbacks | NOT IMPLEMENTED | Source closure/capture syntax, typed callback lowering, escape analysis and compiler-enforced lifetime/ownership checks; reject escaping or invalid captures. |
| Source async/await and structured tasks | NOT IMPLEMENTED | Async function/call/await syntax, task typing and IR, cancellation/error propagation, structured scope validation, and executable backend semantics. Runtime async FFI helpers alone do not pass. |
| Automatic resource cleanup and ownership proofs | NOT IMPLEMENTED | Lexical cleanup insertion in IR, exceptional/early-return paths, double-close prevention, ownership-state validation and evidence binding. Runtime context managers alone do not pass. |
| Package-index resolution and installation | PARTIAL / IMPLEMENTED BOUNDED PROFILE | `verity deps resolve/install` downloads current-platform wheels/sdists with SHA-256 locks and verifies exact artifact inventory before offline installation. Cross-platform target resolution, signed provenance and hermetic builds remain open. |
| Declared Python exceptions to typed Result | NOT IMPLEMENTED AT SOURCE LEVEL | Source declaration syntax, typed Result error mapping, IR/backend lowering and tests proving declared exceptions become Err while undeclared exceptions remain redacted failures. |
| Runtime boundary checks and unverified-code treatment | PASS for documented runtime profile | Keep external implementation status UNVERIFIED and verification UNKNOWN when external code affects a proof. |

## Required invariants

1. No Python implementation is promoted to VERIFIED by a manifest trust label.
2. No external postcondition is used as a proof axiom by the Verity verifier.
3. Generated Python remains UNVERIFIED unless a supported translation-validation profile explicitly validates it.
4. Unsupported source-level interop types and constructs fail closed.
5. Runtime contract checks do not establish purity, total correctness, isolation,
   or implementation safety.
6. Importing a module can execute arbitrary import-time Python code. The current
   implementation is not a sandbox.
7. Callback and resource lifetimes must be enforced by compiler/IR analysis,
   not only by runtime wrappers.

## CI evidence

The package-artifact implementation and associated tests passed on Python
3.11, 3.12, and 3.13 in CI run
https://github.com/EkanshGupta11/verity-lang/actions/runs/51294317549.
The documentation update also passed in run
https://github.com/EkanshGupta11/verity-lang/actions/runs/51294444796.

These runs validate the committed bounded implementation and tests; they do
not establish completion of the NOT IMPLEMENTED items above.

## Exit decision

M5 remains open. Do not start or declare M6 complete until the source-level
features above have end-to-end parser, semantic, typed-IR, verifier/runtime,
backend, CLI, and regression-test coverage. The package artifact workflow is
the only one of the six requested expansions currently implemented, and even
that has the explicitly documented portability/provenance limits.
