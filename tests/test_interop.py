from __future__ import annotations

import sys
import types

import pytest

from verity.interop import InteropError, InteropManifest, load_python_module


def manifest(module: str, *, trust: str = "trusted_interface", returns: str = "Int"):
    return InteropManifest.from_data({
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": module,
        "trust": trust,
        "dependencies": [],
        "functions": [{
            "name": "add",
            "parameters": [{"name": "left", "type": "Int"}, {"name": "right", "type": "Int"}],
            "returns": returns,
            "effect": "pure",
        }],
    })


def test_external_python_function_call_checks_arguments_and_result(monkeypatch):
    module = types.ModuleType("interop_fixture")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "interop_fixture", module)
    loaded = load_python_module(manifest("interop_fixture"))
    assert loaded.call("add", 2, right=3) == 5
    with pytest.raises(InteropError, match="expected Int"):
        loaded.call("add", True, 3)


def test_result_boundary_is_checked(monkeypatch):
    module = types.ModuleType("interop_bad_result")
    module.add = lambda left, right: str(left + right)
    monkeypatch.setitem(sys.modules, "interop_bad_result", module)
    loaded = load_python_module(manifest("interop_bad_result"))
    with pytest.raises(InteropError, match="return expected Int"):
        loaded.call("add", 1, 2)


def test_undeclared_symbol_is_not_exposed(monkeypatch):
    module = types.ModuleType("interop_surface")
    module.add = lambda left, right: left + right
    module.dangerous = lambda: None
    monkeypatch.setitem(sys.modules, "interop_surface", module)
    loaded = load_python_module(manifest("interop_surface"))
    with pytest.raises(InteropError, match="not declared"):
        loaded.call("dangerous")


def test_trust_label_does_not_claim_external_code_verified(monkeypatch):
    module = types.ModuleType("interop_trust")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "interop_trust", module)
    loaded = load_python_module(manifest("interop_trust"))
    assert loaded.functions["add"].trust == "trusted_interface"
    assert loaded.functions["add"].trust != "verified"


def test_nested_collection_boundaries(monkeypatch):
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_collections", "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{"name": "identity", "parameters": [{"name": "value", "type": "List[Dict[String, Int]]"}],
                       "returns": "List[Dict[String, Int]]"}],
    }
    module = types.ModuleType("interop_collections")
    module.identity = lambda value: value
    monkeypatch.setitem(sys.modules, "interop_collections", module)
    loaded = load_python_module(InteropManifest.from_data(data))
    assert loaded.call("identity", [{"answer": 42}]) == [{"answer": 42}]
    with pytest.raises(InteropError, match="expected Int"):
        loaded.call("identity", [{"answer": "42"}])


def test_manifest_rejects_unknown_fields_and_unconstrained_dependency():
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "json", "trust": "trusted_interface",
        "dependencies": [{"distribution": "sample", "version": "*", "module": "json"}],
        "functions": [], "verified": True,
    }
    with pytest.raises(InteropError, match="unknown fields"):
        InteropManifest.from_data(data)
    data.pop("verified")
    with pytest.raises(InteropError, match="explicit"):
        InteropManifest.from_data(data)


def test_bool_is_not_accepted_as_int(monkeypatch):
    module = types.ModuleType("interop_bool")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "interop_bool", module)
    loaded = load_python_module(manifest("interop_bool"))
    with pytest.raises(InteropError):
        loaded.call("add", 1, 2.0)


def test_invalid_dependency_specifier_is_rejected_during_manifest_validation():
    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "example",
        "trust": "unverified_dependency",
        "dependencies": [{
            "distribution": "example",
            "version": "==!!!",
            "module": "example",
        }],
        "functions": [],
    }
    with pytest.raises(InteropError, match="version"):
        InteropManifest.from_data(data)


def test_missing_declared_external_function_fails_at_load(monkeypatch):
    module = types.ModuleType("interop_missing")
    monkeypatch.setitem(sys.modules, "interop_missing", module)
    with pytest.raises(InteropError, match="not callable"):
        load_python_module(manifest("interop_missing"))


