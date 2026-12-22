# Development Roadmap

Implementation/status reconciliation for M1–M5.4: [M1–M5 implementation alignment audit](audits/m1-m5-implementation-alignment-2026-12-22.md).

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
  back-edge checks; conditional moves use explicit validated ownership-phi
  nodes, while borrow states must join exactly.
- [x] Add source-level `move(name)`, `borrow(name)`, `borrow_mut(name)`, and
  `release(name)` intrinsic checking, including conservative branch/loop
  lifetime rules and rejection of borrow aliasing/escape.
- [x] Add ownership-aware executable IR and Python backend semantics for the
  supported Verity value model, including moves, borrows, releases, and
  ownership-phi support for branch-dependent conditional moves. Foreign
  resource transfer and FFI ownership contracts are M5 interoperability work.
- [x] Add explicit function effect sets and check effect propagation against declarations for the current module-local call graph.
- [x] Enforce the supported M2 subset in semantic analysis and reject unsupported
  advanced constructs at the IR boundary rather than silently erasing them.
- [x] Add typed executable-body IR v0.3 with identity-based variables, calls,
  constructors, bindings, assignments, returns, conditionals, loops,
  assertions, contracts, refinements, ownership operations, and ADT match
  patterns. The independent validator checks structural types, generic
  instantiation, effects, purity, control flow, and ownership dataflow.
- [x] Extend typed IR and the Python backend to represent ADTs, generic calls,
  structural local types, refinements, matches, declared effects, and runtime
  ownership checks; see the [IR v0.3 migration design](architecture/typed-ir-v0.3-design.md).

**Exit gate — COMPLETE (2026-12-20):** see the [M2 exit audit](m2-exit-audit-2026-12-20.md). Well-formed types, generic
instantiation, refinement predicate well-formedness and explicit
`UNVERIFIED` obligations, Option/Result handling, exhaustive pattern coverage,
effect constraints, and ownership semantics are preserved before and through
code generation. Typed IR v0.3, its independent validator, source lowering,
and Python backend preserve every construct in the documented M2 subset or
reject unsupported constructs explicitly. The full suite passes on Python
3.11, 3.12, and 3.13 (411 tests). Foreign resource ownership and FFI transfer
remain outside M2 and are gated by M5. No unsupported type feature silently
degrades to `Any` or unchecked Python behavior.

## M3 — Complete formal verification engine

**Status: COMPLETE for the accepted, explicitly restricted verification profiles (2026-12-22).**

The verifier is executable and Z3-backed; this is not a design-only WP
prototype. The accepted profile is defined by
[the M3 acceptance reassessment](verification/m3-acceptance-reassessment.md)
and the independently checked evidence format
[specification](verification/m3-proof-evidence-format.md).

- [x] Defined and implemented the supported WP rules, expression-definedness
  obligations, assignment/branch/assertion rules, invariant-loop obligations,
  and source-located verification conditions.
- [x] Enforced contract purity and expression typing at the verifier boundary;
  unsupported/effectful specification expressions fail closed.
- [x] Implemented a restricted SMT adapter and integrated Z3 for the supported
  Int/Bool and accepted structural-ADT profiles.
- [x] Translated supported VCs into solver formulas and interpreted
  SAT/UNSAT/UNKNOWN conservatively; timeout, missing solver, unsupported
  theory, and adapter failures never become proofs.
- [x] Generated counterexamples for failed obligations and structured
  VERIFIED / FAILED / UNKNOWN reports with source, symbol, solver, and profile
  metadata.
- [x] Added independent proof reconstruction/checking for the accepted
  arithmetic profile, modular call obligations, and conjunctive ownership
  evidence.
- [x] Added structural ADT recursion checks, bounded generated-Python
  translation validation, adversarial proof/evidence regressions, and
  cross-version CI.
- [x] Reassessed the acceptance gate and documented all supported profiles and
  explicit non-claims.

