# Development Status Snapshot — 2026-12-21

> **Update:** Current main includes modular contract composition for verified
> callees in executable expressions, generic specialization, ADT/Option/Result
> matching, directly recursive ADT fields, scalar effectful-call contracts
> under strict by-value restrictions, calls in loop guards, and ownership
> dataflow validation. M3 now has an independent exact Farkas checker, a
> bounded Fourier-Motzkin certificate generator, a canonical integer-linear
> VC profile, solver emission for a supported v0.3 subset, and evidence-reader
> validation of those proof objects. CI passes 563 tests on Python 3.11, 3.12,
> and 3.13. M3 remains **in progress**: general calls in contracts/invariants
> beyond the result-determined subset, SMT ownership-state theorems, recursive
> functions/mutually recursive ADTs,
> generated-Python translation validation, broader adversarial coverage, and
> agent-facing tooling remain incomplete.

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

The evidence reader validates these arithmetic proof objects but deliberately
leaves function-level status UNKNOWN because it does not yet independently
reconstruct the VC from bound IR. Independent CHECKED remains limited to the
existing trivial-return/Boolean-constant profile. The format and limitations
are documented in `docs/verification/m3-proof-evidence-format.md`.

Still unsupported:
- nonlinear, mixed Boolean, disjunctive, and general integer-arithmetic proof
  certificates beyond the limited Farkas fragment;
- general Z3 proof extraction and broad arithmetic coverage;
- independent reconstruction of WP conditions from bound IR;
- proof-producing support for all supported calls, ADTs, and ownership rules.

## 3. Ownership-state proof semantics

Implemented prototype:
- a standalone transition kernel for live/moved owners and shared/exclusive
  borrows;
- a fail-closed typed-IR extractor for straight-line parameters, reads, moves,
  local declarations, assignments, borrow/release operations, assertions, and
  returns; extracted traces are sealed against the canonical IR module hash;
- move, assignment/reinitialization, borrow, release, and return checks;
- branch move-state joins with checked ownership-phi summaries;
- loop back-edge borrow-state restoration;
- canonical hash sealing bound to an IR digest and function identity.

Still incomplete:
- structured extraction for branches, loops, matches, lexical scopes, and
  ownership-phi records;
- evidence-envelope integration and independent trace-to-IR validation;
  the current straight-line extractor is not yet promoted to function-level
  CHECKED evidence;
- composition of ownership-state predicates with WP and SMT obligations.

The kernel validates abstract traces, not whole functions. The existing
IR ownership dataflow validator remains the active source-level ownership
check; no function-level ownership theorem is claimed yet.

## 4. AI-agent tooling

Implemented in this session:
- `verity capabilities` JSON/text command with a versioned, machine-readable
  capability profile;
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
Generated Python and external Python packages remain outside Verity's formal
verification claims.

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

1. **Independent proof checker and arithmetic certificates:** restricted
   integer-linear VC reconstruction, exact Farkas checking, certificate
   generation, solver emission, and evidence-reader checking are implemented.
   General arithmetic and independent WP-from-IR reconstruction remain open.
2. **Sound modular verification:** executable calls and a result-determined
   subset of calls in contracts/invariants are implemented and tested.
   Unresolved specification calls and recursive call components remain
   conservative UNKNOWN cases.
3. **Ownership-state proof semantics:** the independent transition kernel and
   a fail-closed straight-line typed-IR trace extractor are implemented.
   Extracted traces bind to canonical module hashes. Structured control-flow
   extraction, evidence-envelope integration, and WP/SMT composition remain
   open.
4. **Recursive functions and mutually recursive ADTs:** not implemented;
   direct recursive ADT fields are supported, but mutual recursion and
   recursive function induction remain UNKNOWN.
5. **Generated-Python translation validation:** not implemented.
6. **Adversarial soundness testing and agent-facing tooling:** focused
   adversarial regressions and the capability-report command exist; the
   comprehensive soundness suite and full agent workflow remain incomplete.
7. **M3 acceptance reassessment:** not performed; M3 remains open.

## CI and quality gate

The current main commit passes the full CI matrix on Python 3.11, 3.12, and
3.13: 544 tests passed per version, including Ruff checks. Subsequent commits
must re-establish this baseline.
