"""Main window: menus (File/Export like the professor's MABE), structural 2D/3D view with click-to-report, architectural OpenGL tab,
explorer / properties / diagnostics docks, results bar, solve and code-check commands."""
from __future__ import annotations

import os
import traceback

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence
from PyQt6.QtWidgets import (QMainWindow, QTabWidget, QDockWidget, QTreeWidget, QTreeWidgetItem, QPlainTextEdit, QTextBrowser, QToolBar,
                             QComboBox, QLabel, QDoubleSpinBox, QFileDialog, QMessageBox, QInputDialog, QProgressDialog, QApplication, QWidget,
                             QVBoxLayout, QLineEdit, QPushButton, QFormLayout, QCheckBox)

from gg_solver import export as X, report as R, codecheck as CC
from gg_solver.project import Project
from gg_solver.unitsys import UnitSystem, PRESETS
from . import diagnostics
from .structural_view import StructuralView, MODES
from .dialogs import ReportDialog, TableDialog
from .load_editor import LoadEditorDialog
from .workers import SolveWorker, ModalWorker
from .modal_dialog import ModalDialog


def takeoff_rows(model):
    take = {}
    for m in model.members.values():
        s, mat = model.sections[m.section], model.materials[m.material]
        L = model.member_length(m)
        d = take.setdefault((m.group, m.section, m.material), [0, 0.0, 0.0])
        d[0] += 1; d[1] += L; d[2] += mat.gamma * s.A * L
    return [[g, s, mt, n, L, W, W / 9.80665] for (g, s, mt), (n, L, W) in sorted(take.items())]