**Closure boundary:** M3 is closed for the profiles listed in its acceptance
reassessment. Unsupported constructs and proof shapes remain UNKNOWN; this
does not claim arbitrary-program verification or a unified SMT ownership
state. The documented post-M3 expansion backlog remains future work and must
not be enabled without independent evidence and regressions.

## M4 — Security verification engine

**Status: COMPLETE for the accepted Security IR v1 and bounded source profiles (2026-12-22).**

The executable, fail-closed engine and source lowering are documented in
[the M4 acceptance reassessment](verification/m4-acceptance-reassessment.md)
and [the engine specification](verification/m4-security-engine.md).

- [x] Explicit trust-boundary types: Untrusted, Trusted, Sanitized, Secret,
  and Capability, with invariant assignment and policy-bound transitions.
- [x] Taint sources, propagation, CFG joins, loop fixpoints, and implicit-flow
  tracking through control conditions.
- [x] Information-flow checks for secret labels and public/network sinks.
- [x] Context-specific sanitizer primitives and restricted transparent
  wrapper summaries; arbitrary sanitizer implementations are not assumed safe.
- [x] Explicit sink analysis for HTML, URL, shell, SQL, path, exec, public,
  and network operations.
- [x] Policy-bound path containment and traversal checks, including POSIX,
  Windows-drive, and UNC forms.
- [x] Parameterized SQL API policy enforcement for tainted query values.
- [x] Resource open/use/close lifecycle analysis, including branch/loop joins,
  use-after-close, double-close, and exit leaks.
- [x] Secret-category propagation, policy-gated declassification, and
  public/network leak checks.
- [x] Capability grants, authorization checks, and conservative capability
  intersection at CFG joins.
- [x] Source/IR-bound reports, CLI/API interfaces, unsupported-to-UNKNOWN
  behavior, and adversarial positive/negative regressions.

**Closure boundary:** M4 is closed for the explicit Security IR v1 and bounded
source frontend. Imports, heap aliasing, arbitrary Python/native code,
concurrency, exception unwinding, symlink races, general sanitizer bodies,
project-wide call graphs, and other unsupported behavior are not certified;
they remain UNKNOWN or outside the analysis profile. The post-M4 expansion
backlog remains future work. This closure does not claim whole-application
security.

## M5 — Python interoperability

**Priority: Very High**

**Status: M5.2, scalar M5.3, and M5.4 external contract boundary implemented; broader FFI semantics remain in progress (2026-12-22).**

### Implemented foundation

- [x] Versioned, strict JSON interop manifests with unknown-field rejection.
- [x] Dotted Python module loading through an explicit manifest; imports execute
  Python import-time code and are therefore an explicit trust boundary.
- [x] Declared external function surface; undeclared symbols are not exposed.
- [x] Runtime argument and return checks for primitive types and nested
  `List`, homogeneous `Tuple`, `Dict`, and `Optional` values.
- [x] Positional/keyword argument binding checks, including missing, duplicate,
  and excess arguments.
- [x] Explicit `trusted_interface` versus `unverified_dependency` labels;
  neither label upgrades external code to verified.
- [x] Explicit dependency distribution/module metadata and constrained version
  checks (`==`, `>=`, `~=`).
- [x] Documented import-time side effects, trust assumptions, and the limits of
  runtime contract checks.

### M5.2 — Source-level imports and typed foreign calls

**Status: frontend/runtime slice implemented (2026-12-22).**

- [x] Parse qualified foreign call targets such as `alias.function(...)`.
- [x] Resolve every source import alias against exactly one explicit JSON
  manifest; reject missing, extra, duplicate, and module-mismatched bindings.
- [x] Type-check declared foreign function existence, positional arity,
  argument types, return types, and effect behavior.
- [x] Propagate external effects conservatively; unknown effects are treated as
  IO, State, and Unsafe and are forbidden in pure contexts.
- [x] Add `verity analyze --interop-manifest ALIAS=PATH`.
- [x] Add a Python API for manifest resolution, semantic analysis, and
  manifest-checked runtime dispatch.
- [x] Add parser, semantic, resolver, runtime-dispatch, and CLI regression tests.
- [x] Document the source syntax, manifest binding, and import-time trust
  boundary in `python-interop-source-v0.2.md`.