def test_object_results_are_wrapped_and_can_cross_declared_boundaries(monkeypatch):
    class Box:
        def __init__(self, value):
            self.value = value

    module = types.ModuleType("interop_objects")
    module.create = lambda value: Box(value)
    module.read = lambda box: box.value
    monkeypatch.setitem(sys.modules, "interop_objects", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_objects", "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [
            {"name": "create", "parameters": [{"name": "value", "type": "Int"}],
             "returns": "Object", "effect": "state"},
            {"name": "read", "parameters": [{"name": "box", "type": "Object"}],
             "returns": "Int", "effect": "pure"},
        ],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    handle = loaded.call("create", 42)
    from verity.interop import PythonObjectHandle
    assert isinstance(handle, PythonObjectHandle)
    assert handle.trust == "unverified_dependency"
    assert loaded.call("read", handle) == 42


def test_raw_python_objects_cannot_bypass_opaque_handle_boundary(monkeypatch):
    module = types.ModuleType("interop_object_boundary")
    module.consume = lambda value: value
    monkeypatch.setitem(sys.modules, "interop_object_boundary", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_object_boundary", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "consume", "parameters": [{"name": "value", "type": "Object"}],
            "returns": "Object",
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError, match="expected Object"):
        loaded.call("consume", object())


def test_object_return_none_requires_optional_contract(monkeypatch):
    module = types.ModuleType("interop_object_none")
    module.create = lambda: None
    monkeypatch.setitem(sys.modules, "interop_object_none", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_object_none", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{"name": "create", "parameters": [], "returns": "Object"}],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError, match="cannot be None"):
        loaded.call("create")


def test_external_exception_is_reported_as_interop_failure(monkeypatch):
    module = types.ModuleType("interop_raises")
    def explode():
        raise RuntimeError("private implementation detail")
    module.explode = explode
    monkeypatch.setitem(sys.modules, "interop_raises", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_raises", "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{"name": "explode", "parameters": [], "returns": "None"}],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError, match="external function 'explode' raised RuntimeError"):
        loaded.call("explode")


def test_external_exception_message_does_not_cross_interop_boundary(monkeypatch):
    module = types.ModuleType("interop_exception_redaction")

    def explode():
        raise RuntimeError("password=hunter2; /srv/private/config.toml")

    module.explode = explode
    monkeypatch.setitem(sys.modules, "interop_exception_redaction", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_exception_redaction", "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{"name": "explode", "parameters": [], "returns": "None"}],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError) as captured:
        loaded.call("explode")

    assert str(captured.value) == "external function 'explode' raised RuntimeError"
    assert "hunter2" not in str(captured.value)
    assert "/srv/private" not in str(captured.value)



def test_loaded_python_module_and_contract_bindings_are_immutable(monkeypatch):
    module = types.ModuleType("interop_immutable")
    module.add = lambda left, right: left + right
    monkeypatch.setitem(sys.modules, "interop_immutable", module)
    loaded = load_python_module(manifest("interop_immutable"))

    with pytest.raises(TypeError):
        loaded.functions["other"] = loaded.functions["add"]
    with pytest.raises(AttributeError):
        loaded.manifest = manifest("different_module")
    with pytest.raises(AttributeError):
        loaded.functions["add"].trust = "unverified_dependency"
    with pytest.raises(AttributeError):
        loaded.functions["add"].contract = loaded.functions["add"].contract


def test_external_preconditions_are_checked_before_call(monkeypatch):
    module = types.ModuleType("interop_preconditions")
    calls = []
    module.divide = lambda left, right: calls.append((left, right)) or left // right
    monkeypatch.setitem(sys.modules, "interop_preconditions", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_preconditions", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "divide",
            "parameters": [{"name": "left", "type": "Int"}, {"name": "right", "type": "Int"}],
            "returns": "Int", "effect": "pure", "requires": ["right != 0", "left >= 0"],
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    assert loaded.call("divide", 8, 2) == 4
    with pytest.raises(InteropError, match="precondition failed"):
        loaded.call("divide", 8, 0)
    assert calls == [(8, 2)]


def test_external_postconditions_are_checked_after_call(monkeypatch):
    module = types.ModuleType("interop_postconditions")
    module.increment = lambda value: value
    monkeypatch.setitem(sys.modules, "interop_postconditions", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_postconditions", "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "increment", "parameters": [{"name": "value", "type": "Int"}],
            "returns": "Int", "ensures": ["result == value + 1"],
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError, match="postcondition failed"):
        loaded.call("increment", 4)


def test_external_contract_rejects_unsafe_predicate_syntax():
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "builtins", "trust": "trusted_interface", "dependencies": [],
        "functions": [{
            "name": "abs", "parameters": [{"name": "x", "type": "Int"}],
            "returns": "Int", "requires": ["__import__('os').system('true') == 0"],
        }],
    }
    with pytest.raises(InteropError, match="unsupported or unsafe"):
        InteropManifest.from_data(data)


