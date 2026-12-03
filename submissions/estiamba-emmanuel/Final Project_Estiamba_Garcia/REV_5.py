"""
REV5_native.py -- native PyQt6 desktop application.

Pure Qt.  No HTML, no CSS, no JavaScript, no browser, no WebEngine.
The UI is built from QMainWindow, QWidget, QPainter, QTabWidget,
QToolBar, QDockWidget, QTableWidget, QComboBox, and QMenuBar.

The Excel reading classes and the Rev 3 load-framework functions are
imported from REV4.py unchanged.  REV4.py itself is NOT modified and
remains a working fallback.

The finite-element solver, which lived in JavaScript inside REV4.py
as SOLVER_CORE_JS, is reimplemented here in NumPy.  The numerical
behaviour is checked against the closed-form cantilever deflection
PL^3 / (3EI) by FEASolver.self_test().

Architecture:
    REV5_native.py
      ├── imports from REV4 (UnitDatabase, MaterialDatabase, ...)
      ├── FEASolver        -- 12x12 space-frame, assembly, solve
      ├── Analysis3DWidget -- QPainter 3D wireframe viewer
      ├── RibbonBar        -- Word-style tabbed toolbar
      ├── side panels      -- Model / Loads / Results / Cases / Combos / Validation
      └── MainWindow, main()
"""

import os
import sys
import math
import traceback

import numpy as np

# PyQt6 imports -- the whole native UI stack.
from PyQt6.QtCore import (
    Qt, QSize, QPointF, QRectF, QTimer, pyqtSignal, QObject,
)
from PyQt6.QtGui import (
    QAction, QActionGroup, QIcon, QKeySequence, QPainter, QPen, QBrush,
    QColor, QFont, QPolygonF, QLinearGradient, QPalette,
)
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QFormLayout, QLabel, QPushButton, QToolButton,
    QComboBox, QLineEdit, QCheckBox, QGroupBox, QSplitter,
    QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView,
    QDockWidget, QStatusBar, QToolBar, QMenu, QMenuBar, QFileDialog,
    QMessageBox, QScrollArea, QFrame, QSizePolicy, QAbstractItemView,
    QListWidget, QListWidgetItem, QTreeWidget, QTreeWidgetItem,
)

# Import the pure-Python pieces from REV4.  These are:
#   * the three Excel databases (UnitDatabase, MaterialDatabase, MemberSizeDatabase)
#   * the catalog / geometry builders
#   * the load-case data classes and builders
#   * the load-framework tests
# REV4.py has an "if __name__ == '__main__'" guard, so importing it does not
# launch its own main().
import REV4


HERE = os.path.dirname(os.path.abspath(__file__))
APP_NAME = "REV5 Native Structural Solver"
APP_VERSION = "5.0"


# =============================================================================
# SHARED FORMATTING
# =============================================================================
# One place to format numbers so every panel is consistent.  This mirrors
# the browser app's fmt() helper -- small numbers and very large numbers
# go exponential, everything else gets fixed decimals with thousands
# separators.

def fmt(v, d=3):
    if v is None:
        return "--"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "--"
    if math.isnan(f) or math.isinf(f):
        return "--"
    a = abs(f)
    if a != 0.0 and (a < 1e-4 or a >= 1e7):
        return f"{f:.2e}"
    return f"{f:,.{d}f}"


# =============================================================================
# THEME
# =============================================================================
# Two palettes.  Dark is the default.  The toggle swaps them at runtime.
# These dicts hold the colours the QPainter 3D widget needs, because the
# canvas cannot read a Qt stylesheet -- it must be told colours directly.
# The widget chrome (menus, panels, tables) is styled by the stylesheets
# in Stage 5.

THEME_DARK = {
    "name": "dark",
    "window_bg":     "#1b1f24",
    "panel_bg":      "#20252b",
    "panel_bg_alt":  "#232830",
    "border":        "#2f353d",
    "text":          "#e6e9ed",
    "text_sub":      "#8a929b",
    "accent":        "#4a9eff",
    "accent_dim":    "#2f6fbf",
    "good":          "#3ecf8e",
    "warn":          "#f5a623",
    "bad":           "#ef5350",
    "temp":          "#e0a458",
    # 3D widget
    "canvas_bg":     "#141920",
    "grid_major":    "#2f353d",
    "grid_minor":    "#232830",
    "wall_xy":       "#1e242c",
    "wall_yz":       "#1c2229",
    "wall_xz":       "#20262e",
    "axis_x":        "#ef5350",
    "axis_y":        "#3ecf8e",
    "axis_z":        "#4a9eff",
    "member_beam":   "#5b8def",
    "member_col":    "#3ecf8e",
    "member_sel":    "#f5a623",
    "node":          "#e6e9ed",
    "node_support":  "#ef5350",
    "node_sel":      "#f5a623",
    "load":          "#ef5350",
    "load_band_a":   "rgba(239,83,80,80)",
    "deformed":      "#ff8a80",
    "label":         "#c9d1d9",
}

THEME_LIGHT = {
    "name": "light",
    "window_bg":     "#ffffff",
    "panel_bg":      "#f7f9fb",
    "panel_bg_alt":  "#eef2f6",
    "border":        "#dfe3e8",
    "text":          "#1b1f24",
    "text_sub":      "#5b6672",
    "accent":        "#1f6feb",
    "accent_dim":    "#123a75",
    "good":          "#2d6a4f",
    "warn":          "#b45309",
    "bad":           "#b42318",
    "temp":          "#b45309",
    # 3D widget
    "canvas_bg":     "#fbfcfd",
    "grid_major":    "#dfe3e8",
    "grid_minor":    "#eef2f6",
    "wall_xy":       "#e9edf2",
    "wall_yz":       "#e3e9ef",
    "wall_xz":       "#edf1f5",
    "axis_x":        "#d11a1a",
    "axis_y":        "#1a8a1a",
    "axis_z":        "#1a4ccc",
    "member_beam":   "#4169e1",
    "member_col":    "#2e8b57",
    "member_sel":    "#f59e0b",
    "node":          "#333333",
    "node_support":  "#b42318",
    "node_sel":      "#f59e0b",
    "load":          "#e63946",
    "load_band_a":   "rgba(230,57,70,80)",
    "deformed":      "#e63946",
    "label":         "#1b1f24",
}


# Global current theme.  The MainWindow swaps this when the user toggles.
# Both the stylesheet and the 3D widget read from it.
CURRENT_THEME = dict(THEME_DARK)


def set_current_theme(theme_dict):
    """Swap the active theme.  Called by the theme-toggle action."""
    CURRENT_THEME.clear()
    CURRENT_THEME.update(theme_dict)


# ---- END OF STAGE 1 ----


# =============================================================================
# FINITE-ELEMENT SOLVER  (NumPy port of REV4's JavaScript solver)
# =============================================================================
# REV4's SOLVER_CORE_JS solved a 12x12 space-frame element stiffness matrix
# in the browser.  This class is the same computation in Python.  The
# element stiffness matrix, the coordinate transformation, the assembly,
# Gaussian elimination, and the member end-force recovery are all direct
# translations -- same equations, same order of operations, same signs.
#
# The one difference: JavaScript is row-major with explicit loops, NumPy is
# vectorised.  The numbers come out identical; the code is shorter.

class FEASolver:
    """12x12 Euler-Bernoulli space-frame solver (NumPy)."""

    def __init__(self):
        self.last_result = None

    # -------------------------------------------------------------------------
    # Element stiffness
    # -------------------------------------------------------------------------
    @staticmethod
    def local_stiffness(E, G, A, Iy, Iz, J, L):
        """12x12 local element stiffness.  DOF order per node:
           [u, v, w, rx, ry, rz].
           Iy = weak-axis bending, Iz = strong-axis bending.
        """
        k = np.zeros((12, 12), dtype=float)
        EAL = E * A / L
        GJL = G * J / L

        k[0, 0] = k[6, 6] = EAL
        k[0, 6] = k[6, 0] = -EAL

        k[3, 3] = k[9, 9] = GJL
        k[3, 9] = k[9, 3] = -GJL

        L2 = L * L
        L3 = L2 * L
        EIz = E * Iz
        EIy = E * Iy

        k[1, 1] = k[7, 7] = 12 * EIz / L3
        k[1, 7] = k[7, 1] = -12 * EIz / L3
        k[1, 5] = k[5, 1] = 6 * EIz / L2
        k[1, 11] = k[11, 1] = 6 * EIz / L2
        k[7, 5] = k[5, 7] = -6 * EIz / L2
        k[7, 11] = k[11, 7] = -6 * EIz / L2
        k[5, 5] = k[11, 11] = 4 * EIz / L
        k[5, 11] = k[11, 5] = 2 * EIz / L

        k[2, 2] = k[8, 8] = 12 * EIy / L3
        k[2, 8] = k[8, 2] = -12 * EIy / L3
        k[2, 4] = k[4, 2] = -6 * EIy / L2
        k[2, 10] = k[10, 2] = -6 * EIy / L2
        k[8, 4] = k[4, 8] = 6 * EIy / L2
        k[8, 10] = k[10, 8] = 6 * EIy / L2
        k[4, 4] = k[10, 10] = 4 * EIy / L
        k[4, 10] = k[10, 4] = 2 * EIy / L

        return k

    @staticmethod
    def transform_matrix(lx, ly, lz):
        """12x12 transformation from global to local DOF.

        lx, ly, lz are the three local-axis direction vectors in global
        coordinates.  The rotation matrix R has them as its ROWS.
        """
        R = np.array([lx, ly, lz], dtype=float)
        T = np.zeros((12, 12), dtype=float)
        for b in range(4):
            T[b*3:b*3+3, b*3:b*3+3] = R
        return T

    @staticmethod
    def node_dof_indices(node_id):
        """Six DOF indices for a 1-based node id."""
        base = (node_id - 1) * 6
        return list(range(base, base + 6))

    # -------------------------------------------------------------------------
    # Assembly
    # -------------------------------------------------------------------------
    def assemble_global_stiffness(self, model):
        n = len(model["nodes"]) * 6
        K = np.zeros((n, n), dtype=float)

        for m in model["members"]:
            kl = self.local_stiffness(
                model["material"]["E"], model["material"]["G"],
                model["section"]["A"], model["section"]["Iy"],
                model["section"]["Ix"], model["section"]["J"],
                m["length"],
            )
            T = self.transform_matrix(m["local_x"], m["local_y"], m["local_z"])
            kg = T.T @ kl @ T
            dof = self.node_dof_indices(m["i"]) + self.node_dof_indices(m["j"])
            for a in range(12):
                for b in range(12):
                    K[dof[a], dof[b]] += kg[a, b]
        return K

    # -------------------------------------------------------------------------
    # Self-weight
    # -------------------------------------------------------------------------
    @staticmethod
    def self_weight_nodal_forces(model):
        """Member self-weight lumped half to each end node, in -Y."""
        dens = model["material"].get("density")
        if dens is None:
            return {}
        dens_solver = dens * model["sys"]["density_to_solver"]
        nodal = {}
        for m in model["members"]:
            w = dens_solver * model["section"]["A"] * m["length"]
            for n in (m["i"], m["j"]):
                nodal[n] = nodal.get(n, 0.0) + w / 2.0
        return nodal

    # -------------------------------------------------------------------------
    # Solve
    # -------------------------------------------------------------------------
    def solve(self, model, loads, include_self_weight=False):
        """Run the FE analysis.

        model  -- dict from derive_model()
        loads  -- list of {node, fx, fy, fz, mx, my, mz} in display units
        include_self_weight -- add lumped member self-weight

        Returns a dict with u, reactions, member_results, max_util,
        max_disp, max_disp_node, sw_forces.
        """
        n = len(model["nodes"]) * 6
        K = self.assemble_global_stiffness(model)
        F = np.zeros(n, dtype=float)

        sys_c = model["sys"]
        for ld in loads:
            b = (ld["node"] - 1) * 6
            F[b + 0] += (ld.get("fx", 0.0) or 0.0) * sys_c["load_force_input_scale"]
            F[b + 1] += (ld.get("fy", 0.0) or 0.0) * sys_c["load_force_input_scale"]
            F[b + 2] += (ld.get("fz", 0.0) or 0.0) * sys_c["load_force_input_scale"]
            F[b + 3] += (ld.get("mx", 0.0) or 0.0) * sys_c["load_moment_input_scale"]
            F[b + 4] += (ld.get("my", 0.0) or 0.0) * sys_c["load_moment_input_scale"]
            F[b + 5] += (ld.get("mz", 0.0) or 0.0) * sys_c["load_moment_input_scale"]

        sw_forces = {}
        if include_self_weight:
            sw_forces = self.self_weight_nodal_forces(model)
            for node_id, w in sw_forces.items():
                F[(node_id - 1) * 6 + 1] -= w

        restrained, free = [], []
        for nd in model["nodes"]:
            b = (nd["id"] - 1) * 6
            for d in range(6):
                if nd["restraint"][d] == 1:
                    restrained.append(b + d)
                else:
                    free.append(b + d)

        Kff = K[np.ix_(free, free)]
        Ff = F[free]
        try:
            uf = np.linalg.solve(Kff, Ff)
        except np.linalg.LinAlgError:
            raise RuntimeError(
                "Singular stiffness matrix -- the structure may be an "
                "unstable mechanism for this load case."
            )

        u = np.zeros(n, dtype=float)
        for i, idx in enumerate(free):
            u[idx] = uf[i]

        reactions = {}
        for idx in restrained:
            reactions[idx] = float(K[idx, :] @ u - F[idx])

        member_results = []
        for m in model["members"]:
            T = self.transform_matrix(m["local_x"], m["local_y"], m["local_z"])
            dof = self.node_dof_indices(m["i"]) + self.node_dof_indices(m["j"])
            u_global = np.array([u[i] for i in dof])
            u_local = T @ u_global
            kl = self.local_stiffness(
                model["material"]["E"], model["material"]["G"],
                model["section"]["A"], model["section"]["Iy"],
                model["section"]["Ix"], model["section"]["J"],
                m["length"],
            )
            f_local = kl @ u_local

            max_util = 0.0
            for off in (0, 6):
                stress = (abs(f_local[off + 0]) / model["section"]["A"]
                          + abs(f_local[off + 4]) / model["section"]["Sy"]
                          + abs(f_local[off + 5]) / model["section"]["Sx"])
                max_util = max(max_util, stress / model["material"]["Fy"])

            member_results.append({
                "id": m["id"], "i": m["i"], "j": m["j"], "type": m["type"],
                "forces_local": f_local.tolist(), "util": float(max_util),
            })

        max_util = max((mr["util"] for mr in member_results), default=0.0)
        max_disp = 0.0
        max_disp_node = None
        for nd in model["nodes"]:
            b = (nd["id"] - 1) * 6
            d = math.hypot(u[b], u[b+1], u[b+2])
            if d > max_disp:
                max_disp = d
                max_disp_node = nd["id"]

        self.last_result = {
            "u": u.tolist(),
            "reactions": reactions,
            "restrained": restrained,
            "free": free,
            "member_results": member_results,
            "max_util": float(max_util),
            "max_disp": float(max_disp),
            "max_disp_node": max_disp_node,
            "sw_forces": sw_forces,
        }
        return self.last_result

    # -------------------------------------------------------------------------
    # Self-test  --  compare against a hand-verifiable closed-form case
    # -------------------------------------------------------------------------
    @staticmethod
    def self_test():
        """Minimal correctness check that does not need the Excel files.

        Builds a single cantilever beam with a tip point load, solves it,
        and compares the tip deflection to the closed-form PL^3/(3EI).
        """
        E = 200e9            # Pa
        A = 0.01             # m^2
        Ix = 1.0e-5          # m^4, strong axis
        Iy = 1.0e-5          # m^4, weak axis
        J = 1.0e-5           # m^4
        G = 77e9             # Pa
        L = 2.0              # m
        P = 1000.0           # N
        Fy = 250e6

        model = {
            "sys": {"density_to_solver": 0.0,
                    "load_force_input_scale": 1.0,
                    "load_moment_input_scale": 1.0},
            "material": {"E": E, "G": G, "Fy": Fy, "density": None},
            "section": {"A": A, "Ix": Ix, "Iy": Iy, "J": J,
                        "Sx": Ix / 0.1, "Sy": Iy / 0.1},
            "nodes": [
                {"id": 1, "x": 0.0, "y": 0.0, "z": 0.0,
                 "support": True, "restraint": [1, 1, 1, 1, 1, 1]},
                {"id": 2, "x": L, "y": 0.0, "z": 0.0,
                 "support": False, "restraint": [0, 0, 0, 0, 0, 0]},
            ],
            "members": [
                {"id": 1, "i": 1, "j": 2, "type": "Beam", "length": L,
                 "local_x": [1.0, 0.0, 0.0],
                 "local_y": [0.0, 1.0, 0.0],
                 "local_z": [0.0, 0.0, 1.0]},
            ],
        }

        solver = FEASolver()
        loads = [{"node": 2, "fy": -P}]
        res = solver.solve(model, loads, include_self_weight=False)

        # Euler-Bernoulli tip deflection of a cantilever, load at free end.
        expected = P * L**3 / (3 * E * Ix)
        actual = abs(res["u"][7])   # node 2, v-DOF (index 7)
        rel_err = abs(actual - expected) / expected
        return {
            "expected": expected,
            "actual": actual,
            "rel_err": rel_err,
            "passed": rel_err < 1e-9,
        }


