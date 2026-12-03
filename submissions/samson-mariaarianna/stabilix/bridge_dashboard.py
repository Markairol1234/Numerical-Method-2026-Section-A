"""REV03 dashboard showing the Sydney Harbour Bridge GEOMETRY (first stage).

Subclasses the existing REV03 dashboard (rev03/rev3_dashboard_v27.py,
unchanged) and replaces only what is needed to show the bridge geometry:

  * the model comes from bridge_importer (read-only, hash-checked); the
    REV03 solver / Rev. 2 model are NEVER imported, so the cube start-up
    file writes do not happen;
  * the 3D view is the tested bridge_viewer GeometryViewer canvas, embedded
    in the dashboard's existing viewport slot;
  * Solve Model and Validate Model are disabled - no analysis is possible;
  * every panel states GEOMETRY ONLY / NOT ANALYSIS READY and that
    materials, sections, supports and loads are not assigned or verified.

No engineering properties, restraints or loads are assigned.  No solver
(REV03, professor, adapter) is imported or called.

Launch (from this folder):
    python bridge_dashboard.py
    python bridge_dashboard.py --auto-close 10      # closes itself (checks)
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True        # no __pycache__ in protected folders

REV03_DIR = Path(__file__).resolve().parent                # has rev3_dashboard_v27.py
IMPORTER_DIR = Path(__file__).resolve().parent / "bridge_importer"  # has the bridge_importer package
BRIDGE_DIR = Path(__file__).resolve().parent / "sydney_harbour_bridge"
for _p in (REV03_DIR, IMPORTER_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from PyQt6.QtCore import QSize, Qt, QTimer  # noqa: E402
from PyQt6.QtGui import QAction, QPixmap  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtWidgets import (QApplication, QDockWidget, QLabel, QLineEdit,  # noqa: E402
                             QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                             QScrollArea, QSplitter, QTabWidget, QToolBar,
                             QTreeWidgetItem, QTreeWidgetItemIterator, QVBoxLayout,
                             QWidget)

from rev3_dashboard_v27 import M_TO_FT, Rev3Dashboard  # noqa: E402  (unchanged file)
from bridge_importer import GEOMETRY_STATUS, load_model  # noqa: E402
from bridge_viewer.scene_data import STATUS_BANNER, build_scene_data  # noqa: E402

WINDOW_TITLE = "SYDNEY HARBOUR BRIDGE — GEOMETRY VIEW (GEOMETRY ONLY / NOT ANALYSIS READY)"
DISABLED_TEXT = "DISABLED — geometry-only model"
PREVIEW_LABEL = "Bridge reference preview (source preview_3d.png)"
NOT_VERIFIED = ("Materials, sections, support restraints and loads are NOT assigned "
                "or verified. No structural analysis is available.")
COVERAGE = ("Conceptual arch span only (x 0–503 m). Approach spans are not "
            "modelled; pylons are visual outlines only (not structural).")
# Placeholder tabs for later stages: they state what is missing, never data.
RIGHT_TAB_TEXT = {
    "Load Cases": ("LOAD CASES — none defined.\n\n"
                   "Required before any analysis: sourced dead, superimposed dead, live "
                   "wind, temperature and, where applicable, "
                   "seismic loads, with force units.\n\n"
                   "The REV03 demonstration-model load cases (LC1–LC9) do not apply "
                   "to the bridge."),
    "Combinations": ("LOAD COMBINATIONS — none defined.\n\n"
                     "Combinations require the governing design code. The REV03 NSCP 2015 "
                     "factor table was transcribed from a handout and is not verified "
                     "against the printed code; it is not applied here."),
    "Results": ("RESULTS — none.\n\n"
                "Structural analysis is disabled for this geometry-only model. "
                "Displacements, reactions, member forces and design checks will appear "
                "here only after a verified analysis of a fully specified model."),
}


def _is_analysis_control(text: str) -> bool:
    """Solve / Validate controls (whole words, so 'Solver Scope' is kept)."""
    return bool(re.search(r"\b(solve|validate)\b", text, re.IGNORECASE))


class BridgeDashboard(Rev3Dashboard):
    """REV03 dashboard displaying the geometry-only Sydney Harbour Bridge."""

    bridge_source = BRIDGE_DIR

    # ------------------------------------------------------------ data
    def _bridge(self):
        if getattr(self, "_bridge_model", None) is None:
            self._bridge_model = load_model(self.bridge_source)  # read-only
            self._bridge_scene = build_scene_data(self._bridge_model)
        return self._bridge_model, self._bridge_scene

    def load_rev3_model_data(self):
        """Override: bridge geometry only.  Never imports the REV03 solver."""
        model, sd = self._bridge()
        s = model.summary
        bmin, bmax = s["bounds_min"], s["bounds_max"]
        node_records = {n.node_id: {"x": n.x, "y": n.y, "z": n.z}
                        for n in model.nodes.values()}
        member_records = {m.member_id: {"start": m.start_node, "end": m.end_node,
                                        "group": m.group, "section_id": m.section_id,
                                        "material_id": m.material_id,
                                        "length": m.length_m}
                          for m in model.members.values()}
        return {
            "nodes": s["node_count"], "members": s["member_count"], "dof": None,
            "dimensions": [bmax[k] - bmin[k] for k in range(3)],
            "bounds": (bmin, bmax),
            "material": "UNASSIGNED — not verified",
            "section": "UNASSIGNED — not verified",
            "units": "m (length only; force units not defined)",
            "load_cases": None, "combinations": None, "diaphragm": None,
            "scope": STATUS_BANNER,
            "node_records": node_records, "member_records": member_records,
            "groups": s["member_groups"], "supports": [x.node_id for x in model.support_locations],
            "import_errors": len(model.errors), "status": model.status,
            "conventions": dict(model.conventions),
            "metadata": model.metadata or {},
        }

    # ------------------------------------------------------------ panels
    def update_unit_display(self):
        d = self.model_data
        (bmin, bmax) = d["bounds"]
        f, unit = (M_TO_FT, "ft") if self.display_units == "Imperial" else (1.0, "m")
        rng = "  ".join(f"{ax} {bmin[k] * f:.1f}–{bmax[k] * f:.1f}"
                        for k, ax in enumerate("XYZ"))
        self.model_card_value.setText(
            f"{d['nodes']} Nodes  •  {d['members']} Members\n{rng} {unit}")
        self.unit_card_value.setText(
            f"{'Imperial (ft)' if unit == 'ft' else 'Metric (m)'} — lengths only\n"
            "Force units: not defined")
        self.material_card_value.setText(
            f"Material: {d['material']}\nSection: {d['section']}")
        self.load_count_card_value.setText("No loads defined\nNo load combinations")
        err = f"\nIMPORT CHECKS FAILED: {d['import_errors']} error(s)" if d["import_errors"] else ""
        self.scope_card_value.setText(f"{STATUS_BANNER}\nStructural analysis disabled{err}")

    def populate_model_tree(self):
        self.model_tree.clear()
        d = getattr(self, "model_data", {})
        if not d:
            return
        nodes = QTreeWidgetItem([f"Nodes ({d['nodes']})"])
        for nid in sorted(d["node_records"]):
            c = QTreeWidgetItem(nodes, [f"Node {nid}"])
            c.setData(0, Qt.ItemDataRole.UserRole, f"node:{nid}")
        members = QTreeWidgetItem([f"Members ({d['members']}) — by group"])
        by_group = {}
        for mid, rec in sorted(d["member_records"].items()):
            by_group.setdefault(rec["group"] or "UNGROUPED", []).append(mid)
        for g in sorted(by_group):
            gi = QTreeWidgetItem(members, [f"{g} ({len(by_group[g])})"])
            for mid in by_group[g]:
                c = QTreeWidgetItem(gi, [f"Member {mid}"])
                c.setData(0, Qt.ItemDataRole.UserRole, f"member:{mid}")
        supports = QTreeWidgetItem([f"Support locations ({len(d['supports'])}) — restraints TBD"])
        for nid in d["supports"]:
            c = QTreeWidgetItem(supports, [f"Node {nid} — location only, restraint TBD"])
            c.setData(0, Qt.ItemDataRole.UserRole, f"support:{nid}")
        loads = QTreeWidgetItem(["Loads"])
        QTreeWidgetItem(loads, ["None defined"])
        props = QTreeWidgetItem(["Materials / Sections"])
        QTreeWidgetItem(props, ["Materials: UNASSIGNED — not verified"])
        QTreeWidgetItem(props, ["Sections: UNASSIGNED — not verified"])
        for item in (nodes, members, supports, loads, props):
            self.model_tree.addTopLevelItem(item)
        supports.setExpanded(True)
        loads.setExpanded(True)
        props.setExpanded(True)
        members.setExpanded(True)

    def on_model_tree_item_clicked(self, item, column=0):
        token = item.data(0, Qt.ItemDataRole.UserRole)
        if not token or not hasattr(self, "selection_value"):
            return
        kind, _, raw = str(token).partition(":")
        try:
            item_id = int(raw)
        except ValueError:
            return
        d = self.model_data
        f, unit = (M_TO_FT, "ft") if self.display_units == "Imperial" else (1.0, "m")
        if kind in ("node", "support"):
            r = d["node_records"].get(item_id)
            if r is None:
                return
            head = (f"SUPPORT LOCATION — NODE {item_id}\nRestraint: TBD (not assigned)"
                    if kind == "support" else f"NODE {item_id}")
            text = (f"{head}\nX = {r['x'] * f:.3f} {unit}\nY = {r['y'] * f:.3f} {unit}\n"
                    f"Z = {r['z'] * f:.3f} {unit}\n\nConceptual geometry (not as-built)")
        elif kind == "member":
            r = d["member_records"].get(item_id)
            if r is None:
                return
            text = (f"MEMBER {item_id}\nGroup: {r['group']}\n"
                    f"Nodes: {r['start']} → {r['end']}\n"
                    f"Length: {r['length'] * f:.3f} {unit}\n\n"
                    f"Section ID (source): {r['section_id']}\n"
                    f"Material ID (source): {r['material_id']}\n"
                    "Releases: not specified in source")
        else:
            return
        self.selection_value.setText(text)
        self._highlight(kind, item_id)

    # ------------------------------------------------------------ views
    def load_visualization(self, case_name=None):
        """Override: only the bridge's own reference preview image."""
        if not hasattr(self, "model_display"):
            return
        path = self.bridge_source / "preview_3d.png"
        pix = QPixmap(str(path))
        if pix.isNull():
            self.model_display.setText(f"Preview not found:\n{path}")
            return
        self.current_case_value.setText(PREVIEW_LABEL)
        self.update_model_image(pix)

    def _embed_bridge_viewer(self):
        from bridge_viewer.viewer import GeometryViewer
        _, sd = self._bridge()
        self.bridge_viewer = GeometryViewer(sd, size=(900, 640), show=False)
        native = self.bridge_viewer.canvas.native
        self.bridge_viewer.window.takeCentralWidget()      # detach from its host window
        if getattr(self, "viewport_3d", None) is not None:
            layout = self.viewport_3d.parentWidget().layout()
            layout.replaceWidget(self.viewport_3d, native)
            self.viewport_3d.hide()                         # REV03 viewport unused
        else:
            self.model_display.parentWidget().layout().addWidget(native, 1)
        # The dashboard banner/cards already show the status; hide the viewer's
        # own title + status block (crowded at this size), keep legend + help.
        v = self.bridge_viewer
        for t in v._overlay:
            if t is not v.help and t not in v.legend:
                t.visible = False
        native.hide()
        self.view_3d_button.setEnabled(True)

    def _refresh_3d_view(self):
        viewer = getattr(self, "bridge_viewer", None)
        if viewer is not None:
            viewer.canvas.update()

    def _toggle_3d_view(self, checked):
        viewer = getattr(self, "bridge_viewer", None)
        if viewer is None:
            self.view_3d_button.setChecked(False)
            return
        native = viewer.canvas.native
        self.fit_camera_button.setEnabled(checked)
        self.reset_camera_button.setEnabled(checked)
        if checked:
            self.model_display.hide()
            native.show()
            native.setFocus()
            self.current_case_value.setText("3D geometry (bridge_viewer)")
            self.statusBar().showMessage(f"3D geometry view — {STATUS_BANNER}")
        else:
            native.hide()
            self.model_display.show()
            self.load_visualization()
            self.statusBar().showMessage(f"Reference preview — {STATUS_BANNER}")

    def _fit_3d_camera(self):
        if getattr(self, "bridge_viewer", None) is not None:
            self.bridge_viewer.reset_camera()

    def _reset_3d_camera(self):
        self._fit_3d_camera()

    def change_units(self, value):
        """Lengths only: force units are not defined for this model."""
        if isinstance(value, int):
            self.display_units = "Imperial" if value == 1 else "Metric"
        else:
            self.display_units = "Imperial" if str(value).startswith("Imperial") else "Metric"
        self.update_unit_display()
        self.refresh_selection_properties()
        self.statusBar().showMessage(
            f"Display lengths: {'feet' if self.display_units == 'Imperial' else 'metres'} "
            "(force units not defined)")

    # ------------------------------------------------------------ disabled
    def _notify(self, title, text):
        QMessageBox.information(self, title, text)

    def solve_model(self):
        self.solver_status.setText(DISABLED_TEXT)
        self._notify("Solve Model — disabled",
                     f"{STATUS_BANNER}\n\n{NOT_VERIFIED}\n\nNo solver is run.")

    def validate_model(self):
        self.validation_value.setText(DISABLED_TEXT)
        self._notify("Validate Model — disabled",
                     f"{STATUS_BANNER}\n\nThe REV03 test suite applies to the cube model "
                     "and is not run from this dashboard.")

    def reload_solver(self):
        self.refresh_model_information()
        self.populate_model_tree()
        self.statusBar().showMessage(f"Bridge geometry reloaded — {STATUS_BANNER}")

    def show_analysis_results(self):
        self._notify("Analysis Results", f"No analysis results.\n\n{STATUS_BANNER}\n\n{NOT_VERIFIED}")

    def show_model_information(self):
        d = self.model_data
        md = d["metadata"]
        conv = d["conventions"]
        self._notify("Model Information", "\n".join([
            "SYDNEY HARBOUR BRIDGE — GEOMETRY ONLY", "",
            f"Nodes: {d['nodes']}   Members: {d['members']}",
            f"Member groups: {len(d['groups'])}",
            f"Support locations: {len(d['supports'])} (restraints TBD)", "",
            f"Coverage: {COVERAGE}",
            f"Source folder: {self.bridge_source}",
            f"Source classification: {md.get('classification', 'not stated')}",
            f"Cited sources: {', '.join(md.get('source_urls', [])) or 'none'}",
            f"Units: {conv.get('length_unit', 'UNKNOWN')} (length); "
            f"vertical axis {conv.get('vertical_axis', 'UNKNOWN')} (inferred from metadata)",
            f"Importer status: {d['status']}", "", NOT_VERIFIED]))

    def show_solver_scope(self):
        self._notify("Solver Scope", f"{STATUS_BANNER}\n\nDISPLAY ONLY: bridge geometry, counts, "
                     f"coverage and source.\n\nDISABLED: Solve, Validate, any structural "
                     f"analysis, results.\n\n{NOT_VERIFIED}")

    def show_about(self):
        self._notify("About", "REV03 dashboard — Sydney Harbour Bridge geometry view "
                     "(first stage, development build).\n\n"
                     "Original REV03 dashboard: rev03_dashboard_v27.py (unchanged).\n"
                     f"{STATUS_BANNER}")

    def open_project(self):
        self._notify("Bridge Data", f"Geometry source (read-only):\n{self.bridge_source}")

    # ------------------------------------------------------------ setup
    def __init__(self):
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)
        for lbl in self.findChildren(QLabel):
            t = lbl.text()
            if t == "CUBE STRUCTURAL MODEL":
                lbl.setText("SYDNEY HARBOUR BRIDGE — GEOMETRY")
                self.banner = QLabel(f"⚠ {STATUS_BANNER}\n{NOT_VERIFIED}\n{COVERAGE}")
                self.banner.setObjectName("geometryBanner")
                self.banner.setWordWrap(True)
                self.banner.setStyleSheet("color: #ff6b6b; font-weight: bold; padding: 4px;")
                lbl.parentWidget().layout().insertWidget(1, self.banner)
            elif t.startswith("Pinned Supports"):
                lbl.setText(f"{len(self.model_data['supports'])} support locations "
                            f"(nodes {', '.join(map(str, self.model_data['supports']))})\n"
                            "Restraints: TBD — not assigned")
        self.solver_status.setText(DISABLED_TEXT)
        self.validation_value.setText(DISABLED_TEXT)
        self.unit_combo.blockSignals(True)
        self.unit_combo.setItemText(0, "Metric (m) — lengths only")
        self.unit_combo.setItemText(1, "Imperial (ft) — lengths only")
        self.unit_combo.blockSignals(False)
        # Disable every Solve / Validate / View Results control: menu actions,
        # toolbar actions ("▶  Solve", "✓  Validate") and the right-panel
        # push buttons.  (First version matched startswith("Solve") and missed
        # the toolbar and push-button labels, which start with a symbol.)
        for act in self.findChildren(QAction):
            name = act.text().replace("&", "")
            if _is_analysis_control(name):
                act.setEnabled(False)
                act.setToolTip(DISABLED_TEXT)
            elif "about rev3" in name.lower():
                act.setText("About")
        # v27's stylesheet has no :disabled style, so disabled controls looked
        # active in the real window; grey them out and label them explicitly.
        grey = ("color: #6b7280; background-color: #1f242c; "
                "border: 1px solid #343b45;")
        for btn in self.findChildren(QPushButton):
            if _is_analysis_control(btn.text()) or "view results" in btn.text().lower():
                btn.setEnabled(False)
                btn.setToolTip(DISABLED_TEXT)
                btn.setText(f"{btn.text()}  (disabled)")
                btn.setStyleSheet(f"QPushButton:disabled {{ {grey} }}")
        for bar in self.findChildren(QToolBar):
            bar.setStyleSheet(f"QToolButton:disabled {{ {grey} }}")
        self.visualization_combo.blockSignals(True)
        self.visualization_combo.clear()
        self.visualization_combo.addItem(PREVIEW_LABEL)
        self.visualization_combo.blockSignals(False)
        self.load_visualization()
        self._embed_bridge_viewer()
        self.view_3d_button.setChecked(True)               # 3D geometry by default
        self._improve_ui()                                 # stage 2: UI-only layout
        self.statusBar().showMessage(f"Sydney Harbour Bridge geometry — {STATUS_BANNER}")

    # ------------------------------------------------------------ stage 2 UI
    def _improve_ui(self):
        """UI-only improvements (no data, solver or status changes)."""
        v = self.bridge_viewer
        # 1. In-canvas legend and help are replaced by Qt widgets below the
        #    viewport (they overlapped the bridge / were clipped).
        for t in v._overlay:
            t.visible = False
        center_layout = self.model_display.parentWidget().layout()
        self.legend_label = QLabel(self._legend_html())
        self.legend_label.setObjectName("groupLegend")
        self.legend_label.setWordWrap(True)
        self.legend_label.setTextFormat(Qt.TextFormat.RichText)
        self.help_label = QLabel("3D: left-drag rotate  ·  wheel / right-drag zoom  ·  "
                                 "Shift + left-drag pan  ·  R reset  ·  N node IDs  ·  "
                                 "M member IDs  ·  click a node or member in the explorer "
                                 "to highlight it")
        self.help_label.setObjectName("viewportHelp")
        self.help_label.setWordWrap(True)
        self.help_label.setStyleSheet("color: #9aa4b2; font-size: 11px;")
        center_layout.addWidget(self.legend_label)
        center_layout.addWidget(self.help_label)
        self.banner.setStyleSheet("color: #ff6b6b; font-weight: bold; font-size: 11px; "
                                  "padding: 2px 4px; border: 1px solid #5c2b2b; "
                                  "border-radius: 4px;")

        # 2. Larger central workspace; tighter default camera framing for the
        #    wide embedded viewport (display-only; coordinates unchanged).
        splitter = self.findChild(QSplitter)
        if splitter is not None:
            splitter.setSizes([270, 1100, 330])
        self.model_display.setMinimumSize(400, 300)
        v._camera_defaults["scale_factor"] = 0.85 * max(v.sd.extent, 1.0)
        v.reset_camera()

        # 3. Model explorer: filter box + resizable tree / selection split.
        left_layout = self.model_tree.parentWidget().layout()
        selection_frame = self.selection_value.parentWidget()
        idx = left_layout.indexOf(self.model_tree)
        self.tree_filter = QLineEdit()
        self.tree_filter.setPlaceholderText("Filter explorer (e.g. HANGER, Node 204)")
        self.tree_filter.setClearButtonEnabled(True)
        self.tree_filter.textChanged.connect(self._filter_tree)
        left_layout.insertWidget(idx, self.tree_filter)
        left_layout.removeWidget(self.model_tree)
        left_layout.removeWidget(selection_frame)
        self.left_split = QSplitter(Qt.Orientation.Vertical)
        self.left_split.addWidget(self.model_tree)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(selection_frame)
        self.left_split.addWidget(scroll)
        self.left_split.setSizes([520, 240])
        self.left_split.setChildrenCollapsible(False)
        left_layout.insertWidget(idx + 1, self.left_split, 1)
        self.selection_value.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)

        # 4. Right side organised into tabs for future loads / combinations /
        #    results (existing cards move unchanged into the Model tab).
        title = next(l for l in self.findChildren(QLabel) if l.text() == "ANALYSIS DASHBOARD")
        right_layout = title.parentWidget().layout()
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        items = []
        while right_layout.count():
            items.append(right_layout.takeAt(0))
        for it in items:
            w = it.widget()
            if w is title:
                continue
            if w is not None:
                page_layout.addWidget(w)
            elif it.layout() is not None:
                lay = it.layout()
                lay.setParent(None)
                page_layout.addLayout(lay)
            else:
                page_layout.addItem(it)
        model_scroll = QScrollArea()
        model_scroll.setWidgetResizable(True)
        model_scroll.setWidget(page)
        self.right_tabs = QTabWidget()
        self.right_tabs.addTab(model_scroll, "Model")
        for name, text in RIGHT_TAB_TEXT.items():
            lbl = QLabel(text)
            lbl.setWordWrap(True)
            lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            lbl.setObjectName(f"tab{name.replace(' ', '')}")
            lbl.setStyleSheet("padding: 8px;")
            self.right_tabs.addTab(lbl, name)
        title.setText("MODEL & ANALYSIS")
        right_layout.addWidget(title)
        right_layout.addWidget(self.right_tabs, 1)

        # 5. Bottom diagnostics / warnings dock.
        self.diagnostics_list = QListWidget()
        self.diagnostics_list.setObjectName("diagnosticsList")
        # compact rows (inherited v27 list padding showed only ~2 lines)
        self.diagnostics_list.setStyleSheet(
            "QListWidget#diagnosticsList { font-size: 11px; }"
            "QListWidget#diagnosticsList::item { padding: 1px 6px; margin: 0px; }")
        colours = {"STATUS": "#ff6b6b", "WARNING": "#f0b429", "ERROR": "#ff6b6b",
                   "INFO": "#9aa4b2"}
        for sev, text in self._diagnostics():
            item = QListWidgetItem(f"[{sev}] {text}")
            item.setForeground(QColor(colours.get(sev, "#c9d1d9")))
            item.setSizeHint(QSize(0, 20))          # compact fixed row height
            self.diagnostics_list.addItem(item)
        self.diagnostics_dock = QDockWidget("DIAGNOSTICS / WARNINGS", self)
        self.diagnostics_dock.setObjectName("diagnosticsDock")
        self.diagnostics_dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self.diagnostics_dock.setWidget(self.diagnostics_list)
        self.diagnostics_list.setMinimumHeight(90)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.diagnostics_dock)
        self.resizeDocks([self.diagnostics_dock], [130], Qt.Orientation.Vertical)

    def _legend_html(self):
        _, sd = self._bridge()
        parts = []
        for g, c in sd.group_colors.items():
            hexc = "#{:02x}{:02x}{:02x}".format(*(int(255 * x) for x in c[:3]))
            n = sd.member_groups.count(g)
            parts.append(f'<span style="color:{hexc}">&#9632;</span>&nbsp;{g}&nbsp;({n})')
        return "Member groups: " + " &nbsp;&nbsp; ".join(parts)

    def _diagnostics(self):
        model, _ = self._bridge()
        d = self.model_data
        n_mem = d["members"]
        un_sec = sum(1 for r in d["member_records"].values() if r["section_id"] == "UNASSIGNED")
        un_mat = sum(1 for r in d["member_records"].values() if r["material_id"] == "UNASSIGNED")
        out = [("STATUS", f"{STATUS_BANNER} (importer status {d['status']})"),
               ("WARNING", f"Sections UNASSIGNED for {un_sec} of {n_mem} members"),
               ("WARNING", f"Materials UNASSIGNED for {un_mat} of {n_mem} members"),
               ("WARNING", f"Support restraints TBD at {len(d['supports'])} locations "
                           f"(nodes {', '.join(map(str, d['supports']))})"),
               ("WARNING", "No load cases or load combinations defined; force units not defined"),
               ("WARNING", "Connection fixity / member end releases not specified in source"),
               ("INFO", COVERAGE),
               ("INFO", "Units: metres (from metadata); vertical axis Z inferred from metadata text"),
               ("INFO", f"Source classification: "
                        f"{d['metadata'].get('classification', 'not stated')}"),
               ("INFO", "Solve / Validate / View Results disabled; no solver module is imported")]
        for issue in model.issues:
            out.append((issue.severity, f"importer {issue.check}: {issue.message}"))
        return out

    def _filter_tree(self, text):
        text = text.strip().lower()
        it = QTreeWidgetItemIterator(self.model_tree)
        all_items = []
        while it.value():
            all_items.append(it.value())
            it += 1

        def matches(item):
            if not text or text in item.text(0).lower():
                return True
            return any(matches(item.child(k)) for k in range(item.childCount()))

        for item in all_items:
            parent_match = False
            p = item.parent()
            while p is not None:
                if text and text in p.text(0).lower():
                    parent_match = True
                p = p.parent()
            item.setHidden(not (matches(item) or parent_match))
            if text and matches(item) and item.childCount():
                item.setExpanded(True)

    def _highlight(self, kind, item_id):
        """Highlight a member (others dimmed) or node in the 3D view."""
        v = getattr(self, "bridge_viewer", None)
        if v is None:
            return
        sd = v.sd
        cols = sd.segment_colors().copy()
        if kind == "member" and item_id in sd.member_ids:
            k = sd.member_ids.index(item_id)
            cols[:, 3] = 0.25
            cols[2 * k:2 * k + 2] = (1.0, 0.0, 1.0, 1.0)
        v.lines.set_data(color=cols)
        if not hasattr(self, "_selection_marker"):
            from vispy import scene
            self._selection_marker = scene.visuals.Markers(parent=v.view.scene)
        if kind in ("node", "support") and item_id in sd.node_ids:
            pos = sd.positions[sd.node_ids.index(item_id)][None, :]
            self._selection_marker.set_data(pos, size=16, face_color=(1, 0, 1, 1),
                                            edge_color=(0, 0, 0, 1), edge_width=1)
            self._selection_marker.visible = True
        else:
            self._selection_marker.visible = False
        self.highlighted = (kind, item_id)
        v.canvas.update()

    def closeEvent(self, event):
        viewer = getattr(self, "bridge_viewer", None)
        if viewer is not None:
            try:
                viewer.close()
            except Exception:  # noqa: BLE001 - closing best-effort
                pass
        super().closeEvent(event)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="REV03 dashboard - Sydney Harbour Bridge geometry")
    p.add_argument("--auto-close", type=float, default=0.0,
                   help="close the window after N seconds (for checks)")
    args = p.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("REV03 Bridge Geometry Dashboard")
    window = BridgeDashboard()
    window.showMaximized()                 # use the full screen for the workspace
    if args.auto_close > 0:
        QTimer.singleShot(int(args.auto_close * 1000), window.close)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
