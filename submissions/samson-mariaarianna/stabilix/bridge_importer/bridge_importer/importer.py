"""Geometry-only importer for a reference bridge model folder.

Reads nodes.csv, members.csv, supports.csv, model_metadata.json,
validation.json and visual_context.csv, validates the geometry and
connectivity, and returns an in-memory model whose status is always
GEOMETRY_ONLY_NOT_ANALYSIS_READY.

What this module deliberately does NOT do:
  * assign materials, sections, support restraints, releases, loads or
    combinations (the source values are kept verbatim, e.g. "UNASSIGNED",
    "TBD");
  * run, import or call any structural solver;
  * claim stability or analysis readiness (geometry checks cannot show that).

Source files are opened read-only. Their SHA-256 hashes are recorded before
and after reading, so a report can show they were not changed.
Standard library only.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

GEOMETRY_STATUS = "GEOMETRY_ONLY_NOT_ANALYSIS_READY"
IMPORTER_VERSION = "0.1.0"
ZERO_LENGTH_TOL_M = 1.0e-9

REQUIRED_FILES = ("nodes.csv", "members.csv")
OPTIONAL_FILES = ("supports.csv", "model_metadata.json", "validation.json",
                  "visual_context.csv")
NODE_COLUMNS = ("node_id", "x_m", "y_m", "z_m")
MEMBER_COLUMNS = ("member_id", "start_node", "end_node")
MEMBER_OPTIONAL_COLUMNS = ("group", "section_id", "material_id")
SUPPORT_COLUMNS = ("node_id",)

# Restraint text that does NOT define a restraint.  Anything else is kept
# verbatim but is still NOT converted into restraint flags by this importer.
UNDEFINED_RESTRAINT_VALUES = {"", "TBD", "UNKNOWN", "UNASSIGNED", "NONE"}


@dataclass
class Issue:
    severity: str        # "ERROR" | "WARNING" | "INFO"
    check: str
    message: str


@dataclass
class Node:
    node_id: int
    x: float
    y: float
    z: float
    geometry_status: Optional[str] = None


@dataclass
class Member:
    member_id: int
    start_node: int
    end_node: int
    group: Optional[str] = None
    section_id: Optional[str] = None      # verbatim from source
    material_id: Optional[str] = None     # verbatim from source
    length_m: Optional[float] = None      # computed only if both ends exist


@dataclass
class SupportLocation:
    node_id: int
    restraint_raw: Optional[str]          # verbatim from source, e.g. "TBD"
    status_raw: Optional[str]
    restraint_defined: bool = False       # False for TBD/blank/unknown


@dataclass
class GeometryModel:
    source_dir: str
    status: str = GEOMETRY_STATUS
    nodes: Dict[int, Node] = field(default_factory=dict)
    members: Dict[int, Member] = field(default_factory=dict)
    support_locations: List[SupportLocation] = field(default_factory=list)
    metadata: Optional[dict] = None
    source_validation: Optional[dict] = None
    visual_context_line_count: Optional[int] = None
    conventions: Dict[str, str] = field(default_factory=dict)
    issues: List[Issue] = field(default_factory=list)
    summary: Dict[str, object] = field(default_factory=dict)
    source_hashes_before: Dict[str, str] = field(default_factory=dict)
    source_hashes_after: Dict[str, str] = field(default_factory=dict)

    @property
    def errors(self) -> List[Issue]:
        return [i for i in self.issues if i.severity == "ERROR"]

    @property
    def geometry_checks_passed(self) -> bool:
        return not self.errors

    def add(self, severity: str, check: str, message: str) -> None:
        self.issues.append(Issue(severity, check, message))


# ---------------------------------------------------------------- helpers

def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hash_sources(src: Path) -> Dict[str, str]:
    return {name: _sha256(src / name)
            for name in REQUIRED_FILES + OPTIONAL_FILES
            if (src / name).is_file()}


def _read_csv(path: Path) -> Tuple[List[str], List[dict]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return [c.strip() for c in (reader.fieldnames or [])], rows


def _read_json(path: Path, model: GeometryModel, label: str) -> Optional[dict]:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        model.add("ERROR", f"{label}_readable", f"{path.name}: {exc}")
        return None


def _as_int(value, model, check, where) -> Optional[int]:
    text = "" if value is None else str(value).strip()
    try:
        number = float(text)
    except ValueError:
        model.add("ERROR", check, f"{where}: '{text}' is not a number")
        return None
    if not math.isfinite(number) or number != int(number):
        model.add("ERROR", check, f"{where}: '{text}' is not an integer ID")
        return None
    return int(number)


def _as_float(value, model, check, where) -> Optional[float]:
    text = "" if value is None else str(value).strip()
    try:
        number = float(text)
    except ValueError:
        model.add("ERROR", check, f"{where}: '{text}' is not numeric")
        return None
    if not math.isfinite(number):
        model.add("ERROR", check, f"{where}: '{text}' is not finite")
        return None
    return number


def _clean(value) -> Optional[str]:
    if value is None:
        return None
    return str(value).strip()


def _missing_columns(columns, required) -> List[str]:
    return [c for c in required if c not in columns]


# ---------------------------------------------------------------- loading

def _load_nodes(src: Path, model: GeometryModel) -> bool:
    columns, rows = _read_csv(src / "nodes.csv")
    missing = _missing_columns(columns, NODE_COLUMNS)
    if missing:
        model.add("ERROR", "node_columns", f"nodes.csv missing columns {missing}")
        return False
    seen = set()
    for line, row in enumerate(rows, start=2):
        where = f"nodes.csv line {line}"
        nid = _as_int(row["node_id"], model, "node_id_integer", where)
        coords = [_as_float(row[c], model, "node_coordinate_numeric",
                            f"{where} {c}") for c in ("x_m", "y_m", "z_m")]
        if nid is None or any(c is None for c in coords):
            continue
        if nid in seen:
            model.add("ERROR", "node_id_unique", f"{where}: duplicate node_id {nid}")
            continue
        seen.add(nid)
        model.nodes[nid] = Node(nid, *coords,
                                geometry_status=_clean(row.get("geometry_status")))
    return True


def _load_members(src: Path, model: GeometryModel) -> bool:
    columns, rows = _read_csv(src / "members.csv")
    missing = _missing_columns(columns, MEMBER_COLUMNS)
    if missing:
        model.add("ERROR", "member_columns", f"members.csv missing columns {missing}")
        return False
    absent = _missing_columns(columns, MEMBER_OPTIONAL_COLUMNS)
    if absent:
        model.add("WARNING", "member_optional_columns",
                  f"members.csv has no {absent} column(s); kept as None")
    seen = set()
    for line, row in enumerate(rows, start=2):
        where = f"members.csv line {line}"
        mid = _as_int(row["member_id"], model, "member_id_integer", where)
        ni = _as_int(row["start_node"], model, "member_endpoint_integer", where)
        nj = _as_int(row["end_node"], model, "member_endpoint_integer", where)
        if mid is None or ni is None or nj is None:
            continue
        if mid in seen:
            model.add("ERROR", "member_id_unique", f"{where}: duplicate member_id {mid}")
            continue
        seen.add(mid)
        model.members[mid] = Member(
            mid, ni, nj,
            group=_clean(row.get("group")),
            section_id=_clean(row.get("section_id")),
            material_id=_clean(row.get("material_id")))
    return True


def _load_supports(src: Path, model: GeometryModel) -> None:
    path = src / "supports.csv"
    if not path.is_file():
        model.add("WARNING", "supports_file", "supports.csv not found; no support locations")
        return
    columns, rows = _read_csv(path)
    missing = _missing_columns(columns, SUPPORT_COLUMNS)
    if missing:
        model.add("ERROR", "support_columns", f"supports.csv missing columns {missing}")
        return
    for line, row in enumerate(rows, start=2):
        nid = _as_int(row["node_id"], model, "support_node_integer",
                      f"supports.csv line {line}")
        if nid is None:
            continue
        raw = _clean(row.get("restraint"))
        defined = (raw or "").upper() not in UNDEFINED_RESTRAINT_VALUES
        model.support_locations.append(
            SupportLocation(nid, raw, _clean(row.get("status")), defined))
    undefined = [s.node_id for s in model.support_locations if not s.restraint_defined]
    if undefined:
        model.add("INFO", "support_restraints_undefined",
                  f"{len(undefined)} support location(s) have restraint TBD/undefined "
                  f"(nodes {undefined}); no restraints assigned")
    defined = [s.node_id for s in model.support_locations if s.restraint_defined]
    if defined:
        model.add("WARNING", "support_restraints_not_interpreted",
                  f"restraint text present at nodes {defined} but NOT converted to "
                  "restraint flags (geometry-only importer)")


def _record_conventions(model: GeometryModel) -> None:
    md = model.metadata or {}
    units = md.get("units")
    if units:
        model.conventions["length_unit"] = str(units)
        model.conventions["length_unit_basis"] = "model_metadata.json 'units'"
        if str(units).strip().lower() not in ("m", "metre", "metres", "meter", "meters"):
            model.add("WARNING", "length_unit",
                      f"metadata units '{units}' are not metres; coordinates kept as given")
    else:
        model.conventions["length_unit"] = "UNKNOWN"
        model.conventions["length_unit_basis"] = "not stated in model_metadata.json"
        model.add("WARNING", "length_unit", "model_metadata.json has no 'units'; "
                  "column names end in _m but the unit is recorded as UNKNOWN")
    text = md.get("coordinates")
    if text:
        model.conventions["coordinate_text"] = str(text)
        model.conventions["axes"] = ("X along bridge, Y transverse (stated); "
                                     "Z vertical (inferred: metadata gives Z as a "
                                     "water-level/deck datum)")
        model.conventions["vertical_axis"] = "Z"
        model.conventions["vertical_axis_basis"] = (
            "SOURCE CONVENTION inferred from model_metadata.json 'coordinates' text; "
            "not converted to any solver convention")
    else:
        model.conventions["vertical_axis"] = "UNKNOWN"
        model.conventions["vertical_axis_basis"] = "no 'coordinates' text in metadata"
        model.add("WARNING", "vertical_axis", "vertical axis not stated in metadata")
    if md.get("classification"):
        model.conventions["source_classification"] = str(md["classification"])


# ---------------------------------------------------------------- checks

def _validate(model: GeometryModel) -> None:
    nodes, members = model.nodes, model.members

    # endpoint references, self-loops, lengths
    valid_members = []
    for m in members.values():
        bad = [n for n in (m.start_node, m.end_node) if n not in nodes]
        if bad:
            model.add("ERROR", "member_endpoint_reference",
                      f"member {m.member_id} references undefined node(s) {bad}")
            continue
        if m.start_node == m.end_node:
            model.add("ERROR", "self_loop",
                      f"member {m.member_id} starts and ends at node {m.start_node}")
            continue
        a, b = nodes[m.start_node], nodes[m.end_node]
        m.length_m = math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))
        if m.length_m <= ZERO_LENGTH_TOL_M:
            model.add("ERROR", "zero_length",
                      f"member {m.member_id} has length {m.length_m:.3e} m "
                      f"(nodes {m.start_node}, {m.end_node})")
            continue
        valid_members.append(m)

    # duplicate undirected members
    pairs: Dict[Tuple[int, int], List[int]] = {}
    for m in members.values():
        if m.start_node != m.end_node:
            pairs.setdefault(tuple(sorted((m.start_node, m.end_node))), []).append(m.member_id)
    duplicates = {k: v for k, v in pairs.items() if len(v) > 1}
    for (a, b), ids in duplicates.items():
        model.add("ERROR", "duplicate_member",
                  f"members {ids} all connect nodes {a} and {b}")

    # coincident distinct nodes (informational; not merged)
    by_pos: Dict[Tuple[float, float, float], List[int]] = {}
    for n in nodes.values():
        by_pos.setdefault((round(n.x, 9), round(n.y, 9), round(n.z, 9)), []).append(n.node_id)
    coincident = [ids for ids in by_pos.values() if len(ids) > 1]
    for ids in coincident:
        model.add("WARNING", "coincident_nodes",
                  f"nodes {ids} share the same coordinates (not merged)")

    # connectivity (union-find over members with valid endpoints)
    parent = {n: n for n in nodes}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    degree = {n: 0 for n in nodes}
    for m in members.values():
        if m.start_node in nodes and m.end_node in nodes and m.start_node != m.end_node:
            parent[find(m.start_node)] = find(m.end_node)
            degree[m.start_node] += 1
            degree[m.end_node] += 1
    comps: Dict[int, int] = {}
    for n in nodes:
        root = find(n)
        comps[root] = comps.get(root, 0) + 1
    isolated = sorted(n for n, d in degree.items() if d == 0)
    if len(comps) > 1:
        model.add("ERROR", "disconnected_components",
                  f"{len(comps)} connected components, sizes "
                  f"{sorted(comps.values(), reverse=True)}")
    if isolated:
        model.add("ERROR", "isolated_nodes", f"nodes with no members: {isolated}")

    # support locations must exist
    for s in model.support_locations:
        if s.node_id not in nodes:
            model.add("ERROR", "support_node_reference",
                      f"support location references undefined node {s.node_id}")

    # consistency with the source's own validation.json (informational)
    sv = model.source_validation or {}
    for key, ours in (("nodes", len(nodes)), ("members", len(members)),
                      ("components", len(comps)),
                      ("support_locations", len(model.support_locations))):
        if key in sv and sv[key] != ours:
            model.add("WARNING", "source_validation_mismatch",
                      f"validation.json {key}={sv[key]} but importer found {ours}")

    lengths = [m.length_m for m in valid_members]
    groups: Dict[str, int] = {}
    for m in members.values():
        groups[m.group or "None"] = groups.get(m.group or "None", 0) + 1
    xs = [n.x for n in nodes.values()]
    ys = [n.y for n in nodes.values()]
    zs = [n.z for n in nodes.values()]
    model.summary = {
        "node_count": len(nodes),
        "member_count": len(members),
        "support_location_count": len(model.support_locations),
        "support_restraints_defined": sum(s.restraint_defined for s in model.support_locations),
        "connected_components": len(comps),
        "isolated_nodes": len(isolated),
        "duplicate_member_pairs": len(duplicates),
        "coincident_node_sets": len(coincident),
        "member_length_min_m": min(lengths) if lengths else None,
        "member_length_max_m": max(lengths) if lengths else None,
        "bounds_min": [min(xs), min(ys), min(zs)] if nodes else None,
        "bounds_max": [max(xs), max(ys), max(zs)] if nodes else None,
        "member_groups": dict(sorted(groups.items())),
        "section_ids": sorted({m.section_id or "None" for m in members.values()}),
        "material_ids": sorted({m.material_id or "None" for m in members.values()}),
        "visual_context_lines_excluded": model.visual_context_line_count,
    }


# ---------------------------------------------------------------- public API

def load_model(model_dir) -> GeometryModel:
    """Read and validate a model folder. Never raises for data problems;
    they are returned as issues. Raises FileNotFoundError if the folder
    does not exist."""
    src = Path(model_dir).resolve()
    if not src.is_dir():
        raise FileNotFoundError(f"model folder not found: {src}")
    model = GeometryModel(source_dir=str(src))
    model.source_hashes_before = _hash_sources(src)

    for name in REQUIRED_FILES:
        if not (src / name).is_file():
            model.add("ERROR", "required_file", f"{name} not found")
    if model.errors:
        model.source_hashes_after = _hash_sources(src)
        return model

    if (src / "model_metadata.json").is_file():
        model.metadata = _read_json(src / "model_metadata.json", model, "metadata")
    else:
        model.add("WARNING", "metadata_file", "model_metadata.json not found")
    if (src / "validation.json").is_file():
        model.source_validation = _read_json(src / "validation.json", model, "validation")
    if (src / "visual_context.csv").is_file():
        _, rows = _read_csv(src / "visual_context.csv")
        model.visual_context_line_count = len(rows)   # kept separate, not FEM

    ok_nodes = _load_nodes(src, model)
    ok_members = _load_members(src, model)
    _load_supports(src, model)
    _record_conventions(model)
    if ok_nodes and ok_members:
        _validate(model)

    model.add("INFO", "analysis_readiness",
              "Geometry checks only. Sections, materials, restraints, releases and "
              "loads are not assigned; no stiffness, mechanism or stability check "
              "was performed.")
    model.source_hashes_after = _hash_sources(src)
    if model.source_hashes_after != model.source_hashes_before:
        model.add("ERROR", "source_unchanged", "source file hashes changed during import")
    return model


def report_dict(model: GeometryModel) -> dict:
    return {
        "importer": "bridge_importer", "importer_version": IMPORTER_VERSION,
        "source_dir": model.source_dir,
        "model_name": (model.metadata or {}).get("name"),
        "status": model.status,
        "geometry_checks_passed": model.geometry_checks_passed,
        "analysis_ready": False,
        "conventions": model.conventions,
        "summary": model.summary,
        "support_locations": [asdict(s) for s in model.support_locations],
        "source_validation": model.source_validation,
        "issues": [asdict(i) for i in model.issues],
        "source_hashes_sha256": model.source_hashes_before,
        "source_unchanged": model.source_hashes_after == model.source_hashes_before,
        "not_assigned": ["materials", "sections", "support restraints",
                         "member releases", "loads", "load combinations"],
    }


def report_text(model: GeometryModel) -> str:
    d = report_dict(model)
    s = d["summary"]
    out = [
        f"GEOMETRY IMPORT REPORT - {d['model_name'] or 'unnamed model'}",
        "=" * 70,
        f"Source folder : {d['source_dir']}",
        f"Status        : {d['status']}",
        f"Geometry checks passed : {'YES' if d['geometry_checks_passed'] else 'NO'}",
        "Analysis ready         : NO (geometry only)",
        "",
        "Conventions (source, not converted):",
    ]
    out += [f"  {k}: {v}" for k, v in d["conventions"].items()]
    if s:
        out += ["", "Summary:"]
        out += [f"  {k}: {v}" for k, v in s.items()]
    out += ["", "Support locations (restraints NOT assigned):"]
    out += [f"  node {x['node_id']}: restraint='{x['restraint_raw']}' "
            f"defined={x['restraint_defined']} status='{x['status_raw']}'"
            for x in d["support_locations"]] or ["  none"]
    out += ["", "Issues:"]
    out += [f"  [{i['severity']}] {i['check']}: {i['message']}" for i in d["issues"]]
    out += ["", "Not assigned: " + ", ".join(d["not_assigned"]),
            f"Source files unchanged: {d['source_unchanged']}"]
    return "\n".join(out) + "\n"


def write_reports(model: GeometryModel, out_dir) -> Tuple[Path, Path]:
    """Write validation_report.json/.txt to out_dir. Refuses to write inside
    the source model folder."""
    out = Path(out_dir).resolve()
    src = Path(model.source_dir).resolve()
    if out == src or src in out.parents:
        raise PermissionError(f"refusing to write reports inside the source folder {src}")
    out.mkdir(parents=True, exist_ok=True)
    jpath, tpath = out / "validation_report.json", out / "validation_report.txt"
    for p in (jpath, tpath):
        if p.exists():
            raise FileExistsError(f"{p} already exists; choose a new output folder")
    jpath.write_text(json.dumps(report_dict(model), indent=2), encoding="utf-8")
    tpath.write_text(report_text(model), encoding="utf-8")
    return jpath, tpath