# =============================================================================
# MODEL DERIVATION  (Python port of the JS deriveModel)
# =============================================================================
# The JS version took {units, material, section} and produced a model dict
# with nodes (x,y,z in solver units) and members (with local axes).  Same
# input, same output, in Python.

def derive_model(catalog, geometry, selection):
    """Build the analysis model for the current catalog selection."""
    sys_c = catalog["systems"][selection["units"]]
    mat = sys_c["materials"][selection["material"]]
    sec = sys_c["sections"][selection["section"]]
    edge_solver = sys_c["edge_length"] * sys_c["node_to_solver_length"]

    nodes = []
    for n in geometry["nodes"]:
        nodes.append({
            "id": n["id"],
            "x": n["cx"] * edge_solver,
            "y": n["cy"] * edge_solver,
            "z": n["cz"] * edge_solver,
            "support": n["support"],
            "restraint": list(n["restraint"]),
        })

    by_id = {n["id"]: n for n in nodes}
    members = []
    for m in geometry["members"]:
        ni = by_id[m["i"]]
        nj = by_id[m["j"]]
        L = math.sqrt((nj["x"] - ni["x"])**2 +
                      (nj["y"] - ni["y"])**2 +
                      (nj["z"] - ni["z"])**2)
        members.append({
            "id": m["id"], "i": m["i"], "j": m["j"], "type": m["type"],
            "length": L,
            "local_x": list(m["local_x"]),
            "local_y": list(m["local_y"]),
            "local_z": list(m["local_z"]),
        })

    return {
        "sys": sys_c,
        "material": mat,
        "section": sec,
        "nodes": nodes,
        "members": members,
        "edge_solver": edge_solver,
    }


# ---- END OF STAGE 2 ----


# =============================================================================
# 3D VIEW WIDGET  (QPainter port of VIEWER_JS)
# =============================================================================
# The viewer draws a perspective wireframe of the cube on a plain QWidget,
# using QPainter.  No OpenGL, no shaders -- the same manual projection the
# browser canvas used, so the maths and the look are unchanged.
#
# Three Cartesian walls (floor at Y=0, back wall at Z=0, left wall at X=0)
# are drawn first as shaded planes, so the cube sits in a corner box rather
# than floating.  The walls and grid are drawn in the theme's wall/grid
# colours, which swap when the light/dark toggle fires.

