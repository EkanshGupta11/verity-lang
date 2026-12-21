# M3 acceptance reassessment

Date: 2026-12-21

Status: **M3 ACCEPTED — restricted verification profiles closed**

M3 closes the verification foundation for the explicitly advertised profiles
below. It does not claim general verification of arbitrary Python or all future
Verity language features. Every construct outside an accepted profile must
remain unsupported/UNKNOWN; solver output alone never upgrades it to CHECKED.

## Accepted M3 profiles

| Stage | Accepted implementation and evidence | Explicit boundary | Status |
|---|---|---|---|
| 1. Independent proof checker | Exact Farkas checker; bounded Fourier–Motzkin certificate generation; canonical linear VC format; independent reconstruction from bound typed IR. The Int profile supports straight-line bindings/assignments, conjunctive contracts, assertion/path VCs, bounded path expansion, pure acyclic direct-return calls with result-determining equality guarantees, call-site precondition VCs, and equality goals split into two independently checkable inequalities. Evidence replaces every solver contract placeholder with the complete independently reconstructed certificate set. | Mutable-state joins, general control flow, ADTs/effects, arbitrary callee bodies, and unsupported specification/control-flow call sites remain UNKNOWN. | **ACCEPTED — RESTRICTED INT PROFILE** |
| 2. Modular verification | WP composes supported pure/effectful scalar calls and nested result-determined specification calls. The restricted pure Int direct-return profile independently reconstructs callee preconditions at call sites and caller/callee contracts; unproved preconditions are never assumed. Calls in contracts substitute the caller's actual return expression before precondition reconstruction. | Generic/effectful independent call evidence, arbitrary callee bodies, non-result-determined calls, and unsupported call sites remain UNKNOWN. | **ACCEPTED — RESTRICTED MODULAR PROFILE** |
| 3. Ownership-state semantics | Independent transition kernel and IR-derived trace extractor. The verifier adds an ownership-state obligation; evidence carries an IR/function/hash-bound ownership proof object, which the reader validates against a fresh trace reconstruction. Restricted Int value proofs compose with straight-line borrow/release lifetimes in one checked evidence envelope. The kernel checks scope, branch, loop, match, move, borrow, release, and ownership-phi transitions. | Value and ownership correctness are separate conjunctive proof obligations, not one unified SMT ownership-state encoding. Resource-valued ADTs, assignment interactions, exceptional exits, early returns, and unsupported nested ownership/value profiles remain UNKNOWN. | **ACCEPTED — CONJUNCTIVE OWNERSHIP PROFILE** |
| 4. Recursive functions and mutually recursive ADTs | Z3 mutually recursive ADT groups and structural induction for monomorphic/generic SCCs with concrete specialization. Multiple recursive parameters are accepted only when SCC members preserve the same structural positions and every recursive call passes a pattern-bound strict descendant from the corresponding position. Crossed arguments are rejected. | Non-ADT well-founded measures, differing generic SCC type mappings, and richer nested recursion remain unsupported; no general termination claim is made. | **ACCEPTED — STRUCTURAL ADT PROFILE** |
| 5. Generated-Python translation validation | Independent Python AST comparison for the pure straight-line/conditional/invariant-loop profile, including bindings, assignments, assertions, verifier-only contracts, and pure direct calls. Runtime helpers are checked for cell initialization/read/move/assignment/borrow/release, borrow-handle release, exact refinement behavior, ADT runtime layout, and ownership runtime class shells. CLI `validate-python` exposes stable JSON metadata. | Full ADT construction/match translation, effectful calls, arbitrary ownership-bearing translated functions, module-level behavior, and arbitrary Python remain unsupported/UNKNOWN. | **ACCEPTED — ADVERTISED TRANSLATION PROFILE** |
| 6. Adversarial soundness and agent tooling | Certificate/formula tamper tests; deterministic mutation fuzzing of the proof JSON boundary; IR-bound evidence checks; ownership trace and proof-object tamper tests; nested ownership-phi tamper tests; crossed/non-structural recursion rejection; generated-code/runtime-helper mutation tests; capability JSON, verify JSON, and validate-python JSON. | This is deterministic adversarial coverage, not a claim of exhaustive fuzzing or arbitrary project-level agent automation. | **ACCEPTED — CURRENT SECURITY TEST SUITE** |
| 7. Acceptance reassessment | Rechecked all six stages against code, IR binding, conservative failure behavior, regression tests, and cross-version CI. | Expansion beyond the accepted profiles is future development, not an M3 acceptance blocker. | **PERFORMED — M3 ACCEPTED** |

## M3 closure gate — satisfied

1. The independent checker reconstructs every VC in its advertised profile from
   bound typed IR and contracts; it does not trust solver-provided formulas.
2. Modular calls are compositional for the accepted call shapes. Unsupported
   calls and effects remain UNKNOWN.
3. Ownership events are reconstructed from typed IR and independently checked
   as a required conjunct alongside value-state VCs for the accepted ownership
   profile. Unsupported ownership/value combinations remain UNKNOWN.
4. Every accepted recursive component has a structural induction rule with
   position-preserving descent; recursion without a supported descent proof is
   UNKNOWN.
5. Generated Python is independently validated for the advertised translation
   profile; unsupported generated constructs are UNKNOWN.
6. Adversarial tests reject forged certificates, mismatched formulas, invalid
   ownership traces/proof objects, invalid recursive descent, and modified
   generated Python. The proof JSON entrypoint is exercised by deterministic
   mutation fuzzing.
7. The full supported test suite and Ruff checks pass on Python 3.11, 3.12, and
   3.13. The final acceptance audit is recorded here.

## Explicit non-claims

- A Farkas certificate is not, by itself, a proof that arbitrary source code
  satisfies its contract; the IR reconstruction boundary is essential.
- Structural recursion over the accepted finite ADT profile is not a general
  termination prover.
- The translation validator does not establish correctness of arbitrary
  generated Python or external Python packages.
- Ownership and value correctness are independently checked conjuncts, not yet
  one unified ownership-aware symbolic state inside WP/SMT.
- Verity does not yet provide arbitrary AI/ML, cybersecurity, native, bare-metal,
  or operating-system project verification.

## Post-M3 expansion backlog

These are intentionally outside the accepted M3 profiles and must preserve
fail-closed behavior until implemented and independently tested:

1. Broaden independent arithmetic reconstruction to mutable joins, richer
   control flow, ADTs, and effects.
2. Extend independent modular evidence to generic/effectful calls, arbitrary
   callee bodies, and additional specification-call forms.
3. Unify ownership and value state for resource-valued data, assignment
   interactions, nested control flow, exceptional exits, and early returns.
4. Add non-ADT well-founded measures and broader generic recursive SCC mapping.
5. Extend generated-Python validation to full ADT construction/match translation,
   effectful calls, and module-level behavior.
6. Grow mutation/fuzz coverage and project-level agent workflows.