def test_external_contract_rejects_unknown_names_at_manifest_load():
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_unknown_contract_name", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "identity", "parameters": [{"name": "value", "type": "Int"}],
            "returns": "Int", "requires": ["missing > 0"],
        }],
    }
    with pytest.raises(InteropError, match="unknown name"):
        InteropManifest.from_data(data)


def test_external_predicate_evaluation_bounds_large_runtime_values(monkeypatch):
    module = types.ModuleType("interop_predicate_limits")
    module.identity = lambda value: value
    monkeypatch.setitem(sys.modules, "interop_predicate_limits", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_predicate_limits", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "identity", "parameters": [{"name": "value", "type": "Int"}],
            "returns": "Int", "requires": ["value > 0"],
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError, match="4096-bit"):
        loaded.call("identity", 1 << 4096)



def test_contract_boolean_operators_short_circuit_like_python(monkeypatch):
    module = types.ModuleType("interop_short_circuit")
    module.identity = lambda value: value
    monkeypatch.setitem(sys.modules, "interop_short_circuit", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_short_circuit", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "identity",
            "parameters": [{"name": "value", "type": "Int"}],
            "returns": "Int",
            "requires": ["value != 0 and 10 // value > 1"],
            "ensures": ["result == 0 or 10 // result >= 1"],
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError, match="precondition failed"):
        loaded.call("identity", 0)
    assert loaded.call("identity", 2) == 2


def test_contract_predicate_short_circuit_skips_unsafe_rhs(monkeypatch):
    module = types.ModuleType("interop_short_circuit_rhs")
    module.identity = lambda value: value
    monkeypatch.setitem(sys.modules, "interop_short_circuit_rhs", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_short_circuit_rhs", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "identity",
            "parameters": [{"name": "value", "type": "Int"}],
            "returns": "Int",
            "requires": ["value == 0 or 10 // value > 1"],
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    assert loaded.call("identity", 0) == 0
    assert loaded.call("identity", 2) == 2


def test_contract_predicate_rejects_oversized_string_concat_before_allocation(monkeypatch):
    module = types.ModuleType("interop_string_limit")
    module.identity = lambda value: value
    monkeypatch.setitem(sys.modules, "interop_string_limit", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_string_limit", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "identity",
            "parameters": [{"name": "value", "type": "String"}],
            "returns": "String",
            "requires": ["value + value == value"],
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError, match="1 MiB"):
        loaded.call("identity", "x" * 600_000)


def test_contract_predicate_rejects_oversized_integer_product_before_allocation(monkeypatch):
    module = types.ModuleType("interop_integer_limit")
    module.identity = lambda value: value
    monkeypatch.setitem(sys.modules, "interop_integer_limit", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_integer_limit", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "identity",
            "parameters": [{"name": "value", "type": "Int"}],
            "returns": "Int",
            "requires": ["value * value > 0"],
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError, match="4096-bit"):
        loaded.call("identity", 1 << 3000)



def test_declared_external_exceptions_translate_to_stable_codes(monkeypatch):
    from verity.interop import ExternalCallError

    module = types.ModuleType("interop_typed_exceptions")
    def lookup():
        raise KeyError("secret record")
    module.lookup = lookup
    monkeypatch.setitem(sys.modules, "interop_typed_exceptions", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_typed_exceptions", "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "lookup", "parameters": [], "returns": "String",
            "exceptions": {"KeyError": "NOT_FOUND"},
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(ExternalCallError) as captured:
        loaded.call("lookup")
    assert captured.value.code == "NOT_FOUND"
    assert "secret record" not in str(captured.value)


def test_undeclared_external_exception_stays_generic(monkeypatch):
    module = types.ModuleType("interop_unmapped_exception")
    def lookup():
        raise KeyError("private")
    module.lookup = lookup
    monkeypatch.setitem(sys.modules, "interop_unmapped_exception", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_unmapped_exception", "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{"name": "lookup", "parameters": [], "returns": "String"}],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError, match="raised KeyError") as captured:
        loaded.call("lookup")
    assert "private" not in str(captured.value)


def test_external_exception_mapping_rejects_invalid_error_codes():
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "builtins", "trust": "trusted_interface", "dependencies": [],
        "functions": [{
            "name": "str", "parameters": [{"name": "value", "type": "Int"}],
            "returns": "String", "exceptions": {"ValueError": "bad request"},
        }],
    }
    with pytest.raises(InteropError, match="stable uppercase"):
        InteropManifest.from_data(data)



