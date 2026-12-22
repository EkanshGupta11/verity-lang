# M5 — Python interoperability (foundation)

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

## Deliberate limits of this first slice

This is the M5 runtime/manifest foundation, not complete language-level
interop. The current parser and typed IR do not yet represent import
declarations or foreign calls. There is no source-level Python object method syntax, async bridge, callback
bridge, package resolver/installer, sandbox, or proof of external behavior.
Runtime opaque handles preserve Python object identity and can be passed back to
explicitly contracted functions. Manifests can additionally declare nominal
object types and allowlisted method contracts; the runtime exposes those through
`handle.call_method(...)`, not arbitrary attribute forwarding. Manifest-declared built-in exception mappings
can normalize selected failures to stable error codes, and the runtime API can
create/enforce exact direct-dependency lockfiles. The lock format does not yet
capture transitive dependencies, artifact hashes, or platform markers. These
are bounded interoperability capabilities, not a claim that arbitrary Python
modules are verified.


## Current M5 capability boundary

- **Implemented:** manifest-bound imports and scalar source FFI; checked runtime
  boundaries for nested values and opaque object handles; runtime preconditions
  and postconditions; stable exception-code mappings for built-in exception
  classes; exact direct-dependency lockfile API; explicit UNVERIFIED provenance.
- **Not implemented:** source-level object methods/attribute access, callback
  registration and lifetime rules, async/cancellation semantics, resource
  transfer/close protocols, package installation/resolution, transitive
  lockfiles and artifact hashes, and a fully integrated source-level typed
  error/Result model.
- **Verification rule:** any referenced external Python implementation keeps
  the containing verification result at UNKNOWN. Runtime contracts, callback handles, async dispatch and dependency locks do
  not prove implementation behavior, purity, or safety.
