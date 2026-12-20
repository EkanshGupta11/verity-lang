# Typed IR v0.3 Migration Design

**Status:** IR v0.3 declaration/header and executable-body models,
strict serialization, independent structural/type/ownership validation,
source lowering, and Python code generation are implemented for the documented
M2 subset. The CLI defaults to v0.3; v0.2 remains an explicit compatibility
target. Weakest-precondition integration, solver support, and proof reporting
remain M3 work. This document records the end-to-end M2 representation and the
remaining verifier boundary.

## 1. Why a new schema is required

IR schema 0.2 represents only primitive values and primitive expressions. It
cannot faithfully encode ADTs, generic calls, refinements, effect sets, or
constructor-pattern matches. The current lowerer therefore rejects these
constructs explicitly. This is intentional: semantic acceptance must never
silently erase type or control-flow information.

Schema 0.3 must carry the M2 type information as first-class data. It must not
serialize types as display strings and then attempt to reconstruct their
meaning in the verifier or backend.

## 2. Type representation

Use the parser-independent structural algebra from `verity.types` as the
canonical type representation:

- `PrimitiveType`
- `TypeVariable`
- `AppliedType`
- `RefinementType`
- `FunctionType`, including its effect set

The IR validator must validate every type against the module's constructor
environment and the function's explicitly quantified type variables. No
unknown type may degrade to `Any`, `object`, or a dynamic fallback.

The serialized IR format must have a versioned, deterministic encoding for
each type node. It must not depend on Python object repr or dataclass repr.

## 3. Module and function declarations

Schema 0.3 adds:
- a deterministic module-level function identity distinct from local
  `SymbolId` values;
- ADT declarations with ordered type parameters and closed constructor sets;
- constructor field types;
- generic function type parameters;
- structural parameter and result types;
- declared effect sets;
- source spans for every declaration and type annotation.

Function and constructor references must resolve to module identities, not
unvalidated source strings.

## 4. Expression and statement nodes

The expression set must add:
- `IRCall`: resolved function identity, type arguments, argument expressions,
  instantiated result type, and call-site effect set;
- `IRConstructor`: resolved constructor identity, typed arguments, and
  instantiated parent ADT type.

The statement set must add:
- `IRMatch`: subject expression and ordered cases;
- constructor patterns with field binders represented by `SymbolId`;
- wildcard patterns;
- case-local scopes and source spans.

Pattern exhaustiveness must already have been checked by the front end, but the
IR validator must independently reject duplicate constructors, invalid
constructor-parent relationships, and malformed binder metadata.

## 5. Refinement obligations

Refinement predicates must remain explicit typed expressions. The IR carries each refinement check as a typed value expression, predicate,
value symbol, result refinement type, and source span. Generated manifests
preserve these obligations with `UNVERIFIED` status. The verifier may update
proof status only through the defined proof-status protocol.

The backend may emit runtime checks as defense in depth, but it must never
claim that a runtime check constitutes formal proof. Runtime validation and
formal proof remain separate artifacts.

## 6. Effects

Function declarations and calls preserve effect sets. The IR validator checks
that each call's effects are included in the enclosing function's declared
effects. Effect metadata must survive serialization, verifier processing, and
Python code generation manifests.

Until concrete effectful primitives exist, the backend may preserve effect
metadata without generating I/O operations. It must not erase the metadata.

## 7. Python representation

The initial backend representation for closed ADTs should use compiler-owned,
immutable tagged values. Each constructor has a stable tag and typed payload
fields. Generated code must not expose mutable payload storage or rely on
user-defined Python equality for constructor identity.

Pattern matching lowers to explicit tag tests and payload extraction. A
wildcard becomes the final default branch. Source maps must retain case and
binder spans.

Generic parameters are statically checked and may be erased at runtime only
after the IR records their instantiations and the backend validates that the
erasure is representation-safe.

## 8. Verifier integration

The verifier must:
- validate all new IR nodes and structural types;
- include call contracts in weakest-precondition generation;
- preserve call preconditions and postconditions without assuming them
  automatically;
- generate branch obligations for every match case;
- treat constructor tags as disjoint and exhaustive only under the validated
  closed ADT declaration;
- preserve refinement obligations as proof conditions;
- fail closed on recursive or external calls until their proof rules and trust
  assumptions are implemented.

## 9. Implementation sequence

1. [x] Add canonical type serialization and module-level function/constructor IDs.
2. [x] Migrate IR function signatures and type-environment validation to
   structural types.
3. [x] Add direct-call and constructor expression nodes with strict structural
   type, explicit generic-instantiation, and arity validation. Call contracts
   and verifier integration remain pending.
4. [x] Add closed ADT match nodes, branch-local scopes, pattern binder types,
   constructor-parent checks, exhaustiveness checks, and unreachable-case
   rejection. Front-end lowering and backend execution remain pending.
5. [x] Preserve refinement checks in executable IR and explicitly
   `UNVERIFIED` generated-manifest entries; preserve declared effect metadata
   in serialized IR and generated manifests.
6. [x] Extend executable-body IR validation for structural types, generic
   instantiation, purity, effects, ownership dataflow, and control-flow
   invariants. [ ] Integrate these nodes with WP generation and proof reporting
   in M3.
7. [x] Add immutable tagged-union Python generation, pattern matching, and
   source maps.
8. [ ] Add differential runtime tests and positive/negative IR conformance tests.
9. [x] Add strict deterministic executable-body serialization/deserialization
   with duplicate JSON key rejection and post-decode validation.

Each step requires tests in the IR validator, verifier, backend, and CLI before
the next feature is considered complete.

## 10. Explicit exclusions

Schema 0.3 does not by itself introduce resource-bearing values, raw pointers,
Python object reflection, mutable aggregate aliases, or an ownership checker.
Those remain blocked on the ownership model and borrow-checking milestone.