def test_dependency_lock_pins_manifest_dependencies_deterministically(monkeypatch):
    from verity.interop import create_dependency_lock

    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "interop_locked",
        "trust": "unverified_dependency",
        "dependencies": [
            {"distribution": "sample-pkg", "version": ">=1.0", "module": "interop_locked"},
        ],
        "functions": [],
    }
    contract = InteropManifest.from_data(data)
    monkeypatch.setattr("verity.interop.importlib.metadata.version", lambda name: "1.4.2")
    lock = create_dependency_lock(contract)
    assert lock.to_data() == {
        "schema": "verity-python-lock",
        "schema_version": "1.0",
        "module": "interop_locked",
        "dependencies": [
            {"distribution": "sample-pkg", "version": "==1.4.2", "module": "interop_locked"},
        ],
    }


def test_dependency_lock_is_enforced_before_import(monkeypatch):
    from verity.interop import PythonDependencyLock

    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "interop_locked_runtime",
        "trust": "unverified_dependency",
        "dependencies": [
            {"distribution": "sample-pkg", "version": ">=1.0", "module": "interop_locked_runtime"},
        ],
        "functions": [],
    }
    contract = InteropManifest.from_data(data)
    lock = PythonDependencyLock.from_data({
        "schema": "verity-python-lock",
        "schema_version": "1.0",
        "module": "interop_locked_runtime",
        "dependencies": [
            {"distribution": "sample-pkg", "version": "==1.4.2", "module": "interop_locked_runtime"},
        ],
    })
    monkeypatch.setattr("verity.interop.importlib.metadata.version", lambda name: "1.4.3")
    with pytest.raises(InteropError, match="does not match locked version"):
        load_python_module(contract, dependency_lock=lock)


def test_dependency_lock_rejects_non_exact_or_unsorted_entries():
    from verity.interop import PythonDependencyLock

    base = {
        "schema": "verity-python-lock",
        "schema_version": "1.0",
        "module": "interop_locked",
        "dependencies": [
            {"distribution": "sample-pkg", "version": ">=1.0", "module": "interop_locked"},
        ],
    }
    with pytest.raises(InteropError, match="exact versions"):
        PythonDependencyLock.from_data(base)



def test_opaque_object_exposes_only_manifest_declared_methods(monkeypatch):
    class Counter:
        def __init__(self):
            self.value = 0

        def increment(self, amount):
            self.value += amount
            return self.value

        def reset(self):
            self.value = 0
            return self.value

    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "interop_object_methods",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "create_counter",
            "parameters": [],
            "returns": "Object[Counter]",
            "object_type": "Counter",
            "effect": "state",
        }, {
            "name": "read_counter",
            "parameters": [{"name": "counter", "type": "Object[Counter]"}],
            "returns": "Int",
            "effect": "pure",
        }],
        "objects": [{
            "name": "Counter",
            "methods": [{
                "name": "increment",
                "parameters": [{"name": "amount", "type": "Int"}],
                "returns": "Int",
                "effect": "state",
            }],
        }],
    }
    module = types.ModuleType("interop_object_methods")
    module.create_counter = Counter
    module.read_counter = lambda counter: counter.value
    monkeypatch.setitem(sys.modules, "interop_object_methods", module)
    loaded = load_python_module(InteropManifest.from_data(data))
    handle = loaded.call("create_counter")
    assert loaded.call("read_counter", handle) == 0
    assert handle.call_method("increment", 3) == 3
    assert loaded.call("read_counter", handle) == 3
    assert handle.call_method("increment", amount=4) == 7
    with pytest.raises(InteropError, match="not declared"):
        handle.call_method("reset")
    with pytest.raises(InteropError, match="expected Int"):
        handle.call_method("increment", True)