**Exit gate for this slice: complete.** Source imports cannot silently resolve
without explicit contracts, and foreign calls cannot be treated as ordinary
verified Verity functions.

**Explicit limitation:** M5.2 does not yet lower foreign calls into typed
executable IR or emit compiled artifacts. That is the next compiler-integration
gate, not a completed capability.

### M5.3 — Typed IR and compiler integration

**Status: implemented for scalar `Int`, `Bool`, and `String` FFI contracts
(2026-12-22).**

- [x] Preserve each referenced foreign function as an identity-bearing
  external function header in typed IR v0.3, including alias, module, symbol,
  signature, effects, trust label, and M5.4 contract fingerprint/predicates.
- [x] Represent source foreign calls as identity-based typed IR calls targeting
  those external headers; validate argument/result types and effect inclusion.
- [x] Serialize and deserialize external interface metadata with typed IR.
- [x] Generate guarded calls through the explicit
  `__verity_external_bindings[alias].call(...)` runtime binding; do not emit arbitrary
  Python imports or attribute access.
- [x] Include referenced external contracts and their trust/UNVERIFIED status
  in generated artifact manifests.
- [x] Connect `PythonImportEnvironment` to IR lowering, code generation, and
  an execution helper that supplies the explicit runtime bindings.
- [x] Support `--interop-manifest ALIAS=PATH` for `verity ir` and
  `verity compile` using typed IR v0.3.
- [x] Fail closed for boundary types not expressible in the current typed IR
  source-call profile; unused manifest declarations do not block compilation.
- [x] Force verification status to `UNKNOWN` whenever a referenced external
  Python function is present, including interfaces declared `pure`.
- [x] Add end-to-end tests for IR identity/round-trip, generated runtime
  dispatch, artifact trust metadata, CLI compilation, and proof-boundary
  rejection.

**Exit gate for the supported scalar slice: implemented.** Contract identity
and trust survive lowering, serialization, and code generation. External
implementations remain outside the proof boundary.

**Explicit limitation:** generated Python requires the caller to inject the
`__verity_externals` mapping. This is not a self-contained dependency loader
or sandbox. FFI source types are currently limited to `Int`, `Bool`, and
`String`; broader object, collection, and resource semantics remain M5 work.

### M5.4 — External contract semantics

**Status: implemented for runtime enforcement, typed-IR provenance, generated binding, and fail-closed verifier reporting (2026-12-22).**

- [x] Add bounded, non-evaluating manifest predicates for preconditions and
  postconditions, including a distinguished `result` name.
- [x] Reject calls violating preconditions and reject returned values violating
  postconditions after ordinary runtime type checks.
- [x] Reject unsafe expression forms such as calls, attributes, and indexing.
- [x] Validate every predicate name against the declared signature at
  manifest load; `result` is available only in postconditions.
- [x] Bind preconditions and postconditions into a deterministic SHA-256
  external contract fingerprint.
- [x] Preserve the fingerprint and predicates through typed IR v0.3
  validation, serialization, deserialization, and generated artifact metadata.
- [x] Require generated runtime bindings to match the exact predicates as well
  as module, trust, signature, and effect metadata.
- [x] Add `verity verify --interop-manifest ALIAS=PATH`.
- [x] Report external assumptions explicitly, including provenance,
  `NOT_DISCHARGED` caller preconditions, `ASSUMED_NOT_PROVED` callee
  guarantees, and `UNVERIFIED` implementation status.
- [x] Keep every module with a referenced Python implementation at
  `UNKNOWN`; external guarantees are not used as proof axioms.

**Exit gate for the current M5.4 boundary: complete.** Runtime checks,
contract identity, provenance, and verifier treatment are explicit across the
manifest, IR, generated code, CLI, and artifact/report surfaces. The verifier
does not yet discharge external caller obligations or prove Python
implementations; modular external-contract proof composition remains
intentionally disabled and is a future verification-engine extension.

### Remaining M5 work

