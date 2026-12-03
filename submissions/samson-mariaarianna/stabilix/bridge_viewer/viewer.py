"""Interactive 3D geometry viewer (VisPy + PyQt6). Display only.

Run from the development folder:
    python -m bridge_viewer "<model folder>"
    python -m bridge_viewer "<model folder>" --screenshot output\view.png

Mouse (VisPy TurntableCamera):
    left-drag            rotate (orbit)
    wheel / right-drag   zoom
    Shift + left-drag    pan
    Shift + right-drag   change field of view
Keys:  R reset view   N toggle node IDs   M toggle member IDs   L toggle legend

Geometry is drawn in its source coordinates (m) with no scaling, so
proportions are unchanged.  Colours, camera and the axis triad are
display-only.  No loads, deflected shapes, force diagrams or results.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

from bridge_importer import load_model

from .scene_data import (STATUS_BANNER, SceneData, axis_triad,
                         build_scene_data, default_camera)

HELP = ("Left-drag rotate | Wheel/right-drag zoom | Shift+left-drag pan | "
        "R reset | N node IDs | M member IDs | L legend")


class GeometryViewer:
    def __init__(self, sd: SceneData, size=(1400, 860), show=True):
        from vispy import app, scene
        app.use_app("pyqt6")
        self.sd = sd
        self.scene = scene
        title = f"{sd.model_name} — 3D geometry viewer ({STATUS_BANNER})"
        self.canvas = scene.SceneCanvas(title=title, size=size, show=False,
                                        bgcolor="white", keys="interactive")
        # Host the canvas in a QMainWindow instead of showing the VisPy
        # QOpenGLWidget as a top-level window.  On this Windows/AMD/Qt6 setup
        # the top-level canvas rendered correctly into its framebuffer but
        # was presented as a black window (bug fix 2026-10-25).
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QMainWindow
        self.window = QMainWindow()
        self.window.setWindowTitle(title)
        self.window.setCentralWidget(self.canvas.native)
        self.window.resize(*size)
        self.canvas.native.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.view = self.canvas.central_widget.add_view()
        self.view.camera = scene.cameras.TurntableCamera()
        self._camera_defaults = default_camera(sd)
        self.reset_camera()

        v = scene.visuals
        # members: one line segment per valid member, colour by group
        self.lines = v.Line(pos=sd.segments, color=sd.segment_colors(),
                            connect="segments", width=1.5, method="gl",
                            parent=self.view.scene)
        # nodes
        self.nodes = v.Markers(parent=self.view.scene)
        self.nodes.set_data(sd.positions, size=3, face_color=(0.2, 0.2, 0.2, 1),
                            edge_width=0)
        # support LOCATIONS only (restraints TBD) - hollow red squares
        self.supports = v.Markers(parent=self.view.scene)
        if len(sd.support_positions):
            self.supports.set_data(sd.support_positions, size=14, symbol="square",
                                   face_color=(1, 1, 1, 0), edge_color=(0.85, 0, 0, 1),
                                   edge_width=2)
        # display-only axis triad at source origin
        pts, length = axis_triad(sd)
        v.Line(pos=pts, connect="segments", width=3, method="gl",
               color=np.array([(1, 0, 0, 1)] * 2 + [(0, 0.6, 0, 1)] * 2 + [(0, 0, 1, 1)] * 2),
               parent=self.view.scene)
        for label, p, c in (("X", (length * 1.1, 0, 0), "red"),
                            ("Y", (0, length * 1.1, 0), "green"),
                            ("Z", (0, 0, length * 1.1), "blue")):
            v.Text(label, pos=p, color=c, font_size=12, bold=True, parent=self.view.scene)

        # ID labels (hidden until toggled); text is the source ID
        self.node_labels = v.Text([str(n) for n in sd.node_ids], pos=sd.positions,
                                  color=(0.1, 0.1, 0.1, 1), font_size=6,
                                  anchor_x="left", parent=self.view.scene)
        mids = (sd.segments[0::2] + sd.segments[1::2]) / 2 if len(sd.segments) else np.zeros((0, 3))
        self.member_labels = v.Text([str(m) for m in sd.member_ids], pos=mids,
                                    color=(0.0, 0.2, 0.6, 1), font_size=6,
                                    parent=self.view.scene)
        self.node_labels.visible = False
        self.member_labels.visible = False

        # 2D overlay: title + status panel + legend + help (pixel coordinates)
        self._overlay = []
        self._text(f"{sd.model_name} — 3D Geometry Viewer", (14, 24), 15, bold=True)
        y = 66
        for i, line in enumerate(sd.status_lines):
            colour = (0.75, 0, 0, 1) if i == 0 or "FAILED" in line else (0.1, 0.1, 0.1, 1)
            self._text(line, (14, y), 10, bold=(i == 0), color=colour)
            y += 18
        self._text("Support markers (red squares) show locations only; restraints TBD.",
                   (14, y + 4), 9, color=(0.35, 0.35, 0.35, 1))
        self.legend = []
        ly = 66
        for g, c in self.sd.group_colors.items():
            n = self.sd.member_groups.count(g)
            self.legend.append(self._text(f"—— {g} ({n})", (size[0] - 240, ly), 9,
                                          color=c))
            ly += 16
        self.help = self._text(HELP, (14, size[1] - 22), 9, color=(0.3, 0.3, 0.3, 1))
        self.canvas.events.resize.connect(self._on_resize)
        self.canvas.events.key_press.connect(self._on_key)
        if show:
            self.window.show()
            self.canvas.native.setFocus()   # keys R / N / M / L
        # The OS may already have resized the window when it was shown
        # (e.g. clamped to the screen), so lay out the overlay once now.
        self._on_resize(None)

    def close(self):
        """Close the canvas and its host window."""
        self.canvas.close()
        self.window.close()

    def _text(self, text, pos, size, bold=False, color=(0.1, 0.1, 0.1, 1)):
        t = self.scene.visuals.Text(text, pos=pos, font_size=size, bold=bold,
                                    # canvas pixel y points down, so "bottom"
                                    # makes the text extend downward from pos
                                    color=color, anchor_x="left", anchor_y="bottom",
                                    parent=self.canvas.scene)
        self._overlay.append(t)
        return t

    def _on_resize(self, event):
        # canvas.size is in logical pixels (same units as overlay positions);
        # event.size can be physical pixels on high-DPI displays.
        w, h = self.canvas.size
        for i, t in enumerate(self.legend):
            t.pos = (w - 240, 66 + 16 * i)
        self.help.pos = (14, h - 22)

    def _on_key(self, event):
        key = (event.key.name if event.key else "").upper()
        if key == "R":
            self.reset_camera()
        elif key == "N":
            self.node_labels.visible = not self.node_labels.visible
        elif key == "M":
            self.member_labels.visible = not self.member_labels.visible
        elif key == "L":
            for t in self.legend:
                t.visible = not t.visible
        self.canvas.update()

    def reset_camera(self):
        cam, d = self.view.camera, self._camera_defaults
        cam.fov = d["fov"]
        cam.up = d["up"]
        cam.center = d["center"]
        cam.azimuth = d["azimuth"]
        cam.elevation = d["elevation"]
        cam.scale_factor = d["scale_factor"]

    def screenshot(self, path) -> Path:
        from vispy import io
        img = self.canvas.render()
        path = Path(path)
        if path.exists():
            raise FileExistsError(f"{path} already exists; choose a new name")
        path.parent.mkdir(parents=True, exist_ok=True)
        io.write_png(str(path), img)
        return path


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Display-only 3D geometry viewer")
    p.add_argument("model_dir")
    p.add_argument("--screenshot", help="render one PNG (new file) and exit")
    p.add_argument("--auto-close", type=float, default=0.0,
                   help="close the window after N seconds (for smoke checks)")
    args = p.parse_args(argv)

    model = load_model(args.model_dir)
    sd = build_scene_data(model)
    text = "\n".join(sd.status_lines)
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(enc)
    except UnicodeEncodeError:          # e.g. Windows console code page
        text = text.replace("—", "-")
    print(text)
    from vispy import app
    viewer = GeometryViewer(sd, show=not args.screenshot)
    if args.screenshot:
        print(f"wrote {viewer.screenshot(args.screenshot)}")
        viewer.close()
        return 0
    if args.auto_close > 0:
        timer = app.Timer(interval=args.auto_close, iterations=1, start=True,
                          connect=lambda ev: viewer.close())
        viewer._timer = timer
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
