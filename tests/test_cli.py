from __future__ import annotations

import json
import sys
from pathlib import Path

from verity.cli import main


def test_analyze_command_accepts_valid_source(tmp_path, monkeypatch, capsys) -> None:
    source = tmp_path / "valid.vpy"
    source.write_text(
        """module sample

fn increment(value: Int) -> Int:
    return value + 1
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "analyze", str(source)])

    assert main() == 0
    assert "ANALYSIS OK" in capsys.readouterr().out


def test_analyze_command_reports_semantic_errors(tmp_path, monkeypatch, capsys) -> None:
    source = tmp_path / "invalid.vpy"
    source.write_text(
        """module sample

fn broken(value: Int) -> Int:
    return missing
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "analyze", str(source)])

    assert main() == 1
    captured = capsys.readouterr()
    assert "V1001" in captured.err
    assert "ANALYSIS FAILED" in captured.out


def test_ir_command_prints_typed_ir(tmp_path, monkeypatch, capsys) -> None:
    source = tmp_path / "ir.vpy"
    source.write_text(
        """module sample

fn increment(value: Int) -> Int:
    return value + 1
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "ir", str(source)])

    assert main() == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "0.3-body"
    assert payload["bodies"][0]["function_id"] == 0


def test_ir_command_refuses_semantically_invalid_source(tmp_path, monkeypatch, capsys) -> None:
    source = tmp_path / "invalid.vpy"
    source.write_text(
        """module sample

fn broken() -> Int:
    return unknown
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "ir", str(source)])

    assert main() == 1
    assert "IR lowering failed" in capsys.readouterr().err


def test_compile_command_writes_python_manifest_and_source_map(
    tmp_path, monkeypatch, capsys
) -> None:
    source = tmp_path / "source.vpy"
    output = tmp_path / "build" / "source.py"
    source.write_text(
        """module sample

fn increment(value: Int) -> Int:
    requires value >= 0
    ensures result > value
    return value + 1
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["verity", "compile", str(source), "--output", str(output), "--source-map"],
    )

    assert main() == 0
    assert output.exists()
    manifest_path = output.with_suffix(".py.manifest.json")
    assert manifest_path.exists()
    assert output.with_suffix(".py.map.json").exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["source_file"] == str(source)
    assert manifest["source_sha256"]
    assert manifest["verification_status"] == "UNVERIFIED"
    assert "COMPILED" in capsys.readouterr().out

 
def test_analyze_json_diagnostics_are_editor_neutral(tmp_path, monkeypatch, capsys) -> None:
    source = tmp_path / "invalid.vpy"
    source.write_text(
        """module sample

fn broken(value: Int) -> Int:
    return missing
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys, "argv", ["verity", "analyze", str(source), "--diagnostics-format", "json"]
    )

    assert main() == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "1.0"
    assert payload["tool"] == "verity analyze"
    diagnostic = payload["diagnostics"][0]
    assert diagnostic["code"] == "V1001"
    assert diagnostic["severity"] == "error"
    assert diagnostic["range"]["start"]["line"] == 3
    assert diagnostic["range"]["start"]["character"] >= 0


def test_syntax_error_can_be_emitted_as_json(tmp_path, monkeypatch, capsys) -> None:
    source = tmp_path / "broken.vpy"
    source.write_text("module sample\nfn broken( -> Int:\n", encoding="utf-8")
    monkeypatch.setattr(
        sys, "argv", ["verity", "check", str(source), "--diagnostics-format", "json"]
    )

    assert main() == 1
    payload = json.loads(capsys.readouterr().out)
    diagnostic = payload["diagnostics"][0]
    assert diagnostic["code"] == "V0001"
    assert diagnostic["range"]["start"]["line"] == 1
    assert diagnostic["range"]["start"]["character"] >= 0
    assert diagnostic["range"]["end"]["character"] == (
        diagnostic["range"]["start"]["character"] + 1
    )


