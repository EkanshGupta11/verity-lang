# Implementation Status

This page distinguishes behavior present in the repository from design intent.
A checked item describes implemented code and tests, not a claim of production
readiness or a formal soundness proof.

## Implemented

### Front end and static semantics

- Installable Python package and command-line entry point.
- Indentation-sensitive parser for the documented initial syntax subset.
- Parser-independent AST nodes with source spans and token lexemes.
- Canonical immutable lexical-token records with stable token categories, exact lexemes, and half-open source spans; the public tokenizer reuses the parser's lexer and indentation processor.
- Structured compilation-unit view exposing qualified module identity, import paths/aliases, source spans, and top-level function declarations.
- Deterministic module namespace checks for duplicate functions, import aliases, and import/function collisions.
- Typed immutable expression nodes for integer/string/Boolean literals, names, unary/binary operators, and comparisons, with source spans; conversion from the parser's transitional generic nodes fails explicitly for unsupported shapes.
- Primitive expression type checking consumes the typed expression representation.
- Typed immutable nodes for function declarations, parameters, local bindings, assignments, returns, assertions, conditionals, and loops; module views expose typed function declarations.
- Semantic analysis and AST-to-IR lowering consume typed expressions, declarations, and statements rather than inspecting generic grammar-node kinds. The generic parser AST remains as an internal conversion boundary, not a downstream semantic representation.
- Public `parse_ast` entry point for downstream semantic passes.
- Syntax errors expose optional structured one-based source coordinates;
  JSON diagnostics convert available ranges to zero-based line/character
  coordinates. File I/O and decoding errors have no source range.
- Name resolution and static type checks for the initial expression and
  statement subset.
- Immutable/mutable binding checks and conservative function return-path
  analysis.

### Type-system foundation

- Parser-independent structural type nodes for primitive, variable, applied,
  refinement, and function types.
- Built-in `Option[T]` and `Result[T, E]` constructor metadata.
- Generic constructor arity and metadata validation, declared type-variable
  validation, free-variable collection, and recursive simultaneous substitution.
- Generic ADT source declarations have typed AST nodes for type parameters,
  variants, named fields, and nested type references. Semantic analysis checks
  duplicate type/constructor/field names, reserved names, unknown type names,
  generic type-variable scope, and type-constructor arity, including recursive
  and mutually recursive ADT references.
- Source ADT declarations can be converted into a validated structural
  TypeEnvironment with generic variant constructor signatures. ADT variant
  calls are resolved as constructor expressions, their field arity and types
  are checked, and generic result types are instantiated from fields or an
  expected return/local-binding type. Built-in Option/Result constructors are
  available explicitly as `None()`, `Some(value)`, `Ok(value)`, and
  `Err(error)`; expected types can supply otherwise-uninferred type arguments.
  There is no null literal or implicit nullable conversion. Constructor
  pattern matching supports closed ADTs, `Option`, and `Result`, including
  payload binding, wildcard cases, duplicate/unreachable-case checks, and
  exhaustiveness diagnostics.
- Generic function declarations carry typed type-parameter and structural
  parameter/return references. Semantic analysis validates generic-variable
  scope, reserved/duplicate type parameters, and referenced type-constructor
  arity. Function-call expressions are typed against module-local function
  signatures; generic type variables are instantiated from arguments, repeated
  variables must agree, nested generic argument types are checked, and the
  instantiated return type participates in surrounding type checks. A source
  function-signature bridge also produces structural `FunctionType` values
  preserving type variables, refinements, and effect sets. This is bounded
  argument/result-directed instantiation, not general local type inference.
- Local `let` and `var` declarations may omit their type annotation; the
  initializer determines the binding type. Explicit structural annotations
  remain supported. This is bounded initializer-based inference, not general
  constraint solving or inference across mutually dependent expressions.
- Structural type unification is available as a parser-independent API,
  including nested applied types, function effect equality, substitution
  resolution, and an occurs check. Deterministic strict JSON serialization and
  deserialization are available for every structural type node. These APIs are
  not yet the semantic analyzer's general inference engine or a complete IR
  serialization format.
- Function declarations may declare `IO`, `State`, `Network`, and `Unsafe`
  effects with `!{...}`. Calls propagate their declared effects; undeclared
  effects and unknown/duplicate effect names are diagnosed. Effectful external
  operations and effect-polymorphic functions are not implemented.
- Function `requires` and `ensures` clauses are type-checked as
  Boolean expressions in a pure semantic context. Effectful calls and ownership
  operations are rejected in contracts; verifier-side validation remains an
  independent boundary and must continue to reject malformed or unsupported IR.
