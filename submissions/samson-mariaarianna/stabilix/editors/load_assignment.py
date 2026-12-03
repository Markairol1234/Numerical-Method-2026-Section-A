"""Interactive assignment, case management and frame result inspection."""
import math

import numpy as np
from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QFont, QFontMetricsF
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout, QHeaderView,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QPushButton,
    QPlainTextEdit, QScrollArea, QTabWidget, QTableWidget, QTableWidgetItem, QTextBrowser,
    QVBoxLayout, QWidget,
)

from editors.result_display import (
    VIEWPORT_RESULT_FONT, VIEWPORT_RESULT_FONT_SIZE, VIEWPORT_RESULT_INK, VIEWPORT_RESULT_INK_DARK,
    compact_result_font, display_value, result_number, result_vector,
)
from editors.load_case_picker import CATEGORY_ROLE, GROUP_ORDER, LoadCasePicker, case_group

from core.dashboard_load_analysis import (geometry_snapshot, member_force_range, prepare,
                                          restore_loads, serialize_loads, tributary)
from core.vehicle_analysis import VehicleResult
from rendering.result_palette import color, gradient, result_key
from editors.result_mapping import MEMBER, NODE, member_profiles, node_values, signed_colors
from core.load_system import CASE_CATEGORIES, PRIMARY_LOAD_GROUPS, UNIT_GROUPS, UNIT_FACTORS, retired_case

LOAD_UNITS = {"nodal": "kN", "nodal_moment": "kN\u00b7m", "member_point": "kN",
              "member_uniform": "kN/m", "area": "kPa"}

KINDS = {
    "Node force": ("nodal", "force"), "Node moment": ("nodal_moment", "moment"),
    "Member point force": ("member_point", "force"),
    "Uniform member force": ("member_uniform", "line"), "Deck pressure": ("area", "area"),
}


