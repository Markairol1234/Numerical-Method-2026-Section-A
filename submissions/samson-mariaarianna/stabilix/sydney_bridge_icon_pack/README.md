# Sydney Harbour Bridge Workbench — PyQt6 Icon Pack

A compact set of 20 consistent, outline-style SVG icons for the top menu and ribbon shown in your screenshot.

## Contents

- `icons/` — 20 SVG files (24×24, `currentColor`, transparent background)
- `icon_registry.py` — central PyQt6 icon loader and mapping
- `demo.py` — small runnable toolbar demo
- `requirements.txt` — PyQt6 dependency

## Install

```bash
pip install -r requirements.txt
```

If PyQt6 is already installed, no additional package is required. SVG support is provided by `PyQt6.QtSvg`.

## Add to your existing project

Copy the whole `sydney_bridge_icon_pack` folder into your project, or copy `icons/` and `icon_registry.py` beside your main Python file.

```python
from PyQt6.QtCore import QSize
from icon_registry import icon, apply_icon

# For a QToolButton or QPushButton:
self.fit_view_button.setIcon(icon("fit_view"))
self.fit_view_button.setIconSize(QSize(22, 22))

# For a QAction:
self.action_analysis.setIcon(icon("analysis"))

# If you have a QToolBar:
self.toolbar.setIconSize(QSize(22, 22))
```

### Ribbon mapping

```python
from icon_registry import icon

RIBBON_ICONS = {
    "File": "file",
    "Model": "model",
    "View": "view",
    "Select": "select",
    "Display": "display",
    "Analysis": "analysis",
    "Results": "results",
    "Help": "help",
    "Fit View": "fit_view",
    "Reset View": "reset_view",
    "Isometric": "isometric",
    "Front": "front",
    "Side": "side",
    "Top": "top",
    "Member Groups": "member_groups",
    "Show Axis Triad": "axis_triad",
    "Restore Display": "restore_display",
    "Explorer": "explorer",
    "Tables": "tables",
    "Diagnostics": "diagnostics",
}

# Example for an existing QAction dictionary:
# for label, action in self.actions_by_label.items():
#     key = RIBBON_ICONS.get(label)
#     if key:
#         action.setIcon(icon(key))
```

## Suggested appearance

```python
# Dark navy ribbon / light icons:
self.toolbar.setStyleSheet("""
    QToolBar { background: #17263d; border: none; spacing: 6px; }
    QToolButton { color: #e8eef7; padding: 6px; border-radius: 4px; }
    QToolButton:hover { background: #29466b; }
    QToolButton:checked { background: #315f91; }
""")
```

The SVG files use `stroke="currentColor"`. Qt's SVG rendering may not inherit a widget stylesheet color consistently on every platform. If the icons appear black, open the SVG files and replace `currentColor` with a fixed color such as `#e8eef7` (light) or `#26384f` (dark), or keep separate light/dark asset folders.

## Run the demo

```bash
python demo.py
```

## Icon keys

`file`, `model`, `view`, `select`, `display`, `analysis`, `results`, `help`, `fit_view`, `reset_view`, `isometric`, `front`, `side`, `top`, `member_groups`, `axis_triad`, `restore_display`, `explorer`, `tables`, `diagnostics`.

These are original, simple SVG assets included in this package, not copied from a third-party icon font. You can recolor and modify them to match your application.
