# M2 Exit Audit — 2026-12-20

## Verdict

**M2 — Advanced type system: COMPLETE for the documented language subset.**

The repository's M2 checklist and exit gate are satisfied. The source-to-typed-IR v0.3 lowerer, independent typed-body validator, and Python backend preserve the implemented M2 constructs. Constructs outside that subset are rejected rather than silently erased.

This is an implementation milestone, not a claim of production readiness, formal soundness, or verified generated Python.

## Acceptance matrix

| Area | Audit result | Evidence / boundary |
|---|---|---|
| Structural type algebra | Complete | Primitive, variable, applied, refinement, and function types; validation, substitution, unification, occurs checks, and strict serialization. |
| Generic types and ADTs | Complete | Generic and recursive ADT declarations, type-variable scope/arity checks, constructor signatures, generic constructor instantiation, and independent IR validation. |
| Generic functions | Complete | Generic signatures/calls, argument and expected-result-directed instantiation, nested type compatibility, and call-site alpha-renaming. |
| Option / Result and null safety | Complete | Explicit `None()`, `Some(value)`, `Ok(value)`, and `Err(error)`; no null literal or implicit nullable conversion. |
| Inference | Complete for specified subset | Initializer-based local inference and bounded generic call/constructor inference. General constraint-based inference is explicitly deferred. |
| Exhaustive pattern matching | Complete | Closed ADTs, Option, and Result; payload binders, wildcard cases, duplicate/unreachable/missing-case diagnostics, and return-path validation. |
| Refinements | Complete for M2 | Boolean/purity validation and explicit use-site proof obligations. Obligations are preserved and marked `UNVERIFIED`; discharging them belongs to M3. |
| Effects | Complete for specified subset | `IO`, `State`, `Network`, and `Unsafe` effect declarations, propagation through module-local calls, and undeclared/unknown/duplicate-effect diagnostics. Effectful external primitives and effect polymorphism remain deferred. |
| Ownership / borrowing | Complete for supported value model | Move, shared/exclusive borrow, release, use-after-move, borrow conflicts/escape/leaks, control-flow joins, loop back-edge checks, and ownership-phi nodes. Independent IR dataflow validation and generated runtime ownership cells are present. |
| Typed executable IR and backend | Complete | Typed IR v0.3 has strict deterministic serialization, source lowering, independent validation, and Python code generation for the documented subset. `verity ir` and `verity compile` default to v0.3; v0.2 remains an explicit compatibility target. |
| Fail-closed behavior | Complete | Unsupported imports and constructs outside the typed IR subset are rejected; no silent conversion to `Any` or unchecked Python. |

## Verification evidence

- M2 exit-gate record: 411 tests passed when M2 was closed.
- The expanded repository suite subsequently reached **439 passing tests**.
- GitHub Actions run `50651476138` at commit `be8abbc520` passed on Python 3.11, 3.12, and 3.13.
- That CI run includes M2 compiler/backend/ownership regressions and the initial M3 verifier regressions.
- Documentation-only follow-up commits update the M3 status and README; their CI run is separate from the successful code-validation run above.

## Explicitly outside M2

These are later-milestone boundaries, not unfinished M2 acceptance items:

- General constraint-based type inference and collection abstractions.
- Effectful external operations, effect polymorphism, imports, and interprocedural analysis.
- Python FFI, external resource contracts, and ownership transfer across Python boundaries (M5).
- Formal discharge of refinement and contract obligations, SMT proofs for all M2 constructs, and independent proof artifacts (M3).
- Security taint, information-flow, sanitizer/sink, and resource-lifecycle analysis (M4).

Generated Python remains explicitly `UNVERIFIED`. Runtime contract, refinement, assertion, invariant, and ownership checks are runtime enforcement, not formal proof.

## Decision

There are no remaining M2 checklist items. M2 is closed for the documented subset; subsequent development should proceed under M3 without weakening these semantics or treating unsupported proof results as verified.
