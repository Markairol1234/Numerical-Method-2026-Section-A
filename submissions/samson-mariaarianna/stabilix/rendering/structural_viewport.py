"""rendering/structural_viewport.py

Live 3D structural viewport built on VisPy + PyQt6.

The viewport is the primary workspace.  It holds a reference to a single
:class:`core.structural_model.StructuralModel` and updates its own geometry
incrementally whenever the model changes (node move, member add/delete,
property change).  It does *not* restart the rendering engine or rebuild the
whole scene on every edit.

Visuals:
  * members      - Line visual (segments), per-member colour
  * nodes        - Markers visual
  * supports     - Markers visual (hollow squares)
  * deformed     - Line visual for the deformed shape (overlay)
  * reactions    - Line visual for reaction arrows (overlay)
  * force diagrams- Line visual for axial/shear/moment/torsion diagrams
  * axis triad   - Line visual at origin + labels
  * grid         - Procedural floor on the XY plane
  * selections   - highlighted node / member markers
  * labels       - node and member ID text (toggleable)

Camera: VisPy TurntableCamera (orbit / zoom / pan).  Fit-to-model resets the
camera to the model extents.

Threading: all visual updates happen on the GUI thread (VisPy is not
thread-safe).  The model notifies this viewport via its listener callback.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from vispy import app, scene
from rendering.bridge_scene_canvas import BridgeSceneCanvas
from vispy.scene.visuals import Line, Markers, Text
from PyQt6.QtCore import QObject, pyqtSignal

from rendering import blueprint_grid as _bpgrid

from core.structural_model import (
    StructuralModel, DOF_NAMES, DEFAULT_MATERIAL, DEFAULT_SECTION,
)
from core.connection_classifier import ConnectionType

# ---------------------------------------------------------------------------
# Colours (RGBA 0-1)
# ---------------------------------------------------------------------------
COLOR_MEMBER_DEFAULT = (0.5, 0.5, 0.5, 1.0)
COLOR_NODE = (0.2, 0.2, 0.2, 1.0)
COLOR_SUPPORT = (0.85, 0.0, 0.0, 1.0)
COLOR_SELECTION = (1.0, 0.0, 1.0, 1.0)
from rendering.result_palette import color, gradient, result_key
from rendering.bridge_displacement_geometry import moment_arrow

COLOR_DEFORMED = "#D946EF"
COLOR_REACTION = "#64748B"
COLOR_GRID = (0.25, 0.25, 0.25, 0.4)
COLOR_AXIS_X = (1.0, 0.0, 0.0, 1.0)
COLOR_AXIS_Y = (0.0, 0.8, 0.0, 1.0)
COLOR_AXIS_Z = (0.0, 0.0, 1.0, 1.0)

# Force colour maps: value -> RGBA.  Tension = blue, compression = red.
COLOR_TENSION = (0.2, 0.6, 1.0, 1.0)
COLOR_COMPRESSION = (1.0, 0.2, 0.2, 1.0)
COLOR_ZERO = (0.5, 0.5, 0.5, 1.0)

# Connection type colours for node markers
COLOR_CONN_PINNED = (0.2, 0.6, 1.0, 1.0)       # blue
COLOR_CONN_FIXED = (1.0, 0.2, 0.2, 1.0)        # red
COLOR_CONN_SEMI_RIGID = (0.8, 0.6, 0.0, 1.0)   # orange
COLOR_CONN_TRUSS = (0.2, 0.8, 0.2, 1.0)        # green
COLOR_CONN_SUPPORT = (1.0, 0.2, 1.0, 1.0)      # magenta
COLOR_CONN_INTERSECTION = (0.8, 0.6, 0.0, 1.0) # orange
COLOR_CONN_UNCLASSIFIED = (0.5, 0.5, 0.5, 1.0) # gray
COLOR_CONN_ISOLATED = (0.5, 0.5, 0.5, 1.0)     # gray
COLOR_CONN_HIGHLIGHT_MEMBER = (1.0, 1.0, 0.0, 1.0)  # yellow for highlighted members


class StructuralViewport(QObject):
    """VisPy-powered interactive structural viewport.

    Signals
    -------
    node_selected(int)
    member_selected(int)
    status(str)
    """

    node_selected = pyqtSignal(int)
    member_selected = pyqtSignal(int)
    selection_cleared = pyqtSignal()
    status = pyqtSignal(str)

    def __init__(self, model: StructuralModel, size: Tuple[int, int] = (900, 640),
                 parent=None):
        super().__init__(parent)
        self.model = model
        self.size = size

        # VisPy setup (hosted in an off-screen canvas; the native QWidget is
        # embedded by the dashboard).
        app.use_app("pyqt6")
        self.canvas = BridgeSceneCanvas(title="Structural Viewport", size=size,
                                        show=False, bgcolor="#0b1220",
                                        keys="interactive")
        self.native = self.canvas.native
        self.view = self.canvas.central_widget.add_view()
        from rendering.inspection_camera import InspectionCamera
        self.view.camera = InspectionCamera(fov=35.0,
                                                         azimuth=-60.0,
                                                         elevation=22.0,
                                                         up="+z")
        self.view.camera.bind(self)

        v = scene.visuals

        # ---- members (one line segment per member) ----
        self._member_line = Line(pos=np.zeros((0, 3)), connect="segments",
                                 width=1.5, color=(0.5, 0.5, 0.5, 1.0),
                                 method="gl", parent=self.view.scene)
        self._member_order: List[int] = []  # member id per segment pair
        self._member_seg_index: Dict[int, int] = {}  # mid -> segment pair index

        # ---- nodes ----
        self._node_marker = Markers(parent=self.view.scene)
        self._node_marker.set_data(np.zeros((0, 3)), size=5,
                                   face_color=COLOR_NODE, edge_width=0)

        # ---- supports ----
        self._support_marker = Markers(parent=self.view.scene)
        self._support_marker.set_data(np.zeros((0, 3)), size=12, symbol="square",
                                      face_color=(1, 1, 1, 0),
                                      edge_color=COLOR_SUPPORT, edge_width=2)

        # ---- connection symbols (colored by connection type) ----
        self._conn_marker = Markers(parent=self.view.scene)
        self._conn_marker.set_data(np.zeros((0, 3)), size=10, symbol="diamond",
                                   face_color=COLOR_CONN_UNCLASSIFIED,
                                   edge_width=1)
        self._conn_marker.visible = False
        self._show_conn_symbols = False

        # ---- highlighted members (when a node is selected) ----
        self._hl_member_line = Line(pos=np.zeros((0, 3)), connect="segments",
                                    width=4.0, color=COLOR_CONN_HIGHLIGHT_MEMBER,
                                    method="gl", parent=self.view.scene)
        self._hl_member_line.visible = False

        # ---- deformed shape (overlay, hidden by default) ----
        self._deformed_line = Line(pos=np.zeros((0, 3)), connect="segments",
                                   width=1.5, color=COLOR_DEFORMED,
                                   method="gl", parent=self.view.scene)
        self._deformed_line.visible = False

        # ---- reactions (overlay arrows) ----
        self._reaction_line = Line(pos=np.zeros((0, 3)), connect="segments",
                                   width=2.0, color=COLOR_REACTION,
                                   method="gl", parent=self.view.scene)
        self._reaction_line.visible = False

        # ---- force diagrams (axial / shear / moment / torsion) ----
        self._force_line = Line(pos=np.zeros((0, 3)), connect="segments",
                                width=2.0, color=(1, 1, 1, 1),
                                method="gl", parent=self.view.scene)
        self._force_line.visible = False

        # ---- selection highlights ----
        self._sel_node = Markers(parent=self.view.scene)
        self._sel_node.set_data(np.zeros((0, 3)), size=18, face_color=COLOR_SELECTION,
                                edge_color=(0, 0, 0, 1), edge_width=1)
        self._sel_node.visible = False
        self._sel_member = Line(pos=np.zeros((2, 3)), connect="segments",
                                width=5.0, color=COLOR_SELECTION,
                                method="gl", parent=self.view.scene)
        self._sel_member.visible = False

        # ---- axis triad at origin ----
        triad_len = 1.0
        o = np.zeros(3)
        triad_pts = np.array([o, [triad_len, 0, 0], o, [0, triad_len, 0],
                              o, [0, 0, triad_len]], dtype=float)
        self._axis_line = Line(pos=triad_pts, connect="segments", width=3,
                               color=np.array([COLOR_AXIS_X, COLOR_AXIS_X,
                                               COLOR_AXIS_Y, COLOR_AXIS_Y,
                                               COLOR_AXIS_Z, COLOR_AXIS_Z]),
                               method="gl", parent=self.view.scene)
        self._axis_text: List[Text] = []
        for label, p, c in (("X", (triad_len * 1.12, 0, 0), COLOR_AXIS_X),
                            ("Y", (0, triad_len * 1.12, 0), COLOR_AXIS_Y),
                            ("Z", (0, 0, triad_len * 1.12), COLOR_AXIS_Z)):
            t = Text(label, pos=np.array(p, float), color=c, font_size=14,
                     bold=True, parent=self.view.scene)
            self._axis_text.append(t)

        self._grid_floor = _bpgrid.BlueprintFloor(parent=self.view.scene)
        self._grid_floor.order = -1
        # Grid visibility / appearance state (independent of model features).
        self._grid_visible: bool = True
        self._grid_minor_step: Optional[float] = None   # None -> adaptive
        self._grid_major_every: int = 5
        self._grid_opacity: float = 1.0
        self._grid_palette = _bpgrid.grid_palette(True)
        self._grid_data = None

        # ---- ID labels ----
        self._node_labels: Optional[Text] = None
        self._member_labels: Optional[Text] = None
        self._show_node_labels = False
        self._show_member_labels = False
        self._load_overlay_visible = False

        # ---- state ----
        self._selected_node: Optional[int] = None
        self._selected_member: Optional[int] = None
        self._deformation_scale: float = 1.0
        self._show_deformed: bool = False
        self._show_reactions: bool = False
        self._show_force: bool = False
        self._force_mode: str = "axial"   # axial | shear | moment | torsion
        self._force_scale: float = 1.0
        self._results: Optional[dict] = None

        # ---- connection visualization state ----
        self._conn_classifier = None  # set externally via set_connection_classifier
        self._selected_node_conn_members: List[int] = []  # member IDs to highlight

        # Wire model listener.
        self.model.add_listener(self._on_model_changed)

        # Initial draw.
        self.rebuild()

        # Canvas resize / key handling.
        self.canvas.events.resize.connect(self._on_resize)
        self.canvas.events.key_press.connect(self._on_key)
        self.canvas.events.mouse_release.connect(self._on_mouse_release)

        # Pan mode state.
        self._pan_mode = False

    # ------------------------------------------------------------------ public API
    def rebuild(self) -> None:
        """Full rebuild of members / nodes / supports / grid."""
        self._draw_members()
        self._draw_nodes()
        self._draw_supports()
        self._draw_connections()
        self._draw_grid()
        self._refresh_selection()
        self.canvas.update()
        self.status.emit("viewport rebuilt")

    def set_connection_classifier(self, classifier) -> None:
        """Set the connection classifier for visualization."""
        self._conn_classifier = classifier
        self._draw_connections()
        self.canvas.update()

    def toggle_connection_symbols(self) -> None:
        """Toggle visibility of connection type symbols."""
        self._show_conn_symbols = not self._show_conn_symbols
        self._conn_marker.visible = self._show_conn_symbols
        self.canvas.update()

    def fit_camera(self) -> None:
        """Fit the camera to the model extents."""
        if not self.model.nodes:
            return
        pos = np.array([n.coords() for n in self.model.nodes.values()])
        bmin = pos.min(axis=0)
        bmax = pos.max(axis=0)
        center = (bmin + bmax) / 2.0
        extent = float(np.max(bmax - bmin))
        if extent <= 0:
            extent = 1.0
        cam = self.view.camera
        cam.clear_pivot()
        cam.set_range(x=(bmin[0],bmax[0]), y=(bmin[1],bmax[1]), z=(bmin[2],bmax[2]), margin=.1)
        cam.center = tuple(float(v) for v in center)
        cam.scale_factor = 1.25 * extent
        occupancy = getattr(self, "fit_occupancy", None)
        size = np.asarray(self.view.size, dtype=float)
        if occupancy is not None and np.all(size > 0):
            # Fit the actual projected bridge outline, including perspective and
            # window aspect ratio, with room around it for result labels.
            for _ in range(6):
                transform = self.view.scene.transform
                mapped = transform.map(pos)
                if not np.all(np.isfinite(mapped)) or np.any(mapped[:, 3] <= 0):
                    break
                projected = mapped[:, :2] / mapped[:, 3, None]
                low, high = projected.min(axis=0), projected.max(axis=0)
                span = np.max((high - low) / size)
                offset = (high + low - size) / 2
                if span <= 0 or (abs(span - occupancy) < .01 and np.max(np.abs(offset)) < 2):
                    break
                center = transform.map(cam.center)
                center = center / center[3]
                center[:2] += offset
                recentered = transform.imap(center)
                cam.center = tuple(recentered[:3] / recentered[3])
                cam.scale_factor *= float(np.clip(span / occupancy, .5, 2.))
        self.canvas.update()

    def reset_camera(self) -> None:
        cam = self.view.camera
        cam.azimuth = -60.0
        cam.elevation = 22.0
        cam.roll = 0.
        cam.up = "+z"
        self.fit_camera()

    # ---- predefined camera views ----
    def set_front_view(self):
        """Front view: looking along +Y toward origin."""
        cam = self.view.camera
        cam.azimuth = 0.0
        cam.elevation = 0.0
        cam.up = "+z"
        self.fit_camera()

    def set_back_view(self):
        """Back view: looking along -Y toward origin."""
        cam = self.view.camera
        cam.azimuth = 180.0
        cam.elevation = 0.0
        cam.up = "+z"
        self.fit_camera()

    def set_left_view(self):
        """Left view: looking along +X toward origin."""
        cam = self.view.camera
        cam.azimuth = 90.0
        cam.elevation = 0.0
        cam.up = "+z"
        self.fit_camera()

    def set_right_view(self):
        """Right view: looking along -X toward origin."""
        cam = self.view.camera
        cam.azimuth = -90.0
        cam.elevation = 0.0
        cam.up = "+z"
        self.fit_camera()

    def set_top_view(self):
        """Top view: looking down from +Z."""
        cam = self.view.camera
        cam.azimuth = 0.0
        cam.elevation = 90.0
        cam.up = "+z"
        self.fit_camera()

    def set_bottom_view(self):
        """Bottom view: looking up from -Z."""
        cam = self.view.camera
        cam.azimuth = 0.0
        cam.elevation = -90.0
        cam.up = "+z"
        self.fit_camera()

    def set_isometric_view(self):
        """Isometric view: default 3D perspective."""
        cam = self.view.camera
        cam.azimuth = -60.0
        cam.elevation = 22.0
        cam.up = "+z"
        self.fit_camera()

    def set_pan_mode(self, enabled: bool):
        """Enable/disable pan mode (left-drag pans the camera target)."""
        self._pan_mode = bool(enabled)

    # ------------------------------------------------------------ mouse handling (pan)
    def _on_mouse_release(self, event):
        if event.button != 1:
            return
        press = event.press_event
        if self._pan_mode or not press or np.linalg.norm(np.asarray(event.pos)-press.pos)>4:
            return
        from rendering.member_picking import find_member, find_node

        point = np.asarray(event.pos[:2])
        overlay = getattr(self,"deformed_overlay",None)
        if overlay:
            node,member = overlay.hit(point)
            if node is not None or member is not None:
                self.select_node(node) if node is not None else self.select_member(member)
                event.handled = True
                return
            if overlay.hidden_base:
                self.clear_selection()
                event.handled = True
                return
        positions = {nid:n.coords() for nid,n in self.model.nodes.items()}
        node = find_node(self.view,positions,point) if self._node_marker.visible else None
        if node is not None:
            self.select_node(node)
        else:
            member = find_member(self.view,self.model.members.values(),positions,point)
            if member is not None:
                self.select_member(member)
            else:
                self.clear_selection()
        event.handled = True

    # ------------------------------------------------------------ result visualization
    def set_deformation(self, enabled: bool, scale: float = 1.0) -> None:
        self._show_deformed = bool(enabled)
        self._deformation_scale = float(scale)
        self._deformed_line.visible = self._show_deformed and self._results is not None
        if self._show_deformed and self._results is not None:
            self._draw_deformed()
        self.canvas.update()

    def set_reactions(self, enabled: bool, component=None) -> None:
        self._reaction_component = component
        self._show_reactions = bool(enabled)
        self._reaction_line.visible = self._show_reactions and self._results is not None
        if self._show_reactions and self._results is not None:
            self._draw_reactions()
        self.canvas.update()

    def set_force_diagram(self, enabled: bool, mode: str = "axial",
                          scale: float = 1.0) -> None:
        self._show_force = bool(enabled)
        self._force_mode = mode
        self._force_scale = float(scale)
        self._force_line.visible = self._show_force and self._results is not None
        if self._show_force and self._results is not None:
            self._draw_force_diagram()
        self.canvas.update()

    def set_results(self, result: dict) -> None:
        """Attach analysis results (dict from adapter) for visualization."""
        self._results = result
        if self._show_deformed:
            self._draw_deformed()
        if self._show_reactions:
            self._draw_reactions()
        if self._show_force:
            self._draw_force_diagram()
        self.canvas.update()

    def clear_results(self) -> None:
        self._results = None
        self._deformed_line.visible = False
        self._reaction_line.visible = False
        self._force_line.visible = False
        self.canvas.update()

    # ------------------------------------------------------------ selection
    def select_node(self, node_id: int) -> None:
        # Re-entrancy guard: editor <-> viewport signals would otherwise loop
        # (editor.select_node -> emit node_selected -> viewport.select_node ...).
        if getattr(self, "_selecting_node", False):
            self._selected_node = node_id
            return
        self._selecting_node = True
        try:
            self._selected_node = node_id
            self._selected_member = None
            # Determine connected members for highlighting
            if self._conn_classifier is not None:
                nc = self._conn_classifier.classify_node(node_id)
                self._selected_node_conn_members = [
                    mc.member_id for mc in nc.connected_members
                ]
            else:
                self._selected_node_conn_members = []
            self._draw_highlighted_members()
            self._refresh_selection()
            # Emit while the guard is still held so any listener that calls
            # back into select_node() cannot start an infinite signal loop.
            self.node_selected.emit(node_id)
        finally:
            self._selecting_node = False

    def select_member(self, member_id: int) -> None:
        self._selected_member = member_id
        self._selected_node = None
        self._selected_node_conn_members = []
        self._hl_member_line.visible = False
        self._refresh_selection()
        self.canvas.update()
        self.member_selected.emit(member_id)

    def clear_selection(self) -> None:
        self._selected_node = None
        self._selected_member = None
        self._selected_node_conn_members = []
        self._hl_member_line.visible = False
        self._refresh_selection()
        self.canvas.update()
        self.selection_cleared.emit()

    # ------------------------------------------------------------ toggles
    def toggle_node_labels(self) -> None:
        self._show_node_labels = not self._show_node_labels
        self._update_labels()

    def set_load_overlay_visible(self, visible: bool) -> None:
        if self._load_overlay_visible != visible:
            self._load_overlay_visible = visible
            if self._show_member_labels:
                self._update_labels()

    def toggle_member_labels(self) -> None:
        self._show_member_labels = not self._show_member_labels
        self._update_labels()

    # ------------------------------------------------------------------ model listener
    def _on_model_changed(self, op: str, revision: int, **kwargs) -> None:
        """Incremental update in response to model edits."""
        try:
            if op in ("add_node", "delete_node", "move_node",
                      "add_member", "delete_member",
                      "set_member_connectivity"):
                self._draw_members()
                self._draw_nodes()
                self._draw_supports()
                self._draw_connections()
                self._draw_grid()
                self._refresh_selection()
                if self._results is not None:
                    self.clear_results()
                self.canvas.update()
                self.status.emit(f"model updated ({op}, rev {revision})")
            elif op in ("set_member_properties", "set_member_releases"):
                # Geometry unchanged; connection classifications may change.
                self._draw_connections()
                if self._results is not None and self._show_force:
                    self._draw_force_diagram()
                self.canvas.update()
            elif op in ("set_support", "delete_support"):
                self._draw_supports()
                self._draw_connections()
                self.canvas.update()
            elif op in ("set_nodal_load", "delete_nodal_load",
                        "add_uniform_load", "add_point_load"):
                # Loads don't change geometry; invalidate results visuals.
                if self._results is not None:
                    self.clear_results()
                self.canvas.update()
            elif op in ("undo", "redo"):
                self.rebuild()
        except Exception as exc:  # noqa: BLE001 - viewport must not crash
            self.status.emit(f"viewport update error: {exc}")

    # ------------------------------------------------------------------ drawing
    def member_finish(self, key):
        color_for_member = getattr(self, 'member_color', None)
        return color_for_member(self.model.members[key]) if color_for_member else COLOR_MEMBER_DEFAULT

    def _draw_members(self) -> None:
        model = self.model
        if not model.members:
            self._member_line.set_data(pos=np.zeros((1, 3)), color=np.zeros((1, 4)))
            self._member_order = []
            self._member_seg_index = {}
            return

        segs = []
        colors = []
        order = []
        seg_index = {}
        pair_idx = 0
        for mid in sorted(model.members):
            m = model.members[mid]
            ni = model.nodes[m.node_i]
            nj = model.nodes[m.node_j]
            segs.append([ni.x, ni.y, ni.z])
            segs.append([nj.x, nj.y, nj.z])
            color = self.member_finish(mid)
            colors.extend((color, color))
            order.append(mid)
            seg_index[mid] = pair_idx
            pair_idx += 1

        pos = np.array(segs, dtype=float).reshape(-1, 3)
        col = np.array(colors, dtype=float).reshape(-1, 4)
        self._member_line.set_data(pos=pos, connect="segments", color=col)
        self._member_order = order
        self._member_seg_index = seg_index

    def _draw_nodes(self) -> None:
        model = self.model
        if not model.nodes:
            self._node_marker.set_data(np.zeros((0, 3)), size=5,
                                       face_color=COLOR_NODE, edge_width=0)
            return
        displayed = getattr(self, "result_display_positions", {})
        pos = np.array([displayed.get(nid,node.coords()) for nid,node in model.nodes.items()], dtype=float)
        self._node_marker.set_data(pos, size=5, face_color=COLOR_NODE,
                                   edge_width=0)
        if self._show_node_labels:
            self._update_labels()

    def _draw_supports(self) -> None:
        model = self.model
        sup_ids = [n for n in model.supports if n in model.nodes]
        if sup_ids:
            pos = np.array([model.nodes[n].coords() for n in sup_ids],
                           dtype=float)
        else:
            pos = np.zeros((0, 3))
        self._support_marker.set_data(pos, size=12, symbol="square",
                                      face_color=(1, 1, 1, 0),
                                      edge_color=COLOR_SUPPORT, edge_width=2)

    def _draw_grid(self) -> None:
        """Use model bounds to set the floor datum and default spacing."""
        self._grid_data = None
        if self.model.nodes:
            pos = np.array([node.coords() for node in self.model.nodes.values()])
            lower, upper = pos.min(axis=0), pos.max(axis=0)
            span = float(np.max(upper - lower)) or 1.0
            step = self._grid_minor_step or _bpgrid.nice_step(span, target_divisions=65)
            z = lower[2] - 0.0005 * span
            margin = 0.15 * span
            origin = (lower[0] - margin, lower[1] - margin, z)
            length = min(step * self._grid_major_every, 0.15 * (upper[1] - lower[1] + 2 * margin))
            self._grid_data = (origin, length)
            self._grid_floor.set_plane(z, step, self._grid_major_every)
            self._apply_grid_palette()
        self._apply_grid_visibility()

    def _apply_grid_palette(self) -> None:
        if self._grid_data is None:
            return
        self._grid_floor.set_palette(self._grid_palette, self._grid_opacity)
        self._position_triad(*self._grid_data)

    def _position_triad(self, origin, length) -> None:
        pal = self._grid_palette
        cols = [pal["axis_x"], pal["axis_y"], pal["axis_z"]]
        self._axis_line.set_data(
            pos=_bpgrid.triad_vertices(origin, length), connect="segments",
            color=np.array([cols[0], cols[0], cols[1], cols[1],
                            cols[2], cols[2]]),
        )
        # Reposition the three axis labels.
        labels = (
            (origin[0] + length * 1.12, origin[1], origin[2], cols[0]),
            (origin[0], origin[1] + length * 1.12, origin[2], cols[1]),
            (origin[0], origin[1], origin[2] + length * 1.12, cols[2]),
        )
        for text, (x, y, z, c) in zip(self._axis_text, labels):
            text.pos = np.array([x, y, z], float)
            text.color = c

    # ------------------------------------------------------------ grid public API
    def _apply_grid_visibility(self) -> None:
        vis = self._grid_visible and self._grid_data is not None
        self._grid_floor.visible = vis
        self._axis_line.visible = vis
        for text in self._axis_text:
            text.visible = vis

    @property
    def grid_visible(self) -> bool:
        return self._grid_visible

    def set_grid_visible(self, visible: bool) -> None:
        """Show/hide the reference grid (independent of all model features)."""
        self._grid_visible = bool(visible)
        self._apply_grid_visibility()
        self.canvas.update()

    def toggle_grid(self) -> bool:
        """Toggle the grid; returns the new visible state."""
        self.set_grid_visible(not self._grid_visible)
        return self._grid_visible

    def set_grid_opacity(self, opacity: float) -> None:
        """Set grid opacity in [0, 1] and redraw (cheap; no geometry rebuild)."""
        self._grid_opacity = float(max(0.0, min(1.0, opacity)))
        self._apply_grid_palette()
        self.canvas.update()

    def set_grid_spacing(self, minor_step: Optional[float],
                         major_every: int = 5) -> None:
        """Pin the minor spacing (model units) or pass None for adaptive."""
        step = None if minor_step is None else float(minor_step)
        if step is not None and (not math.isfinite(step) or step <= 0):
            raise ValueError("Grid spacing must be positive and finite")
        self._grid_major_every = max(int(major_every), 1)
        self._grid_minor_step = step
        self._draw_grid()
        self.canvas.update()

    def set_grid_theme(self, dark: bool) -> None:
        """Update grid + triad colours for the active theme (no camera reset)."""
        self._grid_palette = _bpgrid.grid_palette(dark)
        self._apply_grid_palette()
        self.canvas.update()

    def _draw_connections(self) -> None:
        """Draw connection type symbols at each node."""
        if self._conn_classifier is None or not self._show_conn_symbols:
            self._conn_marker.set_data(np.zeros((0, 3)))
            return

        model = self.model
        if not model.nodes:
            self._conn_marker.set_data(np.zeros((0, 3)))
            return

        report = self._conn_classifier.classify_all()
        pos_list = []
        color_list = []

        conn_type_colors = {
            ConnectionType.PINNED: COLOR_CONN_PINNED,
            ConnectionType.FIXED: COLOR_CONN_FIXED,
            ConnectionType.SEMI_RIGID: COLOR_CONN_SEMI_RIGID,
            ConnectionType.TRUSS: COLOR_CONN_TRUSS,
            ConnectionType.SUPPORT: COLOR_CONN_SUPPORT,
            ConnectionType.INTERSECTION: COLOR_CONN_INTERSECTION,
            ConnectionType.UNCLASSIFIED: COLOR_CONN_UNCLASSIFIED,
            ConnectionType.ISOLATED: COLOR_CONN_ISOLATED,
        }

        for nid in sorted(model.nodes):
            nc = report.node_connections.get(nid)
            if nc is None:
                continue
            node = model.nodes[nid]
            pos_list.append([node.x, node.y, node.z])
            ct = nc.connection_type
            color_list.append(conn_type_colors.get(ct, COLOR_CONN_UNCLASSIFIED))

        if pos_list:
            self._conn_marker.set_data(
                pos=np.array(pos_list, dtype=float),
                size=10, symbol="diamond",
                face_color=np.array(color_list, dtype=float),
                edge_width=1,
            )
        else:
            self._conn_marker.set_data(np.zeros((0, 3)))

    def _draw_highlighted_members(self) -> None:
        """Highlight members connected to the currently selected node."""
        if not self._selected_node_conn_members:
            self._hl_member_line.set_data(pos=np.zeros((0, 3)))
            self._hl_member_line.visible = False
            return

        model = self.model
        segs = []
        for mid in self._selected_node_conn_members:
            if mid not in model.members:
                continue
            m = model.members[mid]
            ni = model.nodes[m.node_i]
            nj = model.nodes[m.node_j]
            segs.append([ni.x, ni.y, ni.z])
            segs.append([nj.x, nj.y, nj.z])

        if segs:
            pos = np.array(segs, dtype=float).reshape(-1, 3)
            self._hl_member_line.set_data(pos=pos, connect="segments",
                                          color=COLOR_CONN_HIGHLIGHT_MEMBER)
            self._hl_member_line.visible = True
        else:
            self._hl_member_line.set_data(pos=np.zeros((0, 3)))
            self._hl_member_line.visible = False

    # ------------------------------------------------------------------ results drawing
    def _draw_deformed(self) -> None:
        if self._results is None:
            return
        model = self.model
        U = self._results.get("U")
        index = self._results.get("index", {})
        if U is None:
            return
        segs = []
        scale = self._deformation_scale
        for mid in sorted(model.members):
            m = model.members[mid]
            ni, nj = m.node_i, m.node_j
            pi = np.array(model.nodes[ni].coords(), float)
            pj = np.array(model.nodes[nj].coords(), float)
            ui = U[6 * index[ni]:6 * index[ni] + 3]
            uj = U[6 * index[nj]:6 * index[nj] + 3]
            segs.append(pi + scale * ui)
            segs.append(pj + scale * uj)
        pos = np.array(segs, dtype=float).reshape(-1, 3)
        self._deformed_line.set_data(pos=pos, connect="segments",
                                     color=color("deformation"))

    def _draw_reactions(self) -> None:
        if self._results is None:
            return
        model = self.model
        reactions = self._results.get("reactions")
        fixed = self._results.get("fixed")
        index = self._results.get("index", {})
        if reactions is None or fixed is None:
            return
        component = getattr(self, "_reaction_component", None)
        vectors = {}
        for nid in model.supports:
            if nid not in index:
                continue
            start = 6 * index[nid]
            row = np.where(fixed[start:start+6], reactions[start:start+6], 0.)
            if component is None:
                vectors[nid] = row[:3]
            else:
                vectors[nid] = np.eye(3)[component % 3] * row[component]
        peak = max((np.linalg.norm(vector) for vector in vectors.values()), default=0.)
        if not peak:
            self._reaction_line.set_data(pos=np.zeros((0, 3)))
            return
        bounds = np.array([node.coords() for node in model.nodes.values()])
        scale = .08 * np.linalg.norm(np.ptp(bounds, axis=0)) / peak
        segments = []
        for nid, vector in vectors.items():
            magnitude = np.linalg.norm(vector)
            if not magnitude:
                continue
            positions = getattr(self, "result_display_positions", {})
            origin = np.asarray(positions.get(nid, model.nodes[nid].coords()))
            offset = vector * scale
            if component is not None and component>=3:
                segments.extend(moment_arrow(origin,vector,np.linalg.norm(offset)))
                continue
            end = origin + offset
            axis = vector / magnitude
            reference = np.eye(3)[np.argmin(np.abs(axis))]
            wing = np.cross(axis, reference) * np.linalg.norm(offset) * .1
            base = end - .25 * offset
            segments.extend((origin, end, end, base + wing, end, base - wing))
        self._reaction_line.set_data(pos=np.asarray(segments), connect="segments", color=color(result_key("reaction",component)))

    def _draw_force_diagram(self) -> None:
        if self._results is None:
            return
        model = self.model
        end_forces = self._results.get("end_forces", {})
        index = self._results.get("index", {})
        mode = self._force_mode
        scale = self._force_scale

        segs = []
        colors = []
        for mid in sorted(model.members):
            m = model.members[mid]
            ef = end_forces.get(mid)
            if ef is None:
                continue
            pi = np.array(model.nodes[m.node_i].coords(), float)
            pj = np.array(model.nodes[m.node_j].coords(), float)
            # Midpoint offset perpendicular to member for diagram display.
            d = pj - pi
            L = float(np.linalg.norm(d))
            if L == 0:
                continue
            xaxis = d / L
            # pick a perpendicular
            ref = np.array([0.0, 0.0, 1.0])
            if abs(float(np.dot(ref, xaxis))) > 0.9:
                ref = np.array([1.0, 0.0, 0.0])
            yaxis = np.cross(ref, xaxis)
            yaxis /= np.linalg.norm(yaxis)
            midpt = (pi + pj) / 2.0

            # Value selection by mode.
            if mode == "axial":
                val = float(ef[6])  # tension positive
            elif mode == "shear":
                val = float(ef[1])   # Vy at i end
            elif mode == "moment":
                val = float(ef[5])   # Mz at i end
            elif mode == "torsion":
                val = float(ef[3])   # T
            else:
                val = 0.0

            # Draw a short arrow/line at the member midpoint along y_local.
            if abs(val) < 1e-12:
                col = COLOR_ZERO
                off = np.zeros(3)
            else:
                col = tuple(gradient(val,abs(val),mode))
                off = yaxis * (val * scale * 0.01)

            segs.append(midpt - off * 0.5)
            segs.append(midpt + off * 0.5)
            colors.append(col)
            colors.append(col)

        if segs:
            pos = np.array(segs, dtype=float).reshape(-1, 3)
            col = np.array(colors, dtype=float).reshape(-1, 4)
            self._force_line.set_data(pos=pos, connect="segments", color=col,
                                      width=2.0)
        else:
            self._force_line.set_data(pos=np.zeros((0, 3)))

    # ------------------------------------------------------------------ selection / labels
    def _refresh_selection(self) -> None:
        model = self.model
        positions = getattr(self, "result_display_positions", {})
        # Node selection marker.
        if self._selected_node is not None and self._selected_node in model.nodes:
            pos = np.array([positions.get(self._selected_node, model.nodes[self._selected_node].coords())], float)
            self._sel_node.set_data(pos, size=18, face_color=COLOR_SELECTION,
                                    edge_color=(0, 0, 0, 1), edge_width=1)
            self._sel_node.visible = True
        else:
            self._sel_node.visible = False
        # Member selection highlight.
        if self._selected_member is not None and self._selected_member in model.members:
            m = model.members[self._selected_member]
            pos = np.array([positions.get(nid, model.nodes[nid].coords())
                            for nid in (m.node_i, m.node_j)], float)
            self._sel_member.set_data(pos, connect="segments",
                                      color=COLOR_SELECTION, width=5.0)
            self._sel_member.visible = True
        else:
            self._sel_member.visible = False

    def _update_labels(self) -> None:
        model = self.model
        if self._node_labels is not None:
            self._node_labels.visible = False
            self._node_labels = None
        if self._member_labels is not None:
            self._member_labels.parent = None
            self._member_labels = None
        if self._show_node_labels and model.nodes:
            ids = sorted(model.nodes)
            displayed = getattr(self, "result_display_positions", {})
            pos = np.array([displayed.get(i,model.nodes[i].coords()) for i in ids], float)
            self._node_labels = Text([str(i) for i in ids], pos=pos,
                                     color=(0.9, 0.9, 0.2, 1), font_size=10,
                                     bold=True, anchor_x="left",
                                     parent=self.view.scene)
        if self._show_member_labels and not self._load_overlay_visible and model.members:
            ids = []
            mids = []
            for mid in sorted(model.members):
                m = model.members[mid]
                ni = model.nodes[m.node_i]
                nj = model.nodes[m.node_j]
                mids.append(((ni.x + nj.x) / 2, (ni.y + nj.y) / 2,
                             (ni.z + nj.z) / 2))
                ids.append(str(mid))
            if mids:
                self._member_labels = Text(ids, pos=np.array(mids, float),
                                           color=(0.2, 0.6, 1, 1), font_size=10,
                                           bold=True, parent=self.view.scene)
        self.canvas.update()

    # ------------------------------------------------------------------ events
    def _on_resize(self, event) -> None:
        pass

    def _on_key(self, event) -> None:
        key = (event.key.name if event.key else "").upper()
        if key in ("R","HOME"):
            self.reset_camera()
        elif key == "P":
            self.set_pan_mode(not self._pan_mode)
        elif key == "N":
            self.toggle_node_labels()
        elif key == "M":
            self.toggle_member_labels()
        self.canvas.update()

    def close(self) -> None:
        try:
            self.canvas.close()
        except Exception:  # noqa: BLE001
            pass
