# Development Status Snapshot — 2026-12-21

> **Update:** M3 has advanced beyond the initial restricted proof prototype.
> The evidence pipeline now reconstructs and checks a limited linear VC directly
> from bound typed IR for monomorphic, restricted Int functions with local bindings, assignments, independently checked assertion VCs, assertion-only inequality branches, and one checked VC per path/postcondition, with one
> comparison postcondition. Ownership traces are reconstructed from typed IR,
> sealed into evidence, and checked by an independent transition kernel for
> straight-line operations and a restricted structured-control-flow subset.
> Structural induction is supported for monomorphic recursive function
> components over one finite recursive ADT family, including mutually
> recursive ADTs/functions. An independent AST validator and
> `verity validate-python` cover a narrow pure single-return generated-Python
> profile. These are bounded profiles; M3 remains **open**. The latest confirmed
> green CI baseline is 601 tests on Python 3.11, 3.12, and 3.13, including Ruff.

This snapshot records repository state after the M3/toolchain development
session. It distinguishes implemented code, design documents, and work that
remains unimplemented. A design document is not a supported feature.

## 1. M3 modular verification

Implemented:
- deterministic typed-IR v0.3 call-graph extraction and recursive SCC detection;
- callee-before-caller proof order for acyclic components;
- call-site precondition obligations, capture-free contract substitution,
  fresh result identities, and composition for verified pure callees in
  executable expressions;
- concrete generic specialization, including transitive generic call chains;
- narrow by-value Int/Bool effectful-call composition and supported calls in
  loop guards.

Still unsupported:
- specification calls without one unambiguous equality determining the
  callee's result;
- effectful specification calls and unresolved nested calls inside a callee's
  specification;
- recursive function induction and mutually recursive proof components.

The implemented modular rules remain deliberately conservative. Unsupported
contract contexts and recursive components return UNKNOWN.

## 2. Independent proof evidence

Implemented:
- strict UTF-8 evidence parsing, duplicate-key rejection, canonical hashing,
  schema/identity checks, and resource limits;
- an independent exact-rational Farkas checker for linear inequalities;
- bounded Fourier-Motzkin certificate generation with provenance multipliers;
- a canonical integer-linear VC format for comparisons, assumptions,
  addition, subtraction, and integer-constant scaling;
- reconstruction of the VC's negated-goal inequalities and exact certificate
  matching by the independent checker;
- strict JSON proof entrypoints and evidence-envelope validation;
- Z3-side emission of arithmetic certificates for the supported v0.3 linear
  formula subset.

The evidence reader independently reconstructs the function-contract VC from
bound typed IR for a restricted straight-line Int profile with local bindings and assignments and checks that the
Farkas certificate proves that exact reconstructed condition. This supports
function-level CHECKED only when the complete obligation set is within that
profile. Other functions remain UNKNOWN. The format and limitations are
documented in `docs/verification/m3-proof-evidence-format.md`.

Still unsupported:
- nonlinear, mixed Boolean, disjunctive, and general integer-arithmetic proof
  certificates beyond the limited Farkas fragment;
- general Z3 proof extraction and broad arithmetic coverage;
- independent WP reconstruction for calls, ADTs, control flow, effects, and
  ownership beyond the straight-line Int profile with local bindings and assignments;
- proof-producing support for all supported calls and ownership rules.

## 3. Ownership-state proof semantics

Implemented prototype:
- a standalone transition kernel for live/moved owners and shared/exclusive
  borrows;
- a fail-closed typed-IR extractor for straight-line ownership operations,
  branch/loop/match lexical scopes, match binders, and nested branch
  ownership-phi reconstruction with inherited path state; extracted traces
  are sealed against the canonical IR module hash;
- move, assignment/reinitialization, borrow, release, and return checks;
- branch move-state joins with checked ownership-phi summaries;
- loop back-edge borrow-state restoration;
- canonical hash sealing bound to an IR digest and function identity.

Still incomplete:
- ownership-phi reconstruction across more complex loop/match/early-return
  combinations and broader borrow-lifetime cases;
- WP/SMT composition of ownership-state predicates with value-state formulas;
- exceptional/early-return and broader borrow-lifetime cases.
  The verifier emits a separate ownership-state obligation only when the
  independent kernel accepts the reconstructed trace; unsupported cases remain
  UNKNOWN. Evidence envelopes re-extract and compare any non-null ownership
  trace against the bound typed IR.

The kernel validates abstract traces, not whole functions. The existing
IR ownership dataflow validator remains the active source-level ownership
check; no function-level ownership theorem is claimed yet.

## 4. AI-agent tooling