def test_opaque_object_rejects_missing_declared_method(monkeypatch):
    class Counter:
        pass

    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "interop_missing_method",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "create",
            "parameters": [],
            "returns": "Object",
            "object_type": "Counter",
        }],
        "objects": [{
            "name": "Counter",
            "methods": [{
                "name": "increment",
                "parameters": [],
                "returns": "Int",
            }],
        }],
    }
    module = types.ModuleType("interop_missing_method")
    module.create = Counter
    monkeypatch.setitem(sys.modules, "interop_missing_method", module)
    loaded = load_python_module(InteropManifest.from_data(data))
    with pytest.raises(InteropError, match="lacks declared method"):
        loaded.call("create")



def test_async_python_calls_enforce_contracts_and_require_async_dispatch(monkeypatch):
    import asyncio

    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "interop_async_fixture",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "fetch_value",
            "parameters": [{"name": "key", "type": "String"}],
            "returns": "Int",
            "effect": "io",
            "async": True,
            "requires": ["key != \"\""],
            "ensures": ["result >= 0"],
        }],
    }
    module = types.ModuleType("interop_async_fixture")

    async def fetch_value(key):
        return len(key)

    module.fetch_value = fetch_value
    monkeypatch.setitem(sys.modules, "interop_async_fixture", module)
    loaded = load_python_module(InteropManifest.from_data(data))
    assert asyncio.run(loaded.call_async("fetch_value", "verity")) == 6
    with pytest.raises(InteropError, match="use call_async"):
        loaded.call("fetch_value", "verity")
    with pytest.raises(InteropError, match="expected String"):
        asyncio.run(loaded.call_async("fetch_value", 42))


def test_async_python_exception_mapping_is_redacted(monkeypatch):
    import asyncio

    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "interop_async_error",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "fetch",
            "parameters": [],
            "returns": "Int",
            "async": True,
            "exceptions": {"KeyError": "NOT_FOUND"},
        }],
    }
    module = types.ModuleType("interop_async_error")

    async def fetch():
        raise KeyError("sensitive payload")

    module.fetch = fetch
    monkeypatch.setitem(sys.modules, "interop_async_error", module)
    loaded = load_python_module(InteropManifest.from_data(data))
    from verity.interop import ExternalCallError

    with pytest.raises(ExternalCallError) as error:
        asyncio.run(loaded.call_async("fetch"))
    assert error.value.code == "NOT_FOUND"
    assert "sensitive payload" not in str(error.value)



def test_typed_callbacks_are_checked_and_closeable(monkeypatch):
    from verity.interop import create_python_callback

    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "interop_callback_fixture",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "apply",
            "parameters": [
                {"name": "callback", "type": "Callback"},
                {"name": "value", "type": "Int"},
            ],
            "returns": "Int",
            "effect": "unknown",
        }],
    }
    module = types.ModuleType("interop_callback_fixture")
    module.apply = lambda callback, value: callback(value)
    monkeypatch.setitem(sys.modules, "interop_callback_fixture", module)
    loaded = load_python_module(InteropManifest.from_data(data))
    callback = create_python_callback(lambda value: value * 2, ("Int",), "Int")
    assert loaded.call("apply", callback, 21) == 42
    callback.close()
    with pytest.raises(InteropError, match="external function 'apply' raised InteropError"):
        loaded.call("apply", callback, 21)
    with pytest.raises(InteropError, match="callback is closed"):
        callback(21)


def test_typed_callback_rejects_bad_arguments_and_results():
    from verity.interop import create_python_callback

    callback = create_python_callback(lambda value: "not an int", ("Int",), "Int")
    with pytest.raises(InteropError, match="return expected Int"):
        callback(1)
    with pytest.raises(InteropError, match="expected Int"):
        callback(True)



def test_resource_borrow_and_consume_enforce_ownership(monkeypatch):
    from verity.interop import create_python_resource

    class Resource:
        def __init__(self):
            self.value = 17

    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "interop_resource_fixture",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "read",
            "parameters": [{"name": "resource", "type": "Resource", "ownership": "borrow"}],
            "returns": "Int",
            "effect": "pure",
        }, {
            "name": "take",
            "parameters": [{"name": "resource", "type": "Resource", "ownership": "consume"}],
            "returns": "None",
            "effect": "state",
        }],
    }
    module = types.ModuleType("interop_resource_fixture")
    module.read = lambda resource: resource.value
    module.take = lambda resource: None
    monkeypatch.setitem(sys.modules, "interop_resource_fixture", module)
    loaded = load_python_module(InteropManifest.from_data(data))
    closed = []
    handle = create_python_resource(Resource(), lambda resource: closed.append(resource.value))
    assert loaded.call("read", handle) == 17
    assert handle.state == "owned"
    loaded.call("take", handle)
    assert handle.state == "moved"
    with pytest.raises(InteropError, match="resource is moved"):
        loaded.call("read", handle)
    with pytest.raises(InteropError, match="ownership was moved"):
        handle.close()
    assert closed == []


