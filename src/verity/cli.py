"""Command-line entry point for the Verity prototype."""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import sys
import tempfile
from pathlib import Path

from verity import __version__
from verity.backend import (
    CodegenError,
    GeneratedPython,
    SourceMapEntry,
    generate_python,
    source_map_json,
)
from verity.backend_v03 import CodegenV03Error, generate_python_v03
from verity.frontend.ast import ASTNode, SourceSpan, expression_label
from verity.frontend.parser import VeritySyntaxError, parse_ast
from verity.frontend.semantic import analyze_ast
from verity.ir import format_ir
from verity.ir_lowering import IRLoweringError, lower_ast
from verity.ir_v03_body import serialize_body_module_v03
from verity.ir_v03_lowering import IRV03LoweringError, lower_ast_v03
from verity.runtime_errors import format_mapped_traceback, load_source_map
from verity.security import SecurityIRError, analyze_security_ir
from verity.security_lowering import analyze_source_security
from verity.verification.evidence import serialize_evidence_envelope
from verity.verification.smt import (
    SolverUnavailableError,
    verify_body_module_v03,
    verify_module,
)
from verity.verification.translation_validation import validate_generated_python_v03


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verity",
        description="Verity language compiler and static-analysis prototype.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    capabilities = subparsers.add_parser(
        "capabilities",
        help="emit the implemented language, target, and verification capability profile",
    )
    capabilities.add_argument("--format", choices=("json", "text"), default="json")

    check = subparsers.add_parser(
        "check",
        help="parse a .vpy file (syntax only; no type checking or proofs yet)",
    )
    check.add_argument("file", help="path to a Verity source file")
    check.add_argument("--diagnostics-format", choices=("text", "json"), default="text")

    analyze = subparsers.add_parser("analyze", help="run name resolution and static type checks")
    analyze.add_argument("file", help="path to a Verity source file")
    analyze.add_argument("--diagnostics-format", choices=("text", "json"), default="text")
    analyze.add_argument(
        "--interop-manifest",
        action="append",
        default=[],
        metavar="ALIAS=PATH",
        help="bind a Python import alias to its explicit Verity interop JSON manifest",
    )

    ir = subparsers.add_parser("ir", help="lower a valid source file and print its typed IR")
    ir.add_argument("file", help="path to a Verity source file")
    ir.add_argument("--ir-version", choices=("0.2", "0.3"), default="0.3")
    ir.add_argument(
        "--interop-manifest", action="append", default=[], metavar="ALIAS=PATH",
        help="bind a Python import alias to its explicit Verity interop JSON manifest",
    )

    compile_command = subparsers.add_parser("compile", help="compile validated IR to Python source")
    compile_command.add_argument("file", help="path to a Verity source file")
    compile_command.add_argument("-o", "--output", required=True, help="generated .py output path")
    compile_command.add_argument("--source-map", action="store_true", help="write a JSON source map")
    compile_command.add_argument("--cache-dir", help="enable content-addressed compiler artifact caching")
    compile_command.add_argument("--ir-version", choices=("0.2", "0.3"), default="0.3")
    compile_command.add_argument(
        "--interop-manifest", action="append", default=[], metavar="ALIAS=PATH",
        help="bind a Python import alias to its explicit Verity interop JSON manifest",
    )

    run_command = subparsers.add_parser(
        "run", help="compile and execute a .vpy module, mapping runtime tracebacks to source"
    )
    run_command.add_argument("file", help="path to a Verity source file")
    run_command.add_argument("--cache-dir", help="optional content-addressed compiler cache")
    run_command.add_argument("--ir-version", choices=("0.2", "0.3"), default="0.3")
    run_command.add_argument(
        "--interop-manifest", action="append", default=[], metavar="ALIAS=PATH",
        help="bind a Python import alias to its explicit Verity interop JSON manifest",
    )
    run_command.add_argument("program_args", nargs=argparse.REMAINDER,
                             help="arguments passed to the generated main function")

    verify = subparsers.add_parser(
        "verify",
        help="verify the supported Int/Bool proof profile using Z3",
    )
    verify.add_argument("file", help="path to a Verity source file")
    verify.add_argument("--ir-version", choices=("0.2", "0.3"), default="0.3")
    verify.add_argument("--timeout-ms", type=int, default=5_000)
    verify.add_argument("--diagnostics-format", choices=("text", "json"), default="text")
    verify.add_argument(
        "--interop-manifest", action="append", default=[], metavar="ALIAS=PATH",
        help="bind a Python import alias to its explicit Verity interop JSON manifest",
    )
    verify.add_argument(
        "--evidence",
        help="write a hash-bound v0.3 evidence envelope with restricted independent proof checks",
    )

    validate_python = subparsers.add_parser(
        "validate-python",
        help="independently validate the supported generated-Python translation subset",
    )
    validate_python.add_argument("file", help="path to a Verity source file")
    validate_python.add_argument("--format", choices=("text", "json"), default="text")

    dependencies = subparsers.add_parser(
        "deps", help="manage reproducible Python interop dependency locks"
    )
    dependency_commands = dependencies.add_subparsers(dest="dependency_command", required=True)
    dependency_lock = dependency_commands.add_parser(
        "lock", help="resolve installed transitive dependencies and hash their files"
    )
    dependency_lock.add_argument("manifest", help="Verity Python interop manifest JSON")
    dependency_lock.add_argument("-o", "--output", required=True, help="environment lock JSON output")
    dependency_verify = dependency_commands.add_parser(
        "verify", help="verify an environment lock against installed packages and file hashes"
    )
    dependency_verify.add_argument("manifest", help="Verity Python interop manifest JSON")
    dependency_verify.add_argument("lock", help="environment lock JSON")
    artifact_resolve = dependency_commands.add_parser(
        "resolve", help="download package-index artifacts and write SHA-256 lock"
    )
    artifact_resolve.add_argument("requirements", help="PEP 508 requirements input file")
    artifact_resolve.add_argument("--artifacts", required=True, help="empty artifact directory")
    artifact_resolve.add_argument("-o", "--output", required=True, help="artifact lock JSON")
    artifact_resolve.add_argument("--index-url", help="explicit package index URL")
    artifact_install = dependency_commands.add_parser(
        "install", help="verify and install only artifacts listed in a package lock"
    )
    artifact_install.add_argument("lock", help="artifact lock JSON")
    artifact_install.add_argument("--artifacts", required=True, help="locked artifact directory")
    artifact_install.add_argument("--target", help="optional installation target directory")

    bundle_create = dependency_commands.add_parser(
        "bundle", help="bundle native platform locks"
    )
    bundle_create.add_argument("-o", "--output", required=True)
    bundle_create.add_argument(
        "--profile", action="append", required=True, metavar="LABEL=ARTIFACTS,LOCK"
    )
    bundle_install = dependency_commands.add_parser(
        "install-bundle", help="install the matching native platform lock"
    )
    bundle_install.add_argument("bundle")
    bundle_install.add_argument("--target")

    project_build = subparsers.add_parser(
        "build-project", help="compile a complete Verity project into Python package modules"
    )
    project_build.add_argument("sources", nargs="+", help="project-relative .vpy source files")
    project_build.add_argument("-o", "--output-dir", required=True, help="generated package directory")
    project_build.add_argument("--previous", help="previous verity-build.json manifest")

    plan = subparsers.add_parser("build-plan", help="plan incremental project builds")
    plan.add_argument("sources", nargs="+", help="project-relative .vpy source files")
    plan.add_argument("--previous", help="previous graph manifest JSON")
    plan.add_argument("--output", help="write the current graph manifest to this path")
    plan.add_argument(
        "--external-fingerprint", action="append", default=[], metavar="MODULE=SHA256",
        help="pin an external imported module interface/artifact fingerprint",
    )

    security = subparsers.add_parser("security-audit", help="analyze a Verity Security IR v1 JSON file")
    security.add_argument("file", help="Security IR JSON input")
    security.add_argument("--format", choices=("text", "json"), default="json")
    security.add_argument("--source", action="store_true", help="audit a .vpy source module using verified built-in lowering")
    security.add_argument("--policy", help="JSON policy roots for trust, validators, parameterized APIs, declassification, capabilities and secret channels")
    return parser


