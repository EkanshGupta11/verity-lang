# Native platform lock bundles

Resolve separately on each supported OS, architecture and Python interpreter. This avoids evaluating foreign environment markers on the host. Use identical requirements inputs on each target and collect the resulting lock and artifact directory into a common bundle directory.

On each native target:

```bash
verity deps resolve requirements.txt --artifacts bundle/linux/artifacts -o bundle/linux/lock.json
```

Repeat on Windows and macOS with separate directories. After collecting the outputs:

```bash
verity deps bundle -o bundle/bundle.json \
  --profile linux=bundle/linux/artifacts,bundle/linux/lock.json \
  --profile windows=bundle/windows/artifacts,bundle/windows/lock.json
verity deps install-bundle bundle/bundle.json
```

Selection requires an exact match for the recorded interpreter, OS, architecture, marker environment fields and primary wheel tag. Each profile is resolved independently: the tool does not guarantee identical versions across profiles. Installation verifies the selected artifact inventory and hashes and uses pip offline with hash checking. Legacy locks without environment metadata cannot be bundled.

This is a native multi-target lock workflow, not a cross-platform resolver or signed supply-chain attestation. Source distributions may require build dependencies and non-hermetic build steps; the lock does not make those builds reproducible. Only install trusted packages. Bundle paths must remain under the bundle directory.
