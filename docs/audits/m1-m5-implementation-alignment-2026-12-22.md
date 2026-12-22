# M1–M5 implementation and status alignment

**Audit date:** 2026-12-22  
**Scope:** reconcile the implementation and acceptance claims across M1–M5,
including the M5.4 external-contract work. This document distinguishes
implemented subsets from milestone exit-gate completion.

## Status at a glance

| Milestone | Repository status | What the status means |
| --- | --- | --- |
| M1 — Front end | Complete | Typed, source-located front-end subset, diagnostics, token API, and conformance coverage are in place. |
| M2 — Advanced types | Complete | Structural types, generics, ADTs, refinements, effects, ownership subset, typed IR v0.3, validator, and Python backend passed the documented exit audit. |
| M3 — Formal verification | Complete for accepted restricted profiles | Independent proof reconstruction/checking, modular call obligations, conjunctive ownership evidence, structural ADT recursion, bounded Python translation validation, adversarial regressions, and acceptance reassessment are documented and tested. Unsupported profiles remain UNKNOWN. |
| M4 — Security verification | Complete for accepted restricted profiles | Security IR v1, bounded source lowering, invariant security types, taint/implicit-flow, sanitizer and sink checks, path/SQL/resource/secret/capability analyses, policy-bound reports, and adversarial tests are accepted. Unsupported constructs remain UNKNOWN. |
| M5.1–M5.2 | Implemented for documented subset | Explicit manifests, source imports, semantic checking, effects, runtime dispatch, and boundary checks. |
| M5.3 | Implemented for scalar compiled FFI | Typed IR v0.3 identity-bearing external declarations and generated Python dispatch for Int, Bool, and String. |
| M5.4 | Implemented for conservative external-contract boundary | Runtime predicates, typed-IR fingerprint/provenance, generated binding checks, and verifier UNKNOWN reporting. External proof obligations are not discharged. |

## M1 — Front-end foundation

Implemented:
- Indentation-aware lexer, token API, parser, and source-located AST for the
  documented grammar subset.
- Typed declarations, expressions, statements, module/import structure, and
  qualified import aliases.
- Deterministic syntax/name diagnostics and editor-neutral JSON diagnostics.
- Positive/negative parser corpus and grammar conformance coverage.

The front end remains editor-independent; it does not require a particular IDE.

## M2 — Type system and executable language core

Implemented:
- Structural type algebra, unification, occurs checks, generic constructors,
  generic functions/calls, and type substitution.
- Generic ADTs, exhaustive constructor matching, Option/Result, and explicit
  refinement annotations/obligations.
- Local type inference within the documented bounded subset.
- Effects and the ownership state machine: unique owners, moves, shared and
  exclusive borrows, release, branch/loop joins, and ownership-phi nodes.
- Typed executable IR v0.3, structural validation, source lowering, and Python
  backend support for the documented M2 subset.

M2's roadmap exit gate is marked complete. The Python backend is still an
unverified execution target; M2 completion does not imply generated Python is
formally verified.

## M3 — Formal verification foundation

Implemented foundations:
- Identity-based IR and verifier-side structural validation.
- Capture-free, identity-safe substitution and contract expression checks.
- Weakest-precondition generation and definedness obligations for the
  supported control-flow fragment.
- Restricted Z3 translation for Int/Bool, solver verdicts, counterexamples,
  and explicit VERIFIED/FAILED/UNKNOWN results.
- Typed IR v0.3 verification for the supported subset, including contracts,
  refinement checks, mutation, branches, assertions, and invariant loops.
- Modular Verity-to-Verity call-contract instantiation and call-graph support.
- Independent proof/evidence validation and ownership-trace evidence in
  restricted profiles.

M3 acceptance is recorded in `docs/verification/m3-acceptance-reassessment.md`.
The accepted scope is deliberately restricted: ownership and value-state
obligations are checked as conjunctive evidence rather than one unified SMT
state; arbitrary effects, unsupported calls, richer recursion, and unsupported
translation shapes remain UNKNOWN. The post-M3 expansion backlog remains open,
but it is not an exit-gate blocker for the accepted profiles.

## M4 — Security analysis

The repository contains Security IR v1, bounded source lowering, and analysis
for explicit taint, validation/sanitization, sink, secret, resource, and
capability/authorization operations. The source frontend deliberately rejects
or reports UNKNOWN for unsupported constructs.