def test_resource_close_is_idempotent_and_consumption_happens_on_failure(monkeypatch):
    from verity.interop import create_python_resource

    data = {
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "interop_resource_failure",
        "trust": "unverified_dependency",
        "dependencies": [],
        "functions": [{
            "name": "fail_after_take",
            "parameters": [{"name": "resource", "type": "Resource", "ownership": "consume"}],
            "returns": "None",
            "effect": "state",
        }],
    }
    module = types.ModuleType("interop_resource_failure")

    def fail_after_take(resource):
        raise RuntimeError("sensitive")

    module.fail_after_take = fail_after_take
    monkeypatch.setitem(sys.modules, "interop_resource_failure", module)
    loaded = load_python_module(InteropManifest.from_data(data))
    closed = []
    handle = create_python_resource(object(), lambda resource: closed.append(True))
    with pytest.raises(InteropError, match="raised RuntimeError"):
        loaded.call("fail_after_take", handle)
    assert handle.state == "moved"
    closable = create_python_resource(object(), lambda resource: closed.append(True))
    closable.close()
    closable.close()
    assert closable.state == "closed"
    assert closed == [True]



def test_nominal_object_return_rejects_a_different_existing_handle(monkeypatch):
    from verity.interop import PythonObjectHandle

    module = types.ModuleType("interop_nominal_object_return")
    module.identity = lambda value: value
    monkeypatch.setitem(sys.modules, "interop_nominal_object_return", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_nominal_object_return", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "identity",
            "parameters": [{"name": "value", "type": "Object[Counter]"}],
            "returns": "Object[Counter]",
        }],
        "objects": [
            {"name": "Counter", "methods": []},
            {"name": "Account", "methods": []},
        ],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    account = PythonObjectHandle(object(), "trusted_interface", "Account")
    with pytest.raises(InteropError, match="expected Object\\[Counter\\], got Object\\[Account\\]"):
        loaded.call("identity", account)


def test_nominal_object_type_is_preserved_for_optional_return(monkeypatch):
    module = types.ModuleType("interop_optional_nominal_object")
    module.identity = lambda value: value
    monkeypatch.setitem(sys.modules, "interop_optional_nominal_object", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_optional_nominal_object", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "identity",
            "parameters": [{"name": "value", "type": "Optional[Object[Counter]]"}],
            "returns": "Optional[Object[Counter]]",
        }],
        "objects": [{"name": "Counter", "methods": []}],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    from verity.interop import PythonObjectHandle

    counter = PythonObjectHandle(object(), "trusted_interface", "Counter")
    returned = loaded.call("identity", counter)
    assert returned is not counter
    assert returned._value is counter._value
    assert returned.object_type == "Counter"
    assert loaded.call("identity", None) is None



def test_external_resource_return_is_adopted_and_explicitly_closed(monkeypatch):
    from verity.interop import PythonResourceHandle

    class Resource:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    raw = Resource()
    module = types.ModuleType("interop_resource_return")
    module.open_resource = lambda: raw
    monkeypatch.setitem(sys.modules, "interop_resource_return", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_resource_return", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "open_resource", "parameters": [], "returns": "Resource",
            "effect": "io",
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    handle = loaded.call("open_resource")
    assert isinstance(handle, PythonResourceHandle)
    assert handle.state == "owned"
    assert handle._borrow() is raw
    handle.close()
    assert raw.closed
    assert handle.state == "closed"


def test_optional_external_resource_return_preserves_none_and_adopts_values(monkeypatch):
    class Resource:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    raw = Resource()
    module = types.ModuleType("interop_optional_resource_return")
    module.open_resource = lambda present: raw if present else None
    monkeypatch.setitem(sys.modules, "interop_optional_resource_return", module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_optional_resource_return", "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "open_resource",
            "parameters": [{"name": "present", "type": "Bool"}],
            "returns": "Optional[Resource]", "effect": "io",
        }],
    }
    loaded = load_python_module(InteropManifest.from_data(data))
    assert loaded.call("open_resource", False) is None
    handle = loaded.call("open_resource", True)
    handle.close()
    assert raw.closed



