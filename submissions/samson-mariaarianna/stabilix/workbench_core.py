"""Non-visual data layer for the bridge workbench (Phase 1).

Loads the Sydney Harbour Bridge through bridge_importer (read-only,
hash-checked) and prepares everything the window shows: counts, groups,
support locations, explorer tree contents, diagnostics and legend entries.
Assigns NO engineering properties and imports NO solver.

Benchmark Model Mode (2026-11-06): load_geometry_file() reads a synthetic
`bridge-geometry/1` file (read only) and builds the importer's GeometryModel records in
memory, with summaries computed here (the importer's private checks are not used).  The
result is a BridgeData with synthetic=True; the bridge path is unchanged.

Revised Bridge Mode (2026-11-07): load_revised_geometry() reads only an APPROVED conceptual
revised bridge geometry (exact file SHA-256 and geometry digest, workbench_results_file.
APPROVED_REVISIONS; currently R1) with its four support locations.  The result is a BridgeData
with synthetic=False and revision="R1"; benchmark and bridge paths are unchanged.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.dont_write_bytecode = True        # no __pycache__ in protected folders

IMPORTER_DIR = Path(__file__).resolve().parent / "bridge_importer"
BRIDGE_DIR = Path(__file__).resolve().parent / "sydney_harbour_bridge"

from bridge_importer import load_model  # noqa: E402
from bridge_importer.importer import GeometryModel, Member, Node, SupportLocation  # noqa: E402
from bridge_viewer.scene_data import STATUS_BANNER, build_scene_data  # noqa: E402

import workbench_geometry_digest as gd  # noqa: E402  (standard library only)
import workbench_results_file as wrf  # noqa: E402  (standard library only; approved revisions)

NOT_VERIFIED = ("Materials, sections, support restraints and loads are NOT assigned "
                "or verified. No structural analysis is available.")
COVERAGE = ("Conceptual arch span only (x 0–503 m). Approach spans are not "
            "modelled; pylons are visual outlines only (not structural).")
SYNTHETIC_WARNING = "SYNTHETIC BENCHMARK MODEL — NOT THE SYDNEY HARBOUR BRIDGE"
GEOMETRY_FORMAT = "bridge-geometry/1"
GEOMETRY_FRAME = "BRIDGE_ZUP"
SYNTHETIC_CLASSIFICATION = "SYNTHETIC BENCHMARK"
UNASSIGNED = "UNASSIGNED"
MAX_GEOMETRY_BYTES = 16 * 1024 * 1024


@dataclass
class BridgeData:
    model: object
    scene: object
    nodes: int
    members: int
    groups: Dict[str, int]
    supports: List[int]
    bounds: Tuple[List[float], List[float]]
    status: str
    conventions: Dict[str, str]
    metadata: dict
    member_rows: Dict[int, dict] = field(default_factory=dict)
    node_rows: Dict[int, dict] = field(default_factory=dict)
    synthetic: bool = False                       # Benchmark Model Mode (geometry file)
    source_path: Optional[str] = None             # geometry file (synthetic only)
    source_sha256: Optional[str] = None           # of the geometry file bytes
    revision: Optional[str] = None                # Revised Bridge Mode: approved revision (e.g. "R1")


def _bridge_data(model, **extra) -> "BridgeData":
    sd = build_scene_data(model)
    s = model.summary
    return BridgeData(
        model=model, scene=sd, nodes=s["node_count"], members=s["member_count"],
        groups=dict(s["member_groups"]),
        supports=[x.node_id for x in model.support_locations],
        bounds=(list(s["bounds_min"]), list(s["bounds_max"])),
        status=model.status, conventions=dict(model.conventions),
        metadata=model.metadata or {},
        member_rows={m.member_id: {"start": m.start_node, "end": m.end_node,
                                   "group": m.group, "section_id": m.section_id,
                                   "material_id": m.material_id, "length": m.length_m}
                     for m in model.members.values()},
        node_rows={n.node_id: {"x": n.x, "y": n.y, "z": n.z} for n in model.nodes.values()},
        **extra)


class SourceDataError(Exception):
    """Phase 4.1: the importer could not build a model from the source folder
    (e.g. nodes.csv / members.csv missing or lacking required columns).
    Carries the folder and the importer's own error messages."""

    def __init__(self, folder, problems):
        self.folder, self.problems = str(folder), list(problems)
        super().__init__(f"{self.folder}: " + "; ".join(self.problems))


