# Implementation Status

This page distinguishes implemented behavior from design intent.

## Implemented

- Project metadata and installable Python package layout.
- Indentation-sensitive parser for the initial language subset.
- Syntax diagnostics with filename, line, and column.
- CLI command: `verity check <file>`.
- Parser conformance tests for basic functions, contracts, bindings, invalid declarations, and tab indentation.
- GitHub Actions test workflow configuration.

## Not implemented

- AST-to-typed-AST semantic analysis.
- Name resolution and static type checking.
- Mutability enforcement.
- Intermediate representation.
- Python code generation.
- Contract purity checking.
- Verification-condition generation.
- SMT integration or proof certificates.
- Security/taint analysis.
- Python FFI.

A successful `verity check` means only that the file parses according to the implemented grammar. It does not mean that the program is well-typed, executable, verified, or secure.

## Current development gate

The immediate next gate is M1: harden the lexer/parser, add complete syntax conformance tests, and stabilize the source-located AST representation before implementing static semantics.