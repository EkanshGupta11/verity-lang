# Implementation Status

This page distinguishes implemented behavior from design intent.

## Implemented

- Project metadata and installable Python package layout.
- Indentation-sensitive parser for the initial language subset.
- Parser-independent AST nodes with source spans and token lexemes.
- Public `parse_ast` entry point for downstream semantic passes.
- Name resolution and static type checks for the initial expression and statement subset.
- Immutable/mutable binding checks and conservative function return-path analysis.
- Typed, source-located IR schema v0.2 for literals, symbol-resolved variables, a distinct postcondition-result node, operators, bindings, assignments, control flow, contracts, and functions.
- Deterministic module-local `SymbolId` allocation for parameters and local declarations; variable references and assignments target identities rather than names.
- Python code generation keyed by symbol identity, preserving lexical shadowing in generated code.
- Generated Python includes runtime contract, assertion, and loop-invariant checks; manifests remain explicitly `UNVERIFIED`.
- Backend structural validation for duplicate/unknown symbol identities, inconsistent symbol metadata, immutable assignment targets, and unsupported IR schema versions.
- Verifier-side IR validation that independently checks schema version, unique module identities, visible references, lexical scope, declaration metadata, mutability, expression/statement types, postcondition-result placement, source spans, unreachable statements, and guaranteed return paths.
- Simultaneous capture-free expression substitution keyed by SymbolId, with a separate postcondition-result substitution channel and strict replacement type checks.
- Initial definedness-aware weakest-precondition generator for returns, assignments, initialized declarations, assertions, conditionals, and loops with invariants.
- Source-located verification conditions for function contracts, precondition definedness, loop-guard definedness, invariant preservation, and loop exit.
- Explicit non-zero predicates for floor division and modulo; missing loop invariants, string-theory use, and returns inside loops are marked incomplete rather than treated as verified.
- Fail-closed AST-to-IR lowering that refuses programs with semantic errors.
- `verity analyze <file>` command with source-located diagnostics.
- `verity ir <file>` command for deterministic typed-IR inspection; invalid programs fail closed.
- `verity compile <file> -o <path>` command for Python output, manifest, and optional source map.
- Syntax diagnostics with filename, line, and column.
- CLI command: `verity check <file>`.
- Parser and AST tests for functions, contracts, bindings, invalid declarations, tab indentation, and source locations.
- Semantic tests for name resolution, primitive type rules, mutability, contracts, branch return paths, and diagnostics.
- CLI tests for successful/failing static analysis and typed-IR inspection.
- GitHub Actions test workflow configuration.

## Not implemented

- Capture-free substitution over `SymbolId` identities.
- SMT integration, proof certificates, and counterexample extraction.
- CLI verification/reporting command.
- Function-call and import resolution, interprocedural typing, and definite-assignment analysis.
- Contract purity checking.
- SMT integration or proof certificates.
- Security/taint analysis.
- Python FFI.

A successful `verity check` means only that the file parses according to the implemented grammar. It does not mean that the program is well-typed, executable, verified, or secure.

## Current development gate

The immediate M4 gate is independent testing of the generated formulas, control-flow completeness checks, then a restricted SMT adapter. WP generation only constructs obligations: there is no solver, proof verdict, or executable assurance, and a complete WP result is not a proof. Imports and function calls remain rejected until their semantics are defined.
