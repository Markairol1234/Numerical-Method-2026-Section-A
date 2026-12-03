"""Versioned JSON protocol `frame-solver/1` between the workbench and the separate solver
process (Path B, Stage 0).

Standard library only. Messages are plain JSON objects:

  request  = {"protocol": "frame-solver/1", "kind": "request", "request_id": <text>,
              "model": <model>}
  response = {"protocol": "frame-solver/1", "kind": "response", "request_id": <text>,
              "status": "OK" | "REJECTED" | "ERROR", "diagnostics": [<diagnostic>...],
              "results": <object> (status OK) | null (otherwise), ["worker": {...}]}
  model    = {"name", "frame": "REV03_YUP", "units": SI_UNITS, "nodes", "materials",
              "sections", "members", "supports", "load_cases", "loads"}   (see *_FIELDS)

Rules
- Every object has a closed set of fields: missing and unknown fields are rejected.
- Numbers must be finite; booleans are never numbers; NaN / Infinity are rejected both
  when encoding and when decoding. Duplicate JSON keys are rejected.
- Encoding is canonical (sorted keys) and numerically exact: Python's shortest repr of a
  float is written and read back to the identical value.
- All quantities are SI, in the Y-up frame "REV03_YUP"; unknown values are not
  representable in a request except material density (null = unknown, not zero).
- Stage 0 defines the response envelope; the contents of `results` are only checked for
  their top-level keys here (later stages define them).
No structural calculation happens in this module.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

PROTOCOL = "frame-solver/1"
FRAME = "REV03_YUP"
SI_UNITS: Dict[str, str] = {"length": "m", "force": "N", "moment": "N*m", "stress": "Pa",
                            "area": "m2", "inertia": "m4", "angle": "rad", "line_force": "N/m",
                            "density": "kg/m3"}
STATUSES = ("OK", "REJECTED", "ERROR")
MAX_MESSAGE_BYTES = 8_000_000
MAX_ID_LENGTH = 128

NODAL, UNIFORM, POINT = "nodal", "member_uniform", "member_point"
LOAD_KINDS = (NODAL, UNIFORM, POINT)
NODAL_DIRECTIONS = ("FX", "FY", "FZ", "MX", "MY", "MZ")
GLOBAL_AXES, LOCAL_AXES = ("X", "Y", "Z"), ("x", "y", "z")
SYSTEMS = ("global", "local")
RESULT_KEYS = ("displacements", "reactions", "end_forces", "interior", "equilibrium", "stability")

REQUEST_FIELDS = ("protocol", "kind", "request_id", "model")
RESPONSE_FIELDS = ("protocol", "kind", "request_id", "status", "diagnostics", "results")
RESPONSE_OPTIONAL = ("worker",)
MODEL_FIELDS = ("name", "frame", "units", "nodes", "materials", "sections", "members",
                "supports", "load_cases", "loads")
NODE_FIELDS = ("id", "xyz")
MATERIAL_FIELDS = ("id", "E", "G", "density")
SECTION_FIELDS = ("id", "A", "I_strong", "I_weak", "J")
MEMBER_FIELDS = ("id", "i", "j", "material", "section", "beta", "release_i", "release_j")
SUPPORT_FIELDS = ("node", "restraints")
LOAD_CASE_FIELDS = ("id",)
LOAD_FIELDS = ("id", "case", "kind", "direction", "system", "value", "target", "position")
DIAGNOSTIC_FIELDS = ("code", "location", "message")
WORKER_FIELDS = ("version", "loaded_modules")


@dataclass(frozen=True)
class Diagnostic:
    code: str
    location: str
    message: str

    def as_dict(self) -> dict:
        return {"code": self.code, "location": self.location, "message": self.message}


class ProtocolError(ValueError):
    """Raised by encode_* / decode_*; `diagnostics` lists every problem found."""

    def __init__(self, diagnostics: Sequence[Diagnostic]):
        self.diagnostics = tuple(diagnostics)
        super().__init__("; ".join(f"{d.code} {d.location}: {d.message}" for d in self.diagnostics))


# ---------------------------------------------------------------- small type predicates
def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_text(v, limit: int = MAX_ID_LENGTH) -> bool:
    return isinstance(v, str) and v.strip() != "" and v == v.strip() and len(v) <= limit


def _flags(v) -> bool:
    return isinstance(v, list) and len(v) == 6 and all(isinstance(x, bool) for x in v)


def _walk_non_finite(obj, path: str, add) -> None:
    if isinstance(obj, float) and not math.isfinite(obj):
        add("FP109", path, f"non-finite number {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _walk_non_finite(v, f"{path}.{k}", add)
    elif isinstance(obj, (list, tuple)):
        for k, v in enumerate(obj):
            _walk_non_finite(v, f"{path}[{k}]", add)


def _closed(obj: dict, required: Sequence[str], optional: Sequence[str], path: str, add,
            missing_code: str, unknown_code: str) -> None:
    for f in required:
        if f not in obj:
            add(missing_code, path, f"missing field {f!r}")
    for f in obj:
        if f not in required and f not in optional:
            add(unknown_code, path, f"unknown field {f!r}")


# ---------------------------------------------------------------- model validation
def validate_model(model) -> Tuple[Diagnostic, ...]:
    """Structure, types, enumerations, physical sanity and references of a model object."""
    out: List[Diagnostic] = []

    def add(code, loc, msg):
        out.append(Diagnostic(code, loc, msg))

    if not isinstance(model, dict):
        add("FP201", "model", "model must be a JSON object")
        return tuple(out)
    _closed(model, MODEL_FIELDS, (), "model", add, "FP202", "FP203")
    if "name" in model and not _is_text(model["name"]):
        add("FP201", "model.name", "name must be non-empty text")
    if "frame" in model and model["frame"] != FRAME:
        add("FP210", "model.frame", f"frame must be {FRAME!r}, got {model['frame']!r}")
    if "units" in model:
        if not isinstance(model["units"], dict):
            add("FP201", "model.units", "units must be an object")
        elif model["units"] != SI_UNITS:
            add("FP210", "model.units", f"units must be exactly {SI_UNITS!r}")

    def items(key, fields, optional=()):
        seq = model.get(key)
        if key in model and not isinstance(seq, list):
            add("FP201", f"model.{key}", f"{key} must be a list")
            return []
        good = []
        for k, it in enumerate(seq or []):
            loc = f"model.{key}[{k}]"
            if not isinstance(it, dict):
                add("FP201", loc, "entry must be an object")
                continue
            _closed(it, fields, optional, loc, add, "FP202", "FP203")
            good.append((loc, it))
        return good

    def dup(entries, field, label):
        seen = set()
        for loc, it in entries:
            v = it.get(field)
            key = (type(v).__name__, v) if isinstance(v, (int, str)) else None
            if key is not None and key in seen:
                add("FP204", loc, f"duplicate {label} {v!r}")
            if key is not None:
                seen.add(key)

    # nodes
    nodes = items("nodes", NODE_FIELDS)
    xyz: Dict[int, Tuple[float, float, float]] = {}
    for loc, n in nodes:
        if "id" in n and not _is_int(n["id"]):
            add("FP201", f"{loc}.id", "node id must be an integer")
        if "xyz" in n:
            p = n["xyz"]
            if not (isinstance(p, list) and len(p) == 3 and all(_is_num(c) for c in p)):
                add("FP201", f"{loc}.xyz", "xyz must be three finite numbers")
            elif _is_int(n.get("id")):
                xyz.setdefault(n["id"], tuple(float(c) for c in p))
    dup(nodes, "id", "node id")

    # materials
    materials = items("materials", MATERIAL_FIELDS)
    for loc, m in materials:
        if "id" in m and not _is_text(m["id"]):
            add("FP201", f"{loc}.id", "material id must be non-empty text")
        for f in ("E", "G"):
            if f in m:
                if not _is_num(m[f]):
                    add("FP201", f"{loc}.{f}", f"{f} must be a finite number")
                elif m[f] <= 0:
                    add("FP208", f"{loc}.{f}", f"{f} must be greater than zero")
        if "density" in m and m["density"] is not None:
            if not _is_num(m["density"]):
                add("FP201", f"{loc}.density", "density must be a finite number or null (unknown)")
            elif m["density"] <= 0:
                add("FP208", f"{loc}.density", "density must be greater than zero")
    dup(materials, "id", "material id")

    # sections
    sections = items("sections", SECTION_FIELDS)
    for loc, s in sections:
        if "id" in s and not _is_text(s["id"]):
            add("FP201", f"{loc}.id", "section id must be non-empty text")
        for f in ("A", "I_strong", "I_weak", "J"):
            if f in s:
                if not _is_num(s[f]):
                    add("FP201", f"{loc}.{f}", f"{f} must be a finite number")
                elif s[f] <= 0:
                    add("FP208", f"{loc}.{f}", f"{f} must be greater than zero")
    dup(sections, "id", "section id")
    mat_ids = {m.get("id") for _, m in materials}
    sec_ids = {s.get("id") for _, s in sections}

    # members
    members = items("members", MEMBER_FIELDS)
    lengths: Dict[int, float] = {}
    for loc, m in members:
        for f in ("id", "i", "j"):
            if f in m and not _is_int(m[f]):
                add("FP201", f"{loc}.{f}", f"{f} must be an integer")
        for f, pool, label in (("material", mat_ids, "material"), ("section", sec_ids, "section")):
            if f in m:
                if not _is_text(m[f]):
                    add("FP201", f"{loc}.{f}", f"{f} must be non-empty text")
                elif m[f] not in pool:
                    add("FP205", f"{loc}.{f}", f"references undefined {label} {m[f]!r}")
        if "beta" in m and not _is_num(m["beta"]):
            add("FP201", f"{loc}.beta", "beta must be a finite number (rad)")
        for f in ("release_i", "release_j"):
            if f in m and not _flags(m[f]):
                add("FP207", f"{loc}.{f}", f"{f} must be six booleans (N, Vy, Vz, T, My, Mz)")
        ends_ok = True
        for f in ("i", "j"):
            if _is_int(m.get(f)) and m[f] not in xyz:
                add("FP205", f"{loc}.{f}", f"references undefined node {m[f]!r}")
                ends_ok = False
        if _is_int(m.get("i")) and _is_int(m.get("j")):
            if m["i"] == m["j"]:
                add("FP209", loc, "member starts and ends at the same node")
            elif ends_ok:
                a, b = xyz[m["i"]], xyz[m["j"]]
                length = math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2])
                if length == 0.0:
                    add("FP209", loc, "member has zero length")
                elif _is_int(m.get("id")):
                    lengths.setdefault(m["id"], length)
    dup(members, "id", "member id")

    # supports
    supports = items("supports", SUPPORT_FIELDS)
    for loc, s in supports:
        if "node" in s:
            if not _is_int(s["node"]):
                add("FP201", f"{loc}.node", "node must be an integer")
            elif s["node"] not in xyz:
                add("FP205", f"{loc}.node", f"support on undefined node {s['node']!r}")
        if "restraints" in s and not _flags(s["restraints"]):
            add("FP207", f"{loc}.restraints", "restraints must be six booleans (UX, UY, UZ, RX, RY, RZ)")
    dup(supports, "node", "support node")

    # load cases and loads
    cases = items("load_cases", LOAD_CASE_FIELDS)
    for loc, c in cases:
        if "id" in c and not _is_text(c["id"]):
            add("FP201", f"{loc}.id", "load case id must be non-empty text")
    dup(cases, "id", "load case id")
    case_ids = {c.get("id") for _, c in cases}
    member_ids = {m.get("id") for _, m in members if _is_int(m.get("id"))}
    loads = items("loads", LOAD_FIELDS)
    for loc, ld in loads:
        if "id" in ld and not _is_text(ld["id"]):
            add("FP201", f"{loc}.id", "load id must be non-empty text")
        if "case" in ld and ld["case"] not in case_ids:
            add("FP205", f"{loc}.case", f"references undefined load case {ld['case']!r}")
        kind, system = ld.get("kind"), ld.get("system")
        if "kind" in ld and kind not in LOAD_KINDS:
            add("FP206", f"{loc}.kind", f"kind must be one of {LOAD_KINDS}")
        if "system" in ld and system not in SYSTEMS:
            add("FP206", f"{loc}.system", f"system must be one of {SYSTEMS}")
        if "direction" in ld:
            if kind == NODAL:
                if ld["direction"] not in NODAL_DIRECTIONS:
                    add("FP206", f"{loc}.direction", f"nodal direction must be one of {NODAL_DIRECTIONS}")
                if system != "global":
                    add("FP206", f"{loc}.system", "nodal loads are given in the global system")
            elif kind in (UNIFORM, POINT) and system in SYSTEMS:
                axes = GLOBAL_AXES if system == "global" else LOCAL_AXES
                if ld["direction"] not in axes:
                    add("FP206", f"{loc}.direction", f"{system} direction must be one of {axes}")
        if "value" in ld and not _is_num(ld["value"]):
            add("FP201", f"{loc}.value", "value must be a finite number")
        if "target" in ld:
            if not _is_int(ld["target"]):
                add("FP201", f"{loc}.target", "target must be an integer")
            elif kind == NODAL and ld["target"] not in xyz:
                add("FP205", f"{loc}.target", f"nodal load on undefined node {ld['target']!r}")
            elif kind in (UNIFORM, POINT) and ld["target"] not in member_ids:
                add("FP205", f"{loc}.target", f"member load on undefined member {ld['target']!r}")
        if "position" in ld:
            pos = ld["position"]
            if kind == POINT:
                if not _is_num(pos):
                    add("FP201", f"{loc}.position", "a point load needs a finite position (m)")
                else:
                    length = lengths.get(ld.get("target"))
                    if pos < 0 or (length is not None and pos > length):
                        add("FP208", f"{loc}.position", "position lies outside the member")
            elif kind in (NODAL, UNIFORM) and pos is not None:
                add("FP201", f"{loc}.position", "position must be null for this load kind")
    dup(loads, "id", "load id")
    _walk_non_finite(model, "model", add)
    return tuple(out)


# ---------------------------------------------------------------- requests
def build_request(model: dict, request_id: str) -> dict:
    return {"protocol": PROTOCOL, "kind": "request", "request_id": request_id, "model": model}


def validate_request(obj) -> Tuple[Diagnostic, ...]:
    out: List[Diagnostic] = []

    def add(code, loc, msg):
        out.append(Diagnostic(code, loc, msg))

    if not isinstance(obj, dict):
        return (Diagnostic("FP102", "", "a request must be a JSON object"),)
    if obj.get("protocol") != PROTOCOL:
        add("FP103", "protocol", f"unsupported or missing protocol {obj.get('protocol')!r}; "
            f"expected {PROTOCOL!r}")
    _closed(obj, [f for f in REQUEST_FIELDS if f != "protocol"], ("protocol",), "", add,
            "FP106", "FP105")
    if "kind" in obj and obj["kind"] != "request":
        add("FP104", "kind", f"kind must be 'request', got {obj['kind']!r}")
    if "request_id" in obj and not _is_text(obj["request_id"]):
        add("FP107", "request_id", "request_id must be non-empty text (at most 128 characters)")
    if "model" in obj:
        out.extend(validate_model(obj["model"]))
    return tuple(out)


# ---------------------------------------------------------------- responses
def build_response(request_id: str, status: str, diagnostics: Sequence[Diagnostic] = (),
                   results: Optional[dict] = None, worker: Optional[dict] = None) -> dict:
    out = {"protocol": PROTOCOL, "kind": "response", "request_id": request_id, "status": status,
           "diagnostics": [d.as_dict() for d in diagnostics], "results": results}
    if worker is not None:
        out["worker"] = worker
    return out


def validate_response(obj) -> Tuple[Diagnostic, ...]:
    out: List[Diagnostic] = []

    def add(code, loc, msg):
        out.append(Diagnostic(code, loc, msg))

    if not isinstance(obj, dict):
        return (Diagnostic("FP102", "", "a response must be a JSON object"),)
    if obj.get("protocol") != PROTOCOL:
        add("FP103", "protocol", f"unsupported or missing protocol {obj.get('protocol')!r}")
    _closed(obj, [f for f in RESPONSE_FIELDS if f != "protocol"], RESPONSE_OPTIONAL + ("protocol",),
            "", add, "FP106", "FP105")
    if "kind" in obj and obj["kind"] != "response":
        add("FP104", "kind", f"kind must be 'response', got {obj['kind']!r}")
    if "request_id" in obj and not _is_text(obj["request_id"]):
        add("FP107", "request_id", "request_id must be non-empty text")
    status = obj.get("status")
    if "status" in obj and status not in STATUSES:
        add("FP301", "status", f"status must be one of {STATUSES}")
    diags = obj.get("diagnostics")
    if "diagnostics" in obj:
        if not isinstance(diags, list) or not all(
                isinstance(d, dict) and set(d) == set(DIAGNOSTIC_FIELDS) and _is_text(d["code"], 32)
                and isinstance(d["location"], str) and _is_text(d["message"], 10_000) for d in diags):
            add("FP303", "diagnostics", "diagnostics must be a list of {code, location, message}")
        elif status in ("REJECTED", "ERROR") and not diags:
            add("FP303", "diagnostics", f"status {status} needs at least one diagnostic")
    if "results" in obj:
        res = obj["results"]
        if status == "OK":
            if not (isinstance(res, dict) and set(res) <= set(RESULT_KEYS)
                    and all(isinstance(v, dict) for v in res.values())):
                add("FP302", "results", f"results must be an object with keys from {RESULT_KEYS}")
        elif status in ("REJECTED", "ERROR") and res is not None:
            add("FP302", "results", "results must be null unless status is OK")
    if "worker" in obj:
        w = obj["worker"]
        if not (isinstance(w, dict) and set(w) == set(WORKER_FIELDS) and _is_text(w["version"])
                and isinstance(w["loaded_modules"], list)
                and all(isinstance(m, str) for m in w["loaded_modules"])):
            add("FP201", "worker", "worker must be {version, loaded_modules}")
    _walk_non_finite(obj, "response", add)
    return tuple(out)


# ---------------------------------------------------------------- encoding / decoding
class _Duplicate(Exception):
    pass


class _NonFinite(Exception):
    pass


def _pairs(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise _Duplicate(k)
        out[k] = v
    return out


def _reject_constant(name):
    raise _NonFinite(name)


def _parse(text) -> dict:
    if isinstance(text, (bytes, bytearray)):
        if len(text) > MAX_MESSAGE_BYTES:
            raise ProtocolError([Diagnostic("FP110", "", "message too large")])
        try:
            text = bytes(text).decode("utf-8")
        except UnicodeDecodeError:
            raise ProtocolError([Diagnostic("FP110", "", "message is not valid UTF-8")]) from None
    if not isinstance(text, str):
        raise ProtocolError([Diagnostic("FP110", "", f"message must be text, got {type(text).__name__}")])
    if len(text.encode("utf-8")) > MAX_MESSAGE_BYTES:
        raise ProtocolError([Diagnostic("FP110", "", f"message larger than {MAX_MESSAGE_BYTES} bytes")])
    try:
        obj = json.loads(text, object_pairs_hook=_pairs, parse_constant=_reject_constant)
    except _Duplicate as exc:
        raise ProtocolError([Diagnostic("FP108", "", f"duplicate key {exc.args[0]!r}")]) from None
    except _NonFinite as exc:
        raise ProtocolError([Diagnostic("FP109", "", f"non-finite literal {exc.args[0]}")]) from None
    except (ValueError, RecursionError) as exc:
        raise ProtocolError([Diagnostic("FP101", "", f"invalid JSON: {exc}")]) from None
    if not isinstance(obj, dict):
        raise ProtocolError([Diagnostic("FP102", "", "message must be a JSON object")])
    return obj


def _dump(obj) -> str:
    return json.dumps(obj, sort_keys=True, allow_nan=False, ensure_ascii=True, separators=(", ", ": "))


def encode_request(obj: dict) -> str:
    diags = validate_request(obj)
    if diags:
        raise ProtocolError(diags)
    return _dump(obj)


def decode_request(text) -> dict:
    obj = _parse(text)
    diags = validate_request(obj)
    if diags:
        raise ProtocolError(diags)
    return obj


def encode_response(obj: dict) -> str:
    diags = validate_response(obj)
    if diags:
        raise ProtocolError(diags)
    return _dump(obj)


def decode_response(text, expected_request_id: Optional[str] = None) -> dict:
    obj = _parse(text)
    diags = list(validate_response(obj))
    if expected_request_id is not None and obj.get("request_id") != expected_request_id:
        diags.append(Diagnostic("FP107", "request_id", f"response is for {obj.get('request_id')!r}, "
                                f"expected {expected_request_id!r}"))
    if diags:
        raise ProtocolError(diags)
    return obj
