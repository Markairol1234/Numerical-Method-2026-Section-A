
# ---- part 1: write the header, imports, loader, and class skeleton ----
p = r"c:/Users/Job/1Final Project/bridge_dashboard_1.1.py"
content = """\"\"\"bridge_dashboard_1.1.py -- REV03 dashboard with the integrated frame solver.

Builds on bridge_dashboard.py (unchanged) and integrates the
frame3d_analysis_1.1 direct-stiffness 3D frame solver, so the dashboard now
has an analysis and a solver alongside the existing bridge 3D geometry view.

Version 1.1 adds:
  * the frame3d_analysis_1.1 solver (Sydney Harbour Bridge model input) is
    loaded read-only and its functions are callable from the dashboard;
  * Solve Model / Validate Model / View Results are ENABLED and run the
    integrated solver (the geometry-only base dashboard disables them);
  * an "Analysis & Results" tab shows support reactions, nodal
    displacements, member axial forces, extreme member forces and optional
    modal frequencies;
  * the 3D geometry view, explorer, info cards and diagnostics are unchanged.

Honest status: the solver uses the same documented assumptions as
frame3d_analysis_1.1 -- placeholder sections/materials ("UNASSIGNED"),
PINNED bearings at nodes 204, 232, 262, 290 (an assumption; the source says
restraint "TBD"), and no loads are defined.  With that default input the
static solution is trivially zero; the numbers are GEOMETRY-SOLVE ONLY /
NOT ANALYSIS GRADE, exactly as the source data classification states.

Launch (from this folder):
    python bridge_dashboard_1.1.py
    python bridge_dashboard_1.1.py --auto-close 10      # closes itself (checks)
\"\"\"

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtGui import QAction  # noqa: E402
from PyQt6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QPushButton,
                             QSpinBox, QTextBrowser, QVBoxLayout, QWidget)

import bridge_dashboard as bd  # noqa: E402   (the unchanged geometry dashboard)

SOLVER_FILE = Path(__file__).resolve().parent / "frame3d_analysis" / "frame3d_analysis_1.1.py"

WINDOW_TITLE_1_1 = "SYDNEY HARBOUR BRIDGE - GEOMETRY + FRAME ANALYSIS (v1.1)"


def _load_solver():
    \"\"\"Load frame3d_analysis_1.1.py as a module.

    Its file name contains a dot, which a normal ``import
    frame3d_analysis_1.1`` cannot handle, so importlib is used.  The module
    only builds data structures and defines functions at import time (its
    ``main()`` is guarded), so loading is side-effect free.
    \"\"\"
    spec = importlib.util.spec_from_file_location(
        "frame3d_analysis_v11", str(SOLVER_FILE))
    if spec is None or spec.loader is None:
        raise ImportError("cannot load the solver module: " + str(SOLVER_FILE))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_bridge_solver_model():
    \"\"\"Build the frame solver's model and cache it once.\"\"\"
    solver = _load_solver()
    return solver.build_model()


class BridgeDashboard11(bd.BridgeDashboard):
    \"\"\"REV03 dashboard: bridge 3D geometry view + integrated frame solver.\"\"\"

    def __init__(self):
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE_1_1)
        self._solver = _load_solver()
        self._solver_model = None
        self._static_results = None
        self._modal_lines = []
        self._install_analysis_tab()
        self._enable_analysis_controls()
        self.solver_status.setText("SOLVER ENABLED (v1.1) - frame3d_analysis_1.1")
        self.validation_value.setText(
            "Not run yet - use Solve / Validate / the Analysis tab")
        self._update_diagnostics_line()
        self.statusBar().showMessage(
            "Sydney Harbour Bridge - geometry + frame analysis (v1.1) - "
            + bd.STATUS_BANNER)

"""
with open(p, "w", encoding="utf-8") as f:
    f.write(content)
print("part 1 written:", len(content), "chars")
