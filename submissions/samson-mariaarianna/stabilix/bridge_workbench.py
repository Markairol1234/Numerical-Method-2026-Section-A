"""Sydney Harbour Bridge Workbench — standalone main window (Phases 1–2).

Phase 1: window construction, layout, sizing and embedding of the existing
GeometryViewer.  Phase 2: Node and Member tables and synchronized
selection (explorer <-> tables <-> 3D highlight <-> selection properties).
GEOMETRY ONLY — NOT ANALYSIS READY.

* Ribbon (File, Model, View, Select, Display, Analysis, Results, Help) and
  a workflow bar below it.  Unavailable commands are disabled with a reason.
* Centre: the existing bridge_viewer.GeometryViewer canvas (the only OpenGL
  canvas in the window), taken out of its host window and embedded here.
  Camera, rotate / zoom / pan and keys R, N, M behave as in the viewer.
* Left: collapsible Model Explorer with a Selection panel.  Right: Node
  Table (319 rows) and Member Table (852 rows) in a vertical splitter.
  One object (node or member) is selected at a time; selecting it anywhere
  updates the others.  3D highlight changes line colours / one marker only
  (no geometry rebuild).  No mouse picking in the 3D view.
  Bottom: collapsible Diagnostics.  Status bar with model information.

Does not import rev03_dashboard_v27, the REV03 solver, the professor's
solver or the adapter.  Assigns no engineering properties.

Launch:  python bridge_workbench.py            (--auto-close N for checks)
Benchmark Model Mode (2026-11-06):
         python bridge_workbench.py --benchmark benchmarks/synthetic/bm02_cantilever.geometry.json
         opens a synthetic `bridge-geometry/1` model instead of the bridge, labelled
         SYNTHETIC BENCHMARK MODEL — NOT THE SYDNEY HARBOUR BRIDGE everywhere; bridge-only
         commands are disabled.  Return to the bridge by closing it and starting normally.
Revised Bridge Mode (2026-11-07):
         python bridge_workbench.py --revised geometry_revisions/sydney_harbour_bridge_R1.geometry.json
         opens ONLY an approved conceptual revised bridge geometry (exact file SHA-256 and geometry
         digest, workbench_results_file.APPROVED_REVISIONS) with its support locations, labelled
         CONCEPTUAL REVISED BRIDGE MODEL (R1) — NOT VERIFIED AS-BUILT — NOT NSCP 2015 COMPLIANCE;
         bridge-only commands are disabled.  Its BRIDGE_REVISED results files can be loaded.
"""
from __future__ import annotations

import argparse
import csv
import sys
import time

import numpy as np

sys.dont_write_bytecode = True

from PyQt6.QtCore import QSize, Qt, QTimer  # noqa: E402
from PyQt6.QtGui import QColor, QFont  # noqa: E402
from PyQt6.QtWidgets import (QApplication, QComboBox, QDockWidget, QFileDialog, QFrame,  # noqa: E402
                             QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                             QMessageBox, QPushButton, QSizePolicy, QSplitter, QTextBrowser, QToolButton,
                             QTreeWidget,
                             QTreeWidgetItem,
                             QTreeWidgetItemIterator, QVBoxLayout, QWidget)

import workbench_core as core  # noqa: E402
import workbench_tables as wt  # noqa: E402
import workbench_camera as wcam  # noqa: E402
from workbench_viewcube import ViewCubeGroup  # noqa: E402
from workbench_display import DisplayController, DisplayGroup  # noqa: E402
from workbench_inspect import ModelInspector  # noqa: E402
import workbench_source_audit as audit  # noqa: E402
import workbench_readiness as readiness  # noqa: E402
import workbench_definitions as defs  # noqa: E402
import workbench_export as wexp  # noqa: E402
import workbench_results as wres  # noqa: E402
import workbench_results_view as wrv  # noqa: E402
import workbench_results_file as wrf  # noqa: E402
import workbench_results_file_view as wrfv  # noqa: E402
import workbench_geometry_digest as gd  # noqa: E402
import workbench_deformed as wdef  # noqa: E402
import workbench_reactions as wrx  # noqa: E402
from workbench_ribbon import Command, Ribbon, WorkflowBar  # noqa: E402

APP_TITLE = "Sydney Harbour Bridge Workbench — GEOMETRY ONLY / NOT ANALYSIS READY"
SYNTHETIC = core.SYNTHETIC_WARNING   # "SYNTHETIC BENCHMARK MODEL — NOT THE SYDNEY HARBOUR BRIDGE"
# Commands that only make sense for the bridge source; disabled in Benchmark Model Mode.
BRIDGE_ONLY_COMMANDS = {
    "File/Reload Data": "re-reads the bridge source folder",
    "Model/Data Integrity": "includes the bridge Source Audit (re-reads the bridge CSV files)",
    "Model/Model Readiness": "assesses the bridge's readiness and runs the Source Audit",
    "Model/Definition Manager": "inventory of the bridge's definitions",
    "Help/Data & Limits": "describes the bridge source data and its limits",
}
BENCHMARK_DISABLED_PREFIX = "Unavailable in Benchmark Model Mode (synthetic geometry) — "


def benchmark_title(name: str) -> str:
    return f"{SYNTHETIC} — {name} — Benchmark Model Mode"


REVISED_DISABLED_PREFIX = "Unavailable in Revised Bridge Mode (approved conceptual revised geometry) — "


def revised_label(revision: str) -> str:
    return wrf.APPROVED_REVISIONS[revision].label


def revised_title(revision: str) -> str:
    return f"Sydney Harbour Bridge Workbench — {revised_label(revision)} — Revised Bridge Mode"
STATUS = core.STATUS_BANNER          # "GEOMETRY ONLY — NOT ANALYSIS READY"

# Temporary (2026-11-05): Results > Demo loads synthetic displacements so the results UI
# can be inspected before any solver output exists.  To remove: set False (or delete the
# Demo group in _build_top), then delete workbench_demo_results.py and
# tests/test_workbench_demo_results.py.  Nothing else depends on it.
DEMO_ENABLED = True

# Colours and stylesheet: workbench_theme (Phase 2.3, Light Steel Blue).
from workbench_theme import (ACCENT, ACCENT_HOVER, ACCENT_SOFT, ALERT, BORDER,  # noqa: E402,F401
                             MUTED, PANEL, STEEL, STYLE, TEXT, WARN, WORKSPACE)
import workbench_theme as theme  # noqa: E402


# ---------------------------------------------------------------- reload guard (Phase 3.9 fix)
# The 3D view, display controller and ID-to-index maps are built once from the
# model loaded at start-up.  File > Reload Data may therefore only replace the
# session's model with an EQUIVALENT one.  Equivalent means every field of the
# importer's GeometryModel is equal: nodes (IDs, x/y/z, geometry status), members
# (IDs, endpoints, group, section/material text, length), support locations and
# restraint text, metadata, conventions, validation record, visual-context line
# count, importer issues, summary, status and source folder.  Only the raw file
# hashes are ignored: bytes can change (e.g. line endings) while every loaded
# value stays the same.  Comparison is exact; any value change is a difference.
_RELOAD_IGNORED_FIELDS = ("source_hashes_before", "source_hashes_after")
_RELOAD_FIELD_LABELS = {
    "support_locations": "support locations or restraint text changed",
    "metadata": "model metadata changed",
    "conventions": "units / axis conventions changed",
    "source_validation": "source validation record changed",
    "visual_context_line_count": "visual-context line count changed",
    "status": "importer status changed",
    "source_dir": "source folder changed",
}
_RELOAD_DERIVED_FIELDS = {"issues": "importer check messages changed",
                          "summary": "importer summary changed"}


def _model_fields(data) -> dict:
    import dataclasses
    fields = dataclasses.asdict(data.model)
    for name in _RELOAD_IGNORED_FIELDS:
        fields.pop(name, None)
    return fields


def _id_list(ids) -> str:
    ids = sorted(ids)
    head = ", ".join(str(i) for i in ids[:5])
    return head + (f" … ({len(ids)} in total)" if len(ids) > 5 else "")


def reload_differences(current, candidate) -> list:
    """Plain-language differences between the session's model and a freshly
    read one; an empty list means they are equivalent (see the comment above).
    Messages and summary derived from the records are listed only when they are
    the only difference.  Any unexplained difference is still reported."""
    a, b = _model_fields(current), _model_fields(candidate)
    if a == b:
        return []
    out = []
    for kind, old, new in (("nodes", a["nodes"], b["nodes"]), ("members", a["members"], b["members"])):
        added, removed = set(new) - set(old), set(old) - set(new)
        if added:
            out.append(f"{kind} added: {_id_list(added)}")
        if removed:
            out.append(f"{kind} removed: {_id_list(removed)}")
        common = set(old) & set(new)
        if kind == "nodes":
            checks = (("node coordinates changed", ("x", "y", "z")),
                      ("node geometry status changed", ("geometry_status",)))
        else:
            checks = (("member connectivity changed", ("start_node", "end_node")),
                      ("member group changed", ("group",)),
                      ("member section / material text changed", ("section_id", "material_id")))
            # lengths follow from coordinates / connectivity; any other length
            # difference is still caught by the full comparison above
        for label, keys in checks:
            ids = [i for i in common if any(old[i][k] != new[i][k] for k in keys)]
            if ids:
                out.append(f"{label}: {_id_list(ids)}")
    out += [label for key, label in _RELOAD_FIELD_LABELS.items() if a.get(key) != b.get(key)]
    if not out:
        out = [label for key, label in _RELOAD_DERIVED_FIELDS.items() if a.get(key) != b.get(key)]
    return out or ["other loaded-model values changed"]


# ---------------------------------------------------------------- start-up errors (Phase 4.1)
# Only failures of reading the source data are explained to the user; any other
# exception raised while building the window propagates unchanged.
SOURCE_READ_ERRORS = (core.SourceDataError, OSError, UnicodeDecodeError, csv.Error)


class StartupSourceError(Exception):
    """The bridge source data could not be read at start-up."""

    def __init__(self, cause, benchmark_path=None, revised_path=None):
        self.cause = cause
        self.benchmark_path = benchmark_path
        self.revised_path = revised_path
        self.folder = getattr(cause, "folder", None) or str(benchmark_path or revised_path or core.BRIDGE_DIR)
        if isinstance(cause, core.SourceDataError):
            self.problems = cause.problems
        elif isinstance(cause, UnicodeDecodeError):
            self.problems = [f"a source file is not readable UTF-8 text ({cause})"]
        elif isinstance(cause, OSError) and cause.filename:
            self.problems = [f"{cause.strerror or type(cause).__name__}: {cause.filename}"]
        else:
            self.problems = [str(cause) or type(cause).__name__]
        super().__init__(f"{self.folder}: " + "; ".join(self.problems))

    def user_text(self) -> str:
        if self.revised_path is not None:
            return "\n".join([
                "The revised bridge geometry was not accepted, so the workbench did not start and no "
                "model was loaded.", "", f"Geometry file: {self.folder}", "", "Problem:",
                *[f"• {p}" for p in self.problems], "",
                "--revised opens only an approved conceptual revised bridge geometry, identified by "
                "its exact file SHA-256 and geometry digest. Nothing was changed.", "",
                "This is a file-identity problem; it is not a structural or analysis result."])
        if self.benchmark_path is not None:
            return "\n".join([
                "The benchmark geometry file could not be read, so the workbench did not start and "
                "no model was loaded.", "", f"Geometry file: {self.folder}", "", "Problem:",
                *[f"• {p}" for p in self.problems], "",
                "The file must be a bridge-geometry/1 JSON file (frame BRIDGE_ZUP, metres). Nothing "
                "was changed.", "", "This is a file-reading problem; it is not a structural or "
                "analysis result."])
        return "\n".join([
            "The bridge source data could not be read, so the workbench did not start and no "
            "model was loaded.", "",
            f"Source folder: {self.folder}", "", "Problem:",
            *[f"• {p}" for p in self.problems], "",
            "Check that the folder exists and contains readable nodes.csv and members.csv, then "
            "start the workbench again. Nothing was changed.", "",
            "This is a file-reading problem; it is not a structural or analysis result."])


def startup_error_box(err: StartupSourceError) -> QMessageBox:
    import traceback
    box = QMessageBox(QMessageBox.Icon.Critical, "Workbench could not start", err.user_text(),
                      QMessageBox.StandardButton.Ok)
    box.setDetailedText("".join(traceback.format_exception(err.cause)))   # for troubleshooting
    theme.apply_title_bar(int(box.winId()))
    return box


