"""View-cube orientation grid for the View tab (Phase 3.1A).

Original artwork drawn with QPainter (no image files): a small cube in a
fixed oblique projection, with the faces that the camera actually sees in
each view filled in signal blue.  Those faces are derived from the same
camera_direction() the camera adapter uses, so an icon cannot disagree with
its view.  Each button only calls the workbench's show_view(name).
"""
from __future__ import annotations

from functools import lru_cache
from typing import Callable, Dict, List, Tuple

import numpy as np
from PyQt6.QtCore import QPointF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QFrame, QGridLayout, QLabel, QToolButton, QVBoxLayout

import workbench_camera as wcam
import workbench_theme as theme

ICON = 16                       # logical icon size (px)
BUTTON = QSize(24, 18)          # three rows fit the existing 104 px ribbon
FACE_THRESHOLD = 0.3            # a face is "seen" if normal . camera_dir > this

# Outward face normals of the model-aligned cube.
FACES: Dict[str, np.ndarray] = {"+x": np.array([1, 0, 0]), "-x": np.array([-1, 0, 0]),
                                "+y": np.array([0, 1, 0]), "-y": np.array([0, -1, 0]),
                                "+z": np.array([0, 0, 1]), "-z": np.array([0, 0, -1])}
# Faces facing the icon's own (fixed) drawing direction; the rest are drawn
# as hidden ("glass") faces behind them.
ICON_FRONT_FACES = ("-y", "+x", "+z")


def seen_faces(view: str) -> Tuple[str, ...]:
    v = wcam.VIEWS[view]
    d = wcam.camera_direction(v["azimuth"], v["elevation"])
    return tuple(k for k, n in FACES.items() if float(n @ d) > FACE_THRESHOLD)


def _face_vertices(face: str) -> List[Tuple[int, int, int]]:
    axis = "xyz".index(face[1])
    val = 1 if face[0] == "+" else 0
    others = [i for i in range(3) if i != axis]
    out = []
    for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
        p = [0, 0, 0]
        p[axis], p[others[0]], p[others[1]] = val, a, b
        out.append(tuple(p))
    return out


def _project(p, s: float, origin: Tuple[float, float]) -> QPointF:
    # oblique projection: X right, Z up, Y back (up-right)
    x, y, z = p
    return QPointF(origin[0] + s * x + 0.5 * s * y, origin[1] - s * z - 0.42 * s * y)


def draw_cube(faces: Tuple[str, ...], size: int = ICON, dpr: float = 1.0) -> QPixmap:
    pm = QPixmap(int(round(size * dpr)), int(round(size * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    s = (size - 2.5) / 1.5
    origin = (1.0, size - 1.0)
    signal, steel, cool = QColor(theme.SIGNAL), QColor(theme.STEEL), QColor(theme.COOL)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    def poly(face):
        return QPolygonF([_project(v, s, origin) for v in _face_vertices(face)])

    hidden = [f for f in FACES if f not in ICON_FRONT_FACES]
    # 1. hidden edges, dashed (seen through the glass)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(theme.BORDER_STRONG), 0.8, Qt.PenStyle.DashLine))
    for f in hidden:
        p.drawPolygon(poly(f))
    # 2. near faces: seen faces solid signal blue; others light glass with
    #    simple shading (top lightest, right side darkest)
    shade = {"+z": 70, "-y": 110, "+x": 150}
    for f in ICON_FRONT_FACES:
        if f in faces:
            p.setBrush(signal)
        else:
            c = QColor(cool).darker(100 + shade[f] // 10)
            c.setAlpha(shade[f])
            p.setBrush(c)
        p.setPen(QPen(steel, 1.1))
        p.drawPolygon(poly(f))
    # 3. seen faces on the far side (opposite side, bottom, back): drawn over
    #    the glass as a translucent signal-blue face with a dashed outline
    for f in hidden:
        if f in faces:
            c = QColor(signal)
            c.setAlpha(165)
            p.setBrush(c)
            p.setPen(QPen(QColor(theme.NAVY), 1.0, Qt.PenStyle.DashLine))
            p.drawPolygon(poly(f))
    p.end()
    return pm


@lru_cache(maxsize=None)
def cube_icon(view: str, size: int = ICON) -> QIcon:
    icon = QIcon()
    faces = seen_faces(view)
    for dpr in (1.0, 1.25, 1.5, 2.0):
        icon.addPixmap(draw_cube(faces, size, dpr))
    return icon


def draw_fit(size: int = 20, dpr: float = 1.0) -> QPixmap:
    """Fit View: a plain cube inside four steel-blue corner brackets."""
    pm = QPixmap(int(round(size * dpr)), int(round(size * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    inner = draw_cube((), int(size * 0.62), dpr)
    off = (size - size * 0.62) / 2
    p.drawPixmap(QPointF(off, off), inner)
    p.setPen(QPen(QColor(theme.SIGNAL), 1.6))
    a, m = size * 0.28, 1.0
    for (x, y, dx, dy) in ((m, m, 1, 1), (size - m, m, -1, 1), (m, size - m, 1, -1),
                           (size - m, size - m, -1, -1)):
        p.drawLine(QPointF(x, y), QPointF(x + dx * a, y))
        p.drawLine(QPointF(x, y), QPointF(x, y + dy * a))
    p.end()
    return pm


@lru_cache(maxsize=None)
def fit_icon(size: int = 20) -> QIcon:
    icon = QIcon()
    for dpr in (1.0, 1.25, 1.5, 2.0):
        icon.addPixmap(draw_fit(size, dpr))
    return icon


def tooltip(view: str) -> str:
    v = wcam.VIEWS[view]
    return f"{v['label']} — {v['tip']}"


class ViewCubeGroup(QFrame):
    """Ribbon group with the 3 x 3 orientation grid.  on_view(name) is the
    workbench's show_view."""

    def __init__(self, on_view: Callable[[str], object], title: str = "View Orientation"):
        super().__init__()
        self.setObjectName("ribbonGroup")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 0)
        outer.setSpacing(0)
        grid = QGridLayout()
        grid.setHorizontalSpacing(1)
        grid.setVerticalSpacing(0)          # 3 x 18 px rows fit the 104 px ribbon
        grid.setContentsMargins(0, 0, 0, 0)
        self.buttons: Dict[str, QToolButton] = {}
        for r, row in enumerate(wcam.VIEW_GRID):
            for c, name in enumerate(row):
                b = QToolButton()
                b.setObjectName("viewCube")
                b.setIcon(cube_icon(name))
                b.setIconSize(QSize(ICON, ICON))
                b.setFixedSize(BUTTON)
                b.setAutoRaise(True)
                b.setToolTip(tooltip(name))
                b.setAccessibleName(wcam.VIEWS[name]["label"])
                b.setProperty("viewName", name)
                b.setProperty("available", True)
                b.clicked.connect(lambda _=False, n=name: on_view(n))
                grid.addWidget(b, r, c)
                self.buttons[name] = b
        outer.addLayout(grid)
        outer.addStretch(1)
        cap = QLabel(title)
        cap.setObjectName("ribbonGroupTitle")
        cap.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        outer.addWidget(cap)
