# Development Roadmap

This roadmap is a sequence of acceptance gates, not a claim that the features are already implemented.

## M0 — Specification baseline
- [x] Project goals and trust assumptions documented.
- [x] Initial EBNF grammar drafted.
- [x] Core typing and contract semantics scoped.
- [x] Normative EBNF reconciled with the executable parser grammar and positive/negative conformance tests.
- [ ] Open semantic questions resolved.

**Exit gate:** normative specification and conformance examples are internally consistent.

## M1 — Front-end prototype
- [x] Lexer with significant indentation and source spans.
- [x] Parser and source-located AST for the implemented grammar subset.
- [x] Syntax diagnostics with line and column.
- [x] Editor-neutral JSON diagnostics with stable codes and zero-based source ranges where available.
- [x] Parser positive/negative test corpus for the implemented subset, including imports, suite cardinality, recursive unary operators, integer lexical policy, and comparison chaining.
- [x] Structured module/import AST view with qualified module paths, aliases, source spans, and declaration inventory.
- [x] Duplicate module-level names and import-alias collisions diagnosed deterministically.
- [x] Typed AST nodes for expression literals, names, unary/binary operators, and comparisons, with source spans.
- [x] Typed AST nodes for functions, parameters, bindings, assignments, returns, assertions, conditionals, and loops.
- [x] Migrate semantic analysis and IR lowering to consume typed declarations/statements rather than generic grammar nodes.
- [x] Complete typed AST for module/function declarations, parameters, and statements; migrate semantic analysis and IR lowering away from generic grammar-node inspection.
- [x] Canonical IDE-neutral token model and tokenizer API, reusing the parser's lexer and exposing source spans.
- [x] Conformance corpus covering every documented production and malformed boundary case.

**Exit gate:** the complete documented front-end grammar has stable typed AST representations, deterministic diagnostics, and conformance coverage; parsing remains IDE-neutral.

## M2 — Advanced type system
- [x] Preserve the M1 front-end acceptance gate and IDE-neutral token/diagnostic interfaces.
- [x] Define a structural type algebra independent of parser and IDE implementations.
- [x] Add generic type-constructor metadata, declared type-variable validation, arity checks, and recursive substitution in the type-model API.
- [x] Add structural type unification with occurs/cycle checks and strict,
  deterministic JSON serialization/deserialization for type nodes.
- [x] Bridge source-level generic function signatures into structural
  `FunctionType` values, preserving refinements and declared effects.
- [x] Add generic algebraic data type declarations, typed declaration nodes,
  type-variable scope checks, and a validated structural type-environment bridge.
- [x] Add generic function declarations and validate signature type variables,
  referenced type constructors, and arity; support identity-style generic bodies.
- [x] Add generic function calls, type-variable instantiation, and argument/result
  compatibility checking for the current expression subset.
- [x] Add ADT constructor expressions and generic constructor typing, including contextual inference for nullary constructors.
- [x] Expose `Option[T]` and `Result[T, E]` through explicit `None`, `Some`, `Ok`, and `Err` constructor calls; there is no implicit null literal.
- [x] Add refinement annotations with Boolean/purity checks and explicit
  use-site proof obligations marked `UNVERIFIED`; proof discharge remains in
  the verification milestone.
- [x] Add bounded initializer-based local type inference with explicit annotations retained as a supported boundary and deterministic diagnostics.
- [x] Add exhaustive constructor-pattern matching over closed ADTs,
  `Option`, and `Result`, including duplicate, unreachable, and missing-case
  diagnostics.
- [x] Specify ownership, borrowing, aliasing, and effect boundaries before
  introducing resource-bearing values; see
  `docs/specification/ownership-effects-v0.1.md`.
- [x] Implement and test the parser-independent lexical ownership state
  machine: unique owners, moves, shared/exclusive borrows, release, and
  non-escaping lexical regions.
- [x] Add conservative ownership-state forks and exact branch-join/loop
  back-edge checks; divergent ownership states are rejected until ownership
  phi nodes are designed.