class Analysis3DWidget(QWidget):
    """A QPainter 3D wireframe viewer for the analysis model.

    Public API:
        set_model(model)              -- the current catalog-derived model
        set_result(result)            -- the last FEASolver result, or None
        set_view_state(**kwargs)      -- show_loads / show_deformed / etc.
        set_loads(loads)              -- hand-entered loads for the arrows
        set_active_case(case_json)    -- the selected load case for display
        refresh()                     -- redraw
        reset_view()                  -- reset orbit/zoom/pan
    """

    # Re-emitted when the user clicks a node or member (for the panels).
    selection_changed = pyqtSignal(object)   # {"node": id_or_None, "member": id_or_None}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 360)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # --- view state ---
        self.yaw = -0.6
        self.pitch = -0.35
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0

        self.dragging = False
        self.panning = False
        self.moved = False
        self.last_mx = 0
        self.last_my = 0

        self.show_loads = True
        self.show_deformed = False
        self.show_labels = True
        self.show_grid = True
        self.show_band = True

        # --- data ---
        self.model = None
        self.result = None
        self.loads = []           # hand-entered [{node, fx, fy, fz, mx, my, mz}]
        self.active_case = None   # the selected LoadCase JSON dict, or None
        self.selected_node = None
        self.selected_member = None

    # -------------------------------------------------------------------------
    # Data setters
    # -------------------------------------------------------------------------
    def set_model(self, model):
        self.model = model
        self.update()

    def set_result(self, result):
        self.result = result
        self.update()

    def set_loads(self, loads):
        self.loads = list(loads) if loads else []
        self.update()

    def set_active_case(self, case_json):
        self.active_case = case_json
        self.update()

    def set_view_state(self, **kwargs):
        for k, v in kwargs.items():
            if hasattr(self, k):
                setattr(self, k, bool(v))
        self.update()

    def refresh(self):
        self.update()

    def reset_view(self):
        self.yaw = -0.6
        self.pitch = -0.35
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.update()

    # -------------------------------------------------------------------------
    # Projection -- a direct port of makeProjector / rotatePoint
    # -------------------------------------------------------------------------
    def _rotate(self, p, yaw, pitch):
        cy, sy = math.cos(yaw), math.sin(yaw)
        x1 = p[0] * cy + p[2] * sy
        z1 = -p[0] * sy + p[2] * cy
        y1 = p[1]
        cp, sp = math.cos(pitch), math.sin(pitch)
        y2 = y1 * cp - z1 * sp
        z2 = y1 * sp + z1 * cp
        return (x1, y2, z2)

    def _make_projector(self):
        """Return (project, cx, cy, cz, span)."""
        M = self.model
        w = self.width()
        h = self.height()
        nodes = M["nodes"]
        cx = sum(n["x"] for n in nodes) / len(nodes)
        cy = sum(n["y"] for n in nodes) / len(nodes)
        cz = sum(n["z"] for n in nodes) / len(nodes)
        span = 0.0
        for n in nodes:
            d = math.sqrt((n["x"]-cx)**2 + (n["y"]-cy)**2 + (n["z"]-cz)**2)
            span = max(span, d)
        span = span or 1.0

        fit = min(w, h) * 0.34 * self.zoom
        cam_dist = span * 3.2
        yaw, pitch = self.yaw, self.pitch
        pan_x, pan_y = self.pan_x, self.pan_y

        def project(x, y, z):
            p = self._rotate((x - cx, y - cy, z - cz), yaw, pitch)
            depth = p[2] + cam_dist
            persp = cam_dist / max(depth, cam_dist * 0.15)
            sx = w / 2 + pan_x + (p[0] / span) * fit * persp
            sy = h / 2 + pan_y - (p[1] / span) * fit * persp
            return (sx, sy, depth)

        return project, cx, cy, cz, span

    # -------------------------------------------------------------------------
    # Main paint
    # -------------------------------------------------------------------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        T = CURRENT_THEME
        p.fillRect(self.rect(), QColor(T["canvas_bg"]))

        if not self.model:
            p.setPen(QColor(T["text_sub"]))
            p.setFont(QFont("Segoe UI", 11))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       "No model loaded.")
            p.end()
            return

        project, cx, cy, cz, span = self._make_projector()
        M = self.model
        edge = M["edge_solver"]
        node_by_id = {n["id"]: n for n in M["nodes"]}

        # --- 1. Cartesian walls (drawn first, behind everything) ---
        if self.show_grid:
            self._draw_walls(p, project, edge)

        # --- 2. World axes (three coloured arrows from the origin) ---
        self._draw_world_axes(p, project, edge)

        # --- 3. Members, painter's algorithm (far to near) ---
        member_draw = []
        for m in M["members"]:
            ni = node_by_id[m["i"]]
            nj = node_by_id[m["j"]]
            pi = project(ni["x"], ni["y"], ni["z"])
            pj = project(nj["x"], nj["y"], nj["z"])
            member_draw.append({
                "m": m, "pi": pi, "pj": pj,
                "depth": (pi[2] + pj[2]) / 2.0,
            })
        member_draw.sort(key=lambda d: -d["depth"])

        for d in member_draw:
            m = d["m"]
            selected = (self.selected_member == m["id"])
            if selected:
                colour = QColor(T["member_sel"])
                width = 5
            else:
                if m["type"] == "Column":
                    colour = QColor(T["member_col"])
                else:
                    colour = QColor(T["member_beam"])
                width = 4
            p.setPen(QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(d["pi"][0], d["pi"][1]), QPointF(d["pj"][0], d["pj"][1]))

        # --- 4. Deformed shape overlay ---
        if self.show_deformed and self.result:
            self._draw_deformed(p, project, M, node_by_id)

        # --- 5. Nodes, supports, labels ---
        self._draw_nodes(p, project, M)

        # --- 6. Loads ---
        if self.show_loads:
            self._draw_hand_entered_loads(p, project, M)
            if self.active_case is not None:
                self._draw_load_case(p, project, M, self.active_case, 1.0)

        # --- 7. Axis triad, bottom-left ---
        self._draw_axis_triad(p)

        # --- 8. Deformation scale caption ---
        if self.show_deformed and self.result:
            scale = self._deformed_scale()
            p.setPen(QColor(T["deformed"]))
            p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
            p.drawText(12, 20,
                       f"Deformed shape x{scale:.1f} (exaggerated)")

        p.end()

    # -------------------------------------------------------------------------
    # Walls, grid, axes
    # -------------------------------------------------------------------------
    def _draw_walls(self, p, project, edge):
        """Three shaded Cartesian planes: floor (Y=0), back (Z=0), left (X=0)."""
        T = CURRENT_THEME

        x0, x1 = -edge * 0.3, edge * 1.3
        z0, z1 = -edge * 0.3, edge * 1.3

        corners = [
            project(x0, 0, z0), project(x1, 0, z0),
            project(x1, 0, z1), project(x0, 0, z1),
        ]
        poly = QPolygonF([QPointF(c[0], c[1]) for c in corners])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(T["wall_xz"])))
        p.drawPolygon(poly)

        y0, y1 = -edge * 0.3, edge * 1.3
        corners_back = [
            project(x0, y0, z0), project(x1, y0, z0),
            project(x1, y1, z0), project(x0, y1, z0),
        ]
        poly_b = QPolygonF([QPointF(c[0], c[1]) for c in corners_back])
        p.setBrush(QBrush(QColor(T["wall_xy"])))
        p.drawPolygon(poly_b)

        corners_left = [
            project(x0, y0, z0), project(x0, y0, z1),
            project(x0, y1, z1), project(x0, y1, z0),
        ]
        poly_l = QPolygonF([QPointF(c[0], c[1]) for c in corners_left])
        p.setBrush(QBrush(QColor(T["wall_yz"])))
        p.drawPolygon(poly_l)

        # --- Grid lines on the floor ---
        p.setPen(QPen(QColor(T["grid_major"]), 1))
        div = 6
        for i in range(-1, div + 2):
            t = (i / div) * edge
            a1 = project(t, 0, z0)
            a2 = project(t, 0, z1)
            p.drawLine(QPointF(a1[0], a1[1]), QPointF(a2[0], a2[1]))
            b1 = project(x0, 0, t)
            b2 = project(x1, 0, t)
            p.drawLine(QPointF(b1[0], b1[1]), QPointF(b2[0], b2[1]))

        # --- Faint major lines on the back and left walls ---
        p.setPen(QPen(QColor(T["grid_minor"]), 1))
        for i in range(-1, div + 2):
            t = (i / div) * edge
            a1 = project(t, y0, z0)
            a2 = project(t, y1, z0)
            p.drawLine(QPointF(a1[0], a1[1]), QPointF(a2[0], a2[1]))
            b1 = project(x0, t, z0)
            b2 = project(x1, t, z0)
            p.drawLine(QPointF(b1[0], b1[1]), QPointF(b2[0], b2[1]))
            c1 = project(x0, y0, t)
            c2 = project(x0, y1, t)
            p.drawLine(QPointF(c1[0], c1[1]), QPointF(c2[0], c2[1]))

    def _draw_world_axes(self, p, project, edge):
        """Three coloured axis arrows from the origin."""
        T = CURRENT_THEME
        origin = project(0, 0, 0)
        x_end = project(edge * 1.35, 0, 0)
        y_end = project(0, edge * 1.35, 0)
        z_end = project(0, 0, edge * 1.35)
        axes = [
            (x_end, QColor(T["axis_x"]), "X"),
            (y_end, QColor(T["axis_y"]), "Y"),
            (z_end, QColor(T["axis_z"]), "Z"),
        ]
        for end, colour, label in axes:
            p.setPen(QPen(colour, 2))
            p.drawLine(QPointF(origin[0], origin[1]), QPointF(end[0], end[1]))
            p.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            p.setPen(colour)
            p.drawText(QPointF(end[0] + 5, end[1] + 4), label)

    def _draw_axis_triad(self, p):
        """Small triad in the bottom-left corner, rotating with the view."""
        T = CURRENT_THEME
        ox = 46
        oy = self.height() - 46
        ln = 26
        axes = [
            ((1, 0, 0), QColor(T["axis_x"]), "X"),
            ((0, 1, 0), QColor(T["axis_y"]), "Y"),
            ((0, 0, 1), QColor(T["axis_z"]), "Z"),
        ]
        for v, colour, label in axes:
            pr = self._rotate(v, self.yaw, self.pitch)
            ex = ox + pr[0] * ln
            ey = oy - pr[1] * ln
            p.setPen(QPen(colour, 2))
            p.drawLine(QPointF(ox, oy), QPointF(ex, ey))
            p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
            p.setPen(colour)
            p.drawText(QPointF(ex + 3, ey + 3), label)

    # -------------------------------------------------------------------------
    # Deformed shape
    # -------------------------------------------------------------------------
    def _deformed_scale(self):
        if not self.result or not self.model:
            return 1.0
        max_disp = self.result.get("max_disp", 0.0)
        if max_disp <= 0.0:
            return 1.0
        fit = (self.model["edge_solver"] * 0.18) / max_disp
        return min(fit, 2000.0)

    def _draw_deformed(self, p, project, M, node_by_id):
        T = CURRENT_THEME
        s = self._deformed_scale()
        u = self.result["u"]
        pen = QPen(QColor(T["deformed"]), 2, Qt.PenStyle.DashLine)
        p.setPen(pen)
        for m in M["members"]:
            ni = node_by_id[m["i"]]
            nj = node_by_id[m["j"]]
            bi = (m["i"] - 1) * 6
            bj = (m["j"] - 1) * 6
            pi = project(ni["x"] + u[bi] * s,
                         ni["y"] + u[bi+1] * s,
                         ni["z"] + u[bi+2] * s)
            pj = project(nj["x"] + u[bj] * s,
                         nj["y"] + u[bj+1] * s,
                         nj["z"] + u[bj+2] * s)
            p.drawLine(QPointF(pi[0], pi[1]), QPointF(pj[0], pj[1]))

    # -------------------------------------------------------------------------
    # Nodes and supports
    # -------------------------------------------------------------------------
    def _draw_nodes(self, p, project, M):
        T = CURRENT_THEME
        for n in M["nodes"]:
            pos = project(n["x"], n["y"], n["z"])
            selected = (self.selected_node == n["id"])
            r = 8 if selected else 6

            if selected:
                fill = QColor(T["node_sel"])
            elif n["support"]:
                fill = QColor(T["node_support"])
            else:
                fill = QColor(T["node"])

            p.setPen(QPen(QColor(T["canvas_bg"]), 1))
            p.setBrush(QBrush(fill))
            p.drawEllipse(QPointF(pos[0], pos[1]), r, r)

            if n["support"]:
                tri = QPolygonF([
                    QPointF(pos[0], pos[1] + 6),
                    QPointF(pos[0] - 9, pos[1] + 20),
                    QPointF(pos[0] + 9, pos[1] + 20),
                ])
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(QColor(T["node_support"])))
                p.drawPolygon(tri)

            if self.show_labels:
                p.setPen(QColor(T["label"]))
                p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
                p.drawText(QPointF(pos[0] + 9, pos[1] - 8), f"N{n['id']}")

    # -------------------------------------------------------------------------
    # Loads
    # -------------------------------------------------------------------------
    def _draw_hand_entered_loads(self, p, project, M):
        T = CURRENT_THEME
        by_node = {}
        for ld in self.loads:
            nid = ld.get("node")
            if nid is None:
                continue
            slot = by_node.setdefault(nid, {"fx": 0.0, "fy": 0.0, "fz": 0.0})
            slot["fx"] += ld.get("fx", 0.0) or 0.0
            slot["fy"] += ld.get("fy", 0.0) or 0.0
            slot["fz"] += ld.get("fz", 0.0) or 0.0

        if not by_node:
            return

        max_mag = 0.0
        for f in by_node.values():
            max_mag = max(max_mag, abs(f["fx"]), abs(f["fy"]), abs(f["fz"]))
        if max_mag <= 0.0:
            return

        max_len = M["edge_solver"] * 0.30
        min_len = M["edge_solver"] * 0.08
        colour = QColor(T["load"])
        node_by_id = {n["id"]: n for n in M["nodes"]}

        for nid, f in by_node.items():
            n = node_by_id.get(nid)
            if n is None:
                continue
            for key, axis in (("fx", (1, 0, 0)), ("fy", (0, 1, 0)), ("fz", (0, 0, 1))):
                val = f[key]
                if not val:
                    continue
                sgn = 1.0 if val > 0 else -1.0
                frac = abs(val) / max_mag
                arrow_len = min_len + (max_len - min_len) * frac
                tail = (
                    n["x"] - axis[0] * arrow_len * sgn,
                    n["y"] - axis[1] * arrow_len * sgn,
                    n["z"] - axis[2] * arrow_len * sgn,
                )
                p_tail = project(*tail)
                p_head = project(n["x"], n["y"], n["z"])
                self._draw_arrowhead(p, p_tail, p_head, colour)

    def _draw_load_case(self, p, project, M, case, factor):
        """Draw the loads of a single load case at the given factor."""
        T = CURRENT_THEME
        node_by_id = {n["id"]: n for n in M["nodes"]}

        # Self-weight case: downward arrow at every member midpoint
        if case.get("id") == 1:
            colour = QColor(T["load"])
            for m in M["members"]:
                ni = node_by_id[m["i"]]
                nj = node_by_id[m["j"]]
                mid = ((ni["x"]+nj["x"])/2, (ni["y"]+nj["y"])/2, (ni["z"]+nj["z"])/2)
                p_tail = project(mid[0], mid[1] + M["edge_solver"] * 0.18, mid[2])
                p_head = project(*mid)
                self._draw_arrowhead(p, p_tail, p_head, colour)
            return

        # Temperature case: text annotation "+15 degC" at each member midpoint
        if case.get("category") == "T":
            colour = QColor(T["temp"])
            dT = 15.0
            if case.get("loads"):
                dT = case["loads"][0].get("temperature_change", 15.0)
            p.setPen(colour)
            p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            for m in M["members"]:
                ni = node_by_id[m["i"]]
                nj = node_by_id[m["j"]]
                mid = ((ni["x"]+nj["x"])/2, (ni["y"]+nj["y"])/2, (ni["z"]+nj["z"])/2)
                pos = project(*mid)
                p.drawText(QPointF(pos[0] - 14, pos[1] - 6), f"+{dT:.0f} C")
            return

        # Nodal / distributed / point loads
        colour = QColor(T["load"])
        for l in case.get("loads", []):
            kind = l.get("type")
            if kind == "nodal":
                n = node_by_id.get(l["node_id"])
                if n is None:
                    continue
                fx = l.get("fx", 0.0) * factor
                fy = l.get("fy", 0.0) * factor
                fz = l.get("fz", 0.0) * factor
                mag = math.sqrt(fx*fx + fy*fy + fz*fz)
                if mag < 1e-9:
                    continue
                arrow = M["edge_solver"] * 0.22
                tail = (n["x"] - fx/mag*arrow, n["y"] - fy/mag*arrow, n["z"] - fz/mag*arrow)
                p_tail = project(*tail)
                p_head = project(n["x"], n["y"], n["z"])
                self._draw_arrowhead(p, p_tail, p_head, colour)
            elif kind == "udl":
                m = next((x for x in M["members"] if x["id"] == l["member_id"]), None)
                if m is None:
                    continue
                ni = node_by_id[m["i"]]
                nj = node_by_id[m["j"]]
                self._draw_distributed_load(
                    p, project, ni, nj,
                    l.get("direction_factor", -1.0),
                    l.get("magnitude", 0.0) * factor,
                )
            elif kind == "point":
                m = next((x for x in M["members"] if x["id"] == l["member_id"]), None)
                if m is None:
                    continue
                ni = node_by_id[m["i"]]
                nj = node_by_id[m["j"]]
                t = l.get("location", 0.5)
                px = ni["x"] + t * (nj["x"] - ni["x"])
                py = ni["y"] + t * (nj["y"] - ni["y"])
                pz = ni["z"] + t * (nj["z"] - ni["z"])
                arrow = M["edge_solver"] * 0.20
                p_tail = project(px, py + arrow, pz)
                p_head = project(px, py, pz)
                self._draw_arrowhead(p, p_tail, p_head, colour)

    def _draw_arrowhead(self, p, tail, head, colour):
        """A line from tail to head with a filled arrowhead at head."""
        p.setPen(QPen(colour, 2))
        p.drawLine(QPointF(tail[0], tail[1]), QPointF(head[0], head[1]))
        dx = head[0] - tail[0]
        dy = head[1] - tail[1]
        ang = math.atan2(dy, dx)
        hl = 11
        p.setBrush(QBrush(colour))
        p.setPen(Qt.PenStyle.NoPen)
        tri = QPolygonF([
            QPointF(head[0], head[1]),
            QPointF(head[0] - hl * math.cos(ang - 0.4),
                    head[1] - hl * math.sin(ang - 0.4)),
            QPointF(head[0] - hl * math.cos(ang + 0.4),
                    head[1] - hl * math.sin(ang + 0.4)),
        ])
        p.drawPolygon(tri)

    def _draw_distributed_load(self, p, project, ni, nj, sign_factor, magnitude):
        T = CURRENT_THEME
        pi = project(ni["x"], ni["y"], ni["z"])
        pj = project(nj["x"], nj["y"], nj["z"])
        dx = pj[0] - pi[0]
        dy = pj[1] - pi[1]
        length = math.hypot(dx, dy) or 1.0
        px = -dy / length
        py = dx / length
        sgn = 1.0 if sign_factor < 0 else -1.0
        band_width = min(28.0, max(14.0, magnitude * 3.0))
        n_arrows = max(6, int(round(length / 14)))

        # The band
        if self.show_band:
            poly_pts = []
            for i in range(n_arrows + 1):
                t = i / n_arrows
                sx = pi[0] + t * dx + sgn * px * band_width
                sy = pi[1] + t * dy + sgn * py * band_width
                poly_pts.append(QPointF(sx, sy))
            for i in range(n_arrows, -1, -1):
                t = i / n_arrows
                sx = pi[0] + t * dx
                sy = pi[1] + t * dy
                poly_pts.append(QPointF(sx, sy))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(239, 83, 80, 80)))
            p.drawPolygon(QPolygonF(poly_pts))

        # The arrows
        colour = QColor(T["load"])
        p.setPen(QPen(colour, 1.5))
        for i in range(n_arrows + 1):
            t = i / n_arrows
            bx = pi[0] + t * dx
            by = pi[1] + t * dy
            tx = bx + sgn * px * band_width
            ty = by + sgn * py * band_width
            p.drawLine(QPointF(tx, ty), QPointF(bx, by))
            ang = math.atan2(by - ty, bx - tx)
            hl = 5
            p.setBrush(QBrush(colour))
            p.setPen(Qt.PenStyle.NoPen)
            tri = QPolygonF([
                QPointF(bx, by),
                QPointF(bx - hl * math.cos(ang - 0.5),
                        by - hl * math.sin(ang - 0.5)),
                QPointF(bx - hl * math.cos(ang + 0.5),
                        by - hl * math.sin(ang + 0.5)),
            ])
            p.drawPolygon(tri)
            p.setPen(QPen(colour, 1.5))

    # -------------------------------------------------------------------------
    # Mouse interaction
    # -------------------------------------------------------------------------
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.panning = True
            else:
                self.dragging = True
                self.moved = False
            self.last_mx = event.position().x()
            self.last_my = event.position().y()
        elif event.button() == Qt.MouseButton.MiddleButton:
            self.panning = True
            self.last_mx = event.position().x()
            self.last_my = event.position().y()

    def mouseMoveEvent(self, event):
        mx = event.position().x()
        my = event.position().y()
        dx = mx - self.last_mx
        dy = my - self.last_my

        if self.dragging:
            if abs(dx) > 2 or abs(dy) > 2:
                self.moved = True
            self.yaw += dx * 0.0115
            self.pitch += dy * 0.0115
            self.pitch = max(-1.45, min(1.45, self.pitch))
            self.last_mx = mx
            self.last_my = my
            self.update()
        elif self.panning:
            self.pan_x += dx
            self.pan_y += dy
            self.last_mx = mx
            self.last_my = my
            self.update()

    def mouseReleaseEvent(self, event):
        if self.dragging and not self.moved:
            self._pick_at(event.position().x(), event.position().y())
        self.dragging = False
        self.panning = False

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        self.zoom *= 1.12 if delta > 0 else 1.0 / 1.12
        self.zoom = max(0.25, min(6.0, self.zoom))
        self.update()

    def _pick_at(self, mx, my):
        """Click-to-select the nearest node, then the nearest member."""
        if not self.model:
            return
        project, _, _, _, _ = self._make_projector()

        best_node = None
        best_node_dist = 16.0
        for n in self.model["nodes"]:
            pos = project(n["x"], n["y"], n["z"])
            d = math.hypot(pos[0] - mx, pos[1] - my)
            if d < best_node_dist:
                best_node_dist = d
                best_node = n["id"]

        if best_node is not None:
            self.selected_node = best_node
            self.selected_member = None
            self.selection_changed.emit({"node": best_node, "member": None})
            self.update()
            return

        node_by_id = {n["id"]: n for n in self.model["nodes"]}
        best_member = None
        best_member_dist = 10.0
        for m in self.model["members"]:
            a = project(node_by_id[m["i"]]["x"], node_by_id[m["i"]]["y"], node_by_id[m["i"]]["z"])
            b = project(node_by_id[m["j"]]["x"], node_by_id[m["j"]]["y"], node_by_id[m["j"]]["z"])
            d = self._point_segment_distance(mx, my, a[0], a[1], b[0], b[1])
            if d < best_member_dist:
                best_member_dist = d
                best_member = m["id"]

        self.selected_member = best_member
        if best_member is not None:
            self.selected_node = None
        self.selection_changed.emit({"node": None, "member": best_member})
        self.update()

    @staticmethod
    def _point_segment_distance(px, py, x1, y1, x2, y2):
        dx = x2 - x1
        dy = y2 - y1
        len2 = dx * dx + dy * dy
        if len2 == 0:
            return math.hypot(px - x1, py - y1)
        t = ((px - x1) * dx + (py - y1) * dy) / len2
        t = max(0.0, min(1.0, t))
        return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


