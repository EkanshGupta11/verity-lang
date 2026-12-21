"""Fail-closed security analysis over the explicit Verity Security IR v1."""
from __future__ import annotations

import hashlib
import json
import posixpath
from collections import deque
from dataclasses import dataclass, field
from typing import Any

SCHEMA = "verity-security-ir"
VERSION = "1.0"
SANITIZERS = {
    "verity.html_escape": "html_text",
    "verity.url_component_encode": "url_component",
    "verity.shell_arg": "shell_argument",
}
SINKS = {"html", "url", "shell", "sql", "path", "exec", "public", "network"}
OPS = {"source", "constant", "assign", "transform", "validate", "sanitize",
       "sink", "resource_open", "resource_use", "resource_close",
       "capability_grant", "authorize", "declassify"}


class SecurityIRError(ValueError):
    pass


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    status: str
    message: str
    block: str
    instruction: str
    variable: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_data(self):
        return {"code": self.code, "severity": self.severity, "status": self.status,
                "message": self.message, "block": self.block, "instruction": self.instruction,
                "variable": self.variable, "details": self.details}


@dataclass(frozen=True)
class Value:
    taints: frozenset[str] = frozenset()
    secrets: frozenset[str] = frozenset()
    validated: frozenset[str] = frozenset()
    sanitized: frozenset[str] = frozenset()

    def join(self, other):
        return Value(self.taints | other.taints, self.secrets | other.secrets,
                     self.validated & other.validated, self.sanitized & other.sanitized)


@dataclass
class State:
    values: dict[str, Value] = field(default_factory=dict)
    resources: dict[str, str] = field(default_factory=dict)
    capabilities: dict[str, frozenset[str]] = field(default_factory=dict)
    control: Value = Value()

    def clone(self):
        return State(dict(self.values), dict(self.resources), dict(self.capabilities), self.control)

    def join(self, other):
        keys = self.values.keys() | other.values.keys()
        vals = {k: self.values.get(k, Value()).join(other.values.get(k, Value())) for k in keys}
        rkeys = self.resources.keys() | other.resources.keys()
        resources = {k: self.resources.get(k) if self.resources.get(k) == other.resources.get(k)
                     else "unknown" for k in rkeys}
        ckeys = self.capabilities.keys() | other.capabilities.keys()
        caps = {k: self.capabilities.get(k, frozenset()) & other.capabilities.get(k, frozenset())
                for k in ckeys}
        return State(vals, resources, caps, self.control.join(other.control))


@dataclass(frozen=True)
class SecurityReport:
    status: str
    findings: tuple[Finding, ...]
    analyzed_blocks: tuple[str, ...]
    unsupported: tuple[str, ...]
    source_sha256: str | None = None
    security_ir_sha256: str | None = None

    def to_data(self):
        bindings = {}
        if self.source_sha256 is not None:
            bindings["source_sha256"] = self.source_sha256
        if self.security_ir_sha256 is not None:
            bindings["security_ir_sha256"] = self.security_ir_sha256
        return {"schema": "verity-security-report", "schema_version": VERSION,
                "status": self.status, "findings": [f.to_data() for f in self.findings],
                "analyzed_blocks": list(self.analyzed_blocks),
                "unsupported": list(self.unsupported), "bindings": bindings,
                "disclaimer": "Results cover only the supplied explicit Security IR profile; hashes bind artifacts but are not proof certificates."}

    def to_json(self):
        return json.dumps(self.to_data(), sort_keys=True)


