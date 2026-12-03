"""Interactive preview and export for the live analytical drawing package."""
from copy import deepcopy
from pathlib import Path

from PyQt6.QtCore import QThreadPool, QTimer
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFileDialog, QFormLayout, QHBoxLayout, QLabel, QListWidget, QPlainTextEdit,
                             QPushButton, QScrollArea, QSpinBox, QSplitter, QVBoxLayout, QWidget)

from core.calculation_report import current_record, load_label
from core.drawing_sheets import build_package, parse_grid
from core.model_checks import fingerprint
from core.structural_model import StructuralModel
from editors.calculation_report_workspace import Job
from rendering.drawing_sheet_pdf import Paper, export_pdf, paint_sheet, sheet_scale


class SheetPreview(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.drawing = None
        self.setMinimumSize(480,390)

    def paintEvent(self,event):
        p = QPainter(self)
        p.fillRect(self.rect(),QColor("#dce6ed"))
        if self.drawing:
            paper,package,sheet,tags = self.drawing
            w,h = paper.dimensions()
            scale = min((self.width()-20)/w,(self.height()-20)/h)
            p.translate((self.width()-w*scale)/2,(self.height()-h*scale)/2)
            p.scale(scale,scale)
            paint_sheet(p,paper,package,sheet,tags)
        p.end()


class DrawingSheetWorkspace(QDialog):
    def __init__(self,window):
        super().__init__(window)
        self.window = window
        self.package = self.tags = self.context = self.job = None
        self.project_context = None
        self.grid_text = ("","")
        self.setWindowTitle("Coordinated Drawing Sheets")
        self.resize(1260,795)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.run = QComboBox()
        controls.addWidget(QLabel("Analysis layers"))
        controls.addWidget(self.run,1)
        self.size = QComboBox()
        self.size.addItems(("A3","A4","A2"))
        controls.addWidget(self.size)
        self.orientation = QComboBox()
        self.orientation.addItems(("Landscape","Portrait"))
        controls.addWidget(self.orientation)
        self.scale = QComboBox()
        self.scale.addItems(("Standard","Fit","Custom"))
        controls.addWidget(QLabel("Scale"))
        controls.addWidget(self.scale)
        self.ratio = QDoubleSpinBox()
        self.ratio.setRange(1,1e7)
        self.ratio.setDecimals(3)
        self.ratio.setValue(100)
        self.ratio.setPrefix("1:")
        self.ratio.setEnabled(False)
        controls.addWidget(self.ratio)
        self.precision = QSpinBox()
        self.precision.setRange(0,6)
        self.precision.setValue(3)
        controls.addWidget(QLabel("Decimals"))
        controls.addWidget(self.precision)
        layout.addLayout(controls)
        options = QHBoxLayout()
        self.labels, self.grids, self.dimensions = [QCheckBox(text) for text in ("Member tags","Grid lines","Dimensions")]
        for control in (self.labels,self.grids,self.dimensions):
            control.setChecked(True)
            control.toggled.connect(self.preview)
            options.addWidget(control)
        options.addStretch()
        self.grid_button = QPushButton("Configure grids")
        self.grid_button.clicked.connect(self.configure_grids)
        options.addWidget(self.grid_button)
        self.generate_button = QPushButton("Generate / regenerate")
        self.generate_button.clicked.connect(self.generate)
        options.addWidget(self.generate_button)
        layout.addLayout(options)
        split = QSplitter()
        self.sheets = QListWidget()
        self.sheets.setMinimumWidth(310)
        self.sheets.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.sheets.currentRowChanged.connect(self.preview)
        self.sheets.itemSelectionChanged.connect(self.buttons)
        split.addWidget(self.sheets)
        self.canvas = SheetPreview()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.canvas)
        split.addWidget(self.scroll)
        self.zoom = QComboBox()
        self.zoom.addItems(("Fit preview","150%","200%","300%"))
        self.zoom.currentIndexChanged.connect(self.resize_preview)
        options.addWidget(self.zoom)
        split.setStretchFactor(1,1)
        layout.addWidget(split,1)
        actions = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        actions.addWidget(self.summary,1)
        self.selected_button = QPushButton("Export selected PDF")
        self.selected_button.setToolTip("Select one or more sheets with Shift or Ctrl. Sheet numbers remain coordinated with the full package.")
        self.selected_button.clicked.connect(lambda:self.export(False))
        actions.addWidget(self.selected_button)
        self.all_button = QPushButton("Export package PDF")
        self.all_button.clicked.connect(lambda:self.export(True))
        actions.addWidget(self.all_button)
        layout.addLayout(actions)
        for control in (self.size,self.orientation,self.scale):
            control.currentIndexChanged.connect(self.preview)
        self.ratio.valueChanged.connect(self.preview)
        self.precision.valueChanged.connect(self.preview)
        self.run.currentIndexChanged.connect(self.invalidate)
        self.timer = QTimer(self)
        self.timer.setInterval(1100)
        self.timer.timeout.connect(self.check_current)
        self.buttons()

    def paper(self):
        return Paper(self.size.currentText(),self.orientation.currentIndex()==0,self.scale.currentText(),
                     self.ratio.value(),self.precision.value(),self.labels.isChecked(),self.grids.isChecked(),
                     self.dimensions.isChecked())

    def open(self):
        project = (id(self.window.model),getattr(self.window,"drawing_project_token",None))
        if project != self.project_context:
            self.project_context = project
            self.grid_text = ("","")
        self.update_runs()
        self.show()
        self.raise_()
        self.timer.start()
        if self.job is None:
            self.generate()

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def update_runs(self):
        panel = self.window.load_assignment
        chosen = self.run.currentData()
        self.run.blockSignals(True)
        self.run.clear()
        self.run.addItem("Model drawings only",None)
        for key,run in panel.report_runs.items():
            if run.status=="CURRENT" and key not in panel.result_sets:
                label = f"{load_label(key)} · Stale"
            else:
                label = f"{load_label(key)} · {run.status} · {run.id[:8]}"
            self.run.addItem(label,key)
            if key==chosen:
                self.run.setCurrentIndex(self.run.count()-1)
        self.run.blockSignals(False)

    def capture(self):
        w = self.window
        key = self.run.currentData()
        panel = w.load_assignment
        run = panel.report_runs.get(key)
        record = current_record(w.model,key,run,panel.result_sets.get(key),panel.result_stamps.get(key))
        status = "Model only"
        if run:
            if record and hasattr(record[1],"vehicle"):
                status = "Current · moving envelope only"
                record = None
            else:
                status = "Current" if record else ("Stale" if run.status=="CURRENT" else run.status)
        location = getattr(w,"project_path",None)
        project = dict(w.model.project_metadata)
        if location:
            project.setdefault("name",Path(location).stem)
        return run,record,status,project

    def signature(self,captured):
        run,record,status,project = captured
        model = self.window.model
        return (model.revision,fingerprint(model,"drawing"),run.id if run else None,status,id(record),project,self.grid_text)

    def check_current(self):
        if self.package is not None and self.signature(self.capture()) != self.context:
            self.invalidate("Model, grids or analysis changed. Regenerate the sheets.")

    def invalidate(self,reason=None):
        self.package = None
        self.canvas.drawing = None
        self.canvas.update()
        self.sheets.clear()
        self.summary.setText(reason if isinstance(reason,str) else "Generate sheets for the selected analysis.")
        self.buttons()

    def configure_grids(self):
        editor = QDialog(self)
        editor.setWindowTitle("Drawing grids")
        layout = QFormLayout(editor)
        layout.addRow(QLabel("One label = coordinate (m) per line. Leave blank to detect a grid from framing. Enter — to leave the grid undefined."))
        fields = [QPlainTextEdit(text) for text in self.grid_text]
        for axis,field in zip("XY",fields):
            field.setMinimumHeight(100)
            layout.addRow(f"Global {axis}",field)
        note = QLabel()
        note.setWordWrap(True)
        layout.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addRow(buttons)
        buttons.rejected.connect(editor.reject)

        def accept():
            values = tuple(field.toPlainText().strip() for field in fields)
            try:
                self.parse_axes(values)
            except ValueError as error:
                note.setText(str(error))
                return
            self.grid_text = values
            editor.accept()

        buttons.accepted.connect(accept)
        if editor.exec():
            self.invalidate()
            self.generate()

    @staticmethod
    def parse_axes(text):
        return {axis:(None if not value else [] if value=="—" else parse_grid(value))
                for axis,value in enumerate(text)}

    def buttons(self):
        idle = self.job is None
        self.generate_button.setEnabled(idle)
        self.run.setEnabled(idle)
        self.grid_button.setEnabled(idle)
        self.all_button.setEnabled(idle and self.package is not None)
        self.selected_button.setEnabled(idle and self.package is not None and bool(self.sheets.selectedIndexes()))

    def begin(self,operation,callback):
        self.job = Job(operation)
        self.job.completion.finished.connect(callback)
        self.buttons()
        QThreadPool.globalInstance().start(self.job)

    def generate(self):
        if self.job is not None:
            return
        self.update_runs()
        self.invalidate("Generating coordinated drawings…")
        captured = self.capture()
        self.context = self.signature(captured)
        run,record,status,project = captured
        run = deepcopy(run)
        live = self.window.model
        model = StructuralModel.from_dict(deepcopy(live.to_dict()))
        model.revision = live.revision
        for attr in ("area_loads","self_weight_info","self_weight_active","self_weight_multiplier"):
            setattr(model,attr,deepcopy(getattr(live,attr)))
        grids = self.parse_axes(self.grid_text)
        stamp = self.context[1]

        def prepare():
            package,tags = build_package(model,project,grids,record,run,status)
            package.stamp = stamp
            return package,tags

        self.begin(prepare,self.generated)

    def generated(self,result,error):
        self.job = None
        if error:
            self.summary.setText(error)
        elif self.signature(self.capture()) == self.context:
            self.package,self.tags = result
            self.sheets.addItems([f"{sheet.number}   {sheet.title}" for sheet in self.package.sheets])
            self.sheets.setCurrentRow(0)
            self.preview()
        else:
            self.invalidate("The model changed during generation. Regenerate the sheets.")
        self.buttons()

    def preview(self,*_):
        self.ratio.setEnabled(self.scale.currentText()=="Custom")
        if self.package is None or self.sheets.currentRow()<0:
            return
        sheet = self.package.sheets[self.sheets.currentRow()]
        paper = self.paper()
        try:
            if sheet.view:
                sheet_scale(paper,sheet)
        except ValueError as error:
            self.summary.setText(str(error))
            self.canvas.drawing = None
        else:
            self.canvas.drawing = paper,self.package,sheet,self.tags
            size = len(self.package.sheets)
            self.summary.setText(f"{size} coordinated sheets · Analysis: {self.package.analysis_status} · "
                                 "Preview layout matches the PDF. Print at Actual Size to retain scale.")
        self.resize_preview()
        self.canvas.update()

    def resize_preview(self,*_):
        zoom = (1,1.5,2,3)[self.zoom.currentIndex()]
        viewport = self.scroll.viewport()
        if zoom == 1:
            self.canvas.setMinimumSize(480,390)
            return
        w,h = self.paper().dimensions()
        fit = min(viewport.width()/w,viewport.height()/h)
        self.canvas.setMinimumSize(max(480,round(w*fit*zoom)),max(390,round(h*fit*zoom)))

    def export(self,all_sheets):
        self.check_current()
        if self.package is None or self.job is not None:
            return
        indices = [index.row() for index in self.sheets.selectedIndexes()]
        sheets = self.package.sheets if all_sheets else [self.package.sheets[i] for i in sorted(indices)]
        if not sheets:
            return
        paper = self.paper()
        try:
            for sheet in sheets:
                if sheet.view:
                    sheet_scale(paper,sheet)
        except ValueError as error:
            self.summary.setText(str(error))
            return
        stem = sheets[0].number if len(sheets)==1 else "Coordinated-Sheets"
        path,_ = QFileDialog.getSaveFileName(self,"Export vector drawing PDF",f"{stem}-{self.package.id[:8]}.pdf","PDF (*.pdf)")
        if not path:
            return
        self.check_current()
        if self.package is None:
            return
        path,package,tags = Path(path).with_suffix(".pdf"),self.package,self.tags
        self.summary.setText("Exporting vector PDF…")
        self.begin(lambda:export_pdf(path,paper,package,sheets,tags) or path,self.exported)

    def exported(self,result,error):
        self.job = None
        self.summary.setText(error or f"Saved {result}")
        self.buttons()
        self.check_current()
