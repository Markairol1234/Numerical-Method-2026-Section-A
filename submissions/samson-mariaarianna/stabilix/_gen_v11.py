
# Write bridge_dashboard_1.1.py from parts (avoids escaping issues)
p = r"c:/Users/Job/1Final Project/bridge_dashboard_1.1.py"

# ---- PART 1: header, docstring, imports, loader, class start ----
part1 = r'''
"""bridge_dashboard_1.1.py -- REV03 dashboard with the integrated frame solver.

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
"""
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
    """Load frame3d_analysis_1.1.py as a module.

    Its file name contains a dot, which a normal ``import
    frame3d_analysis_1.1`` cannot handle, so importlib is used.  The module
    only builds data structures and defines functions at import time (its
    ``main()`` is guarded), so loading is side-effect free.
    """
    spec = importlib.util.spec_from_file_location(
        "frame3d_analysis_v11", str(SOLVER_FILE))
    if spec is None or spec.loader is None:
        raise ImportError("cannot load the solver module: " + str(SOLVER_FILE))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_bridge_solver_model():
    """Build the frame solver's model and cache it once."""
    solver = _load_solver()
    return solver.build_model()


class BridgeDashboard11(bd.BridgeDashboard):
    "REV03 dashboard: bridge 3D geometry view + integrated frame solver."

    def __init__(self):
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE_1_1)
        self._solver = _load_solver()
        self._solver_model = None
        self._static_results = None

    # ------------------------------------------------------------- controls
    def _enable_analysis_controls(self):
        "Re-enable the Solve / Validate / View Results controls that the "
        "geometry-only base dashboard disables, and re-point their wording."
        for act in self.findChildren(QAction):
            name = act.text().replace("&", "").strip()
            if bd._is_analysis_control(name) or "results" in name.lower():
                act.setEnabled(True)
                act.setToolTip("Run the integrated frame solver (v1.1)")

        for btn in self.findChildren(QPushButton):
            t = btn.text()
            if (bd._is_analysis_control(t)
                    or "solve model" in t.lower()
                    or "validate model" in t.lower()
                    or "view results" in t.lower()):
                btn.setEnabled(True)
                btn.setText(t.replace("  (disabled)", "").strip())

    # ---------------------------------------------------------- analysis tab
    def _install_analysis_tab(self):
        "Add an Analysis & Results tab next to the existing bridge tabs."
        tabs = self.right_tabs
        for i in range(tabs.count()):
            if tabs.tabText(i) == "Results":
                tabs.removeTab(i)
                break

        self.analysis_page = QWidget()
        layout = QVBoxLayout(self.analysis_page)
        layout.setContentsMargins(6, 6, 6, 6)

        note = QLabel(
            bd.NOT_VERIFIED +
            "\n\nSolver: frame3d_analysis_1.1 (direct stiffness method).  Same "
            "bridge geometry as the 3D view: 319 nodes / 852 members; PINNED "
            "bearings at nodes 204, 232, 262, 290 (documented assumption; "
            "source restraint is TBD).  Sections and materials are "
            "placeholders; no loads are defined, so a default static run "
            "gives a trivially zero solution.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #f0b429; font-size: 11px;")
        layout.addWidget(note)

        controls = QHBoxLayout()
        self.analysis_run_btn = QPushButton("RUN STATIC ANALYSIS")
        self.analysis_run_btn.clicked.connect(self.solve_model)
        self.analysis_modal_btn = QPushButton("RUN MODAL ANALYSIS")
        self.analysis_modal_btn.clicked.connect(self._run_modal_clicked)
        modes_lbl = QLabel(" modes:")
        self.analysis_modes = QSpinBox()
        self.analysis_modes.setRange(1, 30)
        self.analysis_modes.setValue(5)
        self.analysis_modes.setToolTip("number of modes for the modal analysis")
        for w in (self.analysis_run_btn, self.analysis_modal_btn):
            controls.addWidget(w)
        controls.addWidget(modes_lbl)
        controls.addWidget(self.analysis_modes)
        controls.addStretch(1)
        layout.addLayout(controls)

        self.analysis_status = QLabel("Analysis not run yet.")
        self.analysis_status.setWordWrap(True)
        self.analysis_status.setStyleSheet("color: #9aa4b2;")
        layout.addWidget(self.analysis_status)

        self.analysis_browser = QTextBrowser()
        self.analysis_browser.setObjectName("analysisBrowser")
        self.analysis_browser.setStyleSheet(
            "QTextBrowser { font-family: Consolas, monospace; font-size: 11px; }")
        layout.addWidget(self.analysis_browser, 1)

        tabs.addTab(self.analysis_page, "Analysis & Results")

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
'''