def load_bridge(path: Path = BRIDGE_DIR) -> BridgeData:
    model = load_model(path)          # FileNotFoundError if the folder itself is missing
    if not model.summary:             # the importer fills it only once nodes and members load
        raise SourceDataError(model.source_dir, [i.message for i in model.errors]
                              or ["the importer could not build a model"])
    return _bridge_data(model)


# ---------------------------------------------------------------- Benchmark Model Mode
def _no_constant(name):
    raise ValueError(f"non-finite number {name} is not allowed")


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate key {k!r}")
        out[k] = v
    return out


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def geometry_summary(nodes: Dict[int, Node], members: Dict[int, Member], supports=()) -> dict:
    """The importer's summary fields, computed here (connectivity by union-find)."""
    parent = {n: n for n in nodes}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    pairs, used = {}, set()
    for m in members.values():
        parent[find(m.start_node)] = find(m.end_node)
        used.update((m.start_node, m.end_node))
        pairs.setdefault(tuple(sorted((m.start_node, m.end_node))), []).append(m.member_id)
    by_pos = {}
    for n in nodes.values():
        by_pos.setdefault((n.x, n.y, n.z), []).append(n.node_id)
    groups: Dict[str, int] = {}
    for m in members.values():
        groups[m.group or "None"] = groups.get(m.group or "None", 0) + 1
    lengths = [m.length_m for m in members.values() if m.length_m is not None]
    xs, ys, zs = ([getattr(n, a) for n in nodes.values()] for a in "xyz")
    return {
        "node_count": len(nodes), "member_count": len(members),
        "support_location_count": len(supports), "support_restraints_defined": 0,
        "connected_components": len({find(n) for n in nodes}),
        "isolated_nodes": len(set(nodes) - used),
        "duplicate_member_pairs": sum(1 for v in pairs.values() if len(v) > 1),
        "coincident_node_sets": sum(1 for v in by_pos.values() if len(v) > 1),
        "member_length_min_m": min(lengths) if lengths else None,
        "member_length_max_m": max(lengths) if lengths else None,
        "bounds_min": [min(xs), min(ys), min(zs)] if nodes else None,
        "bounds_max": [max(xs), max(ys), max(zs)] if nodes else None,
        "member_groups": dict(sorted(groups.items())),
        "section_ids": sorted({m.section_id or "None" for m in members.values()}),
        "material_ids": sorted({m.material_id or "None" for m in members.values()}),
        "visual_context_lines_excluded": None,
    }


