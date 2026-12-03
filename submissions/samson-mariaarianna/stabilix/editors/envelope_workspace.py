"""Interactive multi-case envelope workspace."""
import numpy as np
from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import QCheckBox, QComboBox, QLabel, QListWidget, QListWidgetItem, QTextBrowser

from core.analysis_worker import AnalysisKind
from core.dashboard_load_analysis import prepare
from core.load_categories import compile_category
from core.result_envelopes import direction_summary, envelope_values, member_data
from editors.load_case_picker import CATEGORY_ROLE, GROUP_ORDER, case_group
from editors.result_display import compact_result_font, display_value, result_number
from editors.result_mapping import MEMBER, NODE, signed_colors


class EnvelopeWorkspace:
    def __init__(self, panel):
        from editors.load_assignment import buttons, table
        self.panel = panel
        self.records = {}
        self.values = {}
        self.revision = None
        self.visible = False
        self.running = False
        self.cancelled = False
        self.category_cache = {}
        self.category = None
        self.category_stamp = None
        layout = panel.section("Result envelopes")
        self.page = panel.tabs.widget(panel.tabs.count() - 1)
        self.case_group = QComboBox()
        self.case_group.setAccessibleName("Envelope load category")
        self.case_group.currentIndexChanged.connect(self.filter_cases)
        layout.addWidget(self.case_group)
        self.cases = QListWidget()
        layout.addWidget(self.cases)
        show_details = QCheckBox("Category details")
        layout.addWidget(show_details)
        self.category_details = QTextBrowser()
        self.category_details.setMaximumHeight(145)
        self.category_details.hide()
        show_details.toggled.connect(self.category_details.setVisible)
        layout.addWidget(self.category_details)
        self.result_source = QComboBox()
        self.result_source.currentIndexChanged.connect(self.draw)
        self.result_source.currentIndexChanged.connect(panel.notify_viewport_tools)
        layout.addWidget(self.result_source)
        buttons(layout, (("Run selected load sets", self.run),))
        self.metric = QComboBox()
        for name, component, units in MEMBER:
            self.metric.addItem(name, ("member", component, units))
        for name, kind, component, units in NODE:
            if kind != "reaction" or component is not None:
                self.metric.addItem(name, (kind, component, units))
        self.metric.currentIndexChanged.connect(self.draw)
        layout.addWidget(self.metric)
        self.extreme = QComboBox()
        self.extreme.addItems(("Maximum contour", "Minimum contour"))
        self.extreme.currentIndexChanged.connect(self.draw)
        layout.addWidget(self.extreme)
        self.show_diagram = QCheckBox("Show result diagram")
        self.show_diagram.toggled.connect(self.draw)
        layout.addWidget(self.show_diagram)
        self.status = QLabel("Check basic cases, combinations, or vehicles to build an envelope.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = table(("Entity", "Minimum", "Governing source and location",
                            "Maximum", "Governing source and location"))
        self.table.cellClicked.connect(self.pick_row)
        layout.addWidget(self.table, 2)
        self.detail = QTextBrowser()
        layout.addWidget(self.detail)
        compact_result_font(self.table, self.table.horizontalHeader(), self.detail, self.status)
        self.cases.itemChanged.connect(self.invalidate)
        panel.tabs.currentChanged.connect(self.tab_changed)

    def tab_changed(self, index):
        if self.panel.tabs.widget(index) is self.page:
            self.draw()
        else:
            if self.visible:
                self.visible = False
                self.panel.clear_overlay()
            if index == 2 and self.records:
                if self.panel.result is not None:
                    self.panel.draw_results()
                    return
                cached = self.panel.result_sets.get(self.panel.selection.currentData())
                if cached is not None and not hasattr(cached[1], "vehicle"):
                    self.panel.present(*cached)

    def refresh(self):
        system = self.panel.system
        old = set(self.selected())
        entries = [(("case", key), f"Case {key} · {case.name}", case_group(case))
                   for key, case in system.cases.items() if case.active]
        entries += [(("combo", case["name"]), f'{case.get("type", "unclassified").title()} combination · {case["name"]}',
                     "Load combinations")
                    for case in system.combinations if case.get("active", True)]
        entries += [(("moving", v["name"]), f'Vehicle · {v["name"]}', "Live")
                    for v in system.vehicles if v.get("active", True)]
        self.cases.blockSignals(True)
        self.cases.clear()
        for source, label, group in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, source)
            item.setData(CATEGORY_ROLE, group)
            item.setCheckState(Qt.CheckState.Checked if source in old else Qt.CheckState.Unchecked)
            self.cases.addItem(item)
        self.cases.blockSignals(False)
        groups = {group for _, _, group in entries}
        selected = self.case_group.currentText()
        self.case_group.blockSignals(True)
        self.case_group.clear()
        self.case_group.addItems([group for group in GROUP_ORDER if group in groups])
        if selected in groups:
            self.case_group.setCurrentText(selected)
        self.case_group.blockSignals(False)
        self.filter_cases()

    def filter_cases(self):
        group = self.case_group.currentText()
        for index in range(self.cases.count()):
            item = self.cases.item(index)
            item.setHidden(item.data(CATEGORY_ROLE) != group)

    def selected(self):
        return [self.cases.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.cases.count())
                if self.cases.item(i).checkState() == Qt.CheckState.Checked]

    def invalidate(self):
        self.category = None
        self.category_stamp = None
        self.records.clear()
        self.result_source.clear()
        self.category_details.clear()
        self.values = {}
        self.table.setRowCount(0)
        self.detail.clear()
        if self.visible:
            self.panel.clear_overlay()
            self.visible = False
        self.status.setText("Select load sets and run to calculate governing results.")

    def run(self):
        self._run(self.selected())

    def run_category(self, group):
        panel = self.panel
        if self.running or panel.batch is not None or panel.window.analysis_runner.is_busy():
            panel.status.setText("An analysis is already running.")
            return
        selected, counts, errors = compile_category(panel.system, group)
        self.case_group.setCurrentText(group)
        panel.tabs.setCurrentWidget(self.page)
        self._run(selected, group, counts, errors)

    def cancel(self):
        if self.running:
            self.cancelled = True

    def _run(self, selected, group=None, counts=None, errors=None):
        from core.calculation_report import RunIdentity
        from core.model_checks import fingerprint

        panel = self.panel
        runner = panel.window.analysis_runner
        if self.running or panel.batch is not None or runner.is_busy():
            self.status.setText("An analysis is already running.")
            return
        if not selected:
            self.invalidate()
            messages = [f"{key}: {' '.join(issues)}" for key, issues in (errors or {}).items()]
            summary = f"{group}: failed validation." if group else "Check at least one eligible load set."
            self.status.setText("\n".join([summary, *messages]))
            self.category_details.setPlainText("\n".join(messages))
            return
        checks = panel.window.model_checks
        checks.detect_direct_edit()
        reason = checks.gate(panel.window.model, numerical=False)
        if reason:
            self.status.setText(reason)
            return
        self.invalidate()
        self.category = group
        panel.clear_result(f"Calculating {group} load effects." if group else
                           "Calculating selected envelope sources.")
        panel.window._mark_outdated()
        self.running = True
        self.cancelled = False
        panel.calculate.setEnabled(False)
        panel.calculate_all.setEnabled(False)
        panel.selection.setEnabled(False)
        panel.window.analyze_btn.setEnabled(False)
        panel.window.cancel_btn.setEnabled(True)
        self.cases.setEnabled(False)
        revision = panel.window.model.revision
        initial_stamp = fingerprint(panel.window.model)
        self.revision = revision
        records = {}
        skipped = [f"{key}: {' '.join(issues)}" for key, issues in (errors or {}).items()]
        activated = tuple(key for kind, key in selected if kind == "case") if group else ()

        def update_details():
            if group:
                def case_status(key):
                    record = records.get(("case", key))
                    if record is None:
                        return "pending or unsolved"
                    weight = len(getattr(record[1], "report_self_weight", []))
                    return f"processed, including {weight} automatic self-weight contributions" if weight else "processed"

                self.category_details.setPlainText("\n".join([
                    group, *(f"{key}: {count} assignments · "
                             f"{case_status(key)}"
                             for key, count in counts.items()), *skipped]))

        update_details()

        def finish(message):
            self.running = False
            panel.finish_job()
            panel.selection.setEnabled(True)
            self.cases.setEnabled(True)
            self.status.setText(message)
            update_details()
            if group:
                panel.status.setText(message.splitlines()[0])
                panel.window.analysis_status.setText(message.splitlines()[0])

        def fail_case(index, message):
            if self.cancelled:
                finish("Calculation cancelled.")
            elif group:
                skipped.append(f"{selected[index][1]}: {message}")
                QTimer.singleShot(0, lambda: next_case(index + 1))
            else:
                finish(f"{selected[index][1]}: {message}")

        def next_case(i):
            if self.cancelled:
                finish("Calculation cancelled.")
                return
            if (panel.window.model.revision != revision or (not group and self.selected() != selected)
                    or fingerprint(panel.window.model)!=initial_stamp):
                finish("Inputs or selected load sets changed. Run the envelope again.")
                return
            if i == len(selected):
                self.records = records
                self.category_stamp = initial_stamp if group else None
                self.result_source.blockSignals(True)
                self.result_source.clear()
                aggregate = ("permanent", group)
                self.result_source.addItem("Category envelope", None)
                for source_key in records:
                    self.result_source.addItem(
                        f"{group} combined" if source_key == aggregate else source_key[1], source_key)
                if aggregate in records:
                    self.result_source.setCurrentIndex(self.result_source.count() - 1)
                self.result_source.blockSignals(False)
                if not group:
                    message = f"Calculated envelope across {len(records)} independently solved load sets."
                elif not records:
                    message = f"{group}: no load effects could be calculated."
                elif skipped:
                    message = f"{group}: completed with warnings."
                elif aggregate in records:
                    message = f"{group}: calculated combined effects from all constituent cases."
                else:
                    message = f"{group}: calculated governing effects across {len(records)} load sets."
                if skipped:
                    message += "\nUnsolved load sets:\n" + "\n".join(skipped)
                finish(message)
                self.draw()
                panel.notify_viewport_tools()
                return
            source = selected[i]
            self.status.setText(f"Solving {i + 1}/{len(selected)} · {source[1]}")
            cached = self.category_cache.get(source) if group else None
            if cached and cached[0] == initial_stamp:
                records[source] = cached[1]
                QTimer.singleShot(0, lambda: next_case(i + 1))
                return
            try:
                snapshot, transfers = prepare(panel.system, source, activated=activated)
                direction = direction_summary(panel.system, source, snapshot, activated)
            except (ValueError, KeyError) as error:
                fail_case(i, str(error))
                return
            moving = hasattr(snapshot, "vehicle")
            reason = checks.gate(snapshot)
            if reason:
                fail_case(i, reason)
                return
            run = RunIdentity.start(panel.window.model, source)

            def completed(result):
                if not moving and (not result.ok or not result.equilibrium_ok):
                    fail_case(i, result.message or "Equilibrium check failed.")
                    return
                if panel.window.model.revision == revision and fingerprint(panel.window.model)==initial_stamp:
                    run.finish("CURRENT")
                    if source[0] != "permanent" and (source[0] != "case" or panel.system.cases[source[1]].active):
                        panel.result_sets[source] = (result, snapshot, transfers)
                        panel.result_stamps[source] = run.stamp
                        panel.report_runs[source] = run
                    records[source] = (result, snapshot, direction, member_data(snapshot, result))
                    if group:
                        self.category_cache[source] = (initial_stamp, records[source])
                        update_details()
                next_case(i + 1)

            runner.run(snapshot, AnalysisKind.MOVING if moving else AnalysisKind.STATIC,
                       on_finished=completed, on_error=lambda message: fail_case(i, message),
                       on_progress=lambda text: self.status.setText(f"{source[1]} · {text}"))

        next_case(0)

    def viewport_source(self, category, force_component=None):
        """Return one current solved load pattern for a physically coherent shape."""
        from core.model_checks import fingerprint

        if self.category != category or not self.records:
            return None
        if self.category_stamp != fingerprint(self.panel.window.model):
            return None
        selected = self.result_source.currentData()
        if selected in self.records:
            result, snapshot, _, _ = self.records[selected]
            return selected, result, snapshot

        combined = ("permanent", category)
        def peak(key):
            result, _, _, members = self.records[key]
            if force_component is not None:
                return max((max(abs(low[force_component]), abs(high[force_component]))
                            for low, high, _, _ in members.values()), default=0.0)
            return np.linalg.norm(result.U.reshape(-1, 6)[:, :3], axis=1).max()

        source = combined if combined in self.records else max(
            self.records, key=peak,
        )
        result, snapshot, _, _ = self.records[source]
        return source, result, snapshot

    @staticmethod
    def origin(governing):
        source, key = governing.source
        source = {"case": "case", "combo": "combination", "moving": "vehicle",
                  "permanent": "category"}[source]
        x = governing.position
        location = (f"local x = {result_number(x)} m" if isinstance(x, float)
                    else "global (" + ", ".join(result_number(v) for v in x) + ") m")
        vehicle = (f" · front axle {result_number(governing.vehicle_station)} m"
                   if governing.vehicle_station is not None else "")
        return f"{source} {key} · {location}{vehicle}"

    def draw(self):
        if not self.records or self.panel.tabs.currentWidget() is not self.page:
            return
        from editors.load_assignment import fill
        from vispy.scene.visuals import Markers
        panel = self.panel
        panel.clear_overlay(showing_loads=True)
        viewport = panel.window.structural_viewport
        viewport.set_deformation(False)
        viewport.set_reactions(False)
        viewport.set_force_diagram(False)
        self.visible = True
        kind, _, units = metric = self.metric.currentData()
        selected = self.result_source.currentData()
        records = {selected: self.records[selected]} if selected in self.records else self.records
        if selected is None and any(source[0] == "permanent" for source in records):
            records = {source: record for source, record in records.items() if source[0] == "permanent"}
        self.values = envelope_values(records, metric)
        self.table.setHorizontalHeaderLabels(("Member" if kind == "member" else "Node",
                                              f"Min ({units})", "Source · location",
                                              f"Max ({units})", "Source · location"))
        fill(self.table, ((key, result_number(display_value(lo.value, units), signed=True), self.origin(lo),
                           result_number(display_value(hi.value, units), signed=True), self.origin(hi))
                          for key, (lo, hi) in sorted(self.values.items())))
        for row, (_, (lo, hi)) in enumerate(sorted(self.values.items())):
            for col, item in ((2, lo), (4, hi)):
                table_cell = self.table.item(row, col)
                table_cell.setToolTip(self.origin(item) + "\n" + item.direction)
        idx = 0 if self.extreme.currentIndex() else 1
        governing = {key: pair[idx].value for key, pair in self.values.items()}
        if self.show_diagram.isChecked() and kind == "member":
            panel.color_contours(governing)
        elif self.show_diagram.isChecked() and governing:
            model = panel.window.model
            vp = panel.window.structural_viewport
            colors = signed_colors(list(governing.values()), max(map(abs, governing.values())))
            panel.result_geometry = Markers(parent=vp.view.scene)
            panel.result_geometry.set_data(np.asarray([model.nodes[n].coords() for n in governing]),
                                           size=9, face_color=colors, edge_width=0)
            vp.canvas.update()
        if panel.picked:
            self.inspect(panel.picked)
        if not governing:
            self.detail.setPlainText("No applicable results for this component.")

    def inspect(self, target):
        kind, key = target
        metric_kind, _, units = self.metric.currentData()
        if (kind == "member") != (metric_kind == "member") or key not in self.values:
            self.detail.setPlainText("Select an applicable member or node.")
            return
        lo, hi = self.values[key]
        rows = [f"{kind.title()} {key} · {self.metric.currentText()}"]
        for text, value in (("Minimum", lo), ("Maximum", hi)):
            rows.append(f"{text} {result_number(display_value(value.value, units), signed=True)} {units}\n"
                        f"{self.origin(value)}\nDirection: {value.direction}")
        self.detail.setPlainText("\n\n".join(rows))

    def pick_row(self, row, _column):
        key = int(self.table.item(row, 0).text())
        vp = self.panel.window.structural_viewport
        (vp.select_member if self.metric.currentData()[0] == "member" else vp.select_node)(key)

