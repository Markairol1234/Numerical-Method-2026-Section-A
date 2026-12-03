"""Deformed-shape geometry for accepted BRIDGE_REVISED results (2026-11-07).

Pure functions (NumPy only; no Qt, no solver, no file access).  They build NEW arrays for a
display overlay; the original SceneData / BridgeData arrays are never written.

Inputs are the bridge-frame nodal displacements of an accepted
workbench_results_file.FileResult (`FileResult.values`, node ID -> (UX, UY, UZ, RX, RY, RZ),
metres / radians, frame BRIDGE_ZUP).  The 3D viewer draws the same BRIDGE_ZUP coordinates in
metres, so NO coordinate transformation is applied here (verified in the read-only inspection:
the results checker already confirms the solver-frame copy converts to these values).
Solver-frame or demo `workbench_results.DisplacementResult` objects must not be used.

    X_deformed = X + scale * UX,  Y_deformed = Y + scale * UY,  Z_deformed = Z + scale * UZ

Displacements are matched to geometry by node ID, never by array position.  Every geometry
node must have exactly one finite record; missing, extra, duplicate or non-finite records and
negative / non-finite scales are refused (nothing partial is ever returned).  Members are drawn
as straight lines between displaced end nodes (bending within a member is not shown).
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, Mapping, Sequence, Tuple, Union

import numpy as np

SCALES: Tuple[int, ...] = (0, 1, 10, 50, 100, 200)
DEFAULT_SCALE = 100
DEFORMED_COLOR = (0.93, 0.42, 0.0, 1.0)          # deep orange: contrasts with grey and magenta
ORIGINAL_COLOR = (0.78, 0.78, 0.78, 1.0)         # light grey reference geometry


class DeformedShapeError(ValueError):
    """The displacements or scale cannot produce a deformed shape (nothing is drawn)."""


def check_scale(scale) -> float:
    if isinstance(scale, bool) or not isinstance(scale, (int, float, np.integer, np.floating)):
        raise DeformedShapeError(f"scale must be a number, got {scale!r}")
    s = float(scale)
    if not math.isfinite(s):
        raise DeformedShapeError(f"scale must be finite, got {scale!r}")
    if s < 0:
        raise DeformedShapeError(f"scale must not be negative, got {scale!r}")
    return s


def _records(values: Union[Mapping, Iterable]) -> Dict[int, Tuple[float, float, float]]:
    """Node ID -> (UX, UY, UZ); refuses duplicates, bad IDs and non-finite components."""
    pairs = values.items() if isinstance(values, Mapping) else values
    out: Dict[int, Tuple[float, float, float]] = {}
    for nid, vec in pairs:
        if isinstance(nid, bool) or not isinstance(nid, (int, np.integer)):
            raise DeformedShapeError(f"displacement record has a non-integer node ID {nid!r}")
        nid = int(nid)
        if nid in out:
            raise DeformedShapeError(f"more than one displacement record for node {nid}")
        try:
            comps = [float(c) for c in vec]
        except (TypeError, ValueError):
            raise DeformedShapeError(f"node {nid}: displacement is not a list of numbers") from None
        if len(comps) not in (3, 6):
            raise DeformedShapeError(f"node {nid}: expected 6 components (UX..RZ), got {len(comps)}")
        if not all(math.isfinite(c) for c in comps):
            raise DeformedShapeError(f"node {nid}: displacement is not finite")
        out[nid] = (comps[0], comps[1], comps[2])
    return out


def _ids(ids) -> str:
    ids = sorted(ids)
    return ", ".join(map(str, ids[:10])) + (f" … ({len(ids)} in all)" if len(ids) > 10 else "")


def deformed_positions(node_ids: Sequence[int], positions: np.ndarray, values, scale) -> np.ndarray:
    """New (n, 3) array of deformed node positions, in the order of `node_ids`."""
    s = check_scale(scale)
    pos = np.asarray(positions, dtype=float)
    if pos.shape != (len(node_ids), 3):
        raise DeformedShapeError(f"positions must be ({len(node_ids)}, 3), got {pos.shape}")
    rec = _records(values)
    geo = [int(n) for n in node_ids]
    missing, extra = set(geo) - set(rec), set(rec) - set(geo)
    if missing:
        raise DeformedShapeError(f"no displacement for geometry nodes: {_ids(missing)}")
    if extra:
        raise DeformedShapeError(f"displacements for nodes not in the geometry: {_ids(extra)}")
    u = np.array([rec[n] for n in geo], dtype=float).reshape(-1, 3)
    return pos + s * u                                        # a new array; inputs untouched


def deformed_segments(node_ids: Sequence[int], deformed: np.ndarray,
                      member_nodes: Sequence[Tuple[int, int]]) -> np.ndarray:
    """New (2m, 3) segment array (start, end per member, in member order), by node ID."""
    index = {int(n): k for k, n in enumerate(node_ids)}
    try:
        rows = [index[int(n)] for pair in member_nodes for n in pair]
    except KeyError as exc:
        raise DeformedShapeError(f"member refers to node {exc.args[0]} which is not in the geometry") from None
    return np.asarray(deformed, dtype=float)[rows].reshape(-1, 3)


def max_translation(values) -> Tuple[int, float]:
    """(node ID, |u| in metres) of the largest translation; smallest ID on ties."""
    rec = _records(values)
    if not rec:
        raise DeformedShapeError("no displacement records")
    mags = {n: math.sqrt(math.fsum(c * c for c in v)) for n, v in rec.items()}
    top = max(mags.values())
    node = min(n for n, m in mags.items() if m == top)
    return node, top


def scale_kind(scale) -> str:
    s = check_scale(scale)
    return "UNDEFORMED" if s == 0 else "TRUE" if s == 1 else "AMPLIFIED" if s > 1 else "REDUCED"


def _fmt_scale(s: float) -> str:
    return str(int(s)) if s == int(s) else f"{s:g}"


def scale_label(scale, max_node: int, max_value_m: float) -> str:
    """The one-line label shown whenever the deformed shape is on screen."""
    s = check_scale(scale)
    true = f"true maximum displacement {max_value_m * 1000:.1f} mm at node {max_node}"
    kind = scale_kind(s)
    if kind == "UNDEFORMED":
        return (f"UNDEFORMED GEOMETRY — scale 0× (deformed overlay coincides with the original) · {true}")
    if kind == "TRUE":
        return f"TRUE SCALE — displacements × 1 (drawn at their computed size) · {true}"
    if kind == "AMPLIFIED":
        return (f"AMPLIFIED FOR DISPLAY — Displacements × {_fmt_scale(s)} · not physical movement · {true}")
    return f"REDUCED FOR DISPLAY — Displacements × {_fmt_scale(s)} · {true}"