# ---- END OF STAGE 3 ----


# =============================================================================
# MODEL PANEL
# =============================================================================
# Shows the material, section, geometry, diaphragm, and data sources --
# everything the browser app's "Model" tab showed.

class ModelPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll = scroll
        self._inner = QWidget(scroll)
        scroll.setWidget(self._inner)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(scroll)

        layout = QVBoxLayout(self._inner)
        layout.setSpacing(11)
        layout.setContentsMargins(12, 12, 12, 12)

        # --- Material card ---
        self.material_group = QGroupBox("Material (from Excel)", self._inner)
        self.material_form = QFormLayout(self.material_group)
        self.material_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.material_group)

        # --- Section card ---
        self.section_group = QGroupBox("Section (from Excel)", self._inner)
        self.section_form = QFormLayout(self.section_group)
        self.section_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.section_group)

        # --- Geometry card ---
        self.geometry_group = QGroupBox("Geometry and supports", self._inner)
        self.geometry_form = QFormLayout(self.geometry_group)
        self.geometry_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.geometry_group)

        # --- Diaphragm card ---
        self.diaphragm_group = QGroupBox("Diaphragm definition", self._inner)
        self.diaphragm_form = QFormLayout(self.diaphragm_group)
        self.diaphragm_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.diaphragm_note = QLabel(self.diaphragm_group)
        self.diaphragm_note.setWordWrap(True)
        self.diaphragm_note.setStyleSheet("color: palette(mid); font-size: 11px;")
        self.diaphragm_note.setText(
            "The diaphragm constraint is a real structural constraint "
            "definition. The constraint equations are generated and tested, "
            "but are not eliminated into the FE equation set in this revision.")
        layout.addWidget(self.diaphragm_group)

        # --- Sources ---
        self.sources_group = QGroupBox("Data sources", self._inner)
        self.sources_label = QLabel(self.sources_group)
        self.sources_label.setWordWrap(True)
        self.sources_label.setStyleSheet("font-size: 11px;")
        sg = QVBoxLayout(self.sources_group)
        sg.addWidget(self.sources_label)
        layout.addWidget(self.sources_group)

        # --- Assumptions ---
        self.assumptions = QGroupBox("Modelling assumptions", self._inner)
        al = QVBoxLayout(self.assumptions)
        note = QLabel(self.assumptions)
        note.setText(
            "Linear-elastic, first-order 3D space-frame analysis "
            "(axial + torsion + biaxial bending, Euler-Bernoulli, no shear "
            "deformation). All 12 members are rigidly connected at both ends; "
            "nodes 1-4 are pinned. Bending about a member's local y-axis uses "
            "the section's weak-axis property (Iy), about local z the "
            "strong-axis property (Ix). The utilisation ratio is an elastic "
            "superposition stress estimate, not a full AISC interaction-"
            "equation capacity check.")
        note.setWordWrap(True)
        note.setStyleSheet("color: palette(mid); font-size: 11px;")
        al.addWidget(note)
        layout.addWidget(self.assumptions)

        layout.addStretch()

    def update_from(self, model, catalog, diaphragm_json):
        """Refresh the panel from the current model / catalog / diaphragm."""
        mat = model["material"]
        sec = model["section"]
        sys_c = model["sys"]

        def clear(form):
            while form.rowCount():
                form.removeRow(0)

        def add(form, k, v):
            lab = QLabel(str(k))
            val = QLabel(str(v))
            val.setAlignment(Qt.AlignmentFlag.AlignRight)
            form.addRow(lab, val)

        clear(self.material_form)
        add(self.material_form, "Label", mat["label"])
        add(self.material_form, "Category", mat["category"])
        add(self.material_form, "E", f"{fmt(mat['E'], 0)} {mat['e_unit']}")
        add(self.material_form, "G", f"{fmt(mat['G'], 0)} {mat['g_unit']}")
        add(self.material_form, "Fy", f"{fmt(mat['Fy'], 1)} {mat['fy_unit']}")
        if mat.get("density") is not None:
            add(self.material_form, "Density",
                f"{fmt(mat['density'], 2)} {mat.get('density_unit', '')}")
        if mat.get("alpha") is not None:
            add(self.material_form, "Therm. coeff.",
                f"{fmt(mat['alpha'], 6)} 1/degC")

        clear(self.section_form)
        add(self.section_form, "Designation", sec["label"])
        add(self.section_form, "d", f"{fmt(sec['d'], 1)} {sys_c['section_unit']}")
        add(self.section_form, "bf", f"{fmt(sec['bf'], 1)} {sys_c['section_unit']}")
        add(self.section_form, "A",
            f"{fmt(sec['A_display'], 2)} {sys_c['section_unit']}2")
        add(self.section_form, "Ix (strong)", fmt(sec["Ix"], 0))
        add(self.section_form, "Iy (weak)", fmt(sec["Iy"], 0))
        add(self.section_form, "J", fmt(sec["J"], 0))
        add(self.section_form, "Sx / Sy",
            f"{fmt(sec['Sx'], 0)} / {fmt(sec['Sy'], 0)}")

        clear(self.geometry_form)
        add(self.geometry_form, "Cube edge",
            f"{fmt(sys_c['edge_length'], 3)} {sys_c['length_unit']}")
        add(self.geometry_form, "Nodes / Members",
            f"{len(model['nodes'])} / {len(model['members'])}")
        add(self.geometry_form, "Supports", "Pinned, nodes 1-4")
        add(self.geometry_form, "Member ends", "Fixed (rigid)")
        add(self.geometry_form, "Active DOF", "36")
        add(self.geometry_form, "Solver length unit", sys_c["solver_length_unit"])

        if diaphragm_json:
            clear(self.diaphragm_form)
            add(self.diaphragm_form, "Name", diaphragm_json["name"])
            add(self.diaphragm_form, "Master node",
                f"N{diaphragm_json['master_node']}")
            add(self.diaphragm_form, "Constrained nodes",
                ", ".join(str(x) for x in diaphragm_json["constrained_nodes"]))
            add(self.diaphragm_form, "Constrained DOF",
                ", ".join(diaphragm_json["degrees_of_freedom"]))
            add(self.diaphragm_form, "Free DOF",
                ", ".join(diaphragm_json["free_dof"]))
            add(self.diaphragm_form, "Equations generated",
                str(diaphragm_json["n_equations"]))
            

        self.sources_label.setText(
            f"units/ -> {catalog['sources']['units']}\n"
            f"materials/ -> {sys_c['materials_source']}\n"
            f"member_size/ -> {catalog['sources']['member_size']}\n"
            f"{len(sys_c['materials'])} materials, "
            f"{len(sys_c['section_labels'])} W-shapes loaded for {sys_c['name']}."
        )


# =============================================================================
# LOADS PANEL
# =============================================================================
# Hand-entered nodal loads, self-weight toggle, and the "Solve" button that
# runs the NumPy FEASolver.