def _walk(node: ASTNode):
    yield node
    for child in node.children:
        yield from _walk(child)


def _emit_diagnostics(
    diagnostics,
    *,
    filename: str,
    output_format: str,
    tool: str,
    obligations=(),
) -> None:
    if output_format == "json":
        payload = {
            "schema_version": "1.0",
            "tool": tool,
            "source": filename,
            "diagnostics": [
                {
                    "code": diagnostic.code,
                    "severity": "error",
                    "message": diagnostic.message,
                    "range": {
                        "start": {
                            "line": diagnostic.span.start_line - 1,
                            "character": diagnostic.span.start_column - 1,
                        },
                        "end": {
                            "line": diagnostic.span.end_line - 1,
                            "character": diagnostic.span.end_column - 1,
                        },
                    },
                }
                for diagnostic in diagnostics
            ],
            "proof_obligations": [
                {
                    "kind": obligation.kind,
                    "predicate": expression_label(obligation.predicate),
                    "value": expression_label(obligation.value),
                    "status": "UNVERIFIED",
                    "range": {
                        "start": {
                            "line": obligation.span.start_line - 1,
                            "character": obligation.span.start_column - 1,
                        },
                        "end": {
                            "line": obligation.span.end_line - 1,
                            "character": obligation.span.end_column - 1,
                        },
                    },
                }
                for obligation in obligations
            ],
        }
        print(json.dumps(payload, ensure_ascii=False))
        return
    for diagnostic in diagnostics:
        print(diagnostic.format(filename), file=sys.stderr)