- [x] Source-level module imports with explicit alias-to-manifest binding,
  exact module identity checks, and deterministic missing/extra/mismatch errors.
- [x] Qualified foreign-call targets in the typed AST and semantic checking
  against declared parameter/return types and effects.
- [x] Runtime dispatch of `alias.function(...)` through declared manifest
  contracts, including argument/return boundary checks.
- [x] Preserve external-call contract identity in typed executable IR and
  generated code for scalar `Int`, `Bool`, and `String` contracts.
- [x] Runtime-checked external preconditions and postconditions for the
  restricted safe expression profile; failures reject calls before/after
  dispatch as appropriate. These checks are not proof evidence.
- [x] Preserve pre/postconditions and assumption provenance in typed IR and
  generated artifact manifests; the verifier reports caller obligations as
  `NOT_DISCHARGED` and callee guarantees as `ASSUMED_NOT_PROVED`, and keeps
  affected verification results at `UNKNOWN`.
- [x] Runtime opaque Python object handles; raw Python objects cannot bypass
  the declared boundary and handles retain the external trust label.
- [ ] Source-level object handles, attribute/method contracts, identity,
  mutability, lifetime, and ownership semantics. Runtime handles deliberately
  expose no attribute forwarding and do not certify object invariants.
- [ ] Reproducible dependency metadata/lockfiles and distribution-to-import
  mapping (including packages whose distribution and import names differ).
- [x] Normalize ordinary external Python exceptions into an interop boundary
  error without treating the implementation as verified.
- [ ] Typed exception translation, callbacks, async calls, and resource-bearing
  FFI ownership rules, each behind explicit contracts.
- [x] End-to-end tests proving that foreign calls cannot be mistaken for
  verified Verity implementations; the verifier returns `UNKNOWN` and emits
  a provenance-bound external assumption ledger for referenced implementations.

**Current boundary:** source-level imports, manifest-backed semantic checking,
typed IR identity, scalar foreign-call code generation, and explicit runtime
dispatch are implemented. The compiler preserves external trust metadata and
does not verify external implementations. Runtime checks validate values at
the boundary; they do not prove Python implementation behavior, purity, or
dependency safety. See
`docs/specification/python-interop-v0.1.md` and
`docs/specification/python-interop-source-v0.2.md`.

**Exit gate:** Python dependencies are usable from Verity source through
explicit typed boundaries, and external code never inherits Verity
verification status without justified contracts and assumptions.

## M6 — Compiler and execution system

**Priority: Very High**

The hosted Python backend remains the initial execution target. A native hosted
backend and explicit target capability profiles are required before any
freestanding or operating-system claim; see the [AI-first and systems-language
direction](architecture/ai-first-and-systems-language-direction.md).

- [ ] Complete code generation for the supported language and typed IR.
- [ ] Reliable source maps, runtime error reporting, and .vpy-mapped stack traces.
- [ ] Dependency resolution and build graph.
- [ ] Content-addressed build caching and incremental compilation.
- [ ] Reproducible builds and deterministic compiler artifacts.
- [ ] Semantics-preserving compiler optimization.
- [ ] Native hosted backend with explicit target triples and runtime profiles.
- [ ] Translation validation between Verity IR and generated Python and native output.
- [ ] Differential runtime tests against reference semantics.
- [ ] Explicit unsupported-feature errors; no silent lowering or semantic erasure.

**Exit gate:** supported programs execute with documented semantics, reproducible artifacts, source-level diagnostics, and evidence that generated Python preserves the validated IR behavior.

## M7 — IDE and developer experience

**Priority: Very High**

This milestone also establishes the stable machine interface needed by AI
coding agents: deterministic project context, versioned schemas, capability
discovery, and structured tool results. See the [AI-first and systems-language
direction](architecture/ai-first-and-systems-language-direction.md).