def _read_geometry_file(path, node_status: str = "SYNTHETIC"):
    """Parse and check a `bridge-geometry/1` file (read only).  Returns
    (resolved path, raw bytes, document, name, nodes, members); raises SourceDataError."""
    p = Path(path).resolve()
    try:
        if p.stat().st_size > MAX_GEOMETRY_BYTES:
            raise SourceDataError(p, [f"the file is larger than {MAX_GEOMETRY_BYTES // 2 ** 20} MB"])
        raw = p.read_bytes()
    except OSError as exc:
        raise SourceDataError(p, [f"cannot read the geometry file: {exc.strerror or exc}"]) from None
    try:
        doc = json.loads(raw.decode("utf-8-sig"), parse_constant=_no_constant,
                         object_pairs_hook=_no_duplicates)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise SourceDataError(p, [f"not a valid UTF-8 JSON file: {exc}"]) from None
    probs: List[str] = []
    if not isinstance(doc, dict):
        raise SourceDataError(p, ["the file is not a JSON object"])
    required, optional = ("format", "frame", "units", "name", "nodes", "members"), ("description",)
    probs += [f"missing required key {k!r}" for k in required if k not in doc]
    probs += [f"unknown key {k!r}" for k in doc if k not in required + optional]
    if "format" in doc and doc["format"] != GEOMETRY_FORMAT:
        probs.append(f"format must be {GEOMETRY_FORMAT!r}, got {doc['format']!r}")
    if "frame" in doc and doc["frame"] != GEOMETRY_FRAME:
        probs.append(f"frame must be {GEOMETRY_FRAME!r} (X along, Y transverse, Z up), got {doc['frame']!r}")
    if "units" in doc and doc["units"] != {"length": "m"}:
        probs.append('units must be {"length": "m"}')
    name = doc.get("name")
    if "name" in doc and not (isinstance(name, str) and name.strip()):
        probs.append("name must be non-empty text")
    nodes: Dict[int, Node] = {}
    raw_nodes = doc.get("nodes")
    if "nodes" in doc and not isinstance(raw_nodes, list):
        probs.append("nodes must be a list")
    for k, n in enumerate(raw_nodes if isinstance(raw_nodes, list) else []):
        if not (isinstance(n, dict) and set(n) == {"id", "xyz"} and _is_int(n["id"])
                and isinstance(n["xyz"], list) and len(n["xyz"]) == 3 and all(_is_num(c) for c in n["xyz"])):
            probs.append(f"nodes[{k}] must be {{\"id\": integer, \"xyz\": [3 finite numbers]}}")
        elif n["id"] in nodes:
            probs.append(f"nodes[{k}]: duplicate node id {n['id']}")
        else:
            x, y, z = (float(c) for c in n["xyz"])
            nodes[n["id"]] = Node(n["id"], x, y, z, node_status)
    members: Dict[int, Member] = {}
    raw_members = doc.get("members")
    if "members" in doc and not isinstance(raw_members, list):
        probs.append("members must be a list")
    for k, m in enumerate(raw_members if isinstance(raw_members, list) else []):
        if not (isinstance(m, dict) and set(m) == {"id", "i", "j", "group"} and _is_int(m["id"])
                and _is_int(m["i"]) and _is_int(m["j"]) and isinstance(m["group"], str) and m["group"].strip()):
            probs.append(f"members[{k}] must be {{id, i, j (integers), group (non-empty text)}}")
        elif m["id"] in members:
            probs.append(f"members[{k}]: duplicate member id {m['id']}")
        elif m["i"] not in nodes or m["j"] not in nodes:
            probs.append(f"members[{k}]: member {m['id']} refers to a missing node ({m['i']}, {m['j']})")
        else:
            a, b = nodes[m["i"]], nodes[m["j"]]
            length = math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))
            if m["i"] == m["j"] or length == 0.0:
                probs.append(f"members[{k}]: member {m['id']} has zero length")
            else:
                members[m["id"]] = Member(m["id"], m["i"], m["j"], m["group"], UNASSIGNED, UNASSIGNED, length)
    if not probs and not members:
        probs.append("the geometry has no members")
    if probs:
        raise SourceDataError(p, probs)
    return p, raw, doc, name, nodes, members


def load_geometry_file(path) -> BridgeData:
    """Read a synthetic `bridge-geometry/1` file (read only) into BridgeData.
    Raises SourceDataError listing every problem; nothing is ever written."""
    p, raw, doc, name, nodes, members = _read_geometry_file(path)
    model = GeometryModel(source_dir=str(p))
    model.nodes, model.members = nodes, members
    model.metadata = {"name": name.strip(), "classification": SYNTHETIC_CLASSIFICATION, "units": "m",
                      "source_format": GEOMETRY_FORMAT, "warning": SYNTHETIC_WARNING}
    if isinstance(doc.get("description"), str):
        model.metadata["description"] = doc["description"]
    model.conventions = {
        "length_unit": "m", "length_unit_basis": f"{GEOMETRY_FORMAT} 'units'",
        "axes": "X along, Y transverse, Z up (BRIDGE_ZUP, stated in the file)",
        "vertical_axis": "Z", "vertical_axis_basis": f"{GEOMETRY_FORMAT} frame {GEOMETRY_FRAME} (stated)",
        "source_classification": SYNTHETIC_CLASSIFICATION}
    model.summary = geometry_summary(nodes, members)
    model.add("INFO", "synthetic_benchmark", f"{SYNTHETIC_WARNING}. Read from {p} (read only).")
    return _bridge_data(model, synthetic=True, source_path=str(p),
                        source_sha256=hashlib.sha256(raw).hexdigest())