- Refinement annotations accept a Boolean predicate over an immutable
  synthetic `value` binding and captured immutable values. Predicate typing and effect purity are checked; mutable captures and nested
  refinement arguments are rejected.
  The analyzer emits use-site obligations for refined local initializers,
  function arguments, constructor fields, and function returns. Every emitted
  obligation is explicitly `UNVERIFIED`; no refinement proof discharge is
  implemented. IR schema 0.2 rejects refined signatures and bindings.

### IR and Python backend

- Foundational IR v0.3 declaration model with stable module-level
  `FunctionId` and `ConstructorId`, structural parameter/result types,
  generic type parameters, ADT constructor headers, and effect metadata.
  Its validator independently checks identity uniqueness, generic-variable
  scope, constructor type validity, and effect vocabulary. Header modules
  have deterministic strict JSON serialization/deserialization with source
  span validation. An additive v0.3 executable-body model now defines
  typed literals, identity-based variables, direct-call and constructor
  expressions, bindings, returns, conditionals, constructor/wildcard match
  patterns, and function bodies. Its independent validator checks body
  identity coverage, lexical symbol visibility, call/constructor references,
  argument and type-argument arity, declared call effects, pattern binder
  identities, constructor-parent relationships, and closed-ADT exhaustiveness.
  The body validator now checks literal/type agreement, variable identity
  types, binding initializer types, return types, Boolean conditions, explicit
  generic call instantiation and argument types, constructor result/field
  types, instantiated pattern-binder types, function-wide symbol identity
  uniqueness, and unreachable cases after wildcard patterns. It also checks
  return coverage through straight-line code, conditionals, and exhaustive
  closed-ADT matches, and rejects statements after guaranteed returns. This
  remains a transitional representation: it does not yet establish full
  control-flow correctness for all future constructs, infer generic arguments,
  model ownership, carry refinement proof obligations, integrate WP
  verification, or generate executable Python.
  Executable-body nodes now have strict deterministic JSON serialization and
  deserialization, including duplicate-key rejection and full post-decode
  invariant validation. Typed unary, arithmetic/Boolean binary, and primitive
  comparison expression nodes are validated recursively and round-trip through
  the strict body serializer. A separate source-to-v0.3 lowering entry point
  integrates semantic validation and lowers a deliberately narrow primitive
  subset (primitive signatures, literals, names, unary/binary operators,
  comparisons, local bindings, mutable assignments, returns, and conditionals)
  into validated body IR. Assignment nodes target stable symbol identities;
  the body validator independently enforces lexical visibility, mutable
  binding targets, and exact value-type compatibility. Assignment nodes are
  included in strict deterministic serialization and round-trip tests. The
  lowerer preserves outer mutable identities across branch scopes and rejects
  immutable/parameter assignment through source semantic analysis. It still
  rejects calls, contracts, effects, ADTs, generics, refinements, loops,
  assertions, and matches until those constructs are represented faithfully.
  The v0.2 executable IR remains the production lowering path; v0.3 is not yet
  connected to the CLI or Python backend.
- Typed, source-located IR schema v0.2 for literals, symbol-resolved
  variables, a distinct postcondition-result node, operators, bindings,
  assignments, control flow, contracts, and functions.
- Deterministic module-local `SymbolId` allocation for parameters and local
  declarations; variable references and assignments target identities rather
  than names.
- Python code generation keyed by symbol identity, preserving lexical
  shadowing in generated code.
- Generated Python includes runtime contract, assertion, and loop-invariant
  checks; manifests remain explicitly `UNVERIFIED`.
- Backend structural validation for duplicate/unknown symbol identities,
  inconsistent symbol metadata, immutable assignment targets, and unsupported
  IR schema versions.
- Fail-closed AST-to-IR lowering that refuses programs with semantic errors.
  IR schema 0.2 also explicitly rejects generic function declarations, function
  and constructor calls, ADT declarations, non-primitive signatures/local
  annotations, and declared effects rather than silently erasing them.
  Initializer-inferred primitive locals are lowered when their type is
  recoverable from the supported core expression subset.
- `verity ir <file>` for deterministic typed-IR inspection.
- `verity compile <file> -o <path>` for Python output, build manifest, and
  optional source map.

### Verification infrastructure (not a proof engine yet)

- Verifier-side IR validation checks schema version, unique module identities,
  visible references, lexical scope, declaration metadata, mutability,
  expression/statement types, postcondition-result placement, source spans,
  unreachable statements, and guaranteed return paths.