class BridgeWorkbench(QMainWindow):
    def __init__(self, geometry_path=None, revised_path=None):
        # Phase 4.1: read the data before any window exists, so a failure leaves
        # no partially built window; only source-reading failures are converted.
        # geometry_path (2026-11-06): Benchmark Model Mode with a synthetic geometry file.
        # revised_path (2026-11-07): Revised Bridge Mode with an APPROVED revision file only.
        if geometry_path is not None and revised_path is not None:
            raise ValueError("--benchmark and --revised cannot be combined")
        try:
            if revised_path is not None:
                data = core.load_revised_geometry(revised_path)
            elif geometry_path is not None:
                data = core.load_geometry_file(geometry_path)
            else:
                data = core.load_bridge()                 # read-only import
        except SOURCE_READ_ERRORS as exc:
            raise StartupSourceError(exc, geometry_path, revised_path) from exc
        super().__init__()
        self.benchmark = bool(data.synthetic)
        self.revised = data.revision is not None
        self.setWindowTitle(benchmark_title(data.metadata.get("name", "benchmark")) if self.benchmark
                            else revised_title(data.revision) if self.revised else APP_TITLE)
        self.setMinimumSize(1100, 680)
        self.setStyleSheet(STYLE)
        self.data = data
        self.inspector = ModelInspector.from_bridge(self.data)   # Phase 3.3, read-only
        self.integrity_dialog = None
        self.source_audit = None                          # Phase 3.4 (last AuditResult)
        self.audit_source_dir = None                      # None -> folder recorded by the importer
        self.readiness_dialog = None                      # Phase 3.5
        self.definitions_dialog = None                    # Phase 3.6
        self.definitions = None
        self.readiness = None
        self.selection = None                             # ("node"|"member", id) or None
        self._syncing = False                             # re-entrancy guard
        self._reload_item = None                          # Phase 3.9: refused-reload notice
        self.disp_result = None                           # accepted DisplacementResult or None
        self.file_result = None                           # accepted analysis results file or None
        self._disp_items = {}                             # node -> displacement-table item
        self._disp_diag_items = []                        # Diagnostics rows about results
        self._build_viewer()
        self._build_top()
        self._build_docks()
        self._build_status_bar()
        if self.benchmark:
            self._apply_benchmark_mode()
        if self.revised:
            self._apply_revised_mode()
        self._update_view_ui()
        self.workflow.buttons["Geometry"].setChecked(True)
        self.title_bar_result = {}
        self.window_title_results = {}                    # Phase 3.7: secondary windows
        QApplication.instance().styleHints().colorSchemeChanged.connect(
            self._on_color_scheme_changed)

    # ------------------------------------------------------------ viewer
    def _build_viewer(self):
        from bridge_viewer.viewer import GeometryViewer
        self.viewer = GeometryViewer(self.data.scene, size=(1000, 650), show=False)
        v = self.viewer
        native = v.canvas.native
        v.window.takeCentralWidget()                      # host window keeps no canvas
        for t in v._overlay:                              # in-canvas title/status/legend/help
            t.visible = False                             # replaced by Qt widgets below
        # Keys: R / N / M exactly as in the viewer; L toggles the Qt legend
        # (the viewer's L would re-show its hidden in-canvas legend).
        v.canvas.events.key_press.disconnect(v._on_key)
        v.canvas.events.key_press.connect(self._on_canvas_key)

        center = QWidget()
        lay = QVBoxLayout(center)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # One line, so the viewport keeps its height; the full warning is in
        # Diagnostics, Model Info and the status badge.
        self.viewport_header = QLabel(
            f"SYDNEY HARBOUR BRIDGE — 3D GEOMETRY   ·   {STATUS}   ·   materials, sections, "
            f"restraints and loads not assigned")
        self.viewport_header.setObjectName("viewportHeader")
        self.viewport_header.setToolTip(core.NOT_VERIFIED)
        # Phase 2.2: the one-line header was longer than the viewport and was
        # clipped.  It now wraps (height follows the width), and the Ignored
        # horizontal policy keeps it from forcing a large minimum width.
        self.viewport_header.setWordWrap(True)
        self.viewport_header.setSizePolicy(QSizePolicy.Policy.Ignored,
                                           QSizePolicy.Policy.Minimum)
        lay.addWidget(self.viewport_header)
        lay.addWidget(self._build_deformed_bar())         # 2026-11-07: hidden until shown
        lay.addWidget(self._build_reactions_bar())        # 2026-11-07: hidden until shown
        lay.addWidget(native, 1)
        self.legend = QLabel(self._legend_html(()))
        self.legend.setObjectName("legend")
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        self.legend.setWordWrap(True)
        lay.addWidget(self.legend)
        self.help = QLabel("3D: left-drag rotate  ·  wheel / right-drag zoom  ·  Shift + "
                           "left-drag pan  ·  R reset view (View tab: Fit / standard views)  ·  N node IDs  ·  M member IDs  ·  "
                           "L legend  ·  Esc clear selection")
        self.help.setObjectName("viewportHelp")
        self.help.setWordWrap(True)
        lay.addWidget(self.help)
        self.setCentralWidget(center)
        native.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # Selection display: member colours change in place; one marker visual
        # for the selected node / member end nodes.  Geometry is never rebuilt.
        from vispy import scene
        self._base_colors = self.data.scene.segment_colors().copy()
        self._dimmed = False
        self.sel_marker = scene.visuals.Markers(parent=v.view.scene)
        self.sel_marker.set_data(self.data.scene.positions[:1], size=1)
        self.sel_marker.set_gl_state(depth_test=False)
        self.sel_marker.order = 10                        # drawn after the deformed overlay (2026-11-07)
        self.sel_marker.visible = False
        self._member_index = {mid: k for k, mid in enumerate(self.data.scene.member_ids)}
        self._node_index = {nid: k for k, nid in enumerate(self.data.scene.node_ids)}
        # Phase 3.2: display-only visibility (member groups, axis triad)
        self.display = DisplayController(v, self.data.scene)

        # Initial framing (Phase 2.2).  The viewer's default zoom ignores the
        # viewport shape, so the bridge filled ~30 % of the width.  Same view
        # direction, fov and up axis; only the camera centre and zoom are fitted
        # to the actual canvas.  Refitted on resize until the user moves the
        # camera; R / Reset View return to the latest fitted framing.
        # Phase 3.1: the default orientation comes from the viewer's public
        # default_camera() (same values the viewer itself uses), not from its
        # private _camera_defaults.
        from bridge_viewer.scene_data import axis_triad, default_camera
        triad, _ = axis_triad(self.data.scene)
        self._frame_points = np.vstack([self.data.scene.positions, triad])
        self._viewer_camera = default_camera(self.data.scene)
        self.current_view = "default"                     # "default", a VIEWS key, or "custom"
        self._custom_orientation = None
        self._camera_touched = False
        v.canvas.events.mouse_press.connect(self._on_camera_touched)
        v.canvas.events.mouse_wheel.connect(self._on_camera_touched)
        v.canvas.events.resize.connect(self._on_canvas_resize)
        self._frame_pending = False
        self.frame_bridge()

    def _on_canvas_key(self, event):
        key = (event.key.name if event.key else "").upper()
        v = self.viewer
        if key == "R":
            self.reset_view()
        elif key == "N":
            v.node_labels.visible = not v.node_labels.visible
        elif key == "M":
            v.member_labels.visible = not v.member_labels.visible
        elif key == "L":
            self.toggle_legend()
        elif key == "ESCAPE":
            self.clear_selection()
        v.canvas.update()

    # ------------------------------------------------------------ ribbon
    def _build_top(self):
        st = self.style()
        U = None   # unavailable
        spec = {
            "File": [("Model", [Command("Reload Data", "SP_BrowserReload", self.reload_data,
                                        "Re-read the bridge files (read-only). If they changed "
                                        "since start-up the reload is refused and the loaded "
                                        "model is kept; restart to load them."),
                                Command("Model Info", "SP_FileDialogInfoView", self.show_model_info,
                                        "Source, coverage and classification")]),
                     ("Project", [Command("Save Project", "SP_DialogSaveButton", U,
                                          "no project file format exists yet"),
                                  Command("Report PDF", "SP_FileIcon", U,
                                          "no calculation report exists (geometry only)")]),
                     ("Export", [Command("Nodes CSV", "SP_DialogSaveButton",
                                         lambda: self.export_table_csv("nodes"),
                                         "Save the Node table as displayed (current row order; "
                                         "coordinates as shown, rounded to 3 decimals) to a CSV "
                                         "file, UTF-8 with BOM. Protected folders are refused."),
                                 Command("Members CSV", "SP_DialogSaveButton",
                                         lambda: self.export_table_csv("members"),
                                         "Save the Member table as displayed (current row order; "
                                         "values as shown) to a CSV file, UTF-8 with BOM. "
                                         "Protected folders are refused.")]),
                     ("Close", [Command("Exit", "SP_DialogCloseButton", self.close)])],
            "Model": [("Geometry", [Command("Summary", "SP_FileDialogDetailedView",
                                            self.show_geometry_summary),
                                    Command("Supports", "SP_DialogApplyButton",
                                            self.show_support_locations,
                                            "Support locations (restraints TBD)"),
                                    Command("Geometry Check", "SP_DialogYesButton",
                                            self.show_geometry_check,
                                            "Importer geometry/connectivity checks (not a "
                                            "structural validation)")]),
                      # Phase 3.7: read-only inspection tools in their own group (they were
                      # listed under "Geometry")
                      ("Inspection", [Command("Data Integrity", "SP_FileDialogContentsView",
                                              self.show_data_integrity,
                                              "Read-only data-integrity report (IDs, endpoint "
                                              "references, coordinates, zero length). Not a "
                                              "structural validation."),
                                      Command("Model Readiness", "SP_MessageBoxQuestion",
                                              self.show_model_readiness,
                                              "Read-only readiness assessment: what is verified, "
                                              "missing or unknown before analysis could be prepared"),
                                      Command("Definition Manager", "SP_FileDialogListView",
                                              self.show_definition_manager,
                                              "Model Definition Manager: read-only inventory of "
                                              "sections, materials, supports and loads (no "
                                              "assignments)")]),
                      ("Properties", [Command("Materials", "SP_DriveHDIcon", U,
                                              "sourced material data required"),
                                      Command("Sections", "SP_DirIcon", U,
                                              "sourced section properties required"),
                                      Command("Restraints", "SP_DialogNoButton", U,
                                              "support restraints are TBD"),
                                      Command("Releases", "SP_ArrowRight", U,
                                              "connection fixity not specified"),
                                      Command("Loads", "SP_ArrowDown", U,
                                              "sourced loads and design code required")])],
            "View": [("Camera", [Command("Fit View", "SP_TitleBarMaxButton", self.fit_view,
                                         "Fit the whole bridge in the viewport, keeping the "
                                         "current viewing direction"),
                                 Command("Reset View", "SP_BrowserReload", self.reset_view,
                                         "Default view: the original orientation (azimuth -60, "
                                         "elevation 22), fitted (key R)")]),
                     ("Standard Views", [Command(wcam.VIEWS[n]["label"], icon,
                                                 (lambda n=n: self.show_view(n)),
                                                 wcam.VIEWS[n]["tip"])
                                         for n, icon in (("isometric", "SP_DesktopIcon"),
                                                         ("front", "SP_ArrowUp"),
                                                         ("side", "SP_ArrowRight"),
                                                         ("top", "SP_ArrowDown"))]),
                     ("Panels", [Command("Explorer", "SP_FileDialogListView",
                                         lambda: self.toggle_dock("explorer"),
                                         "Show/hide the Model Explorer"),
                                 Command("Tables", "SP_FileDialogDetailedView",
                                         lambda: self.toggle_dock("tables"),
                                         "Show/hide the Node/Member table panels"),
                                 Command("Diagnostics", "SP_MessageBoxWarning",
                                         lambda: self.toggle_dock("diagnostics"),
                                         "Show/hide the Diagnostics panel")])],
            "Select": [("Explorer", [Command("Find", "SP_FileDialogContentsView", self.focus_filter,
                                             "Filter the Model Explorer"),
                                     Command("Clear Filter", "SP_DialogResetButton",
                                             self.clear_filter)]),
                       ("Selection", [Command("Clear Selection", "SP_DialogCancelButton",
                                              self.clear_selection,
                                              "Deselect the node / member (key Esc in 3D)")])],
            "Display": [("Labels", [Command("Node IDs", "SP_ArrowRight", self.toggle_node_ids,
                                            "Show/hide node IDs (key N)"),
                                    Command("Member IDs", "SP_ArrowRight", self.toggle_member_ids,
                                            "Show/hide member IDs (key M)"),
                                    Command("Legend", "SP_FileDialogInfoView", self.toggle_legend,
                                            "Show/hide the member-group legend (key L)")])],
            "Analysis": [("Scope", [Command("Analysis Scope", "SP_MessageBoxInformation",
                                            self.show_analysis_scope)]),
                         ("Run", [Command("Solve", "SP_MediaPlay", U,
                                          "geometry-only model; no verified solver integrated"),
                                  Command("Validate", "SP_DialogApplyButton", U,
                                          "structural validation needs sections, materials, "
                                          "restraints and loads"),
                                  Command("Load Cases", "SP_ArrowDown", U, "no loads defined"),
                                  Command("Combinations", "SP_FileDialogDetailedView", U,
                                          "design code factors not verified or applied")])],
            "Results": [("Status", [Command("Results Status", "SP_MessageBoxInformation",
                                            self.show_results_status)]),
                        ("Results", [Command("Displacements", "SP_ArrowUp", U, "no analysis"),
                                     Command("Reactions", "SP_ArrowDown", U, "no analysis"),
                                     Command("Member Forces", "SP_ArrowRight", U, "no analysis"),
                                     Command("Deformed Shape", "SP_TitleBarNormalButton", U,
                                             "no analysis"),
                                     Command("Design Checks", "SP_DialogYesButton", U,
                                             "no analysis and no design code checks")]),
                        ("Analysis Results", [
                            Command("Load Analysis Results", "SP_DialogOpenButton",
                                    self.load_analysis_results_dialog,
                                    "Open a bridge-analysis-results/2 file written by the "
                                    "command-line runner. The whole file is checked first; only "
                                    "ACCEPTED results matching the loaded geometry are shown. "
                                    "The solver is never run from the workbench."),
                            Command("Clear Analysis Results", "SP_DialogResetButton",
                                    self.clear_displacement_results,
                                    "Remove the displayed results (analysis file or demo)")])],
            "Help": [("Help", [Command("Controls", "SP_DialogHelpButton", self.show_controls),
                               Command("Data & Limits", "SP_MessageBoxWarning",
                                       self.show_model_info),
                               Command("About", "SP_MessageBoxInformation", self.show_about)])],
        }
        if DEMO_ENABLED:                                  # temporary, see DEMO_ENABLED
            spec["Results"].append(
                ("Demo", [Command("Load Demo Displacements", "SP_FileDialogDetailedView",
                                  self.load_demo_displacements,
                                  f"{wres.DEMO_LABEL}. Load synthetic nodal displacements generated "
                                  "by the dashboard, to inspect the results interface. Not solver "
                                  "output; model definitions are not changed."),
                          Command("Clear Results", "SP_DialogResetButton",
                                  self.clear_displacement_results,
                                  "Remove the displayed displacement results")]))
        self.ribbon = Ribbon(spec, st)
        # Displacements v1: disabled (with its reason) until an accepted result is loaded
        disp_btn = self.ribbon.buttons["Results/Displacements"]
        self._disp_unavailable_tip = disp_btn.toolTip()
        disp_btn.clicked.connect(lambda _=False: self.show_displacement_results())
        # 2026-11-07: Deformed Shape stays disabled (with its reason) until an accepted
        # BRIDGE_REVISED results file is loaded in Revised Bridge Mode
        def_btn = self.ribbon.buttons["Results/Deformed Shape"]
        self._deformed_unavailable_tip = def_btn.toolTip()
        def_btn.clicked.connect(lambda _=False: self.toggle_deformed_shape())
        # 2026-11-07: Reactions, same rule (accepted BRIDGE_REVISED file in Revised Bridge Mode)
        rx_btn = self.ribbon.buttons["Results/Reactions"]
        self._reactions_unavailable_tip = rx_btn.toolTip()
        rx_btn.clicked.connect(lambda _=False: self.toggle_reactions())
        # Phase 3.1A: 3 x 3 view-cube grid after Camera and Standard Views
        self.view_cube = ViewCubeGroup(self.show_view)
        self.ribbon.insert_group("View", self.view_cube, 2)
        # The Phase 3.1 Qt arrow / maximise glyphs were near-invisible on the
        # white ribbon; the labelled view buttons now use the same cube artwork.
        from workbench_viewcube import cube_icon, fit_icon
        for name in ("isometric", "front", "side", "top"):
            self.ribbon.buttons[f"View/{wcam.VIEWS[name]['label']}"].setIcon(cube_icon(name, 20))
        self.ribbon.buttons["View/Fit View"].setIcon(fit_icon(20))
        # Phase 3.2: Display group (member groups, axis triad, restore)
        self.display_group = DisplayGroup(
            core.legend_entries(self.data), self.set_group_visible, self.show_all_groups,
            self.set_triad_visible, self.restore_display, self.display.triad_available)
        self.ribbon.insert_group("View", self.display_group, 3)
        for label, b in (("Member Groups", self.display_group.groups_button),
                         ("Show Axis Triad", self.display_group.triad_button),
                         ("Restore Display", self.display_group.restore_button)):
            self.ribbon.buttons[f"View/{label}"] = b
        self.workflow = WorkflowBar(
            enabled={"Bridge Model": self.show_overview, "Geometry": self.show_geometry},
            reasons={"Sections": "sourced section properties required",
                     "Materials": "sourced material data required",
                     "Supports": "support restraints are TBD (locations shown in the explorer)",
                     "Loads": "sourced loads and design code required",
                     "Analysis": "no verified solver integrated; model incomplete",
                     "Results": "no analysis results exist"})
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(0)
        tl.addWidget(self.ribbon)
        tl.addWidget(self.workflow)
        self.setMenuWidget(top)

    # ------------------------------------------------------------ docks
    def _build_docks(self):
        feats = QDockWidget.DockWidgetFeature.DockWidgetClosable
        # Left: Model Explorer
        exp = QWidget()
        el = QVBoxLayout(exp)
        el.setContentsMargins(4, 4, 4, 4)
        self.tree_filter = QLineEdit()
        self.tree_filter.setPlaceholderText("Filter (e.g. HANGER, Node 204)")
        self.tree_filter.setClearButtonEnabled(True)
        self.tree_filter.textChanged.connect(self._filter_tree)
        el.addWidget(self.tree_filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        # Phase 3.7: the column grows with its longest label, so long labels can be
        # scrolled to horizontally rather than being cut off with no way to read them
        from PyQt6.QtWidgets import QHeaderView
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.props = QTextBrowser()                       # selection properties (read-only)
        self.props.setObjectName("selectionProps")
        self.props.setOpenLinks(False)
        self.props.anchorClicked.connect(self._on_props_link)    # Phase 3.3 links
        self.props.document().setDocumentMargin(6)
        props_box = QFrame()
        pl = QVBoxLayout(props_box)
        pl.setContentsMargins(0, 2, 0, 0)
        pl.setSpacing(0)
        ph = QWidget()
        ph.setObjectName("panelHeader")
        phl = QHBoxLayout(ph)
        phl.setContentsMargins(0, 0, 0, 0)
        pt = QLabel("SELECTION")
        pt.setObjectName("panelTitle")
        self.clear_sel_button = QToolButton()
        self.clear_sel_button.setObjectName("clearSelection")
        self.clear_sel_button.setText("Clear")
        self.clear_sel_button.setToolTip("Clear the selection (same as Select ▸ Clear Selection, "
                                         "or Esc in the 3D view)")
        self.clear_sel_button.clicked.connect(self.clear_selection)
        phl.addWidget(pt)
        phl.addStretch(1)
        phl.addWidget(self.clear_sel_button)
        pl.addWidget(ph)
        pl.addWidget(self.props, 1)
        self._show_props(None)
        self.explorer_split = QSplitter(Qt.Orientation.Vertical)
        self.explorer_split.setChildrenCollapsible(False)
        self.explorer_split.addWidget(self.tree)
        self.explorer_split.addWidget(props_box)
        self.explorer_split.setHandleWidth(7)
        self.explorer_split.setStretchFactor(0, 3)      # extra height goes mostly to the tree
        self.explorer_split.setStretchFactor(1, 2)
        props_box.setMinimumHeight(90)
        self.tree.setMinimumHeight(120)                  # explorer never squeezed away
        self.explorer_split.setSizes([278, 260])
        el.addWidget(self.explorer_split, 1)
        self._populate_tree()
        self.tree.itemSelectionChanged.connect(self._on_tree_selection)
        self.explorer_dock = QDockWidget("MODEL EXPLORER", self)
        self.explorer_dock.setObjectName("explorerDock")
        self.explorer_dock.setFeatures(feats)
        self.explorer_dock.setWidget(exp)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.explorer_dock)

        # Right: Node Table / Member Table in a vertical splitter
        self.tables_split = QSplitter(Qt.Orientation.Vertical)
        self.tables_split.setChildrenCollapsible(False)
        self.node_table = wt.make_table(wt.NODE_COLUMNS)
        self.member_table = wt.make_table(wt.MEMBER_COLUMNS)
        self.node_panel = self._table_panel("NODE TABLE", self.node_table, "node_count_label")
        self.member_panel = self._table_panel("MEMBER TABLE", self.member_table,
                                              "member_count_label")
        self._fill_tables()
        self.node_table.itemSelectionChanged.connect(
            lambda: self._on_table_selection("node", self.node_table))
        self.member_table.itemSelectionChanged.connect(
            lambda: self._on_table_selection("member", self.member_table))
        self.tables_split.addWidget(self.node_panel)
        self.tables_split.addWidget(self.member_panel)
        self.tables_split.setHandleWidth(7)
        self.tables_split.setSizes([300, 300])
        self.tables_dock = QDockWidget("TABLES", self)
        self.tables_dock.setObjectName("tablesDock")
        self.tables_dock.setFeatures(feats)
        self.tables_dock.setWidget(self.tables_split)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.tables_dock)

        # Right: RESULTS (displacements v1), tabbed with Tables; hidden until a result
        # is accepted.  The Tables splitter keeps its two panels.
        self.results_panel = wrfv.AnalysisResultsPanel()      # extends wrv.ResultsPanel
        self.disp_table = self.results_panel.table
        self.disp_table.itemSelectionChanged.connect(
            lambda: self._on_table_selection("node", self.disp_table, "disp_table"))
        self.results_dock = QDockWidget("RESULTS", self)
        self.results_dock.setObjectName("resultsDock")
        self.results_dock.setFeatures(feats)
        self.results_dock.setWidget(self.results_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.results_dock)
        self.tabifyDockWidget(self.tables_dock, self.results_dock)
        self.results_dock.hide()

        # Bottom: Diagnostics
        self.diagnostics = QListWidget()
        self.diagnostics.setObjectName("diagnosticsList")
        colours = {"STATUS": ALERT, "ERROR": ALERT, "WARNING": WARN, "INFO": MUTED}
        for sev, text in core.diagnostics(self.data):
            it = QListWidgetItem(f"[{sev}] {text}")
            it.setForeground(QColor(colours.get(sev, TEXT)))
            self._diag_row(it)                            # compact rows, full width
            self.diagnostics.addItem(it)
        self._integrity_item = QListWidgetItem("")
        self._diag_row(self._integrity_item)
        self.diagnostics.addItem(self._integrity_item)
        self._update_integrity_item()
        self.diag_dock = QDockWidget("DIAGNOSTICS", self)
        self.diag_dock.setObjectName("diagnosticsDock")
        self.diag_dock.setFeatures(feats)
        self.diag_dock.setWidget(self.diagnostics)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.diag_dock)

        # Phase 2.2: the bottom corners belong to the side docks, so Explorer
        # and Tables use the full height and Diagnostics sits under the viewport.
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.RightDockWidgetArea)
        self.explorer_dock.setMinimumWidth(220)
        self.tables_dock.setMinimumWidth(320)
        self.resizeDocks([self.explorer_dock, self.tables_dock],
                         [230, self.tables_dock_width()], Qt.Orientation.Horizontal)
        self.resizeDocks([self.diag_dock], [95], Qt.Orientation.Vertical)

    TABLES_MAX_SHARE = 0.38        # of the screen width; beyond this, scroll instead

    def tables_dock_width(self):
        """Width that shows all six Member-table columns, capped so the
        viewport stays the main area (horizontal scrolling is the fallback)."""
        need = wt.table_width_for(self.member_table, self._member_natural) + 8 + 4
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry().width() if screen else 1536
        return int(min(need, self.TABLES_MAX_SHARE * avail))

    def _diag_row(self, it):
        """Compact (18 px) diagnostics row whose width is its text width, so long
        rows scroll horizontally; full text also as tooltip (Phase 3.7: rows were
        given width 0 and cut off with no way to read them)."""
        width = self.diagnostics.fontMetrics().horizontalAdvance(it.text()) + 16
        it.setSizeHint(QSize(width, 18))
        it.setToolTip(it.text())

    def toggle_dock(self, name):
        dock = {"explorer": self.explorer_dock, "tables": self.tables_dock,
                "diagnostics": self.diag_dock}[name]
        # isHidden() reflects the widget's own state; isVisible() is False
        # whenever the window itself is not on screen (first version bug).
        dock.setVisible(dock.isHidden())

    def _table_panel(self, title, table, count_attr):
        f = QFrame()
        lay = QVBoxLayout(f)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)
        t = QLabel(title)                                 # first QLabel = panel title
        t.setObjectName("panelTitle")
        c = QLabel("")
        c.setObjectName("panelCount")
        setattr(self, count_attr, c)
        head = QWidget()
        head.setObjectName("panelHeader")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(t)
        hl.addStretch(1)
        hl.addWidget(c)
        lay.addWidget(head)
        lay.addWidget(table, 1)
        return f

    def _fill_tables(self):
        self._node_items = wt.fill_node_table(self.node_table, self.data)
        self._member_items = wt.fill_member_table(self.member_table, self.data)
        if not getattr(self, "_columns_sized", False):    # first fill only
            wt.initial_column_widths(self.node_table, numeric_columns={0, 1, 2, 3})
            self._member_natural = wt.initial_column_widths(self.member_table,
                                                            numeric_columns={0, 1, 2})
            self._columns_sized = True
        self.node_count_label.setText(f"{self.node_table.rowCount()} nodes")
        self.member_count_label.setText(f"{self.member_table.rowCount()} members")

    def _populate_tree(self):
        self.tree.clear()
        self._tree_items = {}                             # key -> first matching leaf

        def leaf(parent, label):
            it = QTreeWidgetItem(parent, [label])
            it.setToolTip(0, label)                       # full text even when clipped
            key = wt.label_key(label)
            if key is not None and wt.valid_key(self.data, key):
                it.setData(0, wt.ID_ROLE, key)
                self._tree_items.setdefault(key, it)
            return it

        for label, children in core.tree_spec(self.data):
            top = QTreeWidgetItem([label])
            top.setToolTip(0, label)
            for ch in children:
                if isinstance(ch, tuple):
                    g = QTreeWidgetItem(top, [ch[0]])
                    g.setToolTip(0, ch[0])
                    for name in ch[1]:
                        leaf(g, name)
                else:
                    leaf(top, ch)
            self.tree.addTopLevelItem(top)
        for i in (1, 2, 3, 4):
            self.tree.topLevelItem(i).setExpanded(True)

    # ------------------------------------------------------------ selection
    def _on_tree_selection(self):
        if self._syncing:
            return
        items = self.tree.selectedItems()
        key = items[0].data(0, wt.ID_ROLE) if items else None
        self.select(key, source="tree")

    def _on_table_selection(self, kind, table, source=None):
        if self._syncing:
            return
        oid = wt.row_id(table)
        self.select((kind, oid) if oid is not None else None, source=source or kind + "_table")

    def clear_selection(self):
        self.select(None, source="command")

    def select(self, key, source="api"):
        """Single entry point for selection.  Invalid keys clear the selection.
        The guard stops the widget updates below from calling back in."""
        if self._syncing:
            return False
        if isinstance(key, list):
            key = tuple(key)
        if key is not None and not wt.valid_key(self.data, key):
            key = None
        self._syncing = True
        try:
            self.selection = key
            self._sync_tree(key, source)
            self._sync_table(self.node_table, self._node_items,
                             key[1] if key and key[0] == "node" else None,
                             source == "node_table")
            self._sync_table(self.member_table, self._member_items,
                             key[1] if key and key[0] == "member" else None,
                             source == "member_table")
            if self._disp_items:                          # displacement results shown
                nid = key[1] if key and key[0] == "node" else None
                self._sync_table(self.disp_table, self._disp_items,
                                 nid if nid in self._disp_items else None, source == "disp_table")
            self._apply_highlight(key)
            self._show_props(key)
            self.statusBar().showMessage(
                f"Selected {key[0]} {key[1]}" if key else "Selection cleared", 3000)
        finally:
            self._syncing = False
        return key is not None

    _NO_RESULTS_HTML = (wt._sec("RESULTS") +
                        '<p class="note">No structural response results exist (geometry only).</p>')

    def _show_props(self, key):
        html = wt.describe_html(self.data, key, self._hidden_note(key), inspector=self.inspector)
        section = ""
        if key is not None and key[0] == "node":
            if self.disp_result is not None:
                section = wrv.panel_html(self.disp_result, key[1])
            elif self.file_result is not None:
                section = wrfv.panel_html(self.file_result, key[1])
        if section:                                       # replaces the "no results" note
            html = (html.replace(self._NO_RESULTS_HTML, section)
                    if self._NO_RESULTS_HTML in html else html + section)
        if self.benchmark:                                # every Selection-panel view is labelled
            html = (f'<p class="row"><span class="un">{wt._esc(SYNTHETIC)}</span></p>') + html
        elif self.revised:
            html = (f'<p class="row"><span class="un">{wt._esc(revised_label(self.data.revision))}'
                    f'</span></p>') + html
        self.props.setHtml(html)
        self.clear_sel_button.setEnabled(key is not None)

    def _on_props_link(self, url):
        """Connected-member / endpoint links in the Selection panel select that
        object through the normal workflow (display settings are not changed)."""
        kind, _, oid = url.toString().partition(":")
        if kind in ("node", "member") and oid.isdigit():
            self.select((kind, int(oid)), source="panel")

    def _hidden_note(self, key):
        """Text for the Selection panel when the selected object is hidden."""
        if key is None or not self.display.hidden:
            return None
        if key[0] == "member":
            k = self._member_index[key[1]]
            if not self.display.member_visible(k):
                return (f"Hidden in the 3D view: group {self.data.scene.member_groups[k]} is "
                        f"hidden (Member Group Visibility). Source data unchanged.")
        else:
            if not self.display.node_visible(self._node_index[key[1]]):
                return ("Hidden in the 3D view: all of its members are in hidden groups "
                        "(Member Group Visibility). Source data unchanged.")
        return None

    def _key_visible(self, key):
        if key is None:
            return False
        if key[0] == "member":
            return self.display.member_visible(self._member_index[key[1]])
        return self.display.node_visible(self._node_index[key[1]])

    def _sync_tree(self, key, source):
        if source == "tree" and key is not None:
            return
        it = self._tree_items.get(key) if key else None
        if it is not None and not it.isHidden():
            self.tree.setCurrentItem(it)
            self.tree.scrollToItem(it)
        elif source != "tree":
            self.tree.clearSelection()

    @staticmethod
    def _sync_table(table, items, oid, is_source):
        if is_source:
            return
        if oid is None:
            table.clearSelection()
            return
        it = items[oid]
        table.selectRow(table.row(it))                    # current row after any sorting
        table.scrollToItem(it)

    def _apply_highlight(self, key, force=False):
        """3D selection display.  A selected object that is hidden by a display
        setting is not drawn (no magenta segment, no dimming, no marker); the
        selection itself is kept.  force=True redraws the lines after a
        visibility change."""
        v = self.viewer
        draw = key if self._key_visible(key) else None
        if draw and draw[0] == "member":
            k = self._member_index[draw[1]]
            self.display.render_lines(wt.member_highlight_colors(self._line_colors(), k))
            self._dimmed = True
            a, b = self.data.scene.member_nodes[k]
            pos = self.data.scene.positions[[self._node_index[a], self._node_index[b]]]
            self.sel_marker.set_data(pos, size=9, face_color=wt.HIGHLIGHT,
                                     edge_color=(0, 0, 0, 1), edge_width=1)
            self.sel_marker.visible = True
        else:
            if self._dimmed or force:                     # restore colours once
                self.display.render_lines(self._line_colors())
                self._dimmed = False
            if draw:
                pos = self.data.scene.positions[[self._node_index[draw[1]]]]
                self.sel_marker.set_data(pos, size=16, face_color=wt.HIGHLIGHT,
                                         edge_color=(0, 0, 0, 1), edge_width=1.5)
                self.sel_marker.visible = True
            else:
                self.sel_marker.visible = False
        v.canvas.update()

    def _filter_tree(self, text):
        text = text.strip().lower()
        items, it = [], QTreeWidgetItemIterator(self.tree)
        while it.value():
            items.append(it.value())
            it += 1

        def match(item):
            return (not text or text in item.text(0).lower()
                    or any(match(item.child(k)) for k in range(item.childCount())))

        for item in items:
            p, parent_hit = item.parent(), False
            while p is not None:
                parent_hit |= bool(text) and text in p.text(0).lower()
                p = p.parent()
            item.setHidden(not (match(item) or parent_hit))
            if text and match(item) and item.childCount():
                item.setExpanded(True)

    # ------------------------------------------------------------ status bar
    def _build_status_bar(self):
        sb = self.statusBar()
        lo, hi = self.data.bounds
        self.status_model = QLabel(f"{self.data.metadata.get('name', 'Sydney Harbour Bridge')}")
        self.status_counts = QLabel(f"{self.data.nodes} nodes  ·  {self.data.members} members  ·  "
                                    f"{len(self.data.groups)} groups")
        self.status_extent = QLabel(f"X {lo[0]:.1f}–{hi[0]:.1f}  Y {lo[1]:.1f}–{hi[1]:.1f}  "
                                    f"Z {lo[2]:.1f}–{hi[2]:.1f} m")
        self.status_units = QLabel("Units: m (length only)")
        self.status_view = QLabel("")
        self.status_view.setObjectName("statusView")
        self.status_badge = QLabel(STATUS)
        self.status_badge.setObjectName("statusBadge")
        for w in (self.status_model, self.status_counts, self.status_extent, self.status_units,
                  self.status_view):
            sb.addWidget(w)
        sb.addPermanentWidget(self.status_badge)

    # ------------------------------------------------------------ commands
    def _notify(self, title, text):
        box = QMessageBox(QMessageBox.Icon.Information, title, text,
                          QMessageBox.StandardButton.Ok, self)
        self._theme_window(box)
        box.exec()

    def _theme_window(self, window):
        """Phase 3.7: give a secondary window the same navy native caption as
        the main window (they had the system's dark default)."""
        result = theme.apply_title_bar(int(window.winId()))
        self.window_title_results[window.objectName() or window.windowTitle()] = result
        return result

    def _benchmark_refused(self, label):
        """Bridge-only command called in Benchmark Model Mode or Revised Bridge Mode:
        explain and do nothing."""
        if self.revised:
            self._notify("Unavailable in Revised Bridge Mode",
                         f"{revised_label(self.data.revision)}\n\n{label} "
                         f"{BRIDGE_ONLY_COMMANDS.get(label, '')} and is disabled for the approved "
                         "conceptual revised geometry, which is read from its geometry file, not from "
                         "the original bridge CSV files. Close this window and start the workbench "
                         "normally to return to the original bridge source.")
            return True
        if not self.benchmark:
            return False
        self._notify("Unavailable in Benchmark Model Mode",
                     f"{SYNTHETIC}\n\n{label} {BRIDGE_ONLY_COMMANDS.get(label, '')} and is disabled "
                     "for synthetic benchmark geometry. Close this window and start the workbench "
                     "normally to return to the bridge.")
        return True

    def reload_data(self):
        if self._benchmark_refused("File/Reload Data"):
            return None
        """Re-read the bridge files.  Phase 3.9 fix: atomic.  The freshly read
        model is committed only when it is equivalent to the session's model
        (reload_differences); otherwise the reload is refused before anything in
        the session is changed, because the 3D view and its ID-to-index maps
        cannot represent a different model.  Returns True when applied."""
        try:
            candidate = core.load_bridge()
        except Exception as exc:  # noqa: BLE001 - a failed read must not alter or crash the session
            self._refuse_reload([f"the source files could not be read ({exc})"], readable=False)
            return False
        differences = reload_differences(self.data, candidate)
        if differences:
            self._refuse_reload(differences)
            return False
        self.clear_selection()
        self.data = candidate
        if self._reload_item is not None:                 # an earlier refusal no longer applies
            self.diagnostics.takeItem(self.diagnostics.row(self._reload_item))
            self._reload_item = None
        self.inspector = ModelInspector.from_bridge(self.data)   # rebuild derived data
        self._update_integrity_item()
        if self.integrity_dialog is not None:
            self._fill_integrity_dialog()
        self._populate_tree()
        self._filter_tree(self.tree_filter.text())        # Phase 3.8 fix F2: keep the filter
        self._fill_tables()
        self.statusBar().showMessage("Bridge files re-read (geometry unchanged in the viewer).", 4000)
        return True

    def _refuse_reload(self, reasons, readable=True):
        """Keep the session's model untouched and tell the user, persistently
        (Diagnostics row) and immediately (message box)."""
        cause = ("the source files changed since this session loaded the model" if readable
                 else "the source files could not be read")
        row = (f"[WARNING] Reload Data refused at {time.strftime('%H:%M:%S')}: {cause} "
               f"({'; '.join(reasons)}). This session keeps its previously loaded model; "
               f"restart the workbench to load the changed files.")
        if self._reload_item is None:
            self._reload_item = QListWidgetItem(row)
            self._reload_item.setForeground(QColor(WARN))
            self.diagnostics.insertItem(1, self._reload_item)       # right under STATUS
        else:
            self._reload_item.setText(row)
        self._diag_row(self._reload_item)
        self.diagnostics.scrollToItem(self._reload_item)
        self._notify("Reload Data — not applied", "\n".join([
            f"Reload Data was not applied: {cause}.", "",
            *[f"• {r}" for r in reasons], "",
            "This session keeps its previously loaded model, so the 3D view, tables, Explorer, "
            "selection and inspection windows stay consistent with each other.", "",
            "Restart the workbench to load the changed files safely.", "",
            "This is a data-consistency check only: it does not judge whether the files are "
            "correct, and no structural analysis was performed."]))

    def export_table_csv(self, kind):
        """Save the Node or Member table, exactly as displayed, to a CSV file
        chosen in a Save dialog.  Cancel writes nothing; protected folders are
        refused.  Returns the written path, or None."""
        table, title, name = {"nodes": (self.node_table, "Node", "bridge_nodes.csv"),
                              "members": (self.member_table, "Member", "bridge_members.csv")}[kind]
        if self.benchmark:                                # never suggest a bridge file name
            name = name.replace("bridge_", "synthetic_benchmark_")
        elif self.revised:                                # name the revision in the file name
            name = name.replace("bridge_", f"revised_bridge_{self.data.revision}_")
        from pathlib import Path
        start = Path.home() / "Documents"
        start = (start if start.is_dir() else Path.home()) / name
        path, _ = QFileDialog.getSaveFileName(self, f"Export {title} table to CSV", str(start),
                                              "CSV files (*.csv)")
        if not path:
            return None                                   # cancelled: nothing written
        path = wexp.with_csv_suffix(path)
        problem = wexp.export_path_problem(path)
        if problem:
            self._notify("Export refused", f"{problem}\n\nNothing was written.")
            return None
        headers, rows = wexp.table_snapshot(table)
        try:
            n = wexp.write_csv(path, headers, rows)
        except (OSError, ValueError, csv.Error) as exc:
            self._notify("Export failed", f"Could not write {path}:\n{exc}\n\n"
                                          "No file was created or changed.")
            return None
        self._notify("Export complete", f"Exported the {title} table ({n} rows, as displayed) "
                                        f"to:\n{path}")
        return path

    def show_model_info(self):
        d = self.data
        if self.benchmark:                                # File > Model Info: the synthetic file
            g = self._loaded_geometry()
            self._notify("Model Information", "\n".join([
                SYNTHETIC, "", f"Model: {d.metadata.get('name')}",
                f"Geometry file: {d.source_path}", f"File SHA-256: {d.source_sha256}",
                f"Geometry digest: {g.digest}",
                f"Nodes: {d.nodes}   Members: {d.members}   Groups: {len(d.groups)}",
                "Support locations: none in the geometry file", "",
                "Frame BRIDGE_ZUP (X along, Y transverse, Z up); units m.",
                "Synthetic benchmark geometry for checking the analysis pipeline. It says nothing "
                "about the Sydney Harbour Bridge."]))
            return
        if self.revised:                                  # File > Model Info: the approved revision
            rev = wrf.APPROVED_REVISIONS[d.revision]
            self._notify("Model Information", "\n".join([
                rev.label, "", f"Model: {d.metadata.get('name')}",
                f"Geometry file: {d.source_path}", f"File SHA-256: {d.source_sha256}",
                f"Geometry digest: {rev.geometry_digest}",
                f"Derived from: {rev.base_identity} (digest {rev.base_digest}); decision {rev.reference}",
                f"Nodes: {d.nodes}   Members: {d.members}   Groups: {len(d.groups)}",
                f"Support locations: {len(d.supports)} (nodes {', '.join(map(str, d.supports))}); "
                "restraints are in the analysis definitions, not in the geometry file", "",
                "Frame BRIDGE_ZUP (X along, Y transverse, Z up); units m.",
                "Conceptual revised geometry with approved modelling assumptions. It is not verified "
                "as-built geometry, and no NSCP 2015 compliance is claimed."]))
            return
        self._notify("Model Information", "\n".join([
            "SYDNEY HARBOUR BRIDGE — GEOMETRY ONLY", "",
            f"Nodes: {d.nodes}   Members: {d.members}   Groups: {len(d.groups)}",
            f"Support locations: {len(d.supports)} (restraints TBD)", "",
            f"Coverage: {core.COVERAGE}", f"Source folder: {core.BRIDGE_DIR}",
            f"Source classification: {d.metadata.get('classification', 'not stated')}",
            f"Cited sources: {', '.join(d.metadata.get('source_urls', [])) or 'none'}",
            f"Units: {d.conventions.get('length_unit', 'UNKNOWN')} (length); vertical axis "
            f"{d.conventions.get('vertical_axis', 'UNKNOWN')} (inferred from metadata)",
            f"Importer status: {d.status}", "", core.NOT_VERIFIED]))

    def show_geometry_summary(self):
        d = self.data
        lines = [f"{g}: {n} members" for g, n in sorted(d.groups.items())]
        self._notify("Geometry Summary", f"{d.nodes} nodes, {d.members} members\n\n" + "\n".join(lines))

    def show_support_locations(self):
        rows = [f"Node {n}: X {self.data.node_rows[n]['x']:.2f}, Y {self.data.node_rows[n]['y']:.2f}, "
                f"Z {self.data.node_rows[n]['z']:.2f} m — restraint TBD" for n in self.data.supports]
        self._notify("Support Locations", "Locations only; no restraints are assigned.\n\n" + "\n".join(rows))

    # ------------------------------------------------------------ data integrity (Phase 3.3)
    INTEGRITY_NOTE = ("Data-integrity checks only (IDs, endpoint references, finite coordinates, "
                      "zero length). They are not a structural validation: the model remains "
                      "GEOMETRY ONLY — NOT ANALYSIS READY.")

    def _update_integrity_item(self):
        c = self.inspector.counts()
        self._integrity_item.setText(
            f"[INFO] Data integrity (read-only, Model > Data Integrity): {c['ERROR']} errors, "
            f"{c['WARNING']} warnings, {c['INFO']} notes; not a structural validation")
        self._diag_row(self._integrity_item)
        self._integrity_item.setForeground(QColor(ALERT if c["ERROR"] else MUTED))

    def show_data_integrity(self):
        if self._benchmark_refused("Model/Data Integrity"):
            return None
        """Non-modal read-only report.  Double-click a node/member finding to
        select that record."""
        from PyQt6.QtWidgets import (QAbstractItemView, QDialog, QHeaderView, QTableWidget,
                                     QTableWidgetItem)
        if self.integrity_dialog is None:
            d = QDialog(self)
            d.setObjectName("integrityDialog")
            d.setWindowTitle("Data Integrity — read-only (not a structural validation)")
            d.resize(940, 470)
            lay = QVBoxLayout(d)
            self.integrity_summary = QLabel("")
            self.integrity_summary.setObjectName("integritySummary")
            lay.addWidget(self.integrity_summary)
            from PyQt6.QtWidgets import QPushButton, QTabWidget
            top = QWidget()
            tl = QHBoxLayout(top)
            tl.setContentsMargins(0, 0, 0, 0)
            self.audit_status = QLabel("")
            self.audit_status.setObjectName("integrityNote")
            self.audit_status.setWordWrap(True)
            self.audit_rerun = QPushButton("Re-run source audit")
            self.audit_rerun.setObjectName("showAllGroups")
            self.audit_rerun.setToolTip("Read nodes.csv / members.csv / model_metadata.json again "
                                        "from disk (read-only). The loaded model is not reloaded.")
            self.audit_rerun.clicked.connect(lambda: self.rerun_source_audit())
            tl.addWidget(self.audit_status, 1)
            tl.addWidget(self.audit_rerun)
            lay.addWidget(top)
            t = QTableWidget(0, 5)
            t.setHorizontalHeaderLabels(["Severity", "Check", "Record", "Source", "Finding"])
            t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            t.verticalHeader().setVisible(False)
            t.horizontalHeader().setStretchLastSection(True)
            t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            t.setWordWrap(True)
            t.cellDoubleClicked.connect(self._on_integrity_row)
            self.integrity_table = t
            self.integrity_tabs = QTabWidget()
            self.integrity_tabs.setObjectName("integrityTabs")
            self.integrity_tabs.addTab(t, "Loaded model")
            self.integrity_tabs.setTabToolTip(0, "Checks on the data currently held by the workbench")
            self.source_table = self._audit_table(["Severity", "Check", "File", "Line", "Record",
                                                   "Finding"])
            self.integrity_tabs.addTab(self.source_table, "Source files")
            self.integrity_tabs.setTabToolTip(1, "Checks on the original files on disk "
                                                 "(read-only, every row)")
            comp = QWidget()
            cl = QVBoxLayout(comp)
            cl.setContentsMargins(0, 0, 0, 0)
            self.comparison_counts = QLabel("")
            self.comparison_counts.setObjectName("integrityNote")
            self.comparison_counts.setWordWrap(True)
            cl.addWidget(self.comparison_counts)
            self.comparison_table = self._audit_table(["Severity", "Check", "File", "Line", "Record",
                                                       "Finding"])
            cl.addWidget(self.comparison_table, 1)
            self.integrity_tabs.addTab(comp, "Source vs loaded")
            self.integrity_tabs.setTabToolTip(2, "Discrepancies between the files on disk and the "
                                                 "loaded model")
            lay.addWidget(self.integrity_tabs, 1)
            note = QLabel(self.INTEGRITY_NOTE)
            note.setObjectName("integrityNote")
            note.setWordWrap(True)
            lay.addWidget(note)
            self.integrity_dialog = d
            self._QTableWidgetItem = QTableWidgetItem
        self._fill_integrity_dialog()
        self.rerun_source_audit()                         # fresh read from disk on every open
        self._theme_window(self.integrity_dialog)
        self.integrity_dialog.show()
        self.integrity_dialog.raise_()
        return self.integrity_dialog

    def _fill_integrity_dialog(self):
        findings = self.inspector.integrity()
        c = self.inspector.counts(findings)
        self.integrity_summary.setText(
            f"{len(self.inspector.node_ids())} nodes · {len(self.inspector.member_ids())} members checked"
            f"  —  {c['ERROR']} errors, {c['WARNING']} warnings, {c['INFO']} notes")
        t, Item = self.integrity_table, self._QTableWidgetItem
        colour = {"ERROR": ALERT, "WARNING": WARN, "INFO": MUTED}
        rows = findings or [None]
        t.setRowCount(len(rows))
        for r, f in enumerate(rows):
            if f is None:
                vals = ["—", "—", "—", "inspection",
                        "No findings in the checked data-integrity categories."]
            else:
                rec = f"{f.kind} {f.record_id}" if f.record_id is not None else "—"
                vals = [f.severity, f.check, rec, f.source, f.message]
            for col, v in enumerate(vals):
                it = Item(v)
                if f is not None and col == 0:
                    it.setForeground(QColor(colour.get(f.severity, TEXT)))
                if col == 2 and f is not None and f.record_id is not None:
                    it.setData(Qt.ItemDataRole.UserRole, (f.kind, f.record_id))
                t.setItem(r, col, it)
        t.resizeRowsToContents()

    # ------------------------------------------------------------ source audit (Phase 3.4)
    def _audit_table(self, headers):
        from PyQt6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setStretchLastSection(True)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        t.setWordWrap(True)
        t.cellDoubleClicked.connect(lambda r, c, tab=t: self._on_audit_row(tab, r))
        return t

    def run_source_audit(self):
        """Read the source files again (read-only) and compare them with the
        loaded model.  Never reloads the model; never raises.  Not run in Benchmark
        Model Mode or Revised Bridge Mode (returns None)."""
        if self.benchmark or self.revised:
            return None
        nodes, members, hashes, recorded = audit.loaded_from_bridge(self.data)
        folder = self.audit_source_dir or recorded
        try:
            self.source_audit = audit.audit_source(folder, nodes, members, hashes)
        except Exception as exc:  # noqa: BLE001 - an audit must never crash the workbench
            self.source_audit = audit.AuditResult(str(folder), time.strftime("%H:%M:%S"), [
                audit.AuditFinding(audit.SOURCE, "ERROR", "audit_failed", "", None, "file", None,
                                   f"the source audit could not finish: {exc}")])
        return self.source_audit

    def rerun_source_audit(self, refresh_readiness=True):
        r = self.run_source_audit()
        if self.integrity_dialog is not None:
            self._fill_audit_tabs()
        # Phase 3.8 fix F1: an open Model Readiness window is rebuilt from this newer
        # audit, so it never keeps showing an older result as current
        if (refresh_readiness and self.readiness_dialog is not None
                and self.readiness_dialog.isVisible()):
            self._refresh_readiness(rerun_audit=False)
        return r

    def _fill_audit_tabs(self):
        r = self.source_audit
        files = ", ".join(f"{k}: {v}" for k, v in r.files.items()) or "no files read"
        stale = {True: "files CHANGED since the model was loaded", False: "files unchanged since load",
                 None: "change since load not determined"}[r.stale]
        self.audit_status.setText(f"Source audit run at {r.finished_at} from {r.source_dir}  —  "
                                  f"{files}; {stale}.  Read-only: the loaded model is not reloaded.")
        for idx, ds, table in ((1, audit.SOURCE, self.source_table),
                               (2, audit.COMPARISON, self.comparison_table)):
            c = r.severity_counts(ds)
            base = "Source files" if idx == 1 else "Source vs loaded"
            self.integrity_tabs.setTabText(idx, f"{base} ({c['ERROR']} E · {c['WARNING']} W)")
            self._fill_audit_table(table, r.by_dataset(ds))
        parts = []
        for kind, c in r.counts.items():
            if "source_rows" in c:
                parts.append(f"{kind}s — source rows {c['source_rows']}, source IDs {c['source_ids']}, "
                             f"duplicate IDs {c['duplicate_ids']}, rows not loaded {c['rows_not_loaded']}, "
                             f"loaded {c['loaded']}, in both {c['in_both']}, source-only "
                             f"{c['source_only']}, loaded-only {c['loaded_only']}, value mismatches "
                             f"{c['value_mismatches']}")
            else:
                parts.append(f"{kind}s — loaded {c['loaded']}; source not available for comparison")
        self.comparison_counts.setText("\n".join(parts) or "No comparison was possible.")

    def _fill_audit_table(self, t, findings):
        Item = self._QTableWidgetItem
        colour = {"ERROR": ALERT, "WARNING": WARN, "INFO": MUTED}
        rows = findings or [None]
        t.setRowCount(len(rows))
        for r, f in enumerate(rows):
            if f is None:
                vals = ["—", "—", "—", "—", "—", "No findings."]
            else:
                rec = f"{f.kind} {f.record_id}" if f.record_id is not None else "—"
                vals = [f.severity, f.check, f.file or "—", str(f.line) if f.line else "—", rec,
                        f.message]
            for col, v in enumerate(vals):
                it = Item(v)
                if f is not None and col == 0:
                    it.setForeground(QColor(colour.get(f.severity, TEXT)))
                if col == 4 and f is not None and self._loaded_key(f) is not None:
                    it.setData(Qt.ItemDataRole.UserRole, self._loaded_key(f))
                t.setItem(r, col, it)
        t.resizeRowsToContents()

    def _loaded_key(self, f):
        """Selection target only if the record really exists in the loaded model."""
        if f.record_id is None:
            return None
        if f.kind == "node" and f.record_id in self.data.node_rows:
            return ("node", f.record_id)
        if f.kind == "member" and f.record_id in self.data.member_rows:
            return ("member", f.record_id)
        return None

    def _on_audit_row(self, table, row):
        it = table.item(row, 4)
        key = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
        if key:
            self.select(tuple(key), source="integrity")

    # ------------------------------------------------------------ model readiness (Phase 3.5)
    STATUS_COLOUR = {"VERIFIED": theme.STEEL, "INCOMPLETE": WARN,
                     "FAILED": ALERT, "UNKNOWN": MUTED, "NOT ASSESSED": MUTED}

    def assess_readiness(self, rerun_audit=True):
        """Build the assessment from the loaded model, the inspector and a
        fresh source audit (read from disk).  Never reloads or changes state."""
        err = None
        if rerun_audit:
            try:
                self.rerun_source_audit(refresh_readiness=False)   # caller fills the window
            except Exception as exc:  # noqa: BLE001 - reported as unavailable
                err, self.source_audit = str(exc), None
        facts = readiness.facts_from_workbench(self.data, self.inspector, self.source_audit, err)
        self.readiness = readiness.assess(facts)
        return self.readiness

    def show_model_readiness(self):
        if self._benchmark_refused("Model/Model Readiness"):
            return None
        from PyQt6.QtWidgets import (QAbstractItemView, QDialog, QHeaderView, QPushButton,
                                     QTableWidget)
        if self.readiness_dialog is None:
            d = QDialog(self)
            d.setObjectName("readinessDialog")
            d.setWindowTitle("Model Readiness — read-only assessment (no analysis performed)")
            d.resize(1080, 560)
            lay = QVBoxLayout(d)
            self.readiness_overall = QLabel("")
            self.readiness_overall.setObjectName("readinessOverall")
            self.readiness_overall.setWordWrap(True)
            lay.addWidget(self.readiness_overall)
            top = QWidget()
            tl = QHBoxLayout(top)
            tl.setContentsMargins(0, 0, 0, 0)
            self.readiness_overview = QLabel("")
            self.readiness_overview.setObjectName("integrityNote")
            self.readiness_overview.setWordWrap(True)
            self.readiness_overview.setTextFormat(Qt.TextFormat.RichText)
            self.readiness_rerun = QPushButton("Re-assess")
            self.readiness_rerun.setObjectName("showAllGroups")
            self.readiness_rerun.setToolTip("Re-run the source audit from disk and rebuild the "
                                            "assessment (read-only; the model is not reloaded)")
            self.readiness_rerun.clicked.connect(lambda: self._refresh_readiness())
            tl.addWidget(self.readiness_overview, 1)
            tl.addWidget(self.readiness_rerun, 0, Qt.AlignmentFlag.AlignTop)
            lay.addWidget(top)
            self.readiness_warning = QLabel("")
            self.readiness_warning.setObjectName("readinessWarning")
            self.readiness_warning.setWordWrap(True)
            lay.addWidget(self.readiness_warning)
            t = QTableWidget(0, 5)
            t.setHorizontalHeaderLabels(["Prerequisite", "Status", "Current evidence",
                                         "Missing / unresolved", "Next action"])
            t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            t.verticalHeader().setVisible(False)
            t.setWordWrap(True)
            h = t.horizontalHeader()
            h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            for col in (2, 3, 4):
                h.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
            self.readiness_table = t
            lay.addWidget(t, 1)
            note = QLabel(readiness.DISCLAIMER)
            note.setObjectName("integrityNote")
            note.setWordWrap(True)
            lay.addWidget(note)
            self.readiness_dialog = d
        self._refresh_readiness()
        self._theme_window(self.readiness_dialog)
        self.readiness_dialog.show()
        self.readiness_dialog.raise_()
        # row heights depend on the final column widths, known only once shown
        QTimer.singleShot(0, self.readiness_table.resizeRowsToContents)
        return self.readiness_dialog

    def _refresh_readiness(self, rerun_audit=True):
        from PyQt6.QtWidgets import QTableWidgetItem
        a = self.assess_readiness(rerun_audit)
        f = a.facts
        colour = ALERT if a.overall == readiness.ISSUES else WARN
        self.readiness_overall.setText(f"OVERALL: {a.overall.upper()}\n{a.overall_reason}.  "
                                       f"Structural analysis readiness is NOT established.")
        self.readiness_overall.setStyleSheet(f"color: {colour};")
        cats = {c.key: c for c in a.categories}

        def st(k):
            c = cats[k]
            return f'<b style="color:{self.STATUS_COLOUR[c.status]}">{c.status}</b>'
        self.readiness_overview.setText(
            f"<b>{f.name or 'Model name not stated'}</b> — source: {f.source or 'unknown'}<br>"
            f"Nodes {f.node_count} · Members {f.member_count} · Member groups {len(f.groups)}<br>"
            f"Source audit {st('source_audit')} · Loaded-model integrity {st('loaded_integrity')} · "
            f"Sections {st('sections')} · Materials {st('materials')} · Supports {st('supports')} · "
            f"Loads {st('loads')}")
        self.readiness_warning.setText("  ".join(a.warnings))
        self.readiness_warning.setVisible(bool(a.warnings))
        t = self.readiness_table
        t.setRowCount(len(a.categories))
        for r, c in enumerate(a.categories):
            for col, v in enumerate((c.title, c.status, c.evidence, c.missing, c.next_action)):
                it = QTableWidgetItem(v)
                if col == 1:
                    it.setForeground(QColor(self.STATUS_COLOUR[c.status]))
                t.setItem(r, col, it)
        t.resizeRowsToContents()
        return a

    # ------------------------------------------------------------ definition manager (Phase 3.6)
    DEF_NOTE = ("Read-only inventory and planning view. No section, material, support or load "
                "definition is created, assigned or saved here, and nothing is inferred from geometry. "
                "Model > Model Readiness remains the authoritative readiness summary.")

    def show_definition_manager(self):
        if self._benchmark_refused("Model/Definition Manager"):
            return None
        from PyQt6.QtWidgets import (QAbstractItemView, QDialog, QHeaderView, QPushButton,
                                     QTabWidget, QTableWidget, QTreeWidget)
        if self.definitions_dialog is None:
            d = QDialog(self)
            d.setObjectName("definitionsDialog")
            d.setWindowTitle("Model Definition Manager — read-only inventory (no assignments)")
            d.resize(1080, 620)
            lay = QVBoxLayout(d)
            head = QWidget()
            hl = QHBoxLayout(head)
            hl.setContentsMargins(0, 0, 0, 0)
            note = QLabel(self.DEF_NOTE)
            note.setObjectName("integrityNote")
            note.setWordWrap(True)
            self.def_refresh = QPushButton("Refresh inventory")
            self.def_refresh.setObjectName("showAllGroups")
            self.def_refresh.setToolTip("Rebuild the inventory from the loaded model (read-only)")
            self.def_refresh.clicked.connect(self._fill_definitions)
            hl.addWidget(note, 1)
            hl.addWidget(self.def_refresh, 0, Qt.AlignmentFlag.AlignTop)
            lay.addWidget(head)

            def table(headers):
                t = QTableWidget(0, len(headers))
                t.setHorizontalHeaderLabels(headers)
                t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
                t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
                t.verticalHeader().setVisible(False)
                t.setWordWrap(True)
                t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
                t.horizontalHeader().setStretchLastSection(True)
                return t

            self.def_summary = table(["Category", "Status", "Coverage", "Next action"])
            lay.addWidget(self.def_summary)
            self.def_tabs = QTabWidget()
            self.def_tabs.setObjectName("integrityTabs")
            self.def_text, self.def_trees = {}, {}
            for key, title in (("sections", "Cross-sections"), ("materials", "Materials")):
                w = QWidget()
                wl = QVBoxLayout(w)
                lab = QLabel("")
                lab.setObjectName("integrityNote")
                lab.setWordWrap(True)
                lab.setTextFormat(Qt.TextFormat.RichText)
                tree = QTreeWidget()
                tree.setHeaderLabels(["Member group / member (double-click to select)"])
                tree.itemDoubleClicked.connect(self._on_definition_item)
                wl.addWidget(lab)
                wl.addWidget(tree, 1)
                self.def_text[key], self.def_trees[key] = lab, tree
                self.def_tabs.addTab(w, title)
            w = QWidget()
            wl = QVBoxLayout(w)
            self.def_text["supports"] = QLabel("")
            self.def_text["supports"].setObjectName("integrityNote")
            self.def_text["supports"].setWordWrap(True)
            self.def_text["supports"].setTextFormat(Qt.TextFormat.RichText)
            self.def_support_table = table(["Node", "X", "Y", "Z", "Restraint status", "Evidence",
                                            "Missing"])
            self.def_support_table.cellDoubleClicked.connect(self._on_support_row)
            for col in (5, 6):                                   # long text wraps, no side-scroll
                self.def_support_table.horizontalHeader().setSectionResizeMode(
                    col, QHeaderView.ResizeMode.Stretch)
            wl.addWidget(self.def_text["supports"])
            wl.addWidget(self.def_support_table, 1)
            self.def_tabs.addTab(w, "Supports && restraints")       # '&&' = literal '&' in tab text
            w = QWidget()
            wl = QVBoxLayout(w)
            self.def_text["loads"] = QLabel("")
            self.def_text["loads"].setObjectName("integrityNote")
            self.def_text["loads"].setWordWrap(True)
            self.def_text["loads"].setTextFormat(Qt.TextFormat.RichText)
            self.def_load_table = table(["Requirement for a future load workflow", "What is needed",
                                         "Current status"])
            wl.addWidget(self.def_text["loads"])
            wl.addWidget(self.def_load_table, 1)
            self.def_tabs.addTab(w, "Loads && load cases")
            lay.addWidget(self.def_tabs, 1)
            self.definitions_dialog = d
        self._fill_definitions()
        self._theme_window(self.definitions_dialog)
        self.definitions_dialog.show()
        self.definitions_dialog.raise_()
        QTimer.singleShot(0, self._resize_definition_rows)
        return self.definitions_dialog

    def _resize_definition_rows(self):
        for t in (self.def_summary, self.def_support_table, self.def_load_table):
            t.resizeRowsToContents()
        t = self.def_summary                                     # show every summary row
        h = t.horizontalHeader().height() + 2 * t.frameWidth() + 2
        t.setFixedHeight(h + sum(t.rowHeight(r) for r in range(t.rowCount())))

    def _fill_definitions(self):
        from PyQt6.QtWidgets import QTableWidgetItem, QTreeWidgetItem
        inv = self.definitions = defs.build_inventory(self.data)
        colour = self.STATUS_COLOUR

        def put(t, rows, status_col=None):
            t.setRowCount(len(rows))
            for r, vals in enumerate(rows):
                for c, v in enumerate(vals):
                    it = QTableWidgetItem("" if v is None else str(v))
                    if c == status_col and v in colour:
                        it.setForeground(QColor(colour[v]))
                    t.setItem(r, c, it)
            t.resizeRowsToContents()
        put(self.def_summary, [(c, defs.STATUS_LABEL.get(st, st), cov, nxt)
                               for c, st, cov, nxt in inv.summary])
        for r, (_c, st, _v, _n) in enumerate(inv.summary):
            self.def_summary.item(r, 1).setForeground(QColor(colour[st]))

        def block(status, rows):
            return (f'<b style="color:{colour[status]}">{defs.STATUS_LABEL[status]}</b><br>'
                    + "<br>".join(f"<b>{k}:</b> {v}" for k, v in rows))
        for key, a in (("sections", inv.sections), ("materials", inv.materials)):
            cov = f"{a.assigned} of {a.total} assigned" + (f" ({a.coverage:.0%})" if a.coverage is not None
                                                           else " (coverage not measurable)")
            self.def_text[key].setText(block(a.status, [
                ("Evidence", a.evidence), ("Coverage", cov), ("Missing", a.missing),
                ("Needed before a future implementation", a.needed),
                ("The workbench can establish", a.can_establish),
                ("It cannot establish", a.cannot_establish), ("Next action", a.next_action)]))
            tree = self.def_trees[key]
            tree.clear()
            for group in sorted(a.missing_by_group):
                ids = a.missing_by_group[group]
                top = QTreeWidgetItem([f"{group} — {len(ids)} member(s) without a {a.kind}"])
                for mid in ids:
                    leaf = QTreeWidgetItem(top, [f"Member {mid}"])
                    leaf.setData(0, Qt.ItemDataRole.UserRole, ("member", mid))
                tree.addTopLevelItem(top)
            if a.assigned_ids:
                top = QTreeWidgetItem([f"Members with a {a.kind} name ({len(a.assigned_ids)}) — "
                                       f"names only, properties not verified"])
                for mid in a.assigned_ids:
                    leaf = QTreeWidgetItem(top, [f"Member {mid}"])
                    leaf.setData(0, Qt.ItemDataRole.UserRole, ("member", mid))
                tree.addTopLevelItem(top)
        sup = inv.supports
        self.def_text["supports"].setText(block(sup.status, [
            ("Evidence", sup.evidence), ("Missing", sup.missing),
            ("Needed before a future implementation", sup.needed),
            ("The workbench can establish", sup.can_establish),
            ("It cannot establish", sup.cannot_establish), ("Next action", sup.next_action)]))
        put(self.def_support_table, [
            (e.node_id, *(tuple(f"{c:.3f}" for c in e.coords) if e.coords else ("—", "—", "—")),
             e.restraint_status, e.evidence, e.missing) for e in sup.entries])
        for r, e in enumerate(sup.entries):
            if isinstance(e.node_id, int) and e.node_id in self.data.node_rows:
                self.def_support_table.item(r, 0).setData(Qt.ItemDataRole.UserRole, ("node", e.node_id))
        lod = inv.loads
        self.def_text["loads"].setText(block(lod.status, [
            ("Load data in the loaded model", lod.in_model),
            ("Load data in the source metadata", lod.in_metadata),
            ("Cannot currently be established", lod.not_established),
            ("Next action", lod.next_action)]))
        put(self.def_load_table, lod.checklist)
        return inv

    def _on_definition_item(self, item, _col=0):
        key = item.data(0, Qt.ItemDataRole.UserRole)
        if key:
            self.select(tuple(key), source="definitions")      # hidden groups stay hidden

    def _on_support_row(self, row, _col):
        it = self.def_support_table.item(row, 0)
        key = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
        if key:
            self.select(tuple(key), source="definitions")

    def _on_integrity_row(self, row, _col):
        it = self.integrity_table.item(row, 2)
        key = it.data(Qt.ItemDataRole.UserRole) if it is not None else None
        if key and key[0] in ("node", "member"):
            self.select(tuple(key), source="integrity")

    def show_geometry_check(self):
        s = self.data.model.summary
        self._notify("Geometry Check (importer)", "\n".join([
            f"Connected components: {s['connected_components']}",
            f"Isolated nodes: {s['isolated_nodes']}",
            f"Duplicate member pairs: {s['duplicate_member_pairs']}",
            f"Coincident node sets: {s['coincident_node_sets']}",
            f"Import errors: {len(self.data.model.errors)}", "",
            "Geometry and connectivity checks only — not a structural stability check."]))

    def show_analysis_scope(self):
        self._notify("Analysis Scope", f"{STATUS}\n\nNo solver is integrated in this workbench. "
                     f"Solve, Validate, Load Cases and Combinations are unavailable.\n\n{core.NOT_VERIFIED}")

    def show_results_status(self):
        r = self.disp_result
        if r is None and self.file_result is not None:
            f = self.file_result
            lines = ([wrf.KIND_LABEL[wrf.KIND_SYNTHETIC], ""] if f.is_synthetic else
                     [wrf.kind_text(f), ""] if f.is_revised else []) + [
                "Nodal displacements: " + wrf.summary_text(f), "", wrf.source_text(f), "",
                wrf.ACCEPTED_TIP, "", f.disclaimer, "", wrf.FRAME_NOTE, ""]
            if f.assumptions:
                lines += [f"Definitions used {len(f.assumptions)} approved assumption(s):"]
                lines += [f"  {a}" for a in f.assumptions] + [""]
            lines += [f"Diagnostic: {x}" for x in wrf.diagnostics_lines(f)]
            lines += ([""] if f.diagnostics else []) + (
                ["Deformed shape: available (Results > Deformed Shape). Members are drawn as straight "
                 "lines between displaced nodes; above 1× the displacements are AMPLIFIED FOR DISPLAY "
                 "and are not physical movement.",
                 "Support reactions: available (Results > Reactions): computed values in the RESULTS "
                 "table; arrow lengths are scaled for display; " + wrx.CONVENTION + ".",
                 "Member forces and design checks are not displayed."]
                if self.deformed_eligible() else
                ["Deformed shape, reactions, member forces and design checks are not displayed."])
            self._notify("Results", "\n".join(lines))
            return
        if r is None:
            self._notify("Results", "No results exist. Displacements, reactions, member forces, "
                         "deformed shapes and design checks require a verified analysis of a fully "
                         "specified model.")
            return
        lines = ([wres.DEMO_LABEL, ""] if r.is_demo else []) + [
            "Nodal displacements: " + wres.summary_text(r), "", wres.ACCEPTED_TIP, "",
            wres.FRAME_NOTE, ""]
        lines += [f"Warning: {x}" for x in r.warnings] + ([""] if r.warnings else [])
        lines.append("Deformed shape is unavailable until the solver-to-viewer axis mapping is "
                     "confirmed. Reactions, member forces, design checks and result exports are "
                     "not available.")
        self._notify("Results", "\n".join(lines))

    # ------------------------------------------------------------ displacement results (v1)
    def set_displacement_results(self, response, context, source=wres.SOURCE_SOLVER):
        """Check a solver response (see workbench_results) and display it only if it
        is accepted.  Any previous result is removed first, so nothing stale stays on
        screen.  Returns the DisplacementResult (accepted or with reasons)."""
        result = wres.evaluate(response, context, self.data.node_rows.keys(), source)
        self.clear_displacement_results(message=False)
        if not result.accepted:
            for reason in result.reasons:
                self._add_disp_diag(f"[ERROR] Displacement results not shown: {reason}", ALERT)
            self.statusBar().showMessage("Displacement results rejected — not shown "
                                         "(see Diagnostics).", 6000)
            return result
        self.disp_result = result
        self._syncing = True                              # filling must not change the selection
        try:
            self._disp_items = self.results_panel.set_result(result)
        finally:
            self._syncing = False
        self.results_dock.setWindowTitle("RESULTS — DEMO DATA" if result.is_demo else "RESULTS")
        if result.is_demo:
            self._add_disp_diag(f"[INFO] {wres.DEMO_LABEL}: synthetic displacements are shown in "
                                f"RESULTS; they are not solver output.", WARN)
        self._add_disp_diag(f"[INFO] Displacements: {wres.summary_text(result)}", MUTED)
        for w in result.warnings:
            self._add_disp_diag(f"[WARNING] Displacement result warning: {w}", WARN)
        b = self.ribbon.buttons["Results/Displacements"]
        b.setEnabled(True)
        b.setProperty("available", True)
        b.setToolTip("Show the nodal displacement table (" + wres.state_text(result) + ")")
        self.results_dock.setVisible(True)
        self.results_dock.raise_()
        self._syncing = True                              # show the current selection's row
        try:
            sel = self.selection
            nid = sel[1] if sel and sel[0] == "node" else None
            self._sync_table(self.disp_table, self._disp_items, nid, False)
        finally:
            self._syncing = False
        self._show_props(self.selection)
        self.statusBar().showMessage(
            "Demo displacements loaded — not an engineering analysis" if result.is_demo
            else "Displacement results loaded (accepted result).", 6000)
        return result

    def clear_displacement_results(self, message=True):
        """Remove displayed displacement results; back to the start-up state."""
        self.hide_deformed_shape(message=False)           # 2026-11-07: overlay never outlives results
        self._set_deformed_available(False)
        self.hide_reactions(message=False)                # 2026-11-07: arrows, labels and table
        self._set_reactions_available(False)
        self.disp_result = None
        self.file_result = None
        self._disp_items = {}
        guard, self._syncing = self._syncing, True        # clearing must not change the selection
        try:
            self.results_panel.clear()
        finally:
            self._syncing = guard
        self.results_dock.setWindowTitle("RESULTS")
        self.results_dock.hide()
        for it in self._disp_diag_items:
            row = self.diagnostics.row(it)
            if row >= 0:
                self.diagnostics.takeItem(row)
        self._disp_diag_items = []
        b = self.ribbon.buttons["Results/Displacements"]
        b.setEnabled(False)
        b.setProperty("available", False)
        b.setToolTip(self._disp_unavailable_tip)
        self._show_props(self.selection)
        if message:
            self.statusBar().showMessage("Displacement results cleared.", 4000)

    def show_displacement_results(self):
        if self.disp_result is None:
            return
        self.results_dock.setVisible(True)
        self.results_dock.raise_()

    # ------------------------------------------------------------ analysis results files
    def _loaded_geometry(self):
        if self.revised:                                  # approved revision: SHA-256 + digest pinned
            return wrf.LoadedGeometry.revised(self.data.node_rows, self.data.member_rows,
                                              self.data.source_path, self.data.source_sha256)
        if self.benchmark:                                # synthetic: file SHA-256 + geometry digest
            nodes = {n: (r["x"], r["y"], r["z"]) for n, r in self.data.node_rows.items()}
            return wrf.LoadedGeometry(wrf.KIND_SYNTHETIC, nodes, self.data.source_path,
                                      self.data.source_sha256,
                                      gd.from_rows(self.data.node_rows, self.data.member_rows))
        return wrf.LoadedGeometry.bridge(self.data.node_rows, self.data.member_rows,
                                         core.BRIDGE_DIR.name)

    def load_analysis_results_dialog(self):
        """Results > Load Analysis Results: choose a file, check it, show it only if accepted.
        Read only; the solver is never run.  Returns the FileResult, or None if cancelled."""
        from pathlib import Path
        start = Path(__file__).resolve().parent
        path, _ = QFileDialog.getOpenFileName(self, "Load Analysis Results", str(start),
                                              "Analysis results (*.json);;All files (*)")
        if not path:
            return None
        fr = self.load_analysis_results(path)
        if not fr.accepted:
            self._notify("Analysis results not shown", "\n".join(
                [f"File: {path}", ""] +
                ([f"Identified as: {wrf.kind_text(fr)}", ""] if fr.kind else []) +
                ["The file was rejected, so nothing was displayed:"] +
                [f"• {r}" for r in fr.reasons] +
                ["", "Previously displayed results were cleared."]))
        return fr

    def load_analysis_results(self, path):
        """Check a bridge-analysis-results/2 file against the loaded geometry and display it
        only if every check passes.  Any previous result is removed first."""
        return self.set_file_results(wrf.load_file(path, self._loaded_geometry()))

    def set_file_results(self, fr):
        """Display an accepted FileResult (else list its reasons in Diagnostics)."""
        self.clear_displacement_results(message=False)
        if not fr.accepted:
            what = f" ({wrf.kind_text(fr)})" if fr.kind else ""
            self._add_disp_diag(f"[ERROR] Analysis results file not shown: {fr.path}{what}", ALERT)
            for reason in fr.reasons:
                self._add_disp_diag(f"[ERROR] Analysis results not shown: {reason}", ALERT)
            self.statusBar().showMessage("Analysis results file rejected — not shown "
                                         "(see Diagnostics).", 6000)
            return fr
        self.file_result = fr
        self._syncing = True                              # filling must not change the selection
        try:
            self._disp_items = self.results_panel.set_file_result(fr)
        finally:
            self._syncing = False
        self.results_dock.setWindowTitle(
            "RESULTS — SYNTHETIC BENCHMARK" if fr.is_synthetic
            else f"RESULTS — CONCEPTUAL REVISED BRIDGE MODEL ({fr.revision})" if fr.is_revised
            else "RESULTS — ANALYSIS FILE")
        if fr.is_synthetic:
            self._add_disp_diag(f"[INFO] {wrf.KIND_LABEL[wrf.KIND_SYNTHETIC]}: {fr.path}", WARN)
        elif fr.is_revised:
            self._add_disp_diag(f"[INFO] {wrf.kind_text(fr)}: {fr.path}", WARN)
        self._add_disp_diag(f"[INFO] Analysis results: {wrf.summary_text(fr)}", MUTED)
        self._add_disp_diag(f"[INFO] {wrf.source_text(fr)}", MUTED)
        for d in fr.diagnostics:
            colour = WARN if d["severity"] == "WARNING" else MUTED
            self._add_disp_diag(f"[{d['severity']}] Analysis file {d['code']} [{d['stage']}] "
                                f"{d['location']}: {d['message']}", colour)
        b = self.ribbon.buttons["Results/Displacements"]
        b.setEnabled(True)
        b.setProperty("available", True)
        b.setToolTip("Show the nodal displacement table (" + wrf.state_text(fr) + ")")
        self._set_deformed_available(self.deformed_eligible())
        self._set_reactions_available(self.reactions_eligible())
        self.results_dock.setVisible(True)
        self.results_dock.raise_()
        self._syncing = True                              # show the current selection's row
        try:
            sel = self.selection
            nid = sel[1] if sel and sel[0] == "node" else None
            self._sync_table(self.disp_table, self._disp_items,
                             nid if nid in self._disp_items else None, False)
        finally:
            self._syncing = False
        self._show_props(self.selection)
        self.statusBar().showMessage(
            "Synthetic benchmark results loaded — not a bridge analysis" if fr.is_synthetic
            else f"Conceptual revised bridge model ({fr.revision}) results loaded: load case {fr.case_id} "
                 "(accepted) — not verified as-built, not NSCP 2015 compliance" if fr.is_revised
            else f"Analysis results loaded: load case {fr.case_id} (accepted).", 6000)
        return fr

    # ------------------------------------------------------------ Benchmark Model Mode
    def _apply_benchmark_mode(self):
        """Label every surface and disable bridge-only commands (display only; the
        model, its file and the 3D geometry are not changed)."""
        name = self.data.metadata.get("name", "benchmark")
        self.viewport_header.setText(f"{SYNTHETIC}   ·   {name}   ·   geometry file "
                                     f"{self.data.source_path}")
        self.viewport_header.setToolTip(f"{SYNTHETIC}. Synthetic benchmark geometry read from "
                                        f"{self.data.source_path} (read only).")
        self.viewport_header.setStyleSheet(f"background: {ALERT}; color: #ffffff; font-weight: 700; "
                                           f"padding: 4px 8px;")
        self.status_badge.setText(SYNTHETIC)
        self.status_badge.setToolTip(f"Benchmark Model Mode: {self.data.source_path}")
        self.status_badge.setStyleSheet(f"background: {ALERT}; color: #ffffff; font-weight: 700;")
        self.status_model.setText(f"{name} (synthetic benchmark)")
        self.explorer_dock.setWindowTitle("MODEL EXPLORER — SYNTHETIC BENCHMARK")
        self.tables_dock.setWindowTitle("TABLES — SYNTHETIC BENCHMARK")
        for key, why in BRIDGE_ONLY_COMMANDS.items():
            b = self.ribbon.buttons[key]
            b.setEnabled(False)
            b.setProperty("available", False)
            b.setToolTip(BENCHMARK_DISABLED_PREFIX + why)

    # ------------------------------------------------------------ deformed shape (2026-11-07)
    def _build_deformed_bar(self):
        """Scale control and the always-visible scale / true-displacement label.
        Hidden until the deformed shape is shown."""
        bar = QFrame()
        bar.setObjectName("deformedBar")
        bar.setStyleSheet("#deformedBar { background: #fff4e6; border-bottom: 1px solid #ed6b00; }")
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 3, 8, 3)
        row.setSpacing(8)
        title = QLabel("Deformed shape:")
        title.setStyleSheet("font-weight: 700;")
        row.addWidget(title)
        self.deformed_scale_box = QComboBox()
        self.deformed_scale_box.setObjectName("deformedScale")
        # a point-size font: the app style sheet uses pixel sizes, for which Qt's combo box
        # popup logs "QFont::setPointSize: Point size <= 0" (harmless, but avoidable)
        self.deformed_scale_box.setStyleSheet("QComboBox, QComboBox QAbstractItemView { font-size: 9pt; }")
        for s in wdef.SCALES:
            self.deformed_scale_box.addItem(f"{s}×", s)
        self.deformed_scale_box.setCurrentIndex(wdef.SCALES.index(wdef.DEFAULT_SCALE))
        self.deformed_scale_box.setToolTip("Display scale of the displacements: 0× undeformed, 1× true "
                                           "scale, above 1× amplified for display")
        self.deformed_scale_box.currentIndexChanged.connect(
            lambda i: self.set_deformed_scale(self.deformed_scale_box.itemData(i)))
        row.addWidget(self.deformed_scale_box)
        self.deformed_label = QLabel("")
        self.deformed_label.setObjectName("deformedLabel")
        self.deformed_label.setWordWrap(True)
        self.deformed_label.setStyleSheet("color: #8a3b00; font-weight: 700;")
        self.deformed_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        row.addWidget(self.deformed_label, 1)
        hide = QPushButton("Hide")
        hide.setToolTip("Hide the deformed shape (the results stay loaded)")
        hide.clicked.connect(lambda _=False: self.hide_deformed_shape())
        row.addWidget(hide)
        self.deformed_bar = bar
        self.deformed_scale = None                        # None = not shown
        bar.setVisible(False)
        return bar

    def deformed_eligible(self) -> bool:
        """Only an accepted BRIDGE_REVISED results file in Revised Bridge Mode (bridge-frame
        values).  Never demo / solver-frame results, synthetic, benchmark or rejected files."""
        fr = self.file_result
        return bool(self.revised and self.disp_result is None and isinstance(fr, wrf.FileResult)
                    and fr.accepted and fr.is_revised and fr.revision == self.data.revision)

    def _set_deformed_available(self, available: bool):
        b = self.ribbon.buttons["Results/Deformed Shape"]
        b.setEnabled(bool(available))
        b.setProperty("available", bool(available))
        b.setToolTip("Show or hide the deformed shape of the loaded conceptual revised bridge results "
                     "(orange overlay on the grey original; scale selectable)" if available
                     else self._deformed_unavailable_tip)

    def _line_colors(self):
        """Per-vertex colours of the ORIGINAL members: light grey while the deformed shape
        is shown, the group colours otherwise."""
        if self.display.deformed_active:
            return np.tile(np.array(wdef.ORIGINAL_COLOR, dtype=float), (len(self._base_colors), 1))
        return self._base_colors

    def toggle_deformed_shape(self):
        if self.deformed_scale is None:
            return self.show_deformed_shape()
        self.hide_deformed_shape()
        return None

    def show_deformed_shape(self, scale=None):
        """Draw the deformed overlay (orange) over the grey original.  Returns the scale used,
        or None if not available.  The camera is not refitted."""
        if not self.deformed_eligible():
            self.statusBar().showMessage("Deformed shape unavailable: load an accepted conceptual "
                                         "revised bridge results file in Revised Bridge Mode.", 6000)
            return None
        if scale is None:
            scale = self.deformed_scale_box.currentData()
        return self.set_deformed_scale(scale)

    def set_deformed_scale(self, scale):
        """Recompute the overlay at a new scale (new arrays; the originals are not changed)."""
        if not self.deformed_eligible():
            return None
        s = wdef.check_scale(scale)
        sd, fr = self.data.scene, self.file_result
        pos = wdef.deformed_positions(sd.node_ids, sd.positions, fr.values, s)
        segs = wdef.deformed_segments(sd.node_ids, pos, sd.member_nodes)
        self.display.set_deformed(segs, wdef.DEFORMED_COLOR)
        self.deformed_scale = s
        if s in wdef.SCALES and self.deformed_scale_box.currentData() != s:
            self.deformed_scale_box.blockSignals(True)
            self.deformed_scale_box.setCurrentIndex(wdef.SCALES.index(int(s)))
            self.deformed_scale_box.blockSignals(False)
        node, umax = wdef.max_translation(fr.values)
        self.deformed_label.setText(wdef.scale_label(s, node, umax))
        self.deformed_label.setToolTip(f"{wrf.kind_text(fr)}. {wdef.scale_label(s, node, umax)}. "
                                       "Members are straight lines between displaced nodes.")
        self.deformed_bar.setVisible(True)
        self._apply_highlight(self.selection, force=True)  # original members turn light grey
        self.legend.setText(self._legend_html(self.display.hidden))
        self.viewer.canvas.update()
        self.statusBar().showMessage(f"Deformed shape: {wdef.scale_label(s, node, umax)}", 8000)
        return s

    def hide_deformed_shape(self, message=True):
        if getattr(self, "display", None) is None or not hasattr(self, "deformed_bar"):
            return
        was = self.deformed_scale is not None
        self.display.clear_deformed()
        self.deformed_scale = None
        self.deformed_bar.setVisible(False)
        self.deformed_label.setText("")
        if was:
            self._apply_highlight(self.selection, force=True)  # group colours return
            self.legend.setText(self._legend_html(self.display.hidden))
            self.viewer.canvas.update()
            if message:
                self.statusBar().showMessage("Deformed shape hidden.", 3000)

    # ------------------------------------------------------------ support reactions (2026-11-07)
    def _build_reactions_bar(self):
        """Arrow-scale control and the always-visible 'scaled for display' label."""
        bar = QFrame()
        bar.setObjectName("reactionsBar")
        bar.setStyleSheet("#reactionsBar { background: #f1edfb; border-bottom: 1px solid #4d1abf; }")
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 3, 8, 3)
        row.setSpacing(8)
        title = QLabel("Support reactions:")
        title.setStyleSheet("font-weight: 700;")
        row.addWidget(title)
        self.reaction_scale_box = QComboBox()
        self.reaction_scale_box.setObjectName("reactionScale")
        # point-size font: avoids Qt's harmless "QFont::setPointSize" warning with pixel fonts
        self.reaction_scale_box.setStyleSheet("QComboBox, QComboBox QAbstractItemView { font-size: 9pt; }")
        for s in wrx.SCALES_M_PER_MN:
            self.reaction_scale_box.addItem(f"1 MN = {s:g} m", s)
        self.reaction_scale_box.setCurrentIndex(wrx.SCALES_M_PER_MN.index(wrx.DEFAULT_SCALE))
        self.reaction_scale_box.setToolTip("Arrow length per MN of reaction (display scaling only; one "
                                           "scale for every support and component)")
        self.reaction_scale_box.currentIndexChanged.connect(
            lambda i: self.set_reaction_scale(self.reaction_scale_box.itemData(i)))
        row.addWidget(self.reaction_scale_box)
        self.reactions_label = QLabel("")
        self.reactions_label.setObjectName("reactionsLabel")
        self.reactions_label.setWordWrap(True)
        self.reactions_label.setStyleSheet("color: #3a1490; font-weight: 700;")
        self.reactions_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        row.addWidget(self.reactions_label, 1)
        hide = QPushButton("Hide")
        hide.setToolTip("Hide the reaction arrows and table (the results stay loaded)")
        hide.clicked.connect(lambda _=False: self.hide_reactions())
        row.addWidget(hide)
        self.reactions_bar = bar
        self.reaction_scale = None                        # None = not shown
        bar.setVisible(False)
        return bar

    def _revision_supports(self):
        return tuple(wrf.APPROVED_REVISIONS[self.data.revision].supports) if self.revised else ()

    def reactions_eligible(self) -> bool:
        """Same rule as the deformed shape: an accepted BRIDGE_REVISED results file (bridge
        frame) in Revised Bridge Mode; never demo / solver-frame, synthetic, benchmark,
        bridge-mode or rejected results."""
        return self.deformed_eligible()

    def _set_reactions_available(self, available: bool):
        b = self.ribbon.buttons["Results/Reactions"]
        b.setEnabled(bool(available))
        b.setProperty("available", bool(available))
        b.setToolTip("Show or hide the support reactions of the loaded conceptual revised bridge results "
                     "(arrows scaled for display; computed values in the RESULTS table)" if available
                     else self._reactions_unavailable_tip)

    def toggle_reactions(self):
        if self.reaction_scale is None:
            return self.show_reactions()
        self.hide_reactions()
        return None

    def show_reactions(self, scale=None):
        """Draw the reaction arrows and fill the reactions table.  Returns the scale used, or None."""
        if not self.reactions_eligible():
            self.statusBar().showMessage("Support reactions unavailable: load an accepted conceptual "
                                         "revised bridge results file in Revised Bridge Mode.", 6000)
            return None
        if scale is None:
            scale = self.reaction_scale_box.currentData()
        return self.set_reaction_scale(scale)

    def set_reaction_scale(self, scale):
        """(Re)draw arrows at a display scale (m per MN); invalid data or scale draws nothing."""
        if not self.reactions_eligible():
            return None
        fr, sd, supports = self.file_result, self.data.scene, self._revision_supports()
        idx = {n: k for k, n in enumerate(sd.node_ids)}
        try:
            s = wrx.check_scale(scale)
            pos = {n: sd.positions[idx[n]] for n in supports if n in idx}
            arrows = wrx.arrows(fr.reactions, supports, pos, s)
            rows, _ = wrx.table(fr.reactions, supports)
            bal = wrx.balance(fr.reactions, supports, fr.equilibrium["applied_total_about_origin"])
        except (wrx.ReactionError, KeyError, TypeError) as exc:
            self.hide_reactions(message=False)
            self._add_disp_diag(f"[ERROR] Support reactions not shown: {exc}", ALERT)
            self.statusBar().showMessage(f"Support reactions not shown: {exc}", 8000)
            return None
        rec = wrx.check_reactions(fr.reactions, supports)
        comps = ("vertical", "horizontal")
        self.display.set_reactions(
            {c: wrx.arrow_rows(arrows, c) for c in comps},
            {c: [a.node for a in arrows if a.component == c] for c in comps},
            {"vertical": wrx.VERTICAL_COLOR, "horizontal": wrx.HORIZONTAL_COLOR},
            [wrx.node_label(n, rec[n]) for n in supports], list(supports),
            wrx.label_positions(arrows, supports, pos), wrx.label_anchors(supports, pos))
        self.reaction_scale = s
        if s in wrx.SCALES_M_PER_MN and self.reaction_scale_box.currentData() != s:
            self.reaction_scale_box.blockSignals(True)
            self.reaction_scale_box.setCurrentIndex(wrx.SCALES_M_PER_MN.index(s))
            self.reaction_scale_box.blockSignals(False)
        text = wrx.scale_label(s)
        self.reactions_label.setText(text + " · green: vertical (FZ) · violet: horizontal (FX, FY)")
        self.reactions_label.setToolTip(f"{wrf.kind_text(fr)}. {text}.")
        self.reactions_bar.setVisible(True)
        self.results_panel.set_reactions(
            rows,
            f"SUPPORT REACTIONS — computed values (bridge frame: X along, Y transverse, Z up; kN, kN·m) "
            f"· {wrf.kind_text(fr)}",
            wrx.balance_text(bal) + ". Arrows show the force applied BY each support TO the bridge; "
            "'≈ 0' means |M| < 0.001 N·m (exact value in the tooltip). The workbench does not show the "
            "supports' restraint conditions.")
        self.results_dock.setVisible(True)
        self.results_dock.raise_()
        self.viewer.canvas.update()
        self.statusBar().showMessage(f"Support reactions: {text}", 8000)
        return s

    def hide_reactions(self, message=True):
        if getattr(self, "display", None) is None or not hasattr(self, "reactions_bar"):
            return
        was = self.reaction_scale is not None
        self.display.clear_reactions()
        self.reaction_scale = None
        self.reactions_bar.setVisible(False)
        self.reactions_label.setText("")
        if hasattr(self, "results_panel"):
            self.results_panel.clear_reactions()
        if was:
            self.viewer.canvas.update()
            if message:
                self.statusBar().showMessage("Support reactions hidden.", 3000)

    # ------------------------------------------------------------ Revised Bridge Mode (2026-11-07)
    def _apply_revised_mode(self):
        """Label every surface with the approved revision and disable the commands that read
        the original bridge CSV files (display only; the model and its file are not changed)."""
        rev = wrf.APPROVED_REVISIONS[self.data.revision]
        name = self.data.metadata.get("name", rev.revision)
        self.viewport_header.setText(f"{rev.label}   ·   {name}   ·   geometry file "
                                     f"{self.data.source_path}")
        self.viewport_header.setToolTip(
            f"{rev.label}. Approved conceptual revised geometry read from {self.data.source_path} "
            f"(read only; file SHA-256 {self.data.source_sha256}, digest {rev.geometry_digest}). "
            f"Support locations: nodes {', '.join(map(str, self.data.supports))}.")
        self.viewport_header.setStyleSheet(f"background: {STEEL}; color: #ffffff; font-weight: 700; "
                                           f"padding: 4px 8px;")
        self.status_badge.setText(f"CONCEPTUAL REVISED BRIDGE MODEL ({rev.revision})")
        self.status_badge.setToolTip(f"Revised Bridge Mode: {rev.label} — {self.data.source_path}")
        self.status_badge.setStyleSheet(f"background: {STEEL}; color: #ffffff; font-weight: 700;")
        self.status_model.setText(f"{name} (conceptual revised bridge model {rev.revision}; "
                                  "not verified as-built)")
        self.explorer_dock.setWindowTitle(f"MODEL EXPLORER — CONCEPTUAL REVISED BRIDGE ({rev.revision})")
        self.tables_dock.setWindowTitle(f"TABLES — CONCEPTUAL REVISED BRIDGE ({rev.revision})")
        for key, why in BRIDGE_ONLY_COMMANDS.items():
            b = self.ribbon.buttons[key]
            b.setEnabled(False)
            b.setProperty("available", False)
            b.setToolTip(REVISED_DISABLED_PREFIX + why)

    def load_demo_displacements(self):
        """Temporary (DEMO_ENABLED): synthetic data, always labelled as demo data."""
        import workbench_demo_results as demo
        response, context = demo.build_demo(sorted(self.data.node_rows), self.data.supports)
        return self.set_displacement_results(response, context, wres.SOURCE_DEMO)

    def _add_disp_diag(self, text, colour):
        it = QListWidgetItem(text)
        it.setForeground(QColor(colour))
        self._diag_row(it)
        self.diagnostics.addItem(it)
        self._disp_diag_items.append(it)

    def show_controls(self):
        self._notify("Controls", self.help.text())

    def show_about(self):
        self._notify("About", "Sydney Harbour Bridge Workbench — geometry viewer with read-only "
                     "inspection, data-integrity, readiness and definition-inventory tools.\n"
                     "Original interface; no structural solver is integrated.\n"
                     f"{STATUS}\n\nFallback dashboard: bridge_dashboard.py (unchanged).")

    def show_overview(self):
        for d in (self.explorer_dock, self.diag_dock):
            d.setVisible(True)
        self.statusBar().showMessage("Bridge Model: explorer and diagnostics shown.", 4000)

    def show_geometry(self):
        self.tables_dock.setVisible(True)
        self.viewer.canvas.native.setFocus()
        self.statusBar().showMessage("Geometry: 3D viewport focused.", 4000)

    def focus_filter(self):
        self.explorer_dock.setVisible(True)
        self.tree_filter.setFocus()

    def clear_filter(self):
        self.tree_filter.clear()

    def toggle_node_ids(self):
        self.viewer.node_labels.visible = not self.viewer.node_labels.visible
        self.viewer.canvas.update()

    def toggle_member_ids(self):
        self.viewer.member_labels.visible = not self.viewer.member_labels.visible
        self.viewer.canvas.update()

    # ------------------------------------------------------------ display (Phase 3.2)
    def _legend_html(self, hidden):
        parts = []
        for g, n, c in core.legend_entries(self.data):
            if g in hidden:
                parts.append(f'<span style="color:{theme.DISABLED}">&#9633;&nbsp;{g}&nbsp;({n}) '
                             f'hidden</span>')
            else:
                parts.append(f'<span style="color:{c}">&#9632;</span>&nbsp;{g}&nbsp;({n})')
        prefix = ""
        if getattr(self, "display", None) is not None and self.display.deformed_active:
            prefix = ('<span style="color:#c8c8c8">&#9632;</span>&nbsp;original geometry (light grey)'
                      '&nbsp;&nbsp;<span style="color:#ed6b00">&#9632;</span>&nbsp;deformed shape '
                      '(orange)&nbsp;&nbsp;·&nbsp;&nbsp;')
        return prefix + "Member groups:  " + "   ".join(parts)

    def _refresh_display(self, message=None):
        """Redraw after a visibility change.  Camera, selection, tables and
        source data are not touched."""
        self.display.apply_points()
        self._apply_highlight(self.selection, force=True)
        self.display.render_deformed()                    # 2026-11-07: same group mask
        self.display.render_reactions()                   # 2026-11-07: follow the support markers
        self._show_props(self.selection)
        self.legend.setText(self._legend_html(self.display.hidden))
        self.display_group.sync(self.display.hidden, self.display.triad_visible)
        if message:
            self.statusBar().showMessage(message, 3000)

    def set_group_visible(self, group, visible):
        if self.display.set_group_visible(group, visible):
            self._refresh_display(f"{group} {'shown' if visible else 'hidden'} (display only)")
        else:
            self.display_group.sync(self.display.hidden, self.display.triad_visible)

    def show_all_groups(self):
        self.display.show_all_groups()
        self._refresh_display("All member groups shown")

    def set_triad_visible(self, visible):
        self.display.set_triad_visible(visible)
        self.display_group.sync(self.display.hidden, self.display.triad_visible)
        self.viewer.canvas.update()
        self.statusBar().showMessage(f"Axis triad {'shown' if visible else 'hidden'}", 3000)

    def restore_display(self):
        """Restore Display: all groups and the axis triad visible.  Unlike Reset
        View it does not touch the camera; the selection is kept."""
        self.display.show_all_groups()
        self.display.set_triad_visible(True)
        self._refresh_display("Display restored (all member groups and the axis triad shown)")

    def toggle_legend(self):
        self.legend.setVisible(self.legend.isHidden())

    # ------------------------------------------------------------ framing
    FILL_W, FILL_H = 0.90, 0.86     # share of the canvas the bridge may occupy

    def _on_camera_touched(self, event=None):
        self._camera_touched = True
        self._update_view_ui()

    def _on_canvas_resize(self, event=None):
        # VisPy updates the view rectangle after this event; fit one event-loop
        # turn later (and only once per burst of resizes) so the transform is current.
        if not self._frame_pending:
            self._frame_pending = True
            QTimer.singleShot(0, self._deferred_frame)

    def _deferred_frame(self):
        self._frame_pending = False
        self.frame_bridge(apply=not self._camera_touched)

    def _orientation(self, name):
        d = self._viewer_camera
        base = {"fov": d["fov"], "up": d["up"]}
        if name == "default":
            return dict(base, azimuth=d["azimuth"], elevation=d["elevation"])
        if name in wcam.VIEWS:
            v = wcam.VIEWS[name]
            return dict(base, azimuth=v["azimuth"], elevation=v["elevation"])
        return dict(self._custom_orientation)

    def _fit(self, name):
        d = self._viewer_camera
        return wcam.fit(self.viewer, self._frame_points, self._orientation(name),
                        d["center"], d["scale_factor"], self.FILL_W, self.FILL_H)

    def _store_default(self, state):
        # Compatibility: keep the viewer's own reset_camera() equal to Reset View.
        self.viewer._camera_defaults = dict(self._viewer_camera, center=state["center"],
                                            scale_factor=state["scale_factor"])

    def frame_bridge(self, apply=True):
        """Fit every node (and the axis triad) inside FILL_W x FILL_H of the
        canvas for the current view.  Display only.  apply=False refreshes the
        stored default framing but keeps the user's camera."""
        default = self._fit("default")
        if default is None:
            return None
        self._store_default(default)
        if apply:
            state = default if self.current_view == "default" else self._fit(self.current_view)
            if state is not None:
                wcam.apply_state(self.viewer.view.camera, state, up=self._viewer_camera["up"])
        self.viewer.canvas.update()
        return self.viewer._camera_defaults

    # ------------------------------------------------------------ view commands
    def show_view(self, name):
        """Apply a standard view ("isometric", "front", "side", "top"), the
        default view, or the stored custom direction, fitted to the canvas.
        Resizes keep refitting it until the user moves the camera."""
        state = self._fit(name)
        if state is None:
            self.statusBar().showMessage("View unchanged: the viewport is not ready.", 3000)
            return False
        if name == "default":
            self._store_default(state)
        wcam.apply_state(self.viewer.view.camera, state, up=self._viewer_camera["up"])
        self.current_view = name
        self._camera_touched = False
        self._update_view_ui()
        self.viewer.canvas.update()
        return True

    def reset_view(self):
        """Reset View / key R: the original default orientation, fitted."""
        return self.show_view("default")

    def fit_view(self):
        """Fit View: keep the current viewing direction, fit the whole bridge."""
        cam = self.viewer.view.camera
        d = self._viewer_camera
        name = wcam.view_name_for(cam)
        if name is None and abs(cam.azimuth - d["azimuth"]) < 1e-6 \
                and abs(cam.elevation - d["elevation"]) < 1e-6:
            name = "default"
        if name is None:
            self._custom_orientation = {"azimuth": float(cam.azimuth),
                                        "elevation": float(cam.elevation),
                                        "fov": float(cam.fov), "up": d["up"]}
            name = "custom"
        return self.show_view(name)

    def _update_view_ui(self):
        label = {"default": "Default", "custom": "Custom direction"}.get(
            self.current_view, wcam.VIEWS.get(self.current_view, {}).get("label", ""))
        self.status_view.setText(f"View: {label}" + (" · adjusted" if self._camera_touched
                                                      else " · fitted"))
        for name, v in wcam.VIEWS.items():
            on = self.current_view == name and not self._camera_touched
            for btn in (self.ribbon.buttons.get(f"View/{v['label']}"),
                        self.view_cube.buttons.get(name)):
                if btn is None or btn.property("currentView") == on:
                    continue
                btn.setProperty("currentView", on)
                btn.style().unpolish(btn)
                btn.style().polish(btn)

    # ------------------------------------------------------------ title bar
    def showEvent(self, event):
        super().showEvent(event)
        self.title_bar_result = theme.apply_title_bar(int(self.winId()))

    def _on_color_scheme_changed(self, *_):
        # Qt re-applies the system (dark/light) caption when Windows' scheme changes
        if self.isVisible():
            self.title_bar_result = theme.apply_title_bar(int(self.winId()))

    def closeEvent(self, event):
        try:
            QApplication.instance().styleHints().colorSchemeChanged.disconnect(
                self._on_color_scheme_changed)
        except (TypeError, RuntimeError):
            pass
        try:
            self.viewer.close()
        except Exception:  # noqa: BLE001 - best effort
            pass
        super().closeEvent(event)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Sydney Harbour Bridge Workbench (Phase 2)")
    p.add_argument("--auto-close", type=float, default=0.0, help="close after N seconds")
    p.add_argument("--benchmark", metavar="GEOMETRY.json", default=None,
                   help="Benchmark Model Mode: open a synthetic bridge-geometry/1 file instead of "
                        "the Sydney Harbour Bridge (read only)")
    p.add_argument("--revised", metavar="GEOMETRY.json", default=None,
                   help="Revised Bridge Mode: open an APPROVED conceptual revised bridge geometry "
                        "(exact file SHA-256 and geometry digest; currently R1, "
                        "geometry_revisions/sydney_harbour_bridge_R1.geometry.json), read only")
    args = p.parse_args(argv)
    if args.benchmark is not None and args.revised is not None:
        print("--benchmark and --revised cannot be combined", file=sys.stderr)
        return 2
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Sydney Harbour Bridge Workbench")
    try:
        w = (BridgeWorkbench(revised_path=args.revised) if args.revised is not None
             else BridgeWorkbench(args.benchmark))         # benchmark / bridge call unchanged
    except StartupSourceError as err:                     # Phase 4.1: explain, then exit
        import traceback
        print(f"Workbench start-up failed: {err}", file=sys.stderr)
        traceback.print_exception(err.cause, file=sys.stderr)
        startup_error_box(err).exec()
        return 1
    w.showMaximized()
    if args.auto_close > 0:
        QTimer.singleShot(int(args.auto_close * 1000), w.close)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
