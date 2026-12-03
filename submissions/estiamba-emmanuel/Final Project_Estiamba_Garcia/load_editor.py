"""Load editor: load cases, nodal loads, member loads (uniform / linear / point) and combinations.
Values are typed and shown in the selected DISPLAY units; everything is converted to solver units through gg_solver.loads_io
and stored in the model, so a load that is listed here IS part of the analysis."""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QTabWidget, QWidget, QTableWidget, QTableWidgetItem, QComboBox, QLineEdit,
                             QPushButton, QLabel, QFormLayout, QMessageBox, QCheckBox, QAbstractItemView)

from gg_solver import loads_io as LIO
from gg_solver.model3d import NodalLoad, MemberDistributedLoad, MemberPointLoad, TemperatureLoad

CATEGORIES = ["D", "L", "Lr", "W", "E", "T", "SDL"]
KINDS = [("Uniform", "udl"), ("Linear (trapezoid)", "linear"), ("Point", "point")]


def _table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def _item(text, editable=False, data=None):
    it = QTableWidgetItem(str(text))
    if not editable:
        it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if data is not None:
        it.setData(Qt.ItemDataRole.UserRole, data)
    return it


class LoadEditorDialog(QDialog):
    changed = pyqtSignal()

    def __init__(self, project, view=None, parent=None):
        super().__init__(parent)
        self.project, self.view = project, view
        self.setWindowTitle("Load cases, loads and combinations")
        self.resize(980, 620)
        lay = QVBoxLayout(self)
        self.info = QLabel("")
        self.info.setWordWrap(True)                                     # long unit / stale messages must wrap, not overlap
        lay.addWidget(self.info)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self._build_cases()
        self._build_nodal()
        self._build_member()
        self._build_combos()
        self.refresh_all()

    # ---- helpers ------------------------------------------------------------------------------------------------
    def _run(self, fn):
        try:
            fn()
        except (ValueError, KeyError, IndexError) as ex:
            QMessageBox.warning(self, "Cannot apply", str(ex))
            return False
        self.changed.emit()
        self.refresh_all()
        return True

    def _case_combo(self):
        c = QComboBox()
        c.currentIndexChanged.connect(lambda *_: self.refresh_all(keep_combo=True))
        return c

    def _fill_case_combo(self, combo):
        cur = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for cid, c in self.project.model.cases.items():
            combo.addItem(f"{cid}: {c.name} ({c.category}){'' if c.enabled else ' [disabled]'}", cid)
        i = combo.findData(cur)
        combo.setCurrentIndex(i if i >= 0 else 0)
        combo.blockSignals(False)

    def _selected_row_data(self, table):
        r = table.currentRow()
        if r < 0:
            raise ValueError("select a row in the table first")
        return table.item(r, 0).data(Qt.ItemDataRole.UserRole)

    # ---- cases ---------------------------------------------------------------------------------------------------
    def _build_cases(self):
        w = QWidget(); v = QVBoxLayout(w)
        self.t_cases = _table(["ID", "Name", "Category", "Enabled", "Self-weight factor"])
        v.addWidget(self.t_cases)
        f = QHBoxLayout()
        self.c_name, self.c_cat, self.c_sw = QLineEdit(), QComboBox(), QLineEdit("0")
        self.c_cat.setEditable(True); self.c_cat.addItems(CATEGORIES)
        for lab, wd in (("Name", self.c_name), ("Category", self.c_cat), ("Self-weight factor (1 = own weight)", self.c_sw)):
            f.addWidget(QLabel(lab)); f.addWidget(wd)
        v.addLayout(f)
        b = QHBoxLayout()
        for text, fn in (("Add case", self._add_case), ("Apply table edits", self._apply_cases), ("Delete selected case", self._del_case)):
            btn = QPushButton(text); btn.clicked.connect(fn); b.addWidget(btn)
        v.addLayout(b)
        hint = QLabel("Edit Name / Category / Enabled / Self-weight in the table, then 'Apply table edits'. Disabled cases are not solved and are ignored by combinations.")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.tabs.addTab(w, "Load cases")

    def _add_case(self):
        self._run(lambda: self.project.new_case(self.c_name.text(), self.c_cat.currentText().strip() or "D", LIO.num(self.c_sw.text(), "self-weight factor")))

    def _apply_cases(self):
        def go():
            for r in range(self.t_cases.rowCount()):
                cid = self.t_cases.item(r, 0).data(Qt.ItemDataRole.UserRole)
                c = self.project.model.cases[cid]
                name, cat = self.t_cases.item(r, 1).text(), self.t_cases.item(r, 2).text().strip()
                en = self.t_cases.item(r, 3).checkState() == Qt.CheckState.Checked
                sw = LIO.num(self.t_cases.item(r, 4).text(), "self-weight factor")
                if (name, cat) != (c.name, c.category):
                    self.project.rename_case(cid, name, cat)
                if sw != c.self_weight_factor:
                    self.project.set_self_weight(cid, sw)
                if en != c.enabled:
                    self.project.set_case_enabled(cid, en)
        self._run(go)

    def _del_case(self):
        def go():
            cid = self._selected_row_data(self.t_cases)
            if QMessageBox.question(self, "Delete load case", f"Delete load case {cid} and all its loads?") == QMessageBox.StandardButton.Yes:
                self.project.delete_case(cid)
        self._run(go)

    # ---- nodal loads ---------------------------------------------------------------------------------------------
    def _build_nodal(self):
        w = QWidget(); v = QVBoxLayout(w)
        self.n_case = self._case_combo()
        v.addWidget(self.n_case)
        self.t_nodal = _table(["#", "Node", "Components"])
        self.t_nodal.itemSelectionChanged.connect(self._nodal_to_form)
        v.addWidget(self.t_nodal)
        form = QFormLayout()
        self.n_node = QLineEdit("1")
        self.n_f = [QLineEdit("0") for _ in range(6)]
        self.n_labels = []
        row = QHBoxLayout(); row.addWidget(self.n_node)
        btn = QPushButton("Use selected node"); btn.clicked.connect(self._use_node); row.addWidget(btn)
        form.addRow("Node", row)
        for i, nm in enumerate(("Fx", "Fy", "Fz", "Mx", "My", "Mz")):
            lab = QLabel(nm); self.n_labels.append(lab); form.addRow(lab, self.n_f[i])
        v.addLayout(form)
        b = QHBoxLayout()
        for text, fn in (("Add load", self._add_nodal), ("Update selected", self._upd_nodal), ("Delete selected", self._del_nodal)):
            btn = QPushButton(text); btn.clicked.connect(fn); b.addWidget(btn)
        v.addLayout(b)
        self.tabs.addTab(w, "Nodal loads")

    def _use_node(self):
        if self.view is not None and self.view.sel_node is not None:
            self.n_node.setText(str(self.view.sel_node))
        else:
            QMessageBox.information(self, "Select a node", "Switch the view to 'Select nodes' and click a node first.")

    def _nodal_load(self):
        t = [x.text() for x in self.n_f]
        return LIO.nodal_from_display(self.project, int(LIO.num(self.n_node.text(), "node")), *t)

    def _nodal_to_form(self):
        r = self.t_nodal.currentRow()
        if r < 0:
            return
        l = self.project.model.cases[self.n_case.currentData()].loads[self.t_nodal.item(r, 0).data(Qt.ItemDataRole.UserRole)]
        u = self.project.units
        self.n_node.setText(str(l.node))
        for e, (v, q) in zip(self.n_f, ((l.fx, "force"), (l.fy, "force"), (l.fz, "force"), (l.mx, "moment"), (l.my, "moment"), (l.mz, "moment"))):
            e.setText(f"{u.to_display(q, v):.6g}")

    def _add_nodal(self):
        self._run(lambda: self.project.add_load(self.n_case.currentData(), self._nodal_load()))

    def _upd_nodal(self):
        self._run(lambda: self.project.update_load(self.n_case.currentData(), self._selected_row_data(self.t_nodal), self._nodal_load()))

    def _del_nodal(self):
        self._run(lambda: self.project.delete_load(self.n_case.currentData(), self._selected_row_data(self.t_nodal)))

    # ---- member loads --------------------------------------------------------------------------------------------
    def _build_member(self):
        w = QWidget(); v = QVBoxLayout(w)
        self.m_case = self._case_combo()
        v.addWidget(self.m_case)
        self.t_member = _table(["#", "Type", "Member", "Direction", "Value", "Extent"])
        self.t_member.itemSelectionChanged.connect(self._member_to_form)
        v.addWidget(self.t_member)
        form = QFormLayout()
        self.m_kind = QComboBox(); [self.m_kind.addItem(a, b) for a, b in KINDS]
        self.m_kind.currentIndexChanged.connect(self._kind_changed)
        self.m_member = QLineEdit("1")
        row = QHBoxLayout(); row.addWidget(self.m_member)
        btn = QPushButton("Use selected member"); btn.clicked.connect(self._use_member); row.addWidget(btn)
        self.m_dir = QComboBox(); self.m_dir.addItems(["Y", "X", "Z", "x", "y", "z"])
        self.m_coord = QComboBox(); self.m_coord.addItems(["global", "local"])
        self.m_sense = QComboBox(); self.m_sense.addItem("negative direction (gravity for Y)", -1); self.m_sense.addItem("positive direction", 1)
        self.m_w1, self.m_w2 = QLineEdit("0"), QLineEdit("0")
        self.m_a, self.m_b = QLineEdit("0"), QLineEdit("100")
        self.m_proj = QCheckBox("projected (intensity per unit of projection)")
        self.m_lab1, self.m_lab2, self.m_laba, self.m_labb = QLabel("Magnitude"), QLabel("End magnitude"), QLabel("Start [% of L]"), QLabel("End [% of L]")
        form.addRow("Type", self.m_kind); form.addRow("Member", row); form.addRow("Direction", self.m_dir)
        form.addRow("Coordinates", self.m_coord); form.addRow("Sense", self.m_sense)
        form.addRow(self.m_lab1, self.m_w1); form.addRow(self.m_lab2, self.m_w2); form.addRow(self.m_laba, self.m_a); form.addRow(self.m_labb, self.m_b)
        form.addRow("", self.m_proj)
        v.addLayout(form)
        b = QHBoxLayout()
        for text, fn in (("Add load", self._add_member), ("Update selected", self._upd_member), ("Delete selected", self._del_member)):
            bt = QPushButton(text); bt.clicked.connect(fn); b.addWidget(bt)
        v.addLayout(b)
        self.tabs.addTab(w, "Member loads")
        self._kind_changed()

    def _use_member(self):
        if self.view is not None and self.view.sel_members:
            self.m_member.setText(str(sorted(self.view.sel_members)[0]))
        else:
            QMessageBox.information(self, "Select a member", "Click a member in the structural view first.")

    def _kind_changed(self, *_):
        kind = self.m_kind.currentData()
        u = self.project.units
        self.m_w2.setEnabled(kind == "linear")
        self.m_b.setEnabled(kind != "point")
        self.m_proj.setEnabled(kind != "point")
        self.m_lab1.setText(f"Magnitude [{u.label('force' if kind == 'point' else 'dist_force')}]" + (" at start" if kind == "linear" else ""))
        self.m_lab2.setText(f"End magnitude [{u.label('dist_force')}]")
        self.m_laba.setText("Location [% of L]" if kind == "point" else "Start [% of L]")

    def _member_load(self):
        return LIO.member_from_display(self.project, self.m_kind.currentData(), int(LIO.num(self.m_member.text(), "member")), self.m_dir.currentText(),
                                       self.m_coord.currentText(), self.m_sense.currentData(), self.m_w1.text(),
                                       self.m_w2.text() if self.m_kind.currentData() == "linear" else None, self.m_a.text(),
                                       self.m_b.text() if self.m_kind.currentData() != "point" else "100", self.m_proj.isChecked())

    def _member_to_form(self):
        r = self.t_member.currentRow()
        if r < 0:
            return
        l = self.project.model.cases[self.m_case.currentData()].loads[self.t_member.item(r, 0).data(Qt.ItemDataRole.UserRole)]
        u = self.project.units
        self.m_member.setText(str(l.member))
        self.m_dir.setCurrentText(l.direction); self.m_coord.setCurrentText(l.coord)
        self.m_sense.setCurrentIndex(0 if l.direction_factor < 0 else 1)
        if isinstance(l, MemberPointLoad):
            self.m_kind.setCurrentIndex(2); self.m_w1.setText(f"{u.to_display('force', l.magnitude):.6g}"); self.m_a.setText(f"{l.location * 100:g}")
        else:
            self.m_kind.setCurrentIndex(1 if l.magnitude_end is not None else 0)
            self.m_w1.setText(f"{u.to_display('dist_force', l.magnitude):.6g}")
            self.m_w2.setText(f"{u.to_display('dist_force', l.magnitude_end if l.magnitude_end is not None else l.magnitude):.6g}")
            self.m_a.setText(f"{l.start * 100:g}"); self.m_b.setText(f"{l.end * 100:g}"); self.m_proj.setChecked(l.projected)

    def _add_member(self):
        self._run(lambda: self.project.add_load(self.m_case.currentData(), self._member_load()))

    def _upd_member(self):
        self._run(lambda: self.project.update_load(self.m_case.currentData(), self._selected_row_data(self.t_member), self._member_load()))

    def _del_member(self):
        self._run(lambda: self.project.delete_load(self.m_case.currentData(), self._selected_row_data(self.t_member)))

    # ---- combinations --------------------------------------------------------------------------------------------
    def _build_combos(self):
        w = QWidget(); v = QVBoxLayout(w)
        self.t_combo = _table(["ID", "Name", "Method", "Factors", "Code-verified"])
        self.t_combo.itemSelectionChanged.connect(self._combo_to_form)
        v.addWidget(self.t_combo)
        form = QFormLayout()
        self.k_name, self.k_method, self.k_fac = QLineEdit(), QComboBox(), QLineEdit("1.2*D, 1.6*L")
        self.k_method.addItems(["LRFD", "ASD", "SERVICE"])
        form.addRow("Name", self.k_name); form.addRow("Method", self.k_method); form.addRow("Factors (factor*category or factor*case:ID)", self.k_fac)
        v.addLayout(form)
        b = QHBoxLayout()
        for text, fn in (("Add combination", self._add_combo), ("Update selected", self._upd_combo), ("Delete selected", self._del_combo),
                         ("Generate code combinations (UNVERIFIED)", self._gen_combos)):
            bt = QPushButton(text); bt.clicked.connect(fn); b.addWidget(bt)
        v.addLayout(b)
        hint = QLabel("Categories (D, L, W, E ...) address every enabled case of that category; W and E cases act as ALTERNATIVES. "
                      "Generated factors are the REV4 / ASCE 7-type list and still have to be verified against the approved NSCP 2015 copy.")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.tabs.addTab(w, "Combinations")

    def _combo_to_form(self):
        r = self.t_combo.currentRow()
        if r < 0:
            return
        k = next(c for c in self.project.model.combinations if c.id == self.t_combo.item(r, 0).data(Qt.ItemDataRole.UserRole))
        self.k_name.setText(k.name); self.k_method.setCurrentText(k.design_method); self.k_fac.setText(LIO.format_factors(k.factors))

    def _add_combo(self):
        self._run(lambda: self.project.add_combination(self.k_name.text(), self.k_method.currentText(), LIO.parse_factors(self.k_fac.text())))

    def _upd_combo(self):
        self._run(lambda: self.project.update_combination(self._selected_row_data(self.t_combo), self.k_name.text(), self.k_method.currentText(),
                                                          LIO.parse_factors(self.k_fac.text())))

    def _del_combo(self):
        self._run(lambda: self.project.delete_combination(self._selected_row_data(self.t_combo)))

    def _gen_combos(self):
        if QMessageBox.question(self, "Generate combinations", "Replace ALL combinations by the REV4 / ASCE 7-type list (UNVERIFIED against NSCP 2015)?") == QMessageBox.StandardButton.Yes:
            self._run(self.project.regenerate_code_combinations)

    # ---- refresh -------------------------------------------------------------------------------------------------
    def goto(self, tab):
        self.tabs.setCurrentIndex(tab)

    def refresh_all(self, keep_combo=False):
        P, u = self.project, self.project.units
        m = P.model
        self.info.setText(f"Display units: {u!r}.  Loads are stored in solver units (kN, kN*m, kN/m) and ARE used by the analysis."
                          + ("   Results are STALE: solve again." if P.is_stale() and P.case_results else ""))
        self.t_cases.setRowCount(0)
        for cid, c in m.cases.items():
            r = self.t_cases.rowCount(); self.t_cases.insertRow(r)
            self.t_cases.setItem(r, 0, _item(cid, data=cid)); self.t_cases.setItem(r, 1, _item(c.name, True)); self.t_cases.setItem(r, 2, _item(c.category, True))
            en = _item("", False); en.setFlags(en.flags() | Qt.ItemFlag.ItemIsUserCheckable); en.setCheckState(Qt.CheckState.Checked if c.enabled else Qt.CheckState.Unchecked)
            self.t_cases.setItem(r, 3, en); self.t_cases.setItem(r, 4, _item(f"{c.self_weight_factor:g}", True))
        for combo in (self.n_case, self.m_case):
            self._fill_case_combo(combo)
        for lab, q in zip(self.n_labels, ("force", "force", "force", "moment", "moment", "moment")):
            lab.setText(f"{lab.text().split(' [')[0]} [{u.label(q)}]")
        self._kind_changed()
        self.t_nodal.setRowCount(0); self.t_member.setRowCount(0)
        cn, cm = self.n_case.currentData(), self.m_case.currentData()
        for idx, l in enumerate(m.cases[cn].loads if cn in m.cases else []):
            if isinstance(l, NodalLoad):
                row = LIO.load_row(P, l); r = self.t_nodal.rowCount(); self.t_nodal.insertRow(r)
                self.t_nodal.setItem(r, 0, _item(idx, data=idx)); self.t_nodal.setItem(r, 1, _item(l.node)); self.t_nodal.setItem(r, 2, _item(row[3]))
        for idx, l in enumerate(m.cases[cm].loads if cm in m.cases else []):
            if isinstance(l, (MemberDistributedLoad, MemberPointLoad)):
                row = LIO.load_row(P, l); r = self.t_member.rowCount(); self.t_member.insertRow(r)
                self.t_member.setItem(r, 0, _item(idx, data=idx))
                for c_, txt in enumerate(row[:3] + [row[3], row[4]], 1):
                    pass
                for c_, txt in zip(range(1, 6), (row[0], l.member, row[2], row[3], row[4])):
                    self.t_member.setItem(r, c_, _item(txt))
        self.t_combo.setRowCount(0)
        for k in m.combinations:
            r = self.t_combo.rowCount(); self.t_combo.insertRow(r)
            for c_, txt in enumerate((k.id, k.name, k.design_method, LIO.format_factors(k.factors), "yes" if k.verified else "NO")):
                self.t_combo.setItem(r, c_, _item(txt, data=k.id if c_ == 0 else None))


from . import diagnostics  # noqa: E402
# helpers that raise ValueError on purpose for their caller (_run shows it to the user) must NOT be wrapped
diagnostics.wrap_class(LoadEditorDialog, skip=("__init__", "_run", "_selected_row_data", "_nodal_load", "_member_load", "_case_combo", "_fill_case_combo"))
