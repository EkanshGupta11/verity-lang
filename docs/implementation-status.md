# Implementation Status

This page distinguishes implemented behavior from design intent.

## Implemented

- Project metadata and installable Python package layout.
- Indentation-sensitive parser for the initial language subset.
- Parser-independent AST nodes with source spans and token lexemes.
- Public `parse_ast` entry point for downstream semantic passes.
- Syntax diagnostics with filename, line, and column.
- CLI command: `verity check <file>`.
- Parser conformance tests for basic functions, contracts, bindings, invalid declarations, and tab indentation.
- GitHub Actions test workflow configuration.

## Not implemented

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

The immediate next gate is M2: implement symbol tables, name resolution, type checking, mutability enforcement, and return-path analysis over the source-located AST. The current AST intentionally preserves grammar structure; a typed semantic model will be introduced as a separate representation.