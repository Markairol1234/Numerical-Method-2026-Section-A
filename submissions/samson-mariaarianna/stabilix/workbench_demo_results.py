"""TEMPORARY demo displacements (2026-11-05): DEMO DATA — NOT AN ENGINEERING ANALYSIS.

Builds a synthetic response in the proposed `results.displacements` layout so
the results interface can be inspected before any solver output exists.  The
values follow obvious saw-tooth patterns of the node's position in ID order:
they are not a deflected shape and mean nothing structurally.  The window
loads them through the same checks as solver output, always with the DEMO
source, so every surface carries the demo label.

The demo restrains two nodes chosen only to show "0 (fixed)" cells: the lowest
and highest node IDs that are NOT bridge support locations, so the demo does
not suggest that the real support restraints are known.

Nothing is read from or written to disk; no model definition is changed.
Standard library only.  To remove the demo, see DEMO_ENABLED in
bridge_workbench.py.
"""
from __future__ import annotations

from typing import Iterable, List, Tuple

DEMO_REQUEST_ID = "demo-displacements-v1"
DEMO_CASE_ID = "DEMO"
TINY = 2.0e-8                      # m: shows the scientific-notation format (0.00002 mm)


def demo_restrained_nodes(node_ids: Iterable[int], support_locations: Iterable[int]) -> Tuple[int, ...]:
    ids = sorted(set(node_ids) - set(support_locations))
    return tuple(ids[:1] + ids[-1:]) if len(ids) > 1 else tuple(ids)


def _values(k: int) -> List[float]:
    return [0.0005 * (k % 20),            # UX  0 … 9.5 mm  (saw-tooth, period 20)
            -0.0004 * (k % 13),           # UY  0 … -4.8 mm (period 13)
            0.0002 * ((k % 7) - 3),       # UZ  -0.6 … 0.6 mm
            0.00005 * ((k % 5) - 2),      # RX  -0.1 … 0.1 mrad
            0.00002 * ((k % 3) - 1),      # RY
            -0.00003 * (k % 4)]           # RZ


def build_demo(node_ids: Iterable[int], support_locations: Iterable[int]) -> Tuple[dict, dict]:
    """(response, request context) for the window's result checks."""
    ids = sorted(node_ids)
    fixed = demo_restrained_nodes(ids, support_locations)
    nodes = []
    for k, n in enumerate(ids):
        v = [0.0] * 6 if n in fixed else _values(k)
        if k == 1 and n not in fixed:
            v[0] = TINY
        nodes.append({"node": n, "values": v})
    response = {"protocol": "frame-solver/1", "kind": "response", "request_id": DEMO_REQUEST_ID,
                "status": "OK", "diagnostics": [],
                "results": {"displacements": {"order": ["UX", "UY", "UZ", "RX", "RY", "RZ"],
                                              "units": ["m", "m", "m", "rad", "rad", "rad"],
                                              "nodes": nodes}}}
    context = {"request_id": DEMO_REQUEST_ID, "case_id": DEMO_CASE_ID,
               "supports": [{"node": n, "restraints": [True] * 6} for n in fixed]}
    return response, context