def test_external_module_import_failure_redacts_exception_message(monkeypatch):
    def fail_import(name):
        raise RuntimeError("token=secret-value /private/config.json")

    monkeypatch.setattr("verity.interop.importlib.import_module", fail_import)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": "interop_import_failure", "trust": "unverified_dependency",
        "dependencies": [], "functions": [],
    }
    with pytest.raises(InteropError) as captured:
        load_python_module(InteropManifest.from_data(data))
    assert str(captured.value) == (
        "failed to import external module 'interop_import_failure' (RuntimeError)"
    )
    assert "secret-value" not in str(captured.value)
    assert "/private/config.json" not in str(captured.value)


def test_resource_scope_closes_in_reverse_order_and_skips_consumed_handles():
    from verity.interop import PythonResourceScope

    closed = []
    scope = PythonResourceScope()
    first = scope.adopt("first", lambda value: closed.append(value))
    second = scope.adopt("second", lambda value: closed.append(value))
    moved = scope.adopt("transferred", lambda value: closed.append(value))
    moved._move()

    with scope:
        assert first.state == "owned"
        assert second.state == "owned"
    assert closed == ["second", "first"]
    assert moved.state == "moved"
    scope.close()
    assert closed == ["second", "first"]


def test_resource_scope_closes_everything_after_a_cleanup_failure():
    from verity.interop import InteropError, PythonResourceScope

    closed = []
    scope = PythonResourceScope()
    scope.adopt("first", lambda value: closed.append(value))

    def fail(value):
        closed.append(value)
        raise RuntimeError("private detail")

    scope.adopt("second", fail)
    scope.adopt("third", lambda value: closed.append(value))
    with pytest.raises(InteropError, match="cleanup failed \\(RuntimeError\\)") as error:
        scope.close()
    assert "private detail" not in str(error.value)
    assert closed == ["third", "second", "first"]


def test_resource_scope_rejects_duplicate_and_post_close_registration():
    from verity.interop import InteropError, PythonResourceScope, create_python_resource

    scope = PythonResourceScope()
    resource = create_python_resource(object(), lambda value: None)
    scope.own(resource)
    with pytest.raises(InteropError, match="already owned"):
        scope.own(resource)
    scope.close()
    with pytest.raises(InteropError, match="scope is closed"):
        scope.own(create_python_resource(object(), lambda value: None))



def test_dependency_platform_markers_are_validated_and_round_trip():
    from verity.interop import PythonDependency

    dependency = PythonDependency.from_data({
        "distribution": "sample-pkg",
        "version": ">=1.0",
        "module": "interop_marked",
        "marker": "sys_platform == 'never-a-platform'",
    })
    assert dependency.marker == "sys_platform == 'never-a-platform'"
    assert dependency.applies_to_current_environment() is False
    with pytest.raises(InteropError, match="invalid dependency platform marker"):
        PythonDependency.from_data({
            "distribution": "sample-pkg",
            "version": ">=1.0",
            "module": "interop_marked",
            "marker": "this is not a valid marker",
        })


def test_dependency_lock_skips_inactive_platform_dependencies(monkeypatch):
    from verity.interop import create_dependency_lock

    contract = InteropManifest.from_data({
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "interop_marked",
        "trust": "unverified_dependency",
        "dependencies": [{
            "distribution": "sample-pkg",
            "version": ">=1.0",
            "module": "interop_marked",
            "marker": "sys_platform == 'never-a-platform'",
        }],
        "functions": [],
    })

    def unexpected_lookup(_name):
        raise AssertionError("inactive platform dependency must not be inspected")

    monkeypatch.setattr("verity.interop.importlib.metadata.version", unexpected_lookup)
    lock = create_dependency_lock(contract)
    assert lock.to_data()["dependencies"] == []


def test_callback_scope_invalidates_callbacks_in_reverse_order():
    from verity.interop import PythonCallbackScope

    scope = PythonCallbackScope()
    events = []
    first = scope.create(lambda value: events.append(("first", value)) or value, ("Int",), "Int")
    second = scope.create(lambda value: events.append(("second", value)) or value, ("Int",), "Int")
    assert first(1) == 1
    assert second(2) == 2
    scope.close()
    assert first.closed and second.closed
    with pytest.raises(InteropError, match="callback is closed"):
        first(3)
    scope.close()


