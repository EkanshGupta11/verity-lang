Implementation Status
This page distinguishes behavior present in the repository from design intent.
A checked item describes implemented code and tests, not a claim of production
readiness or a formal soundness proof.
Implemented
Front end and static semantics
Installable Python package and command-line entry point.
Indentation-sensitive parser for the documented initial syntax subset.
Parser-independent AST nodes with source spans and token lexemes.
Canonical immutable lexical-token records with stable token categories, exact lexemes, and half-open source spans; the public tokenizer reuses the parser's lexer and indentation processor.
Structured compilation-unit view exposing qualified module identity, import paths/aliases, source spans, and top-level function declarations.
Deterministic module namespace checks for duplicate functions, import aliases, and import/function collisions.
Typed immutable expression nodes for integer/string/Boolean literals, names, unary/binary operators, and comparisons, with source spans; conversion from the parser's transitional generic nodes fails explicitly for unsupported shapes.
Primitive expression type checking consumes the typed expression representation.
Typed immutable nodes for function declarations, parameters, local bindings, assignments, returns, assertions, conditionals, and loops; module views expose typed function declarations.
Semantic analysis and AST-to-IR lowering consume typed expressions, declarations, and statements rather than inspecting generic grammar-node kinds. The generic parser AST remains as an internal conversion boundary, not a downstream semantic representation.
Public `parse_ast` entry point for downstream semantic passes.
Syntax errors expose optional structured one-based source coordinates;
JSON diagnostics convert available ranges to zero-based line/character
coordinates. File I/O and decoding errors have no source range.
Name resolution and static type checks for the initial expression and
statement subset.
Immutable/mutable binding checks and conservative function return-path
analysis.
Type-system foundation
Parser-independent structural type nodes for primitive, variable, applied,
refinement, and function types.
Built-in `Option[T]` and `Result[T, E]` constructor metadata.
Generic constructor arity and metadata validation, declared type-variable
validation, free-variable collection, and recursive simultaneous substitution.
Generic ADT source declarations have typed AST nodes for type parameters,
variants, named fields, and nested type references. Semantic analysis checks
duplicate type/constructor/field names, reserved names, unknown type names,
generic type-variable scope, and type-constructor arity, including recursive
and mutually recursive ADT references.
Source ADT declarations can be converted into a validated structural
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
Generic function declarations carry typed type-parameter and structural
parameter/return references. Semantic analysis validates generic-variable
scope, reserved/duplicate type parameters, and referenced type-constructor
arity. Function-call expressions are typed against module-local function
signatures; generic type variables are instantiated from arguments, repeated
variables must agree, nested generic argument types are checked, and the
instantiated return type participates in surrounding type checks. A source
function-signature bridge also produces structural `FunctionType` values
preserving type variables, refinements, and effect sets. This is bounded
argument/result-directed instantiation, not general local type inference.
Local `let` and `var` declarations may omit their type annotation; the
initializer determines the binding type. Explicit structural annotations
remain supported. This is bounded initializer-based inference, not general
constraint solving or inference across mutually dependent expressions.
Structural type unification is available as a parser-independent API,
including nested applied types, function effect equality, substitution
resolution, and an occurs check. Deterministic strict JSON serialization and
deserialization are available for every structural type node. These APIs are
not yet the semantic analyzer's general inference engine or a complete IR
serialization format.
Function declarations may declare `IO`, `State`, `Network`, and `Unsafe`
effects with `!{...}`. Calls propagate their declared effects; undeclared
effects and unknown/duplicate effect names are diagnosed. Effectful external
operations and effect-polymorphic functions are not implemented.
Function `requires` and `ensures` clauses are type-checked as
Boolean expressions in a pure semantic context. Effectful calls and ownership
operations are rejected in contracts; verifier-side validation remains an
independent boundary and must continue to reject malformed or unsupported IR.
Refinement annotations accept a Boolean predicate over an immutable
synthetic `value` binding and captured immutable values. Predicate typing and effect purity are checked; mutable captures and nested
refinement arguments are rejected.
The analyzer emits use-site obligations for refined local initializers,
function arguments, constructor fields, and function returns. Every emitted
obligation is explicitly `UNVERIFIED`; no refinement proof discharge is
implemented. IR schema 0.2 rejects refined signatures and bindings.
IR and Python backend
Typed IR v0.3 now has stable module-level `FunctionId` and
`ConstructorId` identities, structural/generic function signatures, ADT
constructor headers, and declared effect metadata. Header and executable
body modules use strict deterministic JSON serialization, duplicate-key
rejection, source-span validation, and full post-decode invariant checks.
The executable-body IR represents typed literals, identity-based variables,
unary/binary/comparison expressions, generic direct calls, ADT constructors,
refinement checks, moves, borrows, bindings, assignments, releases,
assertions, returns, conditionals, loops/invariants, ownership joins, and
constructor/wildcard match cases.
The independent body validator checks declaration/body identity coverage,
structural type well-formedness, lexical symbol visibility, immutable versus
mutable targets, initializer/assignment/return types, generic call
instantiation and argument/result compatibility, constructor field/result
types, instantiated pattern-binder types, declared effect propagation,
contract and refinement predicate purity, match exhaustiveness and
reachability, definite return coverage, and unreachable statements. Its
ownership dataflow checks use-after-move, reinitialization, shared/exclusive
borrow conflicts, owner access/move/assignment while borrowed, release
validity, borrow escape and function-exit leaks, branch-dependent moves
with validated ownership-phi nodes, and loop back-edge borrow restoration.
The source-to-v0.3 lowerer runs source semantic analysis first and preserves
the supported M2 subset: structural and generic local/signature types,
generic calls and constructors (with call-site alpha-renaming), Option and
Result, ADT pattern matching, refinements, requires/ensures contracts,
declared effects, mutation, assertions, loops/invariants, and move/borrow/
release operations. Unsupported imports and syntax outside the typed IR
model fail closed.
The typed-IR v0.3 Python backend emits executable Python for this subset,
including ADT representation, pattern matching, generic calls, runtime
contract/refinement/assertion/invariant checks, and runtime ownership cells.
Generated artifacts and manifests remain explicitly `UNVERIFIED`; runtime
checks are not formal proof. Manifests preserve per-function effect sets and
source-located refinement obligations. The CLI defaults `verity ir` and
`verity compile` to v0.3, with v0.2 retained as an explicit compatibility
target.
Typed, source-located IR schema v0.2 for literals, symbol-resolved
variables, a distinct postcondition-result node, operators, bindings,
assignments, control flow, contracts, and functions.
Deterministic module-local `SymbolId` allocation for parameters and local
declarations; variable references and assignments target identities rather
than names.
Python code generation keyed by symbol identity, preserving lexical
shadowing in generated code.
Generated Python includes runtime contract, assertion, and loop-invariant
checks; manifests remain explicitly `UNVERIFIED`.
Backend structural validation for duplicate/unknown symbol identities,
inconsistent symbol metadata, immutable assignment targets, and unsupported
IR schema versions.
Fail-closed AST-to-IR lowering that refuses programs with semantic errors.
IR schema 0.2 also explicitly rejects generic function declarations, function
and constructor calls, ADT declarations, non-primitive signatures/local
annotations, and declared effects rather than silently erasing them.
Initializer-inferred primitive locals are lowered when their type is
recoverable from the supported core expression subset.
`verity ir <file>` for deterministic typed-IR inspection.
`verity compile <file> -o <path>` for Python output, build manifest, and
optional source map.
Verification infrastructure (M3 initial proof profile)
Verifier-side IR validation checks schema version, unique module identities,
visible references, lexical scope, declaration metadata, mutability,
expression/statement types, postcondition-result placement, source spans,
unreachable statements, and guaranteed return paths.
Simultaneous capture-free expression substitution keyed by `SymbolId`,
with a separate postcondition-result substitution channel and strict
replacement type checks.
Initial definedness-aware weakest-precondition generation for returns,
assignments, initialized declarations, assertions, conditionals, and
invariant-based loops.
Source-located verification conditions for function contracts,
precondition definedness, loop-guard definedness, invariant preservation,
and loop exit.
Explicit non-zero predicates for floor division and modulo. Missing loop
invariants, string-theory use, unsupported generic calls/ADT matches, and
returns inside loops make the result incomplete rather than verified.
An independent typed-IR v0.3 WP path and Z3 translation for the restricted
Int/Bool subset, including pure contracts, refined parameter assumptions,
local refinement checks, mutation, conditionals, assertions, and
invariant-based loops. The default `verity verify` path now consumes v0.3;
`--ir-version 0.2` retains the legacy proof profile. Unsupported theories
and constructs remain `UNKNOWN`.
Deterministic call-graph extraction includes executable bodies and function
contracts, detects recursive SCCs, and establishes callee-before-caller
proof order. SymbolId-based contract instantiation and WP composition are
implemented for verified callees in executable expressions. Generic
functions are specialized at concrete monomorphic call sites, including
transitive generic-to-generic call chains. Structural induction supports
monomorphic and generic recursive function templates over one finite
recursive ADT family when concrete specializations exist; each recursive
call must preserve type parameters and pass a pattern-bound recursive field.
Calls inside function requires/ensures clauses and loop invariants are
supported when the verified callee has one unambiguous equality determining
its result. Nested calls in callee preconditions and postconditions compose
recursively under the same restrictions; unresolved calls, effectful calls,
and calls without a result-determining equality remain UNKNOWN.
SMT datatype encoding and match WP rules cover finite ADTs, generic ADT
instances, built-in Option/Result, and directly recursive ADT fields.
Mutually recursive ADT groups are supported; unsupported field theories remain
`UNKNOWN`.
Ownership dataflow validation remains the existing static ownership
check; verification reports expose an `ownership_state` result when
move/borrow/release/ownership-join operations are present.
A separate ownership transition kernel checks finite traces for live vs
moved owners, shared/exclusive borrow conflicts, release validity, branch
move-phi joins, loop back-edge borrow restoration, lexical scope exits,
match-arm move joins, and return-time borrow leaks. A fail-closed extractor
reconstructs supported traces from typed IR, including nested branch
ownership-phi records; traces are hash-sealed to an IR digest and function
identity, and evidence readers re-extract and compare them. Full WP/SMT
ownership-state composition and exceptional/early-return borrow lifetimes
remain incomplete.
`verity verify --evidence <path>` exports a hash-bound evidence envelope.
The reader independently validates IR, function signature/body/contract
hashes, trivial Boolean-constant proofs, and a restricted IR-bound linear
proof profile. Monomorphic Int functions with straight-line local bindings,
assignments, conjunctive comparison clauses, independently proved assertions,
assertion-only inequality branches with bounded path expansion, and supported
comparison contracts can receive function-level
`CHECKED` when every path/postcondition certificate is independently
reconstructed and validated. Unsupported profiles remain `UNKNOWN`.
An independent exact-rational Farkas checker validates linear inequality
infeasibility certificates using exact fractions, strict schemas, and
resource bounds. A bounded Fourier-Motzkin generator tracks non-negative
multipliers back to the original constraints and self-checks generated
certificates.
A canonical integer-linear VC profile represents Int variables, literals,
addition, subtraction, integer-constant scaling, comparison assumptions,
and one comparison goal per obligation. The IR-bound reconstructor symbolically
substitutes straight-line local bindings/assignments, creates separate
assertion and postcondition VCs, and splits assertion-only inequality
branches into path-specific obligations. The checker independently
reconstructs each obligation and requires exact certificate matching.
Strict JSON entrypoints reject duplicate keys, invalid UTF-8, non-standard
numeric constants, and oversized/deep inputs.
The restricted v0.3 Z3 path emits Farkas proof objects when a VC can be
represented and discharged by this linear profile. The evidence producer
emits one independently reconstructed proof record per assertion and
postcondition/path. The evidence reader reconstructs the expected records
again from bound typed IR, checks every certificate, and promotes only
functions whose complete obligation set is covered. Solver `VERIFIED`
alone is never upgraded to function-level `CHECKED`.
Developer tooling and tests
`verity check <file>` performs syntax parsing only.
`verity analyze <file>` performs name resolution and static type checks.
`check` and `analyze` support `--diagnostics-format text|json`.
JSON diagnostics use schema version `1.0`, stable diagnostic codes, severity,
message, source path, and LSP-compatible zero-based ranges when available.
Parser, AST, semantic, IR, backend, substitution, WP, and CLI test suites.
GitHub Actions CI configuration.
`.editorconfig` and editor-neutral command-line usage documentation.
Not implemented
General proof calculus beyond the restricted rational Farkas/linear-VC
profile: nonlinear arithmetic, disjunctive/mixed Boolean reasoning, broad
integer arithmetic, and general Z3 proof extraction are not implemented.
Independent reconstruction of WP conditions from bound IR remains limited
to the documented linear profile; broader proof profiles remain `UNKNOWN`.
Full translation validation between typed IR and generated Python is not
implemented; the existing independent validator covers only its documented
bounded Python subset.
General calls inside function contracts and loop invariants remain
unsupported: the implemented subset requires a verified callee with one
unambiguous result-determining equality, and rejects effectful specification
calls and nested calls inside callee specifications. Mutually recursive ADT
groups, recursive function induction, and IR-bound ownership trace extraction and general ownership-state theorem
composition remain `UNKNOWN`. Scalar effectful calls can compose contracts
only when the effect metadata matches and every parameter/result is a
by-value Int/Bool scalar; this is not a general effect or heap-state logic.
Import resolution, interprocedural verification, and definite-assignment
analysis. Function calls are currently limited to module-local declared
functions and are statically type-checked.
Collection abstractions.
General constraint-based type inference; current inference is deliberately
bounded to initializer-based local inference and generic call/constructor
instantiation from arguments and expected result types.
Typed Python FFI, external resource contracts, and ownership transfer across
Python boundaries. Core Verity ownership operations are represented in
typed IR v0.3 and enforced by source analysis, independent IR dataflow
validation, and generated runtime ownership cells; external Python objects
remain outside that boundary.
Security/taint analysis, trust-boundary types, sanitizer/sink models,
information-flow analysis, and resource lifecycle analysis.
Language Server Protocol implementation, completion, hover,
go-to-definition, references, and editor integrations.
Formatter, debugger, package manager, standard library, and stable release
process.
General independent proof checking beyond the restricted exact-rational
Farkas/linear-VC profiles, and complete translation validation between
Verity IR and generated Python.
Important command semantics
A successful `verity check` means only that the file parses according to the
implemented grammar. It does not mean that the program is well-typed,
executable, verified, or secure.
A successful `verity analyze` means the implemented name-resolution and
static type checks passed. It does not mean that contracts were proved or that
security properties were established.
The JSON diagnostic format is editor-neutral output, not an LSP server.
Generated Python manifests intentionally remain `UNVERIFIED`. Runtime contract
checks are runtime checks, not formal proof evidence.
Current development gate
The M1 front-end acceptance gate is complete for the documented language
subset: typed immutable syntax nodes, typed-AST consumers, canonical
IDE-neutral tokenization, source-ordered module namespace diagnostics, and
positive/negative conformance coverage are implemented. The generic parser AST
remains an internal conversion boundary. CI validates Python 3.11, 3.12, and
3.13.
M2 — Advanced type system — is complete for the documented language
subset. Typed executable IR v0.3, independent body/type/ownership validation,
strict deterministic serialization, source lowering, and Python code
generation are wired to the default `verity ir` and `verity compile`
commands. The supported subset includes generic ADTs/functions, Option/Result,
exhaustive constructor matching, refinements, pure contracts, declared
effects, mutation, loops/invariants, and move/borrow/release operations.
Ownership analysis forks and joins match/conditional/loop states;
branch-dependent conditional moves carry validated ownership-phi nodes.
Generic function and constructor variables are alpha-renamed at call sites to
prevent capture between independently quantified declarations. Generated
Python remains explicitly `UNVERIFIED`; formal proof discharge belongs to M3.
The M2 exit gate is backed by 411 passing tests across Python 3.11, 3.12, and
3.13. Foreign Python resource ownership remains an explicit M5 boundary.
M3 is accepted for the restricted verification profiles documented in
the M3 acceptance reassessment.
The accepted profiles include independently reconstructed linear Int/Bool
proof obligations and exact Farkas certificates, restricted modular call
preconditions and result substitution, conjunctive ownership-trace evidence,
structural recursion over supported finite recursive ADTs, bounded generated
Python translation validation, and adversarial certificate/IR/runtime
mutation tests. Unsupported theories, call contexts, recursion measures,
ownership interactions and generated constructs remain UNKNOWN. M3 does not
claim arbitrary Python verification or one unified ownership-aware SMT state.
M4 is accepted for the documented restricted Security IR v1 and bounded
source frontend profile. The frontend recognizes invariant security types
(`Untrusted`, `Trusted`, `Sanitized`, `Secret`, `Capability`) and typed
security intrinsics. `verity security-audit --source` lowers supported .vpy
parameters, sinks, sanitizer/validator/declassification primitives, resource
and capability operations, plus if/while CFGs with implicit-flow tracking.
Transparent same-module one-parameter wrappers receive summaries only when
their implementation and security type signature exactly match a trusted
primitive. Reports bind source text and lowered Security IR hashes. Unsupported
constructs remain UNKNOWN; arbitrary Python, generated Python, native FFI,
project-wide imports, exception/alias/concurrency semantics and canonical
typed-IR proof binding are not claimed. See
the M4 security engine specification
and the M4 acceptance reassessment
for the accepted profile and post-M4 expansion backlog.
Longer-term language direction
AI-agent interoperability, Python ecosystem support for AI/ML and
cybersecurity, and a future native/freestanding path for systems and
operating-system development are captured in
AI-first and systems-language direction.
These are staged design goals, not current compiler capabilities.