class MainWindow(QMainWindow):
    def __init__(self, project: Project, dimension="3D"):
        super().__init__()
        self.project = project
        self._log_seen = 0
        self._arch = None
        self._arch_dirty = True
        self._arch_model3d = None
        self._worker = None
        self._pending = None                      # report to open as soon as an automatic solve has finished
        self._load_dlg = None
        self._modal_dlg = None
        self._mworker = None
        self.resize(1500, 920)
        self.view = StructuralView(project)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.view, "Structural")
        self.arch_holder = QWidget()
        QVBoxLayout(self.arch_holder).setContentsMargins(0, 0, 0, 0)
        self.tabs.addTab(self.arch_holder, "Architectural (OpenGL)")
        self.tabs.currentChanged.connect(self._tab_changed)
        self.setCentralWidget(self.tabs)
        self._build_docks()
        self._build_menus()
        self._build_toolbar()
        self.view.memberClicked.connect(self._member_selected)
        self.view.nodeClicked.connect(self._node_selected)
        self.view.memberActivated.connect(self.open_member_report)
        self.view.nodeActivated.connect(self.open_node_report)
        self.view.hoverText.connect(lambda t: self.statusBar().showMessage(t))
        if not project.has_model:
            project.new_bridge(dimension)
        self._model_changed()

    # ------------------------------------------------------------------------------------------------- construction
    def _build_docks(self):
        self.explorer = QTreeWidget()
        self.explorer.setHeaderLabel("Explorer")
        self.explorer.itemDoubleClicked.connect(self._explorer_open)
        d = QDockWidget("Explorer", self)
        d.setWidget(self.explorer)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d)
        self.props = QTextBrowser()
        self.props.setMinimumHeight(140)
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.addWidget(self.props, 1)
        lay.addWidget(QLabel("Material (Excel database):"))
        self.mat_combo = QComboBox()
        self.mat_combo.setEditable(True)
        self.mat_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.mat_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.mat_combo.setMinimumContentsLength(18)
        self.mat_combo.currentIndexChanged.connect(lambda *_: self._material_preview())
        lay.addWidget(self.mat_combo)
        self.mat_info = QLabel("")
        self.mat_info.setWordWrap(True)
        self.mat_info.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.mat_info)
        self.mat_group = QCheckBox("apply to all members of the same group")
        lay.addWidget(self.mat_group)
        self.mat_btn = QPushButton("Apply material to selected member(s)")
        self.mat_btn.clicked.connect(lambda: self.apply_material())
        lay.addWidget(self.mat_btn)
        self.report_btn = QPushButton("Open report of the selection")
        self.report_btn.clicked.connect(lambda: self._sel_report())
        lay.addWidget(self.report_btn)
        d2 = QDockWidget("Properties", self)
        d2.setWidget(box)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, d2)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        d3 = QDockWidget("Warnings / diagnostics", self)
        d3.setWidget(self.log)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, d3)
        self._docks = (d, d2, d3)

    def _act(self, menu, text, slot, shortcut=None, checkable=False, checked=False):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setCheckable(checkable)
        if checkable:
            a.setChecked(checked)
            a.toggled.connect(slot)
        else:
            a.triggered.connect(lambda *_: slot())
        menu.addAction(a)
        return a

    def _build_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("&File")
        new = f.addMenu("New")
        self._act(new, "Golden Gate Bridge - 3D model", lambda: self.new_model("3D"))
        self._act(new, "Golden Gate Bridge - 2D model", lambda: self.new_model("2D"))
        self._act(new, "Demo building (NSCP wind + seismic)", lambda: self.new_model("demo"))
        self._act(f, "Open...", self.open_model, "Ctrl+O")
        self._act(f, "Retrieve Backup...", self.retrieve_backup)
        self._act(f, "Save", self.save_model, "Ctrl+S")
        self._act(f, "Save As...", lambda: self.save_model(True))
        self._act(f, "Open Session (model + results)...", self.open_session)
        self._act(f, "Save Session (model + results)...", self.save_session)
        f.addSeparator()
        imp = f.addMenu("Import")
        self._act(imp, "Flat File...", self.import_flat)
        ex = f.addMenu("Export")
        self._act(ex, "Model to Excel...", lambda: self._export("model_xlsx"))
        self._act(ex, "Results to Excel...", lambda: self._export("results_xlsx"))
        self._act(ex, "Results to CSV...", lambda: self._export("results_csv"))
        self._act(ex, "DXF...", lambda: self._export("dxf"))
        self._act(ex, "Flat File...", lambda: self._export("flat"))
        self._act(ex, "Drawing Set (PDF)...", lambda: self._export("drawings"))
        self._act(ex, "Calculation Report (HTML)...", lambda: self._export("report_html"))
        self._act(ex, "Calculation Report (PDF)...", lambda: self._export("report_pdf"))
        f.addSeparator()
        self._act(f, "Exit", self.close, "Ctrl+Q")
        v = mb.addMenu("&View")
        for name in ("ISO", "XY", "XZ", "YZ"):
            self._act(v, name + " view", lambda n=name: self.view.zoom_extents(n))
        self._act(v, "Zoom extents", lambda: self.view.zoom_extents())
        v.addSeparator()
        self._act(v, "Member labels", lambda on: (setattr(self.view, "show_labels", on), self.view.update()), checkable=True)
        self._act(v, "Node markers", lambda on: (setattr(self.view, "show_nodes", on), self.view.update()), checkable=True)
        self._act(v, "Supports", lambda on: (setattr(self.view, "show_supports", on), self.view.update()), checkable=True, checked=True)
        a = mb.addMenu("&Analysis")
        self._act(a, "Solve all cases and combinations", self.solve, "F5")
        self._act(a, "Code check (AISC 360-10 / NSCP 2015)", self.run_checks, "F6")
        self._act(a, "Model checks...", self.model_checks)
        self._act(a, "Modal analysis and response spectrum...", self.open_modal_dialog, "Ctrl+M")
        self.method_group = QActionGroup(self)
        mm = a.addMenu("Design method")
        for meth in ("LRFD", "ASD"):
            act = self._act(mm, meth, lambda on, m=meth: on and self._set_method(m), checkable=True, checked=(meth == "LRFD"))
            self.method_group.addAction(act)
        lm = mb.addMenu("&Loads")
        self._act(lm, "Load cases, loads and combinations...", self.open_load_editor, "Ctrl+L")
        self._act(lm, "Add nodal load to selected node...", lambda: self.open_load_editor(1))
        self._act(lm, "Add member load to selected member...", lambda: self.open_load_editor(2))
        um = mb.addMenu("&Units")
        self.unit_group = QActionGroup(self)
        for name in PRESETS:
            act = self._act(um, name, lambda on, n=name: on and self._set_units(n), checkable=True, checked=(name == "Metric (kN, m, mm)"))
            self.unit_group.addAction(act)
        self._act(um, "Custom units...", self.custom_units)
        a.addSeparator()
        self._act(a, "Solve selected load case only", self.solve_selected_case, "Shift+F5")
        h = mb.addMenu("&Help")
        self._act(h, "Assumptions and limitations", self.show_assumptions)

    def _build_toolbar(self):
        tb = QToolBar("Main")
        self.addToolBar(tb)
        self.dim_combo = QComboBox()
        self.dim_combo.addItems(["3D", "2D"])
        self.dim_combo.currentTextChanged.connect(self._dimension_changed)
        tb.addWidget(QLabel(" Model: "))
        tb.addWidget(self.dim_combo)
        tb.addSeparator()
        for name in ("ISO", "XY", "XZ", "YZ"):
            self._act(tb, name, lambda n=name: self.view.zoom_extents(n))
        tb.addSeparator()
        tb.addWidget(QLabel(" Load: "))
        self.result_combo = QComboBox()
        self.result_combo.setMinimumWidth(320)
        self.result_combo.currentIndexChanged.connect(self._result_selected)
        tb.addWidget(self.result_combo)
        tb.addWidget(QLabel(" Scale x"))
        self.scale_spin = QDoubleSpinBox()
        self.scale_spin.setRange(0.1, 50.0)
        self.scale_spin.setValue(1.0)
        self.scale_spin.setSingleStep(0.5)
        self.scale_spin.valueChanged.connect(lambda v: (setattr(self.view, "defl_factor", v), self.view.set_mode(self.view.mode)))
        tb.addWidget(self.scale_spin)
        tb.addSeparator()
        tb.addWidget(QLabel(" Select: "))
        self.pick_group = QActionGroup(self)
        for text, mode in (("Members", "member"), ("Nodes", "node")):
            pa = QAction(text, self)
            pa.setCheckable(True)
            pa.setChecked(mode == "member")
            pa.triggered.connect(lambda _=False, m=mode: setattr(self.view, "pick_mode", m))
            self.pick_group.addAction(pa)
            tb.addAction(pa)
        rb = QToolBar("Results")
        self.addToolBar(Qt.ToolBarArea.BottomToolBarArea, rb)
        self.mode_group = QActionGroup(self)
        self.mode_actions = {}
        for mode in MODES:
            a = QAction(mode.capitalize(), self)
            a.setCheckable(True)
            a.setChecked(mode == "undeformed")
            a.triggered.connect(lambda _=False, m=mode: self._set_mode(m))
            self.mode_group.addAction(a)
            rb.addAction(a)
            self.mode_actions[mode] = a

    # ------------------------------------------------------------------------------------------------- state refresh
    def _flush_log(self):
        lines = self.project.log_lines
        for ln in lines[self._log_seen:]:
            self.log.appendPlainText(ln)
        self._log_seen = len(lines)

    def _model_changed(self):
        P = self.project
        from gg_solver import __version__
        self.setWindowTitle(f"Golden Gate Bridge - structural solver {__version__}  |  {P.model.name}  [{P.model.dimension}]")
        self.dim_combo.blockSignals(True)
        self.dim_combo.setCurrentText(P.model.dimension)
        self.dim_combo.blockSignals(False)
        self.view.sel_members.clear()
        self.view.sel_node = None
        self._set_mode("undeformed")
        self.mode_actions["undeformed"].setChecked(True)
        self._fill_result_combo()
        self._fill_materials()
        self._fill_explorer()
        self.view.zoom_extents()
        self._arch_dirty = True
        self.props.setHtml("<p>Click a member or node. Double-click (or right-click) opens the code-check report.</p>")
        self._flush_log()

    def _fill_result_combo(self):
        self.result_combo.blockSignals(True)
        self.result_combo.clear()
        keys = self.project.result_keys()
        for k, label in keys:
            self.result_combo.addItem(label, k)
        pick = next((i for i, (k, l) in enumerate(keys) if "1.2D" in l and "L" in l), 0)
        if keys:
            self.result_combo.setCurrentIndex(pick)
        self.result_combo.blockSignals(False)
        self.view.result_key = keys[pick][0] if keys else None

    def _fill_explorer(self):
        t = self.explorer
        t.clear()
        P = self.project
        def group(title, items):
            top = QTreeWidgetItem([title])
            for text, key in items:
                it = QTreeWidgetItem([text])
                it.setData(0, Qt.ItemDataRole.UserRole, key)
                top.addChild(it)
            t.addTopLevelItem(top)
            top.setExpanded(True)
        group("Model", [(f"Nodes ({len(P.model.nodes)})", "m:Nodes"), (f"Members ({len(P.model.members)})", "m:Members"), ("Sections", "m:Sections"),
                        ("Materials", "m:Materials"), ("Supports", "m:Supports"), ("Links", "m:Links"), ("Load cases", "m:LoadCases"),
                        ("Loads", "m:Loads"), ("Combinations", "m:Combinations")])
        group("Results", [("Mode shapes (modal analysis)", "r:ModalAnalysis"), ("Response spectrum (CQC base shear)", "r:ResponseSpectrum"),
                          ("Displacements (envelope)", "r:Displacements"), ("Reactions (envelope)", "r:Reactions"), ("Member forces (envelope)", "r:MemberForces"),
                          ("Design results (code check)", "r:CodeCheck"), ("Story drift", "r:StoryDrift")])
        group("Reports", [("Material take-off", "t:takeoff"), ("Calculation report", "t:report")])

    # ------------------------------------------------------------------------------------------------- commands
    def _guard(self, fn, *a):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return fn(*a)
        except Exception as ex:
            self.project.log(f"{type(ex).__name__}: {ex}", "ERROR")
            self._flush_log()
            QMessageBox.critical(self, "Error", f"{type(ex).__name__}: {ex}")
        finally:
            QApplication.restoreOverrideCursor()

    def new_model(self, kind):
        if kind == "demo":
            self._guard(self.project.new_demo_building)
        else:
            self._guard(self.project.new_bridge, kind)
        if self.project.has_model:
            self._model_changed()

    def _dimension_changed(self, dim):
        if self.project.has_model and dim != self.project.model.dimension:
            self._guard(self.project.set_dimension, dim)
            self._model_changed()

    def _busy(self):
        return self._worker is not None and self._worker.isRunning()

    def solve(self, then_check=False, only_case=None):
        """Solve in a background thread: the window stays alive whatever happens in the solver."""
        if self._busy():
            self.statusBar().showMessage("a solve is already running")
            return
        if not self.project.has_model:
            return
        self._worker = SolveWorker(self.project, then_check, [only_case] if only_case else None, self)
        self._worker.progress.connect(lambda i, n, name: self.statusBar().showMessage(f"solving case {i}/{n}: {name}"))
        self._worker.finishedOk.connect(self._on_solved)
        self._worker.failed.connect(self._on_solve_failed)
        self.statusBar().showMessage("solving ...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._worker.start()

    def _on_solved(self):
        QApplication.restoreOverrideCursor()
        self._fill_result_combo()
        has_checks = bool(self.project.checks)
        self._set_mode("design" if has_checks else "deflected")
        self.mode_actions["design" if has_checks else "deflected"].setChecked(True)
        self.statusBar().showMessage("solve finished")
        self._flush_log()
        if self._pending:
            kind, ident = self._pending
            self._pending = None
            (self.open_member_report if kind == "member" else self.open_node_report)(ident)

    def _on_solve_failed(self, summary, tb):
        QApplication.restoreOverrideCursor()
        self._pending = None
        self._flush_log()
        self.statusBar().showMessage("solve failed - model and loads are unchanged")
        diagnostics.show_error(summary, tb, "Solve failed")

    def solve_selected_case(self):
        key = self.result_combo.currentData() or ""
        cid = int(key[5:]) if key.startswith("case:") else (next((c for c, cs in self.project.model.cases.items() if cs.enabled), None))
        self.solve(only_case=cid)

    def run_checks(self):
        if not self.project.combo_results or self.project.is_stale():
            self.solve(then_check=True)
        else:
            self._guard(self.project.run_checks)
            self._set_mode("design")
            self.mode_actions["design"].setChecked(True)
            self._flush_log()

    def _set_method(self, m):
        self.project.method = m
        self.project.checks, self.project.checked_revision = {}, None
        self.project.log(f"design method set to {m}: run the code check again")
        self._flush_log()

    def model_checks(self):
        from gg_solver.checks import check_model
        try:
            issues = check_model(self.project.model)
            text = "\n".join(f"[{i.level}] {i.code}: {i.message if hasattr(i, 'message') else i}" for i in issues) or "No model-check problems found."
        except Exception as ex:
            text = f"model check failed to run: {ex}"
        QMessageBox.information(self, "Model checks", text[:4000])

    def _set_mode(self, mode):
        if mode != "undeformed" and not self.project.case_results:
            self.project.log(f"'{mode}' needs results: solve first (F5)", "WARNING")
            self._flush_log()
            mode = "undeformed"
            self.mode_actions["undeformed"].setChecked(True)
        if mode == "design" and not self.project.checks:
            self.project.log("run the code check first (F6): showing undeformed", "WARNING")
            self._flush_log()
            mode = "undeformed"
            self.mode_actions["undeformed"].setChecked(True)
        self.view.set_mode(mode, self.result_combo.currentData() if self.result_combo.count() else None)

    def _result_selected(self, _):
        self.view.set_mode(self.view.mode, self.result_combo.currentData())

    # ------------------------------------------------------------------------------------------------- selection / reports
    def _member_selected(self, mid):
        P = self.project
        m = P.model.members[mid]
        c = P.checks.get(mid)
        chk = (f"<br>unity <b>{c.unity:.3f}</b> {c.result} ({c.governing})" if c is not None and c.supported else "<br><i>not checked</i>")
        mat = P.model.materials.get(m.material)
        u = P.units
        mt = (f"{m.material} ({mat.category})<br>E = {u.fmt('stress', mat.E)}, Fy = {u.fmt('stress', mat.fy)}, Fu = {u.fmt('stress', mat.fu)}<br>"
              f"unit weight = {u.fmt('unit_weight', mat.gamma)}") if mat else m.material
        self.props.setHtml(f"<b>Member {mid}</b> [{m.group}]<br>nodes N{m.i}-N{m.j}, L = {u.fmt('length', P.model.member_length(m), 3)}<br>"
                           f"section {m.section}<br>material {mt}<br>mult x{m.mult:g}, kind {m.kind}{chk}")
        i = self.mat_combo.findData(m.material)
        if i >= 0:
            self.mat_combo.setCurrentIndex(i)
        self._material_preview()

    def _node_selected(self, nid):
        n = self.project.model.nodes[nid]
        self.props.setHtml(f"<b>Node {nid}</b><br>({n.x:.3f}, {n.y:.3f}, {n.z:.3f}) m<br>{'support' if nid in self.project.model.supports else 'free node'}")

    def _sel_report(self):
        if self.view.sel_members:
            self.open_member_report(sorted(self.view.sel_members)[0])
        elif self.view.sel_node is not None:
            self.open_node_report(self.view.sel_node)

    def _ensure_results(self, kind, ident):
        """A report needs results: solve first (automatically) and open the report when the solve has finished."""
        if self.project.case_results and not self.project.is_stale():
            return True
        if not self._busy():
            self._pending = (kind, ident)
            self.project.log("no current results: solving automatically before opening the report")
            self.solve(then_check=(kind == "member"))
        return False

    def open_member_report(self, mid):
        if not self._ensure_results("member", mid):
            return
        if not self.project.checks:                                # make the code check available for the envelope report
            self._guard(self.project.run_checks)
        key = self.result_combo.currentData() if self.view.mode != "design" and self.result_combo.count() else "Envelope"
        ReportDialog(self.project, "member", mid, self, "Envelope").exec()
        self._flush_log()
        self.view.update()

    def open_node_report(self, nid):
        if not self._ensure_results("node", nid):
            return
        ReportDialog(self.project, "node", nid, self).exec()

    def _explorer_open(self, item, _col=0):
        key = item.data(0, Qt.ItemDataRole.UserRole)
        if not key:
            return
        kind, _, name = key.partition(":")
        P = self.project
        try:
            if kind == "m":
                hdr, rows = X._model_tables(P.model, P.units)[name]
                TableDialog(name, hdr, rows, self).exec()
            elif kind == "r":
                if name in ("ModalAnalysis", "ResponseSpectrum"):
                    if P.modal_stale():
                        self.run_modal(P.n_modes)
                        return
                elif not P.combo_results:
                    self.solve()
                if name == "CodeCheck" and not P.checks:
                    self.run_checks()
                tables = X._result_tables(P)
                if name in tables:
                    TableDialog(name, *tables[name], parent=self).exec()
                else:
                    QMessageBox.information(self, name, "Not available for this model (no levels / not checked).")
            elif key == "t:takeoff":
                TableDialog("Material take-off", ["group", "section", "material", "count", "length [m]", "weight [kN]", "mass [t]"], takeoff_rows(P.model), self).exec()
            elif key == "t:report":
                ReportDialog(P, "full", None, self).exec()
        except Exception as ex:
            traceback.print_exc()
            QMessageBox.critical(self, "Error", f"{type(ex).__name__}: {ex}")

    # ------------------------------------------------------------------------------------------------- files
    def open_model(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open model", "", "Model (*.json *.ggm);;All files (*)")
        if path and self._guard(self.project.open_model, path):
            self._model_changed()

    def retrieve_backup(self):
        files = self.project.list_backups()
        if not files:
            QMessageBox.information(self, "Retrieve Backup", "No backups found.")
            return
        item, ok = QInputDialog.getItem(self, "Retrieve Backup", "Backup:", [os.path.basename(f) for f in files], 0, False)
        if ok and self._guard(self.project.open_model, files[[os.path.basename(f) for f in files].index(item)]):
            self._model_changed()

    def save_model(self, as_new=False):
        path = None if as_new else self.project.path
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save model", "model.json", "Model (*.json)")
        if path:
            self._guard(self.project.autosave) if self.project.path and not as_new else None
            self._guard(self.project.save_model, path)
            self._flush_log()

    def open_session(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open session", "", "Session (*.ggsession)")
        if path and self._guard(self.project.load_session, path):
            self._model_changed()

    def save_session(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save session", "session.ggsession", "Session (*.ggsession)")
        if path:
            self._guard(self.project.save_session, path)
            self._flush_log()

    def import_flat(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import flat file", "", "Flat file (*.flat *.txt)")
        if path:
            def go():
                self.project.model = X.import_flat_file(path)
                self.project._reset_results()
                self.project.log(f"flat file imported: {path}")
            self._guard(go)
            self._model_changed()

    def _export(self, what):
        P = self.project
        need_results = what in ("results_xlsx", "results_csv")
        if need_results and not P.combo_results:
            self.solve()
        if need_results and not P.combo_results:
            return
        spec = {"model_xlsx": ("model.xlsx", "Excel (*.xlsx)"), "results_xlsx": ("results.xlsx", "Excel (*.xlsx)"), "dxf": ("model.dxf", "DXF (*.dxf)"),
                "flat": ("model.flat", "Flat file (*.flat)"), "drawings": ("drawing_set.pdf", "PDF (*.pdf)"), "report_html": ("report.html", "HTML (*.html)"),
                "report_pdf": ("report.pdf", "PDF (*.pdf)")}
        if what == "results_csv":
            path = QFileDialog.getExistingDirectory(self, "Folder for CSV files")
        else:
            path, _ = QFileDialog.getSaveFileName(self, "Export", spec[what][0], spec[what][1])
        if not path:
            return
        if what == "drawings" and not P.combo_results:
            P.log("drawing set exported without analysis results (sheet S-06 needs a solve)", "WARNING")
        fn = {"model_xlsx": lambda: X.export_model_excel(P.model, path), "results_xlsx": lambda: X.export_results_excel(P, path),
              "results_csv": lambda: X.export_results_csv(P, path), "dxf": lambda: X.export_dxf(P.model, path), "flat": lambda: X.export_flat_file(P.model, path),
              "drawings": lambda: X.export_drawing_set_pdf(P, path), "report_html": lambda: X.export_report_html(P, path),
              "report_pdf": lambda: X.export_report_pdf(P, path)}[what]
        if self._guard(fn) is not None:
            P.log(f"exported {what} -> {path}")
        self._flush_log()

    # ------------------------------------------------------------------------------------------------- architectural tab
    def _tab_changed(self, idx):
        if idx == 1 and self._arch_dirty:
            self._load_arch()

    def _load_arch(self):
        lay = self.arch_holder.layout()
        while lay.count():
            w = lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        P = self.project
        try:
            if getattr(P.model, "bridge", None) is None:
                raise RuntimeError("the architectural view is available for the Golden Gate bridge models only")
            from gg_solver.bridge_model import build_bridge, to_viewer_model
            src = P.model
            if src.dimension == "2D":                                   # same geometry: the 3D build of the same parameters
                if self._arch_model3d is None:
                    self._arch_model3d = build_bridge("3D", P.catalog, getattr(src.bridge, "params", None))
                src = self._arch_model3d
            from .viewer3d_gl import Viewer3DGL
            self._arch = Viewer3DGL()
            self._arch.set_model(to_viewer_model(src), title="Golden Gate Bridge - Architectural View")
            lay.addWidget(self._arch)
            self._arch_dirty = False
        except Exception as ex:
            lay.addWidget(QLabel(f"Architectural view unavailable: {type(ex).__name__}: {ex}\n"
                                 "It needs PyQt6 + PyOpenGL and an OpenGL 2.1 capable driver (pip install -r requirements.txt)."))
            P.log(f"architectural viewer not loaded: {ex}", "WARNING")
            self._flush_log()

    def show_assumptions(self):
        txt = "\n".join(["Model assumptions:"] + [f"- {a}" for a in self.project.model.assumptions] +
                        ["", "Code: AISC 360-10 member checks (NSCP 2015 adopts AISC 360); NSCP constants are flagged UNVERIFIED until compared with the instructor-approved copy.",
                         "Visualization-only: sky, water, clouds, Fort Point, traffic, lamps (architectural tab)."])
        QMessageBox.information(self, "Assumptions and limitations", txt[:6000])

    def _fill_materials(self):
        """Every material of the Excel database (nothing hard-coded)."""
        self.mat_combo.blockSignals(True)
        self.mat_combo.clear()
        try:
            for lab, cat, usable in self.project.material_list():
                self.mat_combo.addItem(f"{lab}   [{cat}]" + ("" if usable else "   (incomplete in database: no E)"), lab)
        except Exception as ex:
            self.project.log(f"material database could not be read: {ex}", "WARNING")
        self.mat_combo.blockSignals(False)
        self._material_preview()

    def _material_preview(self):
        lab = self.mat_combo.currentData()
        if not lab:
            self.mat_info.setText("")
            return
        try:
            m, u = self.project.material_props(lab), self.project.units
            steel = CC.is_steel(m)
            self.mat_info.setText(f"E {u.fmt('stress', m.E)} &nbsp; G {u.fmt('stress', m.G)} &nbsp; nu {m.nu:g}<br>Fy {u.fmt('stress', m.fy)} &nbsp; Fu {u.fmt('stress', m.fu)}"
                                  f"<br>unit weight {u.fmt('unit_weight', m.gamma)} &nbsp; alpha {m.alpha:.3g}"
                                  + ("" if steel else "<br><i>not structural steel: no AISC 360 code check</i>"))
        except Exception as ex:
            self.mat_info.setText(f"<i>{str(ex)[:220]}</i>")

    def apply_material(self):
        ids = sorted(self.view.sel_members)
        if not ids:
            QMessageBox.information(self, "Select members", "Click one or more members in the structural view first (Ctrl+click for several).")
            return
        lab = self.mat_combo.currentData()
        if not lab:
            return
        try:
            n = self.project.assign_material(ids, lab, self.mat_group.isChecked())
        except ValueError as ex:
            QMessageBox.warning(self, "Material cannot be applied", str(ex))
            return
        self._fill_explorer()
        self._member_selected(ids[0])
        self.view.set_mode(self.view.mode)
        self._flush_log()
        self.statusBar().showMessage(f"material {lab} assigned to {n} member(s): results are stale, solve again")

    def open_modal_dialog(self):
        if self._modal_dlg is None:
            self._modal_dlg = ModalDialog(self.project, self)
            self._modal_dlg.runRequested.connect(self.run_modal)
            self._modal_dlg.showMode.connect(self._show_mode)
        self._modal_dlg.refresh()
        self._modal_dlg.show()
        self._modal_dlg.raise_()

    def run_modal(self, n_modes=30):
        if self._busy() or (self._mworker is not None and self._mworker.isRunning()):
            return
        self._mworker = ModalWorker(self.project, n_modes, self)
        self._mworker.finishedOk.connect(self._on_modal_done)
        self._mworker.failed.connect(self._on_solve_failed)
        self.statusBar().showMessage("modal analysis ...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._mworker.start()

    def _on_modal_done(self):
        QApplication.restoreOverrideCursor()
        self._fill_result_combo()
        self._flush_log()
        self.statusBar().showMessage("modal analysis finished")
        if self._modal_dlg is not None:
            self._modal_dlg.refresh()

    def _show_mode(self, k):
        i = self.result_combo.findData(f"mode:{k}")
        if i >= 0:
            self.result_combo.setCurrentIndex(i)
            self._set_mode("deflected")
            self.mode_actions["deflected"].setChecked(True)

    def open_load_editor(self, tab=0):
        if self._load_dlg is None:
            self._load_dlg = LoadEditorDialog(self.project, self.view, self)
            self._load_dlg.changed.connect(self._loads_changed)
        self._load_dlg.refresh_all()
        self._load_dlg.goto(tab if isinstance(tab, int) else 0)
        self._load_dlg.show()
        self._load_dlg.raise_()

    def _loads_changed(self):
        self._fill_explorer()
        self.view.set_mode(self.view.mode)
        self._flush_log()

    def _set_units(self, name):
        if self._busy():
            return
        self.project.set_units(name)
        self._units_refresh()

    def custom_units(self):
        items = ["m", "mm", "ft", "in"]
        L, ok = QInputDialog.getItem(self, "Custom units", "Length (loads, coordinates):", items, 0, False)
        if not ok:
            return
        S, ok = QInputDialog.getItem(self, "Custom units", "Small length (sections, deflections):", ["mm", "in", "m", "ft"], 0, False)
        if not ok:
            return
        F, ok = QInputDialog.getItem(self, "Custom units", "Force:", ["kN", "N", "kip", "lb"], 0, False)
        if not ok:
            return
        T, ok = QInputDialog.getItem(self, "Custom units", "Stress:", ["MPa", "kPa", "ksi", "psi"], 0, False)
        if ok:
            self.project.set_units(UnitSystem(L, S, F, T, "Custom"))
            self._units_refresh()

    def _units_refresh(self):
        if self._modal_dlg is not None:
            self._modal_dlg.close()
            self._modal_dlg = None
        if self._load_dlg is not None:                       # its forms carry unit labels: rebuild on next use
            self._load_dlg.close()
            self._load_dlg = None
        self.view.set_mode(self.view.mode)
        self._flush_log()
        self.statusBar().showMessage(f"display units: {self.project.units!r}")

    def closeEvent(self, e):
        if self._busy():
            self._worker.wait(5000)
        try:
            if self.project.has_model and self.project.path is None:
                self.project.autosave()
        except Exception:
            pass
        super().closeEvent(e)


diagnostics.wrap_class(MainWindow)
