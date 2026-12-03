"""Environmental load studies hosted by the Load Assignment dock."""
from collections import defaultdict
from csv import writer

import numpy as np

from rendering.result_palette import color
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QInputDialog,
                             QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QTextBrowser,
                             QVBoxLayout, QWidget)

from core.dashboard_load_analysis import geometry_snapshot, restore_loads, serialize_loads
from core.structural_model import StructuralModel
from core.environmental_loads import (REFERENCES, UNVERIFIED, deck_sdl_seismic_mass, model_signature, scalar,
                                      seismic_actions, seismic_mass_signature, wind_actions)
from editors.result_display import compact_result_font, result_number


COMMON = (
    ("case", "Result case name"), ("reference", "Bridge standard, edition and clause / study"),
    ("basis", "Applicability, site data, assumptions and exclusions"),
    ("direction", "Force direction from global +X towards +Y (degrees)"),
)
WIND = (
    ("basic_speed", "Basic design wind speed (m/s)"),
    ("speed", "Adopted site wind speed (m/s)"), ("density", "Air density (kg/m³)"),
    ("kd", "NSCP directionality Kd (leave blank for bridge-input method)"),
    ("kzt", "NSCP topographic factor Kzt"),
    ("gust", "Documented pressure multiplier"),
    ("exposure", "Adopted exposure category / terrain classification"),
    ("height_datum", "Global Z wind datum (m), optional for automatic NSCP Kz"),
    ("terrain", "Terrain, topographic factors and site-speed derivation"),
    ("enclosure", "Enclosure and external/internal coefficients, or applicability basis"),
)
SEISMIC = (
    ("period", "Adopted period (s)"), ("period_basis", "Period method and source"),
    ("coefficient", "Adopted dimensionless base-shear coefficient"),
    ("classification", "Structural system, resisting elements and system coefficients"),
    ("hazard", "Hazard, site class, spectrum and coefficient derivation"),
    ("offset", "Signed eccentricity to left of force direction (m)"),
)


def write_spectrum_response(csv, response, revision, extreme_basis=""):
    csv.writerow(())
    csv.writerow(("Model revision", revision))
    csv.writerow(("Modal basis", "Consistent member mass plus active generated deck permanent mass. Elastic X/Y, 5% damping and CQC."))
    csv.writerow(("Response scope", "Component peaks are unsigned and nonconcurrent. X and Y excitations are separate."))
    ratios = np.divide(response.modal_mass.sum(axis=0), response.directional_mass,
                       out=np.zeros(2), where=response.directional_mass > 0)
    csv.writerow(("Captured X fraction", ratios[0], "Captured Y fraction", ratios[1]))
    csv.writerow(("Mode", "Period (s)", "Spectral acceleration (g)", "Effective X mass (kg)", "Effective Y mass (kg)"))
    csv.writerows((i, period, sa, *mass) for i, (period, sa, mass) in enumerate(
        zip(response.periods, response.acceleration_g, response.modal_mass), 1))
    csv.writerow(())
    csv.writerow(("Total base reaction component", "Excitation X (kN)", "Excitation Y (kN)"))
    csv.writerows((axis, *values/1000) for axis, values in zip(("FX", "FY", "FZ"), response.base_reactions))
    csv.writerow(())
    csv.writerow(("Joint", "Translation component", "Excitation X (m)", "Excitation Y (m)"))
    csv.writerows((node, axis, *values) for node, translations in zip(response.nodes, response.translations)
                  for axis, values in zip(("UX", "UY", "UZ"), translations))
    csv.writerow(())
    csv.writerow(("Member", "End", "Local action", "Unit", "Excitation X", "Excitation Y"))
    csv.writerows((mid, "i" if idx < 6 else "j", ("FX", "FY", "FZ", "MX", "MY", "MZ")[idx % 6],
                   "kN" if idx % 6 < 3 else "kN·m", *values/1000)
                  for mid, actions in zip(response.member_ids, response.end_actions)
                  for idx, values in enumerate(actions))
    extreme = response.extreme_event
    if extreme is not None:
        csv.writerow(())
        csv.writerow(("DPWH Extreme Event I", extreme_basis))
        csv.writerow(("Earthquake envelope", "max(X + 0.30Y, 0.30X + Y) applied with both signs to the signed gravity response."))
        csv.writerow(("Entity", "End", "Component", "Unit", "Lower", "Upper", "Primary earthquake axis"))
        csv.writerows(("Base", "", axis, "kN", lo/1000, hi/1000, "X" if x_primary else "Y")
                      for axis, (lo, hi, x_primary) in zip(("FX", "FY", "FZ"), extreme.base_reactions))
        csv.writerows((node, "", axis, "m", lo, hi, "X" if x_primary else "Y")
                      for node, translations in zip(response.nodes, extreme.translations)
                      for axis, (lo, hi, x_primary) in zip(("UX", "UY", "UZ"), translations))
        csv.writerows((mid, "i" if idx < 6 else "j", ("FX", "FY", "FZ", "MX", "MY", "MZ")[idx % 6],
                       "kN" if idx % 6 < 3 else "kN·m", lo/1000, hi/1000, "X" if x_primary else "Y")
                      for mid, actions in zip(response.member_ids, extreme.end_actions)
                      for idx, (lo, hi, x_primary) in enumerate(actions))


