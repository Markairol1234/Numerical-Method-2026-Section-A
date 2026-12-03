"""Display controls for the bridge workbench (Phase 3.2).

Visualisation only.  The source model (BridgeData / SceneData arrays) is
never modified: hidden members are left out of the *draw buffers* of the
viewer's public visuals (lines, nodes, supports, node/member labels), which
are rebuilt from filtered copies of the source arrays.  Filtering, rather than
a transparent colour, keeps hidden lines from writing depth over visible ones.

Shared nodes: a node is drawn while at least one of its members is visible
(nodes with no members at all are always drawn).  Support markers follow
their node.

Axis triad: the protected viewer adds it as one Line plus three Text visuals
("X", "Y", "Z") without keeping references.  They are identified here by
matching their data against the viewer's public axis_triad(); only those four
visuals are toggled.  If they cannot be identified exactly, the triad toggle
is disabled instead of hiding anything else.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
                             QPushButton, QStyle, QToolButton, QVBoxLayout, QWidget,
                             QWidgetAction)

import workbench_theme as theme

# Marker styles exactly as created by bridge_viewer/viewer.py (read-only copy;
# Markers.set_data needs the full style again when its positions change).
NODE_STYLE = dict(size=3, face_color=(0.2, 0.2, 0.2, 1), edge_width=0)
SUPPORT_STYLE = dict(size=14, symbol="square", face_color=(1, 1, 1, 0),
                     edge_color=(0.85, 0, 0, 1), edge_width=2)


def find_axis_triad(viewer, sd) -> Optional[list]:
    """The viewer's triad visuals [Line, Text X, Text Y, Text Z], or None."""
    from bridge_viewer.scene_data import axis_triad
    pts, length = axis_triad(sd)
    line, texts = None, {}
    for child in viewer.view.scene.children:
        name = type(child).__name__
        if name == "Line" and child is not viewer.lines:
            pos = getattr(child, "pos", None)
            if pos is not None and np.shape(pos) == np.shape(pts) and np.allclose(pos, pts):
                line = child
        elif name == "Text" and child not in (viewer.node_labels, viewer.member_labels):
            txt = child.text
            if isinstance(txt, str) and txt in ("X", "Y", "Z"):
                expect = np.zeros(3)
                expect["XYZ".index(txt)] = length * 1.1
                if np.allclose(np.ravel(child.pos)[:3], expect):
                    texts[txt] = child
    if line is None or len(texts) != 3:
        return None
    return [line, texts["X"], texts["Y"], texts["Z"]]


