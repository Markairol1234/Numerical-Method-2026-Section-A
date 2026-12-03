"""Allocate a stable client-area rectangle to the existing VisPy widgets."""
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtWidgets import QDockWidget, QWidget


def client_rect(widget, window):
    return QRect(widget.mapTo(window, QPoint()), widget.size())


def float_tool_docks(window):
    """Remove tool panels from QMainWindow's central size negotiation."""
    for dock in window.findChildren(QDockWidget):
        if window.dockWidgetArea(dock) == Qt.DockWidgetArea.NoDockWidgetArea:
            continue
        hidden = dock.isHidden()
        dock.setFloating(True)
        dock.setAllowedAreas(Qt.DockWidgetArea.NoDockWidgetArea)
        if hidden:
            dock.hide()


class FixedViewportRegion:
    def __init__(self, window, layouts):
        self.window = window
        self.layouts = layouts
        self.rect = None
        self.original_rects = []

    def lock(self, rect, original_rects):
        if self.rect is not None or rect.isEmpty():
            return
        self.rect = QRect(rect)
        self.original_rects = [QRect(value) for value in original_rects]
        for native, layout in self.layouts:
            # Keep each native widget in its original parent and GL context.
            parent = native.parentWidget()
            index = layout.indexOf(native)
            if index >= 0:
                spacer = QWidget(parent)
                spacer.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                layout.replaceWidget(native, spacer, Qt.FindChildOption.FindDirectChildrenOnly)
            native.setFixedSize(rect.size())
            native.move(parent.mapFrom(self.window, rect.topLeft()))
            native.raise_()
        # Preserve room for the canvas even when a smaller window is requested.
        minimum = self.window.minimumSize()
        minimum.setWidth(max(minimum.width(), rect.right() + 1))
        minimum.setHeight(max(minimum.height(), rect.bottom() + 1))
        self.window.setMinimumSize(minimum)
