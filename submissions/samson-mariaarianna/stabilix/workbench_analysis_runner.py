"""Command-line structural analysis runner (bridge frame -> Stage 4 solver -> bridge frame) (2026-11-06).

Not part of the GUI: the workbench never imports this module (it imports the solver).

Pipeline (one load case per run)
 1. Read the geometry (a `bridge-geometry/1` file, or the bridge source with --geometry bridge).
 2. Load the definitions file (workbench_definitions_file) against that geometry.
 3. Require am.validate() == COMPLETE in the bridge frame; anything else is rejected.
 4. Node coordinates -> solver frame (wfc.coords_to_solver).
 5. Support restraints -> solver order (wfc.restraints_to_solver: UY<->UZ, RY<->RZ).
 6. Loads of the chosen case: nodal loads -> wfc.nodal_direction_to_solver; self-weight
    loads -> workbench_self_weight (already in the solver frame); member loads are
    rejected (the Stage 4 solver takes nodal loads only).  Other load cases are left out.
 7. frame_solver_model.from_definitions (unchanged) builds the FrameModel; it re-validates
    the solver-frame definitions, which must be COMPLETE.
 8. frame_solver_solve.solve_static (unchanged) solves the case; a SolveError is reported,
    never turned into results.
 9. Displacements, reactions and applied loads -> bridge frame (wfc.nodal6_to_bridge);
    global equilibrium is re-checked in the bridge frame.
10. A `bridge-analysis-results/2` JSON document is written (also for rejected runs, with
    "results": null).  Version 2 (2026-11-06) adds the mandatory `inputs.geometry_digest`:
    workbench_geometry_digest.compute() of the geometry object used for this run (frame,
    every node ID and exact coordinates, every member ID, end nodes and group).

A result is ACCEPTED only when the solver status is VERIFIED, every value is finite and
the bridge-frame equilibrium residuals are within the solver's tolerance.  Nothing here
assigns or assumes engineering values: g must be supplied with a unit and a source when
the case contains self-weight.

Command line
  python -B workbench_analysis_runner.py DEFINITIONS.json --geometry GEOMETRY.json|bridge
         --case CASE --out RESULTS.json [--gravity 9.81 --gravity-unit m/s2
         --gravity-source "..."] [--overwrite]
  exit 0 accepted, 1 rejected, 2 error or usage.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import frame_solver_model as fsm
import frame_solver_solve as fss
import workbench_analysis_model as am
import workbench_definitions_file as wdf
import workbench_frame_conversion as wfc
import workbench_geometry_digest as gd
import workbench_self_weight as sw

RESULTS_FORMAT = "bridge-analysis-results/2"
GEOMETRY_FORMAT = "bridge-geometry/1"
ACCEPTED, REJECTED, ERROR = "ACCEPTED", "REJECTED", "ERROR"
DISP_ORDER = ("UX", "UY", "UZ", "RX", "RY", "RZ")
FORCE_ORDER = ("FX", "FY", "FZ", "MX", "MY", "MZ")
DISCLAIMER = ("Linear static analysis of the supplied definitions by the independent Stage 4 solver "
              "(nodal loads only, rigid joints, small displacements). The results are only as valid "
              "as the definitions and their sources; they are not a design check.")

_GEO_TOP = (("format", "frame", "units", "name", "nodes", "members"), ("description",))


@dataclass(frozen=True)
class Geometry:
    """Bridge-frame geometry: node coordinates (m), connectivity and member groups."""
    name: str
    nodes: Dict[int, Tuple[float, float, float]]
    members: Dict[int, Tuple[int, int]]
    groups: Dict[int, str]
    source: str
    sha256: Optional[str] = None

    def ref(self) -> am.GeometryRef:
        lengths = {mid: (i, j, math.dist(self.nodes[i], self.nodes[j])) for mid, (i, j) in self.members.items()}
        return am.GeometryRef(frozenset(self.nodes), lengths)


class GeometryError(ValueError):
    def __init__(self, problems: Sequence[Tuple[str, str, str]]):
        self.problems = tuple(problems)
        super().__init__("; ".join(f"{c} {l}: {m}" for c, l, m in self.problems))


# ---------------------------------------------------------------- geometry input
def _real(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def parse_geometry(text: str, source: str = "text", sha256: Optional[str] = None) -> Geometry:
    """Strict `bridge-geometry/1` reader; GeometryError lists every problem."""
    try:
        doc = wdf.parse_text(text)
    except wdf.DefinitionsFileError as exc:
        raise GeometryError([("GE101", p.location, p.message) for p in exc.problems]) from None
    probs: List[Tuple[str, str, str]] = []
    req, opt = _GEO_TOP
    for k in req:
        if k not in doc:
            probs.append(("GE103", "file", f"missing required key {k!r}"))
    for k in doc:
        if k not in req and k not in opt:
            probs.append(("GE104", "file", f"unknown key {k!r}"))
    if doc.get("format", GEOMETRY_FORMAT) != GEOMETRY_FORMAT:
        probs.append(("GE105", "format", f"must be {GEOMETRY_FORMAT!r}"))
    if doc.get("frame", wfc.BRIDGE_FRAME) != wfc.BRIDGE_FRAME:
        probs.append(("GE105", "frame", f"must be {wfc.BRIDGE_FRAME!r} (X along, Y transverse, Z up)"))
    if "units" in doc and doc["units"] != {"length": "m"}:
        probs.append(("GE105", "units", 'must be {"length": "m"}'))
    name = doc.get("name")
    if "name" in doc and not (isinstance(name, str) and name.strip()):
        probs.append(("GE102", "name", "must be non-empty text"))
    nodes: Dict[int, Tuple[float, float, float]] = {}
    for k, n in enumerate(doc.get("nodes") if isinstance(doc.get("nodes"), list) else []):
        loc = f"nodes[{k}]"
        if not (isinstance(n, dict) and set(n) == {"id", "xyz"}):
            probs.append(("GE102", loc, 'must be {"id": integer, "xyz": [x, y, z]}'))
            continue
        nid, p = n["id"], n["xyz"]
        if not _int(nid) or not (isinstance(p, list) and len(p) == 3 and all(_real(c) for c in p)):
            probs.append(("GE102", loc, "id must be an integer and xyz three finite numbers (m)"))
        elif nid in nodes:
            probs.append(("GE106", loc, f"duplicate node id {nid}"))
        else:
            nodes[nid] = (float(p[0]), float(p[1]), float(p[2]))
    if "nodes" in doc and not isinstance(doc["nodes"], list):
        probs.append(("GE102", "nodes", "must be a list"))
    members: Dict[int, Tuple[int, int]] = {}
    groups: Dict[int, str] = {}
    for k, m in enumerate(doc.get("members") if isinstance(doc.get("members"), list) else []):
        loc = f"members[{k}]"
        if not (isinstance(m, dict) and set(m) == {"id", "i", "j", "group"}):
            probs.append(("GE102", loc, 'must be {"id", "i", "j", "group"}'))
            continue
        mid, i, j, g = m["id"], m["i"], m["j"], m["group"]
        if not (_int(mid) and _int(i) and _int(j) and isinstance(g, str) and g.strip()):
            probs.append(("GE102", loc, "id, i and j must be integers and group non-empty text"))
        elif mid in members:
            probs.append(("GE106", loc, f"duplicate member id {mid}"))
        elif i not in nodes or j not in nodes:
            probs.append(("GE107", loc, f"member {mid} refers to a missing node ({i}, {j})"))
        elif i == j or math.dist(nodes[i], nodes[j]) == 0.0:
            probs.append(("GE107", loc, f"member {mid} has zero length"))
        else:
            members[mid], groups[mid] = (i, j), g
    if "members" in doc and not isinstance(doc["members"], list):
        probs.append(("GE102", "members", "must be a list"))
    if not probs and not members:
        probs.append(("GE107", "members", "the geometry has no members"))
    if probs:
        raise GeometryError(probs)
    return Geometry(name, nodes, members, groups, source, sha256)


def load_geometry_file(path) -> Geometry:
    p = Path(path)
    try:
        raw = p.read_bytes()
        text = raw.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise GeometryError([("GE100", str(p), f"cannot read the file as UTF-8 text: {exc}")]) from None
    return parse_geometry(text, str(p), hashlib.sha256(raw).hexdigest())


def bridge_geometry() -> Geometry:
    """The bridge source geometry (read only, through workbench_core)."""
    import workbench_core as wc
    data = wc.load_bridge()
    nodes = {nid: (float(r["x"]), float(r["y"]), float(r["z"])) for nid, r in data.node_rows.items()}
    members = {mid: (r["start"], r["end"]) for mid, r in data.member_rows.items()}
    groups = {mid: r["group"] for mid, r in data.member_rows.items()}
    return Geometry((data.metadata or {}).get("name") or "bridge", nodes, members, groups,
                    f"bridge source {wc.BRIDGE_DIR.name}")


# ---------------------------------------------------------------- helpers
def _diag(stage, code, severity, location, message) -> dict:
    return {"stage": stage, "code": code, "severity": severity, "location": str(location), "message": message}


def _z(v: float) -> float:
    return float(v) + 0.0                      # -0.0 -> 0.0 for readable output


def _vec(v) -> List[float]:
    return [_z(c) for c in v]


def _flags_to_states(flags) -> Tuple[str, ...]:
    return tuple(am.RESTRAINED if f else am.FREE for f in flags)


def _gravity_doc(g) -> Optional[dict]:
    if g is None:
        return None
    p = g.provenance
    return {"value": g.value, "unit": g.unit,
            "source": p.source if isinstance(p, am.Provenance) else None,
            "reference": p.reference if isinstance(p, am.Provenance) else None}


def _sha(path) -> Optional[str]:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


# ---------------------------------------------------------------- the run
def run(definitions_path, geometry: Geometry, case_id: str, gravity=None) -> dict:
    """Run one load case and return the results document (never raises for model problems)."""
    try:                                       # from the geometry actually analysed
        digest = gd.compute(geometry.nodes, geometry.members, geometry.groups, wfc.BRIDGE_FRAME)
    except gd.DigestError as exc:
        digest, digest_problem = None, str(exc)
    else:
        digest_problem = None
    doc = {
        "format": RESULTS_FORMAT, "status": REJECTED, "accepted": False, "disclaimer": DISCLAIMER,
        "inputs": {"definitions": str(definitions_path), "definitions_sha256": _sha(definitions_path),
                   "geometry": geometry.source, "geometry_sha256": geometry.sha256,
                   "geometry_digest": digest,
                   "case": case_id, "model_name": None, "gravity": _gravity_doc(gravity)},
        "frames": {"results": wfc.BRIDGE_FRAME, "solver": wfc.SOLVER_FRAME,
                   "conversion": "Xs = Xb, Ys = Zb, Zs = -Yb (results converted back: Xb = Xs, Yb = -Zs, Zb = Ys)"},
        "units": {"translation": "m", "rotation": "rad", "force": "N", "moment": "N*m", "length": "m"},
        "displacement_order": list(DISP_ORDER), "force_order": list(FORCE_ORDER),
        "diagnostics": [], "self_weight": [], "results": None,
    }
    diags = doc["diagnostics"]

    def reject(stage, code, location, message, status=REJECTED):
        diags.append(_diag(stage, code, "ERROR", location, message))
        doc["status"] = status
        return doc

    if digest_problem is not None:
        return reject("geometry", "RN102", "geometry", f"geometry digest cannot be computed: {digest_problem}")

    # --- definitions and validation (bridge frame)
    try:
        loaded = wdf.load_file(definitions_path, geometry.ref(), geometry.groups)
    except wdf.DefinitionsFileError as exc:
        for p in exc.problems:
            diags.append(_diag("definitions", p.code, "ERROR", p.location, p.message))
        return doc
    model, report = loaded.model, loaded.report
    doc["inputs"]["model_name"] = model.name
    doc["inputs"]["assumptions_in_definitions"] = list(loaded.assumptions)
    for d in report.diagnostics:
        diags.append(_diag("validation", d.code, d.severity, d.location, d.message))
    if report.status != am.COMPLETE:
        return reject("validation", "RN101", "definitions",
                      f"definitions are {report.status}; the analysis was not run (nothing is assumed)")

    # --- the load case
    case = next((c for c in model.load_cases if c.id == case_id), None)
    if case is None:
        return reject("loads", "RN201", f"load case {case_id!r}",
                      f"not defined (available: {', '.join(c.id for c in model.load_cases) or 'none'})")
    case_loads = [ld for ld in model.loads if ld.case == case_id]
    if not case_loads:
        return reject("loads", "RN202", f"load case {case_id!r}", "the load case has no loads")
    member_loads = [ld.id for ld in case_loads if ld.kind in (am.UNIFORM, am.POINT)]
    if member_loads:
        return reject("loads", "RN203", f"load case {case_id!r}",
                      f"member loads {member_loads} are not supported by the Stage 4 solver (nodal loads "
                      "only); they are not converted or dropped")

    # --- loads -> solver frame
    solver_loads: List[am.Load] = []
    for ld in case_loads:
        if ld.kind == am.NODAL:
            direction, value = wfc.nodal_direction_to_solver(ld.direction, ld.value.value)
            solver_loads.append(am.Load(ld.id, ld.case, am.NODAL, direction,
                                        am.SourcedValue(value, ld.value.unit, ld.value.provenance, ld.value.note),
                                        ld.target, am.UNKNOWN_VALUE, "global"))
        elif ld.kind == am.SELF_WEIGHT:
            try:
                res = sw.compute(model, geometry.nodes, geometry.members, ld.id, gravity)
            except sw.SelfWeightError as exc:
                for p in exc.problems:
                    diags.append(_diag("self_weight", p.code, "ERROR", p.location, p.message))
                doc["status"] = REJECTED
                return doc
            solver_loads.extend(res.loads)
            doc["self_weight"].append({
                "load": res.load_id, "case": res.case_id, "method": sw.METHOD,
                "gravity_m_s2": res.gravity_si, "members": res.member_count, "nodes_loaded": res.node_count,
                "total_weight_N": res.total_weight,
                "total_generated_load_solver_N": _vec(res.total_nodal_solver),
                "assumptions": list(res.assumptions), "warnings": list(res.warnings), "units": res.units})
            for w in res.warnings:
                diags.append(_diag("self_weight", "SW901", "WARNING", f"load {ld.id}", w))
        else:
            return reject("loads", "RN204", f"load {ld.id}", f"load kind {ld.kind!r} cannot be converted")
    if gravity is not None and not doc["self_weight"]:
        diags.append(_diag("loads", "RN901", "WARNING", "gravity", "gravity was given but the case has no "
                           "self-weight load; it was not used"))

    # --- supports -> solver order; solver-frame definitions with only this case
    supports = tuple(am.SupportDefinition(s.node_id, _flags_to_states(wfc.restraints_to_solver(
        tuple(r == am.RESTRAINED for r in s.restraints))), s.provenance, s.note) for s in model.supports)
    solver_model = am.AnalysisModel(model.name, model.materials, model.sections, model.members, supports,
                                    (case,), tuple(solver_loads))
    nodes_s = [(nid, wfc.coords_to_solver(geometry.nodes[nid])) for nid in sorted(geometry.nodes)]
    members_s = [(mid, i, j) for mid, (i, j) in sorted(geometry.members.items())]
    try:
        fm = fsm.from_definitions(model.name, solver_model, nodes_s, members_s)
    except fsm.ConversionError as exc:
        for d in exc.diagnostics:
            diags.append(_diag("model", d.code, "ERROR", d.location, d.message))
        doc["status"] = REJECTED
        return doc

    # --- solve
    try:
        sol = fss.solve_static(fm, case_id)
    except fss.SolveError as exc:
        for d in exc.diagnostics:
            diags.append(_diag("solve", d.code, "ERROR", d.location, d.message))
        doc["status"] = REJECTED
        return doc
    except Exception as exc:                            # unexpected: never reported as a result
        return reject("solve", "RN901", "solver", f"unexpected {type(exc).__name__}: {exc}", status=ERROR)
    for w in sol.warnings:
        diags.append(_diag("solve", w.code, "WARNING", w.location, w.message))

    # --- results -> bridge frame
    disp_s = {nid: tuple(float(c) for c in v) for nid, v in sol.displacements.items()}
    reac_s = {nid: tuple(float(c) for c in v) for nid, v in sol.reactions.items()}
    order = list(sol.node_ids)
    F = [tuple(float(c) for c in sol.F[6 * k:6 * k + 6]) for k in range(len(order))]
    R = [tuple(float(c) for c in sol.R[6 * k:6 * k + 6]) for k in range(len(order))]
    values = [c for v in disp_s.values() for c in v] + [c for v in R for c in v]
    if not all(math.isfinite(c) for c in values):
        return reject("results", "RN301", "results", "non-finite values in the solution")
    disp_b = {nid: wfc.nodal6_to_bridge(v) for nid, v in disp_s.items()}
    reac_b = {nid: wfc.nodal6_to_bridge(v) for nid, v in reac_s.items()}
    F_b = [wfc.nodal6_to_bridge(v) for v in F]
    R_b = [wfc.nodal6_to_bridge(v) for v in R]
    pts_b = [geometry.nodes[nid] for nid in order]
    eq_b = fss.equilibrium_residual(pts_b, [c for v in F_b for c in v], [c for v in R_b for c in v])

    def totals(vectors):
        f = [math.fsum(v[k] for v in vectors) for k in range(3)]
        m = [math.fsum(p[(k + 1) % 3] * v[(k + 2) % 3] - p[(k + 2) % 3] * v[(k + 1) % 3] + v[3 + k]
                       for p, v in zip(pts_b, vectors)) for k in range(3)]
        return _vec(f + m)

    applied = {nid: v for nid, v in zip(order, F_b) if any(c != 0.0 for c in v)}
    eq_ok = max(eq_b) <= fss.EQUILIBRIUM_TOL and max(sol.equilibrium) <= fss.EQUILIBRIUM_TOL
    accepted = sol.status == fss.STATUS_VERIFIED and eq_ok
    if not eq_ok:
        diags.append(_diag("results", "RN302", "ERROR", "equilibrium",
                           f"bridge-frame equilibrium residuals {eq_b} exceed {fss.EQUILIBRIUM_TOL:g}"))
    mx = max(disp_b, key=lambda n: (math.sqrt(math.fsum(c * c for c in disp_b[n][:3])), -n))
    doc["status"] = ACCEPTED if accepted else REJECTED
    doc["accepted"] = accepted
    doc["results"] = {
        "solver_status": sol.status,
        "displacements": {str(n): _vec(disp_b[n]) for n in sorted(disp_b)},
        "reactions": {str(n): _vec(reac_b[n]) for n in sorted(reac_b)},
        "applied_loads": {str(n): _vec(applied[n]) for n in sorted(applied)},
        "max_translation": {"node": mx, "value_m": math.sqrt(math.fsum(c * c for c in disp_b[mx][:3]))},
        "equilibrium": {
            "solver_force_residual": sol.equilibrium[0], "solver_moment_residual": sol.equilibrium[1],
            "bridge_force_residual": eq_b[0], "bridge_moment_residual": eq_b[1],
            "tolerance": fss.EQUILIBRIUM_TOL,
            "applied_total_about_origin": totals(F_b), "reaction_total_about_origin": totals(R_b)},
        "solution": {"rcond": sol.rcond, "residual": sol.residual, "free_dofs": len(sol.free_dofs),
                     "restrained_dofs": len(sol.restrained_dofs)},
        "solver_frame": {"displacements": {str(n): _vec(disp_s[n]) for n in sorted(disp_s)},
                         "reactions": {str(n): _vec(reac_s[n]) for n in sorted(reac_s)}},
    }
    return doc


# ---------------------------------------------------------------- output
def results_text(doc: dict) -> str:
    return json.dumps(doc, indent=2, allow_nan=False, ensure_ascii=True) + "\n"


def write_results(doc: dict, path, overwrite: bool = False) -> Path:
    """Write the results document (atomic replace); refuses to overwrite unless asked."""
    p = Path(path)
    if p.exists() and not overwrite:
        raise FileExistsError(f"{p} already exists (use --overwrite)")
    text = results_text(doc)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, p)
    return p


def summary_text(doc: dict) -> str:
    lines = [f"status: {doc['status']}   case: {doc['inputs']['case']}   model: {doc['inputs']['model_name']}"]
    for sw_ in doc["self_weight"]:
        lines.append(f"self-weight {sw_['load']}: total {sw_['total_weight_N']:.6g} N on {sw_['nodes_loaded']} nodes")
    res = doc["results"]
    if res:
        eq = res["equilibrium"]
        mx = res["max_translation"]
        lines.append(f"largest translation: node {mx['node']}, {mx['value_m']:.6g} m (bridge frame)")
        lines.append("reaction total (FX FY FZ MX MY MZ): " + " ".join(f"{c:.6g}" for c in eq["reaction_total_about_origin"]))
        lines.append(f"equilibrium residuals: force {eq['bridge_force_residual']:.2e}, "
                     f"moment {eq['bridge_moment_residual']:.2e} (limit {eq['tolerance']:g})")
    errs = [d for d in doc["diagnostics"] if d["severity"] in ("ERROR", "MISSING")]
    for d in errs[:20]:
        lines.append(f"  {d['severity']} {d['code']} [{d['stage']}] {d['location']}: {d['message']}")
    if len(errs) > 20:
        lines.append(f"  ... {len(errs) - 20} more (see the results file)")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="workbench_analysis_runner",
                                 description="Run one load case through the Stage 4 solver.")
    ap.add_argument("definitions")
    ap.add_argument("--geometry", required=True, help="bridge-geometry/1 JSON file, or 'bridge'")
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gravity", type=float)
    ap.add_argument("--gravity-unit")
    ap.add_argument("--gravity-source")
    ap.add_argument("--overwrite", action="store_true")
    try:
        a = ap.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit:
        return 2
    gravity = None
    if a.gravity is not None or a.gravity_unit or a.gravity_source:
        if a.gravity is None or not a.gravity_unit or not (a.gravity_source or "").strip():
            print("--gravity needs --gravity-unit and --gravity-source (no default is used)")
            return 2
        gravity = am.SourcedValue(a.gravity, a.gravity_unit, am.Provenance(a.gravity_source))
    try:
        geo = bridge_geometry() if a.geometry == "bridge" else load_geometry_file(a.geometry)
    except GeometryError as exc:
        print("GEOMETRY PROBLEMS:")
        for c, l, m in exc.problems:
            print(f"  {c} {l}: {m}")
        return 2
    doc = run(a.definitions, geo, a.case, gravity)
    try:
        out = write_results(doc, a.out, a.overwrite)
    except (OSError, FileExistsError) as exc:
        print(f"results not written: {exc}")
        return 2
    print(summary_text(doc))
    print(f"results written to {out}")
    return {ACCEPTED: 0, REJECTED: 1}.get(doc["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
