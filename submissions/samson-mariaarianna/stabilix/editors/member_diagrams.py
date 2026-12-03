"""Interactive member section diagrams and global joint balance."""
import numpy as np
from PyQt6.QtCore import QSignalBlocker, QTimer
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel,
                             QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from core.analysis_worker import AnalysisKind
from core.dashboard_load_analysis import member_force_profile, member_loads_local
from core.member_joint_balance import joint_balance
from core.vehicle_analysis import VehicleResult, vehicle_position_snapshot
from editors.member_diagram_plot import MemberDiagramPlot
from editors.result_display import (VIEWPORT_RESULT_FONT, VIEWPORT_RESULT_FONT_SIZE, compact_result_font,
                                    display_value, fixed_result_number as result_number, result_vector)
from editors.result_mapping import MEMBER
from rendering.result_palette import action,color,gradient

COMPONENTS = ("N", "Vy", "Vz", "T", "My", "Mz")
UNITS = ("kN", "kN", "kN", "kN\u00b7m", "kN\u00b7m", "kN\u00b7m")
LOAD_AXES = (0, 1, 2, None, 2, 1)


def numbers(values):
    return tuple(result_number(value / 1000, signed=True) for value in values)


def station_rows(profile):
    """Retain both sides at a concentrated-load station."""
    for index, (stations, values) in enumerate(profile):
        for j, (x, row) in enumerate(zip(stations, values)):
            side = ""
            if j == 0:
                side = "Right" if index else "I+"
            elif j == len(stations) - 1:
                side = "Left" if index < len(profile) - 1 else "J-"
            yield float(x), side, row