class EnvironmentalLoads:
    def __init__(self, panel, kind):
        from editors.load_assignment import buttons, table
        self.panel, self.kind = panel, kind
        self.preview = None
        self.records = {}
        layout = panel.section("Wind Load" if kind == "WIND" else "Seismic Load")
        self.page = panel.tabs.widget(panel.tabs.count() - 1)
        self.page.setMinimumWidth(0)
        notice = QLabel(UNVERIFIED + "\n" + REFERENCES[kind]
                       + "\nProject-input study only. Enter the adopted bridge-specific method and inputs.")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.field_labels = dict(COMMON + (WIND if kind == "WIND" else SEISMIC))
        self.fields = {}
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        fields = QWidget()
        scroll.setWidget(fields)
        layout.addWidget(scroll, 2)
        form = QFormLayout(fields)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for key, label in self.field_labels.items():
            widget = QLineEdit()
            form.addRow(label, widget)
            self.fields[key] = widget
        self.set_project_defaults()
        self.members = QPlainTextEdit()
        self.members.setMaximumHeight(48)
        self.members.setPlaceholderText(
            "Member ID, breadth m, effective-area factor, signed net coefficient. Add Kz for NSCP if the wind datum is blank."
            if kind == "WIND" else "Additional permanent mass: Node ID, kg; one entry per line. Blank means none."
        )
        layout.addWidget(self.members)
        self.pattern = None
        self.include_wearing_course = None
        if kind == "SEISMIC":
            self.include_wearing_course = QCheckBox("Include generated deck slab, wearing course and rail mass")
            layout.addWidget(self.include_wearing_course)
            self.pattern = QPlainTextEdit()
            self.pattern.setMaximumHeight(44)
            self.pattern.setPlaceholderText("Distribution: Node ID, factor. Blank uses mass proportional.")
            layout.addWidget(self.pattern)
            buttons(layout, (("Estimate first elastic period", self.estimate_period),
                             ("DPWH Level 1 Spectrum", lambda: self.open_bsds_spectrum(1)),
                             ("DPWH Level 2 Spectrum", lambda: self.open_bsds_spectrum(2))))
        buttons(layout, ((f"CALCULATE {kind} LOADS", self.calculate),
                         ("APPLY TO STRUCTURAL MODEL", self.apply),
                         ("CALCULATE STRUCTURAL EFFECTS", self.solve)))
        buttons(layout, (("Reopen applied inputs", self.reopen),))
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = table(("Member", "Area (m²)", "Pressure (kPa)", "Force (kN)", "Line load (kN/m)")
                           if kind == "WIND" else ("Node", "Mass (kg)", "Force (kN)", "Moment Z (kN·m)"))
        layout.addWidget(self.table)
        self.table.cellClicked.connect(self.pick_row)
        self.report = QTextBrowser()
        layout.addWidget(self.report)
        compact_result_font(self.table, self.table.horizontalHeader(), self.report)
        self.fields["case"].editingFinished.connect(self.review_saved)

    def set_project_defaults(self):
        self.fields["case"].setText(self.kind)
        self.fields["reference"].setPlaceholderText("Enter the instructor-approved standard and clause.")
        self.fields["basis"].setPlaceholderText("Enter the project site and justify the selected procedure.")
        if self.kind == "SEISMIC":
            project = self.panel.window.model.project_metadata
            ground = project.get("seismic_ground_type")
            if ground:
                self.fields["hazard"].setPlaceholderText(
                    f"Project assumption: {ground}. Enter the adopted spectrum and coefficient derivation."
                )

    @staticmethod
    def rows(text, columns):
        result = []
        for line in text.splitlines():
            if line.strip():
                row = [value.strip() for value in line.split(",")]
                if len(row) != columns:
                    raise ValueError(f"Each data row must have {columns} comma-separated fields.")
                result.append((int(row[0]), *row[1:]))
        if len({row[0] for row in result}) != len(result):
            raise ValueError("Each member or node ID may appear only once per input table.")
        return result

    def inputs(self):
        values = {key: widget.text().strip() for key, widget in self.fields.items()}
        if self.include_wearing_course is not None:
            values["include_wearing_course"] = self.include_wearing_course.isChecked()
        return values

    def calculate(self):
        from editors.load_assignment import fill
        self.preview = None
        self.records = {}
        self.table.setRowCount(0)
        self.report.clear()
        inputs = self.inputs()
        nscp = self.kind == "WIND" and bool(inputs["kd"] or inputs["kzt"])
        optional = ({"speed", "density"} if nscp else {"kd", "kzt"}) if self.kind == "WIND" else set()
        optional.add("height_datum")
        required = [label for key, label in self.field_labels.items() if key not in optional and not inputs[key]]
        if required:
            self.status.setText("Complete " + ", ".join(required))
            return False
        model = self.panel.system.model
        try:
            if self.kind == "WIND":
                automatic_kz = nscp and bool(inputs["height_datum"])
                if inputs["height_datum"] and not nscp:
                    raise ValueError("Automatic NSCP Kz also requires Kd and Kzt.")
                q, direction, rows = wind_actions(model, inputs, self.rows(
                    self.members.toPlainText(), 5 if nscp and not automatic_kz else 4))
                pressure_basis = ("NSCP Eq. 207D.3-1 and ASCE 7-02 Eq. 6-15 share the SI velocity-pressure "
                                  "form qz = 0.613 Kz Kzt Kd V² (Pa). Confirm the adopted bridge procedure, "
                                  "minimum wind load and aerodynamic effects separately."
                                  if nscp else "Mechanical conversion: q = 0.5 × air density × adopted site speed².")
                steps = [
                    pressure_basis,
                    "NSCP: p = qz * G * Cf. Bridge-input method: p = q * multiplier * net coefficient.",
                    "Effective area = projected member length normal to force × breadth × effective-area factor.",
                    "Force = p × effective area. Uniform line load = force / actual member length.",
                    f"Reference velocity pressure (Kz = 1 for NSCP): {result_number(q / 1000)} kPa.",
                    f"Signed total force along adopted direction: {result_number(sum(row[3] for row in rows) / 1000)} kN.",
                    "Member centrelines carry the uniform load. Separately verified eccentric wind loads belong in a distinct case.",
                ]
                if automatic_kz:
                    steps.insert(1, "Kz uses the NSCP terrain constants and each member's midpoint height above "
                                 "the entered global Z datum, with the 4.57 m minimum height.")
            else:
                extra = dict(self.rows(self.members.toPlainText(), 2))
                wearing = (deck_sdl_seismic_mass(self.panel.system)
                           if inputs["include_wearing_course"] else {})
                self.wearing_mass_signature = seismic_mass_signature(wearing)
                added = {node: scalar(extra.get(node, 0), "additional permanent mass", nonnegative=True) + wearing.get(node, 0)
                         for node in extra.keys() | wearing.keys()}
                pattern = dict(self.rows(self.pattern.toPlainText(), 2))
                mass, weight, period, shear, direction, rows = seismic_actions(model, inputs, added, pattern)
                levels = defaultdict(float)
                for node, _, force, _ in rows:
                    levels[round(model.nodes[node].coords()[2], 3)] += force
                steps = [
                    "Member mass = density × section area × length. Half is lumped at each end.",
                    "W = g × (model member mass + entered additional permanent mass).",
                    "V = adopted coefficient × W. Fi = V × mi × si / sum(mi × si).",
                    "The coefficient is supplied by the project. The period is recorded with its source.",
                    "Moment Z = −signed transverse offset × Fi. Run both signs and directions as separate cases where required.",
                    f"Generated deck SDL mass included: {result_number(sum(wearing.values()))} kg.",
                    "Enter other permanent mass only once. Distribution below uses actual bridge elevations.",
                    f"Model member mass: {result_number(mass)} kg. Added permanent mass: {result_number(sum(map(float, extra.values())))} kg.",
                    f"Weight: {result_number(weight / 1000)} kN. Adopted period: {result_number(period)} s. Base shear: {result_number(shear / 1000)} kN.",
                    f"Total torsion: {result_number(sum(row[3] for row in rows) / 1000)} kN·m.",
                    "The additional mass table must exclude member mass and duplicate components. "
                    "Only entered permanent mass contributes. This calculation has no dynamic or modal combination step.",
                ]
                steps.extend(f"Elevation {result_number(z)} m: {result_number(force / 1000)} kN"
                             for z, force in sorted(levels.items()))
        except (ValueError, OverflowError) as error:
            self.status.setText(str(error))
            return False
        display_rows = [(row[0], row[1], *(value / 1000 for value in row[2:])) for row in rows]
        headings = ("Member | area (m^2) | pressure (kPa) | force (kN) | line load (kN/m)"
                    if self.kind == "WIND" else "Node | mass (kg) | force (kN) | moment Z (kN*m)")
        text = "\n".join([UNVERIFIED, REFERENCES[self.kind], "",
                         *(f"{label}: {inputs[key]}" for key, label in self.field_labels.items()),
                         "", *steps, "", "Input rows:", self.members.toPlainText(),
                         *((self.pattern.toPlainText(),) if self.pattern else ()),
                         "", headings, *(str(row[0]) + " | " + " | ".join(
                             result_number(v, signed=True) for v in row[1:]) for row in display_rows)])
        self.calculated_rows = (self.members.toPlainText(), self.pattern.toPlainText() if self.pattern else "")
        self.preview = (inputs, model_signature(model), direction, rows, text)
        self.records = {row[0]: row for row in rows}
        fill(self.table, ((row[0], *(result_number(v, signed=True) for v in row[1:])) for row in display_rows))
        self.report.setPlainText(text)
        self.status.setText("Project-input calculation complete. Review before applying.")
        self.draw_preview(model, direction, rows)
        return True

    def draw_preview(self, model, direction, rows):
        from vispy.scene.visuals import Line
        panel = self.panel
        panel.clear_result("Showing generated loads. Solve the applied case to see structural effects.")
        panel.window._mark_outdated()
        vp = panel.window.structural_viewport
        vp.set_load_overlay_visible(True)
        is_wind = self.kind == "WIND"
        forces = [row[3 if is_wind else 2] for row in rows]
        peak = max(map(abs, forces))
        if not peak:
            return
        bounds = np.asarray([node.coords() for node in model.nodes.values()])
        scale = .07 * np.linalg.norm(np.ptp(bounds, axis=0)) / peak
        side = np.array((-direction[1], direction[0], 0.))
        segments = []
        for row, value in zip(rows, forces):
            if not value:
                continue
            member = model.members[row[0]] if is_wind else None
            origin = (np.mean([model.nodes[nid].coords() for nid in (member.node_i, member.node_j)], axis=0)
                      if member else np.asarray(model.nodes[row[0]].coords()))
            delta = direction * (value * scale)
            end = origin + delta
            wing = side * (abs(value) * scale * .1)
            segments.extend((origin, end, end, end - .25*delta + wing, end, end - .25*delta - wing))
        panel.transfer_outline = Line(pos=np.asarray(segments), connect="segments",
                                      color=color("distributed" if self.kind=="WIND" else "point"), width=2, parent=vp.view.scene)
        vp.canvas.update()

    def apply(self):
        panel = self.panel
        if self.preview is None or self.inputs() != self.preview[0]:
            self.status.setText("Calculate the current input values first.")
            return None
        inputs, signature, vector, rows, report = self.preview
        if signature != model_signature(panel.system.model):
            self.status.setText("The model changed. Calculate the environmental loads again.")
            return None
        if (self.members.toPlainText(), self.pattern.toPlainText() if self.pattern else "") != self.calculated_rows:
            self.status.setText("The input rows changed. Calculate again.")
            return None
        model = panel.system.model
        copy = StructuralModel.from_dict(model.to_dict())
        scratch = restore_loads(copy, serialize_loads(panel.system))
        try:
            mass_signature = None
            if inputs.get("include_wearing_course"):
                mass_signature = seismic_mass_signature(deck_sdl_seismic_mass(scratch))
                if mass_signature != self.wearing_mass_signature:
                    raise ValueError("The deck SDL mass changed. Calculate the seismic loads again.")
            key = inputs["case"].strip().upper().replace(" ", "_")
            case = scratch.cases.get(key)
            if case is None:
                case = scratch.add_case(inputs["case"], self.kind)
            prior = [load for load in scratch.assignments if load.case_id == case.id]
            if (case.category != self.kind or case.self_weight
                    or any(load.meta.get("environmental_kind") != self.kind for load in prior)
                    or any(record["case_id"] == case.id for record in scratch.thermal)):
                raise ValueError("Choose a dedicated environmental case without other assignments.")
            scratch.assignments = [load for load in scratch.assignments if load.case_id != case.id]
            case.description = report
            case.active = True
            for index, row in enumerate(rows):
                force = row[4 if self.kind == "WIND" else 2]
                meta = {"environmental_kind": self.kind, "model_signature": signature,
                        "calculated_row": list(row)}
                if mass_signature is not None:
                    meta["wearing_mass_signature"] = mass_signature
                if index == 0:
                    meta["configuration"] = [inputs, *self.calculated_rows]
                scratch.add_assignment(case.id, "member_uniform" if self.kind == "WIND" else "nodal",
                                       f"{self.kind} {row[0]}", inputs["reference"], force / 1000,
                                       "kN/m" if self.kind == "WIND" else "kN", vector, target=row[0], meta=meta, origin="environmental")
                if self.kind == "SEISMIC" and row[3]:
                    scratch.add_assignment(case.id, "nodal_moment", f"{self.kind} torsion {row[0]}",
                                           inputs["reference"], row[3] / 1000, "kN*m", (0, 0, 1), target=row[0], meta=meta, origin="environmental")
        except ValueError as error:
            self.status.setText(str(error))
            return None
        scratch.model = model
        panel.system = scratch
        panel.edited()
        self.status.setText(f"Applied {case.name}. This is a project-input load study.")
        return case.id

    def solve(self):
        from editors.load_assignment import choice_index
        key = self.apply()
        if key:
            self.panel.selection.setCurrentIndex(choice_index(self.panel.selection, ("case", key)))
            self.panel.calculate.click()

    def reset(self):
        self.preview = None
        self.records = {}
        self.table.setRowCount(0)
        self.report.clear()
        self.status.clear()
        for field in self.fields.values():
            field.clear()
        self.members.clear()
        if self.pattern is not None:
            self.pattern.clear()
            self.include_wearing_course.setChecked(False)
        self.set_project_defaults()

    def open_bsds_spectrum(self, level):
        from core.bsds_spectrum import LEVEL_TWO_SOURCE, PARAMETERS, SOURCE, level_one_spectrum, level_two_spectrum
        from editors.load_assignment import fill, table

        project = self.panel.window.model.project_metadata
        dialog = QDialog(self.page)
        dialog.setWindowTitle(f"DPWH BSDS Level {level} Spectrum")
        dialog.resize(720, 570)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        layout.addLayout(form)
        ground = QComboBox()
        ground.addItems(tuple(PARAMETERS))
        assumption = project.get("seismic_ground_type", "")
        for name in reversed(PARAMETERS):
            if f"Type {name} (" in assumption:
                ground.setCurrentText(name)
                break
        s1 = QLineEdit()
        s1.setPlaceholderText("Blank uses c_z = 1.00" if level == 1 else "Enter mapped rock S1")
        pga, ss, hazard_source = QLineEdit(), QLineEdit(), QLineEdit()
        hazard_source.setPlaceholderText("DPWH contour or approved hazard study")
        damping = QLineEdit("5")
        extra = QLineEdit(self.fields["period"].text())
        extra.setPlaceholderText("Optional comma-separated periods")
        form.addRow("Ground type", ground)
        if level == 2:
            form.addRow("Mapped PGA (g)", pga)
            form.addRow("Mapped Ss at 0.2 s (g)", ss)
        form.addRow("Level 2 S1 (g)", s1)
        if level == 1:
            form.addRow("Damping (%)", damping)
        else:
            form.addRow("Hazard input source", hazard_source)
        form.addRow("Additional periods (s)", extra)
        modes = QLineEdit("600" if project.get("deck_use") else "120")
        event_pattern = QComboBox()
        event_pattern.addItems(("Spectral response only", "Extreme Event I · permanent actions",
                                "Extreme Event I · permanent and 0.5 road UDL"))
        if level == 2:
            form.addRow("Number of modes", modes)
            form.addRow("Response pattern", event_pattern)
            if project.get("deck_use"):
                event_pattern.setCurrentIndex(2)
        meaning = QLabel()
        meaning.setWordWrap(True)
        layout.addWidget(meaning)
        note = QLabel(
            "The spectrum preview does not apply forces. "
            "Type III uses the printed 0.34 g short-period floor before the modifiers. "
            "The table steps down to 0.306 g at 0.34 s. Confirm this reading before design use."
            if level == 1 else
            "The spectrum uses 5% damping. Enter site-specific DPWH rock hazard inputs. "
            "NSCP 2015 §208 provides seismic background. Modal analysis must use the adopted bridge spectrum."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        headers = (("Period T (s)", "Standard S0 (g)", "Adjusted S (g)") if level == 1 else
                   ("Period T (s)", "Elastic Csm (g)"))
        view = table(headers)
        layout.addWidget(view, 1)
        export = QPushButton("Export spectrum CSV")
        layout.addWidget(export)
        rows = []
        window = self.panel.window
        response = None
        response_revision = None
        modal_status = QLabel()
        modal_status.setWordWrap(True)
        run_response = QPushButton("Run X/Y modal response")
        if level == 2:
            layout.addWidget(run_response)
            layout.addWidget(modal_status)

        def refresh():
            nonlocal response
            response = None
            export.setText("Export spectrum CSV")
            run_response.setEnabled(False)
            modal_status.clear()
            rows.clear()
            name = ground.currentText()
            try:
                inputs = [float(x.strip()) for x in extra.text().split(",") if x.strip()]
                mapped = float(s1.text()) if s1.text().strip() else None
                periods = {0., .05, .10, .20, .5, 1., 2., 3., 4., 5., 10., *inputs}
                if level == 1:
                    start, end, *_ = PARAMETERS[name]
                    periods.update((start-.001, start, end))
                    zone, factor, data = level_one_spectrum(name, sorted(periods), mapped, float(damping.text())/100)
                    zone_basis = "Upper zone bound. Mapped S1 pending" if mapped is None else f"Entered Level 2 S1 = {mapped:g} g"
                    basis = f"{zone_basis}. c_z = {zone:.2f}, c_D = {factor:.4f}. {SOURCE}"
                else:
                    rock_pga, rock_ss = (float(field.text()) if field.text().strip() else None for field in (pga, ss))
                    spectrum = level_two_spectrum(name, rock_pga, rock_ss, mapped)
                    periods.update((spectrum.t_0, spectrum.t_s))
                    data = [(t, spectrum.acceleration(t)) for t in sorted(periods)]
                    cited_hazard = hazard_source.text().strip() or "Hazard source pending"
                    basis = (f"Rock PGA = {rock_pga:g} g, Ss = {rock_ss:g} g, S1 = {mapped:g} g. {cited_hazard}. "
                             f"Fpga = {spectrum.fpga:.4g}, Fa = {spectrum.fa:.4g}, Fv = {spectrum.fv:.4g}. "
                             f"As = {spectrum.a_s:.4g} g, SDS = {spectrum.s_ds:.4g} g, SD1 = {spectrum.s_d1:.4g} g. "
                             f"T0 = {spectrum.t_0:.4g} s, Ts = {spectrum.t_s:.4g} s. {LEVEL_TWO_SOURCE}")
            except ValueError as error:
                fill(view, ())
                meaning.setText(str(error))
                export.setEnabled(False)
                return
            rows.extend(data)
            fill(view, ((f"{t:g}", *(f"{value:.6f}" for value in values)) for t, *values in rows))
            ground_basis = project.get("seismic_ground_type_basis", "") if f"Type {name} (" in assumption else ""
            meaning.setText(f"{project.get('design_site', 'Project site unspecified')} · {basis}. "
                            f"{ground_basis}")
            export.setEnabled(True)
            run_response.setEnabled(level == 2)

        def start_response():
            from core.analysis_worker import AnalysisKind

            nonlocal response, response_revision
            runner = window.analysis_runner
            if runner.is_busy():
                modal_status.setText("An analysis is already running.")
                return
            try:
                count = int(modes.text())
                if not 1 <= count <= 600:
                    raise ValueError("Request between 1 and 600 modes.")
                if not hazard_source.text().strip():
                    raise ValueError("Record the source of the mapped hazard values before solving.")
                snapshot = geometry_snapshot(window.model)
                snapshot.response_spectrum = level_two_spectrum(
                    ground.currentText(), float(pga.text()), float(ss.text()), float(s1.text()))
                snapshot.spectrum_lumped_masses = deck_sdl_seismic_mass(self.panel.system)
                if event_pattern.currentIndex():
                    from core.bridge_combinations import extreme_event_gravity

                    snapshot.extreme_event_gravity = extreme_event_gravity(
                        self.panel.system, include_road_udl=event_pattern.currentIndex() == 2)
            except ValueError as error:
                modal_status.setText(str(error))
                return
            response = None
            controls = (ground, s1, pga, ss, hazard_source, extra, modes, event_pattern, run_response, export)
            for widget in controls:
                widget.setEnabled(False)
            modal_status.setText("Solving elastic modes and combining directional peaks by CQC.")

            def finish(result=None, error=None):
                nonlocal response, response_revision
                for widget in controls:
                    widget.setEnabled(True)
                if snapshot.revision != window.model.revision:
                    modal_status.setText("The project changed during the run. Recalculate.")
                    return
                if error:
                    modal_status.setText(error)
                    return
                response, response_revision = result, snapshot.revision
                captured = np.divide(result.modal_mass.sum(axis=0), result.directional_mass,
                                     out=np.zeros(2), where=result.directional_mass > 0)
                modal_status.setText(
                    f"{len(result.periods)} modes · effective mass X {captured[0]:.1%}, Y {captured[1]:.1%}. "
                    f"CQC base shear under X: {result.base_reactions[0, 0]/1000:,.2f} kN; "
                    f"under Y: {result.base_reactions[1, 1]/1000:,.2f} kN. "
                    "Verify modal coverage, mass inventory and bearing assumptions."
                )
                export.setText("Export spectrum and modal response CSV")

            runner.run(snapshot, AnalysisKind.SPECTRUM, n_modes=count, on_finished=finish,
                       on_error=lambda message: finish(error=message))

        def save():
            if response is not None and response_revision != window.model.revision:
                refresh()
                modal_status.setText("The project changed. Recalculate the modal response before exporting it.")
                return
            path, _ = QFileDialog.getSaveFileName(dialog, f"Save Level {level} spectrum",
                                                 f"BSDS-Level-{level}.csv", "CSV files (*.csv)")
            if not path:
                return
            try:
                with open(path, "w", encoding="utf-8-sig", newline="") as output:
                    csv = writer(output)
                    csv.writerow(("Calculation basis", meaning.text()))
                    csv.writerow(("Ground type", ground.currentText()))
                    csv.writerow(("Damping (%)", damping.text() if level == 1 else "5"))
                    csv.writerow(("Scope and assumptions", note.text()))
                    csv.writerow(headers)
                    csv.writerows(rows)
                    if response is not None:
                        write_spectrum_response(csv, response, response_revision, event_pattern.currentText())
            except OSError as error:
                meaning.setText(f"CSV export failed. {error}")

        ground.currentTextChanged.connect(refresh)
        event_pattern.currentIndexChanged.connect(refresh)
        for field in (s1, damping, extra, pga, ss, hazard_source, modes):
            field.textChanged.connect(refresh)
        export.clicked.connect(save)
        run_response.clicked.connect(start_response)
        refresh()
        dialog.exec()

    def estimate_period(self):
        from core.analysis_worker import AnalysisKind
        window = self.panel.window
        runner = window.analysis_runner
        if runner.is_busy():
            self.status.setText("An analysis is already running.")
            return
        try:
            snapshot = geometry_snapshot(window.model)
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.status.setText("Calculating elastic modes using modelled member mass.")

        def finished(result):
            if snapshot.revision != window.model.revision:
                self.status.setText("The model changed while calculating the period.")
                return
            frequencies = [f for f in result.freqs if np.isfinite(f) and f > 0] if result.freqs is not None else []
            if not result.ok or not frequencies:
                self.status.setText(result.message or "No positive elastic frequency was calculated.")
                return
            period = 1. / min(frequencies)
            self.status.setText(f"First elastic period: {result_number(period)} s. "
                                "Additional permanent mass and directional mode selection require separate review.")

        runner.run(snapshot, AnalysisKind.MODAL, n_modes=5, on_finished=finished,
                   on_error=self.status.setText)

    def reopen(self):
        key = self.fields["case"].text().strip().upper().replace(" ", "_")
        saved = {load.case_id: load.meta["configuration"] for load in self.panel.system.assignments
                 if load.meta.get("environmental_kind") == self.kind and load.meta.get("configuration")}
        if not saved:
            self.status.setText("This model has no saved inputs for an applied environmental case.")
            return
        if key not in saved:
            key = next(iter(saved))
            if len(saved) > 1:
                key, accepted = QInputDialog.getItem(self.page, "Reopen applied inputs", "Saved case",
                                                     sorted(saved), 0, False)
                if not accepted:
                    return
        inputs, data, pattern = saved[key]
        for name, field in self.fields.items():
            field.setText(inputs.get(name, ""))
        self.members.setPlainText(data)
        if self.pattern is not None:
            self.pattern.setPlainText(pattern)
            self.include_wearing_course.setChecked(bool(inputs.get("include_wearing_course", False)))
        self.review_saved()
        self.status.setText("Loaded the applied inputs. Calculate to refresh the preview.")

    def review_saved(self):
        key = self.fields["case"].text().strip().upper().replace(" ", "_")
        case = self.panel.system.cases.get(key)
        if case and case.category == self.kind:
            self.report.setPlainText(case.description)

    def pick_row(self, row, _column):
        key = int(self.table.item(row, 0).text())
        vp = self.panel.window.structural_viewport
        (vp.select_member if self.kind == "WIND" else vp.select_node)(key)

    def pick(self, target):
        kind, key = target
        if self.panel.tabs.currentWidget() is self.page and (kind == "member") == (self.kind == "WIND"):
            for row in range(self.table.rowCount()):
                if self.table.item(row, 0).text() == str(key):
                    self.table.selectRow(row)
                    break
