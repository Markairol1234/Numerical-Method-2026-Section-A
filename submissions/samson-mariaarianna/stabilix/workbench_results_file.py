"""Analysis results files (`bridge-analysis-results/2`) for the workbench (2026-11-06).

Reads a results file written by workbench_analysis_runner and checks ALL of it before
anything is displayed.  The outcome is either an accepted FileResult (with values) or a
rejected one (with reasons); nothing partial is ever returned for display.

Accepted only when
- the file is UTF-8 JSON (no NaN / Infinity, no duplicate keys) with exactly the runner's keys;
- format is "bridge-analysis-results/2" (version 1 files have no geometry digest and are
  rejected with a "regenerate" message), status "ACCEPTED" and accepted true (both agree);
- inputs.geometry_digest is a valid SHA-256 and EQUALS the digest recomputed from the loaded
  geometry (workbench_geometry_digest: frame, every node ID and exact coordinates, every
  member ID, end nodes and group).  This is the geometry identity check; it runs before
  any result value is read;
- results frame BRIDGE_ZUP, solver frame REV03_YUP, units exactly SI as the runner writes
  them, component orders UX..RZ / FX..MZ;
- every number is finite; the solver status is VERIFIED; equilibrium residuals are within
  the recorded tolerance;
- the result's geometry is the SAME KIND as the loaded geometry (bridge source vs. a
  geometry file; a geometry file must also match by SHA-256);
- displacement node IDs equal the loaded geometry's node IDs exactly (no missing, no extra);
- the solver-frame copy equals the bridge-frame values under the documented rotation;
- the recorded largest translation matches the displacements;
- the loaded node coordinates reproduce the recorded load and reaction totals about the
  origin and those totals balance (a secondary consistency check, not an identity proof).

Field names, frames and units were confirmed from workbench_analysis_runner.run() and a
generated file (2026-11-06).  They are repeated here, not imported: the runner imports
the solver and the GUI must not.

Synthetic / geometry-file results are identified as such ("SYNTHETIC") and are never
presented as a bridge analysis; against the loaded bridge they are rejected.

BRIDGE_REVISED (2026-11-07): a geometry-file result whose file SHA-256 AND geometry digest both
match an entry of APPROVED_REVISIONS (pinned in this module; currently R1) is a conceptual
revised bridge result.  It is shown only on that same approved geometry (workbench --revised),
labelled "CONCEPTUAL REVISED BRIDGE MODEL (R1) — NOT VERIFIED AS-BUILT — NOT NSCP 2015
COMPLIANCE", never as an ordinary bridge result or a synthetic benchmark.  In normal bridge mode
and in Benchmark Model Mode it is rejected with a --revised pointer.

Standard library only: no Qt, no solver import.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import workbench_geometry_digest as gd
import workbench_results as wr

FORMAT = "bridge-analysis-results/2"
LEGACY_FORMATS = ("bridge-analysis-results/1",)
REGENERATE = ("it has no geometry digest and is no longer accepted; regenerate it with the updated "
              "workbench_analysis_runner.py (which writes bridge-analysis-results/2)")
RESULTS_FRAME = "BRIDGE_ZUP"
SOLVER_FRAME = "REV03_YUP"
UNITS = {"translation": "m", "rotation": "rad", "force": "N", "moment": "N*m", "length": "m"}
DISP_ORDER = ("UX", "UY", "UZ", "RX", "RY", "RZ")
FORCE_ORDER = ("FX", "FY", "FZ", "MX", "MY", "MZ")
ACCEPTED, REJECTED, ERROR = "ACCEPTED", "REJECTED", "ERROR"
SOLVER_VERIFIED = "VERIFIED"
GEOMETRY_FORMAT = "bridge-geometry/1"
BRIDGE_SOURCE_PREFIX = "bridge source "

KIND_BRIDGE, KIND_SYNTHETIC = "BRIDGE", "SYNTHETIC"
SOURCE_FILE = "FILE"                              # DisplacementResult.source for file results
MAX_BYTES = 64 * 1024 * 1024
SEVERITIES = ("ERROR", "MISSING", "WARNING", "INFO")
_REL_TOL = 1e-9                                   # recomputed totals vs. recorded totals
_BALANCE_TOL = 1e-8                               # applied + reactions, relative to their size

_TOP = ("format", "status", "accepted", "disclaimer", "inputs", "frames", "units",
        "displacement_order", "force_order", "diagnostics", "self_weight", "results")
_INPUTS_REQ = ("definitions", "definitions_sha256", "geometry", "geometry_sha256",
               "geometry_digest", "case", "model_name", "gravity")
_INPUTS_OPT = ("assumptions_in_definitions",)
_RESULTS = ("solver_status", "displacements", "reactions", "applied_loads", "max_translation",
            "equilibrium", "solution", "solver_frame")
_EQ = ("solver_force_residual", "solver_moment_residual", "bridge_force_residual",
       "bridge_moment_residual", "tolerance", "applied_total_about_origin",
       "reaction_total_about_origin")
_SOLUTION = ("rcond", "residual", "free_dofs", "restrained_dofs")
_DIAG = ("stage", "code", "severity", "location", "message")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_NODE_KEY = re.compile(r"^(0|[1-9][0-9]*)$")

KIND_BRIDGE_REVISED = "BRIDGE_REVISED"


# ---------------------------------------------------------------- approved revisions (2026-11-07)
@dataclass(frozen=True)
class ApprovedRevision:
    """A conceptual revised bridge geometry approved by the project owner.  Identity is
    pinned here in code (never read from a manifest at run time): BOTH the exact file
    SHA-256 and the geometry digest must match."""
    revision: str
    file_name: str
    file_sha256: str
    geometry_digest: str
    base_identity: str                            # the original bridge source it was derived from
    base_digest: str
    supports: Tuple[int, ...]                     # support LOCATIONS (node IDs) from the manifest
    reference: str
    label: str


REVISED_LABEL = "CONCEPTUAL REVISED BRIDGE MODEL ({revision}) — NOT VERIFIED AS-BUILT — NOT NSCP 2015 COMPLIANCE"

# Values copied in full from geometry_revisions/sydney_harbour_bridge_R1.manifest.json
# (verified 2026-11-07; tests check them against the manifest and a fresh regeneration).
APPROVED_REVISIONS: Dict[str, ApprovedRevision] = {
    "R1": ApprovedRevision(
        revision="R1",
        file_name="sydney_harbour_bridge_R1.geometry.json",
        file_sha256="173ba5d42948f1bbc46a9e704e78c15819c627b93057d1f7756181190a4f24fc",
        geometry_digest="d60da8855e6a484feb15041e523a0bb0326a97d9be1875d71023af38cc077d30",
        base_identity="bridge source sydney_harbour_bridge",
        base_digest="aedd02904c23bd576a3cfc8f545055f32a19abbbf093b5fcb8dc46c27586760d",
        supports=(204, 232, 262, 290),
        reference="ADR-0010_GEOMETRY_REVISION_R1",
        label=REVISED_LABEL.format(revision="R1")),
}


def approved_revision(file_sha256, geometry_digest) -> Optional[ApprovedRevision]:
    """The approved revision whose file SHA-256 AND geometry digest both match exactly, else None."""
    for rev in APPROVED_REVISIONS.values():
        if file_sha256 == rev.file_sha256 and geometry_digest == rev.geometry_digest:
            return rev
    return None


def revised_start_hint(rev: ApprovedRevision) -> str:
    return f"start the workbench with --revised geometry_revisions/{rev.file_name}"


KIND_LABEL = {
    KIND_BRIDGE: "Bridge-model analysis result",
    KIND_SYNTHETIC: "SYNTHETIC BENCHMARK RESULT — NOT A BRIDGE ANALYSIS",
    KIND_BRIDGE_REVISED: "CONCEPTUAL REVISED BRIDGE MODEL — NOT VERIFIED AS-BUILT — NOT NSCP 2015 COMPLIANCE",
}
ACCEPTED_LABEL = "Accepted analysis result"
ACCEPTED_TIP = ("Accepted analysis result: the runner reported ACCEPTED (solver VERIFIED, "
                "equilibrium within tolerance) and the file passed every workbench check. It is "
                "only as valid as the definitions it was run with; it is not a design check.")
FRAME_NOTE = ("Bridge frame BRIDGE_ZUP: X along the bridge, Y transverse, Z up. Values as "
              "computed; the file carries no support flags, so restrained components are shown "
              "with their computed values (normally 0).")
COLUMNS: Tuple[str, ...] = ("Node ID", "UX (mm) bridge X", "UY (mm) bridge Y", "UZ (mm) bridge Z",
                            "|U| (mm)", "RX (mrad) bridge X", "RY (mrad) bridge Y",
                            "RZ (mrad) bridge Z")
COMPONENT_LABELS: Dict[str, str] = {
    "UX": "UX (bridge X)", "UY": "UY (bridge Y)", "UZ": "UZ (bridge Z)",
    "RX": "RX (about bridge X)", "RY": "RY (about bridge Y)", "RZ": "RZ (about bridge Z)"}


# ---------------------------------------------------------------- loaded geometry
@dataclass(frozen=True)
class LoadedGeometry:
    """What the workbench has loaded: kind, node coordinates (bridge frame, m) and identity."""
    kind: str
    nodes: Dict[int, Tuple[float, float, float]]
    source: str                                   # BRIDGE: "bridge source <folder>"; else the path
    sha256: Optional[str] = None                  # geometry-file models only
    digest: Optional[str] = None                  # workbench_geometry_digest of nodes + members
    revision: Optional[str] = None                # BRIDGE_REVISED only: the approved revision

    @classmethod
    def revised(cls, node_rows: Dict[int, dict], member_rows: Dict[int, dict], path,
                file_sha256: str) -> "LoadedGeometry":
        """An approved revised bridge geometry (workbench_core.BridgeData rows of the file).
        Raises ValueError unless the file SHA-256 AND the digest match an approved revision."""
        nodes = {int(n): (float(r["x"]), float(r["y"]), float(r["z"])) for n, r in node_rows.items()}
        digest = gd.from_rows(node_rows, member_rows, RESULTS_FRAME)
        rev = approved_revision(file_sha256, digest)
        if rev is None:
            raise ValueError(f"{path} is not an approved revised bridge geometry (file SHA-256 and "
                             "geometry digest must both match an approved revision)")
        return cls(KIND_BRIDGE_REVISED, nodes, str(path), file_sha256, digest, rev.revision)

    @classmethod
    def bridge(cls, node_rows: Dict[int, dict], member_rows: Dict[int, dict],
               folder_name: str) -> "LoadedGeometry":
        """The loaded bridge (workbench_core.BridgeData rows).  Raises gd.DigestError if
        the geometry cannot be fingerprinted."""
        nodes = {int(n): (float(r["x"]), float(r["y"]), float(r["z"])) for n, r in node_rows.items()}
        return cls(KIND_BRIDGE, nodes, BRIDGE_SOURCE_PREFIX + folder_name, None,
                   gd.from_rows(node_rows, member_rows, RESULTS_FRAME))

    @classmethod
    def from_geometry_file(cls, path) -> "LoadedGeometry":
        """A `bridge-geometry/1` file (synthetic models).  Raises ValueError if unusable."""
        p = Path(path)
        raw = p.read_bytes()
        doc = _strict_json(raw.decode("utf-8-sig"))
        if not (isinstance(doc, dict) and doc.get("format") == GEOMETRY_FORMAT
                and doc.get("frame") == RESULTS_FRAME and doc.get("units") == {"length": "m"}
                and isinstance(doc.get("nodes"), list)):
            raise ValueError(f"{p} is not a {GEOMETRY_FORMAT} file in {RESULTS_FRAME} metres")
        nodes = {}
        for n in doc["nodes"]:
            if not (isinstance(n, dict) and _is_int(n.get("id")) and isinstance(n.get("xyz"), list)
                    and len(n["xyz"]) == 3 and all(_is_num(c) for c in n["xyz"])) or n["id"] in nodes:
                raise ValueError(f"{p}: invalid or duplicate node entry {n!r}")
            nodes[n["id"]] = tuple(float(c) for c in n["xyz"])
        members, groups = {}, {}
        for m in doc.get("members") if isinstance(doc.get("members"), list) else []:
            if not (isinstance(m, dict) and set(m) == {"id", "i", "j", "group"} and _is_int(m["id"])
                    and _is_int(m["i"]) and _is_int(m["j"]) and isinstance(m["group"], str))                     or m["id"] in members:
                raise ValueError(f"{p}: invalid or duplicate member entry {m!r}")
            members[m["id"]], groups[m["id"]] = (m["i"], m["j"]), m["group"]
        if not members:
            raise ValueError(f"{p}: the geometry has no members")
        digest = gd.compute(nodes, members, groups, RESULTS_FRAME)    # DigestError is a ValueError
        return cls(KIND_SYNTHETIC, nodes, str(p), hashlib.sha256(raw).hexdigest(), digest)


# ---------------------------------------------------------------- the outcome
@dataclass(frozen=True, eq=False)
class FileResult:
    accepted: bool
    reasons: Tuple[str, ...] = ()
    path: Optional[str] = None
    sha256: Optional[str] = None                  # of the results file itself
    kind: Optional[str] = None                    # BRIDGE / SYNTHETIC / BRIDGE_REVISED, when identifiable
    revision: Optional[str] = None                # approved revision (BRIDGE_REVISED only)
    status: object = None                         # status written in the file
    case_id: object = None
    model_name: object = None
    geometry_source: object = None
    definitions: object = None
    definitions_sha256: object = None
    diagnostics: Tuple[dict, ...] = ()            # as written in the file (validated shape)
    assumptions: Tuple[str, ...] = ()
    gravity: Optional[dict] = None
    self_weight: Tuple[dict, ...] = ()
    disclaimer: str = ""
    displacement: Optional[wr.DisplacementResult] = None
    reactions: Dict[int, Tuple[float, ...]] = field(default_factory=dict)
    applied: Dict[int, Tuple[float, ...]] = field(default_factory=dict)
    equilibrium: Optional[dict] = None
    solution: Optional[dict] = None

    @property
    def is_synthetic(self) -> bool:
        return self.kind == KIND_SYNTHETIC

    @property
    def is_revised(self) -> bool:
        return self.kind == KIND_BRIDGE_REVISED

    @property
    def values(self) -> Dict[int, Tuple[float, ...]]:
        return self.displacement.values if self.displacement else {}


class _Reject(Exception):
    pass


# ---------------------------------------------------------------- helpers
def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _no_constant(name):
    raise ValueError(f"non-finite number {name} is not allowed")


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate key {k!r}")
        out[k] = v
    return out


def _strict_json(text: str):
    return json.loads(text, parse_constant=_no_constant, object_pairs_hook=_no_duplicates)


def _ids(ids) -> str:
    ids = sorted(ids)
    head = ", ".join(str(i) for i in ids[:5])
    return head + (f" … ({len(ids)} in total)" if len(ids) > 5 else "")


def _keys(obj, where: str, required: Sequence[str], optional: Sequence[str], reasons: List[str]) -> bool:
    if not isinstance(obj, dict):
        reasons.append(f"{where} must be a JSON object")
        return False
    ok = True
    for k in required:
        if k not in obj:
            reasons.append(f"{where}: missing field {k!r}")
            ok = False
    for k in obj:
        if k not in required and k not in optional:
            reasons.append(f"{where}: unsupported field {k!r}")
            ok = False
    return ok


def _vec6_map(obj, where: str, reasons: List[str]) -> Dict[int, Tuple[float, ...]]:
    """{"<node id>": [6 finite numbers]} -> {int: tuple}."""
    if not isinstance(obj, dict):
        reasons.append(f"{where} must be a JSON object keyed by node ID")
        return {}
    out: Dict[int, Tuple[float, ...]] = {}
    bad_keys, bad_vals = [], []
    for k, v in obj.items():
        if not (isinstance(k, str) and _NODE_KEY.match(k)):
            bad_keys.append(repr(k))
            continue
        if not (isinstance(v, list) and len(v) == 6 and all(_is_num(c) for c in v)):
            bad_vals.append(int(k))
            continue
        out[int(k)] = tuple(float(c) for c in v)
    if bad_keys:
        reasons.append(f"{where}: node keys must be whole numbers: {', '.join(bad_keys[:5])}")
    if bad_vals:
        reasons.append(f"{where}: every node needs 6 finite numbers (nodes {_ids(bad_vals)})")
    return out


def _to_bridge6(v) -> Tuple[float, ...]:
    """Solver frame -> bridge frame, as documented in the file (Xb = Xs, Yb = -Zs, Zb = Ys)."""
    return (v[0], -v[2], v[1], v[3], -v[5], v[4])


def _totals(points: Dict[int, Tuple[float, float, float]], vectors: Dict[int, Tuple[float, ...]]):
    """Force and moment totals about the origin, as the runner computes them."""
    f = [math.fsum(v[k] for v in vectors.values()) for k in range(3)]
    m = [math.fsum(points[n][(k + 1) % 3] * v[(k + 2) % 3] - points[n][(k + 2) % 3] * v[(k + 1) % 3]
                   + v[3 + k] for n, v in vectors.items()) for k in range(3)]
    scale = [math.fsum(abs(v[k]) for v in vectors.values()) for k in range(3)]
    mscale = [math.fsum(abs(points[n][(k + 1) % 3] * v[(k + 2) % 3]) + abs(points[n][(k + 2) % 3]
                        * v[(k + 1) % 3]) + abs(v[3 + k]) for n, v in vectors.items()) for k in range(3)]
    return f + m, scale + mscale


# ---------------------------------------------------------------- reading
def read_file(path) -> Tuple[object, Optional[str], Optional[str]]:
    """(document or None, sha256 or None, problem or None)."""
    p = Path(path)
    try:
        if p.stat().st_size > MAX_BYTES:
            return None, None, f"the file is larger than {MAX_BYTES // (1024 * 1024)} MB"
        raw = p.read_bytes()
    except OSError as exc:
        return None, None, f"cannot read the file: {exc.strerror or exc}"
    sha = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        return None, sha, f"the file is not UTF-8 text ({exc.reason})"
    try:
        return _strict_json(text), sha, None
    except (ValueError, RecursionError) as exc:
        return None, sha, f"malformed JSON: {exc}"


def load_file(path, geometry: LoadedGeometry) -> FileResult:
    doc, sha, problem = read_file(path)
    if problem:
        return FileResult(False, (problem,), str(path), sha)
    return evaluate(doc, geometry, str(path), sha)


# ---------------------------------------------------------------- the checks
def _classify(inputs: dict, reasons: List[str]) -> Optional[str]:
    g, gsha = inputs.get("geometry"), inputs.get("geometry_sha256")
    if isinstance(g, str) and g.startswith(BRIDGE_SOURCE_PREFIX) and gsha is None:
        return KIND_BRIDGE
    if isinstance(g, str) and g.strip() and isinstance(gsha, str) and _SHA.match(gsha):
        # 2026-11-07: an approved revision needs BOTH its exact file SHA-256 and digest;
        # every other geometry file stays SYNTHETIC exactly as before
        if approved_revision(gsha, inputs.get("geometry_digest")) is not None:
            return KIND_BRIDGE_REVISED
        return KIND_SYNTHETIC
    reasons.append("inputs.geometry / geometry_sha256 do not identify a bridge-source or "
                   "geometry-file analysis")
    return None


def evaluate(doc, geometry: LoadedGeometry, path: Optional[str] = None,
             sha256: Optional[str] = None) -> FileResult:
    """Check a parsed results document against the loaded geometry."""
    reasons: List[str] = []
    info: dict = {"path": path, "sha256": sha256}

    def rejected():
        return FileResult(False, tuple(reasons), **info)

    if not isinstance(doc, dict):
        reasons.append("the file is not a JSON object")
        return rejected()
    if doc.get("format") in LEGACY_FORMATS:
        reasons.append(f"this is a {doc['format']} file: {REGENERATE}")
        return rejected()
    if doc.get("format") != FORMAT:
        reasons.append(f"unsupported format/version {doc.get('format')!r} (expected {FORMAT!r})")
        return rejected()
    if not _keys(doc, "file", _TOP, (), reasons):
        return rejected()

    # identity and diagnostics first, so a rejection can still say what the file is
    inputs = doc["inputs"]
    if _keys(inputs, "inputs", _INPUTS_REQ, _INPUTS_OPT, reasons):
        info.update(case_id=inputs["case"], model_name=inputs["model_name"],
                    geometry_source=inputs["geometry"], definitions=inputs["definitions"],
                    definitions_sha256=inputs["definitions_sha256"])
        info["kind"] = _classify(inputs, reasons)
        if info["kind"] == KIND_BRIDGE_REVISED:
            info["revision"] = approved_revision(inputs["geometry_sha256"], inputs["geometry_digest"]).revision
    diags = doc["diagnostics"]
    if isinstance(diags, list) and all(
            isinstance(d, dict) and set(d) == set(_DIAG) and all(isinstance(d[k], str) for k in _DIAG)
            and d["severity"] in SEVERITIES for d in diags):
        info["diagnostics"] = tuple(dict(d) for d in diags)
    else:
        reasons.append("diagnostics must be a list of {stage, code, severity, location, message} "
                       f"with severity one of {', '.join(SEVERITIES)}")

    status, accepted = doc["status"], doc["accepted"]
    info["status"] = status
    if status not in (ACCEPTED, REJECTED, ERROR):
        reasons.append(f"unknown status {status!r}")
    elif status != ACCEPTED:
        errs = [f"{d['code']} [{d['stage']}] {d['location']}: {d['message']}"
                for d in info.get("diagnostics", ()) if d["severity"] in ("ERROR", "MISSING")]
        reasons.append(f"the analysis status is {status}; only ACCEPTED results are displayed"
                       + (f" ({'; '.join(errs[:3])}{' …' if len(errs) > 3 else ''})" if errs else ""))
    if accepted is not True:
        if status == ACCEPTED:
            reasons.append(f"status ACCEPTED but accepted is {accepted!r} (inconsistent file)")
        elif status in (REJECTED, ERROR) and accepted is not False:
            reasons.append(f"accepted must be true or false, got {accepted!r}")
    elif status != ACCEPTED:
        reasons.append(f"accepted is true but status is {status!r} (inconsistent file)")
    if reasons:
        return rejected()
    if any(d["severity"] in ("ERROR", "MISSING") for d in info["diagnostics"]):
        reasons.append("an accepted file must not contain ERROR or MISSING diagnostics")

    # frames, units, orders
    frames = doc["frames"]
    if not isinstance(frames, dict) or frames.get("results") != RESULTS_FRAME:
        reasons.append(f"results frame must be {RESULTS_FRAME!r}, got "
                       f"{frames.get('results') if isinstance(frames, dict) else frames!r}")
    elif frames.get("solver") != SOLVER_FRAME:
        reasons.append(f"solver frame must be {SOLVER_FRAME!r}, got {frames.get('solver')!r}")
    if doc["units"] != UNITS:
        reasons.append(f"units must be exactly {UNITS} (SI), got {doc['units']!r}")
    if doc["displacement_order"] != list(DISP_ORDER):
        reasons.append(f"displacement_order must be {list(DISP_ORDER)}")
    if doc["force_order"] != list(FORCE_ORDER):
        reasons.append(f"force_order must be {list(FORCE_ORDER)}")
    if not isinstance(doc["disclaimer"], str):
        reasons.append("disclaimer must be text")

    # inputs details
    if not (isinstance(inputs.get("case"), str) and inputs["case"].strip()):
        reasons.append("inputs.case must be non-empty text")
    if not isinstance(inputs.get("model_name"), str):
        reasons.append("inputs.model_name must be text")
    assumptions = inputs.get("assumptions_in_definitions", [])
    if not (isinstance(assumptions, list) and all(isinstance(a, str) for a in assumptions)):
        reasons.append("inputs.assumptions_in_definitions must be a list of text")
        assumptions = []
    grav = inputs.get("gravity")
    if grav is not None and not (isinstance(grav, dict) and set(grav) == {"value", "unit", "source", "reference"}
                                 and _is_num(grav["value"]) and isinstance(grav["unit"], str)):
        reasons.append("inputs.gravity must be null or {value (finite), unit, source, reference}")
    sw = doc["self_weight"]
    if not (isinstance(sw, list) and all(isinstance(s, dict) and _is_num(s.get("total_weight_N"))
                                         and isinstance(s.get("load"), str) for s in sw)):
        reasons.append("self_weight must be a list of entries with a load ID and a finite total_weight_N")
        sw = []

    # geometry compatibility
    kind = info.get("kind")
    if kind is not None and kind != geometry.kind:
        if kind == KIND_BRIDGE_REVISED:
            rev = APPROVED_REVISIONS[info["revision"]]
            where = ("Benchmark Model Mode shows synthetic geometry only"
                     if geometry.kind == KIND_SYNTHETIC else
                     "it is not the original bridge-source geometry" if geometry.kind == KIND_BRIDGE
                     else "the loaded geometry is a different model")
            reasons.append(f"this is a {rev.label} result ({inputs['geometry']}); {where}. To view it, "
                           f"{revised_start_hint(rev)}")
        elif kind == KIND_SYNTHETIC and geometry.kind == KIND_BRIDGE_REVISED:
            reasons.append(f"this is a SYNTHETIC / geometry-file result ({inputs['geometry']}); it is "
                           f"not an analysis of the approved revised geometry and cannot be shown on it")
        elif kind == KIND_SYNTHETIC:
            reasons.append(f"this is a SYNTHETIC / geometry-file result ({inputs['geometry']}); it is "
                           f"not a bridge analysis and cannot be shown on the loaded bridge model")
        else:
            reasons.append("this is a bridge-model result but the loaded geometry is a geometry file")
    elif not gd.is_digest(inputs["geometry_digest"]):
        reasons.append(f"inputs.geometry_digest must be a SHA-256 (64 lowercase hex characters), got "
                       f"{inputs['geometry_digest']!r}; the geometry identity cannot be confirmed")
    elif not gd.is_digest(geometry.digest):
        reasons.append("the loaded geometry has no valid digest; results cannot be matched to it")
    elif inputs["geometry_digest"] != geometry.digest:
        reasons.append("geometry mismatch: the result's geometry digest differs from the loaded "
                       "geometry (node coordinates, member connectivity, member IDs or groups differ)")
    elif kind == KIND_BRIDGE and inputs["geometry"] != geometry.source:
        reasons.append(f"geometry mismatch: the result was computed on {inputs['geometry']!r}, "
                       f"the loaded geometry is {geometry.source!r}")
    elif kind == KIND_SYNTHETIC and inputs["geometry_sha256"] != geometry.sha256:
        reasons.append("geometry mismatch: the result's geometry file SHA-256 differs from the "
                       "loaded geometry file")
    elif kind == KIND_BRIDGE_REVISED and (
            inputs["geometry_sha256"] != geometry.sha256 or info.get("revision") != geometry.revision
            or approved_revision(geometry.sha256, geometry.digest) is None):
        reasons.append("geometry mismatch: the result's revised geometry (file SHA-256, digest and "
                       "revision) does not match the loaded approved revised geometry")
    if reasons:
        return rejected()

    # results
    res = doc["results"]
    if not _keys(res, "results", _RESULTS, (), reasons):
        return rejected()
    if res["solver_status"] != SOLVER_VERIFIED:
        reasons.append(f"solver_status must be {SOLVER_VERIFIED!r}, got {res['solver_status']!r}")
    disp = _vec6_map(res["displacements"], "results.displacements", reasons)
    reac = _vec6_map(res["reactions"], "results.reactions", reasons)
    appl = _vec6_map(res["applied_loads"], "results.applied_loads", reasons)
    sf = res["solver_frame"]
    if _keys(sf, "results.solver_frame", ("displacements", "reactions"), (), reasons):
        disp_s = _vec6_map(sf["displacements"], "results.solver_frame.displacements", reasons)
        reac_s = _vec6_map(sf["reactions"], "results.solver_frame.reactions", reasons)
    else:
        disp_s = reac_s = {}
    if reasons:
        return rejected()

    expected = set(geometry.nodes)
    extra, missing = set(disp) - expected, expected - set(disp)
    if extra:
        reasons.append(f"displacements for nodes not in the loaded geometry: {_ids(extra)}")
    if missing:
        reasons.append(f"nodes of the loaded geometry missing from the displacements: {_ids(missing)}")
    for name, m in (("reactions", reac), ("applied_loads", appl)):
        if set(m) - expected:
            reasons.append(f"{name} for nodes not in the loaded geometry: {_ids(set(m) - expected)}")
    if not reac:
        reasons.append("results.reactions is empty")
    if reasons:
        return rejected()

    for name, b, s in (("displacements", disp, disp_s), ("reactions", reac, reac_s)):
        if set(s) != set(b):
            reasons.append(f"solver_frame.{name} node IDs differ from the bridge-frame {name}")
        else:
            bad = [n for n in b if _to_bridge6(s[n]) != b[n]]
            if bad:
                reasons.append(f"solver_frame.{name} do not convert to the bridge-frame values "
                               f"(nodes {_ids(bad)})")

    # equilibrium and solution
    eq, sol = res["equilibrium"], res["solution"]
    if _keys(eq, "results.equilibrium", _EQ, (), reasons):
        tol = eq["tolerance"]
        if not (_is_num(tol) and tol > 0):
            reasons.append("equilibrium tolerance must be a positive finite number")
        else:
            for k in _EQ[:4]:
                if not (_is_num(eq[k]) and 0 <= eq[k] <= tol):
                    reasons.append(f"equilibrium {k} = {eq[k]!r} is not within the tolerance {tol!r}")
        for k in _EQ[5:]:
            if not (isinstance(eq[k], list) and len(eq[k]) == 6 and all(_is_num(c) for c in eq[k])):
                reasons.append(f"equilibrium {k} must be 6 finite numbers")
    if _keys(sol, "results.solution", _SOLUTION, (), reasons):
        if not (_is_num(sol["rcond"]) and sol["rcond"] > 0 and _is_num(sol["residual"]) and sol["residual"] >= 0):
            reasons.append("solution rcond must be > 0 and residual >= 0 (finite)")
        if not (_is_int(sol["free_dofs"]) and _is_int(sol["restrained_dofs"]) and sol["free_dofs"] >= 0
                and sol["restrained_dofs"] >= 0 and sol["free_dofs"] + sol["restrained_dofs"] == 6 * len(disp)):
            reasons.append("solution DOF counts must be whole numbers adding up to 6 per node")
    mt = res["max_translation"]
    if not (isinstance(mt, dict) and set(mt) == {"node", "value_m"} and _is_int(mt["node"])
            and _is_num(mt["value_m"]) and mt["value_m"] >= 0):
        reasons.append("max_translation must be {node (whole number), value_m (finite, >= 0)}")
    if reasons:
        return rejected()

    # recomputed checks with the loaded coordinates
    mag = {n: math.sqrt(math.fsum(c * c for c in v[:3])) for n, v in disp.items()}
    max_u = max(mag.values())
    if mt["node"] not in mag or abs(mag[mt["node"]] - max_u) > _REL_TOL * max(max_u, 1e-300) \
            or abs(mt["value_m"] - max_u) > _REL_TOL * max(max_u, 1e-300):
        reasons.append(f"max_translation (node {mt['node']}, {mt['value_m']!r} m) does not match the "
                       f"displacements (largest {max_u!r} m)")
    pts = geometry.nodes
    a_tot, a_scale = _totals(pts, appl)
    r_tot, r_scale = _totals(pts, reac)
    for name, tot, scale, rec in (("applied", a_tot, a_scale, eq["applied_total_about_origin"]),
                                  ("reaction", r_tot, r_scale, eq["reaction_total_about_origin"])):
        if any(abs(t - c) > _REL_TOL * max(s, 1e-300) + 1e-12 for t, c, s in zip(tot, rec, scale)):
            reasons.append(f"geometry mismatch: the loaded node coordinates do not reproduce the "
                           f"recorded {name} totals about the origin")
            break
    if not reasons and any(abs(a + r) > _BALANCE_TOL * max(sa + sr, 1e-300) + 1e-12
                           for a, r, sa, sr in zip(a_tot, r_tot, a_scale, r_scale)):
        reasons.append("applied loads and reactions do not balance with the loaded node coordinates")
    if reasons:
        return rejected()

    # accepted: build the display record (reuses workbench_results.DisplacementResult)
    at_max = sorted(n for n, m in mag.items() if m == max_u)
    rank = {n: 1 + sum(1 for o in mag.values() if o > m) for n, m in mag.items()}
    warnings = tuple(f"{d['severity']} {d['code']} [{d['stage']}] {d['location']}: {d['message']}"
                     for d in info["diagnostics"])
    dr = wr.DisplacementResult(True, SOURCE_FILE, path, inputs["case"], (), warnings, dict(disp),
                               {n: (False,) * 6 for n in disp}, mag, rank, max_u,
                               at_max[0] if at_max else None, max(len(at_max) - 1, 0))
    return FileResult(True, (), assumptions=tuple(assumptions), gravity=grav, self_weight=tuple(sw),
                      disclaimer=doc["disclaimer"], displacement=dr, reactions=reac, applied=appl,
                      equilibrium=dict(eq), solution=dict(sol), **info)


# ---------------------------------------------------------------- display text
def component_text(fr: FileResult, node: int, k: int) -> str:
    v = fr.values[node][k]
    return wr.fmt_mm(v) if k < 3 else wr.fmt_mrad(v)


def kind_text(fr: FileResult) -> str:
    if fr.is_revised and fr.revision in APPROVED_REVISIONS:
        return APPROVED_REVISIONS[fr.revision].label
    return KIND_LABEL.get(fr.kind, "unidentified result")


def state_text(fr: FileResult) -> str:
    if not fr.accepted:
        return "Not shown: result file rejected"
    n_warn = sum(1 for d in fr.diagnostics if d["severity"] == "WARNING")
    text = ACCEPTED_LABEL + (f" ({n_warn} warning{'s' if n_warn != 1 else ''})" if n_warn else "")
    if fr.is_revised:
        return f"{kind_text(fr)} · {text}"
    return f"{KIND_LABEL[KIND_SYNTHETIC]} · {text}" if fr.is_synthetic else text


def max_text(fr: FileResult) -> str:
    d = fr.displacement
    if d.max_u == 0.0:
        return "|U|max = 0 (no movement)"
    others = f" (+{d.max_ties} other{'s' if d.max_ties > 1 else ''})" if d.max_ties else ""
    return f"|U|max = {wr.fmt_mm(d.max_u)} mm at node {d.max_node}{others}"


def summary_text(fr: FileResult) -> str:
    if not fr.accepted:
        return state_text(fr)
    return (f"{state_text(fr)} · Analysis status {fr.status} · Load case {fr.case_id} · "
            f"{max_text(fr)} · {len(fr.values)} nodes · bridge frame {RESULTS_FRAME}")


def source_text(fr: FileResult) -> str:
    sha = (fr.sha256 or "")[:12]
    return (f"Source file: {fr.path} (SHA-256 {sha}…) · Model: {fr.model_name} · "
            f"Geometry: {fr.geometry_source}")


def diagnostics_lines(fr: FileResult) -> List[str]:
    return [f"{d['severity']} {d['code']} [{d['stage']}] {d['location']}: {d['message']}"
            for d in fr.diagnostics]