# ---- PART 3: append solve_model + _run_modal + helpers ----
part3 = r'''

    # --------------------------------------------------------------- solve
    def _build_static_report(self):
        "Run linear_static and store a plain-dict report on self._static_results."
        node_ids, index, members = self._get_solver_model()
        U, reactions, F, fixed = self._solver.linear_static(node_ids, index, members)
        coords = np.array([self._solver.NODES[n] for n in node_ids])
        total = F + reactions
        force = total.reshape(-1, 6)[:, :3].sum(axis=0)
        moment = (total.reshape(-1, 6)[:, 3:].sum(axis=0)
                  + np.cross(coords, total.reshape(-1, 6)[:, :3]).sum(axis=0))
        scale = max(np.abs(F).max(), 1.0)
        ok = (max(np.abs(force).max(), np.abs(moment).max())
              < 1e-6 * scale * max(1.0, np.abs(coords).max()))
        axial = []
        for m in members:
            axial.append({"id": m["id"], "axial": float(m["end_forces"][6])})
        self._static_results = {
            "nodes": len(node_ids),
            "members": len(members),
            "dof": 6 * len(node_ids),
            "node_ids": node_ids,
            "U": U,
            "reactions": reactions,
            "index": index,
            "members": axial,
            "equilibrium_ok": bool(ok),
        }

    def solve_model(self):
        "Run the integrated frame3d_analysis_1.1 static solve and show the report."
        try:
            self._get_solver_model()
            self._build_static_report()
        except Exception as exc:  # noqa: BLE001
            self.analysis_status.setText("ERROR: " + str(exc))
            self.analysis_browser.setText("ERROR: " + str(exc) + "\n")
            self._notify("Analysis error", str(exc))
            return

        report = self._static_results
        lines = []
        lines.append("STATIC ANALYSIS - Sydney Harbour Bridge (frame solver v1.1)")
        lines.append("=" * 78)
        lines.append("Nodes: " + str(report["nodes"]) + ", Members: " + str(report["members"]) + ", DOF: " + str(report["dof"]))
        lines.append("Supports: " + ", ".join(str(n) for n in sorted(self._solver.SUPPORTS)))
        lines.append("")
        lines.append("Nodal displacements (global, m / rad)")
        lines.append("-" * 78)
        if report["U"] is not None:
            for i, n in enumerate(report["node_ids"]):
                row = report["U"][6 * i:6 * i + 6]
                lines.append("  Node " + str(n).rjust(4) + ": " + " ".join(
                    ("%+.6e" % v) for v in row))
        else:
            lines.append("  (no displacements computed)")
        lines.append("")
        lines.append("Support reactions (global, N / N.m)")
        lines.append("-" * 78)
        if report["reactions"] is not None:
            for n in sorted(self._solver.SUPPORTS):
                idx = report["index"][n]
                row = report["reactions"][6 * idx:6 * idx + 6]
                lines.append("  Node " + str(n).rjust(4) + ": " + " ".join(
                    ("%+.6e" % v) for v in row))
        lines.append("")
        lines.append("Member axial forces (tension positive, N)")
        lines.append("-" * 78)
        if report["members"] is not None:
            for m in report["members"]:
                lines.append("  Mem " + str(m["id"]).rjust(4) + ": " + ("%+.6e" % m.get("axial", 0.0)))
        lines.append("")
        lines.append("Extreme member forces (axial, N)")
        lines.append("-" * 78)
        if report["members"] is not None:
            axial = [abs(m.get("axial", 0.0)) for m in report["members"]]
            if axial:
                ext = max(axial)
                worst = axial.index(ext)
                lines.append("  Largest |N| = %.6e N (member %d)" % (ext, report["members"][worst]["id"]))
        lines.append("")
        lines.append("EQUILIBRIUM: " + ("OK" if report.get("equilibrium_ok") else "CHECK"))
        lines.append("")

        self.analysis_browser.setText("\n".join(lines))
        self.analysis_status.setText(
            "Done - " + str(report["nodes"]) + " nodes, " + str(report["members"]) + " members, " + str(report["dof"]) + " DOF")
        self.solver_status.setText("COMPLETED")
        self.statusBar().showMessage("Static analysis done - " + bd.STATUS_BANNER)

    def validate_model(self):
        "Run validation checks on the solved frame3d_analysis_1.1 model."
        self.validation_value.setText("RUNNING...")
        self.solver_status.setText("VALIDATING...")
        try:
            self._get_solver_model()
            if self._static_results is None:
                self._build_static_report()
            report = self._static_results
            checks = []
            checks.append(("Equilibrium (sum F, sum M ~ 0)",
                           bool(report.get("equilibrium_ok"))))
            ok_counts = (report["nodes"] == 319 and report["members"] == 852)
            checks.append(("Node/member counts match source (319/852)", ok_counts))
            checks.append(("DOF = 6 * nodes", report["dof"] == 6 * report["nodes"]))
            checks.append(("4 support locations modelled",
                           len(self._solver.SUPPORTS) == 4))
            U = report["U"]
            checks.append(("All displacements finite",
                           U is not None and bool(np.all(np.isfinite(U)))))
            R = report["reactions"]
            checks.append(("All reactions finite",
                           R is not None and bool(np.all(np.isfinite(R)))))
            passed = sum(1 for _, ok in checks if ok)
            all_ok = passed == len(checks)
            vlines = ["FRAME3D ANALYSIS 1.1 - MODEL VALIDATION", "=" * 78]
            for name, ok in checks:
                vlines.append(("  [PASS] " if ok else "  [FAIL] ") + name)
            vlines.append("")
            vlines.append("Result: %d / %d checks passed" % (passed, len(checks)))
            vlines.append("Status: " + ("VALIDATED" if all_ok else "CHECK ERRORS"))
            self.analysis_browser.setText("\n".join(vlines))
            self.analysis_status.setText(
                "Validation done - %d/%d checks" % (passed, len(checks)))
            self.validation_value.setText("VALIDATED" if all_ok else "CHECK ERRORS")
            self.solver_status.setText("VALIDATED" if all_ok else "CHECK ERRORS")
            self.statusBar().showMessage(
                "Validation done - %d/%d checks" % (passed, len(checks)))
        except Exception as exc:  # noqa: BLE001
            self.validation_value.setText("ERROR")
            self.solver_status.setText("ERROR")
            self.analysis_browser.setText("ERROR: " + str(exc) + "\n")
            self._notify("Validation error", str(exc))

    def show_analysis_results(self):
        "Show the static analysis results dialog (frame3d_analysis_1.1)."
        try:
            if self._static_results is None:
                self._get_solver_model()
                self._build_static_report()
            report = self._static_results
        except Exception as exc:  # noqa: BLE001
            self._notify("Analysis Results", "ERROR: " + str(exc))
            return
        lines = ["FRAME3D ANALYSIS 1.1 - ANALYSIS RESULTS", "=" * 78]
        lines.append("Nodes: %d, Members: %d, DOF: %d"
                     % (report["nodes"], report["members"], report["dof"]))
        lines.append("Supports: " + ", ".join(str(n) for n in sorted(self._solver.SUPPORTS)))
        lines.append("")
        lines.append("EQUILIBRIUM: " + ("OK" if report.get("equilibrium_ok") else "CHECK"))
        lines.append("")
        lines.append("Displacements (first 10 nodes, global m / rad):")
        if report["U"] is not None:
            for i, n in enumerate(report["node_ids"][:10]):
                row = report["U"][6 * i:6 * i + 6]
                lines.append("  Node %d: %s" % (n, " ".join("%+.3e" % v for v in row)))
        lines.append("")
        lines.append("Support reactions (global, N / N.m):")
        if report["reactions"] is not None:
            for n in sorted(self._solver.SUPPORTS):
                idx = report["index"][n]
                row = report["reactions"][6 * idx:6 * idx + 6]
                lines.append("  Node %d: %s" % (n, " ".join("%+.3e" % v for v in row)))
        lines.append("")
        axial = [abs(m.get("axial", 0.0)) for m in report["members"]]
        if axial:
            ext = max(axial)
            worst = axial.index(ext)
            lines.append("Largest |N| = %.6e N (member %d)"
                         % (ext, report["members"][worst]["id"]))
        self._notify("Analysis Results", "\n".join(lines))

    def _run_modal_clicked(self):
        n_modes = self.analysis_modes.value()
        try:
            self._modal_lines = self._run_modal(n_modes=n_modes)
        except Exception as exc:  # noqa: BLE001
            self.analysis_status.setText("ERROR: " + str(exc))
            self.analysis_browser.setText("ERROR: " + str(exc) + "\n")
            self._notify("Modal analysis error", str(exc))
            return
        self.analysis_browser.insertPlainText(
            "\n" + "\n".join(self._modal_lines[-20:]) if self._modal_lines else "")
        self.analysis_status.setText("Modal analysis done - " + str(n_modes) + " modes")
        self.statusBar().showMessage("Modal done - " + bd.STATUS_BANNER)

    def _run_modal(self, n_modes=5):
        "Run modal analysis and return the lines for display."
        solver = self._solver
        node_ids, index, members = self._get_solver_model()
        freqs, shapes = solver.modal(node_ids, index, members, n_modes)
        lines = []
        lines.append("MODAL ANALYSIS (consistent mass, member mass only)")
        lines.append("-" * 78)
        lines.append("Mode          Freq (Hz)      Period (s)")
        for i, f in enumerate(freqs, 1):
            period = 1.0 / f if f > 0 else float("inf")
            lines.append("%5d  %14.4f  %14.4f" % (i, f, period))
        return lines

    def _get_solver_model(self):
        "Return the cached frame solver model, building it once."
        if self._solver_model is None:
            self._solver_model = _load_bridge_solver_model()
        return self._solver_model


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        description="REV03 dashboard - Sydney Harbour Bridge geometry + frame analysis (v1.1)")
    p.add_argument("--auto-close", type=float, default=0.0,
                   help="close the window after N seconds (for checks)")
    args = p.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("REV03 Bridge Geometry + Frame Analysis")
    window = BridgeDashboard11()
    window.showMaximized()                 # use the full screen for the workspace
    if args.auto_close > 0:
        QTimer.singleShot(int(args.auto_close * 1000), window.close)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
'''

with open(p, "w", encoding="utf-8") as f:
    f.write(part1)
    f.write(part3)
print("Wrote part1+part3:", len(part1) + len(part3), "chars total")
