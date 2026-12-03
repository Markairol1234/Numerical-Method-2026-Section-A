"""Nodal displacement results v1 (2026-11-05): checks and display text.

A solver response is checked BEFORE anything is displayed.  It is an
"Accepted result" only when the response status is OK and every displacement
check passes; otherwise nothing is shown and the reasons are returned.
"Accepted" means the calculation came back OK and the data is well formed;
it is not a structural verification.

Confirmed from the current solver code (Stage 4, frame_solver_*; not imported):
- displacements per node are (UX, UY, UZ, RX, RY, RZ) in m and rad, in the
  solver frame REV03_YUP;
- supports are zero-displacement, so restrained components are exactly 0 and
  the dashboard derives them from the support flags it sent;
- one load case per solve; a response's `results` values must be JSON objects.

Pending the solver partner (kept in one place, `_check_displacements`):
- the exact `results.displacements` layout.  v1 reads the proposed
  {"order": [...], "units": [...], "nodes": [{"node": id, "values": [6]}]};
  `units` is ignored until confirmed;
- the mapping between REV03_YUP and the bridge viewer's axes.  Components are
  labelled solver X / Y / Z only.

The dashboard's record of what it sent (`context`) is
{"request_id": text, "case_id": text, "supports": [{"node": id, "restraints": [6 booleans]}]}.
The protocol request does not carry the solved case, so it is kept here.

Standard library only: no Qt, no solver import.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Tuple

PROTOCOL = "frame-solver/1"          # same text as frame_solver_protocol.PROTOCOL (not imported)
FRAME = "REV03_YUP"
ORDER = ("UX", "UY", "UZ", "RX", "RY", "RZ")
SOURCE_SOLVER, SOURCE_DEMO = "SOLVER", "DEMO"
SOURCES = (SOURCE_SOLVER, SOURCE_DEMO)

DEMO_LABEL = "DEMO DATA — NOT AN ENGINEERING ANALYSIS"
ACCEPTED_LABEL = "Accepted result"
ACCEPTED_TIP = ("Accepted result: the response status was OK and the displacement data passed the "
                "dashboard's checks. This is not a structural verification.")
FRAME_NOTE = ("Components in the solver frame REV03_YUP (solver X / Y / Z). The mapping to the "
              "bridge viewer's axes is unresolved.")
FIXED_TEXT = "0 (fixed)"
FIXED_TIP = ("Restrained by a support (zero displacement). Derived from the support definition "
             "sent with this analysis.")

COMPONENT_LABELS: Dict[str, str] = {
    "UX": "UX (solver X)", "UY": "UY (solver Y)", "UZ": "UZ (solver Z)",
    "RX": "RX (about solver X)", "RY": "RY (about solver Y)", "RZ": "RZ (about solver Z)"}
COLUMNS: Tuple[str, ...] = ("Node ID", "UX (mm) solver X", "UY (mm) solver Y", "UZ (mm) solver Z",
                            "|U| (mm)", "RX (mrad) solver X", "RY (mrad) solver Y",
                            "RZ (mrad) solver Z")
_DISP_FIELDS = ("order", "nodes")
_DISP_OPTIONAL = ("units",)
_DIAG_FIELDS = {"code", "location", "message"}


@dataclass(frozen=True, eq=False)
class DisplacementResult:
    accepted: bool
    source: str
    request_id: object
    case_id: object
    reasons: Tuple[str, ...] = ()
    warnings: Tuple[str, ...] = ()
    values: Dict[int, Tuple[float, ...]] = field(default_factory=dict)       # node -> 6 SI values
    restrained: Dict[int, Tuple[bool, ...]] = field(default_factory=dict)
    magnitude: Dict[int, float] = field(default_factory=dict)              # |U| in m
    rank: Dict[int, int] = field(default_factory=dict)                     # 1 = largest |U|
    max_u: float = 0.0
    max_node: object = None
    max_ties: int = 0

    @property
    def is_demo(self) -> bool:
        return self.source == SOURCE_DEMO


# ---------------------------------------------------------------- small helpers
def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _ids(ids) -> str:
    ids = sorted(ids)
    head = ", ".join(str(i) for i in ids[:5])
    return head + (f" … ({len(ids)} in total)" if len(ids) > 5 else "")


def _rejected(source, ctx, reasons) -> DisplacementResult:
    ctx = ctx if isinstance(ctx, dict) else {}
    return DisplacementResult(False, source, ctx.get("request_id"), ctx.get("case_id"),
                              reasons=tuple(reasons))


# ---------------------------------------------------------------- checks
def _restrained(ctx, node_ids, reasons) -> Dict[int, Tuple[bool, ...]]:
    out = {n: (False,) * 6 for n in node_ids}
    supports = ctx.get("supports")
    if not isinstance(supports, list):
        reasons.append("support definition sent with the request is missing or not a list")
        return out
    seen = set()
    for k, s in enumerate(supports):
        loc = f"support entry {k}"
        if not (isinstance(s, dict) and set(s) == {"node", "restraints"}):
            reasons.append(f"{loc} must be {{node, restraints}}")
            continue
        n, flags = s["node"], s["restraints"]
        if not _is_int(n) or n not in out:
            reasons.append(f"{loc}: support node {n!r} is not in the loaded model")
            continue
        if n in seen:
            reasons.append(f"{loc}: duplicate support for node {n}")
            continue
        if not (isinstance(flags, list) and len(flags) == 6 and all(isinstance(f, bool) for f in flags)):
            reasons.append(f"{loc}: support restraints must be six booleans (UX … RZ)")
            continue
        seen.add(n)
        out[n] = tuple(flags)
    return out


def _warnings(resp, reasons) -> Tuple[str, ...]:
    diags = resp.get("diagnostics", [])
    if not (isinstance(diags, list) and all(
            isinstance(d, dict) and set(d) == _DIAG_FIELDS and all(isinstance(d[f], str) for f in d)
            for d in diags)):
        reasons.append("diagnostics must be a list of {code, location, message}")
        return ()
    return tuple(f"{d['code']} {d['location']}: {d['message']}" for d in diags)


def _check_displacements(disp, node_ids, restrained, reasons) -> Dict[int, Tuple[float, ...]]:
    """The proposed layout (pending the solver partner's confirmation)."""
    if not isinstance(disp, dict):
        reasons.append("results.displacements must be a JSON object")
        return {}
    for f in _DISP_FIELDS:
        if f not in disp:
            reasons.append(f"results.displacements: missing field {f!r}")
    for f in disp:
        if f not in _DISP_FIELDS + _DISP_OPTIONAL:
            reasons.append(f"results.displacements: unknown field {f!r}")
    if "order" in disp and disp["order"] != list(ORDER):
        reasons.append(f"results.displacements.order must be exactly {list(ORDER)}")
    nodes = disp.get("nodes")
    if "nodes" in disp and not isinstance(nodes, list):
        reasons.append("results.displacements.nodes must be a list")
    if reasons:
        return {}
    values: Dict[int, Tuple[float, ...]] = {}
    dup = set()
    for k, e in enumerate(nodes):
        loc = f"node entry {k}"
        if not (isinstance(e, dict) and set(e) == {"node", "values"}):
            reasons.append(f"{loc} must be {{node, values}}")
            continue
        n, v = e["node"], e["values"]
        if not _is_int(n):
            reasons.append(f"{loc}: node ID {n!r} must be a whole number")
            continue
        if not (isinstance(v, list) and len(v) == 6):
            reasons.append(f"node {n}: expected 6 values (UX … RZ)")
            continue
        if not all(_is_num(x) for x in v):
            reasons.append(f"node {n}: every value must be a finite number")
            continue
        if n in values:
            dup.add(n)
            continue
        values[n] = tuple(float(x) for x in v)
    if dup:
        reasons.append(f"duplicate node entries: {_ids(dup)}")
    expected = set(node_ids)
    extra, missing = set(values) - expected, expected - set(values)
    if extra:
        reasons.append(f"nodes not in the loaded model: {_ids(extra)}")
    if missing and not reasons:
        reasons.append(f"nodes missing from the result: {_ids(missing)}")
    bad = sorted(n for n, v in values.items() if n in restrained
                 and any(f and x != 0.0 for f, x in zip(restrained[n], v)))
    if bad:
        reasons.append(f"restrained components are not zero at nodes: {_ids(bad)}")
    return {} if reasons else values


def evaluate(response, context, node_ids: Iterable[int], source: str = SOURCE_SOLVER) -> DisplacementResult:
    """Check a response against what was sent and the loaded model's node IDs.
    Returns an accepted result (with values) or a rejected one (with reasons)."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}, got {source!r}")
    node_ids = tuple(node_ids)
    reasons: List[str] = []
    if not isinstance(context, dict):
        return _rejected(source, None, ["request context is missing"])
    if not isinstance(response, dict):
        return _rejected(source, context, ["the response is not a JSON object"])
    if response.get("protocol") != PROTOCOL:
        reasons.append(f"unsupported protocol {response.get('protocol')!r} (expected {PROTOCOL!r})")
    if response.get("kind") != "response":
        reasons.append(f"kind must be 'response', got {response.get('kind')!r}")
    if response.get("request_id") != context.get("request_id"):
        reasons.append(f"request_id {response.get('request_id')!r} does not match the request "
                       f"{context.get('request_id')!r}")
    warnings = _warnings(response, reasons)
    status = response.get("status")
    if status != "OK":
        detail = "; ".join(warnings) or "no diagnostics given"
        reasons.append(f"solve status {status} (not OK): {detail}" if status is not None
                       else "solve status is missing")
        return _rejected(source, context, reasons)
    results = response.get("results")
    if not isinstance(results, dict):
        reasons.append("results must be a JSON object when the status is OK")
        return _rejected(source, context, reasons)
    if "displacements" not in results:
        reasons.append("results contain no displacements")
        return _rejected(source, context, reasons)
    restrained = _restrained(context, node_ids, reasons)
    if reasons:
        return _rejected(source, context, reasons)
    values = _check_displacements(results["displacements"], node_ids, restrained, reasons)
    if reasons:
        return _rejected(source, context, reasons)

    mag = {n: math.hypot(v[0], v[1], v[2]) for n, v in values.items()}
    max_u = max(mag.values(), default=0.0)
    at_max = sorted(n for n, m in mag.items() if m == max_u)
    rank = {n: 1 + sum(1 for o in mag.values() if o > m) for n, m in mag.items()}
    return DisplacementResult(True, source, context.get("request_id"), context.get("case_id"),
                              (), warnings, values, restrained, mag, rank, max_u,
                              at_max[0] if at_max else None, max(len(at_max) - 1, 0))


# ---------------------------------------------------------------- display text
def _fmt(v: float, decimals: int) -> str:
    if v == 0:
        return f"{0.0:.{decimals}f}"                       # never "-0.000"
    s = f"{v:.{decimals}f}"
    return f"{v:.1e}" if float(s) == 0 else s              # tiny non-zero: not shown as zero


def fmt_mm(metres: float) -> str:
    return _fmt(metres * 1000.0, 3)


def fmt_mrad(radians: float) -> str:
    return _fmt(radians * 1000.0, 4)


def component_text(result: DisplacementResult, node: int, k: int) -> str:
    """Display text of component k (0..5) at a node: mm / mrad, or "0 (fixed)"."""
    if result.restrained.get(node, (False,) * 6)[k]:
        return FIXED_TEXT
    v = result.values[node][k]
    return fmt_mm(v) if k < 3 else fmt_mrad(v)


def state_text(result: DisplacementResult) -> str:
    if not result.accepted:
        return "Not shown: result rejected"
    text = ACCEPTED_LABEL + (" (with warnings)" if result.warnings else "")
    return f"{DEMO_LABEL} · {text}" if result.is_demo else text


def max_text(result: DisplacementResult) -> str:
    if result.max_u == 0.0:
        return "|U|max = 0 (no movement)"
    others = (f" (+{result.max_ties} other{'s' if result.max_ties > 1 else ''})"
              if result.max_ties else "")
    return f"|U|max = {fmt_mm(result.max_u)} mm at node {result.max_node}{others}"


def summary_text(result: DisplacementResult) -> str:
    if not result.accepted:
        return state_text(result)
    return (f"{state_text(result)} · Load case {result.case_id} · {max_text(result)} · "
            f"{len(result.values)} nodes · solver frame {FRAME}")