M4 acceptance is recorded in `docs/verification/m4-acceptance-reassessment.md`.
The accepted profile is restricted to explicit supported intrinsics/IR
operations and documented policy roots. It is not a claim that arbitrary
Python, dependencies, native code, runtime configuration, or a whole
application is secure. Unsupported constructs must remain UNKNOWN.

## M5 — Python interoperability

### M5.1 runtime and manifest foundation
- Strict versioned JSON manifests and explicit Python module loading.
- Declared callable surfaces; no arbitrary attribute forwarding.
- Runtime argument/return checks, keyword binding, nested runtime types, and
  opaque object handles.
- Explicit `trusted_interface` / `unverified_dependency` labels and
  dependency version constraints.
- External exceptions normalized to an interop boundary error.

### M5.2 source-level integration
- Source imports and aliases resolve against explicit manifests.
- Qualified calls are semantically checked for declaration, arity, types, and
  effects.
- Python import-time execution is documented as an external trust boundary.
- `analyze` supports `--interop-manifest ALIAS=PATH`.

### M5.3 typed IR and compiler integration
- Referenced foreign functions become identity-bearing external headers in
  typed IR v0.3; source calls lower to normal identity-based call nodes.
- External module, alias, symbol, signature, effects, and trust are validated
  and serialized.
- Generated Python dispatches only through injected `PythonModule` bindings.
- The compiled source-call profile is currently scalar: `Int`, `Bool`,
  and `String`. Unsupported boundary types fail closed.
- Artifacts identify external contracts as UNVERIFIED. The output is neither a
  sandbox nor a self-contained dependency installer.

### M5.4 external contracts and proof boundary
- Manifest predicates `requires` and `ensures` use a bounded, restricted
  expression language, not Python `eval`. Predicate names are checked against
  the declared signature; `result` is postcondition-only.
- Runtime preconditions run before dispatch; postconditions run after return
  type validation. Predicate evaluation has explicit value-size bounds.
- Each referenced contract receives a deterministic SHA-256 fingerprint over
  module, alias, symbol, trust, signature, effects, and predicates.
- Typed IR validation and serialization preserve and validate that fingerprint
  and the exact predicates.
- Generated runtime bindings must match the compiled predicates as well as
  module identity, trust, signature, and effects.
- Artifact and verification reports preserve assumption provenance.
- `verity verify --interop-manifest ALIAS=PATH` accepts the same manifest
  binding. Any module containing a referenced external implementation returns
  UNKNOWN and records:
  - caller preconditions: `NOT_DISCHARGED`;
  - callee guarantees: `ASSUMED_NOT_PROVED`;
  - Python implementation: `UNVERIFIED`.

This is intentionally not a modular proof of Python. The verifier does not use
external postconditions as axioms and does not discharge caller obligations.
That conservative rule is the current sound treatment; external proof
composition remains disabled until M3's proof model can justify and audit
assumptions end-to-end.

## Remaining M5 scope

- Source-level object handles, attribute/method contracts, identity,
  mutability, lifetime, and ownership semantics.
- Compiled FFI support beyond the current scalar profile, including collections,
  Optional, Float, Bytes, and opaque Object values.
- Reproducible dependency lockfiles and correct distribution-to-import mapping.
- Typed exception translation, callbacks, async calls, and resource-bearing
  FFI ownership/transfer rules.

## Cross-milestone invariants

1. **No verification laundering:** Python implementation code, runtime checks,
   interface labels, and generated artifacts never become VERIFIED merely
   because a manifest declares a contract.
2. **No silent type erasure:** unsupported source/IR FFI types fail closed;
   runtime support for a type does not imply source or compiled-IR support.
3. **One ownership model:** ordinary Verity ownership semantics remain in the
   typed IR/backend; Python object handles do not yet claim source-level
   lifetime or borrow guarantees.
4. **Effects remain conservative:** external effects are explicit; unknown
   effects include IO, State, and Unsafe.
5. **Backend scope remains explicit:** hosted Python is an unverified target.
   Native hosted, freestanding, and bare-metal targets remain future work.
6. **Tooling scope remains explicit:** portable CLI and diagnostics exist;
   a full LSP/agent tool protocol remains a later milestone.

## Acceptance rule

A milestone may be marked complete only for the subset documented and tested
at its exit gate. M3 and M4 are closed for the accepted restricted profiles documented in
their acceptance reassessments and the roadmap. Their explicit expansion
backlogs remain open; unsupported constructs stay UNKNOWN or outside the
analysis profile. This does not imply that all Python packages or Python
object behaviors are supported by Verity source today.