- [x] Add source-level `move(name)`, `borrow(name)`, `borrow_mut(name)`, and
  `release(name)` intrinsic checking, including conservative branch/loop
  lifetime rules and rejection of borrow aliasing/escape.
- [ ] Add ownership-aware executable IR, backend/FFI resource semantics, and
  ownership-phi support for branch-dependent moves.
- [x] Add explicit function effect sets and check effect propagation against declarations for the current module-local call graph.
- [x] Enforce the supported M2 subset in semantic analysis and reject unsupported
  advanced constructs at the IR boundary rather than silently erasing them.
- [ ] Extend typed IR and the Python backend to represent ADTs, generic calls,
  structural local types, refinements, matches, and declared effects; see the
  [IR v0.3 migration design](architecture/typed-ir-v0.3-design.md).

**Exit gate:** well-formed types, generic instantiation, refinement predicate
well-formedness and explicit proof obligations, Option/Result handling, pattern
coverage, and effect constraints are enforced before code generation.
Resource-bearing values remain unsupported until ownership-aware executable IR,
backend/FFI semantics, and complete ownership flow handling exist. The typed IR/backend must either preserve each supported M2 construct
or reject it explicitly; no unsupported type feature may silently degrade to
`Any` or unchecked Python behavior.

## M3 — Complete formal verification engine
- [x] Define the initial proof claim, expression-definedness rules, WP rules, loop obligations, solver verdicts, and trust boundary (design only; see verification-model-v0.1.md).
- [x] Introduce deterministic module-local `SymbolId` identities for parameters and declarations; make references and assignments identity-based.
- [x] Add verifier-side IR validation for schema version, declaration/reference identity, lexical visibility, metadata consistency, mutability, node types, and source spans.
- [x] Add simultaneous, capture-free expression substitution over SymbolId identities, with shadowing, non-cascading replacement, type-safety, and result-placeholder tests.
- [ ] Contract expression typing and purity checks enforced by the verifier.
- [x] Initial definedness-aware weakest-precondition generation for returns, assignments, declarations, assertions, conditionals, and invariant-based loops, with source-located VCs.
- [x] Explicit non-zero obligations for floor division and modulo; unsupported strings, missing loop invariants, and loop-body returns make the result incomplete.
- [ ] Z3 adapter restricted to the explicitly supported theory.
- [ ] Counterexample extraction and stable diagnostics.
- [ ] VERIFIED / FAILED / UNKNOWN / UNVERIFIED reporting.

**Exit gate:** soundness arguments and positive/negative tests for the supported verification fragment.

## M4 — Python backend
- [x] Typed core IR and source-preserving IR inspection command.
- [x] Restricted Python code generation for supported IR.
- [x] Source maps and build manifest.
- [ ] Differential tests against reference examples (initial runtime tests exist; broader corpus remains).
- [ ] Explicit unsupported-feature errors.

**Exit gate:** supported programs execute with documented semantics; unsupported constructs fail closed.

## M5 — Security semantics
- [ ] Explicit trust-boundary types.
- [ ] Taint propagation model.
- [ ] Sanitizer and sink specifications.
- [ ] Resource lifecycle analysis.
- [ ] Filesystem and parameterized-SQL models.

**Exit gate:** each supported security property has a documented threat model, semantics, and conformance tests.

## M6 — Assurance and ecosystem
- [ ] Proof artifact format.
- [ ] Independent proof checker.
- [ ] Translation validation research.
- [ ] Python FFI with declared contracts.
- [ ] Language Server Protocol implementation (diagnostics, completion, hover, navigation).
- [x] Editor-neutral CLI diagnostics and documented IDE-independent commands.
- [ ] Syntax highlighting, formatter, debugger, and editor integrations.

**Exit gate:** reproducible artifacts and independently checkable evidence for the explicitly supported subset.

## Engineering rules

1. Every feature requires specification, implementation, tests, and diagnostics.
2. No feature is considered complete based only on a demo.
3. Unknown proof results fail verified builds.
4. Unsupported syntax and IR fail closed.
5. Compiler and verifier versions are recorded in artifacts.
6. Security claims must identify assumptions and scope.
