# M5 compiler implementation: local validation handoff

This is the reproducible local test handoff for M5. It distinguishes the current baseline from pending compiler features. A passing baseline does not mean objects, closures, async/await, automatic cleanup, or source-level exception-to-Result lowering are complete.

## 1. Clone and create an isolated environment

PowerShell:

~~~powershell
git clone https://github.com/EkanshGupta11/verity-lang.git
Set-Location verity-lang
git switch main
git pull --ff-only
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev,verification]"
~~~

If activation is blocked:

~~~powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev,verification]"
~~~

WSL/Linux:

~~~bash
git clone https://github.com/EkanshGupta11/verity-lang.git
cd verity-lang
git switch main
git pull --ff-only
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev,verification]"
~~~

## 2. Record the exact checkout

~~~bash
git status --short --branch
git rev-parse HEAD
python --version
python -m pip --version
verity --version
~~~

The working tree should be clean. Do not test a different branch or an old editable installation.

## 3. Baseline regression suite

~~~bash
python -m pytest -q
python -m ruff check .
~~~

Compiler pipeline smoke tests:

~~~bash
verity check examples/hello_world.vpy
verity analyze examples/hello_world.vpy
verity ir examples/hello_world.vpy
verity compile examples/hello_world.vpy -o build/hello_world.py --source-map
python -c "import runpy; ns=runpy.run_path('build/hello_world.py'); assert ns['hello']() == 'Hello, world!'"
verity analyze examples/advanced_types.vpy
verity ir examples/advanced_types.vpy
verity compile examples/advanced_types.vpy -o build/advanced_types.py --source-map
verity verify examples/arithmetic.vpy
~~~

UNKNOWN is not VERIFIED. Whether UNKNOWN is acceptable depends on the proof profile expected by the test.

## 4. Focused M5 regression suites

~~~bash
python -m pytest -q tests/test_interop.py
python -m pytest -q tests/test_parser.py tests/test_ast.py
python -m pytest -q tests/test_semantic.py
python -m pytest -q tests/test_ir_v03_body.py
python -m pytest -q tests/test_backend_v03.py
~~~

If any named test module is absent, list the actual test modules:

~~~bash
python -c "from pathlib import Path; print('\\n'.join(str(p) for p in sorted(Path('tests').glob('test_*.py'))))"
~~~

## 5. End-to-end acceptance requirements for pending compiler work

These are acceptance requirements, not claims that the current branch already passes them. Each feature must be exercised from a .vpy file through the CLI, not merely through a Python runtime helper.

### Objects and methods
- Parse and type-check nominal object declarations with typed fields and methods.
- Accept valid field reads/writes and method calls; reject unknown members, wrong receiver types, wrong arity, and incompatible argument/return types.
- Compile to executable Python and assert observable behavior.
- Represent member access in typed IR and validate it before code generation.

### Closures and callback lifetimes
- Compile a closure capturing an immutable local and pass it to a Python callback contract.
- Reject callbacks that outlive borrowed or stack-scoped captures.
- Test mutable and consumed captures separately.
- Execute generated callbacks and assert result and lifetime behavior.

### Async and structured tasks
- Compile async declarations, await, and task scopes from source.
- Reject awaiting non-task values, escaping child tasks, and returning with unjoined owned child tasks.
- Test success, exception, cancellation, and parent-scope exit.
- Execute generated code with asyncio and assert deterministic completion/cancellation.

### Automatic resource cleanup
- Test cleanup on normal return, early return, exception, and nested scopes.
- Prove moved/closed resources cannot be used afterwards.
- Assert exactly-once cleanup, including when cleanup itself raises.
- Ensure cleanup is inserted by compiler lowering.

### Declared Python exceptions to Result
- Declare Python exception-to-error-code mappings in source/FFI metadata.
- Compile calls to typed Result[T, E].
- Convert only declared exception classes; propagate undeclared exceptions unchanged.
- Test subclasses, invalid boundary values, and async calls.

## 6. Return the results

Please send back:
1. Complete output of git rev-parse HEAD.
2. Python version and operating system/shell.
3. Full output of python -m pytest -q.
4. Full output of python -m ruff check .
5. Any focused failure output, including the first traceback and failing test name.

Do not paste secrets, access tokens, or private environment variables. If the baseline fails, stop before unrelated changes; the failure is the starting point for a reproducible fix.