"""Animated progress dialog for structural load calculations."""
from math import sin, tau

from PyQt6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QDialog, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget


class BridgeAnimation(QWidget):
    def __init__(self, parent=None, *, compact=False):
        super().__init__(parent)
        if compact:
            self.setFixedSize(104, 33)
            self.setAccessibleName("Bridge Solver logo")
            self.setToolTip("Bridge Solver")
        else:
            self.setMinimumHeight(126)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.update)

    def showEvent(self, event):
        self.clock.start()
        self.timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.width() / 400, self.height() / 126)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#0d263e"))
        painter.drawRoundedRect(QRectF(0, 0, 400, 126), 10, 10)
        phase = (self.clock.elapsed() % 3200) / 3200 if self.clock.isValid() else .47
        painter.setPen(QPen(QColor("#315f7e"), 1.5))
        for x in range(18, 380, 24):
            y = 111 + 2 * sin(tau * (x / 95 - phase))
            painter.drawLine(QPointF(x, y), QPointF(x + 14, y))
        painter.setPen(QPen(QColor("#81c9f4"), 2))
        for x in range(75, 326, 25):
            arch_z = 98 - 76 * (1 - ((x - 200) / 150) ** 2)
            painter.drawLine(QPointF(x, arch_z), QPointF(x, 82))
        arch = QPainterPath(QPointF(50, 98))
        arch.quadTo(200, -54, 350, 98)
        painter.setPen(QPen(QColor("#bdeaff"), 3))
        painter.drawPath(arch)
        painter.drawLine(QPointF(33, 82), QPointF(367, 82))
        truck_x = 33 + phase * 309
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffc46b"))
        painter.drawRoundedRect(QRectF(truck_x, 69, 18, 10), 2, 2)
        painter.drawRoundedRect(QRectF(truck_x + 18, 72, 8, 7), 2, 2)
        painter.setBrush(QColor("#071623"))
        for x in (truck_x + 5, truck_x + 21):
            painter.drawEllipse(QPointF(x, 79), 3, 3)



def bridge_window_icon():
    logo = BridgeAnimation()
    logo.setFixedSize(128, 64)
    return QIcon(logo.grab())


class LoadCalculationDialog(QDialog):
    def __init__(self, parent, cancel):
        super().__init__(parent)
        self.request_cancel = cancel
        self.setWindowTitle("Bridge load calculations")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumWidth(390)
        layout = QVBoxLayout(self)
        layout.addWidget(BridgeAnimation(self))
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.progress = QProgressBar()
        layout.addWidget(self.progress)
        self.cancel = QPushButton("Cancel calculation")
        self.cancel.clicked.connect(self.reject)
        layout.addWidget(self.cancel, alignment=Qt.AlignmentFlag.AlignRight)

    def show_case(self, name, position=0, total=0):
        self.progress.setRange(0, total)
        self.progress.setValue(max(0, position - 1))
        self.cancel.setEnabled(True)
        self.set_progress(f"Case {position} of {total}  |  {name}" if total else f"Solving {name}")
        self.show()

    def set_progress(self, text):
        if self.cancel.isEnabled():
            self.message.setText(text)

    def reject(self):
        if self.cancel.isEnabled():
            self.cancel.setEnabled(False)
            self.message.setText("Cancelling calculation...")
            self.request_cancel()
