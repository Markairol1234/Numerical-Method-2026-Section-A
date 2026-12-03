"""SVG icon registry for the Sydney Harbour Bridge Workbench.

Requires PyQt6. Icons are loaded from the adjacent icons/ directory.
"""
from pathlib import Path
from PyQt6.QtGui import QIcon, QColor
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtCore import QSize

ICON_DIR = Path(__file__).resolve().parent / "icons"

# Key: stable identifier; value: SVG filename (without extension).
ICON_FILES = {
    "file": "file",
    "model": "model",
    "view": "view",
    "select": "select",
    "display": "display",
    "analysis": "analysis",
    "results": "results",
    "help": "help",
    "fit_view": "fit_view",
    "reset_view": "reset_view",
    "isometric": "isometric",
    "front": "front",
    "side": "side",
    "top": "top",
    "member_groups": "member_groups",
    "axis_triad": "axis_triad",
    "restore_display": "restore_display",
    "explorer": "explorer",
    "tables": "tables",
    "diagnostics": "diagnostics",
}

def icon(name: str) -> QIcon:
    """Return a QIcon for a registered icon key."""
    filename = ICON_FILES.get(name)
    if filename is None:
        raise KeyError(f"Unknown icon '{name}'. Available: {', '.join(ICON_FILES)}")
    path = ICON_DIR / f"{filename}.svg"
    if not path.is_file():
        raise FileNotFoundError(f"Icon asset not found: {path}")
    return QIcon(str(path))

def apply_icon(widget, name: str, size: int = 22) -> None:
    """Set an icon and standard size on a QAction or QAbstractButton."""
    widget.setIcon(icon(name))
    widget.setIconSize(QSize(size, size))

def set_toolbar_icon_size(toolbar, size: int = 22) -> None:
    toolbar.setIconSize(QSize(size, size))
