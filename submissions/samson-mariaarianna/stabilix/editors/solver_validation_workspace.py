"""Interactive benchmark runner, tolerance settings, and engineering JSON reports."""
import json
from hashlib import sha256
from pathlib import Path

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import (QComboBox,QDialog,QDialogButtonBox,QDoubleSpinBox,QFileDialog,QFormLayout,
                             QHBoxLayout,QHeaderView,QLabel,QLineEdit,QMessageBox,QPushButton,QTabWidget,QTextBrowser,
                             QVBoxLayout,QWidget)

from analysis.frame3d_adapter import SOLVER_FILE
from core.solver_benchmarks import (DEFAULTS, PROVISIONAL_RELATIVE, SCENARIOS, UNITS, benchmark_configuration,
                                    invalid_tests, refinement, run_benchmark)
from editors.result_display import compact_result_font



def number(value):
    return "—" if value is None else f"{value:.8g}"


class SolverValidationWorkspace(QWidget):
    def __init__(self, window):
        super().__init__()
        from editors.load_assignment import table

        self.window = window
        self.settings = QSettings("BridgeDashboard","IndependentSolverValidation")
        self.tolerances = {key:(value,PROVISIONAL_RELATIVE) for key,value in DEFAULTS.items()}
        self.source = "Provisional numerical fixture tolerances"
        self.qualified = False
        self.report = None
        self.runs = {}
        self.load_settings()
        layout = QVBoxLayout(self)
        selection = QHBoxLayout()
        layout.addLayout(selection)
        self.case = QComboBox()
        self.case.addItems(list(SCENARIOS))
        self.case.currentTextChanged.connect(self.configure_scenarios)
        selection.addWidget(self.case)
        self.scenario = QComboBox()
        self.scenario.currentTextChanged.connect(self.configuration)
        selection.addWidget(self.scenario)
        selection.addWidget(QLabel("Load multiplier"))
        self.scale = QDoubleSpinBox()
        self.scale.setRange(.01,100.)
        self.scale.setDecimals(3)
        self.scale.setValue(1.)
        self.scale.valueChanged.connect(self.configuration)
        selection.addWidget(self.scale)
        selection.addStretch()
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        for label,action in (("Run selected",lambda:self.execute("selected")),("Run all benchmarks",lambda:self.execute("all")),
                             ("Run full validation",lambda:self.execute("full")),
                             ("Run equilibrium checks",lambda:self.execute("equilibrium")),
                             ("Run invalid-model tests",lambda:self.execute("invalid")),
                             ("Run refinement checks",lambda:self.execute("refinement")),
                             ("Tolerances",self.edit_tolerances),("Export report",self.export_report)):
            button = QPushButton(label)
            button.clicked.connect(action)
            buttons.addWidget(button)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.scope_note = QLabel("Scope: small independent benchmark models (simply supported beam, cantilever, "
                                 "portal frame). These are not Sydney Harbour Bridge results. Tolerances are "
                                 "provisional unless instructor-approved.")
        self.scope_note.setWordWrap(True)
        layout.addWidget(self.scope_note)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs,1)
        self.config = QTextBrowser()
        self.tabs.addTab(self.config,"Configuration")
        self.tables = {}
        for name,headers in (
            ("Comparisons",("Scenario","Quantity","Unit","Reference","Solver","Absolute error","Relative error (%)",
                            "Absolute tolerance","Relative tolerance (%)","Limit","Status")),
            ("Equilibrium",("Scenario","Quantity","Unit","Reference","Solver","Absolute error","Relative error (%)",
                            "Absolute tolerance","Relative tolerance (%)","Limit","Status")),
            ("Invalid models",("Defect","Expected","Actual","Diagnostic","Status")),
            ("Refinement",("Scenario","Elements","Quantity","Unit","Reference","Solver","Absolute error",
                           "Change (absolute)","Change (%)","Status"))):
            grid=table(headers)
            grid.setAlternatingRowColors(True)
            compact_result_font(grid,grid.horizontalHeader())
            if "Absolute tolerance" in headers:
                # Presentation only: size columns to their header and cell text so no header is clipped.
                grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            self.tables[name]=grid
            self.tabs.addTab(grid,name)
        self.window.analysis_tabs.addTab(self,"Independent Solver Validation")
        self.configure_scenarios()
        self.summary.setText(self.source)

    def open(self):
        dock=self.window.analysis_dock
        tabs=self.window.analysis_tabs
        if dock.isVisible() and tabs.currentWidget() is self:
            dock.hide()
        else:
            dock.show()
            tabs.setCurrentWidget(self)

    def load_settings(self):
        try:
            data=json.loads(self.settings.value("tolerances","{}"))
            source=str(data.get("source","")).strip()
            if not source:
                return
            for key in DEFAULTS:
                absolute,relative=map(float,data["values"][key])
                if not (0<absolute<=1000 and 0<=relative<=1):
                    return
            self.tolerances={key:tuple(map(float,data["values"][key])) for key in DEFAULTS}
            self.source=source
            self.qualified=data.get("approved") is True
        except (TypeError, ValueError, KeyError):
            return

    def edit_tolerances(self):
        if self.report:
            old_report=self.report
        else:
            old_report=None
        dialog=QDialog(self)
        dialog.setWindowTitle("Benchmark acceptance tolerances")
        form=QFormLayout(dialog)
        form.addRow(QLabel("Absolute limits use the stated unit. Relative limits are percentages."))
        fields={}
        for key,(absolute,relative) in self.tolerances.items():
            row=QHBoxLayout()
            base=QLineEdit(f"{absolute:g}")
            rel=QLineEdit(f"{100*relative:g}")
            row.addWidget(base)
            row.addWidget(rel)
            form.addRow(key.replace("_"," "),row)
            fields[key]=(base,rel)
        source=QLineEdit(self.source)
        form.addRow("Tolerance source / instructor reference",source)
        approval=QComboBox()
        approval.addItems(("Provisional","Instructor approved (user recorded)"))
        approval.setCurrentIndex(int(self.qualified))
        form.addRow("Approval",approval)
        controls=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        form.addRow(controls)
        def save():
            try:
                values={key:(float(a.text()),float(r.text())/100) for key,(a,r) in fields.items()}
                if any(not (0<a<=1000 and 0<=r<=1) for a,r in values.values()) or not source.text().strip():
                    raise ValueError
                if approval.currentIndex() and source.text().strip().casefold().startswith("provisional"):
                    raise ValueError
            except ValueError:
                QMessageBox.warning(dialog,"Tolerance settings","Use positive finite absolute values, relative values between 0 and 100%, and a source appropriate to the approval status.")
                return
            self.source=source.text().strip()
            self.qualified=bool(approval.currentIndex())
            self.tolerances=values
            self.settings.setValue("tolerances",json.dumps(dict(source=self.source,approved=self.qualified,values=values)))
            self.summary.setText(self.source + (" | Existing report retains its original tolerances. Run again to use these settings." if old_report else ""))
            dialog.accept()
        controls.accepted.connect(save)
        controls.rejected.connect(dialog.reject)
        dialog.exec()

    def configure_scenarios(self,*_):
        self.scenario.clear()
        self.scenario.addItems(SCENARIOS[self.case.currentText()])
        self.configuration()

    def configuration(self,*_):
        if not self.scenario.currentText():
            return
        data=benchmark_configuration(self.case.currentText(),self.scenario.currentText(),self.scale.value(),4)
        lines=[f"{key.replace('_',' ')}  {value}" for key,value in data.items() if value is not None]
        lines += ["", "Beam validation uses support and probe nodes at specified physical stations, including the analytical deflection extremum.",
                  "Portal comparisons use the physical ends of the three members. Positive planar rotation is global −RY.",
                  "Refinement retains corresponding physical stations. Exact nodal Euler–Bernoulli results can remain near roundoff.",
                  "Numerical tolerance is abs + rel × |reference| away from zero. Near zero only the absolute limit applies."]
        self.config.setPlainText("\n".join(lines))

    def ensure_current_solver_validation(self):
        """Reuse full evidence for the same solver and validation settings."""
        digest = sha256(SOLVER_FILE.read_bytes()).hexdigest()
        report = self.runs.get(("full",))
        approval = "Instructor approved (user recorded)" if self.qualified else "Provisional"
        if (report is None or report["software"]["solver_sha256"] != digest
                or report["tolerances"] != self.tolerances
                or report["load_multiplier"] != self.scale.value()
                or report["tolerance_source"] != self.source
                or report["tolerance_status"] != approval):
            self.execute("full")
            report = self.runs[("full",)]
        return report

    def execute(self, operation):
        from editors.load_assignment import fill

        approved="Instructor approved (user recorded)" if self.qualified else "Provisional"
        check=dict(operation=operation,tolerance_source=self.source,tolerance_status=approved,
                   tolerances=self.tolerances,load_multiplier=self.scale.value(),benchmarks=[],invalid_models=[],refinement=[])
        cases=[(self.case.currentText(),self.scenario.currentText())] if operation=="selected" else [
            (case,scenario) for case,scenarios in SCENARIOS.items() for scenario in scenarios]
        check["software"] = {"application":"bridge_dashboard 1.1","analysis":"linear static 3D frame",
                             "solver_sha256":sha256(SOLVER_FILE.read_bytes()).hexdigest()}
        if operation!="invalid":
            check["fixtures"]=[benchmark_configuration(case,scenario,self.scale.value(),4) for case,scenario in cases]
        if operation in {"refinement", "full"}:
            check["refinement_method"]="Subdivision targets 2, 4 and 8; physical probe nodes retained. Change is absolute near zero."
        if operation in {"invalid", "full"}:
            check["invalid_models"]=invalid_tests()
        if operation in {"refinement", "full"}:
            check["refinement"]=[dict(scenario=scenario, **row) for case,scenario in cases
                                 for row in refinement(case,scenario,self.tolerances,self.scale.value())]
        if operation in {"selected", "all", "equilibrium", "full"}:
            check["benchmarks"]=[run_benchmark(case,scenario,self.tolerances,self.scale.value(),
                                               equilibrium_only=operation=="equilibrium") for case,scenario in cases]
        self.report=check
        rows=[dict(scenario=bench["configuration"]["scenario"],**measurement)
              for bench in check["benchmarks"] for measurement in bench["rows"]]
        def formatted(row):
            return (row["scenario"],row["name"],UNITS[row["category"]],number(row["reference"]),number(row["solver"]),
                    number(row["absolute_error"]),number(row["relative_percent"]),number(row["absolute_tolerance"]),
                    number(100*row["relative_tolerance"]),number(row["limit"]),row["status"])
        fill(self.tables["Comparisons"],(formatted(row) for row in rows if not row["category"].startswith("equilibrium")))
        fill(self.tables["Equilibrium"],(formatted(row) for row in rows if row["category"].startswith("equilibrium")))
        fill(self.tables["Invalid models"],([row[key] for key in ("defect","expected","actual","diagnostic","status")] for row in check["invalid_models"]))
        fill(self.tables["Refinement"],((row["scenario"],row["elements"],row["name"],UNITS.get(row.get("category"),"—"),
              *(number(row.get(key)) for key in ("reference","solver","error","change","change_percent")),row["status"])
              for row in check["refinement"]))
        tab={"invalid":"Invalid models","refinement":"Refinement","equilibrium":"Equilibrium"}.get(operation,"Comparisons")
        self.tabs.setCurrentWidget(self.tables[tab])
        failures=[x["error"] for x in check["benchmarks"] if "error" in x]
        statuses=[row["status"] for row in [*rows,*check["invalid_models"],*check["refinement"]]]+["FAIL"]*len(failures)
        counts={state:statuses.count(state) for state in ("PASS","FAIL","WARNING","NOT VERIFIED")}
        check["summary"]=counts
        result = "FAIL" if counts["FAIL"] else "PASS" if statuses else "NOT VERIFIED"
        check["status"]=result
        self.runs[(operation,self.case.currentText(),self.scenario.currentText()) if operation=="selected" else (operation,)]=check
        self.summary.setText(f"{result} | {len(statuses)} comparisons · {counts['PASS']} passed · {counts['FAIL']} failed · "
                             f"{counts['WARNING']} warnings · {counts['NOT VERIFIED']} not verified | {approved} · {self.source}"
                             + ("\n"+" | ".join(failures) if failures else ""))

    def export_report(self):
        if self.report is None:
            self.summary.setText("Run a validation before exporting.")
            return
        path,_=QFileDialog.getSaveFileName(self,"Export solver validation","solver_validation.json","JSON (*.json)")
        if path:
            try:
                report={"report_version":1,"runs":list(self.runs.values())}
                Path(path).with_suffix(".json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf8")
            except OSError as error:
                QMessageBox.warning(self,"Export validation",str(error))
            else:
                self.window.statusBar().showMessage("Solver validation report saved.",6000)