def test_analyze_reports_unverified_refinement_obligations(tmp_path, monkeypatch, capsys) -> None:
    source = tmp_path / "refined.vpy"
    source.write_text(
        """module refined

fn positive(value: Int where value > 0) -> Int:
    return value

fn caller() -> Int:
    return positive(5)
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "analyze", str(source)])

    assert main() == 0
    output = capsys.readouterr().out
    assert "REFINEMENT OBLIGATIONS: 1" in output
    assert "UNVERIFIED" in output


def test_analyze_json_serializes_refinement_obligations(tmp_path, monkeypatch, capsys) -> None:
    source = tmp_path / "refined.vpy"
    source.write_text(
        """module refined_json

fn positive(value: Int where value > 0) -> Int:
    return value

fn caller() -> Int:
    return positive(5)
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys, "argv", ["verity", "analyze", str(source), "--diagnostics-format", "json"]
    )

    assert main() == 0
    payload = json.loads(capsys.readouterr().out)
    obligation = payload["proof_obligations"][0]
    assert obligation["kind"] == "argument"
    assert obligation["predicate"] == "(value > 0)"
    assert obligation["value"] == "5"
    assert obligation["status"] == "UNVERIFIED"


def test_advanced_m2_example_analyzes_with_unverified_refinement_obligation(
    monkeypatch, capsys
) -> None:
    source = Path(__file__).parent.parent / "examples" / "advanced_types.vpy"
    monkeypatch.setattr(sys, "argv", ["verity", "analyze", str(source)])

    assert main() == 0
    output = capsys.readouterr().out
    assert "ANALYSIS OK" in output
    assert "REFINEMENT OBLIGATIONS: 1" in output


