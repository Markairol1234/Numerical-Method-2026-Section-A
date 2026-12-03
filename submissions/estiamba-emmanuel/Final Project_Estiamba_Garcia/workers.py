"""Background solve so the GUI stays responsive and a solver failure can never take the window down."""
from __future__ import annotations

import traceback

from PyQt6.QtCore import QThread, pyqtSignal

from . import diagnostics


class SolveWorker(QThread):
    progress = pyqtSignal(int, int, str)
    finishedOk = pyqtSignal()
    failed = pyqtSignal(str, str)                  # summary, full traceback

    def __init__(self, project, then_check=False, only_cases=None, parent=None):
        super().__init__(parent)
        self.project, self.then_check, self.only_cases = project, then_check, only_cases

    def run(self):
        try:
            self.project.solve(progress=lambda i, n, name: self.progress.emit(i, n, name), only_cases=self.only_cases)
            if self.then_check and not self.only_cases:
                self.project.run_checks()
            self.finishedOk.emit()
        except Exception as ex:                    # ModelError (unstable / invalid model), numerical failure, MemoryError ...
            tb = traceback.format_exc()
            diagnostics.log_text(f"solve failed\n{tb}")
            self.failed.emit(f"{type(ex).__name__}: {ex}", tb)


class ModalWorker(QThread):
    """Modal analysis in the background (can take seconds on the 3D bridge)."""
    finishedOk = pyqtSignal()
    failed = pyqtSignal(str, str)

    def __init__(self, project, n_modes, parent=None):
        super().__init__(parent)
        self.project, self.n_modes = project, n_modes

    def run(self):
        try:
            self.project.run_modal(self.n_modes)
            self.finishedOk.emit()
        except Exception as ex:
            tb = traceback.format_exc()
            diagnostics.log_text(f"modal analysis failed\n{tb}")
            self.failed.emit(f"{type(ex).__name__}: {ex}", tb)