def analyze_security_ir(data: dict[str, Any]) -> SecurityReport:
    """Analyze Security IR v1. Unsupported behavior always makes the result UNKNOWN."""
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise SecurityIRError(f"expected schema {SCHEMA!r}")
    if data.get("schema_version") != VERSION:
        raise SecurityIRError(f"unsupported schema version: {data.get('schema_version')!r}")
    allowed_roots = {
        "schema", "schema_version", "entry", "blocks", "trusted_sources",
        "trusted_validators", "parameterized_apis", "declassifications",
        "capability_grants", "secret_channels",
    }
    unknown_roots = set(data) - allowed_roots
    if unknown_roots:
        raise SecurityIRError("unknown Security IR root field(s): " + ", ".join(sorted(map(str, unknown_roots))))
    try:
        canonical_ir = json.dumps(
            data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
    except (TypeError, ValueError) as exc:
        raise SecurityIRError(f"Security IR must contain only JSON values: {exc}") from exc
    raw = data.get("blocks")
    if not isinstance(raw, list) or not raw:
        raise SecurityIRError("blocks must be a non-empty array")
    blocks = {}
    for block in raw:
        if not isinstance(block, dict) or not isinstance(block.get("id"), str):
            raise SecurityIRError("each block requires a string id")
        bid = block["id"]
        if bid in blocks:
            raise SecurityIRError(f"duplicate block id: {bid}")
        ins, succ = block.get("instructions", []), block.get("successors", [])
        if not isinstance(ins, list) or any(not isinstance(x, dict) for x in ins):
            raise SecurityIRError(f"{bid}: instructions must be objects")
        if not isinstance(succ, list):
            raise SecurityIRError(f"{bid}: successors must be an array")
        edges = []
        for edge in succ:
            if isinstance(edge, str):
                edges.append((edge, None))
            elif isinstance(edge, dict) and isinstance(edge.get("target"), str) and (
                edge.get("condition") is None or isinstance(edge.get("condition"), str)
            ):
                edges.append((edge["target"], edge.get("condition")))
            else:
                raise SecurityIRError(f"{bid}: malformed successor edge")
        blocks[bid] = (ins, edges)
    entry = data.get("entry")
    if not isinstance(entry, str) or entry not in blocks:
        raise SecurityIRError("entry must name an existing block")
    for bid, (_, edges) in blocks.items():
        if any(target not in blocks for target, _ in edges):
            raise SecurityIRError(f"{bid}: unknown successor")

    findings, unsupported, analyzed = [], [], set()
    incoming, outgoing, queue, visits = {entry: State()}, {}, deque([entry]), {}
    def emit(code, bid, iid, message, var=None, details=None):
        f = Finding(code, "error", "FAILED", message, bid, iid, var, details or {})
        if f not in findings:
            findings.append(f)

    while queue:
        bid = queue.popleft()
        visits[bid] = visits.get(bid, 0) + 1
        if visits[bid] > max(8, len(blocks) * 4):
            unsupported.append(f"{bid}: bounded dataflow iteration limit exceeded")
            continue
        analyzed.add(bid)
        state = incoming[bid].clone()
        instructions, successors = blocks[bid]
        for n, inst in enumerate(instructions):
            op, iid = inst.get("op"), str(inst.get("id", f"{bid}:{n}"))
            if not isinstance(op, str) or op not in OPS:
                unsupported.append(f"{bid}/{iid}: unsupported operation {op!r}")
                continue
            target, inputs = inst.get("target"), inst.get("inputs", [])
            if not isinstance(inputs, list) or any(not isinstance(x, str) for x in inputs):
                unsupported.append(f"{bid}/{iid}: malformed inputs")
                continue
            vals = [state.values.get(x, Value()) for x in inputs]
            value = Value()
            for v in vals:
                value = value.join(v)
            if op == "source":
                if not isinstance(target, str):
                    unsupported.append(f"{bid}/{iid}: source requires target"); continue
                trust = inst.get("trust", "untrusted")
                origin = str(inst.get("origin", "external"))
                taint = frozenset({origin}) if trust == "untrusted" else frozenset()
                if trust == "trusted":
                    trusted_sources = data.get("trusted_sources", {})
                    domain = inst.get("domain")
                    if not isinstance(trusted_sources, dict) or trusted_sources.get(origin) != domain or not isinstance(domain, str):
                        emit("SEC-TRUST-ASSUMPTION-UNBOUND", bid, iid,
                             "trusted source is not bound to this domain in the policy root", target)
                        taint = frozenset({origin})
                elif trust != "untrusted":
                    unsupported.append(f"{bid}/{iid}: invalid source trust label {trust!r}")
                    taint = frozenset({origin})
                secret = frozenset({str(inst["secret"])}) if inst.get("secret") else frozenset()
                state.values[target] = Value(taint, secret)
            elif op == "constant":
                if isinstance(target, str): state.values[target] = Value()
                else: unsupported.append(f"{bid}/{iid}: constant requires target")
            elif op in {"assign", "transform", "validate", "sanitize", "declassify"}:
                if not isinstance(target, str) or len(vals) != 1:
                    unsupported.append(f"{bid}/{iid}: {op} requires target and one input"); continue
                v = vals[0]
                if op == "validate":
                    validator, predicate = inst.get("validator"), inst.get("predicate")
                    roots = data.get("trusted_validators", {})
                    if not isinstance(validator, str) or not isinstance(predicate, str):
                        unsupported.append(f"{bid}/{iid}: validator and predicate required")
                        state.values[target] = v
                    elif not isinstance(roots, dict) or roots.get(validator) != predicate:
                        emit("SEC-VALIDATOR-UNTRUSTED", bid, iid,
                             "validator is not bound to this exact predicate in policy root", target)
                        state.values[target] = v
                    else:
                        origin = str(inst.get("origin", "external"))
                        state.values[target] = Value(v.taints - {origin}, v.secrets,
                                                     v.validated | {validator}, v.sanitized)
                elif op == "sanitize":
                    sanitizer, context = inst.get("sanitizer"), inst.get("context")
                    if not isinstance(sanitizer, str) or SANITIZERS.get(sanitizer) != context:
                        emit("SEC-SANITIZER-CONTEXT", bid, iid,
                             "unknown sanitizer or invalid sink context", target,
                             {"sanitizer": sanitizer, "context": context})
                        state.values[target] = v
                    else:
                        state.values[target] = Value(v.taints, v.secrets, v.validated,
                                                     v.sanitized | {context})
                elif op == "declassify":
                    category, reason = inst.get("category"), inst.get("reason")
                    approved = data.get("declassifications", [])
                    if not isinstance(category, str) or not isinstance(approved, list) or category not in approved or not isinstance(reason, str) or not reason:
                        emit("SEC-DECLASSIFICATION-DENIED", bid, iid,
                             "declassification requires policy approval and a reason", target)
                        state.values[target] = v
                    else:
                        state.values[target] = Value(v.taints, v.secrets - {category},
                                                     v.validated, v.sanitized)
                else:
                    state.values[target] = v
            elif op == "sink":
                kind = inst.get("kind")
                if not isinstance(kind, str) or kind not in SINKS or not inputs:
                    unsupported.append(f"{bid}/{iid}: sink requires supported kind and inputs"); continue
                for name, v in zip(inputs, vals):
                    effective_taints = v.taints | state.control.taints
                    effective_secrets = v.secrets | state.control.secrets
                    if kind in {"shell", "exec"} and (state.control.taints or (v.taints and "shell_argument" not in v.sanitized)):
                        emit("SEC-TAINTED-COMMAND", bid, iid, "untrusted data reaches command sink", name,
                             {"origins": sorted(v.taints)})
                    if kind == "html" and (state.control.taints or (v.taints and "html_text" not in v.sanitized)):
                        emit("SEC-TAINTED-HTML", bid, iid, "untrusted data reaches HTML sink unescaped", name)
                    if kind == "url" and (state.control.taints or (v.taints and "url_component" not in v.sanitized)):
                        emit("SEC-TAINTED-URL", bid, iid, "untrusted data reaches URL sink unencoded", name)
                    if kind == "sql" and effective_taints:
                        apis = data.get("parameterized_apis", [])
                        api = inst.get("api")
                        if state.control.taints or not isinstance(apis, list) or api not in apis:
                            emit("SEC-SQL-INJECTION", bid, iid,
                                 "tainted SQL input requires a policy-registered parameterized API", name)
                    if kind == "path":
                        path, cap = inst.get("literal_path"), inst.get("directory_capability")
                        validator = inst.get("required_validator")
                        if state.control.taints or not isinstance(validator, str) or validator not in v.validated:
                            emit("SEC-PATH-UNVALIDATED", bid, iid,
                                 "path must carry evidence from the required containment validator", name)
                        if not isinstance(path, str) or not isinstance(cap, str):
                            emit("SEC-PATH-UNBOUNDED", bid, iid, "path lacks canonical containment metadata", name)
                        else:
                            action = inst.get("required_action", "read")
                            if not isinstance(action, str) or action not in state.capabilities.get(cap, frozenset()):
                                emit("SEC-PATH-CAPABILITY", bid, iid,
                                     "directory capability does not authorize the requested path action", name,
                                     {"capability": cap, "action": action})
                            normalized = posixpath.normpath(path)
                            if (path.startswith("/") or "\\" in path or "\x00" in path
                                    or (len(path) >= 2 and path[1] == ":")
                                    or normalized == ".." or normalized.startswith("../")):
                                emit("SEC-PATH-TRAVERSAL", bid, iid, "path escapes directory capability", name,
                                     {"path": path, "normalized": normalized})
                    if effective_secrets:
                        if kind == "public":
                            emit("SEC-SECRET-LEAK", bid, iid, "secret reaches public sink", name,
                                 {"categories": sorted(effective_secrets)})
                        else:
                            channel = inst.get("channel")
                            if kind == "sql":
                                channel = inst.get("api", channel)
                            channels = data.get("secret_channels", {})
                            approved = channels.get(channel) if isinstance(channels, dict) and isinstance(channel, str) else None
                            allowed_categories = (
                                set(approved) if isinstance(approved, list)
                                and all(isinstance(item, str) for item in approved) else set()
                            )
                            if not effective_secrets.issubset(allowed_categories):
                                code = "SEC-SECRET-EXFILTRATION" if kind == "network" else "SEC-SECRET-SINK"
                                emit(code, bid, iid,
                                     "secret reaches a sink without policy approval for this channel",
                                     name, {"categories": sorted(effective_secrets), "sink": kind,
                                            "channel": channel})
            elif op == "resource_open":
                if not isinstance(target, str) or target in state.resources:
                    emit("SEC-RESOURCE-OPEN", bid, iid, "missing or duplicate resource handle", str(target))
                else: state.resources[target] = "open"
            elif op in {"resource_use", "resource_close"}:
                handle = inst.get("handle")
                if not isinstance(handle, str) or state.resources.get(handle) != "open":
                    code = "SEC-RESOURCE-USE-AFTER-CLOSE" if op == "resource_use" else "SEC-RESOURCE-CLOSE"
                    emit(code, bid, iid, "resource is not definitely open", str(handle))
                elif op == "resource_close": state.resources[handle] = "closed"
            elif op == "capability_grant":
                cap, actions = inst.get("capability"), inst.get("actions", [])
                grants = data.get("capability_grants", {})
                approved_raw = grants.get(cap) if isinstance(grants, dict) and isinstance(cap, str) else None
                approved = (
                    sorted(item for item in approved_raw if isinstance(item, str))
                    if isinstance(approved_raw, list) else []
                )
                if not isinstance(cap, str) or not isinstance(actions, list) or any(not isinstance(x, str) for x in actions):
                    unsupported.append(f"{bid}/{iid}: malformed capability grant")
                elif (not isinstance(approved_raw, list)
                      or any(not isinstance(item, str) for item in approved_raw)
                      or not set(actions).issubset(set(approved_raw))):
                    emit("SEC-CAPABILITY-GRANT-UNBOUND", bid, iid,
                         "capability grant exceeds or is absent from the trusted policy root", cap,
                         {"requested": sorted(actions), "approved": approved})
                else:
                    state.capabilities[cap] = frozenset(actions)
            elif op == "authorize":
                cap, action = inst.get("capability"), inst.get("action")
                if not isinstance(cap, str) or not isinstance(action, str) or action not in state.capabilities.get(cap, frozenset()):
                    emit("SEC-AUTHORIZATION-DENIED", bid, iid,
                         "capability/action is not present on every incoming path", str(cap),
                         {"action": action})
        outgoing[bid] = state.clone()
        for nxt, condition in successors:
            edge_state = state.clone()
            if condition is not None:
                if condition not in edge_state.values:
                    unsupported.append(f"{bid}: control-flow condition {condition!r} is not defined")
                else:
                    edge_state.control = edge_state.control.join(edge_state.values[condition])
            old = incoming.get(nxt)
            merged = edge_state if old is None else old.join(edge_state)
            if old is None or merged != old:
                incoming[nxt] = merged
                queue.append(nxt)

    for bid in analyzed:
        if not blocks[bid][1]:
            for handle, status in outgoing.get(bid, incoming[bid]).resources.items():
                if status != "closed":
                    emit("SEC-RESOURCE-LEAK", bid, "exit",
                         "resource is not definitely closed on every exit", handle, {"state": status})
    status = "UNKNOWN" if unsupported else ("FAILED" if findings else "ANALYZED")
    ir_digest = hashlib.sha256(canonical_ir.encode("utf-8")).hexdigest()
    return SecurityReport(status, tuple(findings), tuple(sorted(analyzed)),
                          tuple(sorted(set(unsupported))), security_ir_sha256=ir_digest)