def test_advanced_m2_example_compiles_through_typed_ir_v03(
    monkeypatch, capsys, tmp_path
) -> None:
    source = Path(__file__).parent.parent / "examples" / "advanced_types.vpy"
    output = tmp_path / "advanced.py"
    monkeypatch.setattr(
        sys, "argv", ["verity", "compile", str(source), "--output", str(output)]
    )

    assert main() == 0
    assert output.exists()
    manifest = json.loads(
        output.with_suffix(".py.manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["backend"] == "typed-ir-v0.3"
    assert manifest["verification_status"] == "UNVERIFIED"
    assert "COMPILED" in capsys.readouterr().out


def test_hello_world_example_analyzes_compiles_and_executes(
    monkeypatch, capsys, tmp_path
) -> None:
    source = Path(__file__).parent.parent / "examples" / "hello_world.vpy"
    output = tmp_path / "hello_world.py"

    monkeypatch.setattr(sys, "argv", ["verity", "analyze", str(source)])
    assert main() == 0
    assert "ANALYSIS OK" in capsys.readouterr().out

    monkeypatch.setattr(
        sys, "argv", ["verity", "compile", str(source), "--output", str(output)]
    )
    assert main() == 0
    assert output.exists()
    import runpy

    namespace = runpy.run_path(str(output))
    assert namespace["hello"]() == "Hello, world!"
    manifest = json.loads(
        output.with_suffix(".py.manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["verification_status"] == "UNVERIFIED"


def test_calculator_example_analyzes_compiles_and_executes_without_final_newline(
    monkeypatch, capsys, tmp_path
) -> None:
    example = Path(__file__).parent.parent / "examples" / "calculator.vpy"
    source = tmp_path / "calculator.vpy"
    # Reproduce source generated by tools/editors that omit the final line ending.
    source.write_text(
        example.read_text(encoding="utf-8").rstrip("\r\n"), encoding="utf-8"
    )
    output = tmp_path / "calculator.py"

    monkeypatch.setattr(sys, "argv", ["verity", "analyze", str(source)])
    assert main() == 0
    assert "ANALYSIS OK" in capsys.readouterr().out

    monkeypatch.setattr(
        sys, "argv", ["verity", "compile", str(source), "--output", str(output)]
    )
    assert main() == 0
    assert "COMPILED" in capsys.readouterr().out

    import runpy

    namespace = runpy.run_path(str(output))
    assert namespace["square"](5) == 25
    assert namespace["sum_of_squares"](3, 4) == 25


def test_capabilities_command_emits_stable_machine_readable_profile(
    monkeypatch, capsys
) -> None:
    monkeypatch.setattr(sys, "argv", ["verity", "capabilities"])

    assert main() == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == "verity-capabilities"
    assert payload["schema_version"] == "1.0"
    assert payload["targets"]["hosted_python"]["verification_status"] == "UNVERIFIED"
    assert payload["targets"]["freestanding"]["status"] == "not_implemented"
    assert payload["verification"]["independent_proof_checker"] == "ir_bound_linear_straight_line_with_assertion_branches"
    assert payload["verification"]["python_translation_validation"] == "straight_line_bindings_assignments_assertions"
    assert payload["verification"]["m4_security_engine"] == "security_ir_v1_with_bounded_source_frontend_and_cfg"
    assert payload["commands"]["analyze"] == "implemented"
    assert payload["commands"]["validate-python"] == "implemented_limited_straight_line_profile"
    assert payload["commands"]["project"] == "not_implemented"
    assert payload["python_interop"]["source_import_resolution"] == "manifest_bound"
    assert payload["python_interop"]["typed_foreign_call_analysis"] == "implemented"
    assert payload["python_interop"]["typed_ir_codegen"] == "implemented_scalar_ffi_profile"
    assert payload["python_interop"]["compile_cli_manifest_binding"] == "implemented"
    assert payload["python_interop"]["external_call_verification"] == "always_unknown"
    assert payload["python_interop"]["external_python_code_verified"] is False



def test_validate_python_command_reports_supported_translation_profile(
    monkeypatch, capsys, tmp_path
) -> None:
    source = tmp_path / "identity.vpy"
    source.write_text(
        "module validate_translation\n\n"
        "fn increment(value: Int) -> Int:\n"
        "    var current: Int = value\n"
        "    current = current + 1\n"
        "    assert current >= 1\n"
        "    return current\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "validate-python", str(source), "--format", "json"])

    assert main() == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "1.0"
    assert payload["tool"] == "verity validate-python"
    assert payload["status"] == "CHECKED"
    assert payload["checked_functions"] == ["increment"]



def test_analyze_command_accepts_declared_python_import_manifest(
    tmp_path, monkeypatch, capsys
) -> None:
    import types

    module = types.ModuleType("cli_python_fixture")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "cli_python_fixture", module)
    source = tmp_path / "interop.vpy"
    source.write_text(
        """module sample
import cli_python_fixture as py

fn calculate() -> Int:
    return py.add(20, 22)
""",
        encoding="utf-8",
    )
    manifest = tmp_path / "cli_python_fixture.verity.json"
    manifest.write_text(json.dumps({
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "cli_python_fixture",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "add",
            "parameters": [
                {"name": "left", "type": "Int"},
                {"name": "right", "type": "Int"},
            ],
            "returns": "Int",
            "effect": "pure",
        }],
    }), encoding="utf-8")
    monkeypatch.setattr(
        sys, "argv",
        ["verity", "analyze", str(source), "--interop-manifest", f"py={manifest}"],
    )

    assert main() == 0
    assert "ANALYSIS OK" in capsys.readouterr().out


def test_analyze_command_rejects_malformed_interop_manifest_binding(
    tmp_path, monkeypatch, capsys
) -> None:
    source = tmp_path / "interop.vpy"
    source.write_text(
        "module sample\nimport cli_python_fixture as py\n\n"
        "fn calculate() -> Int:\n    return 1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys, "argv",
        ["verity", "analyze", str(source), "--interop-manifest", "missing-separator"],
    )
    assert main() == 1
    assert "ALIAS=PATH" in capsys.readouterr().err



def test_compile_command_emits_manifest_backed_foreign_call_metadata(
    tmp_path, monkeypatch, capsys
) -> None:
    import types

    module = types.ModuleType("cli_compile_python_fixture")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "cli_compile_python_fixture", module)
    source = tmp_path / "interop_compile.vpy"
    source.write_text(
        """module cli_interop_compile
import cli_compile_python_fixture as py

fn calculate() -> Int:
    return py.add(20, 22)
""",
        encoding="utf-8",
    )
    manifest = tmp_path / "cli_compile_python_fixture.verity.json"
    manifest.write_text(json.dumps({
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "cli_compile_python_fixture",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "add",
            "parameters": [
                {"name": "left", "type": "Int"},
                {"name": "right", "type": "Int"},
            ],
            "returns": "Int",
            "effect": "pure",
        }],
    }), encoding="utf-8")
    output = tmp_path / "generated_interop.py"
    monkeypatch.setattr(
        sys, "argv",
        [
            "verity", "compile", str(source), "-o", str(output),
            "--interop-manifest", f"py={manifest}",
        ],
    )

    assert main() == 0
    capsys.readouterr()
    generated_code = output.read_text(encoding="utf-8")
    assert "__verity_external_bindings['py'].call('add', 20, 22)" in generated_code
    artifact_manifest = json.loads(
        output.with_suffix(".py.manifest.json").read_text(encoding="utf-8")
    )
    assert artifact_manifest["verification_status"] == "UNVERIFIED"
    assert artifact_manifest["external_contracts"][0]["trust"] == "unverified_dependency"
    assert artifact_manifest["external_contracts"][0]["verification_status"] == "UNVERIFIED"


