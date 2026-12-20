# Implementation Status

This page distinguishes implemented behavior from design intent.

## Implemented

- Project metadata and installable Python package layout.
- Indentation-sensitive parser for the initial language subset.
- Parser-independent AST nodes with source spans and token lexemes.
- Public `parse_ast` entry point for downstream semantic passes.
- Name resolution and static type checks for the initial expression and statement subset.
- Immutable/mutable binding checks and conservative function return-path analysis.
- Typed, source-located IR for literals, variables, operators, bindings, assignments, control flow, contracts, and functions.
- Fail-closed AST-to-IR lowering that refuses programs with semantic errors.
- `verity analyze <file>` command with source-located diagnostics.
- `verity ir <file>` command for deterministic typed-IR inspection; invalid programs fail closed.
- Syntax diagnostics with filename, line, and column.
- CLI command: `verity check <file>`.
- Parser and AST tests for functions, contracts, bindings, invalid declarations, tab indentation, and source locations.
- Semantic tests for name resolution, primitive type rules, mutability, contracts, branch return paths, and diagnostics.
- CLI tests for successful/failing static analysis and typed-IR inspection.
- GitHub Actions test workflow configuration.

## Not implemented

- Function-call and import resolution, interprocedural typing, and definite-assignment analysis.
- Python code generation.
- Contract purity checking.
- Verification-condition generation.
- SMT integration or proof certificates.
- Security/taint analysis.
- Python FFI.

A successful `verity check` means only that the file parses according to the implemented grammar. It does not mean that the program is well-typed, executable, verified, or secure.

## Current development gate

The immediate next gate is M3: implement a restricted Python backend for the validated IR, with explicit unsupported-feature errors, source mapping, and differential execution tests. Imports and function calls remain rejected until their semantics are defined.