- [ ] Standalone Language Server Protocol implementation.
- [ ] Diagnostics, completion, hover documentation, go-to-definition, and find-references.
- [ ] Verification diagnostics and proof-status integration.
- [ ] Formatter and syntax-highlighting grammar, including TextMate grammar.
- [ ] Refactoring support.
- [ ] Machine-readable project manifest and capability/profile query.
- [ ] Bounded project-context export that respects ignore rules and secret boundaries.
- [ ] Stable compiler-driver interface for build, test, inspect, and verify.
- [ ] Debugger and build/test integration.
- [ ] Editor-neutral protocol and CLI tests.

**Exit gate:** the same language services work in any LSP-compatible editor; no editor-specific extension is required for core functionality.

## M8 — Testing and quality assurance

**Priority: Critical**

- [ ] Parser and language-specification conformance corpus.
- [ ] Type-system and malformed-IR tests.
- [ ] Compiler and backend differential tests.
- [ ] Verification soundness, SMT regression, and counterexample tests.
- [ ] Security-analysis adversarial corpus.
- [ ] Property-based testing and grammar-aware fuzzing.
- [ ] Cross-platform testing and compatibility matrix.
- [ ] Performance benchmarks and regression thresholds.
- [ ] Explicit must-pass and must-fail program suites.

**Exit gate:** CI continuously demonstrates that invalid programs are not incorrectly accepted, supported behavior is stable, and all security/verifier claims are backed by regression evidence.

## M9 — Standard library and package ecosystem

**Priority: High**

- [ ] Standard collections and iteration interfaces.
- [ ] File and filesystem APIs with path-safety properties.
- [ ] Networking and serialization interfaces.
- [ ] Cryptography interfaces with explicit trust and side-effect contracts.
- [ ] Database interfaces with parameterized query APIs.
- [ ] Testing framework, logging, and structured error handling.
- [ ] Package manager, dependency resolution, and lockfiles.
- [ ] Documentation generation.
- [ ] Security properties and verification assumptions documented for sensitive APIs.

**Exit gate:** core libraries have stable typed interfaces, documented security properties, and reproducible dependency management.


## M10 — Documentation and release engineering

**Priority: High**

- [ ] Stable language and formal-semantics specifications.
- [ ] Standard-library and compiler documentation.
- [ ] Installation instructions and cross-platform packages.
- [ ] Tutorial series and maintained example projects.
- [ ] Migration, compatibility, and language-versioning policies.
- [ ] Alpha, beta, and stable release criteria with release test gates.
- [ ] Security disclosure and vulnerability-response process.

**Exit gate:** users can install, learn, upgrade, and report vulnerabilities through documented and repeatable processes.

## M11 — Native systems and operating-system development

**Priority: Long-term; dependent on M4–M6 foundations**

This is a distinct target track, not an extension of Python code generation.
The requirements and staged OS path are specified in the [AI-first and
systems-language direction](architecture/ai-first-and-systems-language-direction.md).

- [ ] Explicit data layout, representation, and stable ABI rules.
- [ ] Raw-pointer and unsafe capabilities with auditable safe/unsafe boundaries.
- [ ] Explicit allocators, deallocation, and no-runtime/no-allocator profiles.
- [ ] Atomics, memory ordering, concurrency, and documented memory model.
- [ ] Native cross-compilation, linker integration, object formats, and debug info.
- [ ] C ABI interoperability for firmware, bootloaders, kernels, and drivers.
- [ ] Freestanding runtime and deterministic startup with no Python dependency.
- [ ] Volatile/MMIO/DMA and interrupt abstractions with strict unsafe contracts.
- [ ] QEMU and hardware-backed regression tests.
- [ ] Bare-metal examples before attempting an experimental Verity kernel.

**Exit gate:** a documented native target can build and execute freestanding
programs under an emulator with reproducible artifacts, explicit runtime
assumptions, and tested memory/ABI behavior. OS-kernel suitability is a
separate claim and requires kernel-level evidence.

## Engineering rules

1. Every feature requires specification, implementation, tests, and diagnostics.
2. No feature is considered complete based only on a demo.
3. Unknown proof results fail verified builds.
4. Unsupported syntax and IR fail closed.
5. Compiler and verifier versions are recorded in artifacts.
6. Security claims must identify assumptions and scope.