class LoadsPanel(QWidget):
    solve_requested = pyqtSignal()      # the panel emits this; MainWindow handles

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(11)

        # --- Add nodal load group ---
        add_group = QGroupBox("Add nodal load")
        ag = QFormLayout(add_group)

        self.node_combo = QComboBox()
        for i in range(1, 9):
            label = f"Node {i}" + (" (pinned support)" if i <= 4 else "")
            self.node_combo.addItem(label, i)
        ag.addRow("Node", self.node_combo)

        self.fx_edit = QLineEdit("0")
        self.fy_edit = QLineEdit("0")
        self.fz_edit = QLineEdit("0")
        self.mx_edit = QLineEdit("0")
        self.my_edit = QLineEdit("0")
        self.mz_edit = QLineEdit("0")

        for name, edit in [("Fx", self.fx_edit), ("Fy", self.fy_edit),
                           ("Fz", self.fz_edit), ("Mx", self.mx_edit),
                           ("My", self.my_edit), ("Mz", self.mz_edit)]:
            ag.addRow(name, edit)

        add_btn = QPushButton("+ Add load")
        add_btn.clicked.connect(self._on_add)
        ag.addRow(add_btn)
        v.addWidget(add_group)

        # --- Self-weight ---
        self.sw_check = QCheckBox(
            "Include member self-weight (area x density from Excel, "
            "lumped to end nodes)")
        v.addWidget(self.sw_check)

        # --- Applied list ---
        list_group = QGroupBox("Applied hand-entered loads")
        lg = QVBoxLayout(list_group)
        self.load_list = QListWidget()
        self.load_list.setMaximumHeight(180)
        lg.addWidget(self.load_list)
        clear_btn = QPushButton("Clear all")
        clear_btn.clicked.connect(self._on_clear)
        lg.addWidget(clear_btn)
        v.addWidget(list_group)

        # --- Solve button ---
        solve_btn = QPushButton("Solve")
        solve_btn.setStyleSheet(
            "QPushButton { background: #4a9eff; color: white; font-weight: 700; "
            "padding: 9px 14px; border: none; border-radius: 6px; } "
            "QPushButton:hover { background: #3a8eef; }")
        solve_btn.clicked.connect(self.solve_requested.emit)
        v.addWidget(solve_btn)

        v.addStretch()

        self.loads = []
        self._seq = 1

    def _on_add(self):
        node = self.node_combo.currentData()
        def get(edit):
            try:
                return float(edit.text() or 0.0)
            except ValueError:
                return 0.0
        ld = {
            "id": self._seq,
            "node": node,
            "fx": get(self.fx_edit), "fy": get(self.fy_edit), "fz": get(self.fz_edit),
            "mx": get(self.mx_edit), "my": get(self.my_edit), "mz": get(self.mz_edit),
        }
        if not any([ld["fx"], ld["fy"], ld["fz"], ld["mx"], ld["my"], ld["mz"]]):
            return
        self._seq += 1
        self.loads.append(ld)
        for edit in (self.fx_edit, self.fy_edit, self.fz_edit,
                     self.mx_edit, self.my_edit, self.mz_edit):
            edit.setText("0")
        self._refresh_list()

    def _on_clear(self):
        self.loads = []
        self._refresh_list()

    def _refresh_list(self):
        self.load_list.clear()
        if not self.loads:
            item = QListWidgetItem("No hand-entered loads yet.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.load_list.addItem(item)
            return
        for ld in self.loads:
            parts = []
            for k, label in (("fx", "Fx"), ("fy", "Fy"), ("fz", "Fz"),
                             ("mx", "Mx"), ("my", "My"), ("mz", "Mz")):
                if ld[k]:
                    parts.append(f"{label} {fmt(ld[k], 3)}")
            text = f"Node {ld['node']}  --  " + ", ".join(parts)
            self.load_list.addItem(text)

    def get_loads(self):
        return list(self.loads)

    def include_self_weight(self):
        return self.sw_check.isChecked()

    def set_self_weight(self, on):
        self.sw_check.setChecked(bool(on))


# =============================================================================
# CASES PANEL
# =============================================================================
# The nine Rev 3 load cases.  Click one to select it for display (and for
# the FE solve, if it carries nodal loads).

class CasesPanel(QWidget):
    case_selected = pyqtSignal(object)   # the selected case dict, or None

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)

        intro = QLabel(
            "Click a case to display its loads in the viewer.  "
            "Nodal loads of the selected case are fed into the FE solve; "
            "distributed and point loads are drawn but not solved.")
        intro.setWordWrap(True)
        v.addWidget(intro)

        self.list = QListWidget()
        self.list.itemClicked.connect(self._on_click)
        v.addWidget(self.list)

        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet("color: palette(mid); font-size: 11px;")
        self.detail.setMinimumHeight(120)
        v.addWidget(self.detail)

        self.cases = []

    def set_cases(self, cases):
        self.cases = list(cases)
        self.list.clear()
        for c in cases:
            badge = "  [T]" if c["category"] == "T" else ""
            item = QListWidgetItem(
                f"LC{c['id']}: {c['name']}{badge}    ({c['category']}, "
                f"{c['n_loads']} load(s))")
            item.setData(Qt.ItemDataRole.UserRole, c["id"])
            self.list.addItem(item)

    def _on_click(self, item):
        cid = item.data(Qt.ItemDataRole.UserRole)
        case = next((c for c in self.cases if c["id"] == cid), None)
        if case is None:
            return
        lines = [
            f"{case['name']}",
            f"Category: {case['category']}",
            f"Loads: {case['n_loads']}",
            "",
            case.get("description", ""),
        ]
        for l in case.get("loads", []):
            kind = l.get("type")
            if kind == "nodal":
                lines.append(
                    f"  - Node {l['node_id']}: "
                    f"Fx={fmt(l['fx'],3)}, Fy={fmt(l['fy'],3)}, Fz={fmt(l['fz'],3)} kN")
            elif kind == "udl":
                lines.append(
                    f"  - Member M{l['member_id']}: {l['magnitude']} kN/m "
                    f"{l['direction']}, L={fmt(l['length'],3)} m")
            elif kind == "point":
                lines.append(
                    f"  - Member M{l['member_id']}: {l['magnitude']} kN at "
                    f"{l['location']*100:.0f}% {l['direction']}")
            elif kind == "temp":
                lines.append(
                    f"  - Temperature: +{l['temperature_change']:.0f} C "
                    f"on {len(l['member_ids'])} members")
        self.detail.setText("\n".join(lines))
        self.case_selected.emit(case)


# =============================================================================
# COMBOS PANEL
# =============================================================================
# The NSCP LRFD + ASD load combinations.

class CombosPanel(QWidget):
    combo_selected = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)

        intro = QLabel(
            "LRFD and ASD combinations. Temperature combinations are added "
            "as separate entries. Combinations reference load cases by "
            "category; the underlying loads are not duplicated.")
        intro.setWordWrap(True)
        v.addWidget(intro)

        self.list = QListWidget()
        self.list.itemClicked.connect(self._on_click)
        v.addWidget(self.list)

        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet("color: palette(mid); font-size: 11px;")
        self.detail.setMinimumHeight(80)
        v.addWidget(self.detail)

        self.combos = []

    def set_combinations(self, combos):
        self.combos = list(combos)
        self.list.clear()
        for c in combos:
            item = QListWidgetItem(
                f"{c['name']}    ({c['design_method']})")
            item.setData(Qt.ItemDataRole.UserRole, c["id"])
            self.list.addItem(item)

    def _on_click(self, item):
        cid = item.data(Qt.ItemDataRole.UserRole)
        c = next((x for x in self.combos if x["id"] == cid), None)
        if c is None:
            return
        self.detail.setText(
            f"Design method: {c['design_method']}\n"
            f"Factors: {c['factors']}\n"
            f"Referenced categories: {c['n_loads']}"
        )
        self.combo_selected.emit(c)


# =============================================================================
# VALIDATION PANEL
# =============================================================================
# Per-case totals and temperature verification.

class ValidationPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll = scroll
        self._inner = QWidget(scroll)
        scroll.setWidget(self._inner)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(scroll)

        layout = QVBoxLayout(self._inner)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        intro = QLabel(
            "Total applied load per case, number of loaded nodes/members, "
            "and computed totals. Distributed loads are integrated and "
            "reported as total applied load.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        temp_header = QLabel("Temperature load verification")
        temp_header.setStyleSheet("font-weight: 700; margin-top: 10px;")
        layout.addWidget(temp_header)

        self.temp = QLabel()
        self.temp.setWordWrap(True)
        self.temp.setStyleSheet("color: palette(mid); font-size: 11px;")
        layout.addWidget(self.temp)

        scope = QLabel(
            "Scope note: this panel verifies load application and load "
            "totals. It does not verify structural response -- that is the "
            "solver's job (Results tab). Member distributed and point loads "
            "are drawn but not converted to equivalent nodal loads in this "
            "revision.")
        scope.setWordWrap(True)
        scope.setStyleSheet("color: palette(mid); font-size: 11px; "
                            "margin-top: 10px;")
        layout.addWidget(scope)

        layout.addStretch()

    def update_from(self, validation_json):
        lines = []
        for s in validation_json.get("case_summaries", []):
            lines.append(f"LC{s['id']}: {s['name']}")
            if s.get("self_weight_total") is not None:
                lines.append(f"  Self-weight total: {fmt(s['self_weight_total'], 3)} kN")
            if s.get("nodal_total"):
                nt = s["nodal_total"]
                lines.append(
                    f"  Nodal total: Fx={fmt(nt[0],3)}, Fy={fmt(nt[1],3)}, "
                    f"Fz={fmt(nt[2],3)} kN")
            if s.get("udl_total") is not None:
                lines.append(f"  Distributed total: {fmt(s['udl_total'], 3)} kN")
            if s.get("temperature"):
                t = s["temperature"]
                lines.append(
                    f"  Temperature: +{t['dT']:.0f} C, "
                    f"strain={t['strain']:.4e}")
        self.summary.setText("\n".join(lines) if lines else "No data.")

        t = validation_json.get("temperature_summary")
        if t:
            self.temp.setText(
                f"{t['name']}\n"
                f"Temperature change: +{t['dT']:.0f} C\n"
                f"Material: {t['material']}\n"
                f"Coefficient of thermal expansion: {t['alpha']:.4e} 1/degC\n"
                f"Thermal strain: {t['strain']:.6e}\n"
                f"Member length: {fmt(t['length'], 3)} m\n"
                f"Free expansion: {fmt(t['free_expansion']*1000, 4)} mm\n"
                f"Axial rigidity EA: {fmt(t['EA'], 1)} kN\n"
                f"Fully restrained force: {fmt(t['restrained_force'], 4)} kN "
                f"(compression)\n"
                f"Net force on structure: {fmt(t['net_force'], 4)} kN "
                f"(self-equilibrating)\n\n"
                f"Restraint states distinguished: free, partially restrained, "
                f"fully restrained. The partially restrained case is reported "
                f"as indeterminate rather than guessed."
            )
        else:
            self.temp.setText("No temperature load case.")


# =============================================================================
# RESULTS PANEL
# =============================================================================
# Displacements, reactions, member end forces, utilisation -- everything the
# browser "Results" tab showed.

class ResultsPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)

        # --- Banner ---
        self.banner = QLabel("Not solved yet -- press Solve.")
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet(
            "padding: 7px 10px; border-radius: 6px; "
            "background: palette(alternate-base); color: palette(text);")
        v.addWidget(self.banner)

        # --- Summary ---
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        v.addWidget(self.summary)

        # --- Displacements ---
        v.addWidget(QLabel("Nodal displacements"))
        self.disp_table = QTableWidget(0, 7)
        self.disp_table.setHorizontalHeaderLabels(
            ["Node", "UX", "UY", "UZ", "RX", "RY", "RZ"])
        self.disp_table.verticalHeader().setVisible(False)
        self.disp_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        self.disp_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.disp_table.setMaximumHeight(180)
        v.addWidget(self.disp_table)

        # --- Reactions ---
        v.addWidget(QLabel("Support reactions"))
        self.react_table = QTableWidget(0, 4)
        self.react_table.setHorizontalHeaderLabels(["Node", "FX", "FY", "FZ"])
        self.react_table.verticalHeader().setVisible(False)
        self.react_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        self.react_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.react_table.setMaximumHeight(140)
        v.addWidget(self.react_table)

        # --- Member forces ---
        v.addWidget(QLabel("Member end forces and utilisation"))
        self.member_table = QTableWidget(0, 9)
        self.member_table.setHorizontalHeaderLabels(
            ["Mbr", "End", "N", "Vy", "Vz", "T", "My", "Mz", "Util"])
        self.member_table.verticalHeader().setVisible(False)
        self.member_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        self.member_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        v.addWidget(self.member_table)

        v.addStretch()

    def show_idle(self):
        self.banner.setText("Model changed -- press Solve to analyse.")
        self.banner.setStyleSheet(
            "padding: 7px 10px; border-radius: 6px; "
            "background: palette(alternate-base); color: palette(text);")
        self.summary.clear()
        self.disp_table.setRowCount(0)
        self.react_table.setRowCount(0)
        self.member_table.setRowCount(0)

    def show_error(self, message):
        self.banner.setText(f"Solve failed: {message}")
        self.banner.setStyleSheet(
            "padding: 7px 10px; border-radius: 6px; "
            "background: #4a1a1a; color: #ffb4b4;")

    def show_result(self, result, model, message=""):
        self.banner.setText(message or "Analysis complete.")
        self.banner.setStyleSheet(
            "padding: 7px 10px; border-radius: 6px; "
            "background: palette(alternate-base); color: palette(text);")

        mat = model["material"]
        sec = model["section"]
        sys_c = model["sys"]

        self.summary.setText(
            f"Max displacement: {fmt(result['max_disp'], 4)} "
            f"{sys_c['solver_length_unit']} "
            f"(node {result['max_disp_node']})\n"
            f"Max utilisation: {fmt(result['max_util'], 3)}\n"
            f"Material: {mat['label']}   Section: {sec['label']}   "
            f"Units: {sys_c['name']}"
        )

        # Displacements
        self.disp_table.setRowCount(len(model["nodes"]))
        for row, nd in enumerate(model["nodes"]):
            b = (nd["id"] - 1) * 6
            u = result["u"][b:b+6]
            cells = [f"{nd['id']}" + (" (P)" if nd["support"] else "")]
            cells += [fmt(u[0], 4), fmt(u[1], 4), fmt(u[2], 4),
                      fmt(u[3], 5), fmt(u[4], 5), fmt(u[5], 5)]
            for col, text in enumerate(cells):
                self.disp_table.setItem(row, col, QTableWidgetItem(text))

        # Reactions
        support_nodes = [n for n in model["nodes"] if n["support"]]
        self.react_table.setRowCount(len(support_nodes))
        for row, nd in enumerate(support_nodes):
            b = (nd["id"] - 1) * 6
            rx = result["reactions"].get(b + 0, 0.0) * sys_c["force_display_scale"]
            ry = result["reactions"].get(b + 1, 0.0) * sys_c["force_display_scale"]
            rz = result["reactions"].get(b + 2, 0.0) * sys_c["force_display_scale"]
            cells = [str(nd["id"]), fmt(rx, 3), fmt(ry, 3), fmt(rz, 3)]
            for col, text in enumerate(cells):
                self.react_table.setItem(row, col, QTableWidgetItem(text))

        # Member forces
        rows = []
        for mr in result["member_results"]:
            f = mr["forces_local"]
            for end_idx, end_label in ((0, "i"), (1, "j")):
                off = 0 if end_idx == 0 else 6
                rows.append([
                    f"M{mr['id']} {mr['type'].replace(' Beam', '')}",
                    end_label,
                    fmt(f[off+0] * sys_c["force_display_scale"], 2),
                    fmt(f[off+1] * sys_c["force_display_scale"], 2),
                    fmt(f[off+2] * sys_c["force_display_scale"], 2),
                    fmt(f[off+3] * sys_c["moment_display_scale"], 2),
                    fmt(f[off+4] * sys_c["moment_display_scale"], 2),
                    fmt(f[off+5] * sys_c["moment_display_scale"], 2),
                    fmt(mr["util"], 2),
                ])
        self.member_table.setRowCount(len(rows))
        for r, cells in enumerate(rows):
            for c, text in enumerate(cells):
                self.member_table.setItem(r, c, QTableWidgetItem(text))


