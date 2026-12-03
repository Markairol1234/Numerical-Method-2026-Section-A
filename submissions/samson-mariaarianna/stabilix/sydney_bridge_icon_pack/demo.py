import sys
from PyQt6.QtWidgets import QApplication, QMainWindow, QToolBar, QLabel
from PyQt6.QtCore import Qt
from icon_registry import icon

class Demo(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Sydney Harbour Bridge Workbench — Icon Pack Demo")
        self.resize(1050, 180)
        bar = QToolBar("Workbench")
        bar.setMovable(False)
        bar.setIconSize(__import__("PyQt6.QtCore", fromlist=["QSize"]).QSize(22, 22))
        self.addToolBar(bar)

        items = [
            ("File", "file"), ("Model", "model"), ("View", "view"),
            ("Select", "select"), ("Display", "display"),
            ("Analysis", "analysis"), ("Results", "results"), ("Help", "help"),
        ]
        for label, key in items:
            action = bar.addAction(icon(key), label)
            action.setToolTip(label)

        bar.addSeparator()
        for label, key in [
            ("Fit View", "fit_view"), ("Reset View", "reset_view"),
            ("Isometric", "isometric"), ("Front", "front"),
            ("Side", "side"), ("Top", "top"),
            ("Member Groups", "member_groups"), ("Axis Triad", "axis_triad"),
            ("Restore Display", "restore_display"), ("Explorer", "explorer"),
            ("Tables", "tables"), ("Diagnostics", "diagnostics"),
        ]:
            bar.addAction(icon(key), label)

        self.setCentralWidget(QLabel("Preview the icons in your own ribbon layout."))
        self.setStyleSheet("""
            QMainWindow { background: #f4f6f9; }
            QToolBar { background: #17263d; border: none; spacing: 5px; padding: 5px; }
            QToolButton { color: #e8eef7; padding: 6px; border-radius: 4px; }
            QToolButton:hover { background: #29466b; }
        """)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Demo()
    window.show()
    sys.exit(app.exec())
