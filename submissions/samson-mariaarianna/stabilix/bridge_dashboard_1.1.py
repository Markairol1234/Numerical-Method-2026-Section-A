"""bridge_dashboard_1.1.py -- LIVE 3D structural modeling & analysis dashboard.

Transforms the geometry-only Sydney Harbour Bridge dashboard into an
interactive structural modeling environment:

  * Edit nodes / members / supports / loads WHILE the application is running.
  * See every change immediately in the 3D viewport (no restart).
  * Run the frame3d_analysis_1.1 direct-stiffness solver in a background
    worker and visualize results (deformed shape, axial / shear / moment /
    torsion diagrams, reactions) directly on the structure.
  * Undo / redo, save / load, validation warnings.

Launch (from this folder):
    python bridge_dashboard_1.1.py
    python bridge_dashboard_1.1.py --auto-close 10
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

sys.dont_write_bytecode = True

import numpy as np
import qtawesome as qta
from PyQt6.QtCore import Qt, QTimer, QSize
from PyQt6.QtGui import QAction, QColor, QIcon
from PyQt6.QtWidgets import (QApplication, QDockWidget, QDoubleSpinBox,
                             QFormLayout, QHBoxLayout, QInputDialog, QLabel,
                             QMainWindow, QMessageBox, QPushButton, QSizePolicy,
                             QSpinBox, QSplitter, QTabWidget, QTextBrowser,
                             QToolBar, QTreeWidgetItem, QVBoxLayout, QWidget,
                             QComboBox, QGroupBox, QCheckBox)

from editors.result_display import RESULT_FONT_PT, result_number

# --- theme management -------------------------------------------------------
from theme_manager import get_theme_manager

import bridge_dashboard as bd  # noqa: E402  (the unchanged geometry dashboard)
from rev3_dashboard_v27 import Rev3Dashboard  # noqa: E402

# --- new integration modules ------------------------------------------------
from core.structural_model import (StructuralModel, DEFAULT_MATERIAL,
                                   DEFAULT_SECTION, FIXED, PINNED, FREE,
                                   DOF_NAMES, AnalysisResults)
from analysis.frame3d_adapter import solve_static, solve_modal, AnalysisResult
from core.analysis_worker import AnalysisRunner, AnalysisKind
from rendering.structural_viewport import StructuralViewport
from editors.properties_editor import PropertiesEditor
from editors.support_editor import SupportEditor
from editors.load_editor import LoadEditor
from editors.node_properties_editor import NodePropertiesEditor

# --- connection classification ---
from core.connection_classifier import ConnectionClassifier, ConnectionType

# --- material / section library (NSCP 2015) ---
from core.materials_sections_lib import (
    load_materials, load_sections,
    MATERIAL_MAIN, MATERIAL_SECONDARY,
    get_material_for_group, get_section_for_group,
)

WINDOW_TITLE = ("STABILIX — Structural Analysis Software · "
                "Sydney Harbour Bridge (v1.1)")


class BridgeDashboard11(bd.BridgeDashboard):
    """Live structural modeling dashboard.

    Single authoritative model: :attr:`model` (StructuralModel).  The
    viewport, property editors and analysis engine all read from it.
    """

    bridge_source = Path(__file__).resolve().parent / "~3D" / "sydney_harbour_bridge"

    # ------------------------------------------------------------------ init
    def __init__(self, *, classic_ui=False, _ribbon_phase=7):
        # The base Rev3Dashboard.__init__ -> build_ui -> populate_model_tree
        # runs before super() returns, so the live model must exist first.
        from editors.result_palette_dialog import load as load_result_colors

        load_result_colors(self)
        self.model = StructuralModel()
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)

        # --- remove base-class diagnostics / warnings UI ---
        diagnostics_dock = getattr(self, "diagnostics_dock", None)
        if diagnostics_dock is not None:
            self.removeDockWidget(diagnostics_dock)
            diagnostics_dock.setParent(None)
            self.diagnostics_dock = None
        diagnostics_list = getattr(self, "diagnostics_list", None)
        if diagnostics_list is not None:
            diagnostics_list.setParent(None)
            self.diagnostics_list = None

        # --- analysis runner (background thread) ---
        self.analysis_runner = AnalysisRunner()

        # --- live 3D viewport (replaces the GeometryViewer canvas) ---
        self.structural_viewport = None
        self._replace_viewport()

        # --- connection classifier ---
        self.connection_classifier = ConnectionClassifier(self.model)

        # --- editors ---
        self.properties_editor = PropertiesEditor(self.model)
        self.support_editor = SupportEditor(self.model)
        self.load_editor = LoadEditor(self.model)
        self.node_properties_editor = NodePropertiesEditor(self.model)

        # Editors/classifier now exist — finish the viewport wiring.
        self._wire_viewport_extras()

        # --- modeling state ---
        self._pending_member_node = None
        self._group_members_by_group = True  # members grouped by group name in tree

        # --- wire model listener (keeps tree + viewport in sync) ---
        self.model.add_listener(self._on_model_changed)

        # --- populate model from bridge geometry (read-only source data) ---
        self._load_bridge_into_model()

        # --- UI installation ---
        self._install_modeling_tools()
        self._install_editors_docks()
        self._install_bottom_analysis_dock()
        self._setup_load_assignment_dock()
        self.context_properties.bind()
        from editors.model_checks_workspace import ModelChecksWorkspace

        self.model_checks = ModelChecksWorkspace(self)
        for action in self.findChildren(QAction):
            if action.text() in ("Validate Model", "Solve Model"):
                action.setEnabled(True)
                action.setStatusTip("Inspect the live model" if action.text()=="Validate Model" else "Solve the selected live load set")
        from editors.response_workspace import ResponseWorkspace

        self.response_workspace = ResponseWorkspace(self)
        from editors.solver_validation_workspace import SolverValidationWorkspace

        self.solver_validation = SolverValidationWorkspace(self)
        if classic_ui:
            validation_action = self.menuBar().actions()[0].menu().addAction("Independent Solver Validation")
            validation_action.triggered.connect(self.solver_validation.open)
        from editors.calculation_report_workspace import CalculationReportWorkspace

        self.calculation_report = CalculationReportWorkspace(self)
        report_action = self.menuBar().actions()[0].menu().addAction("Automatic Calculation Report")
        report_action.triggered.connect(self.calculation_report.open)
        from editors.drawing_sheet_workspace import DrawingSheetWorkspace

        self.drawing_sheets = DrawingSheetWorkspace(self)
        drawing_action = self.menuBar().actions()[0].menu().addAction("Coordinated Drawing Sheets")
        drawing_action.triggered.connect(self.drawing_sheets.open)
        _wrap_left_as_dock(self)
        self._install_undo_redo()

        # Clear model info tabs from base class (removed from dashboard).
        tabs = getattr(self, "right_tabs", None)
        if tabs is not None:
            while tabs.count():
                tabs.removeTab(0)

        # Hide all remaining model/analysis cards in the right panel
        # (UNIT SYSTEM, MODEL, MATERIAL/SECTION, LOAD FRAMEWORK, etc.)
        # — all model info now lives in the docks; analysis in the bottom dock.
        right_panel = getattr(self, "right_tabs", None)
        if right_panel is not None:
            right_panel = right_panel.parentWidget()
        if right_panel is not None:
            right_panel.hide()
            if right_panel.layout() is not None:
                while right_panel.layout().count():
                    item = right_panel.layout().takeAt(0)
                    w = item.widget()
                    if w is not None:
                        w.hide()
                        w.setParent(None)

        # --- initial views ---
        self.populate_model_tree()

        self.statusBar().showMessage(
            f"Live structural modeling — {len(self.model.nodes)} nodes, "
            f"{len(self.model.members)} members — {bd.STATUS_BANNER}")
        _setup_clean_ui(self)
        from editors.load_calculation_dialog import BridgeAnimation, bridge_window_icon
        self.setWindowIcon(bridge_window_icon())
        if classic_ui:
            menu = self.menuBar()
            menu.setCornerWidget(BridgeAnimation(menu, compact=True), Qt.Corner.TopRightCorner)
        self._theme_mgr = get_theme_manager()
        if not classic_ui:
            self._theme_mgr.apply_to_window(self)
        self._theme_mgr.theme_changed.connect(self._on_theme_changed)
        self._sync_viewport_background()

        if not classic_ui:
            self.setWindowTitle(WINDOW_TITLE)
            self.setMinimumSize(960, 640)
            self.structural_viewport.native.setMinimumSize(180, 140)
            if _ribbon_phase >= 2:
                from bridge_ribbon_ui import BridgeRibbon, BridgeWorkspace
                self.ribbon = BridgeRibbon(self)
                self.setMenuWidget(self.ribbon)
                if _ribbon_phase >= 3:
                    self.workspace = BridgeWorkspace(self, self.ribbon, _ribbon_phase)
        self.displacement_workspace.connect()
        self.response_workspace.connect_view()
        if not hasattr(getattr(self, "workspace", None), "viewport_region"):
            from rendering.fixed_viewport import FixedViewportRegion, float_tool_docks

            old_center = self.takeCentralWidget()
            self.setCentralWidget(self.center_panel)
            self.center_panel.show()
            if old_center is not None and old_center is not self.center_panel:
                old_center.setParent(self)
                old_center.hide()
            float_tool_docks(self)
            self._classic_viewport_region = FixedViewportRegion(
                self, ((self.structural_viewport.native, self.center_layout),)
            )
            self._classic_viewport_timer = QTimer(self)
            self._classic_viewport_timer.setSingleShot(True)
            self._classic_viewport_timer.timeout.connect(self._lock_classic_viewport)

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_classic_viewport_lock()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_classic_viewport_lock()

    def _schedule_classic_viewport_lock(self):
        if hasattr(self, "_classic_viewport_timer") and self._classic_viewport_region.rect is None:
            self._classic_viewport_timer.start(120)

    def _lock_classic_viewport(self):
        from rendering.fixed_viewport import client_rect

        region = self._classic_viewport_region
        if self.isVisible() and region.rect is None:
            rect = client_rect(self.structural_viewport.native, self)
            region.lock(rect.intersected(self.rect()), [rect])

    # ------------------------------------------------------------------ model <-> bridge
    def _load_bridge_into_model(self):
        """Seed the live model from the bridge geometry source.

        Coordinates and connectivity come from the importer; materials /
        sections are assigned per NSCP 2015 member-group rules; supports
        are left as pinned (per source assumptions).
        """
        model, _ = self._bridge()
        if model.errors:
            raise ValueError("Invalid bridge reference geometry: " + "; ".join(issue.message for issue in model.errors))
        self.model.project_metadata["design_site"] = "Cavite City, Philippines"
        self.model.project_metadata["seismic_ground_type"] = "DPWH BSDS Type III (soft ground)"
        self.model.project_metadata["seismic_ground_type_basis"] = (
            "Assumed for analysis at the user's request. Ground profile and characteristic period are unverified."
        )
        self.model.project_metadata["deck_use"] = "Eight road lanes, two rail tracks, footway, and cycleway"

        # Load material and section libraries once.
        mat_lib = load_materials()
        sec_lib = load_sections()

        # Register materials in the live model.
        for mat_name, mat_data in mat_lib.items():
            if mat_name not in self.model.materials:
                self.model.materials[mat_name] = type(
                    self.model.materials[DEFAULT_MATERIAL]
                )(mat_name, mat_data.E, mat_data.G, mat_data.density, getattr(mat_data, "alpha", None))

        # Register sections in the live model.
        for sec_name, sec_data in sec_lib.items():
            if sec_name not in self.model.sections:
                self.model.sections[sec_name] = type(
                    self.model.sections[DEFAULT_SECTION]
                )(
                    sec_name,
                    sec_data.A, sec_data.Iy, sec_data.Iz, sec_data.J,
                )

        for n in model.nodes.values():
            self.model.add_node(n.node_id, n.x, n.y, n.z, record=False)
        for m in model.members.values():
            group = m.group or ""
            mat_name = get_material_for_group(group)
            sec_name = get_section_for_group(group)
            self.model.add_member(
                m.member_id, m.start_node, m.end_node,
                material=mat_name,
                section=sec_name,
                group=group, record=False,
            )
        for loc in model.support_locations:
            if loc.node_id in self.model.nodes:
                self.model.set_support(loc.node_id, PINNED, record=False)
        self.model.revision = 0
        self.model._undo.clear()
        self.model._redo.clear()
        self.model.results.outdated = True

    # ------------------------------------------------------------------ viewport swap
    def _replace_viewport(self):
        """Swap the GeometryViewer canvas for the live StructuralViewport.

        Takes full ownership of the center panel so the 3D model is the
        dominant workspace (title, selector row, model_display and any
        legend/help labels are cleared so nothing overlaps the viewport).
        """
        viewer = getattr(self, "bridge_viewer", None)
        if viewer is not None:
            native = viewer.canvas.native
            native.hide()
            try:
                viewer.close()
            except Exception:  # noqa: BLE001
                pass

        center_panel = self.model_display.parentWidget()
        self.center_panel = center_panel
        self.center_layout = center_panel.layout()

        # Clear every widget from the center panel so nothing overlaps the 3D view.
        while self.center_layout.count():
            item = self.center_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
            elif item.layout() is not None:
                item.layout().setParent(None)

        self.model_display.hide()
        if getattr(self, "viewport_3d", None) is not None:
            self.viewport_3d.hide()
            self.viewport_3d.setParent(None)

        self.structural_viewport = StructuralViewport(self.model, size=(900, 640))
        native = self.structural_viewport.native
        # Force the VisPy canvas to expand and fill the entire center panel.
        native.setSizePolicy(QSizePolicy.Policy.Expanding,
                             QSizePolicy.Policy.Expanding)
        native.setMinimumSize(400, 300)
        self.center_layout.addWidget(native, 1)
        self.center_layout.setContentsMargins(0, 0, 0, 0)
        self.center_layout.setSpacing(0)
        if self.center_panel is not None:
            self.center_panel.setContentsMargins(0, 0, 0, 0)
            if self.center_panel.layout() is not None:
                self.center_panel.layout().setContentsMargins(0, 0, 0, 0)
                self.center_panel.layout().setSpacing(0)

        # Legend + help below the viewport (no stretch, compact).
        if getattr(self, "legend_label", None) is not None:
            self.center_layout.addWidget(self.legend_label, 0)
        if getattr(self, "help_label", None) is not None:
            self.center_layout.addWidget(self.help_label, 0)

        native.show()
        self.view_3d_button.setChecked(True)
        self.fit_camera_button.setEnabled(True)
        self.reset_camera_button.setEnabled(True)
        # Rewire fit/reset buttons.
        try:
            self.fit_camera_button.clicked.disconnect()
        except TypeError:
            pass
        try:
            self.reset_camera_button.clicked.disconnect()
        except TypeError:
            pass
        self.fit_camera_button.clicked.connect(self.structural_viewport.fit_camera)
        self.reset_camera_button.clicked.connect(self.structural_viewport.reset_camera)
        # Defer rebuild + fit until the widget has a real size (avoids
        # "misplaced" model on first draw).
        QTimer.singleShot(0, self._post_viewport_show)

        # Wire classifier / node-selection signals if the objects already
        # exist (guarded; re-wired after the editors are constructed).
        self._wire_viewport_extras()

    def _wire_viewport_extras(self) -> None:
        """Connect classifier and node-selection signals when available."""
        vp = getattr(self, "structural_viewport", None)
        if vp is None:
            return
        classifier = getattr(self, "connection_classifier", None)
        if classifier is not None and hasattr(vp, "set_connection_classifier"):
            try:
                vp.set_connection_classifier(classifier)
            except Exception:  # noqa: BLE001
                pass
        editor = getattr(self, "node_properties_editor", None)
        if editor is not None:
            for sig_name, slot_name in (("node_selected", "select_node"),
                                        ("member_selected", "clear")):
                sig = getattr(vp, sig_name, None)
                slot = getattr(editor, slot_name, None)
                if sig is None or slot is None:
                    continue
                try:
                    sig.connect(slot)
                except TypeError:  # already connected
                    pass

    def _post_viewport_show(self):
        """Fit camera once the viewport has a real on-screen size."""
        self.structural_viewport.rebuild()
        if not hasattr(getattr(self,"workspace",None),"mdi"):
            self.structural_viewport.fit_camera()

    # ------------------------------------------------------------------ theme integration
    def _sync_viewport_background(self) -> None:
        """Sync the VisPy viewport background with the active theme.

        Does not touch camera, geometry, or any solver state.
        """
        vp = getattr(self, "structural_viewport", None)
        if vp is None or getattr(vp, "canvas", None) is None:
            return
        vp.canvas.bgcolor = self._theme_mgr.viewport_bg
        vp.set_grid_theme(self._theme_mgr.is_dark)

    def _on_theme_changed(self, dark: bool) -> None:
        """Handle live theme switch.

        Re-applies the central stylesheet to the window, syncs the VisPy
        viewport background, and refreshes toolbar icons.  The solver,
        model data, and camera are untouched.
        """
        self._theme_mgr.apply_to_window(self)
        self._sync_viewport_background()
        # Refresh toolbar icon colours for the new theme.
        self._refresh_toolbar_icons()
        # Force a repaint of the viewport.
        vp = getattr(self, "structural_viewport", None)
        if vp is not None:
            try:
                vp.canvas.update()
            except Exception:
                pass

    def _update_theme_button(self) -> None:
        """Update the theme switcher icon/label to reflect the active theme."""
        btn = getattr(self, "btn_theme", None)
        if btn is None:
            return
        mgr = get_theme_manager()
        if mgr.is_dark:
            btn.setIcon(qta.icon("fa6s.moon", color=mgr.color("primary_text")))
            btn.setText("Dark Mode")
            btn.setToolTip("Switch to Light Mode")
            btn.setChecked(False)
            btn.setProperty("_theme_icon_name", "fa6s.moon")
        else:
            btn.setIcon(qta.icon("fa6s.sun", color=mgr.color("primary_text")))
            btn.setText("Light Mode")
            btn.setToolTip("Switch to Dark Mode")
            btn.setChecked(True)
            btn.setProperty("_theme_icon_name", "fa6s.sun")

    def _toggle_theme_btn(self) -> None:
        """Toggle the theme via the theme switcher button."""
        self._theme_mgr.toggle_theme()
        self._update_theme_button()

    def _refresh_toolbar_icons(self) -> None:
        """Update toolbar icon colours to match the active theme."""
        icon_color = self._theme_mgr.color("primary_text")
        toolbar = self.findChild(QToolBar)
        if toolbar is None:
            return
        for btn in toolbar.findChildren(QPushButton):
            try:
                name = btn.property("_theme_icon_name")
                if name:
                    btn.setIcon(qta.icon(name, color=icon_color))
            except Exception:
                pass


    def _toggle_float_viewport(self, checked: bool):
        if hasattr(self, "_classic_viewport_region"):
            self.btn_float_viewport.setChecked(False)
            self.statusBar().showMessage("The 3D viewport is fixed in the main window.")
            return
        """Float the 3D viewport in its own window, or dock it back."""
        if checked:
            self._float_viewport()
        else:
            self._dock_viewport()

    def _float_viewport(self):
        """Detach the viewport native canvas into a separate top-level window."""
        native = self.structural_viewport.native
        # Remove from center layout.
        if self.center_layout is not None:
            self.center_layout.removeWidget(native)
        native.hide()

        self.float_window = QMainWindow()
        self.float_window.setWindowTitle("3D Structural Viewport — Floating")
        self.float_window.setCentralWidget(native)
        native.show()
        self.float_window.resize(900, 640)

        # If the user closes the floating window with the X button,
        # redock the viewport and reset the toggle button.
        def _on_float_close(event):
            self.btn_float_viewport.setChecked(False)
            self.btn_float_viewport.setText("Float 3D View")
            self.float_window = None
            self.center_layout.insertWidget(0, native, 1)
            native.show()
            self.statusBar().showMessage("3D viewport redocked")

            event.accept()

        self.float_window.closeEvent = _on_float_close
        self.float_window.show()
        self.btn_float_viewport.setChecked(True)
        self.btn_float_viewport.setText("Dock 3D View")
        self.statusBar().showMessage("3D viewport floated — drag the window to move it")

    def _dock_viewport(self):
        """Dock the floating viewport back into the main window."""
        native = self.structural_viewport.native
        if getattr(self, "float_window", None) is not None:
            self.float_window.close()
            self.float_window = None
        # Re-add to center layout.
        if self.center_layout is not None and self.center_layout.indexOf(native) < 0:
            self.center_layout.insertWidget(0, native, 1)
        native.show()
        self.btn_float_viewport.setText("Float 3D View")
        self.statusBar().showMessage("3D viewport docked")

    # ------------------------------------------------------------------ model tree (live)
    def populate_model_tree(self):
        """Rebuild the model explorer from the live StructuralModel.

        Members are grouped by their ``group`` field (e.g. ARCH_CHORD,
        DECK_CHORD, FLOOR_BEAM) so the tree shows counts like
        ``ARCH_CHORD (112 members)``.
        """
        self.model_tree.clear()
        m = self.model

        nodes_item = QTreeWidgetItem([f"Nodes ({len(m.nodes)})"])
        for nid in sorted(m.nodes):
            c = QTreeWidgetItem(nodes_item, [f"Node {nid}"])
            c.setData(0, Qt.ItemDataRole.UserRole, f"node:{nid}")
        self.model_tree.addTopLevelItem(nodes_item)

        # --- Members, grouped by group name ---
        members_item = QTreeWidgetItem([f"Members ({len(m.members)})"])
        grouped: dict[str, list[int]] = {}
        for mid in sorted(m.members):
            mem = m.members[mid]
            g = (mem.group or "UNASSIGNED").strip() or "UNASSIGNED"
            grouped.setdefault(g, []).append(mid)

        if getattr(self, "_group_members_by_group", True) and len(grouped) > 1:
            for g in sorted(grouped):
                g_item = QTreeWidgetItem(members_item, [f"{g} ({len(grouped[g])})"])
                for mid in grouped[g]:
                    mem = m.members[mid]
                    c = QTreeWidgetItem(g_item, [
                        f"Member {mid}  (N{mem.node_i}&#8594;N{mem.node_j})"])
                    c.setData(0, Qt.ItemDataRole.UserRole, f"member:{mid}")
        else:
            for mid in sorted(m.members):
                mem = m.members[mid]
                c = QTreeWidgetItem(members_item, [
                    f"Member {mid}  (N{mem.node_i}&#8594;N{mem.node_j})"])
                c.setData(0, Qt.ItemDataRole.UserRole, f"member:{mid}")
        self.model_tree.addTopLevelItem(members_item)

        supports_item = QTreeWidgetItem([f"Supports ({len(m.supports)})"])
        for nid in sorted(m.supports):
            flags = m.supports[nid]
            c = QTreeWidgetItem(supports_item, [f"Node {nid}  {flags}"])
            c.setData(0, Qt.ItemDataRole.UserRole, f"support:{nid}")
        self.model_tree.addTopLevelItem(supports_item)

        loads_item = QTreeWidgetItem(["Loads"])
        QTreeWidgetItem(loads_item, [f"Nodal loads ({len(m.nodal_loads)})"])
        QTreeWidgetItem(loads_item, [f"Uniform ({len(m.uniform_loads)}) / "
                                     f"Point ({len(m.point_loads)})"])
        self.model_tree.addTopLevelItem(loads_item)

        props_item = QTreeWidgetItem(["Materials / Sections"])
        QTreeWidgetItem(props_item, [f"Materials ({len(m.materials)})"])
        QTreeWidgetItem(props_item, [f"Sections ({len(m.sections)})"])
        self.model_tree.addTopLevelItem(props_item)

        for it in (nodes_item, members_item, supports_item, loads_item, props_item):
            it.setExpanded(True)

        try:
            self.model_tree.itemClicked.disconnect()
        except TypeError:
            pass
        self.model_tree.itemClicked.connect(self.on_model_tree_item_clicked)

    def _toggle_member_grouping(self, checked: bool):
        """Toggle whether members are nested under their group name."""
        self._group_members_by_group = bool(checked)
        self.populate_model_tree()

    def _add_node_quick(self):
        """Open a quick dialog to add a node at an arbitrary position."""
        nid, ok = QInputDialog.getText(self, "Add Node", "Node ID:")
        if not ok or not nid:
            return
        try:
            nid = int(nid)
        except ValueError:
            nid = max(m.node_id for m in self.model.nodes.values()) + 1 if self.model.nodes else 1
        x, ok = QInputDialog.getText(self, "Add Node", "X:", text="0.0")
        if not ok:
            return
        y, ok = QInputDialog.getText(self, "Add Node", "Y:", text="0.0")
        if not ok:
            return
        z, ok = QInputDialog.getText(self, "Add Node", "Z:", text="0.0")
        if not ok:
            return
        self.model.add_node(nid, float(x), float(y), float(z))
        self.populate_model_tree()
        self.structural_viewport.rebuild()

    def _add_member_quick(self):
        """Open a quick dialog to add a member between two nodes."""
        mid, ok = QInputDialog.getText(self, "Add Member", "Member ID:")
        if not ok or not mid:
            return
        try:
            mid = int(mid)
        except ValueError:
            mid = max(m.member_id for m in self.model.members.values()) + 1 if self.model.members else 1
        ni, ok = QInputDialog.getText(self, "Add Member", "Start Node ID:", text="1")
        if not ok:
            return
        nj, ok = QInputDialog.getText(self, "Add Member", "End Node ID:", text="2")
        if not ok:
            return
        try:
            ni = int(ni)
            nj = int(nj)
        except ValueError:
            return
        if ni not in self.model.nodes or nj not in self.model.nodes:
            QMessageBox.warning(self, "Invalid Nodes", "Both node IDs must exist.")
            return
        self.model.add_member(mid, ni, nj)
        self.populate_model_tree()
        self.structural_viewport.rebuild()

    def validate_model(self):
        self.model_checks.open()

    def solve_model(self):
        self._run_static()

    def open_project(self):
        _load_model(self)

    def reload_solver(self):
        self.populate_model_tree()
        self.structural_viewport.rebuild()
        self.statusBar().showMessage("Live model and viewport refreshed.")

    def show_analysis_results(self):
        self.analysis_dock.show()
        self.analysis_tabs.setCurrentWidget(self.results_page)

    def show_solver_scope(self):
        self._notify(
            "Solver Scope",
            "Geometrically linear 3D Euler–Bernoulli frame with six global degrees of freedom per joint "
            "(UX, UY, UZ, RX, RY, RZ). Pin-ended members release end rotations. Tension-only bars "
            "use a load-specific active set. Supports restrain the selected global degrees of freedom.\n\n"
            "The solver uses m, N, Pa, kg and rad. Global Z is up. Member local x runs from i to j. "
            "The member beta angle rotates the local y/z axes about local x. Positive rotations follow "
            "the right-hand rule. Deck stiffness comes from the assigned members and end connections. "
            "The default model has no rigid-diaphragm constraint.\n\n"
            "Static, sampled moving-load and elastic modal results depend on the assigned model and loads. "
            "The default bridge is a conceptual arch-span model with provisional sections and restraints. "
            "Project load applicability, serviceability limits and member capacity require separate verification.\n\n"
            "Current status: bridge numerical results are withheld pending correction of a known "
            "member-orientation (section-axis) issue. Sections and supports are provisional; "
            "member capacity design is not available.",
        )

    def show_about(self):
        self._notify("About", "STABILIX — Structural Analysis Software v1.1\n"
                     "Engineering Structures. Solved.\n\n"
                     "Sydney Harbour Bridge study model. PyQt6 dashboard with VisPy analytical and solid bridge views.")

    def show_model_information(self):
        model = self.model
        self._notify("Model Information", f"Live project revision {model.revision}\n"
                     f"{len(model.nodes)} joints | {len(model.members)} members | {len(model.supports)} support entries\n"
                     f"Reference geometry folder\n{self.bridge_source}")

    def on_model_tree_item_clicked(self, item, column=0):
        token = item.data(0, Qt.ItemDataRole.UserRole)
        if not token:
            return
        kind, _, raw = str(token).partition(":")
        try:
            item_id = int(raw)
        except ValueError:
            return
        if kind == "node":
            self.structural_viewport.select_node(item_id)
            self.properties_editor.select_node(item_id)
            self.support_editor.select_node(item_id)
            self.load_editor.select_node(item_id, self.model.nodes)
            n = self.model.nodes[item_id]
            self._show_selection_text(f"NODE {item_id}\n"
                                      f"X={n.x:.3f}  Y={n.y:.3f}  Z={n.z:.3f}")
        elif kind == "member":
            self.structural_viewport.select_member(item_id)
            self.support_editor.clear()
            self.load_editor.select_member(item_id)
            mem = self.model.members[item_id]
            self._show_selection_text(f"MEMBER {item_id}\n"
                                      f"Node {mem.node_i} -> Node {mem.node_j}\n"
                                      f"Material={mem.material} Section={mem.section}\n"
                                      f"Beta={mem.beta:.2f} deg")
        elif kind == "support":
            self.structural_viewport.select_node(item_id)
            self.support_editor.select_node(item_id)
            self.load_editor.clear()
            self._show_selection_text(f"SUPPORT NODE {item_id}\n"
                                      f"UX UY UZ RX RY RZ = {self.model.supports[item_id]}")
        else:
            return
        self.selection_value.setText(self._last_selection_text)

    def _show_selection_text(self, text):
        self._last_selection_text = text

    # ------------------------------------------------------------------ modeling tools
    def _install_modeling_tools(self):
        """Add a modeling-tools panel to the left side (below the tree)."""
        # After bridge_dashboard._improve_ui, model_tree lives inside
        # self.left_split (a QSplitter) whose parent is the left panel frame.
        splitter = getattr(self, "left_split", None)
        if splitter is not None:
            left_layout = splitter.parentWidget().layout()
        else:
            left_layout = self.model_tree.parentWidget().layout()
        frame = QWidget()
        frame.setObjectName("infoCard")
        fl = QVBoxLayout(frame)
        fl.setSpacing(6)
        fl.setContentsMargins(8, 8, 8, 8)
        title = QLabel("MODELING TOOLS")
        title.setObjectName("cardTitle")
        fl.addWidget(title)

        # Node coordinate editor.
        coord_group = QWidget()
        cg = QFormLayout(coord_group)
        cg.setSpacing(4)
        cg.setContentsMargins(0, 0, 0, 0)
        self.mv_node_spin = QSpinBox(); self.mv_node_spin.setRange(1, 1000000)
        self.mv_x = QDoubleSpinBox(); self.mv_x.setRange(-1e6, 1e6); self.mv_x.setDecimals(3)
        self.mv_y = QDoubleSpinBox(); self.mv_y.setRange(-1e6, 1e6); self.mv_y.setDecimals(3)
        self.mv_z = QDoubleSpinBox(); self.mv_z.setRange(-1e6, 1e6); self.mv_z.setDecimals(3)
        cg.addRow("Node ID", self.mv_node_spin)
        cg.addRow("X", self.mv_x); cg.addRow("Y", self.mv_y); cg.addRow("Z", self.mv_z)
        btn_move = QPushButton("Move Node to Coordinates")
        btn_move.clicked.connect(self._move_node_to_coords)
        cg.addRow(btn_move)
        fl.addWidget(coord_group)

        # Add / delete.
        hb = QHBoxLayout()
        hb.setSpacing(6)
        hb.setContentsMargins(0, 0, 0, 0)
        btn_add_node = QPushButton("Add Node")
        btn_add_node.clicked.connect(self._add_node_dialog)
        btn_del_node = QPushButton("Delete Selected Node")
        btn_del_node.clicked.connect(self._delete_selected_node)
        btn_add_mem = QPushButton("Add Member (2 nodes sel.)")
        btn_add_mem.clicked.connect(self._add_member_between_selected)
        btn_del_mem = QPushButton("Delete Selected Member")
        btn_del_mem.clicked.connect(self._delete_selected_member)
        for b in (btn_add_node, btn_del_node, btn_add_mem, btn_del_mem):
            hb.addWidget(b)
        fl.addLayout(hb)

        # Selection helper.
        sel_h = QHBoxLayout()
        sel_h.setSpacing(6)
        sel_h.setContentsMargins(0, 0, 0, 0)
        self.sel_node_a = QSpinBox(); self.sel_node_a.setRange(1, 1000000)
        self.sel_node_b = QSpinBox(); self.sel_node_b.setRange(1, 1000000)
        sel_h.addWidget(QLabel("Node A"))
        sel_h.addWidget(self.sel_node_a)
        sel_h.addWidget(QLabel("Node B"))
        sel_h.addWidget(self.sel_node_b)
        btn_sel_mem = QPushButton("Select Member A-B")
        btn_sel_mem.clicked.connect(self._select_member_ab)
        sel_h.addWidget(btn_sel_mem)
        fl.addLayout(sel_h)

        left_layout.addWidget(frame)

    def _move_node_to_coords(self):
        nid = self.mv_node_spin.value()
        if nid not in self.model.nodes:
            QMessageBox.warning(self, "Move Node", f"Node {nid} does not exist.")
            return
        self.model.move_node(nid, self.mv_x.value(), self.mv_y.value(),
                             self.mv_z.value(), record=True)
        n = self.model.nodes[nid]
        self.mv_x.setValue(n.x); self.mv_y.setValue(n.y); self.mv_z.setValue(n.z)

    def _add_node_dialog(self):
        nid, ok1 = QInputDialog.getInt(self, "Add Node", "Node ID:", 1, 1, 1000000)
        if not ok1:
            return
        if nid in self.model.nodes:
            QMessageBox.warning(self, "Add Node", f"Node {nid} already exists.")
            return
        x, ok2 = QInputDialog.getDouble(self, "Add Node", "X:", 0.0, -1e6, 1e6, 3)
        if not ok2: return
        y, ok3 = QInputDialog.getDouble(self, "Add Node", "Y:", 0.0, -1e6, 1e6, 3)
        if not ok3: return
        z, ok4 = QInputDialog.getDouble(self, "Add Node", "Z:", 0.0, -1e6, 1e6, 3)
        if not ok4: return
        self.model.add_node(nid, x, y, z, record=True)

    def _delete_selected_node(self):
        nid = self._selected_node_id()
        if nid is None:
            QMessageBox.information(self, "Delete Node",
                                    "Select a node in the explorer.")
            return
        self.model.delete_node(nid, record=True)

    def _add_member_between_selected(self):
        a = self.sel_node_a.value(); b = self.sel_node_b.value()
        if a == b or a not in self.model.nodes or b not in self.model.nodes:
            QMessageBox.warning(self, "Add Member",
                                "Pick two valid distinct nodes (Node A / Node B spins).")
            return
        mid = self._next_member_id()
        try:
            self.model.add_member(mid, a, b, record=True)
        except ValueError as exc:
            QMessageBox.warning(self, "Add Member", str(exc))
            return

    def _delete_selected_member(self):
        mid = self._selected_member_id()
        if mid is None:
            QMessageBox.information(self, "Delete Member",
                                    "Select a member in the explorer.")
            return
        self.model.delete_member(mid, record=True)

    def _select_member_ab(self):
        a = self.sel_node_a.value(); b = self.sel_node_b.value()
        if a == b or a not in self.model.nodes or b not in self.model.nodes:
            QMessageBox.warning(self, "Select Member",
                                "Pick two valid distinct nodes.")
            return
        found = None
        for mid, m in self.model.members.items():
            if {m.node_i, m.node_j} == {a, b}:
                found = mid; break
        if found is None:
            QMessageBox.information(self, "Select Member",
                                    "No member between those nodes.")
            return
        self.structural_viewport.select_member(found)
        self.properties_editor.select_member(found)

    def _selected_node_id(self):
        item = self.model_tree.currentItem()
        if item is None:
            return None
        token = item.data(0, Qt.ItemDataRole.UserRole)
        if not token:
            return None
        kind, _, raw = str(token).partition(":")
        return int(raw) if kind == "node" else None

    def _selected_member_id(self):
        item = self.model_tree.currentItem()
        if item is None:
            return None
        token = item.data(0, Qt.ItemDataRole.UserRole)
        if not token:
            return None
        kind, _, raw = str(token).partition(":")
        return int(raw) if kind == "member" else None

    def _next_member_id(self):
        return (max(self.model.members) + 1) if self.model.members else 1


    # ------------------------------------------------------------------ editors docks
    def _install_editors_docks(self):
        from editors.context_properties import ContextProperties

        self.context_properties = ContextProperties(self)
        self.props_dock = QDockWidget("Properties", self)
        self.props_dock.setWidget(self.context_properties)
        self.context_properties.install_title_bar(self.props_dock)
        self.props_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable |
                                    QDockWidget.DockWidgetFeature.DockWidgetFloatable |
                                    QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.props_dock)

        self.sup_dock = QDockWidget("Support Conditions", self)
        self.sup_dock.setWidget(self.support_editor)
        self.sup_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable |
                                  QDockWidget.DockWidgetFeature.DockWidgetFloatable |
                                  QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.sup_dock)

        self.load_dock = QDockWidget("Loads", self)
        self.load_dock.setWidget(self.load_editor)
        self.load_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable |
                                   QDockWidget.DockWidgetFeature.DockWidgetFloatable |
                                   QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.load_dock)

        self.node_conn_dock = QDockWidget("Node Properties", self)
        self.node_conn_dock.setWidget(self.node_properties_editor)
        self.node_conn_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable |
                                        QDockWidget.DockWidgetFeature.DockWidgetFloatable |
                                        QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.node_conn_dock)

        self.support_editor.support_changed.connect(
            lambda nid: self.structural_viewport.canvas.update())
        self.load_editor.load_changed.connect(
            lambda: self.structural_viewport.canvas.update())
        self.node_properties_editor.support_changed.connect(
            lambda nid: self.structural_viewport.canvas.update())
        self.node_properties_editor.node_selected.connect(
            lambda nid: self.structural_viewport.select_node(nid))

    # ------------------------------------------------------------------ bottom analysis dock
    def _install_bottom_analysis_dock(self):
        """Add a dockable bottom panel with analysis/results tabs."""
        self.analysis_tabs = QTabWidget()
        self.analysis_tabs.setObjectName("analysisTabs")

        # ---- Analysis tab ----
        self.analysis_page = QWidget()
        lay = QVBoxLayout(self.analysis_page)
        lay.setContentsMargins(6, 6, 6, 6)

        note = QLabel(
            "Analysis engine: frame3d_analysis_1.1 (direct stiffness).  "
            "Runs in a background worker.  Results appear on the 3D model.\n"
            "Materials and sections assigned per NSCP 2015 member-group rules "
            "(A992 main / A36 secondary; AISC W-shapes).  "
            "Pinned supports at 4 conceptual locations; add load cases to run analysis.\n"
            "Results are preliminary — member-by-member code checks require load combinations."
        )
        note.setWordWrap(True)
        mgr = get_theme_manager()
        note.setStyleSheet(f"color: {mgr.color('warning')}; font-size: 11px;")
        lay.addWidget(note)

        controls = QHBoxLayout()
        self.analyze_btn = QPushButton("ANALYZE MODEL")
        self.analyze_btn.clicked.connect(self._run_static)
        self.modal_btn = QPushButton("RUN MODAL ANALYSIS")
        self.modal_btn.clicked.connect(lambda: self._run_modal())
        self.modes_spin = QSpinBox(); self.modes_spin.setRange(1, 30); self.modes_spin.setValue(5)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_analysis)
        for w in (self.analyze_btn, self.modal_btn):
            controls.addWidget(w)
        controls.addWidget(QLabel("modes:"))
        controls.addWidget(self.modes_spin)
        controls.addWidget(self.cancel_btn)
        controls.addStretch(1)
        lay.addLayout(controls)

        self.analysis_status = QLabel("Analysis not run yet.")
        self.analysis_status.setWordWrap(True)
        self.analysis_status.setProperty("bridgeMuted", True)
        lay.addWidget(self.analysis_status)

        self.rev_label = QLabel(f"Model revision: {self.model.revision}")
        lay.addWidget(self.rev_label)

        self.analysis_browser = QTextBrowser()
        self.analysis_browser.setObjectName("analysisBrowser")
        self.analysis_browser.setStyleSheet(
            f"QTextBrowser {{ font-family: Consolas, monospace; font-size: {RESULT_FONT_PT}pt; }}")
        lay.addWidget(self.analysis_browser, 1)

        self.analysis_tabs.addTab(self.analysis_page, "Analysis")

        # ---- Results tab ----
        self.results_page = QWidget()
        rlay = QVBoxLayout(self.results_page)
        rlay.setContentsMargins(6, 6, 6, 6)
        self.results_summary = QLabel("Run analysis to see results summary.")
        self.results_summary.setWordWrap(True)
        self.results_summary.setProperty("bridgeMuted", True)
        self.results_summary.setStyleSheet(f"font-size: {RESULT_FONT_PT}pt;")
        rlay.addWidget(self.results_summary)
        self.results_browser = QTextBrowser()
        self.results_browser.setObjectName("resultsBrowser")
        self.results_browser.setStyleSheet(
            f"QTextBrowser {{ font-family: Consolas, monospace; font-size: {RESULT_FONT_PT}pt; }}")
        rlay.addWidget(self.results_browser, 1)
        self.analysis_tabs.addTab(self.results_page, "Results")

        # ---- Load Assignment dock ---
        self.load_assignment_dock = QDockWidget("Load Assignment", self)
        self.load_assignment_dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, self.load_assignment_dock)

    def _setup_load_assignment_dock(self) -> None:
        from editors.load_assignment import LoadAssignmentPanel

        self.load_assignment = LoadAssignmentPanel(self)
        self.load_assignment_dock.setWidget(self.load_assignment)
        self.load_assignment_dock.hide()

        # ---- Reactions tab ----
        self.reactions_page = QWidget()
        rlay2 = QVBoxLayout(self.reactions_page)
        rlay2.setContentsMargins(6, 6, 6, 6)
        self.reactions_browser = QTextBrowser()
        self.reactions_browser.setObjectName("reactionsBrowser")
        self.reactions_browser.setStyleSheet(
            f"QTextBrowser {{ font-family: Consolas, monospace; font-size: {RESULT_FONT_PT}pt; }}")
        rlay2.addWidget(self.reactions_browser, 1)
        self.analysis_tabs.addTab(self.reactions_page, "Reactions")

        # ---- Displacements tab ----
        self.displacements_page = QWidget()
        dlay = QVBoxLayout(self.displacements_page)
        dlay.setContentsMargins(6, 6, 6, 6)
        from editors.displacement_workspace import DisplacementWorkspace

        self.displacement_workspace = DisplacementWorkspace(self, dlay)
        self.displacements_browser = QTextBrowser()
        self.displacements_browser.setObjectName("displacementsBrowser")
        self.displacements_browser.setStyleSheet(
            f"QTextBrowser {{ font-family: Consolas, monospace; font-size: {RESULT_FONT_PT}pt; }}")
        dlay.addWidget(self.displacements_browser, 1)
        self.analysis_tabs.addTab(self.displacements_page, "Displacement, Deflection and Drift")

        # ---- Axial Forces tab ----
        self.axial_page = QWidget()
        alay = QVBoxLayout(self.axial_page)
        alay.setContentsMargins(6, 6, 6, 6)
        self.axial_browser = QTextBrowser()
        self.axial_browser.setObjectName("axialBrowser")
        self.axial_browser.setStyleSheet(
            f"QTextBrowser {{ font-family: Consolas, monospace; font-size: {RESULT_FONT_PT}pt; }}")
        alay.addWidget(self.axial_browser, 1)
        self.analysis_tabs.addTab(self.axial_page, "Axial Forces")

        # ---- Shear Forces tab ----
        self.shear_page = QWidget()
        slay = QVBoxLayout(self.shear_page)
        slay.setContentsMargins(6, 6, 6, 6)
        self.shear_browser = QTextBrowser()
        self.shear_browser.setObjectName("shearBrowser")
        self.shear_browser.setStyleSheet(
            f"QTextBrowser {{ font-family: Consolas, monospace; font-size: {RESULT_FONT_PT}pt; }}")
        slay.addWidget(self.shear_browser, 1)
        self.analysis_tabs.addTab(self.shear_page, "Shear Forces")

        # ---- Bending Moments tab ----
        self.moment_page = QWidget()
        mlay = QVBoxLayout(self.moment_page)
        mlay.setContentsMargins(6, 6, 6, 6)
        self.moment_browser = QTextBrowser()
        self.moment_browser.setObjectName("momentBrowser")
        self.moment_browser.setStyleSheet(
            f"QTextBrowser {{ font-family: Consolas, monospace; font-size: {RESULT_FONT_PT}pt; }}")
        mlay.addWidget(self.moment_browser, 1)
        self.analysis_tabs.addTab(self.moment_page, "Bending Moments")

        # ---- Torsion tab ----
        self.torsion_page = QWidget()
        tlay = QVBoxLayout(self.torsion_page)
        tlay.setContentsMargins(6, 6, 6, 6)
        self.torsion_browser = QTextBrowser()
        self.torsion_browser.setObjectName("torsionBrowser")
        self.torsion_browser.setStyleSheet(
            f"QTextBrowser {{ font-family: Consolas, monospace; font-size: {RESULT_FONT_PT}pt; }}")
        tlay.addWidget(self.torsion_browser, 1)
        self.analysis_tabs.addTab(self.torsion_page, "Torsion")

        # ---- Messages / Logs tab ----
        self.messages_page = QWidget()
        mlay2 = QVBoxLayout(self.messages_page)
        mlay2.setContentsMargins(6, 6, 6, 6)
        self.messages_browser = QTextBrowser()
        self.messages_browser.setObjectName("messagesBrowser")
        self.messages_browser.setStyleSheet(
            f"QTextBrowser {{ font-family: Consolas, monospace; font-size: {RESULT_FONT_PT}pt; }}")
        mlay2.addWidget(self.messages_browser, 1)
        self.analysis_tabs.addTab(self.messages_page, "Messages / Logs")

        self.analysis_dock = QDockWidget("Analysis & Results", self)
        self.analysis_dock.setWidget(self.analysis_tabs)
        self.analysis_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable |
                                     QDockWidget.DockWidgetFeature.DockWidgetFloatable |
                                     QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.analysis_dock)
        self.resizeDocks([self.analysis_dock], [160], Qt.Orientation.Vertical)

    # ------------------------------------------------------------------ analysis
    def _run_static(self):
        self.load_assignment_dock.show()
        self.load_assignment.run()

    def _run_load_category(self, category):
        panel = self.load_assignment
        if self.analysis_runner.is_busy() or panel.batch is not None or panel.envelopes.running:
            self.statusBar().showMessage("Another analysis is already running.")
            return
        for index in range(panel.selection.count()):
            if panel.selection.itemData(index) == ("category", category):
                panel.selection.setCurrentIndex(index)
                break
        self.load_assignment_dock.show()
        panel.envelopes.run_category(category)

    def _run_modal(self):
        self.analysis_dock.show()
        self.analysis_dock.raise_()
        self.analysis_tabs.setCurrentWidget(self.analysis_page)
        if (self.analysis_runner.is_busy() or self.load_assignment.batch is not None
                or self.load_assignment.envelopes.running):
            self.statusBar().showMessage("Another analysis is already running.")
            return
        from core.model_checks import fingerprint

        checks = self.model_checks
        checks.detect_direct_edit()
        n_modes = self.modes_spin.value()
        key = ("modal",n_modes)
        checks.beginning(*key)
        reason = checks.gate(self.model)
        if reason:
            checks.failure(key,reason)
            self.analysis_status.setText(f"Modal analysis blocked: {reason}")
            self.statusBar().showMessage(self.analysis_status.text())
            return
        stamp = fingerprint(self.model,*key)
        snapshot = StructuralModel.from_dict(self.model.to_dict())
        snapshot.revision = self.model.revision
        self._mark_outdated()
        self.load_assignment.clear_result('Running modal analysis. Select a static load set to inspect its results.')
        self.analysis_status.setText(f"Modal analysis ({n_modes} modes)...")
        self.analysis_browser.setPlainText("Calculating natural frequencies and mode shapes…")
        self.modal_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)

        def on_finished(result: AnalysisResult):
            if fingerprint(self.model,*key)!=stamp or self.modes_spin.value()!=n_modes:
                self.modal_btn.setEnabled(True)
                self.cancel_btn.setEnabled(False)
                checks.update_status("Modal inputs changed during the solve. Recalculate.")
                return
            self._on_modal_finished(result, n_modes)
            checks.success(key,stamp)

        def on_error(msg):
            checks.failure(key,msg)
            self.analysis_status.setText(f"ERROR: {msg}")
            self.analysis_browser.setPlainText(msg)
            self.modal_btn.setEnabled(True)
            self.cancel_btn.setEnabled(False)
            QMessageBox.information(self, "Modal error", msg)

        self.analysis_runner.run(snapshot, AnalysisKind.MODAL, n_modes=n_modes,
                                 on_finished=on_finished, on_error=on_error)

    def _cancel_analysis(self):
        self.load_assignment.cancel_batch()
        self.analysis_runner.abort()
        self.cancel_btn.setEnabled(False)

    def _on_analysis_finished(self, result: AnalysisResult):
        self.analyze_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        res = AnalysisResults()
        res.revision = result.revision
        res.ok = result.ok
        res.U = result.U
        res.reactions = result.reactions
        res.F = result.F
        res.fixed = result.fixed
        res.node_ids = list(result.node_ids)
        res.index = dict(result.index)
        res.members = list(result.members)
        res.axial = list(result.axial)
        res.end_forces = dict(result.end_forces)
        res.equilibrium_ok = result.equilibrium_ok
        res.freqs = result.freqs
        res.mode_shapes = result.mode_shapes
        res.dof = getattr(result, "dof", 0)
        res.n_nodes = getattr(result, "n_nodes", 0)
        res.n_members = getattr(result, "n_members", 0)
        res.outdated = False
        self.model.results = res
        self.displacement_workspace.queue()
        self.response_workspace.queue()
        if hasattr(getattr(self, "workspace", None), "solid_bridge"):
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(0, self.workspace.solid_bridge.refresh_results)

        self.structural_viewport.set_results({
            "U": result.U, "reactions": result.reactions, "fixed": result.fixed,
            "end_forces": result.end_forces, "index": result.index,
        })
        # ---- Analysis tab ----
        lines = [
            "STATIC ANALYSIS COMPLETE",
            f"Nodes: {result.n_nodes}, Members: {result.n_members}, DOF: {result.dof}",
            f"Supports: {', '.join(str(n) for n in sorted(self.model.supports))}",
            f"Equilibrium: {'OK' if result.equilibrium_ok else 'CHECK'}",
            "",
            "Support reactions (global, kN / kN*m):",
        ]
        for n in sorted(self.model.supports):
            if n in result.index and result.reactions is not None:
                idx = result.index[n]
                row = result.reactions[6 * idx:6 * idx + 6]
                lines.append("  Node %d: %s" % (n, " ".join(result_number(v / 1000, signed=True) for v in row)))
        lines.append("")
        lines.append("Member axial forces (tension +, kN):")
        for m in result.members:
            ax = result.axial[result.members.index(m)]
            lines.append(f"  Mem {m['id']}: {result_number(ax / 1000, signed=True)}")
        lines.append("")
        lines.append(f"Largest |N|: {result_number(max(map(abs, result.axial), default=0.0) / 1000)} kN")
        self.analysis_browser.setText("\n".join(lines))
        self.analysis_status.setText(
            f"Done — {result.n_nodes} nodes, {result.n_members} members, {result.dof} DOF")

        # ---- Results tab ----
        max_axial = max(abs(a) for a in result.axial) if result.axial else 0.0
        max_disp = 0.0
        if result.U is not None:
            U = result.U.reshape(-1, 6)
            max_disp = float(np.sqrt((U[:, :3] ** 2).sum(axis=1)).max())
        rlines = [
            "ANALYSIS RESULTS SUMMARY",
            f"Status: {'Completed' if result.ok else 'Failed'}",
            f"Equilibrium: {'OK' if result.equilibrium_ok else 'CHECK'}",
            f"Max |displacement|: {result_number(max_disp)} m",
            f"Max |axial force|: {result_number(max_axial / 1000)} kN",
            f"Nodes: {result.n_nodes}, Members: {result.n_members}, DOF: {result.dof}",
            "",
            "Result tabs: Reactions, Displacements, Axial Forces,",
            "Shear Forces, Bending Moments, Torsion",
        ]
        self.results_summary.setText("\n".join(rlines))

        # ---- Reactions tab ----
        rlines2 = ["SUPPORT REACTIONS (global axes, kN / kN*m)"]
        for n in sorted(self.model.supports):
            if n in result.index:
                idx = result.index[n]
                row = result.reactions[6 * idx:6 * idx + 6]
                rlines2.append(
                    f"  Node {n}: FX={result_number(row[0] / 1000, signed=True)} FY={result_number(row[1] / 1000, signed=True)} FZ={result_number(row[2] / 1000, signed=True)} "
                    f"MX={result_number(row[3] / 1000, signed=True)} MY={result_number(row[4] / 1000, signed=True)} MZ={result_number(row[5] / 1000, signed=True)}")
        self.reactions_browser.setText("\n".join(rlines2))

        # ---- Displacements tab ----
        dlines = ["ACTUAL NODAL DISPLACEMENTS (global axes, mm / mrad)"]
        if result.U is not None:
            U = result.U.reshape(-1, 6)
            for nid in result.node_ids:
                d = U[result.index[nid]] * 1000
                dlines.append(
                    f"  Node {nid}: UX={result_number(d[0], signed=True)} UY={result_number(d[1], signed=True)} UZ={result_number(d[2], signed=True)} "
                    f"|U|={result_number(np.linalg.norm(d[:3]))} "
                    f"RX={result_number(d[3], signed=True)} RY={result_number(d[4], signed=True)} RZ={result_number(d[5], signed=True)}")
        self.displacements_browser.setText("\n".join(dlines))

        # ---- Axial Forces tab ----
        alines = ["MEMBER AXIAL FORCES (tension +, kN)"]
        for m in result.members:
            ax = result.axial[result.members.index(m)]
            alines.append(f"  Mem {m['id']}: N={result_number(ax / 1000, signed=True)} kN")
        self.axial_browser.setText("\n".join(alines))

        # ---- Shear Forces tab ----
        slines = ["MEMBER SHEAR FORCES (local axes, kN)"]
        for m in result.members:
            ef = result.end_forces.get(m["id"])
            if ef is not None and len(ef) >= 8:
                slines.append(
                    f"  Mem {m['id']}: Vy={result_number(ef[7] / 1000, signed=True)} Vz={result_number(ef[8] / 1000, signed=True)}")
        self.shear_browser.setText("\n".join(slines))

        # ---- Bending Moments tab ----
        mlines = ["MEMBER BENDING MOMENTS (local axes, kN*m)"]
        for m in result.members:
            ef = result.end_forces.get(m["id"])
            if ef is not None and len(ef) >= 12:
                mlines.append(
                    f"  Mem {m['id']}: My={result_number(ef[10] / 1000, signed=True)} Mz={result_number(ef[11] / 1000, signed=True)}")
        self.moment_browser.setText("\n".join(mlines))

        # ---- Torsion tab ----
        tlines = ["MEMBER TORSIONAL MOMENTS (local axes, kN*m)"]
        for m in result.members:
            ef = result.end_forces.get(m["id"])
            if ef is not None and len(ef) >= 10:
                tlines.append(f"  Mem {m['id']}: T={result_number(ef[9] / 1000, signed=True)} kN*m")
        self.torsion_browser.setText("\n".join(tlines))

        self.solver_status.setText("COMPLETED")
        self.statusBar().showMessage("Static analysis complete.")
        self.messages_browser.append("Static analysis complete — results displayed.")

    def _on_modal_finished(self, result: AnalysisResult, n_modes):
        self.modal_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        lines = ["MODAL ANALYSIS (consistent mass, member mass only)",
                 f"Modes requested: {n_modes}, computed: {len(result.freqs)}",
                 "", "Mode    Freq (Hz)    Period (s)"]
        for i, f in enumerate(result.freqs, 1):
            period = 1.0 / f if f > 0 else float("inf")
            lines.append(f"{i:<5} {result_number(f):>12} {result_number(period):>12}")
        self.analysis_browser.setText("\n".join(lines))
        self.analysis_status.setText(f"Modal done — {len(result.freqs)} modes")
        self.statusBar().showMessage("Modal analysis complete.")

    def _on_grid_toggled(self, checked: bool):
        """Show/hide the blueprint reference grid (visual reference only)."""
        vp = getattr(self, "structural_viewport", None)
        if vp is not None and hasattr(vp, "set_grid_visible"):
            vp.set_grid_visible(bool(checked))
            self.btn_grid.setChecked(checked)
            workspace = getattr(self, "workspace", None)
            solid = getattr(workspace, "solid_bridge", None)
            if solid is not None:
                solid.set_grid_visible(checked)
            tools = getattr(workspace, "viewport_tools", None)
            if tools is not None:
                tools.grid.setChecked(checked)
            self.statusBar().showMessage(
                "Blueprint grid shown." if checked else "Blueprint grid hidden.")

    def _set_camera_mode(self, mode: str):
        """Toggle camera interaction mode (pan / zoom)."""
        viewport = self.structural_viewport
        if mode == "pan":
            self.btn_pan.setChecked(True)
            self.btn_zoom.setChecked(False)
            viewport.set_pan_mode(True)
            self.statusBar().showMessage("Pan mode: left-drag to pan the camera")
        elif mode == "zoom":
            self.btn_zoom.setChecked(True)
            self.btn_pan.setChecked(False)
            viewport.set_pan_mode(False)
            self.statusBar().showMessage("Zoom mode: wheel / right-drag to zoom")
        else:
            self.btn_pan.setChecked(False)
            self.btn_zoom.setChecked(False)
            viewport.set_pan_mode(False)

    def _mark_outdated(self):
        self.model.results.outdated = True
        self.structural_viewport.clear_results()
        self.results_summary.setText("Results outdated or unavailable for the selected load set.")
        for browser in (self.analysis_browser, self.results_browser, self.reactions_browser,
                        self.displacements_browser, self.axial_browser, self.shear_browser,
                        self.moment_browser, self.torsion_browser):
            browser.clear()
        self.analysis_status.setText("Results outdated — re-run analysis.")
        self.solver_status.setText("OUTDATED")
        self.displacement_workspace.queue()
        self.response_workspace.queue()

    # ------------------------------------------------------------------ undo / redo
    def _install_undo_redo(self):
        menu = self.menuBar()
        edit_menu = menu.addMenu("Edit")
        self.act_undo = QAction("Undo", self)
        self.act_undo.setShortcut("Ctrl+Z")
        self.act_undo.triggered.connect(self._undo)
        self.act_redo = QAction("Redo", self)
        self.act_redo.setShortcut("Ctrl+Y")
        self.act_redo.triggered.connect(self._redo)
        edit_menu.addAction(self.act_undo)
        edit_menu.addAction(self.act_redo)
        self._update_undo_redo_state()

    def _update_undo_redo_state(self):
        self.act_undo.setEnabled(self.model.can_undo())
        self.act_redo.setEnabled(self.model.can_redo())

    def _undo(self):
        ok = self.model.undo()
        self._update_undo_redo_state()
        if ok:
            self.statusBar().showMessage(f"Undo — rev {self.model.revision}")

    def _redo(self):
        ok = self.model.redo()
        self._update_undo_redo_state()
        if ok:
            self.statusBar().showMessage(f"Redo — rev {self.model.revision}")

    # ------------------------------------------------------------------ model change listener
    def _on_model_changed(self, op, revision, **kwargs):
        if hasattr(self, 'load_assignment'):
            if op == 'load_model':
                self.drawing_project_token = object()
                self.load_assignment.reset_from_model()
            self.load_assignment.invalidate()
            self._mark_outdated()
        if hasattr(self, 'act_undo'):
            self._update_undo_redo_state()
        self.rev_label.setText(f"Model revision: {revision}")
        if op in ("add_node", "delete_node", "move_node", "add_member",
                  "delete_member", "undo", "redo"):
            self.populate_model_tree()
        self.model.results.outdated = True
        self.solver_status.setText("OUTDATED")
        if hasattr(self, "toolbar_status"):
            self.toolbar_status.setText("Model edited — results outdated")

    # ------------------------------------------------------------------ close
    def closeEvent(self, event):
        solid = getattr(getattr(self, "workspace", None), "solid_bridge", None)
        if solid is not None:
            solid.close_renderer()
        viewer = getattr(self, "structural_viewport", None)
        if viewer is not None:
            try:
                viewer.close()
            except Exception:  # noqa: BLE001
                pass
        self.analysis_runner.stop()
        super().closeEvent(event)


def _setup_clean_ui(self) -> None:
    """Maximize 3D viewport space.

    Styling is handled centrally by ThemeManager (applied in __init__ and on
    every theme switch).  This method only performs layout work: margins,
    splitter handling, dock sizing, and object names.
    """
    # Theme is applied centrally; do not set a competing stylesheet here.
    app = QApplication.instance()
    if app is not None:
        app.setStyleSheet("")

    # Maximize 3D viewport: hide left dock/panels, wide center, hidden right
    cw = self.centralWidget()
    if cw is not None:
        cw.setContentsMargins(0, 0, 0, 0)
        if cw.layout() is not None:
            cw.layout().setContentsMargins(0, 0, 0, 0)
            cw.layout().setSpacing(0)
    self.setContentsMargins(0, 0, 0, 0)
    self.statusBar().setContentsMargins(0, 0, 0, 0)
    self.menuBar().setContentsMargins(0, 0, 0, 0)

    # Collapse all splitter panels except the 3D viewport (center panel)
    # so the model fills edge-to-edge from left to right.
    center_panel = getattr(self, "center_panel", None)
    for splitter in self.findChildren(QSplitter):
        splitter.setHandleWidth(0)
        # Splitter styling is handled by ThemeManager; no per-widget override.
        if splitter.orientation() == Qt.Orientation.Horizontal:
            for i in range(splitter.count()):
                w = splitter.widget(i)
                if w is None:
                    continue
                w.setMinimumWidth(0)
                w.setMaximumWidth(0)
                w.hide()
            if center_panel is not None:
                center_panel.setMinimumWidth(0)
                center_panel.setMaximumWidth(16777215)  # QWIDGETSIZE_MAX
                center_panel.show()
                # Put center panel alone in the splitter to eliminate left/right gaps.
                if center_panel.parent() is not splitter:
                    try:
                        splitter.insertWidget(0, center_panel)
                    except Exception:
                        pass
                sizes = [0] * splitter.count()
                if len(sizes) > 0:
                    sizes[0] = max(splitter.width(), 2000)
                    splitter.setSizes(sizes)
        else:
            # Left dock's internal vertical splitter: keep proportions
            pass

    # Remove margins around the 3D viewport so it fills edge-to-edge.
    if center_panel is not None:
        center_panel.setContentsMargins(0, 0, 0, 0)
        if center_panel.layout() is not None:
            center_panel.layout().setContentsMargins(0, 0, 0, 0)
            center_panel.layout().setSpacing(0)
        center_panel.setStyleSheet("QFrame { margin: 0px; padding: 0px; border: none; }")
    if getattr(self, "center_layout", None) is not None:
        self.center_layout.setContentsMargins(0, 0, 0, 0)
        self.center_layout.setSpacing(0)
    # Also remove margins on the native viewport itself.
    vp = getattr(self, "structural_viewport", None)
    if vp is not None and getattr(vp, "native", None) is not None:
        vp.native.setContentsMargins(0, 0, 0, 0)
        vp.native.setStyleSheet("margin: 0px; padding: 0px; border: none;")

    # Narrow right docks so the 3D model dominates
    for dock in (getattr(self, "props_dock", None),
                 getattr(self, "sup_dock", None),
                 getattr(self, "load_dock", None)):
        if dock is not None:
            dock.setMinimumWidth(260)
            dock.setMaximumWidth(340)

    # Object names for targeted button styling
    self.analyze_btn.setObjectName("analyzeBtn")
    self.modal_btn.setObjectName("modalBtn")

    # Compact styling for all top clickables
    try:
        self.findChild(QToolBar).setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        for btn in self.findChild(QToolBar).findChildren(QPushButton):
            btn.setFixedSize(52, 36)
            btn.setIconSize(QSize(16, 16))
            btn.setStyleSheet("""
                QPushButton {
                    background: transparent;
                    color: #c9d1d9;
                    border: none;
                    border-radius: 0px;
                    margin: 1px;
                    padding: 2px 4px;
                    font-size: 10px;
                    font-weight: normal;
                    min-height: 0px;
                }
            """)
    except Exception:
        pass

    # --- Top toolbar with quick actions ---
    _hide_legacy_buttons(self)
    _install_top_toolbar(self)


def _make_icon_btn(name: str, text: str, tooltip: str, slot,
                   checkable: bool = False) -> QPushButton:
    """Create a top-menu clickable with icon on top and label underneath."""
    btn = QPushButton(text)
    mgr = get_theme_manager()
    icon_color = mgr.color("primary_text")
    btn.setIcon(qta.icon(f"fa6s.{name}", color=icon_color))
    btn.setProperty("_theme_icon_name", f"fa6s.{name}")
    btn.setIconSize(QSize(16, 16))
    btn.setObjectName("toolbarBtn")
    btn.setFixedSize(52, 36)
    btn.setToolTip(tooltip)
    btn.setCheckable(checkable)
    btn.clicked.connect(slot)
    # Flat style with no border — matches the Tekla-style toolbar
    btn.setStyleSheet("""
        QPushButton#toolbarBtn {
            background: transparent;
            border: none;
            border-radius: 0px;
            padding: 2px 4px;
            font-size: 10px;
            font-weight: normal;
            min-height: 0px;
        }
        QPushButton#toolbarBtn:hover {
            background: rgba(255, 255, 255, 0.08);
        }
        QPushButton#toolbarBtn:pressed {
            background: rgba(255, 255, 255, 0.15);
        }
        QPushButton#toolbarBtn:checked {
            background: rgba(88, 166, 255, 0.15);
            color: #58a6ff;
        }
        QPushButton#toolbarBtn:disabled {
            background: transparent;
            color: #6e7681;
        }
    """)
    return btn


def _hide_legacy_buttons(self, labels=("Solve", "Validate", "Reload", "3D Model")) -> None:
    """Hide the base dashboard's buttons without deleting them.

    Toolbar actions are plain QAction objects (created in rev3_dashboard_v27.py
    with symbol-prefixed text like "▶  Solve"), so widgetForAction() returns None
    and we must match on act.text() directly using substring containment.
    """
    for tb in self.findChildren(QToolBar):
        for act in tb.actions():
            act_text = act.text().strip()
            if any(label in act_text for label in labels):
                act.setVisible(False)
    for b in self.findChildren(QPushButton):
        if b.text().strip() in labels:
            b.hide()                       # covers buttons that aren't inside a toolbar


def _install_top_toolbar(self) -> None:
    """Top toolbar: compact movable buttons with icon + label, spanning left-to-right."""
    toolbar = QToolBar("Main Toolbar")
    toolbar.setMovable(True)
    toolbar.setFloatable(True)
    toolbar.setAllowedAreas(
        Qt.ToolBarArea.TopToolBarArea |
        Qt.ToolBarArea.BottomToolBarArea |
        Qt.ToolBarArea.LeftToolBarArea |
        Qt.ToolBarArea.RightToolBarArea
    )
    toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
    toolbar.setIconSize(QSize(16, 16))
    toolbar.setStyleSheet("""
        QToolBar {
            background-color: #0b1015;
            border: none;
            border-bottom: none;
            spacing: 3px;
            padding: 3px;
        }
        QToolBar QPushButton {
            border: none;
            background: transparent;
        }
        QToolBar QLabel {
            border: none;
            background: transparent;
        }
    """)
    self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)

    # Camera controls
    btn_fit = _make_icon_btn(
        "expand", "Fit Camera", "Fit camera to model extents",
        self.structural_viewport.fit_camera)
    toolbar.addWidget(btn_fit)

    btn_reset = _make_icon_btn(
        "rotate-left", "Reset Camera",
        "Reset camera to default isometric view",
        self.structural_viewport.reset_camera)
    toolbar.addWidget(btn_reset)

    toolbar.addSeparator()

    # Camera views
    btn_iso = _make_icon_btn(
        "cube", "Isometric", "Isometric view",
        self.structural_viewport.set_isometric_view)
    toolbar.addWidget(btn_iso)

    btn_top = _make_icon_btn(
        "arrow-up", "Top", "Top view (looking down +Z)",
        self.structural_viewport.set_top_view)
    toolbar.addWidget(btn_top)

    btn_front = _make_icon_btn(
        "eye", "Front", "Front view",
        self.structural_viewport.set_front_view)
    toolbar.addWidget(btn_front)

    btn_side = _make_icon_btn(
        "eye-slash", "Side", "Side (right) view",
        self.structural_viewport.set_right_view)
    toolbar.addWidget(btn_side)

    toolbar.addSeparator()

    # Blueprint reference grid toggle (visual only; independent of model features)
    self.btn_grid = _make_icon_btn(
        "table-cells", "Grid",
        "Toggle the blueprint reference grid (visual only — does not affect the model)",
        self._on_grid_toggled, checkable=True)
    self.btn_grid.setChecked(True)
    toolbar.addWidget(self.btn_grid)

    toolbar.addSeparator()

    # Viewport float / dock
    self.btn_float_viewport = _make_icon_btn(
        "window-restore", "Float 3D View",
        "Detach the 3D viewport into its own movable window",
        self._toggle_float_viewport, checkable=True)
    toolbar.addWidget(self.btn_float_viewport)

    toolbar.addSeparator()

    # Pan / zoom controls
    self.btn_pan = _make_icon_btn(
        "hand", "Pan Mode", "Pan: Shift + left-drag to move the camera target",
        lambda checked: self._set_camera_mode("pan"), checkable=True)
    toolbar.addWidget(self.btn_pan)

    self.btn_zoom = _make_icon_btn(
        "magnifying-glass", "Zoom Mode", "Zoom with the wheel at the cursor. Right-drag pans.",
        lambda checked: self._set_camera_mode("zoom"), checkable=True)
    toolbar.addWidget(self.btn_zoom)

    toolbar.addSeparator()

    # Analysis (kept for analysis workflows; compact icon buttons)
    btn_analyze = _make_icon_btn(
        "gauge-high", "Analyze Static", "Run static analysis",
        self._run_static)
    toolbar.addWidget(btn_analyze)

    btn_modal = _make_icon_btn(
        "wave-square", "Run Modal", "Run modal analysis",
        lambda: self._run_modal())
    toolbar.addWidget(btn_modal)

    toolbar.addSeparator()

    # Undo / Redo
    btn_undo = _make_icon_btn(
        "rotate-left", "Undo", "Undo last action (Ctrl+Z)", self._undo)
    toolbar.addWidget(btn_undo)

    btn_redo = _make_icon_btn(
        "rotate-right", "Redo", "Redo last action (Ctrl+Y)", self._redo)
    toolbar.addWidget(btn_redo)

    toolbar.addSeparator()

    # Save / Load
    btn_save = _make_icon_btn(
        "floppy-disk", "Save Model", "Save model to JSON",
        lambda: _save_model(self))
    toolbar.addWidget(btn_save)

    btn_load = _make_icon_btn(
        "folder-open", "Load Model", "Load model from JSON",
        lambda: _load_model(self))
    toolbar.addWidget(btn_load)

    # Status chip (compact)
    self.toolbar_status = QLabel("Ready")
    self.toolbar_status.setStyleSheet("color: #8b949e; font-size: 10px; padding: 0 4px;")
    toolbar.addWidget(self.toolbar_status)

    # --- Panel toggles (integrated on top toolbar, linked to Views menu) ---
    toolbar.addSeparator()
    for key, label, tip in (
        ("props", "Member Properties", "Toggle Member Properties panel"),
        ("sup", "Support Conditions", "Toggle Support Conditions panel"),
        ("load", "Loads", "Toggle Loads panel"),
        ("analysis", "Analysis & Results", "Toggle Analysis & Results panel"),
        ("left", "Model Explorer", "Toggle Model Explorer panel"),
    ):
        act = getattr(self, "_panel_actions", {}).get(key)
        if act is not None:
            act.setToolTip(tip)
            act.setText(label)
            toolbar.addAction(act)

    # --- Connection visualization controls ---
    toolbar.addSeparator()
    btn_conn = _make_icon_btn(
        "circle-nodes", "Connection Symbols",
        "Toggle connection type symbols at nodes",
        self.structural_viewport.toggle_connection_symbols,
        checkable=True)
    toolbar.addWidget(btn_conn)
    self.btn_conn_symbols = btn_conn

    btn_report = _make_icon_btn(
        "file-lines", "Connection Report",
        "Print node connectivity & classification report",
        lambda: _print_connection_report(self))
    toolbar.addWidget(btn_report)

    # Stretch to fill remaining space so toolbar spans left-to-right edge.
    _stretch = QWidget()
    _stretch.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    toolbar.addWidget(_stretch)

    # --- Theme switcher (sun/moon toggle) ---
    toolbar.addSeparator()
    self.btn_theme = _make_icon_btn(
        "sun", "Light Mode", "Switch to Light Mode",
        lambda: self._toggle_theme_btn(), checkable=True)
    self.btn_theme.setProperty("_theme_icon_name", "fa6s.sun")
    self._update_theme_button()
    toolbar.addWidget(self.btn_theme)


def _wrap_left_as_dock(self) -> None:
    """Wrap the model explorer + modeling tools into a movable dock.

    Lets the user freely drag the whole left panel around (dock top,
    right, bottom, float) just like the other docks.
    """
    splitter = getattr(self, "left_split", None)
    if splitter is None:
        return
    parent = splitter.parentWidget()
    if parent is None:
        return
    parent_layout = parent.layout()
    if parent_layout is None:
        return

    # Detach the splitter (and everything inside it) from the left frame.
    while parent_layout.count():
        item = parent_layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)

    # Left dock removed — toolbar should stretch from left to right edge.
    # splitter is kept detached but not added as a dock to free up the left edge.
    dock = QDockWidget("Model Explorer & Modeling Tools", self)
    dock.setWidget(splitter)
    dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable |
                     QDockWidget.DockWidgetFeature.DockWidgetFloatable |
                     QDockWidget.DockWidgetFeature.DockWidgetMovable)
    self.left_dock = dock
    # NOTE: self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock) — REMOVED
    # so the left edge is clear for the toolbar to start at x=0.

    # --- Top-menu toggle buttons for the right-side editors ---
    # All panels start HIDDEN. The user clicks the menu/toolbar item to show them.
    menu = self.menuBar()
    views_menu = menu.addMenu("Views")
    views_menu.addAction(self.load_assignment_dock.toggleViewAction())

    def _toggle_dock(dock_attr: str, checked: bool):
        dock = getattr(self, dock_attr, None)
        if dock is None:
            return
        dock.setVisible(bool(checked))

    mgr = get_theme_manager()
    menu_icon_color = mgr.color("primary_text")
    self.act_props = QAction(qta.icon("fa6s.sliders", color=menu_icon_color), "Member Properties", self)
    self.act_props.setCheckable(True)
    self.act_props.setChecked(False)
    self.act_props.triggered.connect(lambda c: _toggle_dock("props_dock", c))
    views_menu.addAction(self.act_props)

    self.act_sup = QAction(qta.icon("fa6s.anchor", color=menu_icon_color), "Support Conditions", self)
    self.act_sup.setCheckable(True)
    self.act_sup.setChecked(False)
    self.act_sup.triggered.connect(lambda c: _toggle_dock("sup_dock", c))
    views_menu.addAction(self.act_sup)

    self.act_load = QAction(qta.icon("fa6s.weight-hanging", color=menu_icon_color), "Loads", self)
    self.act_load.setCheckable(True)
    self.act_load.setChecked(False)
    self.act_load.triggered.connect(lambda c: _toggle_dock("load_dock", c))
    views_menu.addAction(self.act_load)

    self.act_analysis = QAction(qta.icon("fa6s.chart-line", color=menu_icon_color), "Analysis & Results", self)
    self.act_analysis.setCheckable(True)
    self.act_analysis.setChecked(False)
    self.act_analysis.triggered.connect(lambda c: _toggle_dock("analysis_dock", c))
    views_menu.addAction(self.act_analysis)

    self.act_left = QAction(qta.icon("fa6s.sitemap", color=menu_icon_color), "Model Explorer", self)
    self.act_left.setCheckable(True)
    self.act_left.setChecked(False)
    self.act_left.triggered.connect(lambda c: _toggle_dock("left_dock", c))
    views_menu.addAction(self.act_left)

    # Expose actions for top toolbar integration.
    self._panel_actions = {
        "props": self.act_props,
        "sup": self.act_sup,
        "load": self.act_load,
        "analysis": self.act_analysis,
        "left": self.act_left,
    }

    # Hide all docks on startup so the 3D model fills the screen.
    for dock in (getattr(self, "props_dock", None),
                 getattr(self, "sup_dock", None),
                 getattr(self, "load_dock", None),
                 getattr(self, "analysis_dock", None),
                 getattr(self, "left_dock", None)):
        if dock is not None:
            dock.setVisible(False)


def _print_connection_report(self) -> None:
    """Print the node connectivity & classification report."""
    report_text = self.connection_classifier.get_connection_report_text()
    table_text = self.connection_classifier.get_member_connectivity_table()
    full_report = report_text + "\n" + table_text

    from PyQt6.QtWidgets import QMessageBox, QDialog, QVBoxLayout, QTextEdit, QPushButton, QHBoxLayout

    dlg = QDialog(self)
    dlg.setWindowTitle("Node Connectivity & Connection Classification Report")
    dlg.setMinimumSize(800, 600)
    dlg_layout = QVBoxLayout(dlg)

    text_edit = QTextEdit()
    text_edit.setPlainText(full_report)
    text_edit.setReadOnly(True)
    text_edit.setStyleSheet("font-family: monospace; font-size: 10px;")
    dlg_layout.addWidget(text_edit)

    btn_layout = QHBoxLayout()
    btn_copy = QPushButton("Copy to Clipboard")
    btn_close = QPushButton("Close")
    btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(full_report))
    btn_close.clicked.connect(dlg.accept)
    btn_layout.addWidget(btn_copy)
    btn_layout.addStretch(1)
    btn_layout.addWidget(btn_close)
    dlg_layout.addLayout(btn_layout)

    dlg.exec()


def _save_model(self) -> None:
    """Save the live model to a JSON file."""
    from PyQt6.QtWidgets import QFileDialog
    path, _ = QFileDialog.getSaveFileName(self, "Save Model", "",
                                          "JSON (*.json);;All Files (*)")
    if not path:
        return
    try:
        with NamedTemporaryFile(dir=Path(path).parent, suffix='.json', delete=False) as stream:
            temporary_path = Path(stream.name)
        try:
            self.model.save_to_json(str(temporary_path))
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)
        self.project_path = path
        self.toolbar_status.setText(f"Saved: {path}")
        self.statusBar().showMessage(f"Model saved to {path}")
    except Exception as exc:  # noqa: BLE001
        QMessageBox.warning(self, "Save Failed", str(exc))


def _load_model(self) -> None:
    """Load the live model from a JSON file."""
    from PyQt6.QtWidgets import QFileDialog
    path, _ = QFileDialog.getOpenFileName(self, "Load Model", "",
                                          "JSON (*.json);;All Files (*)")
    if not path:
        return
    try:
        self.model.load_from_json(path)
        self.populate_model_tree()
        self.structural_viewport.rebuild()
        self.structural_viewport.fit_camera()
        self.model.results.outdated = True
        self.solver_status.setText("OUTDATED")
        self.project_path = path
        self.toolbar_status.setText(f"Loaded: {path}")
        self.statusBar().showMessage(f"Model loaded from {path}")
    except Exception as exc:  # noqa: BLE001
        QMessageBox.warning(self, "Load Failed", str(exc))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        description="Live 3D structural modeling & analysis (v1.1)")
    p.add_argument("--auto-close", type=float, default=0.0,
                   help="close the window after N seconds (for checks)")
    p.add_argument('--classic-ui', action='store_true', help='use the original dashboard layout')
    args = p.parse_args(argv)
    if QApplication.instance() is None:
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Live 3D Structural Modeling & Analysis")
    window = BridgeDashboard11(classic_ui=args.classic_ui)
    window.showMaximized()
    if args.auto_close > 0:
        QTimer.singleShot(int(args.auto_close * 1000), window.close)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