# ---- END OF STAGE 4 ----


# =============================================================================
# STYLESHEETS  (light and dark)
# =============================================================================
# Qt stylesheets.  The MainWindow applies one of these on startup and swaps
# them when the theme toggles.  The 3D widget does NOT read these -- it uses
# CURRENT_THEME, which the MainWindow keeps in sync.

QSS_DARK = """
QMainWindow, QWidget { background: #1b1f24; color: #e6e9ed; font-size: 13px; }
QMenuBar { background: #20252b; color: #e6e9ed; border-bottom: 1px solid #2f353d; }
QMenuBar::item { background: transparent; padding: 6px 10px; }
QMenuBar::item:selected { background: #2f353d; }
QMenu { background: #20252b; color: #e6e9ed; border: 1px solid #2f353d; }
QMenu::item { padding: 6px 24px 6px 20px; }
QMenu::item:selected { background: #4a9eff; color: #fff; }
QMenu::separator { height: 1px; background: #2f353d; margin: 4px 8px; }

QTabWidget::pane { border: 1px solid #2f353d; background: #20252b; }
QTabBar::tab {
    background: #232830; color: #8a929b; padding: 6px 14px;
    border: 1px solid #2f353d; border-bottom: none;
    border-top-left-radius: 4px; border-top-right-radius: 4px;
    margin-right: 2px;
}
QTabBar::tab:selected { background: #1b1f24; color: #e6e9ed; }
QTabBar::tab:hover { background: #2a3038; }

QGroupBox {
    border: 1px solid #2f353d; border-radius: 6px; margin-top: 10px;
    padding-top: 10px; font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 10px; padding: 0 5px;
    color: #c9d1d9;
}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: #232830; color: #e6e9ed;
    border: 1px solid #2f353d; border-radius: 5px;
    padding: 5px 7px; min-height: 22px;
}
QLineEdit:focus, QComboBox:focus { border-color: #4a9eff; }
QComboBox::drop-down { border: none; }
QComboBox QAbstractItemView {
    background: #20252b; color: #e6e9ed;
    selection-background-color: #4a9eff; selection-color: #fff;
    border: 1px solid #2f353d;
}

QPushButton {
    background: #232830; color: #e6e9ed;
    border: 1px solid #2f353d; border-radius: 5px;
    padding: 6px 12px; min-height: 22px;
}
QPushButton:hover { background: #2a3038; border-color: #3a4149; }
QPushButton:pressed { background: #4a9eff; color: #fff; }
QPushButton:checked { background: #4a9eff; color: #fff; border-color: #4a9eff; }

QCheckBox { spacing: 8px; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 3px;
    border: 1px solid #2f353d; background: #232830;
}
QCheckBox::indicator:checked { background: #4a9eff; border-color: #4a9eff; }

QListWidget, QTreeWidget {
    background: #1e242c; color: #e6e9ed;
    border: 1px solid #2f353d; border-radius: 5px;
    padding: 3px;
}
QListWidget::item { padding: 5px 6px; border-radius: 3px; }
QListWidget::item:selected { background: #4a9eff; color: #fff; }
QListWidget::item:hover { background: #2a3038; }

QTableWidget {
    background: #1e242c; color: #e6e9ed;
    border: 1px solid #2f353d; gridline-color: #2f353d;
    border-radius: 5px;
}
QHeaderView::section {
    background: #232830; color: #c9d1d9;
    border: none; border-right: 1px solid #2f353d;
    border-bottom: 1px solid #2f353d;
    padding: 5px 6px; font-weight: 600;
}
QTableWidget::item:selected { background: #4a9eff; color: #fff; }

QScrollBar:vertical {
    background: #1b1f24; width: 10px; border: none;
}
QScrollBar::handle:vertical {
    background: #3a4149; min-height: 24px; border-radius: 4px;
}
QScrollBar::handle:vertical:hover { background: #4a9eff; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal {
    background: #1b1f24; height: 10px; border: none;
}
QScrollBar::handle:horizontal {
    background: #3a4149; min-width: 24px; border-radius: 4px;
}
QScrollBar::handle:horizontal:hover { background: #4a9eff; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QStatusBar { background: #20252b; color: #8a929b; border-top: 1px solid #2f353d; }
QStatusBar QLabel { color: #8a929b; padding: 0 8px; }

QSplitter::handle { background: #2f353d; width: 1px; }

QDockWidget { color: #e6e9ed; }
QDockWidget::title { background: #232830; padding: 5px 8px; font-weight: 600; }
"""

QSS_LIGHT = """
QMainWindow, QWidget { background: #ffffff; color: #1b1f24; font-size: 13px; }
QMenuBar { background: #f7f9fb; color: #1b1f24; border-bottom: 1px solid #dfe3e8; }
QMenuBar::item { background: transparent; padding: 6px 10px; }
QMenuBar::item:selected { background: #eef2f6; }
QMenu { background: #ffffff; color: #1b1f24; border: 1px solid #dfe3e8; }
QMenu::item { padding: 6px 24px 6px 20px; }
QMenu::item:selected { background: #1f6feb; color: #fff; }
QMenu::separator { height: 1px; background: #dfe3e8; margin: 4px 8px; }

QTabWidget::pane { border: 1px solid #dfe3e8; background: #ffffff; }
QTabBar::tab {
    background: #eef2f6; color: #5b6672; padding: 6px 14px;
    border: 1px solid #dfe3e8; border-bottom: none;
    border-top-left-radius: 4px; border-top-right-radius: 4px;
    margin-right: 2px;
}
QTabBar::tab:selected { background: #ffffff; color: #1b1f24; }
QTabBar::tab:hover { background: #e6ecf2; }

QGroupBox {
    border: 1px solid #dfe3e8; border-radius: 6px; margin-top: 10px;
    padding-top: 10px; font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 10px; padding: 0 5px;
    color: #1b1f24;
}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: #ffffff; color: #1b1f24;
    border: 1px solid #dfe3e8; border-radius: 5px;
    padding: 5px 7px; min-height: 22px;
}
QLineEdit:focus, QComboBox:focus { border-color: #1f6feb; }
QComboBox::drop-down { border: none; }
QComboBox QAbstractItemView {
    background: #ffffff; color: #1b1f24;
    selection-background-color: #1f6feb; selection-color: #fff;
    border: 1px solid #dfe3e8;
}

QPushButton {
    background: #f7f9fb; color: #1b1f24;
    border: 1px solid #dfe3e8; border-radius: 5px;
    padding: 6px 12px; min-height: 22px;
}
QPushButton:hover { background: #eef2f6; border-color: #c8d0d8; }
QPushButton:pressed { background: #1f6feb; color: #fff; }
QPushButton:checked { background: #1f6feb; color: #fff; border-color: #1f6feb; }

QCheckBox { spacing: 8px; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 3px;
    border: 1px solid #dfe3e8; background: #ffffff;
}
QCheckBox::indicator:checked { background: #1f6feb; border-color: #1f6feb; }

QListWidget, QTreeWidget {
    background: #ffffff; color: #1b1f24;
    border: 1px solid #dfe3e8; border-radius: 5px; padding: 3px;
}
QListWidget::item { padding: 5px 6px; border-radius: 3px; }
QListWidget::item:selected { background: #1f6feb; color: #fff; }
QListWidget::item:hover { background: #eef2f6; }

QTableWidget {
    background: #ffffff; color: #1b1f24;
    border: 1px solid #dfe3e8; gridline-color: #eef2f6;
    border-radius: 5px;
}
QHeaderView::section {
    background: #f7f9fb; color: #5b6672;
    border: none; border-right: 1px solid #dfe3e8;
    border-bottom: 1px solid #dfe3e8;
    padding: 5px 6px; font-weight: 600;
}
QTableWidget::item:selected { background: #1f6feb; color: #fff; }

QScrollBar:vertical {
    background: #f7f9fb; width: 10px; border: none;
}
QScrollBar::handle:vertical {
    background: #c8d0d8; min-height: 24px; border-radius: 4px;
}
QScrollBar::handle:vertical:hover { background: #1f6feb; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal {
    background: #f7f9fb; height: 10px; border: none;
}
QScrollBar::handle:horizontal {
    background: #c8d0d8; min-width: 24px; border-radius: 4px;
}
QScrollBar::handle:horizontal:hover { background: #1f6feb; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QStatusBar { background: #f7f9fb; color: #5b6672; border-top: 1px solid #dfe3e8; }
QStatusBar QLabel { color: #5b6672; padding: 0 8px; }

QSplitter::handle { background: #dfe3e8; width: 1px; }

QDockWidget { color: #1b1f24; }
QDockWidget::title { background: #eef2f6; padding: 5px 8px; font-weight: 600; }
"""


# =============================================================================
# RIBBON BAR  (Word-style tabbed toolbar)
# =============================================================================
# A QTabWidget whose pages are QToolBars.  Each tab is a group of related
# actions.  The actions themselves are owned by the MainWindow -- the ribbon
# just organises them.