- Simultaneous capture-free expression substitution keyed by `SymbolId`,
  with a separate postcondition-result substitution channel and strict
  replacement type checks.
- Initial definedness-aware weakest-precondition generation for returns,
  assignments, initialized declarations, assertions, conditionals, and
  invariant-based loops.
- Source-located verification conditions for function contracts,
  precondition definedness, loop-guard definedness, invariant preservation,
  and loop exit.
- Explicit non-zero predicates for floor division and modulo. Missing loop
  invariants, string-theory use, and returns inside loops make the result
  incomplete rather than verified.

### Developer tooling and tests

- `verity check <file>` performs syntax parsing only.
- `verity analyze <file>` performs name resolution and static type checks.
- `check` and `analyze` support `--diagnostics-format text|json`.
- JSON diagnostics use schema version `1.0`, stable diagnostic codes, severity,
  message, source path, and LSP-compatible zero-based ranges when available.
- Parser, AST, semantic, IR, backend, substitution, WP, and CLI test suites.
- GitHub Actions CI configuration.
- `.editorconfig` and editor-neutral command-line usage documentation.

## Not implemented

- Contract expression typing and purity enforcement specifically at the
  verifier boundary.
- SMT solver adapter, proof certificates, counterexample extraction, or
  function-level `VERIFIED` / `FAILED` / `UNKNOWN` verdict reporting.
- A user-facing CLI command that generates and solves verification conditions.
- Import resolution, interprocedural verification, and definite-assignment
  analysis. Function calls are currently limited to module-local declared
  functions and are statically type-checked.
- Collection abstractions.
- General constraint-based type inference; current inference is limited to
  initializer-based local inference and bounded generic argument/result
  instantiation.
- Source-language ownership syntax and semantic dataflow integration,
  including path-sensitive move analysis, borrow lifetimes across control
  flow, and mutable-alias analysis. A parser-independent lexical ownership
  state machine now enforces unique moves, shared/exclusive borrowing, borrow
  release, and non-escaping lexical regions; it is not yet connected to
  source programs. Resource-bearing values remain unsupported.
- Typed IR and Python backend support for ADT values, generic calls, refinement
  metadata, declared effects, and match control flow. The analyzer supports
  these constructs for the documented subset, but IR schema 0.2 rejects them
  rather than silently erasing their semantics.
- Security/taint analysis, trust-boundary types, sanitizer/sink models,
  information-flow analysis, and resource lifecycle analysis.
- Typed Python FFI and declared contracts for external Python functions.
- Language Server Protocol implementation, completion, hover,
  go-to-definition, references, and editor integrations.
- Formatter, debugger, package manager, standard library, and stable release
  process.
- Independent proof checking and translation validation between Verity IR and
  generated Python.

## Important command semantics

A successful `verity check` means only that the file parses according to the
implemented grammar. It does not mean that the program is well-typed,
executable, verified, or secure.

A successful `verity analyze` means the implemented name-resolution and
static type checks passed. It does not mean that contracts were proved or that
security properties were established.

The JSON diagnostic format is editor-neutral output, not an LSP server.

Generated Python manifests intentionally remain `UNVERIFIED`. Runtime contract
checks are runtime checks, not formal proof evidence.

## Current development gate

The M1 front-end acceptance gate is complete for the documented language
subset: typed immutable syntax nodes, typed-AST consumers, canonical
IDE-neutral tokenization, source-ordered module namespace diagnostics, and
positive/negative conformance coverage are implemented. The generic parser AST
remains an internal conversion boundary. CI validates Python 3.11, 3.12, and
3.13.

M2 now includes source-level generic ADT declarations, generic function
signatures and calls, ADT and Option/Result constructor typing, contextual
constructor inference, bounded local inference, structural unification with
an occurs check, declared effect propagation, exhaustive pattern analysis,
and refinement predicate checking with explicit UNVERIFIED use-site
obligations. Source-level ownership intrinsics now enforce moves, shared and
exclusive borrows, releases, borrow non-aliasing/non-escape, and conservative
branch/loop lifetime rules; the independent ledger validates exact ownership
state joins. Resource-bearing operations are still rejected by executable IR
and backend. The first typed-IR v0.3 header layer preserves structural
signatures, generic quantifiers, ADT constructor headers, stable identities,
effects, and deterministic serialization; v0.2 remains the executable path.
Refinement proof discharge, general semantic inference, ownership-aware IR and
backend support, and v0.3 executable-body migration remain future work. This
is not an M2 completion claim.
