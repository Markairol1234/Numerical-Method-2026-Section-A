"""Corrected replacement for the original geometry.py (kept as bridge/geometry_original_core.py).

The original needed the `core.solver / core.sections` classes and contained geometry errors (cables below the deck, tower members
spanning both towers, unanchored cables, 67 m instead of 75 m clearance, 160 m sag instead of 144 m).  This module keeps the entry
points the viewer / old scripts use and builds the corrected model with gg_solver.bridge_model instead (no `core` dependency).
"""
from gg_solver.bridge_model import (BridgeParams, build_bridge, add_bridge_cases, to_viewer_model, audit_core_geometry, from_core_model)  # noqa: F401

GGB_DIMENSIONS = BridgeParams()


def build_golden_gate_solver_model(dimension="3D", params=None):
    """Analysis model (gg_solver.Model3D) with load cases."""
    from gg_solver.databases import Catalog
    m = build_bridge(dimension, Catalog("Standard Metric"), params)
    add_bridge_cases(m, params)
    return m


def build_golden_gate_elevation(params=None):
    """Same name as the original: returns the model object the OpenGL architectural viewer expects (nodes in mm, elements with groups)."""
    return to_viewer_model(build_golden_gate_solver_model("3D", params))