class RibbonBar(QTabWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDocumentMode(True)
        self.setMovable(False)
        self.setTabPosition(QTabWidget.TabPosition.North)
        self.setIconSize(QSize(16, 16))

        self.home_bar = QToolBar("Home")
        self.home_bar.setIconSize(QSize(16, 16))
        self.home_bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addTab(self.home_bar, "Home")

        self.view_bar = QToolBar("View")
        self.view_bar.setIconSize(QSize(16, 16))
        self.view_bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addTab(self.view_bar, "View")

        self.loads_bar = QToolBar("Loads")
        self.loads_bar.setIconSize(QSize(16, 16))
        self.loads_bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addTab(self.loads_bar, "Loads")

        self.solve_bar = QToolBar("Solve")
        self.solve_bar.setIconSize(QSize(16, 16))
        self.solve_bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addTab(self.solve_bar, "Solve")

    def add_home_action(self, action):
        self.home_bar.addAction(action)

    def add_home_separator(self):
        self.home_bar.addSeparator()

    def add_home_widget(self, widget):
        self.home_bar.addWidget(widget)

    def add_view_action(self, action):
        self.view_bar.addAction(action)

    def add_view_separator(self):
        self.view_bar.addSeparator()

    def add_view_widget(self, widget):
        self.view_bar.addWidget(widget)

    def add_loads_action(self, action):
        self.loads_bar.addAction(action)

    def add_loads_separator(self):
        self.loads_bar.addSeparator()

    def add_loads_widget(self, widget):
        self.loads_bar.addWidget(widget)

    def add_solve_action(self, action):
        self.solve_bar.addAction(action)

    def add_solve_separator(self):
        self.solve_bar.addSeparator()

    def add_solve_widget(self, widget):
        self.solve_bar.addWidget(widget)


# =============================================================================
# MAIN WINDOW
# =============================================================================
# Assembles the ribbon, panels, viewer, status bar, and menus.  Owns every
# QAction.  Handles catalog loading, theme toggling, and running the FE
# solver through FEASolver.

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1480, 920)

        # --- state ---
        self.catalog = None
        self.geometry = None
        self.load_cases = []
        self.combinations = []
        self.diaphragm = None
        self.diaphragm_json = None
        self.validation_json = None
        self.load_cases_json = []
        self.combinations_json = []
        self.current_model = None
        self.selection = {"units": "metric",
                          "material": REV4.DEFAULT_MATERIAL_LABEL,
                          "section": REV4.DEFAULT_MEMBER_SIZE_LABEL}
        self.solver = FEASolver()
        self.current_theme_name = "dark"
        self.active_case = None

        # --- UI construction (order matters) ---
        self._build_actions()
        self._build_central_area()
        self._build_status_bar()
        self._build_menus()
        self._build_ribbon_area()

        # --- apply starting theme ---
        self._apply_theme("dark")

        # --- load the catalog from Excel ---
        QTimer.singleShot(80, self._load_catalog)

    # -------------------------------------------------------------------------
    # Actions
    # -------------------------------------------------------------------------
    def _build_actions(self):
        self.act_open_units = QAction("Units: Metric", self)
        self.act_open_units.setStatusTip("Switch unit system (Metric / Imperial)")
        self.act_open_units.triggered.connect(self._toggle_units)

        self.act_theme = QAction("Light mode", self)
        self.act_theme.setStatusTip("Toggle between dark and light theme")
        self.act_theme.setShortcut(QKeySequence("Ctrl+T"))
        self.act_theme.triggered.connect(self._toggle_theme)

        self.act_solve = QAction("Solve", self)
        self.act_solve.setStatusTip("Run the FE analysis on the current loads")
        self.act_solve.setShortcut(QKeySequence("F5"))
        self.act_solve.triggered.connect(self._run_solve)

        self.act_reset_view = QAction("Reset view", self)
        self.act_reset_view.setStatusTip("Reset the 3D view to its default orbit")
        self.act_reset_view.triggered.connect(self._reset_view)

        self.act_toggle_loads = QAction("Load arrows", self)
        self.act_toggle_loads.setCheckable(True)
        self.act_toggle_loads.setChecked(True)
        self.act_toggle_loads.triggered.connect(
            lambda on: self.viewer.set_view_state(show_loads=on))

        self.act_toggle_deformed = QAction("Deformed", self)
        self.act_toggle_deformed.setCheckable(True)
        self.act_toggle_deformed.setChecked(False)
        self.act_toggle_deformed.triggered.connect(
            lambda on: self.viewer.set_view_state(show_deformed=on))

        self.act_toggle_labels = QAction("Labels", self)
        self.act_toggle_labels.setCheckable(True)
        self.act_toggle_labels.setChecked(True)
        self.act_toggle_labels.triggered.connect(
            lambda on: self.viewer.set_view_state(show_labels=on))

        self.act_toggle_grid = QAction("Grid + walls", self)
        self.act_toggle_grid.setCheckable(True)
        self.act_toggle_grid.setChecked(True)
        self.act_toggle_grid.triggered.connect(
            lambda on: self.viewer.set_view_state(show_grid=on))

        self.act_toggle_band = QAction("Load band", self)
        self.act_toggle_band.setCheckable(True)
        self.act_toggle_band.setChecked(True)
        self.act_toggle_band.triggered.connect(
            lambda on: self.viewer.set_view_state(show_band=on))

        self.act_zoom_in = QAction("Zoom in", self)
        self.act_zoom_in.setShortcut(QKeySequence("Ctrl++"))
        self.act_zoom_in.triggered.connect(self._zoom_in)

        self.act_zoom_out = QAction("Zoom out", self)
        self.act_zoom_out.setShortcut(QKeySequence("Ctrl+-"))
        self.act_zoom_out.triggered.connect(self._zoom_out)

        self.act_write_report = QAction("Write verification report", self)
        self.act_write_report.setStatusTip(
            "Write cube_rev3_verification_report.txt from the load validation")
        self.act_write_report.triggered.connect(self._write_report)

        self.act_run_tests = QAction("Run load-framework tests", self)
        self.act_run_tests.triggered.connect(self._run_tests)

        self.act_reload_catalog = QAction("Reload catalog from Excel", self)
        self.act_reload_catalog.setShortcut(QKeySequence("Ctrl+R"))
        self.act_reload_catalog.triggered.connect(self._load_catalog)

        self.act_quit = QAction("Quit", self)
        self.act_quit.setShortcut(QKeySequence.StandardKey.Quit)
        self.act_quit.triggered.connect(self.close)

        self.act_about = QAction("About", self)
        self.act_about.triggered.connect(self._show_about)

        # --- Material and Section dropdowns (live in the Home ribbon) ---
        self.material_combo = QComboBox()
        self.material_combo.setMinimumWidth(200)
        self.material_combo.setToolTip("Material (from Excel)")
        self.material_combo.currentTextChanged.connect(self._on_material_changed)

        self.section_combo = QComboBox()
        self.section_combo.setMinimumWidth(160)
        self.section_combo.setToolTip("W-shape section (from Excel)")
        self.section_combo.currentTextChanged.connect(self._on_section_changed)

    # -------------------------------------------------------------------------
    # Ribbon
    # -------------------------------------------------------------------------
    def _build_ribbon_area(self):
        self.ribbon = RibbonBar(self)

        # Home: units, material, section, theme, solve
        self.ribbon.add_home_action(self.act_open_units)
        self.ribbon.add_home_separator()
        self.ribbon.add_home_widget(self.material_combo)
        self.ribbon.add_home_widget(self.section_combo)
        self.ribbon.add_home_separator()
        self.ribbon.add_home_action(self.act_theme)
        self.ribbon.add_home_separator()
        self.ribbon.add_home_action(self.act_solve)

        # View: toggles + zoom + reset
        self.ribbon.add_view_action(self.act_toggle_loads)
        self.ribbon.add_view_action(self.act_toggle_deformed)
        self.ribbon.add_view_action(self.act_toggle_labels)
        self.ribbon.add_view_action(self.act_toggle_grid)
        self.ribbon.add_view_action(self.act_toggle_band)
        self.ribbon.add_view_separator()
        self.ribbon.add_view_action(self.act_zoom_out)
        self.ribbon.add_view_action(self.act_reset_view)
        self.ribbon.add_view_action(self.act_zoom_in)

        # Loads: reload catalog (and any future quick actions)
        self.ribbon.add_loads_action(self.act_reload_catalog)

        # Solve: solve, report, tests
        self.ribbon.add_solve_action(self.act_solve)
        self.ribbon.add_solve_separator()
        self.ribbon.add_solve_action(self.act_write_report)
        self.ribbon.add_solve_action(self.act_run_tests)

        # The ribbon lives inside an invisible toolbar across the top.
        holder = QToolBar("Ribbon")
        holder.setMovable(False)
        holder.setFloatable(False)
        holder.setStyleSheet(
            "QToolBar { border: none; padding: 0; spacing: 0; }")
        holder.addWidget(self.ribbon)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, holder)

    # -------------------------------------------------------------------------
    # Central area: splitter with 3D view on the left, tab panel on the right
    # -------------------------------------------------------------------------
    def _build_central_area(self):
        self.viewer = Analysis3DWidget()
        self.viewer.selection_changed.connect(self._on_viewer_selection)

        self.panel_tabs = QTabWidget()
        self.panel_tabs.setMinimumWidth(400)
        self.panel_tabs.setMaximumWidth(680)

        self.panel_model = ModelPanel()
        self.panel_loads = LoadsPanel()
        self.panel_cases = CasesPanel()
        self.panel_combos = CombosPanel()
        self.panel_validation = ValidationPanel()
        self.panel_results = ResultsPanel()

        self.panel_loads.solve_requested.connect(self._run_solve)
        self.panel_cases.case_selected.connect(self._on_case_selected)
        self.panel_combos.combo_selected.connect(self._on_combo_selected)

        self.panel_tabs.addTab(self.panel_model, "Model")
        self.panel_tabs.addTab(self.panel_loads, "Loads")
        self.panel_tabs.addTab(self.panel_cases, "Cases")
        self.panel_tabs.addTab(self.panel_combos, "Combos")
        self.panel_tabs.addTab(self.panel_validation, "Validation")
        self.panel_tabs.addTab(self.panel_results, "Results")

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.viewer)
        splitter.addWidget(self.panel_tabs)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([920, 560])
        self.setCentralWidget(splitter)

    # -------------------------------------------------------------------------
    # Status bar
    # -------------------------------------------------------------------------
    def _build_status_bar(self):
        sb = QStatusBar()
        self.setStatusBar(sb)

        self.status_left = QLabel("Ready")
        self.status_nodes = QLabel("Nodes: 8")
        self.status_members = QLabel("Members: 12")
        self.status_dof = QLabel("DOF: --")
        self.status_units = QLabel("Units: --")
        self.status_result = QLabel("Not solved")

        sb.addWidget(self.status_left, 1)
        sb.addPermanentWidget(self.status_nodes)
        sb.addPermanentWidget(self.status_members)
        sb.addPermanentWidget(self.status_dof)
        sb.addPermanentWidget(self.status_units)
        sb.addPermanentWidget(self.status_result)

    # -------------------------------------------------------------------------
    # Menus
    # -------------------------------------------------------------------------
    def _build_menus(self):
        mb = self.menuBar()

        m_file = mb.addMenu("&File")
        m_file.addAction(self.act_reload_catalog)
        m_file.addSeparator()
        m_file.addAction(self.act_quit)

        m_view = mb.addMenu("&View")
        m_view.addAction(self.act_toggle_loads)
        m_view.addAction(self.act_toggle_deformed)
        m_view.addAction(self.act_toggle_labels)
        m_view.addAction(self.act_toggle_grid)
        m_view.addAction(self.act_toggle_band)
        m_view.addSeparator()
        m_view.addAction(self.act_zoom_in)
        m_view.addAction(self.act_zoom_out)
        m_view.addAction(self.act_reset_view)
        m_view.addSeparator()
        m_view.addAction(self.act_theme)

        m_solve = mb.addMenu("&Solve")
        m_solve.addAction(self.act_solve)
        m_solve.addSeparator()
        m_solve.addAction(self.act_write_report)
        m_solve.addAction(self.act_run_tests)

        m_help = mb.addMenu("&Help")
        m_help.addAction(self.act_about)

    # -------------------------------------------------------------------------
    # Theme
    # -------------------------------------------------------------------------
    def _apply_theme(self, name):
        self.current_theme_name = name
        if name == "dark":
            self.setStyleSheet(QSS_DARK)
            set_current_theme(THEME_DARK)
            self.act_theme.setText("Light mode")
        else:
            self.setStyleSheet(QSS_LIGHT)
            set_current_theme(THEME_LIGHT)
            self.act_theme.setText("Dark mode")
        if hasattr(self, "viewer"):
            self.viewer.refresh()

    def _toggle_theme(self):
        self._apply_theme("light" if self.current_theme_name == "dark" else "dark")

    # -------------------------------------------------------------------------
    # Catalog loading  (calls into REV4 for the Excel work)
    # -------------------------------------------------------------------------
    def _load_catalog(self):
        self._set_status("Loading catalog from Excel...")
        QApplication.processEvents()

        try:
            unit_db = REV4.UnitDatabase()
            size_db = REV4.MemberSizeDatabase()
            mat_db = REV4.MaterialDatabase().load("Standard Metric")

            class _Args:
                units = self.selection["units"]
                material = self.selection["material"]
                member_size = self.selection["section"]
            self.catalog = REV4.build_catalog(unit_db, size_db, _Args())

            self.geometry = REV4.build_static_geometry()

            self.load_cases, self.diaphragm, _, notes = REV4.build_load_cases(
                self.geometry, mat_db)

            combinations, _ = REV4.build_combinations(self.load_cases)

            sw_total, density, area = REV4.compute_self_weight(
                self.geometry, mat_db, size_db)

            validation_report = REV4.validate_load_cases(
                self.load_cases, self.geometry, mat_db, size_db,
                self.diaphragm, sw_total, density, area)

            # JSON-shaped views for the panels and viewer
            self.load_cases_json = self._cases_to_json(self.load_cases)
            self.combinations_json = self._combinations_to_json(combinations)
            self.diaphragm_json = self._diaphragm_to_json(self.diaphragm)
            self.validation_json = {
                "case_summaries": validation_report.case_summaries,
                "temperature_summary": validation_report.temperature_summary,
            }

        except Exception as e:
            QMessageBox.critical(self, APP_NAME,
                f"Could not load the Excel catalog:\n\n{e}\n\n"
                f"Make sure REV5_native.py, REV4.py, and the units/ materials/ "
                f"member_size/ folders are all in the same directory.")
            self._set_status("Catalog load failed.")
            return

        # Populate the panels
        self.panel_cases.set_cases(self.load_cases_json)
        self.panel_combos.set_combinations(self.combinations_json)
        self.panel_validation.update_from(self.validation_json)

        # Populate the ribbon dropdowns
        self._populate_material_combo()
        self._populate_section_combo()

        # Derive the initial model and push it to the viewer
        self._rebuild_model()
        self._update_status_from_catalog()

        self._set_status("Catalog loaded. Theme: " + self.current_theme_name +
                         ".  Ready.")

    def _cases_to_json(self, cases):
        out = []
        for lc in cases:
            loads = []
            for l in lc.loads:
                if isinstance(l, REV4.NodalLoad):
                    loads.append({"type": "nodal", "node_id": l.node_id,
                                  "fx": l.fx, "fy": l.fy, "fz": l.fz})
                elif isinstance(l, REV4.MemberDistributedLoad):
                    loads.append({"type": "udl", "member_id": l.member_id,
                                  "direction": l.direction,
                                  "magnitude": l.magnitude,
                                  "length": l.length,
                                  "direction_factor": l.direction_factor})
                elif isinstance(l, REV4.MemberPointLoad):
                    loads.append({"type": "point", "member_id": l.member_id,
                                  "location": l.location,
                                  "direction": l.direction,
                                  "magnitude": l.magnitude})
                elif isinstance(l, REV4.TemperatureLoad):
                    loads.append({"type": "temp",
                                  "member_ids": l.member_ids,
                                  "temperature_change": l.temperature_change,
                                  "alpha": l.alpha})
            out.append({
                "id": lc.id, "name": lc.name, "category": lc.category,
                "description": lc.description, "n_loads": len(lc.loads),
                "loads": loads,
            })
        return out

    def _combinations_to_json(self, combos):
        return [
            {"id": c.id, "name": c.name, "design_method": c.design_method,
             "factors": c.factors, "n_loads": len(c.factors)}
            for c in combos
        ]

    def _diaphragm_to_json(self, d):
        return {
            "name": d.name, "master_node": d.master_node,
            "constrained_nodes": d.constrained_nodes,
            "degrees_of_freedom": d.degrees_of_freedom,
            "free_dof": [x for x in ["UX", "UY", "UZ", "RX", "RY", "RZ"]
                         if x not in d.degrees_of_freedom],
            "n_equations": len(d.generate_constraint_equations()),
        }

    # -------------------------------------------------------------------------
    # Model rebuild
    # -------------------------------------------------------------------------
    def _rebuild_model(self):
        if not self.catalog or not self.geometry:
            return
        self.current_model = derive_model(self.catalog, self.geometry, self.selection)
        self.viewer.set_model(self.current_model)
        self.viewer.set_loads(self.panel_loads.get_loads())
        self.panel_model.update_from(self.current_model, self.catalog,
                                     self.diaphragm_json)
        self.panel_results.show_idle()
        self.viewer.set_result(None)
        self._update_status_from_catalog()

    def _update_status_from_catalog(self):
        if not self.current_model:
            return
        self.status_nodes.setText(f"Nodes: {len(self.current_model['nodes'])}")
        self.status_members.setText(f"Members: {len(self.current_model['members'])}")
        self.status_dof.setText("DOF: 36 active / 48")
        self.status_units.setText(f"Units: {self.current_model['sys']['name']}")

    # -------------------------------------------------------------------------
    # Material / section dropdowns
    # -------------------------------------------------------------------------
    def _populate_material_combo(self):
        if not self.catalog:
            return
        sys_c = self.catalog["systems"][self.selection["units"]]
        self.material_combo.blockSignals(True)
        self.material_combo.clear()
        by_cat = {}
        for lbl in sys_c["material_labels"]:
            cat = sys_c["materials"][lbl]["category"]
            by_cat.setdefault(cat, []).append(lbl)
        for cat in sorted(by_cat):
            for lbl in by_cat[cat]:
                self.material_combo.addItem(lbl)
        self.material_combo.setCurrentText(self.selection["material"])
        self.material_combo.blockSignals(False)

    def _populate_section_combo(self):
        if not self.catalog:
            return
        sys_c = self.catalog["systems"][self.selection["units"]]
        self.section_combo.blockSignals(True)
        self.section_combo.clear()
        for lbl in sys_c["section_labels"]:
            self.section_combo.addItem(lbl)
        self.section_combo.setCurrentText(self.selection["section"])
        self.section_combo.blockSignals(False)

    def _on_material_changed(self, label):
        if not label or not self.catalog:
            return
        sys_c = self.catalog["systems"][self.selection["units"]]
        if label not in sys_c["materials"]:
            return
        self.selection["material"] = label
        self._rebuild_model()
        self._set_status(f"Material: {label}")

    def _on_section_changed(self, label):
        if not label or not self.catalog:
            return
        sys_c = self.catalog["systems"][self.selection["units"]]
        if label not in sys_c["sections"]:
            return
        self.selection["section"] = label
        self._rebuild_model()
        self._set_status(f"Section: {label}")

    # -------------------------------------------------------------------------
    # User actions
    # -------------------------------------------------------------------------
    def _toggle_units(self):
        if self.selection["units"] == "metric":
            self.selection["units"] = "imperial"
            self.act_open_units.setText("Units: Imperial")
        else:
            self.selection["units"] = "metric"
            self.act_open_units.setText("Units: Metric")

        sys_c = self.catalog["systems"][self.selection["units"]]
        if self.selection["material"] not in sys_c["materials"]:
            self.selection["material"] = sys_c["material_labels"][0]
        if self.selection["section"] not in sys_c["sections"]:
            alt = self.catalog["section_equiv"].get(self.selection["section"])
            self.selection["section"] = (
                alt if alt in sys_c["sections"]
                else sys_c["section_labels"][0])
        self._populate_material_combo()
        self._populate_section_combo()
        self._rebuild_model()

    def _reset_view(self):
        self.viewer.reset_view()

    def _zoom_in(self):
        self.viewer.zoom = min(6.0, self.viewer.zoom * 1.15)
        self.viewer.refresh()

    def _zoom_out(self):
        self.viewer.zoom = max(0.25, self.viewer.zoom / 1.15)
        self.viewer.refresh()

    def _on_viewer_selection(self, info):
        node = info.get("node")
        if node is not None:
            idx = self.panel_loads.node_combo.findData(node)
            if idx >= 0:
                self.panel_loads.node_combo.setCurrentIndex(idx)

    def _on_case_selected(self, case):
        self.active_case = case
        self.viewer.set_active_case(case)
        self._set_status(f"Case selected: LC{case['id']} {case['name']}")

    def _on_combo_selected(self, combo):
        merged = {"id": -1, "name": combo["name"], "category": "",
                  "loads": []}
        for cat, factor in combo["factors"].items():
            for case in self.load_cases_json:
                if case["category"] == cat:
                    for l in case.get("loads", []):
                        scaled = dict(l)
                        if "magnitude" in scaled:
                            scaled["magnitude"] = scaled["magnitude"] * factor
                        if "fx" in scaled:
                            scaled["fx"] *= factor
                            scaled["fy"] *= factor
                            scaled["fz"] *= factor
                        merged["loads"].append(scaled)
        self.active_case = merged
        self.viewer.set_active_case(merged)
        self._set_status(f"Combination shown: {combo['name']}")

    def _run_solve(self):
        if not self.current_model:
            QMessageBox.warning(self, APP_NAME, "No model loaded.")
            return

        hand_loads = self.panel_loads.get_loads()
        include_sw = self.panel_loads.include_self_weight()

        effective = [dict(l) for l in hand_loads]
        if self.active_case is not None and self.active_case.get("id") not in (-1, 1):
            for l in self.active_case.get("loads", []):
                if l.get("type") == "nodal":
                    effective.append({
                        "node": l["node_id"],
                        "fx": l["fx"], "fy": l["fy"], "fz": l["fz"],
                        "mx": 0.0, "my": 0.0, "mz": 0.0,
                    })

        if self.active_case is not None and self.active_case.get("id") == 1:
            include_sw = True

        if not effective and not include_sw:
            self.panel_results.show_error(
                "Nothing to solve: no hand-entered loads, no nodal loads "
                "in the selected case, and self-weight is off.")
            self.panel_tabs.setCurrentWidget(self.panel_results)
            return

        self._set_status("Solving...")
        QApplication.processEvents()

        try:
            result = self.solver.solve(
                self.current_model, effective, include_self_weight=include_sw)
        except Exception as e:
            self.panel_results.show_error(str(e))
            self.panel_tabs.setCurrentWidget(self.panel_results)
            self._set_status("Solve failed.")
            return

        self.viewer.set_result(result)
        self.viewer.set_view_state(show_deformed=True)
        self.act_toggle_deformed.setChecked(True)

        msg = (f"Analysis complete. {len(effective)} nodal load(s)"
               + (" + self-weight" if include_sw else "")
               + ", 36 active DOF.")
        if self.active_case and any(
                l.get("type") in ("udl", "point")
                for l in self.active_case.get("loads", [])):
            msg += (" NOTE: member distributed/point loads of this case were "
                    "drawn but NOT solved.")

        self.panel_results.show_result(result, self.current_model, message=msg)
        self.panel_tabs.setCurrentWidget(self.panel_results)

        u = result["max_util"]
        colour = "#ef5350" if u > 1 else ("#f5a623" if u > 0.7 else "#3ecf8e")
        self.status_result.setText(
            f'<span style="color:{colour};font-weight:700;">'
            f'Solved - max util {u:.2f}</span>')
        self._set_status("Solve complete.")

    def _write_report(self):
        if not self.validation_json:
            QMessageBox.information(self, APP_NAME,
                "Validation not built yet -- reload the catalog first.")
            return
        report = REV4.LoadValidationReport()
        report.case_summaries = self.validation_json["case_summaries"]
        report.combination_summaries = [
            {"name": c["name"], "design_method": c["design_method"],
             "factors": c["factors"], "n_loads": c["n_loads"]}
            for c in self.combinations_json
        ]
        report.diaphragm_summary = self.diaphragm_json
        report.temperature_summary = self.validation_json["temperature_summary"]
        path = os.path.join(HERE, "cube_rev3_verification_report.txt")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(report.to_text())
            self._set_status(f"Verification report written: {os.path.basename(path)}")
        except OSError as e:
            QMessageBox.critical(self, APP_NAME, f"Could not write report:\n\n{e}")

    def _run_tests(self):
        self._set_status("Running load-framework tests...")
        QApplication.processEvents()
        try:
            rc = REV4.run_load_tests(verbose=False)
            if rc == 0:
                self._set_status("Tests finished -- all passed.")
            else:
                self._set_status("Tests finished -- one or more FAILED (see terminal).")
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Tests failed to run:\n\n{e}")

    def _show_about(self):
        QMessageBox.information(self, "About",
            f"<b>{APP_NAME} v{APP_VERSION}</b><br><br>"
            f"Native PyQt6 desktop application. No HTML, no JavaScript.<br><br>"
            f"Excel-driven catalog (units, materials, W-shapes) plus the "
            f"Rev 3 load framework: 9 load cases, 18 NSCP LRFD + ASD "
            f"combinations, roof diaphragm definition, real temperature-strain "
            f"load case.<br><br>"
            f"The FE solver is a NumPy port of the browser version, verified "
            f"against the closed-form cantilever deflection PL^3 / (3EI).")

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------
    def _set_status(self, text):
        self.status_left.setText(text)


# =============================================================================
# SELF-TEST  --  run with "--selftest" to verify the solver port
# =============================================================================

def _run_selftest():
    print("=" * 78)
    print("REV5 NATIVE -- FEASolver self-test")
    print("=" * 78)
    print()
    print("Cantilever, tip point load.  Compare against PL^3 / (3EI).")
    print()
    result = FEASolver.self_test()
    print(f"  Expected tip deflection : {result['expected']:.6e} m")
    print(f"  Solver tip deflection   : {result['actual']:.6e} m")
    print(f"  Relative error          : {result['rel_err']:.2e}")
    print()
    if result["passed"]:
        print("  PASS -- the NumPy port agrees with the closed-form solution.")
    else:
        print("  FAIL -- the port disagrees.")
    print()
    print("=" * 78)
    return 0 if result["passed"] else 1


# =============================================================================
# MAIN
# =============================================================================

def main(argv=None):
    app = QApplication(sys.argv if argv is None else [sys.argv[0]] + list(argv))
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)

    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sys.exit(_run_selftest())
    main()


# ---- END OF STAGE 5 ----