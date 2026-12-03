"""Moving load and thermal strain tools in the Load Assignment workspace."""
import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
    QLineEdit, QSlider, QTextBrowser,
)

from editors.result_display import compact_result_font, display_value, result_number
from editors.load_case_picker import LoadCasePicker

from core.dashboard_load_analysis import thermal_strains
from editors.result_mapping import signed_colors
from core.vehicle_analysis import MEMBER_COMPONENTS, NODE_COMPONENTS, configuration


class AdvancedLoads:
    def __init__(self, panel):
        from editors.load_assignment import buttons, table
        self.panel = panel
        self.envelope = None
        self.axle_markers = None
        self.playback = QTimer(panel)
        self.playback.setInterval(300)
        self.playback.timeout.connect(self.advance)
        layout = panel.section("Moving Load")
        self.vehicle = QComboBox()
        layout.addWidget(self.vehicle)
        buttons(layout, (("New vehicle", self.new_vehicle), ("Edit vehicle", self.edit_vehicle),
                         ("Delete vehicle", self.delete_vehicle), ("Run moving load", self.run_vehicle)))
        buttons(layout, (("New LRT derailment case", self.new_derailment),
                         ("New concurrent road + rail case", self.new_road_rail)))
        self.station = QSlider(Qt.Orientation.Horizontal)
        layout.addWidget(self.station)
        self.station.valueChanged.connect(self.show_station)
        self.station.setEnabled(False)
        self.station_label = QLabel()
        self.station_label.setWordWrap(True)
        layout.addWidget(self.station_label)
        buttons(layout, (("Play / pause positions", self.toggle_playback),))
        self.metric = QComboBox()
        for kind, names in (("member", MEMBER_COMPONENTS), ("node", NODE_COMPONENTS)):
            for index, name in enumerate(names):
                self.metric.addItem(name, (kind, index))
        layout.addWidget(self.metric)
        self.metric.currentIndexChanged.connect(self.draw_envelope)
        self.extreme = QComboBox()
        self.extreme.addItems(("Maximum contour", "Minimum contour"))
        self.extreme.currentIndexChanged.connect(self.draw_envelope)
        layout.addWidget(self.extreme)
        self.legend = QLabel()
        layout.addWidget(self.legend)
        self.values = table(("ID", "Min (SI)", "At m", "Max (SI)", "At m"))
        self.values.cellClicked.connect(self.pick_row)
        layout.addWidget(self.values)
        self.detail = QTextBrowser()
        layout.addWidget(self.detail)

        layout = panel.section("Thermal Strain")
        self.thermal = QComboBox()
        layout.addWidget(self.thermal)
        self.thermal.currentIndexChanged.connect(self.thermal_selection)
        buttons(layout, (("Add thermal strain", self.new_thermal), ("Edit", self.edit_thermal),
                         ("Delete", self.delete_thermal), ("Calculate thermal case", self.run_thermal)))
        self.thermal_summary = QTextBrowser()
        layout.addWidget(self.thermal_summary)
        compact_result_font(self.values, self.values.horizontalHeader(), self.station_label,
                            self.legend, self.detail, self.thermal_summary)

    def refresh(self):
        panel = self.panel
        panel.refill(self.vehicle, [(v["name"], i) for i, v in enumerate(panel.system.vehicles)], 0)
        panel.refill(self.thermal, [(f'{t["label"]} [{t["case_id"]}]', i)
                                  for i, t in enumerate(panel.system.thermal)], 0)
        self.thermal_selection()

    @staticmethod
    def editor(parent, title, fields, save):
        dialog = QDialog(parent)
        dialog.setWindowTitle(title)
        form = QFormLayout(dialog)
        for label, field in fields:
            form.addRow(label, field)
        error = QLabel()
        error.setWordWrap(True)
        form.addRow(error)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        form.addRow(controls)
        controls.rejected.connect(dialog.reject)

        def accept():
            try:
                save()
                dialog.accept()
            except (ValueError, KeyError, OverflowError) as exc:
                error.setText(str(exc))

        controls.accepted.connect(accept)
        return bool(dialog.exec())

    def new_vehicle(self):
        self.vehicle_editor(None)

    def new_derailment(self):
        from core.roadway_sdl import lrt_derailment

        system = self.panel.system
        name = QLineEdit("LRT derailment")
        cars, track = QComboBox(), QComboBox()
        cars.addItems(("4", "6"))
        track.addItems(("1", "2"))
        offset, stationary, step = QLineEdit(), QLineEdit(), QLineEdit("5")
        reverse = QCheckBox("Travel toward global −X")

        def save():
            if any(v["name"] == name.text().strip() for v in system.vehicles):
                raise ValueError("Enter a unique case name.")
            system.vehicles.append(lrt_derailment(
                system.model, name.text(), int(cars.currentText()), int(track.currentText()),
                float(offset.text()), float(stationary.text()), reverse.isChecked(), float(step.text()),
            ))

        if self.editor(self.panel, "Global LRT derailment load", (
            ("Case name", name), ("Cars per train", cars), ("Derailed track", track),
            ("Signed wheel-path offset from track center (m)", offset),
            ("Stationary train front from global X minimum (m)", stationary),
            ("Sweep increment (m)", step), ("Travel direction", reverse),
        ), save):
            self.panel.edited()
            self.vehicle.setCurrentIndex(len(system.vehicles)-1)

    def new_road_rail(self):
        from core.roadway_sdl import concurrent_road_rail

        system = self.panel.system
        roads = QComboBox()
        for config in system.vehicles:
            if "lane_loads" in config and not config.get("concurrent_rail") and config.get("active", True):
                roads.addItem(config["name"], config)
        if not roads.count():
            self.panel.status.setText("A current active HL-93 case is required.")
            return
        name = QLineEdit("Concurrent road and rail")
        cars, tracks = QComboBox(), QComboBox()
        cars.addItems(("4", "6"))
        for label, selected in (("Track 1", (1,)), ("Track 2", (2,)), ("Both tracks", (1, 2))):
            tracks.addItem(label, selected)
        station = QLineEdit()

        def save():
            if any(v["name"] == name.text().strip() for v in system.vehicles):
                raise ValueError("Enter a unique case name.")
            system.vehicles.append(concurrent_road_rail(
                system.model, name.text(), roads.currentData(), int(cars.currentText()), tracks.currentData(),
                float(station.text())))

        if self.editor(self.panel, "Concurrent highway and stationary rail loading", (
            ("Case name", name), ("Moving highway pattern", roads), ("Rail cars per train", cars),
            ("Occupied tracks", tracks), ("Stationary train front from global X minimum (m)", station),
        ), save):
            self.panel.edited()
            self.vehicle.setCurrentIndex(len(system.vehicles)-1)

    def edit_vehicle(self):
        if self.vehicle.currentData() is not None:
            self.vehicle_editor(self.vehicle.currentData())

    def vehicle_editor(self, index):
        records = self.panel.system.vehicles
        old = records[index] if index is not None else {}
        name = QLineEdit(old.get("name", ""))
        path = QLineEdit(", ".join(map(str, old.get("path", []))))
        path.setReadOnly("load_paths" in old)
        axles = QLineEdit("; ".join(f"{offset:g}, {force:g}" for offset, force in old.get("axles", [])))
        reverse = QCheckBox("Reverse the ordered path")
        reverse.setChecked(old.get("reverse", False))
        active = QCheckBox("Active")
        active.setChecked(old.get("active", True))
        start, end, increment = (QLineEdit(str(old.get(k, ""))) for k in ("start", "end", "step"))

        def save():
            label = name.text().strip()
            if not label or any(v["name"] == label for i, v in enumerate(records) if i != index):
                raise ValueError("Enter a unique vehicle name.")
            rows = [tuple(float(x) for x in row.split(",")) for row in axles.text().split(";")]
            if any(len(row) != 2 for row in rows):
                raise ValueError("Each axle needs an offset in metres and a force in kN.")
            data = dict(old, name=label, path=[int(x) for x in path.text().split(",")], axles=rows,
                        reverse=reverse.isChecked(), start=float(start.text()), end=float(end.text()),
                        step=float(increment.text()), active=active.isChecked())
            configuration(self.panel.system.model, data)
            if index is None:
                records.append(data)
            else:
                records[index] = data
                for combo in self.panel.system.combinations:
                    if combo.get("vehicle") == old["name"]:
                        combo["vehicle"] = label

        if self.editor(self.panel, "Moving vehicle", (
            ("Name", name), ("Ordered member IDs, comma separated", path),
            ("Axles: offset behind front (m), downward force (kN); separate axles with ;", axles),
            ("Direction", reverse), ("Front axle start (m)", start), ("Front axle end (m)", end),
            ("Movement increment (m)", increment), ("Availability", active),
        ), save):
            self.panel.edited()
            self.vehicle.setCurrentIndex(len(records)-1 if index is None else index)

    def delete_vehicle(self):
        if (index := self.vehicle.currentData()) is not None:
            name = self.panel.system.vehicles[index]["name"]
            if any(c.get("vehicle") == name for c in self.panel.system.combinations):
                self.panel.status.setText("Remove this vehicle from its combinations before deleting it.")
                return
            del self.panel.system.vehicles[index]
            self.panel.edited()

    def run_vehicle(self):
        from editors.load_assignment import choice_index
        if (index := self.vehicle.currentData()) is not None:
            vehicle = self.panel.system.vehicles[index]
            if not vehicle.get("active", True):
                self.panel.status.setText("Activate this vehicle before calculating.")
                return
            self.panel.selection.setCurrentIndex(choice_index(self.panel.selection, ("moving", vehicle["name"])))
            self.panel.calculate.click()

    def new_thermal(self):
        self.thermal_editor(None)

    def edit_thermal(self):
        if (index := self.thermal.currentData()) is not None:
            self.thermal_editor(index)

    def thermal_editor(self, index):
        records = self.panel.system.thermal
        old = records[index] if index is not None else {}
        label = QLineEdit(old.get("label", ""))
        case = LoadCasePicker()
        for entry in self.panel.system.cases.values():
            case.add_case(entry)
        case.setCurrentIndex(max(0, case.findData(old.get("case_id", "TEMPERATURE"))))
        delta = QLineEdit(str(old.get("delta", "")))
        alpha = QLineEdit("" if old.get("alpha") is None else str(old["alpha"]))
        targets = QLineEdit(old.get("targets", ""))
        source = QLineEdit(old.get("source", ""))
        if index is None and self.panel.picked and self.panel.picked[0] == "member":
            targets.setText(str(self.panel.picked[1]))

        def save():
            if not label.text().strip():
                raise ValueError("Enter an assignment name.")
            record = dict(label=label.text().strip(), case_id=case.currentData(), delta=float(delta.text()),
                          alpha=float(alpha.text()) if alpha.text().strip() else None,
                          targets=targets.text().strip(), source=source.text().strip())
            if record["alpha"] is not None and not record["source"]:
                raise ValueError("Record the source or assumption for the coefficient override.")
            thermal_strains(self.panel.system.model, record)
            if index is None:
                records.append(record)
            else:
                records[index] = record

        if self.editor(self.panel, "Uniform thermal strain", (
            ("Assignment name", label), ("Load case", case), ("Uniform temperature change (°C)", delta),
            ("Coefficient override (1/°C, blank uses assigned material)", alpha),
            ("Source / assumption", source), ("Member IDs or exact member group", targets),
            ("Through-section gradients", QLabel("Unavailable with the current section data.")),
        ), save):
            self.panel.edited()
            self.thermal.setCurrentIndex(len(records)-1 if index is None else index)

    def thermal_selection(self):
        index = self.thermal.currentData()
        if index is None:
            self.thermal_summary.clear()
            return
        record = self.panel.system.thermal[index]
        self.thermal_summary.setPlainText(
            f'{record["label"]} · {record["case_id"]}\nUniform change: {result_number(record["delta"])} °C'
            f'\nTargets: {record["targets"]}\nCoefficient: '
            + ("assigned material" if record["alpha"] is None else f'{result_number(record["alpha"])} 1/°C (override)')
            + f'\nBasis: {record["source"]}\nAfter calculating, pick a member to inspect expansion and stress.'
        )

    def delete_thermal(self):
        if (index := self.thermal.currentData()) is not None:
            del self.panel.system.thermal[index]
            self.panel.edited()

    def run_thermal(self):
        from editors.load_assignment import choice_index
        if (index := self.thermal.currentData()) is not None:
            key = self.panel.system.thermal[index]["case_id"]
            selection = choice_index(self.panel.selection, ("case", key))
            if selection < 0:
                self.panel.status.setText("Activate the thermal load case before calculating.")
                return
            self.panel.selection.setCurrentIndex(selection)
            self.panel.calculate.click()

    def clear(self):
        self.playback.stop()
        self.envelope = None
        self.station.setEnabled(False)
        self.station_label.clear()
        self.detail.clear()
        self.legend.clear()
        self.values.setRowCount(0)
        self.remove_markers()

    def present(self, result):
        self.envelope = result
        self.panel.tabs.setCurrentIndex(3)
        self.station.setRange(0, len(result.stations)-1)
        self.station.setEnabled(True)
        self.station.setValue(0)
        self.draw_envelope()
        self.show_station(0)

    @staticmethod
    def units(kind, index):
        if kind == "member":
            return "kN" if index < 3 else "kN·m"
        return ("m", "rad", "kN", "kN·m")[(index >= 4) + (index >= 7) + (index >= 10)]

    def draw_envelope(self):
        if self.envelope is None:
            return
        from editors.load_assignment import fill
        kind, component = self.metric.currentData()
        units = self.units(kind, component)
        self.values.setHorizontalHeaderLabels(("ID", f"Min ({units})", "At m", f"Max ({units})", "At m"))
        data = self.envelope.members if kind == "member" else self.envelope.nodes
        if kind == "node" and component >= 7:
            supports = self.panel.system.model.supports
            data = {nid: data[nid] for nid, flags in supports.items()
                    if nid in data and flags[component - 7]}
        fill(self.values, ((key, f"{result_number(display_value(low[component], units), signed=True)}", f"{result_number(ls[component])}",
                            f"{result_number(display_value(high[component], units), signed=True)}", f"{result_number(hs[component])}")
                           for key, (low, high, ls, hs) in sorted(data.items())))
        values = {key: display_value(item[0 if self.extreme.currentIndex() else 1][component], units) for key, item in data.items()}
        self.panel.clear_overlay(showing_loads=True)
        if kind == "member":
            self.panel.color_contours(values)
        elif values:
            from vispy.scene.visuals import Markers
            viewport = self.panel.window.structural_viewport
            nodes = self.panel.system.model.nodes
            colors = signed_colors(list(values.values()), max(map(abs, values.values())))
            self.panel.transfer_outline = Markers(parent=viewport.view.scene)
            self.panel.transfer_outline.set_data(np.array([nodes[n].coords() for n in values]),
                                                 face_color=colors, size=8, edge_width=0)
        if values:
            limit = max(map(abs, values.values()))
            self.legend.setText(f"Observed {result_number(min(values.values()), signed=True)} to {result_number(max(values.values()), signed=True)} {units}"
                                f" | Blue {result_number(-limit, signed=True)} / 0.000 / red {result_number(limit, signed=True)} {units}")
        else:
            self.legend.setText("No applicable solver values")
        if self.panel.picked:
            self.inspect(self.panel.picked)

    def pick_row(self, row, _column):
        viewport = self.panel.window.structural_viewport
        key = int(self.values.item(row, 0).text())
        kind, _ = self.metric.currentData()
        (viewport.select_member if kind == "member" else viewport.select_node)(key)

    def inspect(self, target):
        kind, key = target
        records, names = ((self.envelope.members, MEMBER_COMPONENTS) if kind == "member"
                          else (self.envelope.nodes, NODE_COMPONENTS))
        if key in records:
            low, high, ls, hs = records[key]
            self.detail.setPlainText(f"{kind.title()} {key} · {self.envelope.name}\n"
                                     + "\n".join(f"{name}: {result_number(display_value(a, self.units(kind, i)), signed=True)} {self.units(kind, i)} at {result_number(x)} m to {result_number(display_value(b, self.units(kind, i)), signed=True)} {self.units(kind, i)} at {result_number(y)} m"
                                                 for i, (name, a, x, b, y) in enumerate(zip(names, low, ls, high, hs))))

    def remove_markers(self):
        if self.axle_markers is not None:
            self.axle_markers.parent = None
            self.axle_markers = None

    def show_station(self, index):
        if self.envelope is None:
            return
        from vispy.scene.visuals import Markers
        axles = self.envelope.positions[index]
        vp = self.panel.window.structural_viewport
        self.remove_markers()
        if axles:
            self.axle_markers = Markers(parent=vp.view.scene)
            self.axle_markers.set_data(np.asarray([item[3] for item in axles]), size=15,
                                       face_color=(.9,.48,.07,1), edge_width=1)
        self.station_label.setText(f"Front axle {result_number(self.envelope.stations[index])} m · "
                                   + (", ".join(f"{result_number(f/1000)} kN on member {m} at local {result_number(x)} m"
                                               for m,x,f,_ in axles) if axles else "All axles off path"))
        vp.canvas.update()

    def advance(self):
        self.station.setValue((self.station.value()+1) % (self.station.maximum()+1))

    def toggle_playback(self):
        if self.playback.isActive():
            self.playback.stop()
        elif self.envelope is not None:
            self.playback.start()

