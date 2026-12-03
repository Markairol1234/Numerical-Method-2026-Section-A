"""Preview and export reports without running or changing the structural solver."""
from copy import deepcopy
from pathlib import Path

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
                             QPushButton, QTextBrowser, QVBoxLayout)

from core.calculation_report import build_report, current_record, load_label
from core.structural_model import StructuralModel
from editors.calculation_report_export import export_report, load_figures, report_html


class Completion(QObject):
    finished = pyqtSignal(object, str)


class Job(QRunnable):
    def __init__(self, operation):
        super().__init__()
        self.operation = operation
        self.completion = Completion()

    def run(self):
        try:
            result = self.operation()
        except Exception as error:
            self.completion.finished.emit(None, f"{type(error).__name__}: {error}")
        else:
            self.completion.finished.emit(result, "")


class CalculationReportWorkspace(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.report = self.context = self.job = None
        self.setWindowTitle("Automatic Calculation Report")
        self.resize(1040,750)
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Load case or combination"))
        self.selection = QComboBox()
        bar.addWidget(self.selection,1)
        self.refresh = QPushButton("Refresh preview")
        self.refresh.clicked.connect(self.preview)
        bar.addWidget(self.refresh)
        self.exports = {}
        for kind in ("PDF","DOCX","CSV archive"):
            button = QPushButton(f"Export {kind}")
            button.clicked.connect(lambda _checked, k=kind:self.export(k))
            self.exports[kind] = button
            bar.addWidget(button)
        layout.addLayout(bar)
        self.detailed = QCheckBox("Include full tables in PDF and Word")
        layout.addWidget(self.detailed)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.browser = QTextBrowser()
        # The preview uses the exported paper colors, including dark text and figures.
        self.browser.setStyleSheet("QTextBrowser { background: #ffffff; color: #21354b; }")
        layout.addWidget(self.browser,1)
        self.selection.currentIndexChanged.connect(self.preview)
        self.timer = QTimer(self)
        self.timer.setInterval(1200)
        self.timer.timeout.connect(self.validate_preview)

    def open(self):
        panel = self.window.load_assignment
        self.selection.blockSignals(True)
        self.selection.clear()
        keys = [panel.selection.itemData(i) for i in range(panel.selection.count())]
        keys = [key for key in dict.fromkeys([*keys,*panel.report_runs]) if key is not None]
        for key in keys:
            self.selection.addItem(load_label(key),key)
        selected = panel.selection.currentData()
        self.selection.setCurrentIndex(next((i for i,key in enumerate(keys) if key == selected),0))
        self.selection.blockSignals(False)
        self.show()
        self.raise_()
        self.activateWindow()
        self.timer.start()
        if self.job is None:
            self.preview()

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def capture(self):
        w = self.window
        live = w.model
        panel = w.load_assignment
        key = self.selection.currentData()
        run = panel.report_runs.get(key)
        record = current_record(live,key,run,panel.result_sets.get(key),panel.result_stamps.get(key))
        project_path = getattr(w,"project_path",None)
        project = dict(live.project_metadata)
        if project_path:
            project.update(path=project_path)
            project.setdefault("name",Path(project_path).stem)
        return key,run,record,project

    def validate_preview(self):
        if self.job is not None or self.report is None:
            return
        if self.signature(self.capture()) != self.context:
            self.summary.setText("Inputs or run status changed. Refresh the preview before exporting.")
            self.browser.clear()
            self.report = None
            self.buttons()

    def signature(self,capture):
        from core.model_checks import fingerprint

        key,run,record,project = capture
        live = self.window.model
        return (key, run.id if run else None, run.status if run else None, id(record), project,
                live.revision, fingerprint(live,"static",key))

    def buttons(self):
        idle = self.job is None
        self.selection.setEnabled(idle)
        self.refresh.setEnabled(idle)
        for button in self.exports.values():
            button.setEnabled(idle and self.report is not None)

    def begin(self, operation, callback):
        self.job = Job(operation)
        self.job.completion.finished.connect(callback)
        self.buttons()
        QThreadPool.globalInstance().start(self.job)

    def preview(self):
        if self.job is not None:
            return
        window = self.window
        captured = self.capture()
        key,run,record,project = captured
        self.context = self.signature(captured)
        self.report = None
        self.browser.clear()
        self.summary.setText("Preparing calculation report…")
        live = window.model
        model = StructuralModel.from_dict(deepcopy(live.to_dict()))
        model.revision = live.revision
        for attr in ("area_loads","self_weight_info","self_weight_active","self_weight_multiplier"):
            setattr(model,attr,deepcopy(getattr(live,attr)))
        panel = window.load_assignment
        statuses = {choice: identity.status if identity.status != "CURRENT" or current_record(
                    live,choice,identity,panel.result_sets.get(choice),panel.result_stamps.get(choice)) else "STALE"
                    for choice,identity in panel.report_runs.items()}
        validations = deepcopy(list(window.solver_validation.runs.values()))
        tolerance = window.model_checks.tolerance.value()
        ref = window.response_workspace.reference.currentData()
        if ref == "custom":
            origin = tuple(field.value() for field in window.response_workspace.coordinates)
        elif record and ref in record[1].nodes:
            origin = record[1].nodes[ref].coords()
        else:
            origin = (0,0,0)
        levels = tuple(window.response_workspace.custom)
        displacement = window.displacement_workspace
        pair = (displacement.joint.currentData(),displacement.other_joint.currentData())
        run = deepcopy(run)

        def prepare():
            report = build_report(model,key,run,record,statuses,validations,tolerance,origin,levels,project,pair)
            return report,report_html(report)

        self.begin(prepare,self.prepared)

    def prepared(self, result, error):
        self.job = None
        if error:
            self.summary.setText(error)
        elif self.signature(self.capture()) == self.context:
            self.report,html = result
            self.summary.setText(f"{self.report.status} · Active project and session run · "
                                 "The preview samples detailed tables. The CSV archive always includes all rows.")
            self.browser.setHtml(html)
            load_figures(self.browser.document(),self.report)
            self.browser.document().markContentsDirty(0,self.browser.document().characterCount())
        else:
            self.summary.setText("The model or selected run changed during preparation. Refresh the preview.")
        self.buttons()

    def export(self, kind):
        self.validate_preview()
        if self.report is None or self.job is not None:
            return
        suffix, pattern = {"PDF":(".pdf","PDF (*.pdf)"), "DOCX":(".docx","Word (*.docx)"),
                           "CSV archive":(".zip","ZIP of CSV files (*.zip)")}[kind]
        path,_ = QFileDialog.getSaveFileName(self,f"Export {kind}",f"Calculation-{self.report.id[:8]}{suffix}",pattern)
        if not path:
            return
        self.validate_preview()
        if self.report is None:
            return
        path = Path(path)
        if path.suffix.lower() != suffix:
            path = path.with_suffix(suffix)
        report = self.report
        self.summary.setText(f"Exporting {kind}…")
        detailed = self.detailed.isChecked()
        self.begin(lambda: export_report(path,report,kind,detailed) or path,self.exported)

    def exported(self, path, error):
        self.job = None
        self.summary.setText(error or f"Saved {path}")
        self.buttons()
        self.validate_preview()