# ---------------------------------------------------------------- Revised Bridge Mode (2026-11-07)
def load_revised_geometry(path) -> BridgeData:
    """Read an APPROVED conceptual revised bridge geometry (currently R1) for --revised.
    Accepted only if the exact file SHA-256 AND the geometry digest both match an entry of
    workbench_results_file.APPROVED_REVISIONS; support LOCATIONS come from that entry.
    Raises SourceDataError otherwise; nothing is ever written."""
    approved = ", ".join(f"{r.revision} ({r.file_name})" for r in wrf.APPROVED_REVISIONS.values())
    only = f"--revised accepts only the exact approved revision files: {approved}"
    try:
        p, raw, doc, name, nodes, members = _read_geometry_file(path, node_status="CONCEPTUAL_REVISED")
    except SourceDataError as exc:
        raise SourceDataError(exc.folder, list(exc.problems) + [only]) from None
    sha = hashlib.sha256(raw).hexdigest()
    node_rows = {n.node_id: {"x": n.x, "y": n.y, "z": n.z} for n in nodes.values()}
    member_rows = {m.member_id: {"start": m.start_node, "end": m.end_node, "group": m.group}
                   for m in members.values()}
    rev = wrf.approved_revision(sha, gd.from_rows(node_rows, member_rows, GEOMETRY_FRAME))
    if rev is None:
        raise SourceDataError(p, [f"not an approved revised bridge geometry: file SHA-256 {sha} and "
                                  "its geometry digest do not both match an approved revision", only])
    missing = [n for n in rev.supports if n not in nodes]
    if missing:                                       # cannot happen for a matching digest
        raise SourceDataError(p, [f"approved support locations {missing} are not nodes of the file"])
    model = GeometryModel(source_dir=str(p))
    model.nodes, model.members = nodes, members
    model.support_locations = [SupportLocation(n, "TBD", "CONCEPTUAL_SUPPORT_LOCATION_ONLY", False)
                               for n in rev.supports]
    model.metadata = {"name": name.strip(), "classification": rev.label, "units": "m",
                      "source_format": GEOMETRY_FORMAT, "warning": rev.label, "revision": rev.revision,
                      "base_identity": rev.base_identity, "reference": rev.reference}
    if isinstance(doc.get("description"), str):
        model.metadata["description"] = doc["description"]
    model.conventions = {
        "length_unit": "m", "length_unit_basis": f"{GEOMETRY_FORMAT} 'units'",
        "axes": "X along, Y transverse, Z up (BRIDGE_ZUP, stated in the file)",
        "vertical_axis": "Z", "vertical_axis_basis": f"{GEOMETRY_FORMAT} frame {GEOMETRY_FRAME} (stated)",
        "source_classification": rev.label}
    model.summary = geometry_summary(nodes, members, rev.supports)
    model.add("INFO", "conceptual_revised_bridge", f"{rev.label}. Read from {p} (read only); derived "
                                                   f"from {rev.base_identity} ({rev.reference}).")
    return _bridge_data(model, synthetic=False, source_path=str(p), source_sha256=sha,
                        revision=rev.revision)


