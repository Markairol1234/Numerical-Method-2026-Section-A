"""editors/properties_editor.py

Interactive structural property editor.

Displays the properties of the currently selected member (or multiple
members) and allows the user to edit material, section, roll angle, group
and end releases.  Every change is applied through the live
StructuralModel, which invalidates analysis results and notifies the
viewport.
"""
from __future__ import annotations

from math import isfinite
from typing import Optional, Sequence

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                             QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                             QVBoxLayout, QWidget)

from core.structural_model import StructuralModel, DEFAULT_MATERIAL, DEFAULT_SECTION


class PropertiesEditor(QWidget):
    """Editable properties for the selected structural member(s).

    Signals
    -------
    member_selected(int)
    """

    member_selected = pyqtSignal(int)

    def __init__(self, model: StructuralModel, parent=None):
        super().__init__(parent)
        self.model = model
        self._member_ids: list[int] = []
        self._suppress = False  # avoid feedback loops while populating

        self.setMinimumWidth(280)
        self._build_ui()
        self.clear()

    # ---------------------------------------------------------------- ui
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        title = QLabel("MEMBER PROPERTIES")
        title.setObjectName("panelTitle")
        layout.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        self.page = QWidget()
        self.page_layout = QVBoxLayout(self.page)
        self.page_layout.setContentsMargins(0, 0, 0, 0)

        # ---- selection info ----
        self.sel_label = QLabel("No member selected")
        self.sel_label.setWordWrap(True)
        self.sel_label.setProperty("bridgeMuted", True)
        self.sel_label.setStyleSheet("font-style: italic;")
        self.page_layout.addWidget(self.sel_label)

        # ---- material ----
        self.mat_group = QGroupBox("Material")
        mat_layout = QFormLayout(self.mat_group)
        self.mat_name = QComboBox()
        self.mat_name.setObjectName("cardValue")
        self.mat_E = QDoubleSpinBox()
        self.mat_E.setRange(0.0, 1e6)
        self.mat_E.setDecimals(3)
        self.mat_E.setSingleStep(1.0)
        self.mat_G = QDoubleSpinBox()
        self.mat_G.setRange(0.0, 1e6)
        self.mat_G.setDecimals(3)
        self.mat_G.setSingleStep(1.0)
        self.mat_rho = QDoubleSpinBox()
        self.mat_rho.setRange(0.0, 1e9)
        self.mat_rho.setDecimals(3)
        self.mat_rho.setSingleStep(1.0)
        self.mat_name.currentTextChanged.connect(self._choose_material)
        mat_layout.addRow("Name", self.mat_name)
        self.mat_E.setSuffix(" GPa")
        self.mat_G.setSuffix(" GPa")
        self.mat_rho.setSuffix(" kg/m\u00b3")
        mat_layout.addRow("E", self.mat_E)
        mat_layout.addRow("G", self.mat_G)
        mat_layout.addRow("Density", self.mat_rho)
        mat_layout.addRow(QLabel("Catalog property edits affect all members using this entry."))
        self.page_layout.addWidget(self.mat_group)

        # ---- section ----
        self.sec_group = QGroupBox("Cross-section")
        sec_layout = QFormLayout(self.sec_group)
        self.sec_name = QComboBox()
        self.sec_name.setObjectName("cardValue")
        self.sec_name.setEditable(True)
        self.sec_name.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.sec_name.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.sec_A = QDoubleSpinBox()
        self.sec_A.setRange(0.0, 1e9)
        self.sec_A.setDecimals(3)
        self.sec_A.setSingleStep(.001)
        self.sec_Iy = QDoubleSpinBox()
        self.sec_Iy.setRange(0.0, 1e15)
        self.sec_Iy.setDecimals(3)
        self.sec_Iy.setSingleStep(1.)
        self.sec_Iz = QDoubleSpinBox()
        self.sec_Iz.setRange(0.0, 1e15)
        self.sec_Iz.setDecimals(3)
        self.sec_Iz.setSingleStep(1.)
        self.sec_J = QDoubleSpinBox()
        self.sec_J.setRange(0.0, 1e15)
        self.sec_J.setDecimals(3)
        self.sec_J.setSingleStep(1.)
        self.sec_name.currentTextChanged.connect(self._choose_section)
        sec_layout.addRow("Name", self.sec_name)
        self.sec_A.setSuffix(" m\u00b2")
        for field in (self.sec_Iy,self.sec_Iz,self.sec_J):
            field.setSuffix(" \u00d710\u207b\u2076 m\u2074")
        sec_layout.addRow("Area", self.sec_A)
        sec_layout.addRow("Iy", self.sec_Iy)
        sec_layout.addRow("Iz", self.sec_Iz)
        sec_layout.addRow("J", self.sec_J)
        self.page_layout.addWidget(self.sec_group)

        # ---- member ----
        self.mem_group = QGroupBox("Member")
        mem_layout = QFormLayout(self.mem_group)
        self.mem_id = QLabel("-")
        self.mem_id.setObjectName("cardValue")
        self.mem_nodes = QLabel("-")
        self.mem_nodes.setWordWrap(True)
        self.mem_beta = QDoubleSpinBox()
        self.mem_beta.setRange(-360.0, 360.0)
        self.mem_beta.setDecimals(2)
        self.mem_beta.setSingleStep(1.0)
        self.group_name = QLineEdit()
        mem_layout.addRow("ID", self.mem_id)
        mem_layout.addRow("Nodes", self.mem_nodes)
        mem_layout.addRow("Roll angle beta (deg)", self.mem_beta)
        mem_layout.addRow("Group",self.group_name)
        self.behavior = QComboBox()
        for label,key in (("Frame — tension/compression","frame"),("Pin-ended frame — releases Rx/Ry/Rz at both ends","pin_ended"),
                          ("Tension-only axial bar — static","tension_only")):
            self.behavior.addItem(label,key)
        self.behavior.setToolTip("Pin-ended frames retain translational behavior. Tension-only bars require nodal loads and no custom releases.")
        mem_layout.addRow("Behavior",self.behavior)
        self.page_layout.addWidget(self.mem_group)

        # ---- releases ----
        self.rel_group = QGroupBox("End releases — local axes")
        rel_layout = QVBoxLayout(self.rel_group)
        names = ["UX", "UY", "UZ", "RX", "RY", "RZ"]
        for side_label, attr in (("Node i", "releases_i"), ("Node j", "releases_j")):
            h = QHBoxLayout()
            h.addWidget(QLabel(side_label))
            row = QHBoxLayout()
            checks = []
            for name in names:
                cb = QCheckBox(name)
                checks.append(cb)
                row.addWidget(cb)
            h.addLayout(row)
            rel_layout.addLayout(h)
            setattr(self, f"rel_{attr}", checks)
        self.page_layout.addWidget(self.rel_group)

        self.feedback = QLabel("Edit values, then select Apply Changes.")
        self.feedback.setWordWrap(True)
        self.page_layout.addWidget(self.feedback)
        self.page_layout.addStretch(1)
        scroll.setWidget(self.page)
        layout.addWidget(scroll)

        # ---- apply / reset ----
        btn_layout = QHBoxLayout()
        self.apply_btn = QPushButton("Apply Changes")
        self.apply_btn.setObjectName("applyBtn")
        self.apply_btn.clicked.connect(self._apply_changes)
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.clicked.connect(self._reload)
        btn_layout.addWidget(self.apply_btn)
        btn_layout.addWidget(self.reset_btn)
        layout.addLayout(btn_layout)

    # ---------------------------------------------------------------- public
    def clear(self) -> None:
        self._member_ids = []
        self.sel_label.setText("No member selected")
        self._set_enabled(False)
        self.member_selected.emit(-1)

    def select_member(self, member_id: int) -> None:
        self.select_members([member_id])

    def select_members(self, member_ids: Sequence[int]) -> None:
        ids = [int(m) for m in member_ids if m in self.model.members]
        self._member_ids = ids
        if not ids:
            self.clear()
            return
        self._suppress = True
        self.sel_label.setText(
            f"{len(ids)} member(s) selected: " + ", ".join(str(i) for i in ids[:6])
            + ("..." if len(ids) > 6 else "")
        )
        # Use the first member as the representative for the form.
        m = self.model.members[ids[0]]
        self.mem_id.setText(str(m.id))
        self.mem_nodes.setText(f"Node {m.node_i} → Node {m.node_j}")
        self.mem_beta.setValue(m.beta)
        self.group_name.setText(m.group)
        for combo, library, assigned in ((self.mat_name,self.model.materials,m.material),
                                         (self.sec_name,self.model.sections,m.section)):
            combo.clear()
            combo.addItems(sorted(library))
            if combo.findText(assigned) < 0:
                combo.addItem(assigned)
            combo.setCurrentText(assigned)
        self._set_enabled(True)
        self._fill_material(m.material)
        self._fill_section(m.section)
        self._fill_releases(m.releases_i, m.releases_j)
        self.behavior.setCurrentIndex(max(0,self.behavior.findData(m.behavior)))
        self.member_baseline = (m.material,m.section,self.mem_beta.value(),m.group,m.behavior,*self.release_values())
        self._suppress = False
        self.member_selected.emit(ids[0])

    def select_node(self, node_id: int) -> None:
        self.clear()

    # ---------------------------------------------------------------- fillers
    def _set_enabled(self, enabled: bool) -> None:
        for w in (self.mat_E, self.mat_G, self.mat_rho,
                  self.sec_A, self.sec_Iy, self.sec_Iz, self.sec_J,
                  self.mem_beta, self.apply_btn, self.reset_btn):
            w.setEnabled(enabled)
        self.group_name.setEnabled(enabled)
        self.behavior.setEnabled(enabled)
        self.rel_group.setEnabled(enabled)
        self.mat_name.setEnabled(enabled)
        self.sec_name.setEnabled(enabled)

    def _fill_material(self, name):
        entry = self.model.materials.get(name)
        widgets = (self.mat_E,self.mat_G,self.mat_rho)
        values = (entry.E/1e9,entry.G/1e9,entry.density) if entry else (0,0,0)
        for field,value in zip(widgets,values):
            field.setValue(value)
            field.setEnabled(entry is not None)
        self.material_baseline = tuple(field.value() for field in widgets)

    def _fill_section(self, name):
        entry = self.model.sections.get(name)
        widgets = (self.sec_A,self.sec_Iy,self.sec_Iz,self.sec_J)
        for field,value,factor in zip(widgets,entry.as_tuple() if entry else (0,)*4,(1,1e6,1e6,1e6)):
            field.setValue(value*factor)
            field.setEnabled(entry is not None)
        self.section_baseline = tuple(field.value() for field in widgets)

    def _choose_material(self, name):
        if not self._suppress:
            self._fill_material(name)

    def _choose_section(self, name):
        if not self._suppress:
            self._fill_section(name)

    def _fill_releases(self, ri, rj):
        for checks,values in ((self.rel_releases_i,ri),(self.rel_releases_j,rj)):
            for i,field in enumerate(checks):
                field.setChecked(i < len(values) and bool(values[i]))

    def release_values(self):
        return tuple(tuple(int(field.isChecked()) for field in checks)
                     for checks in (self.rel_releases_i,self.rel_releases_j))

    def _apply_changes(self):
        ids = [mid for mid in self._member_ids if mid in self.model.members]
        if not ids:
            self.clear()
            return
        material,section = self.mat_name.currentText(),self.sec_name.currentText()
        structural = (material,section,self.mem_beta.value(),self.group_name.text().strip(),self.behavior.currentData())
        old_material,old_section,*_ = self.member_baseline
        if (material != old_material and material not in self.model.materials or
                section != old_section and section not in self.model.sections):
            self.feedback.setText("Select an existing material and section.")
            return
        updates = []
        for kind,name,fields,values,baseline,factors in (
                ("material",material,("E","G","density"),(self.mat_E.value(),self.mat_G.value(),self.mat_rho.value()),
                 self.material_baseline,(1e9,1e9,1)),
                ("section",section,("A","Iy","Iz","J"),(self.sec_A.value(),self.sec_Iy.value(),self.sec_Iz.value(),self.sec_J.value()),
                 self.section_baseline,(1,1e-6,1e-6,1e-6))):
            changes = {key:value*factor for key,value,old,factor in zip(fields,values,baseline,factors) if value!=old}
            if any(value<=0 for value in changes.values()):
                self.feedback.setText("Changed material and section values must be greater than zero.")
                return
            if changes:
                updates.append((kind,name,changes))
        if self.sec_A.isReadOnly() and any(kind=="section" for kind,_,_ in updates):
            self.feedback.setText("Assign a complete section definition. Section constants are read-only here.")
            return
        for name,entry in ((material,self.model.materials.get(material)),(section,self.model.sections.get(section))):
            if entry is None or not all(isfinite(v) and v>0 for v in entry.as_tuple()):
                self.feedback.setText(f"{name}: assign a definition with valid positive analytical properties.")
                return
        attributes = {key:value for key,value,old in zip(("material","section","beta","group","behavior"),structural,self.member_baseline)
                      if value!=old}
        releases = self.release_values()
        for mid in ids:
            member = self.model.members[mid]
            flags = (member.releases_i,member.releases_j)
            final = tuple(tuple(new if new != old else current[i] if i<len(current) else 0
                                for i,(new,old) in enumerate(zip(edited,baseline)))
                          for edited,baseline,current in zip(releases,self.member_baseline[5:],flags))
            if attributes.get("behavior",member.behavior)=="tension_only" and any(any(end) for end in final):
                self.feedback.setText("Clear custom end releases before assigning tension-only behavior.")
                return
        changed = bool(updates or attributes or releases != self.member_baseline[5:])
        for kind,name,values in updates:
            self.model.update_catalog_properties(kind,name,values)
        for mid in ids:
            member = self.model.members[mid]
            if attributes:
                self.model.set_member_properties(mid,**attributes)
            flags = tuple(tuple(new if new!=old else current[i] if i<len(current) else 0
                                for i,(new,old) in enumerate(zip(edited,original)))
                          for edited,original,current in zip(releases,self.member_baseline[5:],
                                                             (member.releases_i,member.releases_j)))
            if any(edited!=original for edited,original in zip(releases,self.member_baseline[5:])) and (
                    flags != (member.releases_i,member.releases_j)):
                self.model.set_member_releases(mid,*flags)
        self._reload()
        self.feedback.setText("Changes applied." if changed else "No changes to apply.")

    def _reload(self):
        if self._member_ids:
            self.select_members(self._member_ids)
            self.feedback.setText("Showing saved model values.")