class MemberDiagramWorkspace:
    def __init__(self, panel):
        from editors.load_assignment import table

        self.panel = panel
        self.record = None
        self.sample = None
        self.solving_sample = False
        self.result = self.snapshot = None
        self.members = {}
        self.owns_overlay = False
        self.bridge_profile_result = None
        self.bridge_profiles = {}
        self.timer = QTimer(panel)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.solve_vehicle_station)

        layout = panel.section("Member diagrams")
        self.page = panel.tabs.widget(panel.tabs.count() - 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.station = QSpinBox()
        self.station.setPrefix("Vehicle sample ")
        self.station.setVisible(False)
        self.station.valueChanged.connect(self.station_changed)
        layout.addWidget(self.station)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        section = self.tab("Member forces")
        pickers = QHBoxLayout()
        pickers.addWidget(QLabel("Member"))
        self.member = QComboBox()
        pickers.addWidget(self.member)
        self.component = QComboBox()
        for label, index, units in MEMBER[:6]:
            if index == 0:
                label = "Axial force (N)"
            self.component.addItem(label, (index, units))
        pickers.addWidget(self.component, 1)
        section.addLayout(pickers)
        self.all_members = QCheckBox("Show this diagram on all members in 3D")
        self.all_members.toggled.connect(self.update_overlay)
        section.addWidget(self.all_members)
        self.scale = QLabel()
        self.scale.setWordWrap(True)
        section.addWidget(self.scale)
        self.plot = MemberDiagramPlot()
        section.addWidget(self.plot)
        self.member_info = QLabel()
        self.member_info.setWordWrap(True)
        section.addWidget(self.member_info)
        headers = tuple(f"{name} ({unit})" for name, unit in zip(COMPONENTS, UNITS))
        detail_tabs = QTabWidget()
        section.addWidget(detail_tabs)
        self.ends = table(("End / node", *headers))
        self.ends.setToolTip("Solved local end actions on the element")
        detail_tabs.addTab(self.ends, "End actions")
        self.peaks = table(("Component", "Minimum", "At x (m)", "Maximum", "At x (m)"))
        detail_tabs.addTab(self.peaks, "Peak values")
        self.stations = table(("x from I (m)", "Cut side", *headers))
        self.stations.setMinimumHeight(170)
        detail_tabs.addTab(self.stations, "Station values")

        joint = self.tab("Joint balance")
        joint_pickers = QHBoxLayout()
        joint_pickers.addWidget(QLabel("Node"))
        self.node = QComboBox()
        joint_pickers.addWidget(self.node, 1)
        joint.addLayout(joint_pickers)
        self.balance_status = QLabel("Select a solved node.")
        self.balance_status.setWordWrap(True)
        joint.addWidget(self.balance_status)
        self.balance_table = table(("Global action", "FX (kN)", "FY (kN)", "FZ (kN)",
                                    "MX (kN\u00b7m)", "MY (kN\u00b7m)", "MZ (kN\u00b7m)"))
        self.balance_table.setMinimumHeight(210)
        joint.addWidget(self.balance_table)
        for view in (self.ends, self.peaks, self.stations, self.balance_table):
            compact_result_font(view, view.horizontalHeader())
            view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            view.horizontalHeader().setStretchLastSection(True)

        self.member.currentIndexChanged.connect(self.member_changed)
        self.node.currentIndexChanged.connect(self.node_changed)
        self.component.currentIndexChanged.connect(self.component_changed)
        panel.tabs.currentChanged.connect(self.tab_changed)

    def tab(self, title):
        body = QWidget()
        layout = QVBoxLayout(body)
        self.tabs.addTab(body, title)
        return layout

    def open(self):
        self.panel.window.load_assignment_dock.show()
        if self.panel.tabs.currentWidget() is self.page:
            self.refresh()
        else:
            self.panel.tabs.setCurrentWidget(self.page)

    def tab_changed(self, index):
        tab = self.panel.tabs.widget(index)
        self.panel.assignment_notice.setVisible(tab is not self.page)
        if tab is self.page:
            self.refresh()
        elif tab is self.panel.envelopes.page and self.panel.envelopes.visible:
            self.owns_overlay = False
        elif self.owns_overlay:
            self.restore_overlay()

    def clear(self):
        self.timer.stop()
        self.record = self.sample = None
        self.station.hide()
        self.clear_values("Calculate a load case or combination to show its member diagrams.")

    def clear_values(self, message):
        if self.owns_overlay:
            self.panel.clear_overlay()
            self.owns_overlay = False
        self.result = self.snapshot = None
        self.members = {}
        self.bridge_profile_result = None
        self.bridge_profiles = {}
        self.status.setText(message)
        self.status.show()
        self.scale.clear()
        self.plot.clear()
        self.member_info.clear()
        for picker in (self.member, self.node):
            with QSignalBlocker(picker):
                picker.clear()
        for table in (self.ends, self.peaks, self.stations, self.balance_table):
            table.setRowCount(0)
        self.balance_status.setText("Select a solved node.")

    def refresh(self):
        record = self.panel.result_sets.get(self.panel.selection.currentData())
        if record is None:
            self.clear()
            return
        result, snapshot, _ = record
        if isinstance(result, VehicleResult):
            self.panel.special.playback.stop()
            if self.record is not result:
                self.record = result
                self.sample = None
                self.clear_values("Select a vehicle sample.")
                with QSignalBlocker(self.station):
                    self.station.setRange(1, len(result.stations))
                    self.station.setValue(self.panel.special.station.value() + 1)
            self.station.show()
            if self.sample != self.station.value() - 1:
                self.timer.start(0)
            else:
                self.panel.special.station.setValue(self.sample)
                self.update_overlay()
        else:
            self.record = result
            self.sample = None
            self.station.hide()
            self.show_result(result, snapshot, self.panel.selection.currentText())

    def station_changed(self):
        self.sample = None
        self.clear_values("Updating the selected vehicle sample.")
        self.timer.start(100)

    def solve_vehicle_station(self):
        if self.panel.tabs.currentWidget() is not self.page:
            return
        record = self.panel.result_sets.get(self.panel.selection.currentData())
        if record is None or not isinstance(record[0], VehicleResult) or record[0] is not self.record:
            return
        result, snapshot, _ = record
        index = self.station.value() - 1
        if self.sample == index:
            return
        runner = self.panel.window.analysis_runner
        if runner.is_busy():
            self.timer.start(100)
            return
        job = vehicle_position_snapshot(snapshot, result.positions[index])
        caption = (f"{self.panel.selection.currentText()} | "
                   f"front axle station {result_number(result.stations[index])} m")
        self.status.setText(f"Solving {caption}...")
        self.solving_sample = True
        self.panel.window.cancel_btn.setEnabled(True)

        def still_current():
            selected = self.panel.result_sets.get(self.panel.selection.currentData())
            return (selected is not None and selected[0] is result
                    and self.station.value() - 1 == index and self.record is result
                    and job.revision == self.panel.window.model.revision)

        def complete(solved):
            self.finish_sample()
            if still_current():
                if not solved.ok or not solved.equilibrium_ok:
                    self.clear_values(solved.message or "Equilibrium check failed for this vehicle sample.")
                else:
                    self.sample = index
                    self.panel.special.station.setValue(index)
                    self.show_result(solved, job, caption)

        def failed(message):
            self.finish_sample()
            if still_current():
                self.clear_values(message)

        runner.run(job, AnalysisKind.STATIC, on_finished=complete, on_error=failed)

    def finish_sample(self):
        self.solving_sample = False
        self.panel.window.cancel_btn.setEnabled(False)

    def show_result(self, result, snapshot, caption):
        if self.result is not result:
            self.result, self.snapshot = result, snapshot
            self.members = {member["id"]: member for member in result.members
                            if np.asarray(result.end_forces.get(member["id"], ())).shape == (12,)
                            and np.all(np.isfinite(result.end_forces[member["id"]]))}
            target = self.panel.picked or (None, None)
            previous_member, previous_node = self.member.currentData(), self.node.currentData()
            self.populate(self.member, self.members, target[1] if target[0] == "member" else previous_member)
            self.populate(self.node, result.index, target[1] if target[0] == "node" else previous_node)
            if target[0] == "node":
                self.tabs.setCurrentIndex(1)
            elif target[0] == "member":
                self.tabs.setCurrentIndex(0)
        self.status.setText(caption)
        self.status.setVisible(self.sample is not None)
        self.draw_member()
        self.draw_balance()
        self.update_overlay()

    @staticmethod
    def populate(picker, ids, target):
        with QSignalBlocker(picker):
            picker.clear()
            for key in sorted(ids):
                picker.addItem(str(key), key)
            picker.setCurrentIndex(0 if target is None else picker.findData(target))

    def pick(self, target):
        kind, key = target
        picker = self.member if kind == "member" else self.node
        with QSignalBlocker(picker):
            picker.setCurrentIndex(picker.findData(key))
        self.tabs.setCurrentIndex(0 if kind == "member" else 1)
        if kind == "member":
            self.draw_member()
            if self.owns_overlay:
                self.draw_overlay_caption()
        else:
            self.draw_balance()

    def member_changed(self):
        if self.member.currentData() is not None:
            self.panel.window.structural_viewport.select_member(self.member.currentData())

    def node_changed(self):
        if self.node.currentData() is not None:
            self.panel.window.structural_viewport.select_node(self.node.currentData())

    def component_changed(self):
        self.draw_member()
        self.update_overlay()

    def draw_member(self):
        from editors.load_assignment import fill

        key = self.member.currentData()
        if self.result is None:
            return
        if key not in self.members:
            self.plot.clear()
            self.member_info.setText("Select a member with solved end actions.")
            for table in (self.ends, self.peaks, self.stations):
                table.setRowCount(0)
            return
        m = self.members[key]
        component, units = self.component.currentData()
        length = m["L"]
        profile = member_force_profile(self.snapshot, self.result, key, member=m, subdivisions=32)
        rows = list(station_rows(profile))
        data = np.asarray([row for _, _, row in rows])
        self.plot.set_diagram(
            key, length, [(stations, display_value(values[:, component], units))
                          for stations, values in profile],
            units, self.component.currentText(), self.applied_loads(m, component),
            local_axes=m["R"], load_axis=LOAD_AXES[component],
        )
        axes = " | ".join(f"{axis} {result_vector(vector, formatter=result_number)}"
                          for axis, vector in zip("XYZ", m["R"]))
        self.member_info.setText(
            f"I end at node {m['ni']} | J end at node {m['nj']} | L = {result_number(length)} m\n"
            f"Local axes in global coordinates\n{axes}\n"
            "Positive N is tension. Cut signs follow the local axes on the +X face. "
            "I+ and J\u2212 are inside the span. Point-load jumps have left and right values."
        )
        end = self.result.end_forces[key].reshape(2, 6)
        fill(self.ends, ((f"{side} / {m[node]}", *numbers(vector))
                         for side, node, vector in zip(("I", "J"), ("ni", "nj"), end)))
        fill(self.stations, ((result_number(x), side, *numbers(row)) for x, side, row in rows))
        peaks = []
        for i, name in enumerate(COMPONENTS):
            low, high = data[:, i].argmin(), data[:, i].argmax()
            at = lambda j: " ".join(filter(None, (result_number(rows[j][0]), rows[j][1])))
            peaks.append((f"{name} ({UNITS[i]})", result_number(data[low, i] / 1000, signed=True), at(low),
                          result_number(data[high, i] / 1000, signed=True), at(high)))
        fill(self.peaks, peaks)

    def applied_loads(self, member, component):
        uniform, points = member_loads_local(self.snapshot, member)
        axis = LOAD_AXES[component]
        loads = []
        if np.any(uniform):
            components = result_vector(uniform, force=True, formatter=result_number)
            loads.append((f"Line load local {components} kN/m", 0., member["L"],
                          uniform[axis] if axis is not None else 0.))
        for x, vector in sorted(points.items()):
            if np.any(vector):
                components = result_vector(vector, force=True, formatter=result_number)
                loads.append((f"Point at {result_number(x)} m local {components} kN",
                              x, x, vector[axis] if axis is not None else 0.))
        strain = getattr(self.snapshot, "thermal_strains", {}).get(member["id"])
        if strain:
            loads.append((f"Uniform thermal strain {result_number(strain * 1e6, signed=True)} \u00b5m/m",
                          0., member["L"], 0.))
        return loads

    def draw_balance(self):
        from editors.load_assignment import fill

        key = self.node.currentData()
        if self.result is None:
            return
        if key is None:
            self.balance_status.setText("Select a node included in the solve.")
            self.balance_table.setRowCount(0)
            return
        try:
            data = joint_balance(self.snapshot, self.result, key)
        except ValueError as error:
            self.balance_status.setText(str(error))
            self.balance_table.setRowCount(0)
            return
        location = result_vector(self.snapshot.nodes[key].coords(), formatter=result_number)
        state = "within tolerance" if data.balanced else "outside tolerance"
        affected = np.asarray(("FX", "FY", "FZ", "MX", "MY", "MZ"))[np.abs(data.residual) > data.tolerance]
        if affected.size:
            state += " for " + ", ".join(affected)
        self.balance_status.setText(
            f"Node {key} at {location} m global. Equilibrium {state}. "
            "Residual = direct external load + member actions on the joint + support reaction."
        )
        rows = [("Direct external load", *numbers(data.applied))]
        rows.extend((f"Member {row.member_id} {row.end}", *numbers(row.global_action))
                    for row in data.member_actions)
        rows += [("Member-action total", *numbers(data.member_total)),
                 ("Support reaction", *numbers(data.reaction)), ("Residual", *numbers(data.residual)),
                 ("Absolute tolerance", *numbers(data.tolerance))]
        fill(self.balance_table, rows)
        for row, values in ((len(rows) - 2, data.residual), (len(rows) - 1, data.tolerance)):
            for column, (value, units) in enumerate(zip(values, UNITS), 1):
                self.balance_table.item(row, column).setToolTip(f"{value / 1000:+.3e} {units}")

    def restore_overlay(self):
        self.owns_overlay = False
        panel = self.panel
        panel.clear_overlay()
        if panel.result is not None:
            panel.draw_results()
        elif panel.special.envelope is not None:
            panel.special.draw_envelope()

    def update_overlay(self):
        if self.panel.tabs.currentWidget() is not self.page:
            return
        if not self.all_members.isChecked() or self.result is None:
            self.scale.clear()
            if self.owns_overlay:
                self.restore_overlay()
            return
        if self.bridge_profile_result is not self.result:
            if self.panel.profile_result is self.result:
                self.bridge_profiles = self.panel.force_profiles
            else:
                self.bridge_profiles = {
                    key: member_force_profile(self.snapshot, self.result, key, member=member, subdivisions=8)
                    for key, member in self.members.items()
                }
            self.bridge_profile_result = self.result
        from vispy.scene.visuals import Line

        panel = self.panel
        vp = panel.window.structural_viewport
        panel.clear_overlay(showing_loads=True)
        panel.label_rows = []
        vp.set_reactions(False)
        vp.set_deformation(False)
        vp.set_force_diagram(False)
        self.owns_overlay = True
        component, units = self.component.currentData()
        peak = max((np.abs(values[:, component]).max() for profile in self.bridge_profiles.values()
                    for _, values in profile), default=0.)
        scale = result_number(display_value(peak, units))
        count = len(self.bridge_profiles)
        self.scale.setText(f"{count} members | dark ?{scale} / 0.000 / {color(action(component))} +{scale} {units}" if peak
                           else f"{count} members | 0.000 {units}")
        if not peak:
            self.draw_overlay_caption()
            vp.canvas.update()
            return
        coords = np.asarray([node.coords() for node in self.snapshot.nodes.values()])
        offset = .055 * np.linalg.norm(np.ptp(coords, axis=0)) / peak
        segments, color_values = [], []
        for key, profile in self.bridge_profiles.items():
            member = self.members[key]
            start = np.array(self.snapshot.nodes[member["ni"]].coords())
            vector = np.array(self.snapshot.nodes[member["nj"]].coords()) - start
            normal = member["R"][2 if component in (2, 4) else 1]
            previous = None
            for stations, values in profile:
                f = values[:, component]
                base = start + stations[:, None] * vector / member["L"]
                trace = base + f[:, None] * normal * offset
                if previous is None:
                    segments.extend((base[0], trace[0]))
                    color_values.extend((0., f[0]))
                else:
                    segments.extend((previous[0], trace[0]))
                    color_values.extend((previous[1], f[0]))
                segments.extend(np.stack((trace[:-1], trace[1:]), axis=1).reshape(-1, 3))
                color_values.extend(np.stack((f[:-1], f[1:]), axis=1).ravel())
                previous = (trace[-1], f[-1])
            segments.extend((trace[-1], base[-1]))
            color_values.extend((f[-1], 0.))
        panel.result_geometry = Line(pos=np.asarray(segments), connect="segments",
                                     color=gradient(color_values,peak,action(component)), width=1.25, parent=vp.view.scene)
        self.draw_overlay_caption()
        vp.canvas.update()

    def draw_overlay_caption(self):
        """Label the inspected range while keeping the full bridge readable."""
        from vispy.scene.visuals import Text

        panel = self.panel
        if panel.contour is not None:
            panel.contour.parent = None
            panel.contour = None
        key = self.member.currentData()
        if key not in self.bridge_profiles:
            return
        component, units = self.component.currentData()
        data = np.concatenate([values[:, component] for _, values in self.bridge_profiles[key]])
        lo, hi = display_value(np.array([data.min(), data.max()]), units)
        caption = result_number(lo, signed=True)
        if result_number(hi, signed=True) != caption:
            caption += f" to {result_number(hi, signed=True)}"
        caption += f" {units}"
        member = self.members[key]
        midpoint = np.mean([self.snapshot.nodes[member[end]].coords() for end in ("ni", "nj")], axis=0)
        vp = panel.window.structural_viewport
        panel.contour = Text(caption, pos=midpoint, face=VIEWPORT_RESULT_FONT,
                             font_size=VIEWPORT_RESULT_FONT_SIZE, anchor_y="bottom",
                             color=color(action(component)), parent=vp.view.scene)