def diagnostics(data: BridgeData) -> List[Tuple[str, str]]:
    if data.revision is not None:
        rev = wrf.APPROVED_REVISIONS[data.revision]
        return [("STATUS", f"{rev.label} (geometry file {data.source_path})"),
                ("WARNING", f"Conceptual revised geometry {rev.revision} derived from the bridge source "
                            f"({rev.reference}); not verified as-built"),
                ("WARNING", f"Sections / materials {UNASSIGNED} in the geometry file (assumptions are in "
                            "the analysis definitions file, not shown here)"),
                ("WARNING", f"Support locations only at nodes {', '.join(map(str, data.supports))} "
                            "(restraints are in the analysis definitions, not shown here)"),
                ("INFO", f"{data.nodes} nodes, {data.members} members; identity: file SHA-256 "
                         f"{data.source_sha256} and geometry digest {rev.geometry_digest}"),
                ("INFO", f"Units: metres; frame {GEOMETRY_FRAME} (X along, Y transverse, Z up)"),
                ("INFO", "Bridge-only commands (Reload, Source Audit, Readiness, Definitions, Data & "
                         "Limits) are disabled; no solver module is imported")]
    if data.synthetic:
        return [("STATUS", f"{SYNTHETIC_WARNING} (geometry file {data.source_path})"),
                ("WARNING", "Synthetic benchmark geometry for checking the analysis pipeline; it "
                            "says nothing about the Sydney Harbour Bridge"),
                ("WARNING", f"Sections / materials {UNASSIGNED} in the geometry file (they are in "
                            "the benchmark definitions file, not shown here)"),
                ("INFO", f"{data.nodes} nodes, {data.members} members, no support locations in the "
                         "geometry file"),
                ("INFO", f"Units: metres; frame {GEOMETRY_FRAME} (X along, Y transverse, Z up)"),
                ("INFO", "Bridge-only commands (Reload, Source Audit, Readiness, Definitions, Data & "
                         "Limits) are disabled; no solver module is imported")]
    un_sec = sum(1 for r in data.member_rows.values() if r["section_id"] == "UNASSIGNED")
    un_mat = sum(1 for r in data.member_rows.values() if r["material_id"] == "UNASSIGNED")
    out = [("STATUS", f"{STATUS_BANNER} (importer status {data.status})"),
           ("WARNING", f"Sections UNASSIGNED for {un_sec} of {data.members} members"),
           ("WARNING", f"Materials UNASSIGNED for {un_mat} of {data.members} members"),
           ("WARNING", f"Support restraints TBD at {len(data.supports)} locations "
                       f"(nodes {', '.join(map(str, data.supports))})"),
           ("WARNING", "Loads UNKNOWN: the loaded model has no load data structure, so load cases "
                       "and combinations are not represented (not verified absent); force units "
                       "not defined"),
           ("WARNING", "Connection fixity / member end releases not specified in source"),
           ("INFO", COVERAGE),
           ("INFO", "Units: metres (from metadata); vertical axis Z inferred from metadata text"),
           ("INFO", f"Source classification: {data.metadata.get('classification', 'not stated')}"),
           ("INFO", "Analysis and Results commands are unavailable; no solver module is imported")]
    for issue in data.model.issues:
        out.append((issue.severity, f"importer {issue.check}: {issue.message}"))
    return out


def tree_spec(data: BridgeData) -> List[Tuple[str, List]]:
    """[(top-level label, [child labels or (label, [grandchildren])])]."""
    by_group: Dict[str, List[int]] = {}
    for mid, r in sorted(data.member_rows.items()):
        by_group.setdefault(r["group"] or "UNGROUPED", []).append(mid)
    return [
        (f"Nodes ({data.nodes})", [f"Node {n}" for n in sorted(data.node_rows)]),
        (f"Members ({data.members}) — by group",
         [(f"{g} ({len(ids)})", [f"Member {m}" for m in ids]) for g, ids in sorted(by_group.items())]),
        (f"Support locations ({len(data.supports)}) — restraints TBD",
         [f"Node {n} — location only, restraint TBD" for n in data.supports]),
        ("Loads", ["Unknown — not represented in the loaded model (no load data structure)"]),
        ("Materials / Sections", ["Materials: UNASSIGNED — not verified",
                                  "Sections: UNASSIGNED — not verified"]),
    ]


def legend_entries(data: BridgeData) -> List[Tuple[str, int, str]]:
    sd = data.scene
    out = []
    for g, c in sd.group_colors.items():
        hexc = "#{:02x}{:02x}{:02x}".format(*(int(255 * x) for x in c[:3]))
        out.append((g, sd.member_groups.count(g), hexc))
    return out
