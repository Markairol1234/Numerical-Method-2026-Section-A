"""core/analysis_worker.py

Background analysis execution.

Runs static / modal analysis off the GUI thread using
:class:`analysis.frame3d_adapter`.  Results are delivered to the GUI thread
via Qt signals.  Revision tracking ensures a stale worker never overwrites a
newer model's results.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

from PyQt6.QtCore import QObject, QThread, pyqtSignal, pyqtSlot

from analysis.frame3d_adapter import solve_static, solve_modal, AnalysisResult
from core.structural_model import StructuralModel


class AnalysisKind(Enum):
    STATIC = "static"
    MODAL = "modal"
    MOVING = "moving"
    SPECTRUM = "spectrum"


class AnalysisWorker(QObject):
    """Worker object moved to a QThread."""

    started = pyqtSignal(str)            # kind
    finished = pyqtSignal(object)        # AnalysisResult
    error = pyqtSignal(str)              # message
    progress = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._model: Optional[StructuralModel] = None
        self._kind: Optional[AnalysisKind] = None
        self._n_modes: int = 5
        self._revision: int = -1
        self._abort: bool = False

    # ------------------------------------------------------------ job submission
    def submit(self, model: StructuralModel, kind: AnalysisKind,
               n_modes: int = 5) -> None:
        self._model = model
        self._kind = kind
        self._n_modes = n_modes
        self._revision = model.revision
        self._abort = False

    def abort(self) -> None:
        self._abort = True

    def is_stale(self, model: StructuralModel) -> bool:
        return self._revision != model.revision

    # ------------------------------------------------------------ execution
    @pyqtSlot()
    def run(self) -> None:
        if self._model is None or self._kind is None:
            return
        try:
            if self.is_stale(self._model):
                self.progress.emit("model changed since submit; re-checking revision")
            self.started.emit(self._kind.value)
            if self._abort:
                self.error.emit("Calculation cancelled.")
                return
            if self._kind == AnalysisKind.STATIC:
                result = solve_static(self._model)
            elif self._kind == AnalysisKind.MOVING:
                from core.vehicle_analysis import solve_vehicle
                result = solve_vehicle(self._model, self._model.vehicle, self.progress.emit, lambda: self._abort)
            elif self._kind == AnalysisKind.SPECTRUM:
                from core.response_spectrum import solve_response_spectrum
                result = solve_response_spectrum(
                    self._model, self._model.response_spectrum, self._n_modes, self._model.spectrum_lumped_masses,
                    getattr(self._model, "extreme_event_gravity", None))
            else:
                result = solve_modal(self._model, self._n_modes)
            if self._abort:
                self.error.emit("Calculation cancelled.")
                return
            if self.is_stale(self._model):
                # A newer model arrived while we solved: discard, do not emit.
                self.error.emit("Inputs changed during analysis. Recalculate.")
                return
            self.finished.emit(result)
        except Exception as exc:  # noqa: BLE001 - surfaced to GUI thread
            self.error.emit(str(exc))


class AnalysisRunner:
    """Manages a QThread + AnalysisWorker pair."""

    def __init__(self) -> None:
        self._thread = QThread()
        self._worker = AnalysisWorker()
        self._worker.moveToThread(self._thread)
        self._thread.start()
        self._busy: bool = False

    def is_busy(self) -> bool:
        return self._busy

    def run(self, model: StructuralModel, kind: AnalysisKind,
            n_modes: int = 5,
            on_started=None, on_finished=None, on_error=None,
            on_progress=None) -> None:
        if self._busy:
            raise RuntimeError("analysis already running")
        self._busy = True
        if on_started:
            self._worker.started.connect(on_started)
        if on_finished:
            self._worker.finished.connect(lambda r: self._done(r, on_finished))
        if on_error:
            self._worker.error.connect(lambda m: self._failed(m, on_error))
        if on_progress:
            self._worker.progress.connect(on_progress)
        self._worker.submit(model, kind, n_modes)
        # Invoke run() on the worker's thread.
        from PyQt6.QtCore import QMetaObject, Qt
        QMetaObject.invokeMethod(self._worker, "run",
                                 Qt.ConnectionType.QueuedConnection)

    def _done(self, result: AnalysisResult, callback) -> None:
        self._busy = False
        self._disconnect()
        callback(result)

    def _failed(self, message: str, callback) -> None:
        self._busy = False
        self._disconnect()
        callback(message)

    def _disconnect(self) -> None:
        # Disconnect each signal independently: a single failure must not
        # leave the other connections (notably ``finished``) in place,
        # otherwise a later run delivers its result to a stale callback.
        for sig in (self._worker.started, self._worker.finished,
                    self._worker.error, self._worker.progress):
            try:
                sig.disconnect()
            except TypeError:  # nothing connected to this signal
                pass
            except RuntimeError:  # signal already destroyed
                pass

    def abort(self) -> None:
        if self._busy:
            self._worker.abort()

    def stop(self) -> None:
        self._worker.abort()
        self._thread.quit()
        self._thread.wait()
