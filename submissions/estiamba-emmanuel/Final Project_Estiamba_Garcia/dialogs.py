"""Report / table dialogs: the 'Member Detail Report' popup (code check, derivations, diagrams) and generic result tables."""
from __future__ import annotations

from PyQt6.QtCore import Qt, QByteArray
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QTextBrowser, QPushButton, QCheckBox, QLabel, QFileDialog, QMessageBox,
                             QTableWidget, QTableWidgetItem, QComboBox)

try:
    from PyQt6.QtSvg import QSvgRenderer
    HAVE_SVG = True
except Exception:                                   # pragma: no cover
    HAVE_SVG = False
try:
    from PyQt6.QtPrintSupport import QPrinter, QPrintDialog
    HAVE_PRINT = True
except Exception:                                   # pragma: no cover
    HAVE_PRINT = False

from gg_solver import report as R, export as X


class SvgBrowser(QTextBrowser):
    """QTextBrowser that renders the report's SVG diagrams (served as image resources)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.svgs = {}
        self._cache = {}

    def loadResource(self, rtype, url):
        name = url.toString()
        if name in self.svgs and HAVE_SVG:
            if name not in self._cache:
                r = QSvgRenderer(QByteArray(self.svgs[name].encode("utf-8")))
                size = r.defaultSize()
                img = QImage(size.width() * 2, size.height() * 2, QImage.Format.Format_ARGB32)
                img.setDevicePixelRatio(2.0)                              # sharp, but laid out at the logical 330 x 150 size
                img.fill(0xFFFFFFFF)
                p = QPainter(img)
                r.render(p)
                p.end()
                self._cache[name] = img
            return self._cache[name]
        return super().loadResource(rtype, url)


class ReportDialog(QDialog):
    def __init__(self, project, kind, ident, parent=None, loading="Envelope"):
        super().__init__(parent)
        self.project, self.kind, self.ident = project, kind, ident
        self.loading = QComboBox()
        self.loading.addItem("Envelope", "Envelope")
        for k, lab in project.result_keys():
            self.loading.addItem(lab, k)
        self.loading.setCurrentIndex(max(0, self.loading.findData(loading)))
        self.loading.currentIndexChanged.connect(self.refresh)
        self.setWindowTitle("Member Detail Report" if kind == "member" else "Node Report" if kind == "node" else "Calculation Report")
        self.resize(1120, 820)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.prev_btn, self.next_btn = QPushButton("<"), QPushButton(">")
        self.title = QLabel("")
        self.title.setMinimumWidth(180)
        self.loading.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.loading.setMinimumContentsLength(22)
        self.expanded = QCheckBox("Code Check Expanded")
        self.expanded.setChecked(False)                      # like the instructor's report: derivations on demand
        self.expanded.toggled.connect(self.refresh)
        if kind == "member":
            for b in (self.prev_btn, self.next_btn):
                b.setFixedWidth(30)
            self.prev_btn.clicked.connect(lambda: self.step(-1))
            self.next_btn.clicked.connect(lambda: self.step(1))
            top.addWidget(self.prev_btn); top.addWidget(self.next_btn)
        top.addWidget(self.title, 1)
        if kind in ("member", "node"):
            top.addWidget(QLabel("Loading"))
            top.addWidget(self.loading)
        if kind == "member":
            top.addWidget(self.expanded)
        lay.addLayout(top)
        self.browser = SvgBrowser()
        lay.addWidget(self.browser, 1)
        bottom = QHBoxLayout()
        self.add_cb = QCheckBox("Add to Full Report")
        self.add_cb.setChecked(kind == "member" and ident in project.report_members)
        self.add_cb.toggled.connect(self._toggle_add)
        if kind == "member":
            bottom.addWidget(self.add_cb)
        bottom.addStretch(1)
        for text, slot in (("Print", self.print_), ("Save HTML", self.save_html), ("Close", self.close)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            bottom.addWidget(b)
        lay.addLayout(bottom)
        self.refresh()

    def refresh(self, *_):
        P = self.project
        try:
            if self.kind == "member":
                html, imgs = R.member_report(P, self.ident, expanded=self.expanded.isChecked(), svg_mode="img" if HAVE_SVG else "inline",
                                             loading=self.loading.currentData() or "Envelope")
                m = P.model.members[self.ident]
                ids = sorted(P.model.members)
                self.title.setText(f"{(m.group or 'MEMBER').upper()}-{self.ident}   ({ids.index(self.ident) + 1} of {len(ids)})")
            elif self.kind == "node":
                html, imgs = R.node_report(P, self.ident, loading=self.loading.currentData() or "Envelope")
                self.title.setText(f"Node {self.ident}")
            else:
                html, imgs = R.full_report(P), {}
                self.title.setText(P.model.name)
        except Exception as ex:                                   # never let a report error kill the app
            html, imgs = f"<h3>Report could not be built</h3><pre>{ex}</pre>", {}
        self.browser.svgs, self.browser._cache = imgs, {}
        self.browser.setHtml(html)

    def step(self, d):
        ids = sorted(self.project.model.members)
        k = ids.index(self.ident) + d
        if 0 <= k < len(ids):
            self.ident = ids[k]
            self.add_cb.blockSignals(True)
            self.add_cb.setChecked(self.ident in self.project.report_members)
            self.add_cb.blockSignals(False)
            self.refresh()

    def _toggle_add(self, on):
        rm = self.project.report_members
        if on and self.ident not in rm:
            rm.append(self.ident)
        elif not on and self.ident in rm:
            rm.remove(self.ident)

    def print_(self):
        if not HAVE_PRINT:
            QMessageBox.information(self, "Print", "Qt print support is not installed: use Save HTML and print from a browser.")
            return
        pr = QPrinter()
        dlg = QPrintDialog(pr, self)
        if dlg.exec():
            self.browser.document().print(pr)

    def save_html(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save HTML", f"{self.kind}_{self.ident or 'report'}.html", "HTML (*.html)")
        if not path:
            return
        if self.kind == "member":
            X.export_member_report_html(self.project, self.ident, path, self.expanded.isChecked(), self.loading.currentData() or "Envelope")
        elif self.kind == "node":
            open(path, "w", encoding="utf-8").write(R.node_report(self.project, self.ident, loading=self.loading.currentData() or "Envelope")[0])
        else:
            X.export_report_html(self.project, path)


class TableDialog(QDialog):
    def __init__(self, title, headers, rows, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 600)
        lay = QVBoxLayout(self)
        t = QTableWidget(len(rows), len(headers))
        t.horizontalHeader().setStretchLastSection(True)
        t.setWordWrap(False)
        t.setHorizontalHeaderLabels([str(h) for h in headers])
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                if hasattr(v, "item"):
                    v = v.item()
                t.setItem(r, c, QTableWidgetItem(f"{v:,.4f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)))
        t.setSortingEnabled(True)
        t.resizeColumnsToContents()
        lay.addWidget(t)
        b = QPushButton("Close")
        b.clicked.connect(self.close)
        lay.addWidget(b)


from . import diagnostics  # noqa: E402
diagnostics.wrap_class(ReportDialog)
