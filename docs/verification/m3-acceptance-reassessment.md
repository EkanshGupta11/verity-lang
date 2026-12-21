# M3 acceptance reassessment

Date: 2026-12-21

Status: **OPEN — do not start M4**

This is an implementation-based reassessment of the ordered M3 work. A feature
is not accepted merely because a design document, data structure, or prototype
exists. Acceptance requires a bound source/IR path, conservative behavior for
unsupported cases, adversarial regression tests, and green CI.

## Stage-by-stage assessment

| Stage | Implemented evidence | Remaining acceptance gap | Status |
|---|---|---|---|
| 1. Independent proof checker | Exact Farkas checker, bounded Fourier–Motzkin certificate generation, canonical linear VC format, and independent reconstruction from bound typed IR for the restricted Int profile. Supports straight-line bindings/assignments, conjunctive contracts, assertion/path VCs, bounded path expansion, pure acyclic direct-return calls with result-determining equality guarantees, independently reconstructed call-site precondition VCs, and equality goals split into two Farkas-checkable inequalities. Evidence now replaces all solver contract placeholders with a complete set of independently reconstructed certificates. | Broader control flow, mutable-state joins, ADTs, effects, arbitrary callee bodies, and calls in unsupported specification/control-flow contexts remain outside the independently checked profile and must remain UNKNOWN. | **PARTIAL — BLOCKING** |
| 2. Modular verification | WP composes supported pure/effectful scalar calls and nested result-determined specification calls. For the restricted pure Int direct-return subset, caller/callee contracts and call-site preconditions are independently reconstructed from IR, split into checkable obligations, and bound into evidence; unproved call preconditions do not become assumptions. | Generic and effectful call evidence, arbitrary callee bodies, non-result-determined specification calls, and unsupported call sites remain outside the independent evidence profile. | **PARTIAL — BLOCKING** |
| 3. Ownership-state semantics | Independent transition kernel and IR-derived trace extractor; verifier adds an ownership-state obligation to the function report; evidence now carries an IR/function/hash-bound ownership proof object that the reader independently checks against a freshly reconstructed trace. Restricted Int value proofs can be composed with straight-line borrow/release lifetimes in one checked evidence envelope. Branch/loop/match scopes, ownership phis, move tracking, and borrow lifetimes are independently checked by the kernel. | Full ownership-aware value semantics for ADT/resource values, assignment interactions, exceptional exits, early returns, and all nested ownership-bearing WP profiles remain incomplete. This is a conjunction of independent value and ownership proofs, not a single unified SMT ownership-state encoding. | **PARTIAL — BLOCKING** |
| 4. Recursive functions and mutually recursive ADTs | Z3 mutually recursive ADT groups; structural induction for monomorphic and generic recursive function SCCs over one finite recursive ADT family when a concrete specialization exists. Multiple recursive parameters are accepted only when SCC members preserve the same structural parameter positions and each recursive call passes a pattern-bound strict descendant from the corresponding position; crossed arguments are rejected. | Explicit well-founded measures for non-ADT recursion, mutually recursive generic SCCs with differing type-parameter mappings, richer nested recursion patterns, and broader adversarial termination tests. | **PARTIAL — BLOCKING** |
| 5. Generated-Python translation validation | Independent Python AST comparison for the advertised pure straight-line/conditional/invariant-loop profile, including bindings, assignments, assertions, verifier-only contracts, and pure direct calls. Runtime helper validation checks cell initialization/read/move/assignment/borrow/release, borrow-handle release, exact refinement behavior, ADT runtime layout, and ownership runtime class shells. CLI validate-python exposes stable JSON metadata. | Full ADT construction/match translation, effectful calls, all ownership-bearing translated functions, module-level behavior, and arbitrary Python remain outside the validated profile. | **PARTIAL — BLOCKING** |
| 6. Adversarial soundness and agent tooling | Certificate tamper tests, IR-bound evidence formula checks, nested ownership-phi tamper tests, non-structural-recursion rejection, generic recursion tests, generated-code/runtime-helper tamper tests, capability JSON, and validate-python JSON | Property-based/fuzz testing and systematic mutation testing across every IR/proof/evidence boundary, broader cross-version differential tests, stable JSON diagnostics for every agent-facing command, and project-level agent workflows. | **PARTIAL — BLOCKING** |
| 7. Acceptance reassessment | This document records the current implementation and gaps | Reassess after stages 1–6 close; require all acceptance tests and CI to pass before M3 closure. | **PERFORMED — M3 NOT ACCEPTED** |

## M3 closure gate

M3 may be closed only when all of the following are true:

1. For every advertised proof profile, the independent checker reconstructs the
   VC from bound typed IR, function contracts, and call summaries; it does not
   trust solver-provided formulas as the source of truth. The current restricted Int profile (including assertion-only inequality
   branches) is the first accepted subset.
2. Modular calls are compositional for every advertised supported call shape.
   Unsupported calls and effects remain UNKNOWN.
3. Ownership proof events are reconstructed from typed IR and independently
   checked as a required conjunct alongside value-state VCs in evidence. The
   currently accepted joint profile is restricted to Int value proofs with
   straight-line borrow/release lifetimes; other ownership-bearing value profiles
   remain UNKNOWN. Scope, branch, loop, match, and borrow transitions have explicit
   kernel rules, while exceptional and early-return exits remain unsupported.
4. Recursive verification has a sound induction/termination rule for every
   accepted recursive component. No recursion is accepted merely because a
   call is present in a verified-callee set.
5. Generated Python is independently validated against the bound IR for every
   advertised translation profile. Any unsupported generated construct yields
   UNKNOWN.
6. Adversarial tests demonstrate rejection of forged IR, forged certificates,
   mismatched proof formulas, invalid ownership traces, invalid recursion
   descent, and modified generated Python.
7. The complete supported test suite and Ruff checks pass on Python 3.11, 3.12,
   and 3.13. The final acceptance audit is committed.

## Ordered next work

The next work must continue at Stage 1, not skip ahead:

1. Extend independent reconstruction beyond the current restricted Int profile,
   especially mutable joins, richer control flow, ADTs, and effects.
2. Expand modular evidence beyond pure direct-return Int callees and the supported
   call-site precondition profile while preserving fail-closed behavior.
3. Extend the joint ownership/value evidence profile to nested control flow,
   resource-valued data, assignment interactions, and exceptional exits.
4. Extend recursive verification beyond the newly supported position-preserving
   multi-parameter structural descent subset, including explicit well-founded
   measures for non-ADT recursion and broader generic SCC type mappings.
5. Expand generated-Python translation validation to contracts, calls, control
   flow, ADTs, and ownership runtime operations.
6. Complete adversarial testing and agent-facing diagnostics.
7. Repeat this acceptance audit. Only then may M3 be closed and M4 begin.

## Explicit non-claims

- A checked Farkas certificate is not, by itself, a proof that the source
  function satisfies its contract.
- The structural recursion checker accepts only finite recursive ADT descent. Its
  multi-parameter rule requires corresponding-position descent for every recursive
  parameter; it is not a general termination prover.
- The restricted straight-line Python validator does not establish correctness
  of arbitrary generated Python or external Python packages.
- Ownership and value correctness are currently checked as separate, conjunctive
  obligations in the evidence envelope; this is not yet a unified ownership-aware
  symbolic state inside WP/SMT.
- Verity does not yet provide arbitrary AI/ML, cybersecurity, native, bare-metal,
  or operating-system project verification.
