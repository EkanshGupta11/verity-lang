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
declarations or foreign calls. There is no Python object method dispatch,
async bridge, callback bridge, exception/effect translation, package resolver,
lockfile generator, sandbox, or proof of external behavior. These are later
M5 increments. No arbitrary Python module is considered verified.