class DisplayController:
    """Group / triad visibility for one GeometryViewer."""

    def __init__(self, viewer, sd):
        self.viewer, self.sd = viewer, sd
        self.groups: List[str] = list(sd.group_colors)            # legend order
        self._member_group = np.array(sd.member_groups, dtype=object)
        self._node_index = {nid: k for k, nid in enumerate(sd.node_ids)}
        n = len(sd.node_ids)
        self._incident: List[List[int]] = [[] for _ in range(n)]
        for k, (a, b) in enumerate(sd.member_nodes):
            for nid in (a, b):
                self._incident[self._node_index[nid]].append(k)
        self._support_index = [self._node_index[s] for s in sd.support_node_ids]
        # label originals (viewer builds them in node / member order)
        self._node_text = list(viewer.node_labels.text)
        self._node_text_pos = np.asarray(viewer.node_labels.pos, dtype=float).copy()
        self._member_text = list(viewer.member_labels.text)
        self._member_text_pos = np.asarray(viewer.member_labels.pos, dtype=float).copy()
        assert len(self._node_text) == n and len(self._member_text) == len(sd.member_ids)
        self.hidden: set = set()
        self.triad = find_axis_triad(viewer, sd)
        self._lines_filtered = False

    # --- state -------------------------------------------------------------
    def member_mask(self) -> np.ndarray:
        if not self.hidden:
            return np.ones(len(self._member_group), dtype=bool)
        return np.array([g not in self.hidden for g in self._member_group], dtype=bool)

    def node_mask(self, member_mask=None) -> np.ndarray:
        mm = self.member_mask() if member_mask is None else member_mask
        return np.array([not inc or bool(mm[inc].any()) for inc in self._incident], dtype=bool)

    def member_visible(self, member_index: int) -> bool:
        return self._member_group[member_index] not in self.hidden

    def node_visible(self, node_index: int) -> bool:
        inc = self._incident[node_index]
        return not inc or any(self._member_group[k] not in self.hidden for k in inc)

    def set_group_visible(self, group: str, visible: bool) -> bool:
        if group not in self.groups:
            return False
        before = set(self.hidden)
        (self.hidden.discard if visible else self.hidden.add)(group)
        return self.hidden != before

    def show_all_groups(self) -> bool:
        changed = bool(self.hidden)
        self.hidden.clear()
        return changed

    @property
    def triad_available(self) -> bool:
        return self.triad is not None

    @property
    def triad_visible(self) -> bool:
        return bool(self.triad) and all(v.visible for v in self.triad)

    def set_triad_visible(self, visible: bool) -> None:
        if self.triad:
            for v in self.triad:
                v.visible = bool(visible)

    # --- rendering ------------------------------------------------------------
    def render_lines(self, colors: np.ndarray) -> None:
        """Draw members with full-length per-vertex colours (2 per member);
        hidden members are left out of the draw buffer."""
        lines = self.viewer.lines
        mm = self.member_mask()
        if mm.all():
            if self._lines_filtered:
                lines.set_data(pos=self.sd.segments, color=colors)
                self._lines_filtered = False
            else:
                lines.set_data(color=colors)
            lines.visible = True
            return
        if not mm.any():
            lines.visible = False
            return
        vm = np.repeat(mm, 2)
        lines.set_data(pos=self.sd.segments[vm], color=np.asarray(colors)[vm])
        lines.visible = True
        self._lines_filtered = True

    # --- deformed-shape overlay (2026-11-07) ------------------------------------
    # A separate Line visual owned by the workbench (the protected viewer is not
    # changed).  It holds its OWN copy of the deformed segments and follows the same
    # member-group mask as the original members.  sd.segments / sd.positions are
    # never written.
    deformed_line = None
    _deformed_segments = None

    def set_deformed(self, segments: np.ndarray, color) -> None:
        segs = np.array(segments, dtype=float, copy=True)
        if segs.shape != self.sd.segments.shape:
            raise ValueError(f"deformed segments must have shape {self.sd.segments.shape}, got {segs.shape}")
        self._deformed_segments = segs
        self._deformed_color = tuple(color)
        if self.deformed_line is None:
            from vispy import scene
            self.deformed_line = scene.visuals.Line(pos=segs, color=self._deformed_color,
                                                    connect="segments", width=2.5, method="gl",
                                                    parent=self.viewer.view.scene)
            # always drawn over the grey reference geometry, also where they coincide
            self.deformed_line.set_gl_state(depth_test=False)
        self.render_deformed()

    def clear_deformed(self) -> None:
        self._deformed_segments = None
        if self.deformed_line is not None:
            self.deformed_line.visible = False

    @property
    def deformed_active(self) -> bool:
        return self._deformed_segments is not None

    def deformed_draw_buffer(self) -> np.ndarray:
        """The segments currently sent to the overlay (after the group mask)."""
        if self._deformed_segments is None:
            return np.zeros((0, 3))
        return self._deformed_segments[np.repeat(self.member_mask(), 2)]

    def render_deformed(self) -> None:
        """Redraw the overlay with the current group visibility (no-op when inactive)."""
        line = self.deformed_line
        if line is None:
            return
        if self._deformed_segments is None:
            line.visible = False
            return
        buf = self.deformed_draw_buffer()
        if not len(buf):
            line.visible = False
            return
        line.set_data(pos=buf, color=self._deformed_color)
        line.visible = True

    # --- support-reaction overlay (2026-11-07) --------------------------------------
    # Workbench-owned Arrow / Text visuals (the protected viewer is not changed).  The
    # controller keeps its OWN copies of the arrow rows; a support's arrows and label are
    # drawn only while that support's marker is drawn (same node mask as apply_points).
    reaction_visuals = None
    _reaction_data = None

    def set_reactions(self, rows_by_component: Dict[str, np.ndarray], nodes_by_component: Dict[str, list],
                      colors: Dict[str, tuple], labels: Sequence[str], label_nodes: Sequence[int],
                      label_positions: np.ndarray, label_anchors: Optional[Sequence[str]] = None) -> None:
        anchors = list(label_anchors) if label_anchors is not None else ["left"] * len(labels)
        if not set(anchors) <= {"left", "right"} or len(anchors) != len(labels):
            raise ValueError("label anchors must be 'left' or 'right', one per label")
        data = {"rows": {c: np.array(r, dtype=float, copy=True).reshape(-1, 6) for c, r in rows_by_component.items()},
                "nodes": {c: [int(n) for n in nodes_by_component[c]] for c in rows_by_component},
                "colors": dict(colors), "labels": list(labels), "label_nodes": [int(n) for n in label_nodes],
                "label_pos": np.array(label_positions, dtype=float, copy=True).reshape(-1, 3),
                "label_anchor": anchors}
        for c, r in data["rows"].items():
            if len(r) != len(data["nodes"][c]):
                raise ValueError(f"{c}: {len(r)} arrows but {len(data['nodes'][c])} node IDs")
        self._reaction_data = data
        if self.reaction_visuals is None:
            from vispy import scene
            vis = {}
            for c in data["rows"]:
                vis[c] = scene.visuals.Arrow(pos=np.zeros((2, 3)), connect="segments", width=4, method="gl",
                                             color=data["colors"][c], arrow_color=data["colors"][c],
                                             arrow_type="triangle_60", arrow_size=14,
                                             parent=self.viewer.view.scene)
                vis[c].set_gl_state(depth_test=False)
                vis[c].order = 5
            for side in ("left", "right"):              # text extends inward from each bridge end
                t = scene.visuals.Text([""], pos=np.zeros((1, 3)), color=(0.1, 0.1, 0.1, 1),
                                       font_size=7, bold=True, anchor_x=side, anchor_y="top",
                                       parent=self.viewer.view.scene)
                t.set_gl_state(depth_test=False)
                t.order = 6
                vis[f"labels_{side}"] = t
            self.reaction_visuals = vis
        self.render_reactions()

    def clear_reactions(self) -> None:
        self._reaction_data = None
        if self.reaction_visuals is not None:
            for v in self.reaction_visuals.values():
                v.visible = False

    @property
    def reactions_active(self) -> bool:
        return self._reaction_data is not None

    def _support_visible(self, node_id: int) -> bool:
        k = self._node_index.get(node_id)
        return k is not None and self.node_visible(k)

    def reaction_draw_buffer(self, component: str) -> np.ndarray:
        """The arrow rows currently drawn for one component (after the support visibility)."""
        d = self._reaction_data
        if d is None or component not in d["rows"]:
            return np.zeros((0, 6))
        keep = [i for i, n in enumerate(d["nodes"][component]) if self._support_visible(n)]
        return d["rows"][component][keep]

    def reaction_labels_drawn(self) -> List[str]:
        d = self._reaction_data
        if d is None:
            return []
        return [t for t, n in zip(d["labels"], d["label_nodes"]) if self._support_visible(n)]

    def render_reactions(self) -> None:
        """Redraw arrows and labels with the current visibility (no-op when inactive)."""
        vis, d = self.reaction_visuals, self._reaction_data
        if vis is None:
            return
        if d is None:
            for v in vis.values():
                v.visible = False
            return
        for c in d["rows"]:
            rows = self.reaction_draw_buffer(c)
            if not len(rows):
                vis[c].visible = False
                continue
            seg = rows.reshape(-1, 3)                     # tail, head pairs = line segments
            vis[c].set_data(pos=seg, color=d["colors"][c], arrows=rows)
            vis[c].visible = True
        for side in ("left", "right"):
            keep = [i for i, n in enumerate(d["label_nodes"])
                    if d["label_anchor"][i] == side and self._support_visible(n)]
            t = vis[f"labels_{side}"]
            if keep:
                t.text = [d["labels"][i] for i in keep]
                t.pos = d["label_pos"][keep]
                t.visible = True
            else:
                t.visible = False

    def apply_points(self) -> None:
        """Nodes, support markers and ID labels follow the member mask."""
        v, sd = self.viewer, self.sd
        mm = self.member_mask()
        nm = self.node_mask(mm)
        if nm.any():
            v.nodes.set_data(sd.positions[nm], **NODE_STYLE)
            v.nodes.visible = True
        else:
            v.nodes.visible = False
        sm = [k for k in self._support_index if nm[k]]
        if sm:
            v.supports.set_data(sd.positions[sm], **SUPPORT_STYLE)
            v.supports.visible = True
        else:
            v.supports.visible = False
        self._set_text(v.node_labels, self._node_text, self._node_text_pos, nm)
        self._set_text(v.member_labels, self._member_text, self._member_text_pos, mm)

    @staticmethod
    def _set_text(visual, text, pos, mask):
        idx = np.flatnonzero(mask)
        if len(idx):
            visual.text = [text[i] for i in idx]
            visual.pos = pos[idx]
        else:                                   # keep the visual valid, show nothing
            visual.text = [""]
            visual.pos = pos[:1]


