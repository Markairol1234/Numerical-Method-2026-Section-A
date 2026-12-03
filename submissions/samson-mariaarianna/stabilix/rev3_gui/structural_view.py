"""Local compatibility shim for the REV03 GUI adapter package.

The unchanged REV03 dashboard file ``rev3_dashboard_v27.py`` imports this
module at load time (line 29)::

    from rev3_gui.structural_view import StructuralViewport

On the original development machine that module lived inside the REV03
project folder (``C:\\Users\\Maria Arianna\\Desktop\\rev03\\rev3_gui``),
which is not present on this computer.  ``bridge_dashboard.py`` replaces
the REV03 3D viewport with this project's own ``bridge_viewer`` canvas, so
this shim only needs to let the unchanged dashboard file build its UI.

``StructuralViewport`` here is a plain, hidden ``QWidget``:
  * ``rev3_dashboard_v27.py`` constructs it under a best-effort
    ``try/except``, hides it and adds it to the centre layout;
  * ``bridge_dashboard._embed_bridge_viewer`` (bridge_dashboard.py) replaces
    it with the bridge viewer's canvas and keeps it hidden.

No REV03 solver, model database or engineering logic exists in this shim and
nothing is imported from it.  If the real REV03 folder becomes available on
this machine, point ``REV03_DIR`` at it (its ``rev3_gui`` then takes
precedence over this shim) or delete this folder.
"""
from __future__ import annotations

from PyQt6.QtWidgets import QWidget


class StructuralViewport(QWidget):
    """Inert stand-in for the REV03 cube 3D viewport (unused by the dashboard).

    Provides the small API surface the unchanged REV03 dashboard uses so no
    other REV03 UI code has to change.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.hide()

    def select_node(self, item_id):  # noqa: ARG002 - dashboard API parity
        """No-op: the REV03 viewport is replaced by bridge_viewer."""

    def select_member(self, item_id):  # noqa: ARG002
        """No-op: the REV03 viewport is replaced by bridge_viewer."""

    def clear_selection(self):
        """No-op: the REV03 viewport is replaced by bridge_viewer."""