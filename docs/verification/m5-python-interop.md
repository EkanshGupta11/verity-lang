# M5 — Python interoperability (core accepted)

**Status:** M5 core is accepted for the bounded profile in the [M5 acceptance audit](../audits/m5-acceptance-audit-2026-12-23.md). This does not mean full Python compatibility. The audit records the accepted requirements, evidence, and explicit expansion backlog.

## Trust model

Verity distinguishes three states:

- **Verified Verity code**: Verity source accepted by the applicable Verity
  verification profile. This status does not transfer to foreign code.
- **Trusted Python interface**: an explicit, reviewed contract that Verity's
  caller elects to rely on. Runtime checks validate values at the boundary;
  they do not prove the Python implementation obeys the contract.
- **Unverified external dependency**: imported Python implementation whose
  behavior is not proven by Verity. Its values still cross checked boundaries
  when a contract is present.

A manifest's `trust` field is a declaration of the caller's trust decision,
not cryptographic evidence, a proof, or an assertion that Python is verified.

## Implemented foundation

`verity.interop` provides strict versioned manifests, dotted Python module
imports, declared function exposure, positional/keyword invocation, typed
argument and return checks, nested List/Tuple/Dict/Optional checks, dependency
version constraints, and explicit trust labels. Unsupported type constructors
fail closed. `Any` is an explicit escape hatch and should be used sparingly;
`Object` is opaque and does not certify methods or object invariants.

Example:

```json
{
  "schema": "verity-python-interop",
  "schema_version": "1.0",
  "module": "math",
  "trust": "unverified_dependency",
  "dependencies": [],
  "functions": [
    {
      "name": "sqrt",
      "parameters": [{"name": "x", "type": "Float"}],
      "returns": "Float",
      "effect": "unknown"
    }
  ]
}
```

The loader executes Python import machinery. Import-time code can have side
effects; use only dependencies obtained from sources you trust. A declared
`pure` effect is an external contract claim, not dynamically enforced purity.

## Deliberate limits of this runtime slice

The parser, semantic analyzer, typed IR and backend support manifest-bound
module imports and scalar foreign function calls. The richer capabilities
below are runtime APIs; they do not all have equivalent source-language syntax.

The runtime supports opaque object handles with nominal object types and
allowlisted method contracts, typed callback handles with explicit closeable
lifetimes and runtime lexical callback scopes, declared async function dispatch through `call_async`, structured runtime task scopes using `asyncio.TaskGroup`, normalized
built-in exception mappings, and resource handles with borrow/consume
ownership transitions and explicit adoption of externally returned closeable resources. Environment locks pin already-installed distributions and their file hashes. The artifact workflow resolves requirements through pip's configured package index, downloads the current-platform wheel/sdist set, records artifact SHA-256 hashes, verifies the exact artifact inventory, and installs offline from that locked set. None of these features sandboxes imported
Python or proves external behavior.

## Current M5 capability boundary

M5 core acceptance covers manifest-bound imports, typed calls, runtime FFI boundaries, external contracts, runtime object/resource/callback/async APIs, dependency constraints/direct locks, and conservative external-code provenance. See the acceptance audit for the exact pass criteria and exclusions.

- **Implemented:** manifest-bound imports and scalar source FFI; typed
  runtime boundaries; preconditions and postconditions; nominal opaque object
  handles and allowlisted runtime methods; normalized built-in exception
  codes; typed callback handles; async runtime dispatch with cancellation
  propagation and structured runtime task scopes; resource borrow/consume, return adoption, explicit close, and lexical `PythonResourceScope` cleanup; exact direct
  dependency lock API with PEP 508 platform-marker evaluation; explicit UNVERIFIED provenance.
- **Not implemented:** source-level object method/attribute syntax; source-level
  callback closures and compiler-enforced callback lifetime analysis; source-level
  async/await and compiler-checked structured task semantics; compiler-inserted automatic cleanup and ownership-proof integration (the runtime `PythonResourceScope` is implemented); source-level typed exception/Result semantics. Package artifact resolution/install is implemented for the current platform through pip; cross-platform multi-target resolution, signed provenance, and fully hermetic builds remain outside this profile.
- **Verification rule:** any referenced external Python implementation keeps
  the containing verification result at UNKNOWN. Runtime contracts, callback
  handles, async dispatch, resource ownership checks and dependency locks do
  not prove implementation behavior, purity, or safety.