# ------------------------------------------------------------------ icons
def _pixmap(size, dpr, draw):
    pm = QPixmap(int(round(size * dpr)), int(round(size * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    draw(p, size)
    p.end()
    return pm


def _icon(draw, size=20):
    icon = QIcon()
    for dpr in (1.0, 1.25, 1.5, 2.0):
        icon.addPixmap(_pixmap(size, dpr, draw))
    return icon


def _draw_groups(p, s):
    for i, c in enumerate(("#1f77b4", "#ff7f0e", "#2ca02c")):
        p.setPen(QPen(QColor(c), 2.6))
        y = s * (0.28 + 0.22 * i)
        p.drawLine(QPointF(s * 0.12, y), QPointF(s * 0.88, y))
    p.setPen(QPen(QColor(theme.STEEL), 1.2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(1, 1, s - 2, s - 2), 2, 2)


def _draw_triad(p, s):
    o = QPointF(s * 0.32, s * 0.72)
    for end, c in ((QPointF(s * 0.92, s * 0.72), "#FF0000"), (QPointF(s * 0.32, s * 0.08), "#0000FF"),
                   (QPointF(s * 0.08, s * 0.95), "#009900")):
        p.setPen(QPen(QColor(c), 2.0))
        p.drawLine(o, end)


def _draw_restore(p, s):
    p.setPen(QPen(QColor(theme.STEEL), 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(s * 0.08, s * 0.28, s * 0.84, s * 0.44))
    p.setBrush(QColor(theme.SIGNAL))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(s / 2, s / 2), s * 0.15, s * 0.15)


def swatch(color_hex: str, size: int = 12) -> QIcon:
    def draw(p, s):
        p.setPen(QPen(QColor(theme.BORDER_STRONG), 1))
        p.setBrush(QColor(color_hex))
        p.drawRect(QRectF(1.5, 1.5, s - 3, s - 3))
    return _icon(draw, size)


# ------------------------------------------------------------------ ribbon group
class DisplayGroup(QFrame):
    """Ribbon group: Member Groups (drop-down checklist), Show Axis Triad
    (toggle), Restore Display."""

    def __init__(self, groups: Sequence[tuple], on_group: Callable[[str, bool], None],
                 on_show_all: Callable[[], None], on_triad: Callable[[bool], None],
                 on_restore: Callable[[], None], triad_available: bool = True):
        super().__init__()
        self.setObjectName("ribbonGroup")
        self._on_group = on_group
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 0)
        outer.setSpacing(0)
        row = QHBoxLayout()
        row.setSpacing(2)

        def tool(text, icon, tip):
            b = QToolButton()
            b.setText(text)
            b.setIcon(icon)
            b.setIconSize(QSize(20, 20))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setAutoRaise(True)
            b.setToolTip(tip)
            b.setProperty("available", True)
            row.addWidget(b)
            return b

        # Member groups: drop-down checklist that stays open while toggling
        self.groups_button = tool("Member Groups", _icon(_draw_groups),
                                  "Member Group Visibility: show or hide each member group "
                                  "(display only; the model is unchanged)")
        self.groups_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.groups_button)
        menu.setObjectName("groupMenu")
        panel = QWidget()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(6, 6, 6, 6)
        pl.setSpacing(4)
        title = QLabel("MEMBER GROUP VISIBILITY")
        title.setObjectName("panelTitle")
        pl.addWidget(title)
        self.group_list = QListWidget()
        self.group_list.setObjectName("groupList")
        self.group_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        for name, count, color in groups:
            it = QListWidgetItem(swatch(color), f"{name}  ({count})")
            it.setData(Qt.ItemDataRole.UserRole, name)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
            it.setToolTip(f"Show / hide {name} ({count} members)")
            self.group_list.addItem(it)
        self._fit_list_height()
        self.group_list.setMinimumWidth(230)
        self.group_list.itemChanged.connect(self._item_changed)
        pl.addWidget(self.group_list)
        self.show_all_button = QPushButton("Show All Groups")
        self.show_all_button.setObjectName("showAllGroups")
        self.show_all_button.clicked.connect(on_show_all)
        pl.addWidget(self.show_all_button)
        act = QWidgetAction(menu)
        act.setDefaultWidget(panel)
        menu.addAction(act)
        # row height is final only after the stylesheet is applied: size the
        # list each time the drop-down opens, so all groups show without scrolling
        menu.aboutToShow.connect(self._fit_list_height)
        self.groups_button.setMenu(menu)

        self.triad_button = tool("Show Axis Triad", _icon(_draw_triad),
                                 "Show Axis Triad: the X / Y / Z indicator at the model origin "
                                 "(display only)")
        self.triad_button.setObjectName("displayToggle")
        self.triad_button.setCheckable(True)
        self.triad_button.setChecked(True)
        self.triad_button.toggled.connect(on_triad)
        if not triad_available:
            self.triad_button.setEnabled(False)
            self.triad_button.setToolTip("Unavailable — the viewer's axis triad could not be "
                                         "identified")
        self.restore_button = tool("Restore Display", _icon(_draw_restore),
                                   "Restore Display: show all member groups and the axis triad. "
                                   "Does not change the camera or the selection "
                                   "(use Reset View for the camera).")
        self.restore_button.clicked.connect(on_restore)
        outer.addLayout(row)
        cap = QLabel("Display")
        cap.setObjectName("ribbonGroupTitle")
        cap.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        outer.addWidget(cap)

    def _fit_list_height(self):
        lst = self.group_list
        lst.ensurePolished()
        rows = max(1, lst.count())
        lst.setFixedHeight(lst.sizeHintForRow(0) * rows + 2 * lst.frameWidth() + 4)

    def _item_changed(self, item):
        self._on_group(item.data(Qt.ItemDataRole.UserRole),
                       item.checkState() == Qt.CheckState.Checked)

    def items(self) -> Dict[str, QListWidgetItem]:
        return {self.group_list.item(i).data(Qt.ItemDataRole.UserRole): self.group_list.item(i)
                for i in range(self.group_list.count())}

    def sync(self, hidden: set, triad_visible: bool) -> None:
        """Make the controls show the actual display state (no callbacks)."""
        self.group_list.blockSignals(True)
        for name, it in self.items().items():
            it.setCheckState(Qt.CheckState.Unchecked if name in hidden else Qt.CheckState.Checked)
        self.group_list.blockSignals(False)
        n = len(hidden)
        self.groups_button.setText("Member Groups" if not n else f"Groups ({n} hidden)")
        self.groups_button.setProperty("groupsHidden", bool(n))
        self.groups_button.style().unpolish(self.groups_button)
        self.groups_button.style().polish(self.groups_button)
        self.show_all_button.setEnabled(bool(n))
        self.triad_button.blockSignals(True)
        self.triad_button.setChecked(triad_visible)
        self.triad_button.blockSignals(False)