M3 follow-up implementation: ownership_extractor.py reconstructs ownership
events from validated typed IR, including lexical scopes, match binders, and
top-level branch ownership-phi summaries for its supported profile.
evidence.py re-extracts non-null traces from hash-bound IR and checks them
against the independent transition kernel. recursive_v03.py enforces
pattern-bound structural descent for monomorphic recursive components over a
single finite recursive ADT family. translation_validation.py independently
compares supported generated-Python ASTs with an IR-derived reference AST.
Each component fails closed outside its documented subset.
Restricted recursive verification now uses a structural-induction rule: each recursive call must pass a pattern-bound recursive field from the same finite recursive ADT family. It supports monomorphic self- and mutually-recursive function components over mutually recursive ADTs. Generic recursion and non-ADT well-founded measures remain unsupported.

M5 — Python interoperability — remains OPEN. The bounded interop core
includes manifest-bound imports, scalar typed FFI, runtime boundary checks,
external pre/postconditions, opaque object/resource handles, callback and async
runtime APIs, dependency locks, exception normalization, and explicit
UNVERIFIED/UNKNOWN provenance. The package artifact workflow now resolves
current-platform wheels/sdists from a package index, records SHA-256 hashes,
verifies exact artifact inventories, and supports offline installation.
However, source-level object attributes/methods, closure syntax with static
lifetime analysis, source async/await and structured task typing, compiler-
inserted cleanup tied to ownership proofs, and source exception-to-Result
conversion remain unimplemented. Cross-platform artifact resolution, signed
provenance, and hermetic builds also remain open. The
M5 acceptance audit is the
authoritative gate; runtime APIs alone do not satisfy source/compiler features.
M6 — compiler and execution — remains OPEN. The content-addressed artifact
cache and source-map library are implemented. A new `verity run` command
compiles into a temporary directory, executes generated Python, invokes a
zero-argument `main()` entrypoint, and maps generated exceptions to source
locations where mappings exist. Full code generation, complete source mapping,
stable runtime diagnostics, dependency-aware incremental compilation,
reproducible/hermetic builds, validated optimization, and broader translation
validation remain unfinished. See
the M6 compiler/execution specification.
Recent development progress (2026-12-27)
Runtime error mapping (M6 slice)
`runtime_errors.py` now accepts both the historical list format and a
forward-compatible object format (`{"version": ..., "entries": [...]}`).
Optional `source_path` per entry supports future multi-file maps.
New convenience helper `format_exception_with_source_map` for CLI and tools.
`source_map_summary` provides a small diagnostic view for tooling.
`verity run` uses the improved helper. Mapping remains diagnostic only;
it does not constitute translation validation.
Next recommended slices
Source-level Object method/attribute syntax with manifest-declared
methods, typed IR lowering, and opaque-handle backend emission
(completes a major M5 acceptance gap).
Declared exception → Result mapping at the source level.
Expand source-map emission quality and add differential tests that
force exceptions at known source locations.
Minimal LSP server skeleton exposing the existing JSON diagnostics
and project-context discovery (M7 foundation).
M5 progress — source-level Object methods (2026-12-27)
Implemented
`Object`, `Resource`, and `Callback` are recognized as builtin interop
boundary types in the type system (`Object` has arity 1).
Nominal type arguments of `Object[T]` are accepted when `T` is declared in
an imported interop manifest's `objects` list.
Source-level method calls `handle.method(args)` on `Object[T]` receivers are
resolved against manifest-declared methods only (diagnostics V1081/V1082/V1083).
Effects of Object methods are propagated; pure contexts reject effectful methods.
Async Object methods are diagnosed (source async/await still not supported).
Regression tests: `tests/test_object_methods_semantic.py`.
Still open for full M5 exit
Typed IR v0.3 lowering and Python backend emission of Object method calls
as `PythonObjectHandle.call_method(...)` (currently external scalar FFI path
only; Object method calls type-check at source but do not yet lower to IR).
Source-level closures as Python callbacks with lifetime analysis.
Source async/await and structured tasks.
Compiler-inserted resource cleanup tied to ownership proofs.
Source-level declared exception → `Result` conversion syntax.
Runtime opaque handles, method restriction, and exception mapping in interop
contracts remain as previously implemented. External code is never verified.