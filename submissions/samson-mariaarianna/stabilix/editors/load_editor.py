"""editors/load_editor.py

Nodal and member load editor.

Supports nodal loads (FX FY FZ MX MY MZ, global axes) and member loads
(uniform and concentrated, global or local coordinate systems).  Changes flow
through the live StructuralModel and invalidate analysis results.
"""
from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                             QHBoxLayout, QLabel, QPushButton, QSpinBox,
                             QVBoxLayout, QWidget)

from core.structural_model import StructuralModel
from typing import Optional


class LoadEditor(QWidget):
    """Nodal + member load editor for the selected node or member.

    Signals
    -------
    load_changed()
    """

    load_changed = pyqtSignal()

    def __init__(self, model: StructuralModel, parent=None):
        super().__init__(parent)
        self.model = model
        self._node_id: Optional[int] = None
        self._member_id: Optional[int] = None
        self._suppress = False
        self._build_ui()
        self.clear()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        title = QLabel("LOADS")
        title.setObjectName("panelTitle")
        layout.addWidget(title)

        self.target_label = QLabel("No target selected")
        self.target_label.setWordWrap(True)
        self.target_label.setProperty("bridgeMuted", True)
        self.target_label.setStyleSheet("font-style: italic;")
        layout.addWidget(self.target_label)

        # ---- Nodal loads ----
        self.nodal_group = QGroupBox("Nodal load (global: FX FY FZ MX MY MZ)")
        n_layout = QFormLayout(self.nodal_group)
        self.n_loads = []
        names = ["FX", "FY", "FZ", "MX", "MY", "MZ"]
        for name in names:
            sp = QDoubleSpinBox()
            sp.setRange(-1e12, 1e12)
            sp.setDecimals(3)
            sp.setSingleStep(1.0)
            sp.valueChanged.connect(self._on_nodal_changed)
            self.n_loads.append(sp)
            n_layout.addRow(f"{name} ({'kN' if name.startswith('F') else 'kN*m'})", sp)
        self.btn_n_apply = QPushButton("Apply nodal load")
        self.btn_n_apply.clicked.connect(self._apply_nodal)
        self.btn_n_clear = QPushButton("Clear nodal load")
        self.btn_n_clear.clicked.connect(self._clear_nodal)
        n_btn = QHBoxLayout()
        n_btn.addWidget(self.btn_n_apply)
        n_btn.addWidget(self.btn_n_clear)
        n_layout.addRow(n_btn)
        layout.addWidget(self.nodal_group)

        # ---- Member loads ----
        self.member_group = QGroupBox("Member load")
        m_layout = QVBoxLayout(self.member_group)

        # Uniform
        uni_group = QGroupBox("Uniform member load (per unit length)")
        uni_layout = QFormLayout(uni_group)
        self.uni_member = QSpinBox()
        self.uni_member.setRange(1, 1000000)
        self.uni_wx = QDoubleSpinBox(); self.uni_wy = QDoubleSpinBox(); self.uni_wz = QDoubleSpinBox()
        for w in (self.uni_wx, self.uni_wy, self.uni_wz):
            w.setRange(-1e9, 1e9); w.setDecimals(4); w.setSingleStep(0.1)
        self.uni_system = QComboBox(); self.uni_system.addItems(["global", "local"])
        uni_layout.addRow("Member ID", self.uni_member)
        uni_layout.addRow("wx (kN/m)", self.uni_wx); uni_layout.addRow("wy (kN/m)", self.uni_wy); uni_layout.addRow("wz (kN/m)", self.uni_wz)
        uni_layout.addRow("System", self.uni_system)
        btn_uni = QPushButton("Add uniform load")
        btn_uni.clicked.connect(self._add_uniform)
        uni_layout.addRow(btn_uni)
        m_layout.addWidget(uni_group)

        # Concentrated
        pt_group = QGroupBox("Concentrated member load")
        pt_layout = QFormLayout(pt_group)
        self.pt_member = QSpinBox(); self.pt_member.setRange(1, 1000000)
        self.pt_a = QDoubleSpinBox(); self.pt_a.setRange(0.0, 1e9); self.pt_a.setDecimals(4); self.pt_a.setSingleStep(0.1)
        self.pt_Px = QDoubleSpinBox(); self.pt_Py = QDoubleSpinBox(); self.pt_Pz = QDoubleSpinBox()
        for w in (self.pt_Px, self.pt_Py, self.pt_Pz):
            w.setRange(-1e9, 1e9); w.setDecimals(4); w.setSingleStep(0.1)
        self.pt_system = QComboBox(); self.pt_system.addItems(["global", "local"])
        pt_layout.addRow("Member ID", self.pt_member)
        pt_layout.addRow("a (dist from node i)", self.pt_a)
        pt_layout.addRow("Px (kN)", self.pt_Px); pt_layout.addRow("Py (kN)", self.pt_Py); pt_layout.addRow("Pz (kN)", self.pt_Pz)
        pt_layout.addRow("System", self.pt_system)
        btn_pt = QPushButton("Add point load")
        btn_pt.clicked.connect(self._add_point)
        pt_layout.addRow(btn_pt)
        m_layout.addWidget(pt_group)

        layout.addWidget(self.member_group)

        # Area load group for deck surface
        self.area_group = QGroupBox("Area load (deck surface)")
        a_layout = QFormLayout(self.area_group)
        self.area_member = QSpinBox()
        self.area_member.setRange(1, 1000000)
        self.area_wx = QDoubleSpinBox(); self.area_wy = QDoubleSpinBox(); self.area_wz = QDoubleSpinBox()
        for w in (self.area_wx, self.area_wy, self.area_wz):
            w.setRange(-1e9, 1e9); w.setDecimals(4); w.setSingleStep(0.1)
        self.area_system = QComboBox(); self.area_system.addItems(["global", "local"])
        self.area_dist_method = QComboBox(); self.area_dist_method.addItems(["uniform", "triangulated"])
        a_layout.addRow("Deck ID", self.area_member)
        a_layout.addRow("wx (kPa)", self.area_wx); a_layout.addRow("wy (kPa)", self.area_wy); a_layout.addRow("wz (kPa)", self.area_wz)
        a_layout.addRow("System", self.area_system)
        a_layout.addRow("Distribution", self.area_dist_method)
        btn_area = QPushButton("Add area load")
        btn_area.clicked.connect(self._add_area_load)
        a_layout.addRow(btn_area)
        layout.addWidget(self.area_group)

        layout.addStretch(1)

    # ---------------------------------------------------------------- public
    def clear(self) -> None:
        self._node_id = None
        self._member_id = None
        self.target_label.setText("No target selected")
        self.nodal_group.setEnabled(False)
        self.member_group.setEnabled(False)
        self._suppress = True
        for sp in self.n_loads:
            sp.setValue(0.0)
        self.uni_member.setValue(1); self.uni_wx.setValue(0.0); self.uni_wy.setValue(0.0); self.uni_wz.setValue(0.0)
        self.pt_member.setValue(1); self.pt_a.setValue(0.0); self.pt_Px.setValue(0.0); self.pt_Py.setValue(0.0); self.pt_Pz.setValue(0.0)
        self._suppress = False

    def select_node(self, node_id: int, model_nodes) -> None:
        self._node_id = int(node_id)
        self._member_id = None
        self.target_label.setText(f"Node {node_id} — nodal load")
        self.nodal_group.setEnabled(True)
        self.member_group.setEnabled(False)
        load = self.model.nodal_loads.get(node_id, (0.0,) * 6)
        self._suppress = True
        for sp, v in zip(self.n_loads, load):
            sp.setValue(float(v) / 1000)
        self._suppress = False

    def select_member(self, member_id: int) -> None:
        self._member_id = int(member_id)
        self._node_id = None
        self.target_label.setText(f"Member {member_id} — member load")
        self.nodal_group.setEnabled(False)
        self.member_group.setEnabled(True)
        self.uni_member.setValue(member_id)
        self.pt_member.setValue(member_id)

    # ---------------------------------------------------------------- handlers
    def nodal_values(self):
        previous = self.model.nodal_loads.get(self._node_id, (0.,) * 6)
        return tuple(old if abs(sp.value() - old / 1000) <= .0005 else sp.value() * 1000
                     for sp, old in zip(self.n_loads, previous))

    def _on_nodal_changed(self) -> None:
        # Live-update as the user spins (cheap, no solve triggered here).
        if self._suppress or self._node_id is None:
            return
        load = self.nodal_values()
        self.model.set_nodal_load(self._node_id, load, record=True)
        self.load_changed.emit()

    def _apply_nodal(self) -> None:
        if self._node_id is None:
            return
        load = self.nodal_values()
        self.model.set_nodal_load(self._node_id, load, record=True)
        self.load_changed.emit()

    def _clear_nodal(self) -> None:
        if self._node_id is None:
            return
        try:
            self.model.delete_nodal_load(self._node_id, record=True)
        except ValueError:
            pass
        for sp in self.n_loads:
            sp.setValue(0.0)
        self.load_changed.emit()

    def _add_uniform(self) -> None:
        mid = self.uni_member.value()
        if mid not in self.model.members:
            return
        self.model.add_uniform_load(mid, self.uni_wx.value() * 1000, self.uni_wy.value() * 1000,
                                    self.uni_wz.value() * 1000, self.uni_system.currentText(),
                                    record=True)
        self.load_changed.emit()

    def _add_point(self) -> None:
        mid = self.pt_member.value()
        if mid not in self.model.members:
            return
        self.model.add_point_load(mid, self.pt_a.value(), self.pt_Px.value() * 1000,
                                  self.pt_Py.value() * 1000, self.pt_Pz.value() * 1000,
                                  self.pt_system.currentText(), record=True)
        self.load_changed.emit()

    def _add_area_load(self) -> None:
        mid = self.area_member.value()
        if mid not in self.model.members:
            return
        self.model.add_area_load(mid, self.area_wx.value() * 1000, self.area_wy.value() * 1000,
                                 self.area_wz.value() * 1000, self.area_system.currentText(),
                                 self.area_dist_method.currentText(), record=True)
        self.load_changed.emit()