def _emit_parse_error(exc: Exception, *, filename: str, output_format: str) -> None:
    if output_format == "json":
        print(json.dumps({
            "schema_version": "1.0",
            "tool": "verity",
            "source": filename,
            "diagnostics": [{
                "code": "V0001",
                "severity": "error",
                "message": str(exc),
                "range": (
                    {
                        "start": {
                            "line": exc.line - 1,
                            "character": exc.column - 1,
                        },
                        "end": {
                            "line": (exc.end_line or exc.line) - 1,
                            "character": (exc.end_column or exc.column) - 1,
                        },
                    }
                    if isinstance(exc, VeritySyntaxError)
                    and exc.line is not None
                    and exc.column is not None
                    else None
                ),
            }],
        }, ensure_ascii=False))
    else:
        print(f"verity: error: {exc}", file=sys.stderr)


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "build-project":
        from verity.project_build import ProjectBuildError, build_project

        try:
            sources = {}
            for raw_path in args.sources:
                path = Path(raw_path)
                if raw_path in sources:
                    raise ValueError(f"duplicate source path: {raw_path}")
                sources[raw_path] = path.read_text(encoding="utf-8")
            previous = None
            if args.previous:
                previous = json.loads(Path(args.previous).read_text(encoding="utf-8"))
                if not isinstance(previous, dict):
                    raise ValueError("previous build manifest must be a JSON object")
                previous = previous.get("graph", previous)
                if not isinstance(previous, dict):
                    raise ValueError("previous build manifest graph must be a JSON object")
            manifest = build_project(sources, args.output_dir, previous_manifest=previous)
        except (OSError, ValueError, ProjectBuildError) as exc:
            print(f"verity build-project: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({
            "status": "BUILT",
            "output_dir": args.output_dir,
            "order": manifest["order"],
            "changed": manifest["changed"],
            "unchanged": manifest["unchanged"],
            "linkage_status": manifest["linkage_status"],
        }, indent=2, sort_keys=True))
        return 0
    if args.command == "build-plan":
        from verity.project_graph import ProjectGraph

        try:
            sources = {}
            for raw_path in args.sources:
                path = Path(raw_path)
                if raw_path in sources:
                    raise ValueError(f"duplicate source path: {raw_path}")
                sources[raw_path] = path.read_text(encoding="utf-8")
            external_fingerprints = {}
            for item in args.external_fingerprint:
                if "=" not in item:
                    raise ValueError("--external-fingerprint must use MODULE=SHA256")
                name, fingerprint = item.split("=", 1)
                if not name or name in external_fingerprints:
                    raise ValueError("external module names must be non-empty and unique")
                external_fingerprints[name] = fingerprint
            graph = ProjectGraph.from_sources(
                sources, external_fingerprints=external_fingerprints
            )
            previous = None
            if args.previous:
                previous = json.loads(Path(args.previous).read_text(encoding="utf-8"))
                if not isinstance(previous, dict):
                    raise ValueError("previous graph manifest must be a JSON object")
            plan = graph.plan(previous)
            if args.output:
                output = Path(args.output)
                if any(output.resolve() == Path(source).resolve() for source in sources):
                    raise ValueError("graph output must not overwrite a source file")
                output.write_text(
                    json.dumps(graph.to_manifest(), indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
        except (OSError, ValueError) as exc:
            print(f"verity build-plan: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({
            "order": plan.order,
            "changed": plan.changed,
            "unchanged": plan.unchanged,
            "removed": plan.removed,
            "fingerprints": plan.fingerprints,
        }, indent=2, sort_keys=True))
        return 0
    if args.command == "run":
        original_argv = sys.argv[:]
        try:
            with tempfile.TemporaryDirectory(prefix="verity-run-") as temporary:
                generated = Path(temporary) / "program.py"
                compile_argv = [
                    "verity", "compile", args.file, "-o", str(generated),
                    "--source-map", "--ir-version", args.ir_version,
                ]
                if args.cache_dir:
                    compile_argv.extend(["--cache-dir", args.cache_dir])
                for binding in args.interop_manifest:
                    compile_argv.extend(["--interop-manifest", binding])
                sys.argv = compile_argv
                compile_status = main()
                if compile_status != 0:
                    return compile_status
                program_args = list(args.program_args)
                if program_args and program_args[0] == "--":
                    program_args.pop(0)
                if program_args:
                    print(
                        "verity run: command-line arguments are not yet supported by "
                        "the zero-argument main entrypoint",
                        file=sys.stderr,
                    )
                    return 2
                sys.argv = [str(generated)]
                try:
                    namespace = runpy.run_path(str(generated), run_name="__main__")
                    entrypoint = namespace.get("main")
                    if callable(entrypoint):
                        result = entrypoint()
                        return result if isinstance(result, int) and not isinstance(result, bool) else 0
                    return 0
                except SystemExit as exc:
                    return exc.code if isinstance(exc.code, int) else 0
                except Exception as exc:  # noqa: BLE001 - surface arbitrary user-program exceptions
                    try:
                        mapped = format_mapped_traceback(
                            exc,
                            source_file=args.file,
                            generated_filename=str(generated),
                            source_map=load_source_map(
                                generated.with_suffix(".py.map.json")
                            ),
                        )
                    except (OSError, TypeError, ValueError):
                        mapped = f"{type(exc).__name__}: {exc}"
                    print(mapped, file=sys.stderr)
                    return 1
        finally:
            sys.argv = original_argv
    if args.command == "deps":
        try:
            if args.dependency_command in {"bundle", "install-bundle"}:
                from verity.platform_bundle import create_platform_bundle, install_platform_bundle

                if args.dependency_command == "bundle":
                    profiles = {}
                    for spec in args.profile:
                        label, sep, paths = spec.partition("=")
                        artifacts, comma, lock = paths.partition(",")
                        if not sep or not comma or not artifacts or not lock or label in profiles:
                            raise ValueError("expected unique LABEL=ARTIFACTS,LOCK profiles")
                        profiles[label] = (artifacts, lock)
                    create_platform_bundle(profiles, args.output)
                    print(f"PLATFORM BUNDLE: {args.output}")
                else:
                    install_platform_bundle(args.bundle, target=args.target)
                    print(f"PLATFORM BUNDLE INSTALLED: {args.bundle}")
                return 0
            if args.dependency_command in {"resolve", "install"}:
                from verity.package_artifacts import (
                    install_locked_packages,
                    resolve_package_artifacts,
                )
                if args.dependency_command == "resolve":
                    lock = resolve_package_artifacts(
                        args.requirements, args.artifacts, args.output,
                        index_url=args.index_url,
                    )
                    print(
                        f"ARTIFACTS LOCKED: {len(lock['artifacts'])} artifact(s) "
                        f"for {len(lock['packages'])} package(s) -> {args.output}"
                    )
                else:
                    install_locked_packages(
                        args.artifacts, args.lock, target=args.target
                    )
                    print(f"ARTIFACTS INSTALLED: {args.lock}")
                return 0
            from verity.dependency_lock import (
                resolve_transitive_dependency_lock,
                verify_transitive_dependency_lock,
            )
            from verity.interop import InteropManifest

            manifest_data = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
            manifest = InteropManifest.from_data(manifest_data)
            if args.dependency_command == "lock":
                lock_data = resolve_transitive_dependency_lock(manifest)
                output_path = Path(args.output)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(
                    json.dumps(lock_data, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8",
                )
                print(f"LOCKED: {len(lock_data['packages'])} distribution(s) -> {output_path}")
                return 0
            lock_data = json.loads(Path(args.lock).read_text(encoding="utf-8"))
            verify_transitive_dependency_lock(manifest, lock_data)
            print(f"LOCK VERIFIED: {args.lock}")
            return 0
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            print(f"verity deps: {exc}", file=sys.stderr)
            return 1
    if args.command == "security-audit":
        try:
            policy = {}
            if args.policy:
                policy_data = json.loads(Path(args.policy).read_text(encoding="utf-8"))
                if not isinstance(policy_data, dict):
                    raise ValueError("security policy root must be a JSON object")
                policy = policy_data
            if args.source:
                source_text = Path(args.file).read_text(encoding="utf-8")
                source_tree = parse_ast(source_text, filename=args.file)
                report = analyze_source_security(source_tree, policy, source_text=source_text)
            else:
                if args.policy:
                    raise ValueError("--policy is supported only with --source")
                data = json.loads(Path(args.file).read_text(encoding="utf-8"))
                report = analyze_security_ir(data)
        except (OSError, UnicodeError, json.JSONDecodeError, SecurityIRError, ValueError) as exc:
            payload = {"schema": "verity-security-report", "schema_version": "1.0",
                       "status": "UNKNOWN", "unsupported": [str(exc)], "findings": []}
            if args.format == "json":
                print(json.dumps(payload, sort_keys=True))
            else:
                print(f"UNKNOWN: {exc}")
            return 2
        if args.format == "json":
            print(report.to_json())
        else:
            print(f"SECURITY {report.status}")
            for item in report.findings:
                print(f"{item.status} {item.code} {item.block}/{item.instruction}: {item.message}")
            for item in report.unsupported:
                print(f"UNKNOWN: {item}")
        return {"ANALYZED": 0, "FAILED": 1, "UNKNOWN": 2}[report.status]
    if args.command == "capabilities":
        profile = {
            "schema": "verity-capabilities",
            "schema_version": "1.0",
            "compiler_version": __version__,
            "language": {
                "source_extension": ".vpy",
                "ir_versions": ["0.2", "0.3"],
                "implemented_frontend": ["parser", "name_resolution", "static_types", "security_type_wrappers", "security_intrinsic_types"],
                "generic_functions": "bounded_argument_result_directed",
                "algebraic_data_types": "typed_ir_and_structural_validation",
            },
            "targets": {
                "hosted_python": {
                    "status": "implemented_prototype",
                    "verification_status": "UNVERIFIED",
                },
                "hosted_native": {"status": "not_implemented"},
                "freestanding": {"status": "not_implemented"},
                "bare_metal": {"status": "not_implemented"},
            },
            "verification": {
                "solver": "Z3",
                "profile": "verity-int-bool-v0.1",
                "supported_ir": ["0.2", "0.3"],
                "status_values": ["VERIFIED", "FAILED", "UNKNOWN"],
                "independent_proof_checker": "ir_bound_linear_straight_line_with_assertion_branches",
                "ownership_trace_checker": "scoped_branches_loops_matches_and_nested_branch_phi",
                "python_translation_validation": "straight_line_bindings_assignments_assertions",
                "m4_security_engine": "security_ir_v1_with_bounded_source_frontend_and_cfg",
            },
            "commands": {
                "check": "implemented",
                "analyze": "implemented",
                "ir": "implemented",
                "compile": "implemented",
                "run": "implemented_zero_argument_main_with_source_mapped_errors",
                "verify": "implemented_limited_profile",
                "validate-python": "implemented_limited_straight_line_profile",
                "security-audit": "implemented_security_ir_v1_and_bounded_source_lowering",
                "format": "not_implemented",
                "test": "not_implemented",
                "project": "not_implemented",
                "lsp": "not_implemented",
            },
            "python_interop": {
                "runtime_manifest": "implemented",
                "source_import_resolution": "manifest_bound",
                "typed_foreign_call_analysis": "implemented",
                "runtime_dispatch": "manifest_guarded",
                "typed_ir_codegen": "implemented_scalar_ffi_profile",
                "compile_cli_manifest_binding": "implemented",
                "external_call_verification": "always_unknown",
                "native_extension_abi": "not_implemented",
                "external_python_code_verified": False,
            },
            "agent_contract": {
                "machine_readable_diagnostics": True,
                "project_manifest": "not_implemented",
                "stable_capability_query": True,
                "verification_is_fail_closed": True,
            },
        }
        if args.format == "json":
            print(json.dumps(profile, ensure_ascii=False, sort_keys=True))
        else:
            print(f"Verity {__version__}")
            print("Hosted Python: implemented prototype (UNVERIFIED)")
            print("Verification: limited Int/Bool profile; unsupported constructs are UNKNOWN")
            print("Security audit: Security IR v1 plus bounded .vpy source lowering, CFG flow and policy roots")
            print("Native, freestanding, LSP, and project manifest: not implemented")
        return 0
    if args.command in {"check", "analyze", "ir", "compile", "verify", "validate-python"}:
        try:
            with open(args.file, encoding="utf-8") as source_file:
                source_text = source_file.read()
            tree = parse_ast(source_text, filename=args.file)
        except (OSError, UnicodeError, VeritySyntaxError) as exc:
            output_format = getattr(args, "diagnostics_format", "text")
            _emit_parse_error(exc, filename=args.file, output_format=output_format)
            return 1
        functions = sum(1 for node in _walk(tree) if node.kind == "function_decl")
        if args.command == "validate-python":
            try:
                module = lower_ast_v03(tree)
                generated = generate_python_v03(module)
                result = validate_generated_python_v03(module, generated.code)
            except (IRV03LoweringError, CodegenV03Error, ValueError) as exc:
                result = None
                error = str(exc)
            if result is None:
                payload = {
                    "schema_version": "1.0",
                    "tool": "verity validate-python",
                    "status": "UNKNOWN",
                    "reason": error,
                    "source": args.file,
                }
                status = "UNKNOWN"
                code = 2
            else:
                payload = {
                    "schema_version": "1.0",
                    "tool": "verity validate-python",
                    "status": result.status,
                    "checked_functions": list(result.checked_functions),
                    "unsupported": list(result.unsupported),
                    "reason": result.reason,
                    "source": args.file,
                }
                status = result.status
                code = {"CHECKED": 0, "REJECTED": 1, "UNKNOWN": 2}[status]
            if args.format == "json":
                print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
            else:
                print(f"{status}: generated Python translation")
                for item in payload.get("checked_functions", []):
                    print(f"  checked: {item}")
                for item in payload.get("unsupported", []):
                    print(f"  unsupported: {item}")
                if payload.get("reason"):
                    print(f"  reason: {payload['reason']}")
            return code
        if args.command == "verify":
            try:
                if args.ir_version == "0.3":
                    if args.interop_manifest:
                        bindings = {}
                        for item in args.interop_manifest:
                            if "=" not in item:
                                raise ValueError("--interop-manifest must use ALIAS=PATH")
                            alias, manifest_path = item.split("=", 1)
                            if not alias or not manifest_path or alias in bindings:
                                raise ValueError(
                                    "interop manifest aliases and paths must be non-empty "
                                    "and aliases unique"
                                )
                            bindings[alias] = manifest_path
                        from verity.interop_source import PythonImportEnvironment

                        environment = PythonImportEnvironment.resolve(
                            tree, bindings, check_dependencies=True
                        )
                        module = environment.lower(tree)
                    else:
                        module = lower_ast_v03(tree)
                    report = verify_body_module_v03(
                        module, timeout_ms=args.timeout_ms
                    )
                else:
                    if args.interop_manifest:
                        raise ValueError("Python interop manifests require typed IR v0.3")
                    module = lower_ast(tree, filename=args.file)
                    report = verify_module(module, timeout_ms=args.timeout_ms)
            except (
                IRLoweringError,
                IRV03LoweringError,
                SolverUnavailableError,
                ValueError,
            ) as exc:
                payload = {
                    "status": "UNKNOWN",
                    "functions": [],
                    "unsupported": [str(exc)],
                }
                if args.diagnostics_format == "json":
                    payload.update({"tool": "verity verify", "source": args.file})
                    print(json.dumps(payload, ensure_ascii=False))
                else:
                    print(f"UNKNOWN: {exc}")
                return 2
            if args.evidence:
                if args.ir_version != "0.3":
                    print(
                        "verity: proof evidence export currently requires IR v0.3",
                        file=sys.stderr,
                    )
                    return 2
                try:
                    evidence_text = serialize_evidence_envelope(
                        module,
                        source_text,
                        report,
                        producer_version=__version__,
                    )
                    evidence_path = Path(args.evidence)
                    if evidence_path.resolve() == Path(args.file).resolve():
                        raise ValueError("evidence output must not overwrite the source file")
                    evidence_path.write_text(
                        evidence_text + "\n", encoding="utf-8", newline="\n"
                    )
                except (OSError, TypeError, ValueError) as exc:
                    print(f"verity: evidence export failed: {exc}", file=sys.stderr)
                    return 2
            if args.diagnostics_format == "json":
                payload = report.to_data()
                payload.update({"tool": "verity verify", "source": args.file})
                if args.evidence:
                    payload["evidence_export"] = {
                        "path": str(Path(args.evidence)),
                        "independent_checker_status": "UNKNOWN",
                    }
                print(json.dumps(payload, ensure_ascii=False))
            else:
                for function_report in report.functions:
                    print(f"{function_report.status}: {function_report.function}")
                    for obligation in function_report.obligations:
                        if obligation.status != "VERIFIED":
                            location = (
                                f"{obligation.span.start_line}:"
                                f"{obligation.span.start_column}"
                            )
                            print(
                                f"  {obligation.status} {obligation.kind} at {location}"
                                + (f": {obligation.reason}" if obligation.reason else "")
                            )
                            if obligation.counterexample:
                                print(f"    counterexample: {dict(obligation.counterexample)}")
                    for unsupported in function_report.unsupported:
                        print(f"  unsupported: {unsupported}")
                print(f"VERIFICATION {report.status}")
                if args.evidence:
                    print(
                        "EVIDENCE EXPORTED: envelope only; independent checker status UNKNOWN"
                    )
            return {
                "VERIFIED": 0,
                "FAILED": 1,
                "UNKNOWN": 2,
            }[report.status]
        if args.command in {"ir", "compile"}:
            build_cache = None
            cache_key = None
            cached_artifact = None
            if args.command == "compile" and args.cache_dir:
                from verity.build_cache import (
                    BuildCache,
                    build_cache_key,
                    compiler_fingerprint,
                )

                build_cache = BuildCache(args.cache_dir)
                manifest_bindings = []
                seen_aliases = set()
                try:
                    for item in args.interop_manifest:
                        if "=" not in item:
                            raise ValueError("--interop-manifest must use ALIAS=PATH")
                        alias, manifest_path = item.split("=", 1)
                        if not alias or not manifest_path:
                            raise ValueError(
                                "--interop-manifest aliases and paths must be non-empty"
                            )
                        if alias in seen_aliases:
                            raise ValueError(
                                f"duplicate interop manifest alias {alias!r}"
                            )
                        seen_aliases.add(alias)
                        manifest_bindings.append((alias, manifest_path))
                    cache_key = build_cache_key(
                        source=source_text,
                        compiler_version=__version__,
                        ir_version=args.ir_version,
                        python_target=f"{sys.version_info.major}.{sys.version_info.minor}",
                        interop_manifest_bindings=tuple(manifest_bindings),
                        compiler_fingerprint_sha256=compiler_fingerprint(
                            Path(__file__).resolve().parent
                        ),
                    )
                except (OSError, ValueError) as exc:
                    print(f"verity: build cache key failed: {exc}", file=sys.stderr)
                    return 1
                cached_artifact = build_cache.load(cache_key)
            if cached_artifact is not None:
                generated = GeneratedPython(
                    cached_artifact["code"],
                    tuple(
                        SourceMapEntry(
                            int(item["generated_line"]),
                            SourceSpan(**item["source_span"]),
                        )
                        for item in cached_artifact["source_map"]
                    ),
                    cached_artifact["manifest"],
                )
                print(f"CACHE HIT: {cache_key}")
            else:
                if args.ir_version == "0.3":
                    try:
                        if args.interop_manifest:
                            bindings = {}
                            for item in args.interop_manifest:
                                if "=" not in item:
                                    raise ValueError("--interop-manifest must use ALIAS=PATH")
                                alias, manifest_path = item.split("=", 1)
                                if not alias or not manifest_path or alias in bindings:
                                    raise ValueError(
                                        "interop manifest aliases and paths must be non-empty "
                                        "and aliases unique"
                                    )
                                bindings[alias] = manifest_path
                            from verity.interop_source import PythonImportEnvironment

                            interop_environment = PythonImportEnvironment.resolve(
                                tree, bindings, check_dependencies=True
                            )
                            module = interop_environment.lower(tree)
                            if args.command == "compile":
                                generated = generate_python_v03(module)
                        else:
                            module = lower_ast_v03(tree)
                        if args.command == "ir":
                            print(serialize_body_module_v03(module))
                            return 0
                        if not args.interop_manifest:
                            generated = generate_python_v03(module)
                    except CodegenV03Error as exc:
                        print(f"verity: code generation failed: {exc}", file=sys.stderr)
                        return 1
                    except (IRV03LoweringError, ValueError) as exc:
                        label = "IR lowering failed" if args.command == "ir" else "compilation failed"
                        print(f"verity: {label}: {exc}", file=sys.stderr)
                        return 1
                else:
                    if args.interop_manifest:
                        print(
                            "verity: Python interop manifests require typed IR v0.3",
                            file=sys.stderr,
                        )
                        return 1
                    try:
                        module = lower_ast(tree, filename=args.file)
                        if args.command == "ir":
                            print(format_ir(module))
                            return 0
                        generated = generate_python(module)
                    except IRLoweringError as exc:
                        label = "IR lowering failed" if args.command == "ir" else "compilation failed"
                        print(f"verity: {label}: {exc}", file=sys.stderr)
                        return 1
                    except CodegenError as exc:
                        print(f"verity: code generation failed: {exc}", file=sys.stderr)
                        return 1

            if build_cache is not None and cache_key is not None and cached_artifact is None:
                build_cache.store(
                    cache_key,
                    {
                        "code": generated.code,
                        "manifest": dict(generated.manifest),
                        "source_map": [
                            {
                                "generated_line": entry.generated_line,
                                "source_span": {
                                    "start_line": entry.source_span.start_line,
                                    "start_column": entry.source_span.start_column,
                                    "end_line": entry.source_span.end_line,
                                    "end_column": entry.source_span.end_column,
                                    "start_offset": entry.source_span.start_offset,
                                    "end_offset": entry.source_span.end_offset,
                                },
                            }
                            for entry in generated.source_map
                        ],
                    },
                )
                print(f"CACHE STORE: {cache_key}")
            output_path = Path(args.output)
            try:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(generated.code, encoding="utf-8")
                manifest_path = output_path.with_suffix(output_path.suffix + ".manifest.json")
                manifest = dict(generated.manifest)
                manifest["source_file"] = str(Path(args.file))
                manifest["output_file"] = str(output_path)
                manifest["source_sha256"] = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
                manifest["python_target"] = f"{sys.version_info.major}.{sys.version_info.minor}"
                manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
                if args.source_map:
                    map_path = output_path.with_suffix(output_path.suffix + ".map.json")
                    map_path.write_text(source_map_json(generated), encoding="utf-8")
            except OSError as exc:
                print(f"verity: could not write generated files: {exc}", file=sys.stderr)
                return 1
            print(f"COMPILED: {args.file} -> {output_path}")
            print(f"MANIFEST: {manifest_path}")
            if args.source_map:
                print(f"SOURCE MAP: {map_path}")
            print(
                "Note: generated Python includes runtime contract, refinement, and ownership checks; "
                "verification status is UNVERIFIED."
            )
            return 0
        if args.command == "analyze":
            if args.interop_manifest:
                try:
                    bindings = {}
                    for item in args.interop_manifest:
                        if "=" not in item:
                            raise ValueError(
                                "--interop-manifest must use ALIAS=PATH"
                            )
                        alias, manifest_path = item.split("=", 1)
                        if not alias or not manifest_path or alias in bindings:
                            raise ValueError(
                                "interop manifest aliases and paths must be non-empty "
                                "and aliases unique"
                            )
                        bindings[alias] = manifest_path
                    from verity.interop_source import PythonImportEnvironment

                    environment = PythonImportEnvironment.resolve(
                        tree, bindings, check_dependencies=True
                    )
                    result = environment.analyze(tree)
                except (OSError, ValueError) as exc:
                    print(f"verity analyze: {exc}", file=sys.stderr)
                    return 1
            else:
                result = analyze_ast(tree)
            _emit_diagnostics(
                result.diagnostics,
                filename=args.file,
                output_format=args.diagnostics_format,
                tool="verity analyze",
                obligations=result.obligations,
            )
            if args.diagnostics_format == "json":
                return 0 if result.ok else 1
            if not result.ok:
                print(f"ANALYSIS FAILED: {len(result.diagnostics)} diagnostic(s)")
                return 1
            print(f"ANALYSIS OK: {args.file} ({functions} function(s))")
            if result.obligations:
                print(
                    f"REFINEMENT OBLIGATIONS: {len(result.obligations)} "
                    "(UNVERIFIED; proof not attempted)"
                )
            print("Note: static checks only; no formal proof or security guarantee.")
            return 0
        print(f"SYNTAX OK: {args.file} ({functions} function(s))")
        print("Note: syntax parsing only; no type checking, verification, or security guarantees.")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
