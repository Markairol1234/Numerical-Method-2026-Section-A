"""editors/node_properties_editor.py

Node properties panel showing connectivity details for a selected node.

Displays:
- Node ID, X/Y/Z coordinates
- Connected member count and IDs
- Connection classification (pinned, fixed, semi-rigid, truss, support, etc.)
- Translational and rotational restraints
- Member end releases at each connected member
- Connection assumptions and NSCP 2015 references
- Verification status

Allows editing support conditions and member end releases where supported
by the solver. Changes flow through the live StructuralModel.
"""

from __future__ import annotations

from typing import Optional, Dict, List

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QFormLayout, QGroupBox, QHBoxLayout,
                             QLabel, QPushButton, QScrollArea, QVBoxLayout,
                             QWidget, QTextEdit, QFrame)

from core.structural_model import StructuralModel, FREE, PINNED, FIXED, DOF_NAMES
from core.connection_classifier import ConnectionClassifier, NodeConnection


class NodePropertiesEditor(QWidget):
    """Editable properties and connectivity info for the selected node."""

    node_selected = pyqtSignal(int)
    support_changed = pyqtSignal(int)

    _NSCP_NOTES = {
        "restraints": "NSCP 2015 §104.3 — Support restraints must correspond to explicitly supported DOFs.",
        "releases": "NSCP 2015 §107.7.4 — Member end releases define connection idealisation.",
        "stability": "NSCP 2015 §406.6.4.4 — Check for unintended mechanisms or instability.",
        "steel": "NSCP 2015 Chapter 4 — Steel design provisions for connection strength.",
        "connections": "NSCP 2015 §404.10 — Bolted and welded connection requirements.",
        "gusset": "NSCP 2015 §404.10.2 — Gusset plate and connection component design.",
    }

    def __init__(self, model: StructuralModel, parent=None):
        super().__init__(parent)
        self.model = model
        self._node_id: Optional[int] = None
        self._suppress = False
        self._classifier = ConnectionClassifier(model)
        self.setMinimumWidth(300)
        self._build_ui()
        self.clear()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        title = QLabel("NODE PROPERTIES & CONNECTIVITY")
        title.setObjectName("panelTitle")
        layout.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        self.page = QWidget()
        self.page_layout = QVBoxLayout(self.page)
        self.page_layout.setContentsMargins(0, 0, 0, 0)

        # ---- selection info ----
        self.sel_label = QLabel("No node selected")
        self.sel_label.setWordWrap(True)
        self.sel_label.setProperty("bridgeMuted", True)
        self.sel_label.setStyleSheet("font-style: italic;")
        self.page_layout.addWidget(self.sel_label)

        # ---- coordinates ----
        self.coord_group = QGroupBox("Coordinates")
        c_layout = QFormLayout(self.coord_group)
        self.lbl_x = QLabel("—")
        self.lbl_y = QLabel("—")
        self.lbl_z = QLabel("—")
        c_layout.addRow("X (m)", self.lbl_x)
        c_layout.addRow("Y (m)", self.lbl_y)
        c_layout.addRow("Z (m)", self.lbl_z)
        self.page_layout.addWidget(self.coord_group)

        # ---- connectivity ----
        self.conn_group = QGroupBox("Connectivity")
        c_layout2 = QFormLayout(self.conn_group)
        self.lbl_member_count = QLabel("0")
        self.lbl_member_ids = QLabel("—")
        self.lbl_member_ids.setWordWrap(True)
        self.lbl_connection_type = QLabel("—")
        self.lbl_verification = QLabel("—")
        c_layout2.addRow("Connected members", self.lbl_member_count)
        c_layout2.addRow("Member IDs", self.lbl_member_ids)
        c_layout2.addRow("Connection type", self.lbl_connection_type)
        c_layout2.addRow("Verification", self.lbl_verification)
        self.page_layout.addWidget(self.conn_group)

        # ---- restraints ----
        self.rest_group = QGroupBox("Restraints (1 = restrained)")
        r_layout = QVBoxLayout(self.rest_group)

        row_t = QHBoxLayout()
        row_t.addWidget(QLabel("Translations"))
        row_t.addStretch(1)
        self.checks_t: List[QCheckBox] = []
        for name in ("UX", "UY", "UZ"):
            cb = QCheckBox(name)
            cb.stateChanged.connect(self._on_restraint_changed)
            self.checks_t.append(cb)
            row_t.addWidget(cb)
        r_layout.addLayout(row_t)

        row_r = QHBoxLayout()
        row_r.addWidget(QLabel("Rotations"))
        row_r.addStretch(1)
        self.checks_r: List[QCheckBox] = []
        for name in ("RX", "RY", "RZ"):
            cb = QCheckBox(name)
            cb.stateChanged.connect(self._on_restraint_changed)
            self.checks_r.append(cb)
            row_r.addWidget(cb)
        r_layout.addLayout(row_r)

        self.page_layout.addWidget(self.rest_group)

        # ---- support presets ----
        presets = QHBoxLayout()
        btn_pinned = QPushButton("Pinned (UX UY UZ)")
        btn_fixed = QPushButton("Fixed (all 6 DOF)")
        btn_free = QPushButton("Free (none)")
        btn_clear = QPushButton("Remove Support")
        btn_pinned.clicked.connect(lambda: self._apply_preset(PINNED))
        btn_fixed.clicked.connect(lambda: self._apply_preset(FIXED))
        btn_free.clicked.connect(lambda: self._apply_preset(FREE))
        btn_clear.clicked.connect(self._remove_support)
        presets.addWidget(btn_pinned)
        presets.addWidget(btn_fixed)
        presets.addWidget(btn_free)
        presets.addWidget(btn_clear)
        self.page_layout.addLayout(presets)

        # ---- member end releases ----
        self.releases_group = QGroupBox("Member End Releases at This Node")
        self.releases_layout = QVBoxLayout(self.releases_group)
        self.releases_labels: Dict[int, QLabel] = {}
        self.page_layout.addWidget(self.releases_group)

        # ---- NSCP notes ----
        self.notes_group = QGroupBox("NSCP 2015 References & Assumptions")
        n_layout = QVBoxLayout(self.notes_group)
        self.notes_text = QTextEdit()
        self.notes_text.setMaximumHeight(120)
        self.notes_text.setReadOnly(True)
        self.notes_text.setStyleSheet("font-size: 10px;")
        n_layout.addWidget(self.notes_text)
        self.page_layout.addWidget(self.notes_group)

        self.page_layout.addStretch(1)
        scroll.setWidget(self.page)
        layout.addWidget(scroll)

        self.rest_group.setEnabled(False)
        self.releases_group.setEnabled(False)

    # ------------------------------------------------------------------ public API
    def select_node(self, node_id: Optional[int]) -> None:
        """Display properties for the given node."""
        # Re-entrancy guard: viewport <-> editor signals would otherwise loop.
        reentrant = self._suppress
        self._suppress = True
        self._node_id = node_id

        if node_id is None or node_id not in self.model.nodes:
            self.clear()
            self._suppress = False
            return

        node = self.model.nodes[node_id]
        self.sel_label.setText(f"Node {node_id}")
        self.lbl_x.setText(f"{node.x:.3f}")
        self.lbl_y.setText(f"{node.y:.3f}")
        self.lbl_z.setText(f"{node.z:.3f}")

        # Classify connection
        nc = self._classifier.classify_node(node_id)

        self.lbl_member_count.setText(str(nc.member_count))
        if nc.connected_members:
            ids = [mc.member_id for mc in nc.connected_members]
            self.lbl_member_ids.setText(", ".join(str(mid) for mid in ids))
        else:
            self.lbl_member_ids.setText("—")

        self.lbl_connection_type.setText(nc.connection_type.value.upper())
        self.lbl_verification.setText(nc.verification_status)

        self.lbl_connection_type.setStyleSheet("font-weight: bold;")

        # Restraints
        flags = nc.support_flags
        self.rest_group.setEnabled(True)
        for i, cb in enumerate(self.checks_t):
            cb.setChecked(bool(flags[i]))
        for i, cb in enumerate(self.checks_r):
            cb.setChecked(bool(flags[3 + i]))

        # Member end releases
        self._populate_releases(nc)

        # Notes
        notes = []
        for n in nc.nscp_references:
            notes.append(f"• {n}")
        for n in nc.assumption_notes:
            notes.append(f"• {n}")
        if notes:
            self.notes_text.setText("\n".join(notes))
        else:
            self.notes_text.setText("No specific notes.")

        self._suppress = False
        if not reentrant:
            self.node_selected.emit(node_id)

    def clear(self) -> None:
        self._node_id = None
        self.sel_label.setText("No node selected")
        self.lbl_x.setText("—")
        self.lbl_y.setText("—")
        self.lbl_z.setText("—")
        self.lbl_member_count.setText("0")
        self.lbl_member_ids.setText("—")
        self.lbl_connection_type.setText("—")
        self.lbl_verification.setText("—")
        self.lbl_connection_type.setStyleSheet("")
        self.rest_group.setEnabled(False)
        self.releases_group.setEnabled(False)
        for cb in self.checks_t:
            cb.setChecked(False)
        for cb in self.checks_r:
            cb.setChecked(False)
        self._clear_releases()
        self.notes_text.setText("No node selected.")

    # ------------------------------------------------------------------ internal
    def _populate_releases(self, nc: NodeConnection) -> None:
        """Display member end release info at this node."""
        self._clear_releases()
        for mc in nc.connected_members:
            frame = QFrame()
            frame.setFrameShape(QFrame.Shape.StyledPanel)
            fl = QFormLayout(frame)
            fl.setContentsMargins(4, 4, 4, 4)

            lbl_mid = QLabel(f"Member {mc.member_id} (to Node {mc.other_node_id})")
            lbl_mid.setStyleSheet("font-weight: bold;")
            fl.addRow(lbl_mid)

            rel_str = ", ".join(
                f"{DOF_NAMES[i]}={'R' if v else '-'}"
                for i, v in enumerate(mc.releases_at_this_end)
            )
            lbl_rel = QLabel(f"Releases at this node: {rel_str}")
            fl.addRow(lbl_rel)

            rel_other = ", ".join(
                f"{DOF_NAMES[i]}={'R' if v else '-'}"
                for i, v in enumerate(mc.releases_at_other_end)
            )
            lbl_rel2 = QLabel(f"Releases at other end: {rel_other}")
            fl.addRow(lbl_rel2)

            self.releases_layout.addWidget(frame)
            self.releases_labels[mc.member_id] = lbl_rel

        self.releases_group.setEnabled(True)

    def _clear_releases(self) -> None:
        while self.releases_layout.count():
            item = self.releases_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
        self.releases_labels.clear()

    def _on_restraint_changed(self) -> None:
        if self._suppress or self._node_id is None:
            return
        flags = tuple(
            1 if cb.isChecked() else 0
            for cb in (*self.checks_t, *self.checks_r)
        )
        self.model.set_support(self._node_id, flags, record=True)
        self.support_changed.emit(self._node_id)

    def _apply_preset(self, flags) -> None:
        if self._node_id is None:
            return
        self._suppress = True
        for i, cb in enumerate(self.checks_t):
            cb.setChecked(bool(flags[i]))
        for i, cb in enumerate(self.checks_r):
            cb.setChecked(bool(flags[3 + i]))
        self._suppress = False
        self.model.set_support(self._node_id, tuple(flags), record=True)
        self.support_changed.emit(self._node_id)

    def _remove_support(self) -> None:
        if self._node_id is None:
            return
        if self._node_id in self.model.supports:
            self.model.delete_support(self._node_id, record=True)
        self.support_changed.emit(self._node_id)
        self.select_node(self._node_id)