def buttons(parent, actions):
    grid = QGridLayout()
    columns = min(2, len(actions))
    for i, (text, callback) in enumerate(actions):
        button = QPushButton(text)
        button.clicked.connect(callback)
        grid.addWidget(button, i // columns, i % columns)
    parent.addLayout(grid)


def table(headers):
    view = QTableWidget(0, len(headers))
    view.setHorizontalHeaderLabels(headers)
    view.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    view.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    view.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    view.verticalHeader().hide()
    return view


def fill(view, rows):
    view.setRowCount(0)
    for row, values in enumerate(rows):
        view.insertRow(row)
        for column, value in enumerate(values):
            view.setItem(row, column, QTableWidgetItem(str(value)))


def choice_index(combo, data):
    return next((index for index in range(combo.count()) if combo.itemData(index) == data), -1)


def number(value=0, minimum=-1e12, maximum=1e12):
    widget = QDoubleSpinBox()
    widget.setDecimals(8)
    widget.setRange(minimum, maximum)
    widget.setValue(value)
    return widget


class AssignmentDialog(QDialog):
    def __init__(self, panel, old=None):
        super().__init__(panel)
        self.setWindowTitle("Edit assignment" if old else "Add assignment")
        self.panel = panel
        form = QFormLayout(self)
        self.case = LoadCasePicker()
        for case in panel.system.cases.values():
            self.case.add_case(case)
        self.case.setCurrentIndex(max(0, self.case.findData(old.case_id if old else panel.case.currentData())))
        self.kind = QComboBox()
        self.kind.addItems(KINDS)
        self.label = QLineEdit(old.label if old else "")
        self.source = QLineEdit(old.source if old else "")
        self.units = QComboBox()
        self.magnitude = number()
        self.axes = QComboBox()
        self.axes.addItems(("global", "local"))
        self.direction = QLineEdit(", ".join(map(str, old.direction)) if old else "0, 0, -1")
        self.target = QLineEdit()
        self.target.setPlaceholderText("Node ID, member IDs separated by commas, or a member group")
        self.position = number(0.5, 0, 1)
        self.region = QLineEdit()
        self.region.setPlaceholderText("x0, x1, y0, y1, deck z in metres")
        self.includes_weight = QCheckBox("This uniform member load includes self-weight")
        self.active = QCheckBox("Active")
        self.active.setChecked(old is None or old.status != "inactive")
        self.error = QLabel()
        self.error.setWordWrap(True)
        for key, widget in (
            ("Case", self.case), ("Load type", self.kind), ("Label", self.label),
            ("Magnitude source", self.source), ("Magnitude", self.magnitude), ("Unit", self.units),
            ("Axes", self.axes), ("Direction X, Y, Z", self.direction), ("Target", self.target),
            ("Point station / length", self.position), ("Deck region", self.region),
        ):
            form.addRow(key, widget)
        form.addRow(self.includes_weight)
        form.addRow(self.active)
        form.addRow(self.error)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        controls.accepted.connect(self.validate)
        controls.rejected.connect(self.reject)
        form.addRow(controls)
        self.kind.currentTextChanged.connect(self.update_fields)
        if old:
            self.kind.setCurrentText(next(label for label, info in KINDS.items() if info[0] == old.kind))
        elif panel.picked:
            self.kind.setCurrentText("Node force" if panel.picked[0] == "node" else "Member point force")
            self.target.setText(str(panel.picked[1]))
        self.update_fields()
        if old:
            self.magnitude.setValue(old.si_magnitude() / UNIT_FACTORS[self.units.currentText()][0])
            self.axes.setCurrentText(old.system)
            self.target.setText(", ".join(map(str, old.target_members or ([old.target] if old.target else []))))
            self.position.setValue(old.meta.get("position", .5))
            region = old.meta.get("region", {})
            self.region.setText(", ".join(str(region[k]) for k in ("x0", "x1", "y0", "y1", "z") if k in region))
            self.includes_weight.setChecked(old.includes_self_weight)
        self.old = old

    def update_fields(self):
        kind, dimension = KINDS[self.kind.currentText()]
        self.units.clear()
        self.units.addItems(UNIT_GROUPS[dimension])
        self.units.setCurrentText({"force": "kN", "moment": "kN*m", "line": "kN/m", "area": "kPa"}[dimension])
        self.target.setEnabled(kind != "area")
        self.region.setEnabled(kind == "area")
        self.position.setEnabled(kind == "member_point")
        self.axes.setEnabled(kind in ("member_point", "member_uniform"))
        self.includes_weight.setEnabled(kind == "member_uniform")

    def validate(self):
        try:
            direction = tuple(float(x) for x in self.direction.text().split(","))
            if len(direction) != 3 or not all(map(math.isfinite, direction)) or not any(direction):
                raise ValueError("Enter three finite direction components with at least one nonzero component.")
            kind, _ = KINDS[self.kind.currentText()]
            target = None
            members = None
            group = None
            meta = {}
            if kind == "area":
                bounds = tuple(float(x) for x in self.region.text().split(","))
                if len(bounds) != 5 or not all(map(math.isfinite, bounds)):
                    raise ValueError("Enter five finite deck region coordinates.")
                meta["region"] = dict(zip(("x0", "x1", "y0", "y1", "z"), bounds))
            elif kind in ("nodal", "nodal_moment", "member_point"):
                target = int(self.target.text())
                if kind == "member_point":
                    meta["position"] = self.position.value()
            else:
                try:
                    members = sorted({int(x) for x in self.target.text().split(",")})
                except ValueError:
                    group = self.target.text().strip()
            label, source = self.label.text().strip(), self.source.text().strip()
            if not label or not source:
                raise ValueError("Enter a label and the magnitude source.")
            system = self.panel.system
            load = system.add_assignment(
                self.case.currentData(), kind, label, source, self.magnitude.value(),
                self.units.currentText(), direction,
                self.axes.currentText() if self.axes.isEnabled() else "global",
                target=target, target_members=members, target_group=group, meta=meta,
                includes_self_weight=self.includes_weight.isEnabled() and self.includes_weight.isChecked(),
            )
            load.status = "applied" if self.active.isChecked() else "inactive"
            if self.old:
                system.remove_assignment(self.old.uid)
                load.uid = self.old.uid
            self.accept()
        except (ValueError, KeyError) as error:
            self.error.setText(str(error))


class LoadAssignmentPanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.system = self.load_project_assignments()
        self.picked = None
        self.result = None
        self.result_sets = {}
        self.batch = None
        self.result_stamps = {}
        self.report_runs = {}
        self.audit_results = {}
        self.snapshot = None
        self.transfers = {}
        self.member_colors = None
        self.contour = None
        self.transfer_outline = None
        self.result_geometry = None
        self.profile_result = None
        self.label_rows = []
        box = QVBoxLayout(self)
        self.assignment_notice = QLabel(
            "Enter verified project loads and combination factors. Moving Load samples a vehicle "
            "along a connected frame path. Thermal Strain applies uniform member temperature change."
        )
        self.assignment_notice.setWordWrap(True)
        box.addWidget(self.assignment_notice)
        self.selection = LoadCasePicker()
        self.selection.currentIndexChanged.connect(self.switch_result)
        box.addWidget(self.selection)
        self.calculate = QPushButton("CALCULATE STRUCTURAL EFFECTS")
        self.calculate.clicked.connect(window._run_static)
        box.addWidget(self.calculate)
        self.calculate_all = QPushButton("CALCULATE ALL LOAD CASES")
        self.calculate_all.clicked.connect(self.run_all_cases)
        box.addWidget(self.calculate_all)
        validation_row = QHBoxLayout()
        self.validation_status = QLabel("Solver benchmarks pending")
        self.validation_status.setWordWrap(True)
        validation_row.addWidget(self.validation_status, 1)
        validation_link = QPushButton("Validation details")
        validation_link.clicked.connect(lambda: self.window.solver_validation.open())
        validation_row.addWidget(validation_link)
        box.addLayout(validation_row)
        from editors.load_calculation_dialog import LoadCalculationDialog
        self.loading = LoadCalculationDialog(window, window._cancel_analysis)
        self.status = QLabel("Select a load case or combination.")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.tabs = QTabWidget()
        self.tabs.tabBar().setUsesScrollButtons(True)
        box.addWidget(self.tabs, 1)
        self.build_assignments()
        self.build_cases()
        self.build_results()
        from editors.advanced_loads import AdvancedLoads
        self.special = AdvancedLoads(self)
        from editors.environmental_loads import EnvironmentalLoads
        self.environmental = [EnvironmentalLoads(self, kind) for kind in ("WIND", "SEISMIC")]
        from editors.envelope_workspace import EnvelopeWorkspace
        self.envelopes = EnvelopeWorkspace(self)
        from editors.member_diagrams import MemberDiagramWorkspace
        self.diagrams = MemberDiagramWorkspace(self)
        viewport = window.structural_viewport
        self.label_timer = QTimer(self)
        self.label_timer.setSingleShot(True)
        self.label_timer.timeout.connect(self.place_reaction_labels)
        viewport.view.camera.transform.changed.connect(self.queue_label_layout)
        viewport.canvas.events.resize.connect(self.queue_label_layout)
        window.structural_viewport.node_selected.connect(self.pick_node)
        window.structural_viewport.member_selected.connect(self.pick_member)
        self.refresh()
        self.persist()

    def section(self, title):
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        page.setWidget(content)
        self.tabs.addTab(page, title)
        return layout

    def build_assignments(self):
        layout = self.section("Assignments")
        self.assignments = table(("ID", "Case", "Load", "Target", "State"))
        layout.addWidget(self.assignments)
        buttons(layout, (("Add", self.add_load), ("Edit", self.edit_load),
                         ("Copy", self.copy_load), ("Delete", self.delete_load),
                         ("Enable / disable", self.toggle_load)))
        buttons(layout, (("Generate / inspect deck transfer", self.show_transfer),))
        self.details = QTextBrowser()
        layout.addWidget(self.details)
        self.assignments.itemSelectionChanged.connect(self.review_load)

    def build_cases(self):
        layout = self.section("Cases & combinations")
        self.case = LoadCasePicker()
        self.case.currentIndexChanged.connect(self.read_case)
        layout.addWidget(self.case)
        buttons(layout, (("New case", self.add_case), ("Edit case", self.edit_case),
                         ("Delete case", self.delete_case)))
        self.weight = QCheckBox("Automatic self-weight in global −Z")
        self.factor = number(1, 0, 1e6)
        form = QFormLayout()
        form.addRow(self.weight)
        form.addRow("Self-weight multiplier", self.factor)
        layout.addLayout(form)
        buttons(layout, (("Apply self-weight settings", self.apply_weight),
                         ("Inspect member / total weight", self.inspect_weight)))
        buttons(layout, (("Define / edit deck slab DC", self.edit_deck_slab),))
        self.combo_category = QComboBox()
        self.combo_category.addItems(("All combinations", "Strength", "Serviceability", "Fatigue"))
        self.combo_category.currentTextChanged.connect(self.refresh_combinations)
        layout.addWidget(self.combo_category)
        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(self.review_combo)
        layout.addWidget(self.combo)
        buttons(layout, (("New combination", self.add_combo), ("Edit combination", self.edit_combo),
                         ("Delete combination", self.delete_combo)))
        self.case_info = QTextBrowser()
        layout.addWidget(self.case_info)

    def build_results(self):
        layout = self.section("Solver results")
        self.result_type = QComboBox()
        for label, component, unit in MEMBER:
            self.result_type.addItem(label, ("member", component, unit))
        for label, kind, component, unit in NODE:
            self.result_type.addItem(label, (kind, component, unit))
        self.result_type.currentIndexChanged.connect(lambda: self.draw_results(show_overlay=True))
        layout.addWidget(self.result_type)
        self.labels = QCheckBox("Show result labels")
        self.labels.toggled.connect(lambda: self.draw_results(show_overlay=True))
        layout.addWidget(self.labels)
        buttons(layout, (("Member diagrams and joint balance", lambda: self.diagrams.open()),))
        self.legend = QLabel()
        self.legend.setWordWrap(True)
        layout.addWidget(self.legend)
        self.inspector = QTextBrowser()
        self.inspector.setMaximumHeight(96)
        layout.addWidget(self.inspector)
        self.result_table = table(("ID", "Model entity", "Value (SI)"))
        header = self.result_table.horizontalHeader()
        for column in (0, 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self.result_table.cellClicked.connect(self.pick_result_row)
        layout.addWidget(self.result_table)
        compact_result_font(self.result_table, self.result_table.horizontalHeader(), self.legend, self.inspector)

    def load_project_assignments(self):
        from core.dashboard_load_analysis import assign_preliminary_temperature
        from core.environmental_loads import assign_reference_seismic
        from core.roadway_sdl import (add_hl93_vehicles, add_lrt_vehicles, assign_active_transport, assign_live_roadway,
                                      assign_bridge_sdl, assign_road_braking)

        model = self.window.model
        system = restore_loads(model, getattr(model, "dashboard_loads", None))
        seeded = False
        from core.wind_screening import assign_deck_wind, assign_shielded_wind, assign_skew_wind

        for case_id, assign in (("SDL", assign_bridge_sdl), ("LIVE", assign_live_roadway),
                                ("WIND", assign_shielded_wind), ("SEISMIC", assign_reference_seismic),
                                ("TEMPERATURE", assign_preliminary_temperature)):
            case = system.cases.get(case_id)
            existing = [a for a in system.assignments if a.case_id == case_id]
            old_live = case_id == "LIVE" and all(
                a.origin == "environmental" and a.status == "applied" and a.meta.get("live_item") == "static_roadway"
                for a in existing
            )
            old_seismic = case_id == "SEISMIC" and existing and all(
                a.meta.get("reference_seismic") and a.status == "applied"
                and a.meta.get("mass_basis_version") != 3 for a in existing
            )
            old_sdl = (case_id == "SDL" and model.project_metadata.get("deck_use")
                       and "SDL_RAIL" not in system.cases and bool(existing) and all(
                           a.origin == "environmental" and a.meta.get("sdl_item") in {"roadway_wearing_course", "steel_rails"}
                           for a in existing
                       ))
            if (case is None or not case.active or case.self_weight or case.category != case_id
                    or (existing and not (old_live or old_seismic or old_sdl))
                    or any(item["case_id"] == case_id for item in system.thermal)
                    or any(vehicle.get("case_id") == case_id for vehicle in system.vehicles)):
                continue
            try:
                system, _ = assign(system)
            except ValueError:
                # Custom geometry may have no compatible roadway receiving lines.
                continue
            seeded = True
        if "WIND_NEG_Y" not in system.cases and any(
            a.case_id == "WIND" and (a.meta.get("reference_wind") or a.label == "Shielded transverse WS")
            for a in system.assignments if a.origin == "environmental" and a.status == "applied"
        ) and system.cases["WIND"].active:
            try:
                system, _ = assign_shielded_wind(system, "WIND_NEG_Y", -1)
            except ValueError:
                pass
            else:
                seeded = True
        if any(a.case_id == "LIVE" and a.meta.get("live_item") == "hl93_lane"
               for a in system.assignments) and (
            not any(vehicle.get("opposing_paths") for vehicle in system.vehicles)
            or not any(vehicle.get("highway_fatigue") for vehicle in system.vehicles)
        ):
            try:
                add_hl93_vehicles(system)
            except ValueError:
                pass
            else:
                seeded = True
        if model.project_metadata.get("deck_use") and not {"LIVE_FOOTWAY", "LIVE_CYCLEWAY"} <= system.cases.keys():
            try:
                system = assign_active_transport(system)
            except ValueError:
                pass
            else:
                seeded = True
        if model.project_metadata.get("deck_use") and not {"BR_ROAD_POS_X", "BR_ROAD_NEG_X"} <= system.cases.keys():
            try:
                system = assign_road_braking(system)
            except ValueError:
                pass
            else:
                seeded = True
        if model.project_metadata.get("deck_use") and (
            not any(v.get("rail_braking") for v in system.vehicles)
            or not any(v.get("rail_roll") for v in system.vehicles)
        ):
            try:
                add_lrt_vehicles(system)
            except ValueError:
                pass
            else:
                seeded = True
        if model.project_metadata.get("deck_use"):
            system, added = assign_skew_wind(system)
            seeded = seeded or added
            deck_wind = {"WIND_WL_POS_Y", "WIND_WL_NEG_Y", "WIND_UPLIFT_POS_Y", "WIND_UPLIFT_NEG_Y"}
            if not deck_wind <= system.cases.keys():
                try:
                    system = assign_deck_wind(system)
                except ValueError:
                    pass
                else:
                    seeded = True
            from core.bridge_combinations import add_bridge_combinations

            count = len(system.combinations)
            add_bridge_combinations(system)
            seeded = seeded or len(system.combinations) != count
        if seeded:
            model.dashboard_loads = serialize_loads(system)
        return system

    def persist(self):
        self.window.model.dashboard_loads = serialize_loads(self.system)

    def edited(self):
        self.persist()
        self.window.model._notify("dashboard_loads_edited")
        self.refresh()

    def refresh(self):
        choices = [("Existing direct loads", ("legacy", ""))]
        choices += [(group, ("category", group), group) for group in PRIMARY_LOAD_GROUPS]
        choices += [(case.name, ("case", key), case_group(case))
                    for key, case in self.system.cases.items() if case.active]
        choices += [(entry["name"], ("combo", entry["name"]), "Load combinations") for entry in self.system.combinations
                    if entry.get("active", True)]
        choices += [(vehicle["name"], ("moving", vehicle["name"]), "Live") for vehicle in self.system.vehicles
                    if vehicle.get("active", True)]
        self.special.refresh()
        self.refill(self.selection, choices, ("case", "DEAD"))
        self.refill(self.case, [(case.name, key, case_group(case))
                                for key, case in self.system.cases.items()], "DEAD")
        self.refresh_combinations()
        self.envelopes.refresh()
        loads = [a for a in self.system.assignments if a.origin == "manual"]
        fill(self.assignments, [(a.uid, a.case_id, a.label, a.target_desc(), a.status) for a in loads])
        self.read_case()
        workspace = getattr(self.window, 'workspace', None)
        if workspace is not None and hasattr(workspace, 'status_case'):
            workspace.refresh_status()

    @staticmethod
    def refill(combo, choices, default):
        selected = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for label, data, *group in choices:
            combo.addItem(label, data)
            if group:
                combo.setItemData(combo.count() - 1, group[0], CATEGORY_ROLE)
        index = choice_index(combo, selected if selected is not None else default)
        combo.setCurrentIndex(max(0, index))
        combo.blockSignals(False)

    def selected_load(self):
        rows = self.assignments.selectionModel().selectedRows()
        item = self.assignments.item(rows[0].row(), 0) if rows else None
        return self.system._assignment(item.text()) if item else None

    def add_load(self):
        if self.system.cases and AssignmentDialog(self).exec():
            self.edited()

    def edit_load(self):
        load = self.selected_load()
        if load and AssignmentDialog(self, load).exec():
            self.edited()

    def copy_load(self):
        load = self.selected_load()
        if load:
            copy = self.system.duplicate_assignment(load.uid)
            copy.status = "inactive" if load.status == "inactive" else "applied"
            self.edited()

    def delete_load(self):
        load = self.selected_load()
        if load:
            self.system.remove_assignment(load.uid)
            self.edited()

    def toggle_load(self):
        load = self.selected_load()
        if load:
            load.status = "applied" if load.status == "inactive" else "inactive"
            self.edited()

    def review_load(self):
        load = self.selected_load()
        self.details.setPlainText(
            f"{load.label} | {result_number(load.si_magnitude() / 1000)} "
            f"{LOAD_UNITS[load.kind]} -> {load.target_desc()}\nSource: {load.source}\nDirection: {load.direction} ({load.system})"
            if load else ""
        )

    def read_case(self):
        case = self.system.cases.get(self.case.currentData())
        if case:
            self.weight.setChecked(case.self_weight)
            self.factor.setValue(case.self_weight_factor or 1.0)
            self.case_info.setPlainText(f"{case.name}\nCategory: {case.category}\n"
                                        f"{'Active' if case.active else 'Inactive'}\n{case.description}")
        else:
            self.case_info.clear()

    def add_case(self):
        self.case_dialog()

    def edit_deck_slab(self):
        from core.roadway_sdl import assign_deck_slab
        from editors.advanced_loads import AdvancedLoads

        old = next((a for a in self.system.assignments if a.case_id == "DEAD"
                    and a.meta.get("sdl_item") == "deck_slab"), None)
        meta = old.meta if old else {}
        thickness = QLineEdit(str(meta.get("slab_thickness_m", "")))
        weight = QLineEdit(str(meta.get("unit_weight_kn_m3", 24)))
        source = QLineEdit(old.source if old else "")
        coverage = QComboBox()
        coverage.addItem("Full modeled deck width", "full")
        coverage.addItem("Eight roadway strips only", "road")
        coverage.setCurrentIndex(max(0, coverage.findData(meta.get("coverage", "full"))))
        total = []

        def save():
            updated, force = assign_deck_slab(
                self.system, thickness.text(), weight.text(), coverage.currentData(), source.text())
            self.system = updated
            total.append(force)

        if AdvancedLoads.editor(self, "Permanent deck slab not included in member self-weight", (
            ("Slab thickness (m)", thickness), ("Unit weight (kN/m³)", weight),
            ("Covered width", coverage), ("Thickness and material reference", source),
        ), save):
            self.edited()
            self.case.setCurrentIndex(self.case.findData("DEAD"))
            self.case_info.append(f"Deck slab DC = {total[0]:,.3f} kN in global −Z. "
                                  "The generated slab mass is included in modal seismic analysis.")

    def edit_case(self):
        case = self.system.cases.get(self.case.currentData())
        if case:
            self.case_dialog(case)

    def case_dialog(self, case=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("Load case")
        form = QFormLayout(dialog)
        name = QLineEdit(case.name if case else "")
        category = QComboBox()
        category.addItems(CASE_CATEGORIES)
        category.setCurrentText(case.category if case else "CUSTOM")
        description = QLineEdit(case.description if case else "")
        active = QCheckBox("Active")
        active.setChecked(case.active if case else True)
        form.addRow("Name", name)
        form.addRow("Category", category)
        form.addRow("Description / source", description)
        form.addRow(active)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        controls.accepted.connect(dialog.accept)
        controls.rejected.connect(dialog.reject)
        form.addRow(controls)
        if not dialog.exec() or not name.text().strip():
            return
        try:
            if retired_case(name.text(), category.currentText(), name.text()):
                raise ValueError('This load category is retired.')
            if case is None:
                case = self.system.add_case(name.text().strip(), category.currentText())
            case.name = name.text().strip()
            case.category = category.currentText()
            case.description = description.text().strip()
            case.active = active.isChecked()
            self.edited()
            self.case.setCurrentIndex(self.case.findData(case.id))
        except ValueError as error:
            self.status.setText(str(error))

    def delete_case(self):
        key = self.case.currentData()
        if key and any(key in c["factors"] for c in self.system.combinations):
            self.status.setText("Remove this case from its combinations before deleting it.")
        elif key:
            answer, ok = QInputDialog.getText(self, "Delete case and loads", f"Type {key} to delete the case and its loads.")
            if ok and answer == key:
                self.system.thermal = [t for t in self.system.thermal if t['case_id'] != key]
                self.system.remove_case(key)
                self.edited()

    def apply_weight(self):
        case = self.system.cases.get(self.case.currentData())
        if case is None:
            return
        if self.weight.isChecked() and not self.factor.value():
            self.status.setText("Set a positive multiplier or disable self-weight.")
            return
        if self.weight.isChecked() and any(c.self_weight for c in self.system.cases.values() if c is not case):
            self.status.setText("Disable automatic self-weight in the other case first.")
            return
        case.self_weight = self.weight.isChecked()
        case.self_weight_factor = self.factor.value()
        self.edited()
        self.inspect_weight()

    def inspect_weight(self):
        case = self.system.cases.get(self.case.currentData())
        if case is None:
            return
        result = self.system.total_self_weight(exclude_manual=False)
        rows = [f"Total assigned-member weight: {result_number(result['total_N'] / 1000)} kN",
                f"Automatic weight in {case.name}: {'enabled' if case.self_weight else 'disabled'}",
                f"Multiplier: {result_number(case.self_weight_factor)}"]
        if self.picked and self.picked[0] == "member" and self.picked[1] in self.system.model.members:
            data = self.system.member_self_weight(self.picked[1])
            rows.extend(f"{key.replace('_N', '_kN')}: {result_number(value / 1000 if '_N' in key else value) if isinstance(value, float) else value}"
                        for key, value in data.items())
        self.case_info.setPlainText("\n".join(rows))

    def refresh_combinations(self):
        category = self.combo_category.currentText().lower()
        choices = [(c["name"], c["name"]) for c in self.system.combinations
                   if category == "all combinations" or c.get("type") == category]
        self.refill(self.combo, choices, None)
        self.review_combo()

    def current_combo(self):
        return next((c for c in self.system.combinations if c["name"] == self.combo.currentData()), None)

    def add_combo(self):
        self.combo_dialog()

    def edit_combo(self):
        if entry := self.current_combo():
            self.combo_dialog(entry)

    def combo_dialog(self, old=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("Load combination")
        form = QFormLayout(dialog)
        name = QLineEdit(old["name"] if old else "")
        name.setObjectName("combination_name")
        source = QLineEdit(old["source"] if old else "")
        source.setObjectName("combination_source")
        category = QComboBox()
        category.addItems(("Strength", "Serviceability", "Fatigue"))
        category.setCurrentText(old.get("type", "").title() if old else self.combo_category.currentText())
        applicability = QPlainTextEdit(old.get("applicability", "") if old else "")
        applicability.setObjectName("combination_applicability")
        applicability.setMaximumHeight(54)
        direction = QPlainTextEdit(old.get("direction", "") if old else "")
        direction.setMaximumHeight(42)
        verification = QLineEdit(old.get("verification", "") if old else "")
        verification.setObjectName("combination_verification")
        verification.setPlaceholderText("Reference or approval record, if verified")
        active = QCheckBox("Active")
        active.setChecked(old.get("active", True) if old else True)
        vehicle = QComboBox()
        vehicle.addItem("None", None)
        for config in self.system.vehicles:
            vehicle.addItem(config["name"], config["name"])
        if old and old.get("vehicle"):
            if vehicle.findData(old["vehicle"]) < 0:
                vehicle.addItem(old["vehicle"] + " (missing)", old["vehicle"])
            vehicle.setCurrentIndex(vehicle.findData(old["vehicle"]))
        vehicle_factor = number(old.get("vehicle_factor", 1.) if old else 1.)
        fields = {}
        factor_tabs = QTabWidget()
        factor_tabs.setFixedHeight(185)
        factor_pages = {}
        for key, case in self.system.cases.items():
            group = case_group(case)
            if group not in factor_pages:
                page = QWidget()
                QFormLayout(page)
                scroll = QScrollArea(factor_tabs)
                scroll.setWidgetResizable(True)
                scroll.setWidget(page)
                factor_pages[group] = scroll
            field = QLineEdit(str(old["factors"].get(key, "")) if old else "")
            field.setObjectName(f"combination_factor_{key}")
            field.setPlaceholderText("Omit")
            fields[key] = field
            factor_pages[group].widget().layout().addRow(case.name, field)
        for group in GROUP_ORDER:
            if group in factor_pages:
                factor_tabs.addTab(factor_pages[group], group)
        form.addRow("Case factors", factor_tabs)
        form.insertRow(0, "Name", name)
        form.insertRow(1, "Standard, edition and clause / project basis", source)
        form.insertRow(2, "Category", category)
        form.insertRow(3, "Applicability / limit state basis", applicability)
        form.insertRow(4, "Directional / orthogonal basis", direction)
        form.insertRow(5, "Verification record", verification)
        form.insertRow(6, active)
        if vehicle.count() > 1:
            form.addRow("Moving vehicle", vehicle)
            form.addRow("Vehicle factor", vehicle_factor)
        form.addRow(QLabel("A blank verification record marks the combination as unverified."))
        error = QLabel()
        form.addRow(error)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        controls.rejected.connect(dialog.reject)
        form.addRow(controls)

        def accept():
            try:
                factors = {key: float(field.text()) for key, field in fields.items() if field.text().strip()}
                label = name.text().strip()
                reference = source.text().strip()
                moving = vehicle.currentData()
                if (not label or not reference or not applicability.toPlainText().strip()
                        or (not any(factors.values()) and not moving)
                        or not all(map(math.isfinite, factors.values()))
                        or (moving and not vehicle_factor.value())):
                    raise ValueError("Enter a name, source, applicability, and at least one finite nonzero factor.")
                if any(c["name"] == label for c in self.system.combinations if c is not old):
                    raise ValueError("A combination already uses this name.")
                entry = {"name": label, "source": reference, "type": category.currentText().lower(),
                         "applicability": applicability.toPlainText().strip(),
                         "direction": direction.toPlainText().strip(), "verification": verification.text().strip(),
                         "active": active.isChecked(),
                         "factors": factors, "vehicle": moving, "vehicle_factor": vehicle_factor.value()}
                if old:
                    old.update(entry)
                else:
                    self.system.combinations.append(entry)
                dialog.accept()
            except ValueError as exc:
                error.setText(str(exc))

        controls.accepted.connect(accept)
        if dialog.exec():
            self.edited()
            self.combo_category.setCurrentText(category.currentText())
            self.combo.setCurrentIndex(self.combo.findData(name.text().strip()))

    def delete_combo(self):
        if entry := self.current_combo():
            self.system.combinations.remove(entry)
            self.edited()

    def review_combo(self):
        entry = self.current_combo()
        if entry is None:
            return
        terms = [f"({result_number(factor)}) {key}" for key, factor in entry["factors"].items() if factor]
        if entry.get("vehicle"):
            terms.append(f"({result_number(entry.get('vehicle_factor', 1.))}) vehicle {entry['vehicle']}")
        self.case_info.setPlainText("\n".join((
            f"{entry['name']} | {entry.get('type', 'unclassified').title()}",
            (f"Verification record: {entry['verification']}" if entry.get("verification") else
             "UNVERIFIED - REQUIRES CODE REFERENCE CONFIRMATION"),
            "Review the adopted bridge provisions and project applicability.",
            "Equation: " + " + ".join(terms),
            f"Source: {entry.get('source', '')}",
            f"Applicability: {entry.get('applicability') or 'Not recorded'}",
            f"Directional basis: {entry.get('direction') or 'See constituent cases'}",
        )))

    def show_transfer(self):
        load = self.selected_load()
        if not load or load.kind != "area":
            self.details.setPlainText("Select a deck pressure assignment.")
            return
        if load.status == "inactive":
            self.details.setPlainText("Enable the selected pressure before generating transfer.")
            return
        try:
            working = restore_loads(self.system.model, self.system.to_dict())
            report = tributary(working, working._assignment(load.uid), apply=False)
        except ValueError as error:
            self.details.setPlainText(str(error))
            return
        # Follow model connectivity to reachable supports. Only the solver
        # determines what portion of the load each connected path carries.
        graph = {}
        model = self.system.model
        for member in model.members.values():
            graph.setdefault(member.node_i, set()).add(member.node_j)
            graph.setdefault(member.node_j, set()).add(member.node_i)
        visited = set(report.nodal_loads)
        pending = list(visited)
        while pending:
            for node in graph.get(pending.pop(), set()) - visited:
                visited.add(node)
                pending.append(node)
        supports = sorted(nid for nid, flags in model.supports.items() if nid in visited and any(flags))
        self.details.setPlainText(
            working.transfer_report(load.uid) + f"\nConnected supports: {supports}"
            "\nJoint equivalents are reported for inspection; only member line loads enter the solver."
            + "\nEquivalent joint forces (kN):\n" + "\n".join(
                f"{nid}: {result_vector(vector[:3], force=True)}" for nid, vector in sorted(report.nodal_loads.items()))
        )
        self.clear_overlay(showing_loads=True)
        colors = {girder: (0.18, 0.46, 0.83, 1) for row in report.transfer
                  for _, girder in row["supporting_girders"]}
        colors.update({mid: (0.86, 0.30, 0.12, 1) for mid in report.supporting_members})
        self.set_colors(colors)
        from vispy.scene.visuals import Line
        region = report.region
        x0, x1, y0, y1, z = (region[k] for k in ("x0", "x1", "y0", "y1", "z"))
        corners = ((x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z), (x0, y0, z))
        viewport = self.window.structural_viewport
        self.transfer_outline = Line(
            pos=np.array(corners), color=(0.85, 0.50, 0.16, 1), width=2, parent=viewport.view.scene
        )
        self.details.append("Trace colors: deck boundary amber, floor beams orange, connected deck members blue.")
        self.details.verticalScrollBar().setValue(0)
        viewport.canvas.update()

    def reset_from_model(self):
        self.report_runs.clear()
        for workspace in self.environmental:
            workspace.reset()
        self.picked = None
        if hasattr(self.window,"response_workspace"):
            self.window.response_workspace.custom.clear()
        self.system = self.load_project_assignments()
        self.refresh()
        self.persist()

    def invalidate(self):
        self.result_sets.clear()
        self.result_stamps.clear()
        self.audit_results.clear()
        self.envelopes.invalidate()
        message = 'Inputs changed. Recalculate to view results.'
        if self.system.removed_cases:
            message = 'Retired cases and dependent loads / combinations omitted: ' + ', '.join(self.system.removed_cases)
            self.system.removed_cases = []
            self.window.statusBar().showMessage(message)
        self.clear_result(message)

    def clear_result(self, message):
        self.result = None
        self.snapshot = None
        self.transfers = {}
        self.notify_viewport_tools()
        self.status.setText(message)
        if getattr(self.window, 'workspace', None) and hasattr(self.window.workspace, 'status_model'):
            self.window.workspace.refresh_status()
        self.legend.clear()
        self.inspector.clear()
        self.result_table.setRowCount(0)
        self.profile_result = None
        self.label_rows = []
        self.special.clear()
        self.diagrams.clear()
        self.clear_overlay()
        self.window.displacement_workspace.queue()
        if hasattr(self.window,"response_workspace"):
            self.window.response_workspace.queue()
        solid = getattr(getattr(self.window, "workspace", None), "solid_bridge", None)
        if solid is not None and solid.isVisible():
            QTimer.singleShot(0, solid.refresh_results)

    def switch_result(self):
        from core.model_checks import fingerprint

        selected = self.selection.currentData()
        if selected and selected[0] == "category":
            self.envelopes.invalidate()
            self.clear_result(f"{selected[1]} selected. Calculate to refresh category effects.")
            return
        if self.envelopes.category is not None:
            self.envelopes.invalidate()
        record = self.result_sets.get(selected)
        if record and self.result_stamps.get(selected)!=fingerprint(self.window.model,"static",selected):
            self.result_sets.pop(selected,None)
            self.result_stamps.pop(selected,None)
            record = None
        if record:
            self.present(*record)
        else:
            self.clear_result("Select Calculate Structural Effects to solve this load set.")
            self.window._mark_outdated()

    def run_all_cases(self):
        from collections import deque
        from core.model_checks import fingerprint

        if self.batch is not None or self.envelopes.running or self.window.analysis_runner.is_busy():
            self.status.setText("An analysis is already running.")
            return
        self.window.model_checks.detect_direct_edit()
        cases = deque(("case", key) for key, case in self.system.cases.items() if case.active)
        if not cases:
            self.status.setText("There are no active basic load cases.")
            return
        self.batch = {"pending": cases, "total": len(cases), "completed": 0, "failures": [],
                      "stamp": fingerprint(self.window.model), "cancelled": False}
        self.calculate.setEnabled(False)
        self.calculate_all.setEnabled(False)
        self.window.analyze_btn.setEnabled(False)
        self.window.cancel_btn.setEnabled(True)
        self.next_batch_case()

    def cancel_batch(self):
        if self.batch is not None:
            self.batch["cancelled"] = True
        self.envelopes.cancel()

    def next_batch_case(self):
        from core.model_checks import fingerprint

        batch = self.batch
        if batch is None:
            return
        changed = fingerprint(self.window.model) != batch["stamp"]
        if batch["cancelled"] or changed or not batch["pending"]:
            prefix = ("Batch cancelled. " if batch["cancelled"] else
                      "Batch stopped because inputs changed. " if changed else "")
            summary = f'{prefix}Solved {batch["completed"]} of {batch["total"]} active load cases.'
            if batch["failures"]:
                summary += "\n" + "\n".join(batch["failures"])
            self.switch_result()
            self.batch = None
            self.finish_job()
            self.status.setText(summary)
            self.window.analysis_status.setText(summary.splitlines()[0])
            return
        selected = batch["pending"].popleft()

        def completed(error):
            if error:
                batch["failures"].append(f"{selected[1]}: {error}")
            else:
                batch["completed"] += 1
            QTimer.singleShot(0, self.next_batch_case)

        self.run(selected, completed)

    def run(self, selected=None, completed=None):
        from core.model_checks import fingerprint

        runner = self.window.analysis_runner
        if runner.is_busy() or self.envelopes.running or (self.batch is not None and completed is None):
            self.status.setText("An analysis is already running.")
            return
        selected = selected or self.selection.currentData()
        if selected and selected[0] == "category":
            self.window._run_load_category(selected[1])
            return
        key = ("static",selected)
        checks = self.window.model_checks
        checks.detect_direct_edit()
        checks.beginning()
        from core.calculation_report import RunIdentity
        run = RunIdentity.start(self.window.model, selected)
        self.report_runs[selected] = run
        self.audit_results.pop(selected,None)
        self.result_sets.pop(selected,None)
        self.result_stamps.pop(selected,None)
        reason = checks.gate(self.window.model,numerical=False)
        if reason:
            self.clear_result(reason)
            self.window._mark_outdated()
            run.finish("FAILED", reason)
            checks.failure(key,reason)
            if completed:
                completed(reason)
            return
        try:
            snapshot, transfers = prepare(self.system, selected)
            moving = hasattr(snapshot, "vehicle")
        except (ValueError, KeyError) as error:
            self.clear_result(str(error))
            self.window._mark_outdated()
            run.finish("FAILED", str(error))
            checks.failure(key,str(error))
            if completed:
                completed(str(error))
            return
        reason = checks.gate(snapshot)
        if reason:
            self.clear_result(reason)
            self.window._mark_outdated()
            run.finish("FAILED", reason)
            checks.failure(key,reason)
            if completed:
                completed(reason)
            return
        stamp = fingerprint(self.window.model,*key)
        label = self.selection.itemText(choice_index(self.selection, selected))
        self.clear_result(f"Solving {label}...")
        self.window._mark_outdated()
        batch = self.batch
        if batch is None:
            self.loading.show_case(label)
        else:
            self.loading.show_case(label, batch["total"] - len(batch["pending"]), batch["total"])
        self.calculate.setEnabled(False)
        self.calculate_all.setEnabled(False)
        self.window.analyze_btn.setEnabled(False)
        self.window.cancel_btn.setEnabled(True)
        self.window.analysis_status.setText(self.status.text())

        def done(result):
            self.finish_job()
            if self.window.model.revision != snapshot.revision or fingerprint(self.window.model,*key)!=stamp:
                run.finish("STALE", "Inputs changed during calculation.")
                self.clear_result("Inputs changed during calculation. Run again.")
                if completed:
                    completed(self.status.text())
                return
            if not moving and (not result.ok or not result.equilibrium_ok):
                if result.ok:
                    self.audit_results[selected] = (result,snapshot,transfers)
                self.clear_result(result.message or "Solver returned a result that failed equilibrium.")
                run.finish("FAILED", self.status.text())
                checks.failure(key,self.status.text())
                if completed:
                    completed(self.status.text())
                return
            record = (result, snapshot, transfers)
            self.result_sets[selected] = record
            self.result_stamps[selected] = stamp
            run.finish("CURRENT")
            checks.success(key,stamp)
            if completed:
                completed(None)
            elif selected == self.selection.currentData():
                self.present(*record)
            else:
                self.switch_result()

        def failed(message):
            self.finish_job()
            self.clear_result(message)
            self.window.analysis_status.setText(message)
            if fingerprint(self.window.model,*key)==stamp:
                run.finish("FAILED", message)
                checks.failure(key,message)
            if completed:
                completed(message)

        from core.analysis_worker import AnalysisKind
        kind = AnalysisKind.MOVING if moving else AnalysisKind.STATIC
        def progress(message):
            self.status.setText(message)
            self.loading.set_progress(message)

        def start():
            try:
                report = self.window.solver_validation.ensure_current_solver_validation()
            except (OSError, ValueError, RuntimeError) as error:
                self.validation_status.setText(f"Solver benchmarks unavailable: {error}")
            else:
                counts = report["summary"]
                self.validation_status.setText(
                    f'Solver benchmarks {report["status"]}: {counts["PASS"]} passed, '
                    f'{counts["FAIL"]} failed ({report["tolerance_status"]}).'
                )
            runner.run(snapshot, kind, on_finished=done, on_error=failed, on_progress=progress)

        start()

    def finish_job(self):
        if self.batch is not None:
            return
        self.loading.hide()
        self.calculate.setEnabled(True)
        self.calculate_all.setEnabled(True)
        self.window.analyze_btn.setEnabled(True)
        self.window.cancel_btn.setEnabled(False)

    def present(self, result, snapshot, transfers):
        selected = self.selection.currentData()
        if selected in self.result_stamps:
            self.window.model_checks.select_cached(("static",selected),self.result_stamps[selected])
        keep_diagrams = self.tabs.currentWidget() is self.diagrams.page
        if isinstance(result, VehicleResult):
            self.clear_result(f"Calculated {result.name}: {len(result.stations)} vehicle positions.")
            self.window._mark_outdated()
            self.special.present(result)
            if keep_diagrams:
                self.tabs.setCurrentWidget(self.diagrams.page)
            self.window.analysis_status.setText('Moving load complete. See Moving Load for envelopes.')
            self.window.statusBar().showMessage(self.status.text())
            workspace = getattr(self.window, "workspace", None)
            if workspace is not None and hasattr(workspace, "status_model"):
                workspace.refresh_status()
            return
        self.special.clear()
        self.result, self.snapshot, self.transfers = result, snapshot, transfers
        self.window._on_analysis_finished(result)
        self.status.setText(f"Calculated {self.selection.currentText()}. Equilibrium passed.")
        if not keep_diagrams:
            self.tabs.setCurrentIndex(2)
        self.draw_results()
        if keep_diagrams:
            self.diagrams.refresh()
        if getattr(self.window, 'workspace', None):
            self.window.workspace.refresh_status()

    def pick_node(self, key):
        self.pick(("node", key))

    def pick_member(self, key):
        self.pick(("member", key))

    def pick(self, target):
        self.picked = target
        if self.tabs.currentWidget() is self.diagrams.page:
            self.diagrams.pick(target)
            return
        if self.tabs.currentWidget() is self.envelopes.page and self.envelopes.records:
            self.envelopes.inspect(target)
            return
        for workspace in self.environmental:
            workspace.pick(target)
        if self.special.envelope is not None:
            self.window.load_assignment_dock.show()
            self.tabs.setCurrentIndex(3)
            self.special.inspect(target)
        if self.result is not None:
            self.window.load_assignment_dock.show()
            self.tabs.setCurrentIndex(2)
            self.inspect_result()
            if self.labels.isChecked():
                self.update_labels()

    def pick_result_row(self, row, _column):
        key = int(self.result_table.item(row, 0).text())
        kind = self.result_table.item(row, 1).text()
        viewport = self.window.structural_viewport
        (viewport.select_node if kind == "node" else viewport.select_member)(key)

    @staticmethod
    def values(labels, vector, *, force=False):
        return "  ".join(f"{name}={result_number(value / 1000 if force else value, signed=True)}" for name, value in zip(labels, vector))

    def inspect_result(self):
        if not self.picked or self.result is None:
            self.inspector.setPlainText("Pick a node or member in the 3D viewport or results table.")
            return
        kind, key = self.picked
        r = self.result
        model = self.snapshot
        if kind == "node" and key in r.index:
            start = 6 * r.index[key]
            end = start + 6
            attached = sorted(m.id for m in model.members.values() if key in (m.node_i, m.node_j))
            lines = [
                f"Node {key}  |  {self.selection.currentText()}",
                "Displacement (m, rad): " + self.values(("UX", "UY", "UZ", "RX", "RY", "RZ"), r.U[start:end]),
                "Reaction (kN, kN·m): " + self.values(("FX", "FY", "FZ", "MX", "MY", "MZ"), r.reactions[start:end], force=True),
                f"Direct nodal assignment (kN, kN·m): {result_vector(model.nodal_loads.get(key, (0,) * 6), force=True)}",
                f"Deck joint equivalent (kN, kN·m): {result_vector(self.transfers.get(key, (0,) * 6), force=True)}",
                f"Assembled solver load (kN, kN·m): {result_vector(r.F[start:end], force=True)}",
                f"Connected members: {attached}",
            ]
        elif kind == "member" and key in r.end_forces:
            member = model.members[key]
            ends = r.end_forces[key].reshape(2, 6)
            labels = ("N", "Vy", "Vz", "T", "My", "Mz")
            ends_disp = [r.U[6 * r.index[n]:6 * r.index[n] + 3] for n in (member.node_i, member.node_j)]
            tension = ends[1, 0]
            minimum, maximum = member_force_range(model, r, key)
            lines = [
                f"Member {key}  |  {self.selection.currentText()}",
                "Local solver end actions (kN, kN·m):",
                "i: " + self.values(labels, ends[0], force=True), "j: " + self.values(labels, ends[1], force=True),
                "Interior cut-action minimum: " + self.values(labels, minimum, force=True),
                "Interior cut-action maximum: " + self.values(labels, maximum, force=True),
                f"Behavior: {member.behavior} | State: {r.member_states.get(key, member.behavior)}",
                f"Axial j-end (tension positive): {result_number(tension / 1000, signed=True)} kN",
                f"Axial stress N/A at j: {result_number(tension / model.sections[member.section].A / 1000, signed=True)} kPa",
                f"Global end translations (m): {result_vector(ends_disp[0])} / {result_vector(ends_disp[1])}",
                "Stress is axial only. Design utilization requires a separate validated resistance check.",
            ]
            uniform = [(wx, wy, wz, axes) for mid, wx, wy, wz, axes in model.uniform_loads if mid == key]
            if uniform:
                lines.extend(f"Applied line load (kN/m, {axes}): {result_vector((wx, wy, wz), force=True)}"
                             for wx, wy, wz, axes in uniform)
            if key in getattr(model, "thermal_strains", {}):
                strain = model.thermal_strains[key]
                axis = np.asarray(model.nodes[member.node_j].coords()) - model.nodes[member.node_i].coords()
                length = np.linalg.norm(axis)
                compatible = np.dot(ends_disp[1] - ends_disp[0], axis / length)
                lines.extend((
                    f"Uniform initial thermal strain: {result_number(strain, signed=True)}",
                    f"Free length change (m): {result_number(strain * length, signed=True)}",
                    f"Compatible axial joint displacement difference (m): {result_number(compatible, signed=True)}",
                    f"Free change minus joint displacement difference (m): {result_number(strain * length - compatible, signed=True)}",
                    "Axial stress above includes all active loads in this result set.",
                ))
        else:
            lines = ["The picked entity is outside this result set."]
        self.inspector.setPlainText("\n".join(lines))

    def set_colors(self, colors):
        viewport = self.window.structural_viewport
        if self.member_colors is None:
            self.member_colors = (getattr(viewport, "member_color", None),)
        original = self.member_colors[0]
        viewport.member_color = lambda member: colors.get(member.id) or (
            original(member) if original else (0.55, 0.55, 0.55, 1)
        )
        viewport._draw_members()
        viewport.canvas.update()

    def clear_overlay(self, *, showing_loads=False):
        viewport = self.window.structural_viewport
        viewport.set_load_overlay_visible(showing_loads)
        if self.member_colors is not None:
            viewport.member_color = self.member_colors[0]
            self.member_colors = None
            viewport._draw_members()
        if self.contour is not None:
            self.contour.parent = None
            self.contour = None
        if self.result_geometry is not None:
            self.result_geometry.parent = None
            self.result_geometry = None
        if self.transfer_outline is not None:
            self.transfer_outline.parent = None
            self.transfer_outline = None
        viewport.canvas.update()

    def notify_viewport_tools(self):
        inspector = getattr(self.window,"context_properties",None)
        if inspector is not None:
            inspector.queue()
        tools = getattr(getattr(self.window,"workspace",None),"viewport_tools",None)
        if tools is not None and not getattr(tools,"refreshing",False):
            tools.queue()

    def draw_results(self, *, show_overlay=False, record=None):
        result, snapshot = record[:2] if record is not None else (self.result, self.snapshot)
        if result is None:
            return
        self.notify_viewport_tools()
        self.clear_overlay(showing_loads=True)
        mode = self.result_type.currentText()
        vp = self.window.structural_viewport
        kind, component, units = self.result_type.currentData()
        vp.set_force_diagram(False)
        vp.set_deformation(show_overlay and kind == "displacement" and (component is None or 0 <= component < 3), 1)
        vp.set_reactions(show_overlay and kind == "reaction", component if kind == "reaction" else None)
        self.label_rows = []
        if kind == "member":
            if self.profile_result is not result:
                self.force_profiles = member_profiles(snapshot, result)
                self.profile_result = result
            bounds, vertices, samples = {}, [], []
            axes = {member["id"]: member["R"] for member in result.members}
            normals = []
            positions = getattr(vp, "result_display_positions", {})
            for mid, profile in self.force_profiles.items():
                member = snapshot.members[mid]
                start, end = (np.asarray(positions.get(nid, snapshot.nodes[nid].coords()))
                              for nid in (member.node_i, member.node_j))
                length = profile[-1][0][-1]
                factor = 1.
                if units == "kPa":
                    factor = 1. / snapshot.sections[member.section].A
                extrema = []
                for stations, actions in profile:
                    pos = start + (stations / length)[:, None] * (end - start)
                    values = display_value(actions[:, component] * factor, units)
                    vertices.extend(np.stack((pos[:-1], pos[1:]), axis=1).reshape(-1, 3))
                    normals.extend([axes[mid][2 if component in (2,4) else 1]] * (2*(len(pos)-1)))
                    samples.extend(np.column_stack((values[:-1], values[1:])).ravel())
                    extrema.extend(values)
                lo, hi = min(extrema), max(extrema)
                bounds[mid] = (lo, hi)
                self.label_rows.append(((start + end) / 2, f"{result_number(lo, signed=True)} to {result_number(hi, signed=True)} {units}"))
            peak = max(map(abs, samples), default=0.)
            if samples and show_overlay:
                from vispy.scene.visuals import Line
                coordinates = np.asarray([node.coords() for node in snapshot.nodes.values()])
                scale = .036*np.linalg.norm(np.ptp(coordinates, axis=0))/peak if peak else 0.
                effect = np.asarray(vertices)+scale*np.asarray(samples)[:,None]*np.asarray(normals)
                visible = np.repeat(np.any(np.asarray(samples).reshape(-1,2)!=0,axis=1),2)
                shown = np.asarray(samples)[visible]
                if shown.size:
                    # Force type determines hue, ordinate determines magnitude.
                    from rendering.result_palette import rgb
                    tone = np.asarray(rgb(result_key(kind, component)))
                    shades = np.where(shown[:, None] < 0, tone * .70, tone)
                    self.result_geometry = Line(pos=effect[visible], connect="segments",
                                                color=np.column_stack((shades, np.ones(shown.size))),
                                                width=2, parent=vp.view.scene)
                    # Paint the structural lines over coincident diagram pixels.
                    self.result_geometry.order = vp._member_line.order - 1
                    self.result_geometry.set_gl_state("translucent", depth_mask=False)
            self.result_table.setHorizontalHeaderLabels(("ID", "Model entity", f"Member min / max ({units})"))
            rows = ((key, "member", f"{result_number(lo, signed=True)} / {result_number(hi, signed=True)}") for key, (lo, hi) in sorted(bounds.items()))
            values = samples
            scope = f"{len(bounds)} members · local section actions"
        else:
            data = {key: display_value(value, units) for key, value in node_values(result, kind, component)}
            values = list(data.values())
            peak = max(map(abs, values), default=0.)
            positions = [snapshot.nodes[nid].coords() for nid in data]
            if data and show_overlay:
                from vispy.scene.visuals import Markers
                shown_positions = np.asarray(positions)
                if kind == "displacement" and (component is None or 0 <= component < 3):
                    shown_positions = shown_positions + np.asarray([result.U[6*result.index[nid]:6*result.index[nid]+3] for nid in data])
                self.result_geometry = Markers(parent=vp.view.scene)
                colors = gradient(values,peak,result_key(kind,component))
                self.result_geometry.set_data(shown_positions, face_color=colors,
                                              size=10, edge_width=0)
            self.label_rows = [(pos, f"{nid}: {result_number(value, signed=True)} {units}")
                               for pos, (nid, value) in zip(positions, data.items())]
            if kind == "reaction" and component is None:
                names = ("FX", "FY", "FZ", "MX", "MY", "MZ")
                details = {}
                for nid in data:
                    start = 6 * result.index[nid]
                    parts = [f"{name}={result_number(result.reactions[start+i] / 1000, signed=True)}"
                             for i, name in enumerate(names) if result.fixed[start+i]]
                    details[nid] = " ".join(parts)
                rows = ((nid, "node", details[nid]) for nid in sorted(data))
                header = "Restrained components (kN / kN·m)"
                scope = f"{len(data)} supports · global force-vector magnitude"
            else:
                rows = ((nid, "node", f"{result_number(value, signed=True)}") for nid, value in sorted(data.items()))
                header = f"Value ({units})"
                scope = f"{len(data)} nodes · global axes"
                if kind == "reaction" and component >= 3:
                    scope += " · arrows show moment axis and sign"
            self.result_table.setHorizontalHeaderLabels(("ID", "Model entity", header))
        if not values:
            self.legend.setText(f"{mode} · No applicable solver values")
        else:
            self.legend.setText(
                f"{scope} · {mode} · {self.selection.currentText()}\n"
                f"Observed {result_number(min(values), signed=True)} to {result_number(max(values), signed=True)} {units}"
                f" | dark negative / neutral 0.000 / full positive · {color(result_key(kind,component))}"
            )
        fill(self.result_table, rows)
        if kind == "reaction" and component is None:
            self.result_table.resizeRowsToContents()
        self.inspect_result()
        if show_overlay:
            self.update_labels()

    def color_contours(self, values):
        from vispy.scene.visuals import Line
        from rendering.solid_bridge_geometry import solver_axes

        limit = max((abs(value) for value in values.values()), default=0.)
        if not limit:
            return
        model = self.window.model
        extent = np.linalg.norm(np.ptp([node.coords() for node in model.nodes.values()],axis=0))
        positions, samples = [], []
        for key,value in values.items():
            if key not in model.members or not value:
                continue
            member = model.members[key]
            start,end = (np.asarray(model.nodes[n].coords()) for n in (member.node_i,member.node_j))
            _, axes = solver_axes()(start,end,member.beta)
            offset = .025*extent*value/limit*axes[1]
            a,b = start+offset,end+offset
            positions.extend((start,a,a,b,b,end))
            samples.extend((0.,value,value,value,value,0.))
        if positions:
            viewport = self.window.structural_viewport
            self.result_geometry = Line(pos=np.asarray(positions),connect="segments",color=gradient(samples,limit,result_key(*self.result_type.currentData()[:2])),
                                        width=2.,parent=viewport.view.scene)

    def update_labels(self):
        if self.contour is not None:
            self.contour.parent = None
            self.contour = None
        if getattr(self,"toolbar_managed",False):
            return
        reaction = self.result_type.currentData()[0] == "reaction"
        if not self.label_rows or (not self.labels.isChecked() and not reaction):
            return
        from vispy.scene.visuals import Text
        viewport = self.window.structural_viewport
        positions, captions = zip(*self.label_rows)
        self.contour = Text(list(captions), pos=np.asarray(positions), face=VIEWPORT_RESULT_FONT,
                            font_size=VIEWPORT_RESULT_FONT_SIZE, anchor_y="bottom",
                            parent=viewport.view.scene)
        if reaction:
            self.place_reaction_labels()
        self.update_label_color()

    def queue_label_layout(self, _event):
        if self.contour is not None and self.label_rows and self.result_type.currentData()[0] == "reaction":
            self.label_timer.start(0)

    def place_reaction_labels(self):
        if self.contour is None or not self.label_rows or self.result_type.currentData()[0] != "reaction":
            return
        viewport = self.window.structural_viewport
        width, height = viewport.view.size
        if min(width, height) <= 100:
            return
        transform = viewport.view.scene.transform
        positions, captions = zip(*self.label_rows)
        anchors = transform.map(np.asarray(positions))
        if not np.all(np.isfinite(anchors)) or np.any(anchors[:, 3] <= 0):
            return
        anchors = anchors / anchors[:, 3, None]
        metrics = QFontMetricsF(QFont(VIEWPORT_RESULT_FONT, VIEWPORT_RESULT_FONT_SIZE))
        spacing = max(14., metrics.height() + 4)
        placed = []
        for anchor, caption in zip(anchors, captions):
            x, y = anchor[:2]
            if not (0 <= x <= width and 0 <= y <= height):
                continue
            half = min(metrics.horizontalAdvance(caption) / 2 + 9, width / 2)
            x = float(np.clip(x, half, width - half))
            # Leave room for the lower-left axis marker and place the text
            # below its support when the viewport has space.
            bottom = height - (84 if x - half < 68 else spacing)
            for offset in (spacing, 2 * spacing, 0, -spacing, -2 * spacing):
                py = float(np.clip(y + offset, spacing, bottom))
                if all(abs(py - qy) >= spacing or abs(x - qx) >= half + qw for qx, qy, qw in placed):
                    break
            anchor[:2] = (x, py)
            placed.append((x, py, half))
        world = transform.imap(anchors)
        if np.all(np.isfinite(world)) and np.all(world[:, 3] != 0):
            self.contour.pos = world[:, :3] / world[:, 3, None]

    def update_label_color(self):
        if self.contour is not None:
            viewport = self.window.structural_viewport
            kind,component,_ = self.result_type.currentData()
            self.contour.color = color(result_key(kind,component))
            viewport.canvas.update()