def test_compile_command_reuses_integrity_checked_build_cache(
    tmp_path, monkeypatch, capsys
) -> None:
    source = tmp_path / "cached.vpy"
    output = tmp_path / "cached.py"
    cache = tmp_path / ".verity-cache"
    source.write_text(
        "module cached\n\nfn answer() -> Int:\n    return 42\n",
        encoding="utf-8",
    )
    command = [
        "verity", "compile", str(source), "--output", str(output),
        "--cache-dir", str(cache), "--source-map",
    ]
    monkeypatch.setattr(sys, "argv", command)
    assert main() == 0
    first = capsys.readouterr().out
    assert "CACHE STORE" in first
    generated = output.read_text(encoding="utf-8")
    monkeypatch.setattr(sys, "argv", command)
    assert main() == 0
    second = capsys.readouterr().out
    assert "CACHE HIT" in second
    assert output.read_text(encoding="utf-8") == generated
    source.write_text(
        "module cached\n\nfn answer() -> Int:\n    return 43\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", command)
    assert main() == 0
    assert "CACHE STORE" in capsys.readouterr().out


def test_run_command_compiles_and_invokes_main_entrypoint(
    tmp_path, monkeypatch, capsys
) -> None:
    source = tmp_path / "entrypoint.vpy"
    source.write_text(
        "module entrypoint\n\nfn main() -> Int:\n    return 42\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "run", str(source)])

    assert main() == 42
    assert "COMPILED" in capsys.readouterr().out


def test_run_command_rejects_unimplemented_entrypoint_arguments(
    tmp_path, monkeypatch, capsys
) -> None:
    source = tmp_path / "entrypoint_args.vpy"
    source.write_text(
        "module entrypoint_args\n\n"
        "fn main() -> Int:\n    return 7\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "run", str(source), "--", "hello"])

    assert main() == 2
    assert "arguments are not yet supported" in capsys.readouterr().err



def test_compile_cache_rejects_duplicate_manifest_aliases_before_cache_lookup(
    tmp_path, monkeypatch, capsys
) -> None:
    source = tmp_path / "cached_interop.vpy"
    source.write_text(
        "module cached_interop\\n\\nfn answer() -> Int:\\n    return 42\\n",
        encoding="utf-8",
    )
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    first.write_text("{}", encoding="utf-8")
    second.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        sys, "argv",
        [
            "verity", "compile", str(source), "-o", str(tmp_path / "out.py"),
            "--cache-dir", str(tmp_path / "cache"),
            "--interop-manifest", f"py={first}",
            "--interop-manifest", f"py={second}",
        ],
    )
    assert main() == 1
    assert "duplicate interop manifest alias" in capsys.readouterr().err


def test_compile_cache_reports_missing_manifest_without_traceback(
    tmp_path, monkeypatch, capsys
) -> None:
    source = tmp_path / "cached_interop.vpy"
    source.write_text(
        "module cached_interop\\n\\nfn answer() -> Int:\\n    return 42\\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys, "argv",
        [
            "verity", "compile", str(source), "-o", str(tmp_path / "out.py"),
            "--cache-dir", str(tmp_path / "cache"),
            "--interop-manifest", f"py={tmp_path / 'missing.json'}",
        ],
    )
    assert main() == 1
    captured = capsys.readouterr()
    assert "could not read interop manifest" in captured.err
    assert "Traceback" not in captured.err



def test_run_command_maps_generated_runtime_failure_to_vpy_source(
    tmp_path, monkeypatch, capsys
) -> None:
    source = tmp_path / "runtime_failure.vpy"
    source.write_text(
        "module runtime_failure\\n\\nfn main() -> Int:\\n    return 1 // 0\\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "run", str(source)])

    assert main() == 1
    captured = capsys.readouterr()
    assert "ZeroDivisionError" in captured.err
    assert f"{source}:4:" in captured.err
    assert "generated line" in captured.err
