# Verity Architecture

## 1. Pipeline

```text
.vpy source
   |
   v
Lexer / indentation processor
   |
   v
Parser --------------------> source-located AST
   |
   v
Name and type analysis ----> typed AST
   |
   v
IR lowering ---------------> typed control-flow IR
   |                              |
   |                              v
   |                        Verification-condition generator
   |                              |
   |                              v
   |                        SMT solver / proof checker
   |                              |
   |                              v
   |                        Verification report
   v
Python code generator
   |
   v
Generated Python + source map + build manifest
```

Verification and code generation consume the same typed IR. A successful verification run does not establish correctness of the Python translation until translation validation or a verified backend is implemented.

## 2. Front end

The front end is responsible for:
- deterministic tokenization and indentation handling;
- parsing according to the versioned grammar;
- source spans on all syntax nodes;
- symbol resolution and duplicate-name detection;
- static type checking;
- mutability checking.

No solver calls belong in the parser.

## 3. Intermediate representation

The IR is the semantic boundary between front-end language constructs and later analyses. The initial IR should represent:
- typed constants and variables;
- arithmetic and boolean operations;
- assignments;
- conditional control flow;
- loops with attached invariants;
- returns;
- function preconditions and postconditions.

IR nodes must preserve source locations. The IR must not silently erase contracts before verification has consumed them.

## 4. Current typed IR

The current IR schema is v0.2, defined in `src/verity/ir.py` and lowered by `src/verity/ir_lowering.py`. It represents primitive literals, symbol-resolved variables, a distinct postcondition-result expression, typed unary/binary operations, local bindings, assignments, assertions, returns, conditionals, loops, contracts, parameters, and functions. Each node preserves a source span. Every parameter and declaration receives a deterministic module-local `SymbolId`; references and assignments target that identity rather than a source spelling. Lowering first runs static analysis and refuses programs with diagnostics. Imports and function calls are intentionally unsupported at this stage.

## 5. Verification subsystem

The normative initial proof fragment is specified in `docs/specification/verification-model-v0.1.md`. It defines expression definedness, weakest-precondition rules, loop-invariant obligations, solver verdicts, and the distinction between source-level proof and executable assurance. The verifier now has an independent structural validation pass in `verity.verification.ir_validation`: it rejects unsupported schema versions, duplicate identities, invisible references, scope escapes, inconsistent binding metadata, immutable assignment targets, invalid node types, misplaced `result` expressions, and malformed source spans. This pass treats typed IR as an untrusted input boundary; it is not a proof of program correctness.

IR v0.2 supplies the identities required for capture-free substitution. The next verifier stage is identity-based substitution and definedness-aware weakest-precondition generation. Solver integration remains deferred until the generated obligations have independent tests.

The solver adapter must distinguish:
- satisfiable counterexample queries;
- unsatisfiable proof queries;
- solver timeout or unknown;
- unsupported theory or encoding errors.

Solver errors and unsupported constructs must never be interpreted as successful proofs.

## 6. Security analysis

Security analysis is a separate pass over typed IR and explicit boundary specifications. It may include taint propagation, effect checking, resource-state analysis, and domain-specific contracts. Each analysis must define its source labels, propagation rules, sinks, sanitizers, and assumptions.

## 7. Back end

The first backend emits Python source, source maps, and a build manifest. Contracts and loop invariants become explicit runtime checks, not formal proofs. The manifest records `UNVERIFIED`. The backend must reject unsupported IR rather than emit placeholders or silently weaken semantics. Generated artifacts should include:
- generated Python;
- source mapping;
- compiler version;
- specification version;
- dependency and external-interface manifest;
- verification report, when requested.

## 8. Trusted computing base

The initial TCB includes the parser, type checker, IR lowering, VC generator, solver integration, code generator, CPython, and trusted interface specifications. A small independent proof checker and translation validation are long-term goals, not current guarantees.

## 9. Package boundaries

Suggested implementation packages:
- `verity.frontend`: lexer, parser, AST, diagnostics;
- `verity.semantics`: symbols, types, type checker;
- `verity.ir` and `verity.ir_lowering`: typed IR and lowering;
- `verity.verify`: VC generation, solver adapter, reports;
- `verity.backend`: Python code generation;
- `verity.cli`: command-line interface.

The package structure may evolve, but these responsibility boundaries should remain explicit.
