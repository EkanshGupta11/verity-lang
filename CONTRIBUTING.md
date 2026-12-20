# Contributing to Verity

Verity is an experimental programming-language project. Contributions should prioritize semantic clarity and reproducible evidence over feature count.

## Before implementation

For a language feature, first update:
1. the normative language specification;
2. the EBNF grammar, if syntax changes;
3. the semantic and verification rules;
4. conformance examples and negative tests.

## Engineering requirements

- Keep parsing, semantic analysis, verification, and code generation separate.
- Preserve source locations through every compiler stage.
- Reject unsupported constructs explicitly.
- Never treat solver `unknown`, timeout, or errors as proof success.
- Do not describe tests or static-analysis findings as formal proofs.
- Document trusted assumptions at Python FFI boundaries.
- Add regression tests for every bug fix.

## Development setup

The implementation environment and commands will be documented when the first executable compiler milestone lands.

## Changes

Keep changes focused and explain:
- the specification rule being implemented;
- the supported subset;
- the tests added;
- known limitations and assumptions.