def test_callback_scope_rejects_duplicate_and_post_close_registration():
    from verity.interop import PythonCallbackScope, create_python_callback

    scope = PythonCallbackScope()
    callback = create_python_callback(lambda value: value, ("Int",), "Int")
    scope.own(callback)
    with pytest.raises(InteropError, match="already registered"):
        scope.own(callback)
    scope.close()
    with pytest.raises(InteropError, match="scope is closed"):
        scope.own(create_python_callback(lambda value: value, ("Int",), "Int"))


def test_callback_scope_closes_callbacks_on_context_exit():
    from verity.interop import PythonCallbackScope

    with PythonCallbackScope() as scope:
        callback = scope.create(lambda: 7, (), "Int")
        assert callback() == 7
    assert callback.closed


def test_result_style_external_calls_only_convert_declared_errors(monkeypatch):
    from verity.interop import ExternalErr, ExternalOk

    module = types.ModuleType("interop_result_fixture")

    def divide(left, right):
        if right == -1:
            raise RuntimeError("undeclared")
        return left // right

    module.add = divide
    monkeypatch.setitem(sys.modules, module.__name__, module)
    data = {
        "schema": "verity-python-interop", "schema_version": "1.0",
        "module": module.__name__, "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "add", "parameters": [
                {"name": "left", "type": "Int"}, {"name": "right", "type": "Int"}
            ], "returns": "Int", "exceptions": {"ZeroDivisionError": "DIV_ZERO"},
        }],
    }
    function = load_python_module(InteropManifest.from_data(data)).functions["add"]
    assert function.call_result(8, 2) == ExternalOk(4)
    assert function.call_result(8, 0) == ExternalErr("DIV_ZERO")
    with pytest.raises(InteropError, match="RuntimeError"):
        function.call_result(8, -1)
    with pytest.raises(InteropError, match="expected Int"):
        function.call_result(True, 2)



def test_callback_scope_closes_callbacks_when_body_raises():
    from verity.interop import InteropError, PythonCallbackScope

    callback = None
    with pytest.raises(RuntimeError, match="body failure"), PythonCallbackScope() as scope:
        callback = scope.create(lambda: 1, (), "Int")
        raise RuntimeError("body failure")

    assert callback is not None and callback.closed
    with pytest.raises(InteropError, match="callback is closed"):
        callback()


def test_callback_scope_rejects_adopting_a_closed_callback():
    from verity.interop import InteropError, PythonCallbackScope, create_python_callback

    callback = create_python_callback(lambda: 1, (), "Int")
    callback.close()
    with PythonCallbackScope() as scope, pytest.raises(InteropError, match="closed callback"):
        scope.own(callback)


def test_callback_scope_is_idempotent_after_context_exit():
    from verity.interop import PythonCallbackScope

    scope = PythonCallbackScope()
    callback = scope.create(lambda: 5, (), "Int")
    with scope:
        assert callback() == 5
    scope.close()
    assert callback.closed


def test_resource_cannot_be_owned_by_two_scopes():
    from verity.interop import InteropError, PythonResourceScope, create_python_resource

    closed = []
    resource = create_python_resource("value", closed.append)
    with PythonResourceScope() as first, PythonResourceScope() as second:
        first.own(resource)
        with pytest.raises(InteropError, match="already owned"):
            second.own(resource)
        second.close()
        assert resource.state == "owned"
    assert closed == ["value"]
    assert resource.state == "closed"


def test_callback_cannot_be_owned_by_two_scopes():
    from verity.interop import InteropError, PythonCallbackScope, create_python_callback

    callback = create_python_callback(lambda: 7, (), "Int")
    with PythonCallbackScope() as first, PythonCallbackScope() as second:
        first.own(callback)
        with pytest.raises(InteropError, match="already registered"):
            second.own(callback)
        second.close()
        assert callback() == 7
    assert callback.closed


def test_task_scope_closes_coroutine_when_group_rejects_it():
    import inspect

    from verity.interop import PythonTaskScope

    class RejectingGroup:
        def create_task(self, coroutine, *, name=None):
            raise RuntimeError("group is shutting down")

    async def child():
        return 1

    scope = PythonTaskScope()
    scope._entered = True
    scope._group = RejectingGroup()
    coroutine = child()
    with pytest.raises(RuntimeError, match="shutting down"):
        scope.create_task(coroutine)
    assert inspect.getcoroutinestate(coroutine) == inspect.CORO_CLOSED
