"""Support-reaction display data for accepted BRIDGE_REVISED results (2026-11-07).

Pure functions (NumPy only; no Qt, no solver, no file access).  They build NEW arrays and table
rows for a display overlay; the FileResult, geometry and scene arrays are never written.

Input: `FileResult.reactions` of an accepted BRIDGE_REVISED results file — node ID ->
(FX, FY, FZ, MX, MY, MZ) in N and N*m, frame BRIDGE_ZUP (X along, Y transverse, Z up).  The
results checker has already confirmed that frame (the solver-frame copy converts to these values),
and the 3D viewer draws the same frame, so NO transformation is applied here.

Convention (approved, Option A): a reaction is the force applied BY THE SUPPORT TO THE BRIDGE.
Positive FZ points up; FX and FY follow their signs.  Each arrow's HEAD is at the support node and
its TAIL at  support_position - scale * force_vector,  with one common scale (metres of arrow per
MN) for every support and component, so relative lengths stay truthful.  Arrow lengths are
display scaling only; tables always show the computed values.

The supports' restraint states are not known to the workbench, so nothing here labels a support
"pinned"; moments are shown as computed (near-zero values as "≈ 0", with the value kept).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np

FRAME = "BRIDGE_ZUP"
SCALES_M_PER_MN: Tuple[float, ...] = (0.1, 0.25, 0.5, 1.0)
DEFAULT_SCALE = 0.5                                  # 1 MN = 0.5 m
VERTICAL_COLOR = (0.0, 0.50, 0.15, 1.0)             # dark green: FZ
HORIZONTAL_COLOR = (0.30, 0.10, 0.75, 1.0)          # violet: (FX, FY)
ZERO_MOMENT_TOL_NM = 1e-3                           # |M| below this (N*m) is shown as "≈ 0"
CONVENTION = "arrows show the force applied BY each support TO the bridge"


class ReactionError(ValueError):
    """The reactions or scale cannot be displayed (nothing is drawn or tabulated)."""


@dataclass(frozen=True)
class ReactionArrow:
    node: int
    component: str                                   # "vertical" (FZ) or "horizontal" (FX, FY)
    force_n: Tuple[float, float, float]             # the computed force vector (N), bridge frame
    tail: Tuple[float, float, float]
    head: Tuple[float, float, float]                # = the support node position


def check_scale(scale) -> float:
    if isinstance(scale, bool) or not isinstance(scale, (int, float, np.integer, np.floating)):
        raise ReactionError(f"arrow scale must be a number, got {scale!r}")
    s = float(scale)
    if not math.isfinite(s):
        raise ReactionError(f"arrow scale must be finite, got {scale!r}")
    if s < 0:
        raise ReactionError(f"arrow scale must not be negative, got {scale!r}")
    return s


def check_reactions(reactions: Union[Mapping, Iterable], supports: Sequence[int],
                    frame: str = FRAME) -> Dict[int, Tuple[float, ...]]:
    """Exactly one record of 6 finite components for each support node, and no other node."""
    if frame != FRAME:
        raise ReactionError(f"reactions must be in the bridge frame {FRAME}, got {frame!r}")
    pairs = reactions.items() if isinstance(reactions, Mapping) else reactions
    out: Dict[int, Tuple[float, ...]] = {}
    for nid, vec in pairs:
        if isinstance(nid, bool) or not isinstance(nid, (int, np.integer)):
            raise ReactionError(f"reaction record has a non-integer node ID {nid!r}")
        nid = int(nid)
        if nid in out:
            raise ReactionError(f"more than one reaction record for node {nid}")
        try:
            comps = tuple(float(c) for c in vec)
        except (TypeError, ValueError):
            raise ReactionError(f"node {nid}: reaction is not a list of numbers") from None
        if len(comps) != 6:
            raise ReactionError(f"node {nid}: expected 6 components (FX..MZ), got {len(comps)}")
        if not all(math.isfinite(c) for c in comps):
            raise ReactionError(f"node {nid}: reaction is not finite")
        out[nid] = comps
    sup = [int(n) for n in supports]
    if len(set(sup)) != len(sup) or not sup:
        raise ReactionError("the support list must be non-empty with distinct node IDs")
    missing, extra = set(sup) - set(out), set(out) - set(sup)
    if missing:
        raise ReactionError(f"no reaction for support nodes {sorted(missing)}")
    if extra:
        raise ReactionError(f"reactions at nodes that are not supports: {sorted(extra)}")
    return {n: out[n] for n in sup}


def arrows(reactions, supports: Sequence[int], node_positions: Mapping[int, Sequence[float]],
           scale_m_per_mn) -> List[ReactionArrow]:
    """Vertical and horizontal arrows for every support (zero-length arrows are left out)."""
    s = check_scale(scale_m_per_mn)
    rec = check_reactions(reactions, supports)
    out: List[ReactionArrow] = []
    for n in rec:
        if n not in node_positions:
            raise ReactionError(f"support node {n} has no position in the geometry")
        p = np.asarray(node_positions[n], dtype=float)
        fx, fy, fz = rec[n][:3]
        for comp, f in (("vertical", (0.0, 0.0, fz)), ("horizontal", (fx, fy, 0.0))):
            v = np.asarray(f, dtype=float)
            if s == 0.0 or not np.any(v):
                continue
            tail = p - s * v / 1e6                      # metres per MN
            out.append(ReactionArrow(n, comp, tuple(map(float, f)), tuple(map(float, tail)),
                                     tuple(map(float, p))))
    return out


def arrow_rows(arrow_list: Sequence[ReactionArrow], component: str) -> np.ndarray:
    """(k, 6) [tail, head] rows for one component (the VisPy Arrow 'arrows' layout)."""
    rows = [a.tail + a.head for a in arrow_list if a.component == component]
    return np.array(rows, dtype=float).reshape(-1, 6)


def label_position(arrow_list: Sequence[ReactionArrow], node: int, node_pos, drop_m: float = 2.0):
    """Below the tail of the vertical arrow (or the node itself when there is none)."""
    tails = [a.tail for a in arrow_list if a.node == node and a.component == "vertical"]
    base = np.asarray(tails[0] if tails else node_pos, dtype=float)
    return tuple(map(float, base - np.array([0.0, 0.0, drop_m])))


def label_anchors(supports: Sequence[int], node_positions: Mapping[int, Sequence[float]]) -> List[str]:
    """Horizontal text anchor per support so each label extends INWARD (toward mid-span):
    'left' (text to the right) at the low-x end, 'right' (text to the left) at the high-x end."""
    xs = [float(node_positions[n][0]) for n in supports]
    mid = (min(xs) + max(xs)) / 2.0
    return ["left" if x <= mid else "right" for x in xs]


def label_positions(arrow_list: Sequence[ReactionArrow], supports: Sequence[int],
                    node_positions: Mapping[int, Sequence[float]], drop_m: float = 2.0,
                    stagger_m: float = 20.0) -> List[Tuple[float, float, float]]:
    """One label position per support.  Supports at the same x (seen one behind the other in
    front views) are staggered downward so their labels do not overlap."""
    order: Dict[float, List[int]] = {}
    for n in supports:
        order.setdefault(round(float(node_positions[n][0]), 6), []).append(n)
    rank = {n: k for ns in order.values() for k, n in enumerate(sorted(ns, key=lambda m: node_positions[m][1]))}
    return [label_position(arrow_list, n, node_positions[n], drop_m + stagger_m * rank[n]) for n in supports]


def resultant_n(vec6) -> float:
    return math.sqrt(math.fsum(c * c for c in vec6[:3]))


def fmt_kn(value_n: float) -> str:
    text = f"{value_n / 1e3:,.1f}"
    return "0.0" if text == "-0.0" else text                # no negative zero for tiny values


def fmt_knm(value_nm: float) -> str:
    return "≈ 0" if abs(value_nm) < ZERO_MOMENT_TOL_NM else f"{value_nm / 1e3:,.3f}"


def node_label(node: int, vec6) -> str:
    return f"Node {node} · R = {resultant_n(vec6) / 1e6:.2f} MN"


COLUMNS = ("Support node", "FX (kN)", "FY (kN)", "FZ (kN)", "|F| (kN)", "MX (kN·m)", "MY (kN·m)", "MZ (kN·m)")


def table(reactions, supports: Sequence[int]):
    """Rows of (label, [(text, value in SI)...]) for every support plus a totals row."""
    rec = check_reactions(reactions, supports)
    rows = []
    for n in rec:
        v = rec[n]
        rows.append((str(n), [(fmt_kn(v[0]), v[0]), (fmt_kn(v[1]), v[1]), (fmt_kn(v[2]), v[2]),
                              (fmt_kn(resultant_n(v)), resultant_n(v)),
                              (fmt_knm(v[3]), v[3]), (fmt_knm(v[4]), v[4]), (fmt_knm(v[5]), v[5])]))
    tot = [math.fsum(rec[n][k] for n in rec) for k in range(6)]
    rows.append(("Total", [(fmt_kn(tot[0]), tot[0]), (fmt_kn(tot[1]), tot[1]), (fmt_kn(tot[2]), tot[2]),
                           (fmt_kn(resultant_n(tot)), resultant_n(tot)), ("—", None), ("—", None), ("—", None)]))
    return rows, tot


def balance(reactions, supports: Sequence[int], applied_total: Sequence[float]) -> dict:
    """Force totals of the reactions against the recorded applied-load total (N)."""
    rec = check_reactions(reactions, supports)
    if len(applied_total) < 3 or not all(math.isfinite(float(c)) for c in applied_total[:3]):
        raise ReactionError("the applied-load total must have 3 finite force components")
    r = [math.fsum(rec[n][k] for n in rec) for k in range(3)]
    a = [float(c) for c in applied_total[:3]]
    resid = [x + y for x, y in zip(r, a)]
    scale = max(abs(c) for c in a + r) or 1.0
    return {"reaction_total": r, "applied_total": a, "residual": resid,
            "relative": max(abs(c) for c in resid) / scale}


def balance_text(b: dict) -> str:
    return (f"Applied self-weight total FZ {b['applied_total'][2] / 1e3:,.2f} kN (negative = downward); "
            f"reactions total FZ {b['reaction_total'][2] / 1e3:,.2f} kN (positive = upward); force balance residual "
            f"{max(abs(c) for c in b['residual']):.2e} N (relative {b['relative']:.1e})")


def scale_label(scale_m_per_mn) -> str:
    s = check_scale(scale_m_per_mn)
    if s == 0:
        return "ARROWS NOT DRAWN (display scale 0) · the RESULTS table shows the computed reactions"
    return (f"ARROW LENGTHS SCALED FOR DISPLAY — 1 MN = {s:g} m · {CONVENTION} · "
            "the RESULTS table shows the computed reactions")
