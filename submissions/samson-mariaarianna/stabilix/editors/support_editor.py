"""editors/support_editor.py

Support boundary-condition editor.

Allows assigning and modifying all six degrees of freedom (UX UY UZ RX RY
RZ) at any node.  Changes flow through the live StructuralModel and
invalidate analysis results.
"""
from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QGroupBox, QHBoxLayout, QLabel,
                             QPushButton, QVBoxLayout, QWidget)

from core.structural_model import StructuralModel, FREE, PINNED, FIXED


class SupportEditor(QWidget):
    """6-DOF support editor for a selected node.

    Signals
    -------
    support_changed(int)
    """

    support_changed = pyqtSignal(int)

    def __init__(self, model: StructuralModel, parent=None):
        super().__init__(parent)
        self.model = model
        self._node_id: Optional[int] = None
        self._suppress = False
        self._build_ui()
        self.clear()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        title = QLabel("SUPPORT CONDITIONS")
        title.setObjectName("panelTitle")
        layout.addWidget(title)

        self.node_label = QLabel("No node selected")
        self.node_label.setWordWrap(True)
        self.node_label.setProperty("bridgeMuted", True)
        self.node_label.setStyleSheet("font-style: italic;")
        layout.addWidget(self.node_label)

        self.group = QGroupBox("Restraints (1 = fixed / restrained)")
        self.group.setEnabled(False)
        g_layout = QVBoxLayout(self.group)

        names = ["UX", "UY", "UZ", "RX", "RY", "RZ"]
        self.checks: list[QCheckBox] = []
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Translations"))
        row1.addStretch(1)
        self.checks_t = []
        for name in names[:3]:
            cb = QCheckBox(name)
            cb.stateChanged.connect(self._on_changed)
            self.checks_t.append(cb)
            row1.addWidget(cb)
        g_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Rotations"))
        row2.addStretch(1)
        self.checks_r = []
        for name in names[3:]:
            cb = QCheckBox(name)
            cb.stateChanged.connect(self._on_changed)
            self.checks_r.append(cb)
            row2.addWidget(cb)
        g_layout.addLayout(row2)

        layout.addWidget(self.group)

        # Presets.
        presets = QHBoxLayout()
        btn_pinned = QPushButton("Pinned (UX UY UZ)")
        btn_fixed = QPushButton("Fixed (all 6 DOF)")
        btn_free = QPushButton("Free (none)")
        btn_clear = QPushButton("Remove Support")
        for b in (btn_pinned, btn_fixed, btn_free, btn_clear):
            b.setEnabled(False)
        btn_pinned.clicked.connect(lambda: self._apply_preset(PINNED))
        btn_fixed.clicked.connect(lambda: self._apply_preset(FIXED))
        btn_free.clicked.connect(lambda: self._apply_preset(FREE))
        btn_clear.clicked.connect(self._remove_support)
        presets.addWidget(btn_pinned)
        presets.addWidget(btn_fixed)
        presets.addWidget(btn_free)
        presets.addWidget(btn_clear)
        self._preset_buttons = (btn_pinned, btn_fixed, btn_free, btn_clear)
        layout.addLayout(presets)
        layout.addStretch(1)

    # ---------------------------------------------------------------- public
    def clear(self) -> None:
        self._node_id = None
        self.node_label.setText("No node selected")
        self.group.setEnabled(False)
        for b in self._preset_buttons:
            b.setEnabled(False)
        self._suppress = True
        for cb in self.checks_t + self.checks_r:
            cb.setChecked(False)
        self._suppress = False

    def select_node(self, node_id: int) -> None:
        self._node_id = int(node_id)
        self.node_label.setText(f"Node {node_id}")
        self.group.setEnabled(True)
        for b in self._preset_buttons:
            b.setEnabled(True)
        flags = self.model.supports.get(node_id, FREE)
        self._suppress = True
        for cb, v in zip(self.checks_t + self.checks_r, flags):
            cb.setChecked(bool(v))
        self._suppress = False
        self.support_changed.emit(node_id)

    def select_member(self, member_id: int) -> None:
        self.clear()

    # ---------------------------------------------------------------- handlers
    def _on_changed(self) -> None:
        if self._suppress or self._node_id is None:
            return
        flags = tuple(1 if cb.isChecked() else 0
                      for cb in self.checks_t + self.checks_r)
        self.model.set_support(self._node_id, flags, record=True)
        self.support_changed.emit(self._node_id)

    def _apply_preset(self, flags) -> None:
        if self._node_id is None:
            return
        self.model.set_support(self._node_id, flags, record=True)
        self._suppress = True
        for cb, v in zip(self.checks_t + self.checks_r, flags):
            cb.setChecked(bool(v))
        self._suppress = False
        self.support_changed.emit(self._node_id)

    def _remove_support(self) -> None:
        if self._node_id is None:
            return
        try:
            self.model.delete_support(self._node_id, record=True)
        except ValueError:
            pass
        self.support_changed.emit(self._node_id)
