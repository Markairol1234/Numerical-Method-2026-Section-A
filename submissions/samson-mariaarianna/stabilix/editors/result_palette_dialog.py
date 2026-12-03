"""Persistent display palette settings for the bridge dashboard."""
from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QCheckBox,QColorDialog,QDialog,QDialogButtonBox,QFormLayout,
                             QPushButton,QVBoxLayout)

from rendering.result_palette import DEFAULTS,LABELS,PALETTE


def settings():
    return QSettings("Bridge Dashboard","Result Colors")


def load(window):
    source = settings()
    for key,default in DEFAULTS.items():
        value = source.value(key,default,type=str)
        PALETTE[key] = QColor(value).name().upper() if QColor(value).isValid() else default
    window.show_result_case_colors = source.value("case_icons",False,type=bool)


def open_palette(window):
    dialog = QDialog(window)
    dialog.setWindowTitle("Result Colors")
    layout = QVBoxLayout(dialog)
    rows = QFormLayout()
    layout.addLayout(rows)
    proposed = dict(PALETTE)
    buttons = {}

    def update():
        for key,button in buttons.items():
            value = proposed[key]
            tone = QColor(value)
            ink = "#142332" if tone.lightness()>135 else "#ffffff"
            button.setText(value)
            button.setStyleSheet(f"background:{value};color:{ink};")

    def choose(key):
        value = QColorDialog.getColor(QColor(proposed[key]),dialog,LABELS[key])
        if value.isValid():
            proposed[key] = value.name().upper()
            update()

    for key in DEFAULTS:
        button = QPushButton()
        button.clicked.connect(lambda _=False,k=key:choose(k))
        buttons[key] = button
        rows.addRow(LABELS[key],button)
    case_icons = QCheckBox("Show separate load-case swatches in the viewport selector")
    case_icons.setChecked(window.show_result_case_colors)
    layout.addWidget(case_icons)
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                           QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.RestoreDefaults)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    box.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(
        lambda:(proposed.update(DEFAULTS),case_icons.setChecked(False),update()))
    layout.addWidget(box)
    update()
    if dialog.exec():
        PALETTE.update(proposed)
        store = settings()
        for key,value in proposed.items():
            store.setValue(key,value)
        store.setValue("case_icons",case_icons.isChecked())
        store.sync()
        window.show_result_case_colors = case_icons.isChecked()
        workspace = getattr(window,"workspace",None)
        tools = getattr(workspace,"viewport_tools",None)
        if tools:
            tools.shape_color = QColor(PALETTE["deformation"])
            tools.sync_cases()
            tools.render()
        if window.load_assignment.result is not None and (not tools or not tools.active):
            window.load_assignment.draw_results()
        solid = getattr(workspace,"solid_bridge",None)
        if solid and (not tools or not tools.active):
            solid.refresh_results()
        window.load_assignment.diagrams.plot.update()
        window.displacement_workspace.queue()
        drawing = getattr(window,"drawing_sheets",None)
        if drawing:
            drawing.preview()
