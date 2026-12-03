"""Modal analysis and response-spectrum setup (the instructor's 'Mode Shapes' / RSA workflow)."""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QSpinBox, QLineEdit, QComboBox, QCheckBox, QPushButton,
                             QTableWidget, QTableWidgetItem, QMessageBox, QGroupBox, QSizePolicy, QAbstractItemView)

from gg_solver import loads_io as LIO
from gg_solver.dynamics import SpectrumInput

SOILS = ["SA", "SB", "SC", "SD", "SE"]
NOTE = ("Mass is lumped at the nodes from the member self-weight and the selected load cases (like 'Mass from load cases SDL x 1'). "
        "Modes use the model stiffness including the dead-load cable tension; response spectrum = parametric design spectrum of the UBC-97 type "
        "(Ca, Cv, Ts = Cv/2.5Ca) with CQC modal combination; the spectrum constants are UNVERIFIED against the instructor-approved NSCP 2015 copy, "
        "and NSCP has no suspension-bridge seismic provisions.")


class ModalDialog(QDialog):
    showMode = pyqtSignal(int)
    runRequested = pyqtSignal(int)

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.setWindowTitle("Modal analysis and response spectrum")
        self.resize(1000, 760)
        lay = QVBoxLayout(self)
        note = QLabel(NOTE)
        note.setWordWrap(True)
        note.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay.addWidget(note)
        top = QHBoxLayout()
        # ---- mass source
        gm = QGroupBox("Mass source")
        fm = QVBoxLayout(gm)
        self.sw = QCheckBox("self-weight of the members")
        fm.addWidget(self.sw)
        self.t_cases = QTableWidget(0, 3)
        self.t_cases.setHorizontalHeaderLabels(["Load case", "Category", "Mass factor"])
        self.t_cases.horizontalHeader().setStretchLastSection(True)
        self.t_cases.setMinimumHeight(120)
        fm.addWidget(self.t_cases)
        top.addWidget(gm, 3)
        # ---- spectrum
        gs = QGroupBox("Design spectrum and modal combination")
        fs = QFormLayout(gs)
        self.n_modes = QSpinBox(); self.n_modes.setRange(1, 300)
        self.Z, self.Na, self.Nv, self.I, self.R = (QLineEdit() for _ in range(5))
        self.soil = QComboBox(); self.soil.addItems(SOILS)
        self.damp, self.scale, self.target = QLineEdit(), QLineEdit(), QLineEdit()
        for lab, w in (("Number of modes", self.n_modes), ("Seismic zone factor Z", self.Z), ("Soil profile", self.soil), ("Na (near-source)", self.Na),
                       ("Nv (near-source)", self.Nv), ("Importance I", self.I), ("R (1 = elastic, unscaled)", self.R), ("Damping ratio [%]", self.damp),
                       ("Scale factor", self.scale), ("Minimum base shear [kN] (blank = none)", self.target)):
            fs.addRow(lab, w)
        top.addWidget(gs, 2)
        lay.addLayout(top)
        b = QHBoxLayout()
        for text, fn in (("Apply settings", self._apply), ("Run modal analysis", self._run), ("Create response-spectrum cases (RSX, RSY, RSZ)", self._create),
                         ("Remove response-spectrum cases", self._remove)):
            btn = QPushButton(text); btn.clicked.connect(fn); b.addWidget(btn)
        lay.addLayout(b)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.t_modes = QTableWidget(0, 10)
        self.t_modes.setHorizontalHeaderLabels(["Mode", "T [s]", "f [Hz]", "w [rad/s]", "Mass X [%]", "Mass Y [%]", "Mass Z [%]", "Cum. X [%]", "Cum. Y [%]", "Cum. Z [%]"])
        self.t_modes.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.t_modes.horizontalHeader().setStretchLastSection(True)
        self.t_modes.itemDoubleClicked.connect(self._show)
        lay.addWidget(self.t_modes, 1)
        lay.addWidget(QLabel("Double-click a mode to display its shape in the structural view (Deflected)."))
        self.refresh()

    def refresh(self):
        P = self.project
        src = P._mass_source()
        self.sw.setChecked(bool(src["self_weight"]))
        self.t_cases.setRowCount(0)
        for cid, c in P.model.cases.items():
            if c.spectrum:
                continue
            r = self.t_cases.rowCount(); self.t_cases.insertRow(r)
            a = QTableWidgetItem(f"{cid}: {c.name}"); a.setData(Qt.ItemDataRole.UserRole, cid); a.setFlags(a.flags() & ~Qt.ItemFlag.ItemIsEditable)
            b = QTableWidgetItem(c.category); b.setFlags(b.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.t_cases.setItem(r, 0, a); self.t_cases.setItem(r, 1, b); self.t_cases.setItem(r, 2, QTableWidgetItem(f"{src['cases'].get(cid, 0.0):g}"))
        s = P.spectrum
        self.n_modes.setValue(P.n_modes)
        self.Z.setText(f"{s.Z:g}"); self.soil.setCurrentText(s.soil); self.Na.setText(f"{s.Na:g}"); self.Nv.setText(f"{s.Nv:g}"); self.I.setText(f"{s.I:g}")
        self.R.setText(f"{s.R:g}"); self.damp.setText(f"{s.damping * 100:g}"); self.scale.setText(f"{s.scale:g}")
        self.target.setText("" if not s.target_base_shear else f"{P.units.to_display('force', s.target_base_shear):g}")
        self.t_modes.setRowCount(0)
        md = P.modal
        if md is not None and not P.modal_stale():
            for k in range(md.n_modes):
                r = self.t_modes.rowCount(); self.t_modes.insertRow(r)
                vals = [k + 1, md.period[k], md.freq[k], md.omega[k]] + [100 * md.ratio[d][k] for d in "XYZ"] + [100 * md.cum_ratio[d][k] for d in "XYZ"]
                for c_, v in enumerate(vals):
                    self.t_modes.setItem(r, c_, QTableWidgetItem(str(v) if c_ == 0 else f"{v:.4f}" if c_ < 4 else f"{v:.2f}"))
            self.status.setText(f"{md.n_modes} modes: {md.mass_total:,.1f} t at {md.n_mass_nodes} nodes ({md.mass_description}).")
        else:
            self.status.setText("No current modal results: 'Run modal analysis' (or Solve after creating the response-spectrum cases).")

    def _spectrum(self):
        tgt = self.target.text().strip()
        return SpectrumInput(Z=LIO.num(self.Z.text(), "Z"), soil=self.soil.currentText(), Na=LIO.num(self.Na.text(), "Na"), Nv=LIO.num(self.Nv.text(), "Nv"),
                             I=LIO.num(self.I.text(), "I"), R=max(LIO.num(self.R.text(), "R"), 1e-9), damping=LIO.num(self.damp.text(), "damping") / 100.0,
                             scale=LIO.num(self.scale.text(), "scale"),
                             target_base_shear=(self.project.units.from_display("force", LIO.num(tgt, "minimum base shear")) if tgt else None))

    def _guarded(self, fn):
        try:
            fn()
        except (ValueError, KeyError) as ex:
            QMessageBox.warning(self, "Cannot apply", str(ex))
            return False
        return True

    def _apply(self):
        def go():
            P = self.project
            cases = {}
            for r in range(self.t_cases.rowCount()):
                f = LIO.num(self.t_cases.item(r, 2).text(), "mass factor")
                if f:
                    cases[self.t_cases.item(r, 0).data(Qt.ItemDataRole.UserRole)] = f
            if not cases and not self.sw.isChecked():
                raise ValueError("the mass source is empty: tick the self-weight or give a load case a mass factor")
            P.set_mass_source(cases, self.sw.isChecked())
            P.n_modes = self.n_modes.value()
            P.model.analysis_settings.setdefault("modal", {})["n_modes"] = P.n_modes
            P.set_spectrum_input(self._spectrum())
        if self._guarded(go):
            self.refresh()

    def _run(self):
        self._apply()
        self.runRequested.emit(self.n_modes.value())

    def _create(self):
        def go():
            self.project.enable_response_spectrum(self._spectrum())
            QMessageBox.information(self, "Response-spectrum cases", "Cases RSX/RSY/RSZ (+ and -) and the E combinations were created.\nPress Solve (F5): it runs the modal analysis, "
                                    "the CQC combination and all combinations.")
        if self._guarded(go):
            self.refresh()

    def _remove(self):
        self.project.remove_response_spectrum()
        self.refresh()

    def _show(self, item):
        self.showMode.emit(item.row() + 1)


from . import diagnostics  # noqa: E402
diagnostics.wrap_class(ModalDialog, skip=("__init__", "_guarded", "_spectrum"))