Implemented in this session:
- `verity capabilities` JSON/text command with a versioned, machine-readable
  capability profile;
- `verity validate-python` command, which reports CHECKED/REJECTED/UNKNOWN for
  the independently validated straight-line Python translation subset with bindings, assignments, and assertions;
- regression test confirming unsupported targets and verification facilities
  are explicitly marked as not implemented.

Not implemented:
- project manifest parser and project-context command;
- stable diagnostic schema for every command and every error path;
- LSP server, formatter, syntax-aware refactoring;
- dependency graph, incremental build, and test selection.

The manifest design is documented in
`docs/tooling/project-manifest-v0.1.md`. Capability output is the current
source of truth for implemented command support.

## 5. Python AI/ML and cybersecurity interoperability

Design requirements are documented in
`docs/interop/python-ecosystem-v0.1.md`.

No new Python import FFI, tensor runtime, accelerator backend, native extension
ABI, or security-specific Python interop has been implemented in this session.
Generated Python remains UNVERIFIED generally. The new translation validator
checks only a deliberately narrow single-return profile; contracts, calls,
ADTs, ownership operations, and structured control flow return UNKNOWN.

## 6. Native hosted compiler and ABI/FFI

Architecture requirements are documented in
`docs/architecture/native-hosted-and-freestanding-v0.1.md`.

No native backend, C ABI implementation, object emitter, linker integration,
or native executable target has been implemented. The current executable
backend remains generated Python.

## 7. Freestanding and OS foundations

The native/freestanding architecture document defines the staged target
sequence and emulator gates. There is currently no freestanding runtime,
bare-metal target, QEMU test, MMIO/DMA API, interrupt model, or kernel support.

## 8. M4 security verification

The M4 design is documented in
`docs/verification/m4-security-engine-design.md`. It covers taint, trust
boundaries, information flow, sanitizers, resource lifecycle, path/command
safety, database safety, and capabilities.

M4 implementation has not started. It remains gated on M3 proof composition
and evidence, stable AI-agent interfaces, and explicit Python/native trust
boundaries. No security guarantee should be inferred from this design.

## M3 roadmap checkpoint

The implementation is proceeding in the requested order:

1. **Independent proof checker and arithmetic certificates:** exact Farkas
   checking, bounded certificate generation, and independent bound-IR
   reconstruction are implemented for a restricted Int profile: straight-line
   bindings/assignments, independently proved assertions, assertion-only
   inequality branches, and one certificate per path/postcondition. Calls,
   general mutable control flow, ADTs, effects, and broader arithmetic remain
   open.
2. **Sound modular verification:** executable calls, restricted
   result-determined specification calls, and recursively composed nested
   calls in callee preconditions/postconditions are implemented. General
   specification-call result forms and broader effect/generic call profiles
   remain conservative UNKNOWN cases.
3. **Ownership-state proof semantics:** the independent transition kernel,
   IR-derived trace extraction, sealed evidence records, and separate verifier
   ownership obligation cover straight-line operations, lexical scopes,
   branches, loops, matches, match-arm moves, and nested branch ownership-phi
   reconstruction. Full WP/SMT ownership-state composition and exceptional/
   early-return borrow lifetimes remain open.
4. **Recursive functions and mutually recursive ADTs:** structural induction
   supports monomorphic and generic recursive function templates over one
   finite recursive ADT family when a concrete monomorphic specialization
   exists. Recursive calls must preserve type parameters and pass a
   pattern-bound recursive field. Multiple recursive parameters and
   non-ADT well-founded measures remain unsupported.
5. **Generated-Python translation validation:** the independent AST validator
   and `verity validate-python` support pure straight-line functions with
   local bindings, assignments, assertions, and checked runtime-cell
   initialization/read/set semantics. Contracts, calls, ADTs, effects,
   ownership operations, and general control flow remain UNKNOWN.
6. **Adversarial soundness testing and agent-facing tooling:** focused
   certificate/evidence/ownership/translation tamper rejection, non-structural
   recursion rejection, generic recursion tests, stable capability JSON, and
   `validate-python --format json` are implemented. Property-based/fuzz
   testing, systematic boundary mutation, broader machine-readable diagnostics,
   and project-level agent workflows remain incomplete.
7. **M3 acceptance reassessment:** performed and recorded in
   `docs/verification/m3-acceptance-reassessment.md`. This is an interim
   reassessment; M3 remains open because stages 1–6 still have explicit
   blocking gaps.

## CI and quality gate

The latest confirmed green CI commit passes 601 tests on Python 3.11, 3.12,
and 3.13, including Ruff checks. The current HEAD must retain a green run before
the next development checkpoint is declared validated.
