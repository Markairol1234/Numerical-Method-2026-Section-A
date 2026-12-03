"""
ui/viewer3d_gl.py

Golden Gate Bridge - Architectural 3D Visualization (realistic pass).

What changed compared with the previous version
-----------------------------------------------
* Static scene is compiled ONCE into OpenGL display lists, so orbiting is fast
  (the old version re-ran ~100k Python glVertex calls on every frame).
* Sun light is positioned in WORLD space every frame (it used to be set while
  the modelview matrix was identity, so the light rotated with the camera).
* Atmospheric haze (GL fog) that matches the horizon colour.
* Real sky dome (hemisphere + sun glow) and soft textured cloud billboards.
* 3D terrain heightfield (Presidio / Marin Headlands), beach, seabed, rocks.
* Water with depth colour (turquoise shallows -> deep blue), shoreline foam,
  alpha blending and sun glints.
* Towers rebuilt: tapered cellular legs with setbacks, deep portal struts and
  X-bracing ACROSS the roadway (the old towers had no transverse portal).
* Cables / suspenders / railings are International Orange (they were black).
* Deck: roadway, sidewalks, lane markings, Warren stiffening truss, floor beams.
* Fort Point (brick casemates), Fort Point Arch, pylons, anchorage housings,
  approach viaducts with steel bents.
* Camera presets (keys 1-4) and a camera that never sinks into the ground.

Model contract (unchanged): model.nodes[id].x/.y and
model.elements[id].group in {"Tower","MainCable","Suspender","Deck"} with .i/.j.
Units are assumed to be mm for the real bridge; everything is scaled from the
model span, so other units still work (M = model units per real metre).
"""

import math
import os
import random
import sys
import time
import traceback

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter, QColor, QFont, QSurfaceFormat
from PyQt6.QtOpenGLWidgets import QOpenGLWidget
from PyQt6.QtWidgets import QSizePolicy

from OpenGL.GL import (
    GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT,
    GL_DEPTH_TEST, GL_LEQUAL, GL_CULL_FACE, GL_BACK, GL_CCW,
    GL_LIGHTING, GL_LIGHT0, GL_LIGHT1, GL_POSITION, GL_AMBIENT,
    GL_DIFFUSE, GL_SPECULAR, GL_SHININESS, GL_NORMALIZE,
    GL_QUADS, GL_TRIANGLES, GL_TRIANGLE_FAN,
    GL_MODELVIEW, GL_PROJECTION,
    GL_LIGHT_MODEL_AMBIENT, GL_LIGHT_MODEL_TWO_SIDE,
    GL_SMOOTH, GL_BLEND, GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA,
    GL_FRONT_AND_BACK, GL_AMBIENT_AND_DIFFUSE, GL_COLOR_MATERIAL,
    GL_FOG, GL_FOG_MODE, GL_FOG_COLOR, GL_FOG_DENSITY, GL_EXP2,
    GL_TEXTURE_2D, GL_RGBA, GL_UNSIGNED_BYTE, GL_LINEAR,
    GL_TEXTURE_MIN_FILTER, GL_TEXTURE_MAG_FILTER,
    GL_TEXTURE_WRAP_S, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE,
    GL_COMPILE, GL_POLYGON_OFFSET_FILL, GL_MULTISAMPLE,
    GL_SCISSOR_TEST, GL_STENCIL_TEST,
    GL_VERTEX_ARRAY, GL_NORMAL_ARRAY, GL_COLOR_ARRAY, GL_FLOAT, GL_UNSIGNED_INT,
    glClearColor, glClear, glEnable, glDisable, glCullFace, glFrontFace,
    glLightfv, glLightModelfv, glLightModeli,
    glShadeModel, glDepthFunc, glDepthMask,
    glMatrixMode, glLoadIdentity, glPushMatrix, glPopMatrix, glTranslatef,
    glBegin, glEnd, glVertex3f, glNormal3f, glColor3f, glColor4f, glTexCoord2f,
    glMaterialfv, glMaterialf, glColorMaterial, glPolygonOffset, glViewport,
    glBlendFunc, glFogi, glFogf, glFogfv,
    glGenLists, glNewList, glEndList, glCallList, glDeleteLists,
    glGenTextures, glBindTexture, glTexParameteri, glTexImage2D,
    glEnableClientState, glDisableClientState,
    glVertexPointer, glNormalPointer, glColorPointer, glDrawElements,
    glMultMatrixf, glStencilFunc, glStencilOp, glRotatef, glPointSize,
    glTexCoordPointer, glDrawArrays, glTexGeni, glTexGenfv,
    GL_STENCIL_BUFFER_BIT, GL_EQUAL, GL_INCR, GL_KEEP, GL_ONE, GL_POINTS, GL_POINT_SMOOTH,
    GL_TEXTURE_COORD_ARRAY, GL_TEXTURE_GEN_S, GL_TEXTURE_GEN_MODE, GL_S,
    GL_OBJECT_LINEAR, GL_OBJECT_PLANE,
)
from OpenGL.GLU import gluPerspective, gluLookAt

# =============================================================================
# PALETTE
# =============================================================================
INTL_ORANGE   = (0.735, 0.245, 0.150)     # International Orange (warmer / earthier)
INTL_ORANGE_D = (0.520, 0.150, 0.090)
INTL_ORANGE_L = (0.800, 0.315, 0.195)
LAMP          = (0.960, 0.920, 0.780)
TYRE          = (0.050, 0.050, 0.055)
TYRE2         = (0.095, 0.095, 0.105)
RIM           = (0.700, 0.720, 0.750)
HUB           = (0.340, 0.350, 0.380)

DECK_ASPHALT  = (0.215, 0.215, 0.230)
DECK_UNDER    = (0.330, 0.100, 0.080)
SIDEWALK      = (0.640, 0.620, 0.590)
ROAD_YELLOW   = (0.930, 0.800, 0.120)
ROAD_WHITE    = (0.930, 0.930, 0.940)

CONCRETE      = (0.740, 0.715, 0.670)
CONCRETE_D    = (0.560, 0.540, 0.500)
BARRIER       = (0.800, 0.790, 0.760)
STONE         = (0.520, 0.490, 0.450)
STONE_LIGHT   = (0.760, 0.710, 0.620)
FORT_BRICK    = (0.640, 0.340, 0.240)
FORT_BRICK_D  = (0.470, 0.240, 0.170)
FORT_DARK     = (0.090, 0.065, 0.055)

SKY_HORIZON   = (0.76, 0.85, 0.93)      # also used as fog colour
SKY_MID       = (0.40, 0.62, 0.86)
SKY_ZENITH    = (0.13, 0.33, 0.66)

_s = (-0.30, 0.62, 0.72)                # direction TOWARDS the sun (world space)
SUN_DIR = tuple(c / math.sqrt(sum(v * v for v in _s)) for c in _s)

WATER_SHALLOW = np.array((0.20, 0.60, 0.62))
WATER_DEEP    = np.array((0.04, 0.25, 0.40))
FOAM          = np.array((0.92, 0.96, 0.97))
GOLD          = np.array((0.58, 0.52, 0.30))
GREEN         = np.array((0.27, 0.40, 0.21))
SCRUB         = np.array((0.30, 0.36, 0.24))
SAND          = np.array((0.66, 0.58, 0.42))
ROCK_COL      = np.array((0.46, 0.41, 0.35))
SEABED        = np.array((0.30, 0.36, 0.34))


# =============================================================================
# SMALL MATH HELPERS
# =============================================================================
def _lerp3(a, b, t):
    return (a[0] + (b[0] - a[0]) * t,
            a[1] + (b[1] - a[1]) * t,
            a[2] + (b[2] - a[2]) * t)


def _smoothstep(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _mix(a, b, t):
    t = np.asarray(t, dtype=np.float64)[..., None]
    return a * (1.0 - t) + b * t


def _noise(x, z):
    """Cheap smooth pseudo-noise in about [-1, 1] (x, z in metres)."""
    v = (np.sin(x * 0.0021 + 1.3) * np.sin(z * 0.0017 + 0.4)
         + 0.55 * np.sin(x * 0.0053 + z * 0.0041 + 2.0)
         + 0.30 * np.sin(x * 0.0117 - z * 0.0093 + 0.7)
         + 0.16 * np.sin(x * 0.0239 + z * 0.0271 + 4.1))
    return np.clip(v / 1.5, -1.0, 1.0)


def _vsub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vcross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _vnorm(v):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if n < 1e-12:
        return (0.0, 1.0, 0.0)
    return (v[0] / n, v[1] / n, v[2] / n)


def _sky_rgb(e, d):
    t = max(0.0, math.sin(e)) ** 0.55
    if t < 0.45:
        c = _lerp3(SKY_HORIZON, SKY_MID, t / 0.45)
    else:
        c = _lerp3(SKY_MID, SKY_ZENITH, (t - 0.45) / 0.55)
    dot = max(0.0, d[0] * SUN_DIR[0] + d[1] * SUN_DIR[1] + d[2] * SUN_DIR[2])
    glow = 0.30 * dot ** 12 + 0.90 * dot ** 300
    return (min(1.0, c[0] + glow), min(1.0, c[1] + glow * 0.92), min(1.0, c[2] + glow * 0.75))


def _emit_quad(p0, p1, p2, p3, n):
    """Emit one quad inside glBegin(GL_QUADS); winding is fixed to match normal n."""
    c = _vcross(_vsub(p1, p0), _vsub(p3, p0))
    if c[0] * n[0] + c[1] * n[1] + c[2] * n[2] < 0.0:
        p1, p3 = p3, p1
    glNormal3f(n[0], n[1], n[2])
    glVertex3f(p0[0], p0[1], p0[2])
    glVertex3f(p1[0], p1[1], p1[2])
    glVertex3f(p2[0], p2[1], p2[2])
    glVertex3f(p3[0], p3[1], p3[2])


def _emit_tri(p0, p1, p2, n):
    """Emit one triangle inside glBegin(GL_TRIANGLES); winding fixed to match n."""
    c = _vcross(_vsub(p1, p0), _vsub(p2, p0))
    if c[0] * n[0] + c[1] * n[1] + c[2] * n[2] < 0.0:
        p1, p2 = p2, p1
    glNormal3f(n[0], n[1], n[2])
    glVertex3f(p0[0], p0[1], p0[2])
    glVertex3f(p1[0], p1[1], p1[2])
    glVertex3f(p2[0], p2[1], p2[2])


def _noop(*_a, **_k):
    return None


class _NoGL:
    """Temporarily replace GL calls by no-ops (to compile colour-less geometry display lists)."""

    def __init__(self, names):
        self.names = names
        self.saved = {}

    def __enter__(self):
        g = globals()
        self.saved = {n: g[n] for n in self.names}
        for n in self.names:
            g[n] = _noop

    def __exit__(self, *exc):
        globals().update(self.saved)
        return False


# Lighting presets: index 0 = Day, 1 = Golden hour, 2 = Night. Everything interpolates smoothly.
MODE_NAMES = ("Day", "Golden Hour", "Night")
_ENV = {
    "sky_h": ((0.76, 0.85, 0.93), (0.99, 0.58, 0.30), (0.035, 0.050, 0.100)),
    "sky_m": ((0.40, 0.62, 0.86), (0.88, 0.52, 0.60), (0.015, 0.030, 0.075)),
    "sky_z": ((0.13, 0.33, 0.66), (0.22, 0.26, 0.52), (0.004, 0.008, 0.030)),
    "glow_col": ((1.0, 0.92, 0.75), (1.0, 0.60, 0.25), (0.55, 0.65, 0.95)),
    "glow_broad": (0.0, 0.85, 0.0),
    "glow_tight": (0.9, 1.2, 0.35),
    "light_dir": ((-0.30, 0.62, 0.72), (-0.70, 0.17, -0.69), (-0.45, 0.47, -0.76)),
    "light_col": ((1.00, 0.95, 0.86), (1.00, 0.60, 0.28), (0.30, 0.38, 0.60)),
    "light_amb": ((0.16, 0.18, 0.22), (0.24, 0.15, 0.11), (0.035, 0.045, 0.085)),
    "model_amb": ((0.22, 0.25, 0.30), (0.30, 0.20, 0.16), (0.045, 0.055, 0.095)),
    "fill_dir": ((0.55, 0.25, -0.60), (0.35, 0.35, 0.85), (0.20, 0.30, 0.90)),
    "fill_col": ((0.22, 0.26, 0.34), (0.55, 0.33, 0.20), (0.035, 0.045, 0.090)),
    "fog_den": (0.35, 0.40, 0.55),
    "cloud_top": ((1.0, 0.995, 0.975), (1.0, 0.70, 0.48), (0.10, 0.12, 0.20)),
    "cloud_bot": ((0.74, 0.79, 0.88), (0.66, 0.40, 0.45), (0.05, 0.06, 0.11)),
    "cloud_a": (1.0, 0.95, 0.55),
    "star": (0.0, 0.0, 1.0),
    "lamp": (0.0, 0.45, 1.0),
    "flood": (0.0, 0.25, 1.0),
    "veh_light": (0.0, 0.85, 1.0),
    "water_spec": ((0.55, 0.58, 0.60), (1.0, 0.72, 0.38), (0.55, 0.62, 0.80)),
    "water_shine": (72.0, 40.0, 60.0),
    "water_refl": (0.12, 0.30, 0.20),
    "shadow": (0.40, 0.30, 0.0),
    "wisp_col": ((0.96, 0.97, 0.98), (1.0, 0.78, 0.64), (0.30, 0.34, 0.46)),
    "wisp_a": (0.20, 0.22, 0.16),
    "disc_col": ((1.0, 0.97, 0.88), (1.0, 0.72, 0.40), (0.80, 0.86, 1.0)),
    "disc_a": (0.50, 1.0, 0.90),
    "disc_size": (0.030, 0.065, 0.026),
}


def _env_at(tod):
    """Interpolate the lighting presets at time-of-day parameter tod in [0, 2]."""
    tod = min(2.0, max(0.0, tod))
    i = 0 if tod < 1.0 else 1
    f = tod - i
    out = {}
    for k, v in _ENV.items():
        a, b = v[i], v[i + 1]
        if isinstance(a, tuple):
            out[k] = tuple(a[j] + (b[j] - a[j]) * f for j in range(len(a)))
        else:
            out[k] = a + (b - a) * f
    out["light_dir"] = _vnorm(out["light_dir"])
    out["fill_dir"] = _vnorm(out["fill_dir"])
    return out


def _icosphere(sub=1):
    t = (1.0 + 5.0 ** 0.5) / 2.0
    raw = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0),
           (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t),
           (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
    faces = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11),
             (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
             (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9),
             (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    verts = [_vnorm(p) for p in raw]
    for _ in range(sub):
        cache = {}
        new_faces = []

        def mid(a, b):
            key = (min(a, b), max(a, b))
            if key not in cache:
                p = _vnorm(((verts[a][0] + verts[b][0]) * 0.5,
                            (verts[a][1] + verts[b][1]) * 0.5,
                            (verts[a][2] + verts[b][2]) * 0.5))
                verts.append(p)
                cache[key] = len(verts) - 1
            return cache[key]

        for (a, b, c) in faces:
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            new_faces += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        faces = new_faces
    return np.array(verts, dtype=np.float64), np.array(faces, dtype=np.int64)


# =============================================================================
# VIEWER
# =============================================================================
class Viewer3DGL(QOpenGLWidget):
    selection_changed = pyqtSignal(object, object)

    # ---- tuning knobs -------------------------------------------------------
    FOV_DEG = 48.0
    FOG_DENSITY_PER_L = 0.35      # bigger = hazier (L = bridge length)
    GRID_N = 321                  # terrain / water grid resolution
    PANEL_M = 7.6                 # stiffening-truss panel length in metres
    N_CLOUDS = 26
    PATCH = (80, 241)             # grid index range of the ANIMATED water patch
    TICK_MS = 33                  # animation timer (about 30 fps)
    N_WISPS = 70

    # (wavelength m, amplitude m, dir x, dir z, phase)
    WAVES = ((260.0, 0.35, 0.80, 0.60, 0.3),
             (150.0, 0.20, -0.40, 0.92, 1.7),
             (95.0, 0.10, 0.90, -0.43, 4.0))
    # ripples: used for shading normals only (they make the sun / moon glitter shimmer)
    SMALL_WAVES = ((38.0, 0.06, 0.60, 0.80, 1.0),
                   (23.0, 0.04, -0.80, 0.60, 2.2),
                   (14.0, 0.025, 0.95, 0.30, 0.4))

    def __init__(self, parent=None):
        super().__init__(parent)
        fmt = QSurfaceFormat()
        fmt.setSamples(4)                  # MSAA: removes jagged cables/trusses
        fmt.setDepthBufferSize(24)
        fmt.setStencilBufferSize(8)        # needed for the shadow pass
        self.setFormat(fmt)

        self.setMinimumSize(480, 360)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.model = None
        self.title = "Golden Gate Bridge \u2014 Architectural View"

        # camera (orbit around self._target + self._pan)
        self.yaw = 0.0
        self.pitch = 0.0
        self.distance = 1.0                # zoom multiplier (wheel)
        self._target = [0.0, 0.0, 0.0]
        self._pan = [0.0, 0.0, 0.0]
        self._cam_dist0 = 1.0
        self._cam_d = 1.0
        self._preset = "hero"

        self._dragging = False
        self._panning = False
        self._last_mx = 0.0
        self._last_my = 0.0

        # model-derived values (filled by _recompute_bounds)
        self._model_center = (0.0, 0.0, 0.0)
        self._model_radius = 1.0
        self._model_xmin = 0.0
        self._model_xmax = 1.0
        self._L = 1.0
        self._m = 1.0
        self._sea = 0.0
        self._tower_z_half = 14000.0
        self._deck_half_w = 11800.0
        self._deck_x = np.array([0.0, 1.0])
        self._deck_y = np.array([0.0, 0.0])
        self._towers = []
        self._tower_y = (0.0, 1.0)
        self._fort_z = 0.0
        self._fort_xz = (0.0, 0.0)
        self._cable_x = None
        self._cable_y = None
        self._road_h = (60.0, 60.0)
        self._ico = None
        self._x_el = (0.0, 0.0)
        self._eye_now = (0.0, 0.0, 0.0)

        self._gl_ready = False
        self._scene_dirty = True
        self._lists = {}
        self._cloud_tex = None
        self._glow_tex = None
        self._streak_tex = None
        self._flood_tex = None
        self._shadow_mode = False
        self._lamps = []
        self._lamp_pos = np.zeros((0, 3))
        self._water_patch = None
        self._flood_src = []

        # lighting mode / animation state
        self._mode = 0                     # 0 day, 1 golden hour, 2 night
        self._tod = 0.0                    # smoothly follows self._mode
        self._fog_on = True
        self._traffic_on = True
        self._paused = False
        self._time = 0.0
        self._last_t = time.perf_counter()
        self._buttons = []
        self._timer = QTimer(self)
        self._timer.setInterval(self.TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # =========================================================================
    # PUBLIC API (unchanged signatures)
    # =========================================================================
    def set_model(self, model, title=""):
        self.model = model
        if title:
            self.title = title
        self._recompute_bounds()
        self._scene_dirty = True
        self.set_preset("hero")

    def set_result(self, result):
        self.update()

    def set_view_state(self, **kwargs):
        self.update()

    def refresh(self):
        self.update()

    def rebuild(self):
        """Call after the model geometry changed (rebuilds display lists)."""
        self._recompute_bounds()
        self._scene_dirty = True
        self.update()

    def reset_view(self):
        self.set_preset("hero")

    def set_preset(self, name):
        self._preset = name
        if self.model is None or not self.model.nodes:
            return
        eye, tgt = self._preset_pose(name)
        self._set_pose(eye, tgt)
        self.update()

    # =========================================================================
    # MODEL ANALYSIS
    # =========================================================================
    def _recompute_bounds(self):
        m = self.model
        if m is None or not m.nodes:
            return
        xs = [n.x for n in m.nodes.values()]
        ys = [n.y for n in m.nodes.values()]
        self._model_xmin = min(xs)
        self._model_xmax = max(xs)
        self._L = max(1.0, self._model_xmax - self._model_xmin)
        self._m = self._L / 1966.0            # model units per real metre
        M = self._m
        dx = self._L
        dy = max(ys)
        self._model_center = ((self._model_xmin + self._model_xmax) / 2.0, dy / 2.0, 0.0)
        self._model_radius = max(1.0, math.sqrt(dx * dx + dy * dy) / 2.0)

        self._sea = -0.05 * M
        self._tower_z_half = 14.0 * M
        self._deck_half_w = 11.8 * M

        # deck profile (sorted by x) for interpolation
        deck_nodes = {}
        for el in m.elements.values():
            if el.group == "Deck":
                deck_nodes[el.i] = m.nodes[el.i]
                deck_nodes[el.j] = m.nodes[el.j]
        if deck_nodes:
            pts = sorted((n.x, n.y) for n in deck_nodes.values())
            self._deck_x = np.array([p[0] for p in pts], dtype=np.float64)
            self._deck_y = np.array([p[1] for p in pts], dtype=np.float64)
        else:
            self._deck_x = np.array([self._model_xmin, self._model_xmax], dtype=np.float64)
            self._deck_y = np.array([67.0 * M, 67.0 * M], dtype=np.float64)

        # towers: cluster tower-node x positions (robust to 1 or 2 columns per tower)
        tower_els = [el for el in m.elements.values() if el.group == "Tower"]
        self._towers = []
        self._tower_y = (0.0, 227.0 * M)
        if tower_els:
            pts = []
            for el in tower_els:
                for k in (el.i, el.j):
                    n = m.nodes[k]
                    pts.append((n.x, n.y))
            xs_t = sorted(p[0] for p in pts)
            clusters = []
            for x in xs_t:
                if clusters and x - clusters[-1][-1] < 60.0 * M:
                    clusters[-1].append(x)
                else:
                    clusters.append([x])
            self._towers = [sum(c) / len(c) for c in clusters]
            self._tower_y = (min(p[1] for p in pts), max(p[1] for p in pts))

        # vertical camber: the deck rises towards mid-span (centre unchanged, towers lowered)
        if len(self._towers) >= 2:
            x1, x2 = self._towers[0], self._towers[-1]
            xm, half = 0.5 * (x1 + x2), max(1.0, 0.5 * (x2 - x1))
            sc = (self._deck_x - xm) / half
            hc = 4.5 * M
            self._deck_y = self._deck_y + hc * np.clip(1.0 - sc * sc, 0.0, 1.0) - hc

        # main-cable polyline (used for procedural suspenders + end anchorages)
        cab = {}
        for el in m.elements.values():
            if el.group == "MainCable":
                for k in (el.i, el.j):
                    n = m.nodes[k]
                    cab[k] = (n.x, n.y)
        if len(cab) >= 2:
            pts = sorted(cab.values())
            self._cable_x = np.array([p[0] for p in pts], dtype=np.float64)
            self._cable_y = np.array([p[1] for p in pts], dtype=np.float64)
        else:
            self._cable_x = self._cable_y = None

        # road platforms on land (metres above sea) so the deck meets the ground
        yd_s = float(np.interp(self._model_xmin, self._deck_x, self._deck_y))
        yd_n = float(np.interp(self._model_xmax, self._deck_x, self._deck_y))
        self._road_h = ((yd_s - 1.05 * M - self._sea) / M, (yd_n - 1.05 * M - self._sea) / M)

        # Fort Point sits UNDER the arch, between pylons S1 and S2, inland of S2
        self._fort_z = 0.0
        self._fort_xz = (self._model_xmin - 75.0 * M, 0.0)

        # where the hillside reaches the underside of the approach truss (viaduct ends there)
        x_el = []
        for sign, xend in ((-1.0, self._model_xmin), (1.0, self._model_xmax)):
            yd = float(np.interp(xend, self._deck_x, self._deck_y))
            ybot = yd - 8.6 * M
            found = xend + sign * 320.0 * M
            for k in range(3, 40):
                xx = xend + sign * k * 10.0 * M
                if float(self._terrain_y(xx, 0.0, raw=True)) >= ybot + 2.0 * M:
                    found = xx
                    break
            x_el.append(found)
        self._x_el = (x_el[0], x_el[1])

    # =========================================================================
    # CAMERA
    # =========================================================================
    def _preset_pose(self, name):
        M, L = self._m, self._L
        xmin, xmax = self._model_xmin, self._model_xmax
        cx = 0.5 * (xmin + xmax)
        yd = float(np.interp(xmin, self._deck_x, self._deck_y))
        xt = self._towers[0] if self._towers else xmin + 343.0 * M
        if name == "overview":
            return (cx, 110.0 * M, 1.35 * L), (cx, 95.0 * M, 0.0)
        if name == "tower":
            return (xt - 150.0 * M, 25.0 * M, 175.0 * M), (xt, 125.0 * M, 0.0)
        if name == "deck":
            return (xmin + 40.0 * M, yd + 3.2 * M, -4.0 * M), (xmin + 190.0 * M, yd + 14.0 * M, -2.0 * M)
        # "hero": viewpoint just off the south shore, Fort Point + arch + south tower in frame
        return (xmin + 200.0 * M, 14.0 * M, 330.0 * M), (xmin + 150.0 * M, 105.0 * M, -20.0 * M)

    def _set_pose(self, eye, tgt):
        off = (eye[0] - tgt[0], eye[1] - tgt[1], eye[2] - tgt[2])
        d = max(1e-6, math.sqrt(off[0] ** 2 + off[1] ** 2 + off[2] ** 2))
        self._target = [float(tgt[0]), float(tgt[1]), float(tgt[2])]
        self._pan = [0.0, 0.0, 0.0]
        self._cam_dist0 = d
        self.distance = 1.0
        self.pitch = math.asin(max(-1.0, min(1.0, off[1] / d)))
        self.yaw = math.atan2(off[0], off[2])

    def _eye_target(self):
        M = self._m
        tx = self._target[0] + self._pan[0]
        ty = self._target[1] + self._pan[1]
        tz = self._target[2] + self._pan[2]
        d = max(self._cam_dist0 / self.distance, 4.0 * M)
        cp = math.cos(self.pitch)
        ex = tx + d * cp * math.sin(self.yaw)
        ey = ty + d * math.sin(self.pitch)
        ez = tz + d * cp * math.cos(self.yaw)
        ground = float(self._terrain_y(ex, ez))
        ey = max(ey, ground + 3.0 * M, self._sea + 3.0 * M)
        self._cam_d = d
        return (ex, ey, ez), (tx, ty, tz)

    # =========================================================================
    # OPENGL LIFECYCLE
    # =========================================================================
    def initializeGL(self):
        try:
            self._setup_gl_state()
            self._ensure_textures()
            self._gl_ready = True
        except Exception:
            traceback.print_exc()

    def resizeGL(self, w, h):
        glViewport(0, 0, w, h)

    def _setup_gl_state(self):
        """Called every frame: Qt's QPainter overlay changes GL state behind our back."""
        glDisable(GL_SCISSOR_TEST)
        glDisable(GL_STENCIL_TEST)
        glDisable(GL_TEXTURE_2D)
        glEnable(GL_DEPTH_TEST)
        glDepthFunc(GL_LEQUAL)
        glDepthMask(True)
        glEnable(GL_CULL_FACE)
        glCullFace(GL_BACK)
        glFrontFace(GL_CCW)
        glEnable(GL_LIGHTING)
        glEnable(GL_LIGHT0)
        glEnable(GL_LIGHT1)
        glEnable(GL_NORMALIZE)
        glEnable(GL_COLOR_MATERIAL)
        glColorMaterial(GL_FRONT_AND_BACK, GL_AMBIENT_AND_DIFFUSE)
        glMaterialfv(GL_FRONT_AND_BACK, GL_SPECULAR, (0.0, 0.0, 0.0, 1.0))
        glLightfv(GL_LIGHT0, GL_AMBIENT, (0.16, 0.18, 0.22, 1.0))
        glLightfv(GL_LIGHT0, GL_DIFFUSE, (1.00, 0.95, 0.86, 1.0))
        glLightfv(GL_LIGHT0, GL_SPECULAR, (0.95, 0.90, 0.80, 1.0))
        glLightfv(GL_LIGHT1, GL_AMBIENT, (0.00, 0.00, 0.00, 1.0))
        glLightfv(GL_LIGHT1, GL_DIFFUSE, (0.22, 0.26, 0.34, 1.0))
        glLightfv(GL_LIGHT1, GL_SPECULAR, (0.0, 0.0, 0.0, 1.0))
        glLightModelfv(GL_LIGHT_MODEL_AMBIENT, (0.22, 0.25, 0.30, 1.0))
        glLightModeli(GL_LIGHT_MODEL_TWO_SIDE, 1)
        glShadeModel(GL_SMOOTH)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glEnable(GL_MULTISAMPLE)

    def _make_cloud_texture(self):
        n = 128
        yy, xx = np.mgrid[0:n, 0:n]
        xx = (xx + 0.5) / n * 2.0 - 1.0
        yy = (yy + 0.5) / n * 2.0 - 1.0
        rr = np.sqrt(xx * xx + yy * yy)
        a = np.exp(-(rr * 1.9) ** 2.2) * (rr < 1.0)
        a *= 0.80 + 0.20 * np.sin(xx * 7.1 + 1.0) * np.sin(yy * 6.3 + 2.0)
        img = np.zeros((n, n, 4), dtype=np.uint8)
        img[..., :3] = 255
        img[..., 3] = (np.clip(a, 0.0, 1.0) * 255).astype(np.uint8)
        tex = glGenTextures(1)
        glBindTexture(GL_TEXTURE_2D, tex)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, n, n, 0, GL_RGBA, GL_UNSIGNED_BYTE, img)
        glBindTexture(GL_TEXTURE_2D, 0)
        return tex

    def _upload_tex(self, img):
        img = np.ascontiguousarray(img, dtype=np.uint8)
        h, w = img.shape[0], img.shape[1]
        tex = glGenTextures(1)
        glBindTexture(GL_TEXTURE_2D, tex)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, img)
        glBindTexture(GL_TEXTURE_2D, 0)
        return tex

    def _ensure_textures(self):
        if self._cloud_tex is None:
            self._cloud_tex = self._make_cloud_texture()
        if self._glow_tex is None:                      # soft round glow (lamps, sun, moon, fog)
            n = 128
            yy, xx = np.mgrid[0:n, 0:n]
            xx = (xx + 0.5) / n * 2.0 - 1.0
            yy = (yy + 0.5) / n * 2.0 - 1.0
            a = np.exp(-(np.sqrt(xx * xx + yy * yy) * 2.4) ** 2.0)
            img = np.full((n, n, 4), 255, dtype=np.uint8)
            img[..., 3] = (np.clip(a, 0.0, 1.0) * 255).astype(np.uint8)
            self._glow_tex = self._upload_tex(img)
        if self._streak_tex is None:                    # light trail: bright at u=0, fades along u
            h, w = 64, 128
            yy, xx = np.mgrid[0:h, 0:w]
            u = (xx + 0.5) / w
            v = (yy + 0.5) / h * 2.0 - 1.0
            a = (1.0 - u) ** 1.6 * np.exp(-(v * 2.2) ** 2)
            img = np.full((h, w, 4), 255, dtype=np.uint8)
            img[..., 3] = (np.clip(a, 0.0, 1.0) * 255).astype(np.uint8)
            self._streak_tex = self._upload_tex(img)
        if self._flood_tex is None:                     # vertical fade for floodlights
            w = 256
            xx = (np.arange(w) + 0.5) / w
            a = (1.0 - xx) ** 1.6
            img = np.full((2, w, 4), 255, dtype=np.uint8)
            img[..., 3] = (np.clip(a, 0.0, 1.0) * 255).astype(np.uint8)[None, :]
            self._flood_tex = self._upload_tex(img)

    # =========================================================================
    # FRAME
    # =========================================================================
    def _apply_lights(self, env):
        ld, fd = env["light_dir"], env["fill_dir"]
        lc, la = env["light_col"], env["light_amb"]
        fc, ma = env["fill_col"], env["model_amb"]
        glLightfv(GL_LIGHT0, GL_POSITION, (ld[0], ld[1], ld[2], 0.0))      # sun / moon (world space)
        glLightfv(GL_LIGHT0, GL_DIFFUSE, (lc[0], lc[1], lc[2], 1.0))
        glLightfv(GL_LIGHT0, GL_SPECULAR, (lc[0], lc[1], lc[2], 1.0))
        glLightfv(GL_LIGHT0, GL_AMBIENT, (la[0], la[1], la[2], 1.0))
        glLightfv(GL_LIGHT1, GL_POSITION, (fd[0], fd[1], fd[2], 0.0))      # sky / bounce fill
        glLightfv(GL_LIGHT1, GL_DIFFUSE, (fc[0], fc[1], fc[2], 1.0))
        glLightModelfv(GL_LIGHT_MODEL_AMBIENT, (ma[0], ma[1], ma[2], 1.0))

    def paintGL(self):
        w, h = max(1, self.width()), max(1, self.height())
        env = _env_at(self._tod)
        sh = env["sky_h"]
        glViewport(0, 0, w, h)
        glClearColor(sh[0], sh[1], sh[2], 1.0)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT)
        if not self._gl_ready or self.model is None or not self.model.nodes:
            return

        self._setup_gl_state()
        if self._scene_dirty or not self._lists:
            self._build_scene()

        eye, tgt = self._eye_target()
        self._eye_now = eye
        near = max(1.5 * self._m, 0.012 * self._cam_d)
        far = self._L * 12.0

        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        gluPerspective(self.FOV_DEG, w / h, near, far)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()
        gluLookAt(eye[0], eye[1], eye[2], tgt[0], tgt[1], tgt[2], 0.0, 1.0, 0.0)
        self._apply_lights(env)                      # AFTER the view matrix -> world-space lights

        # --- sky pass (no fog / lighting / depth writes), centred on the eye ---
        glDisable(GL_FOG)
        glDisable(GL_LIGHTING)
        glDisable(GL_CULL_FACE)
        glDepthMask(False)
        glPushMatrix()
        glTranslatef(eye[0], eye[1], eye[2])
        self._draw_sky(env)
        glPopMatrix()
        glDepthMask(True)
        glEnable(GL_LIGHTING)
        glEnable(GL_CULL_FACE)

        # --- world pass with atmospheric haze ---
        glEnable(GL_FOG)
        glFogi(GL_FOG_MODE, GL_EXP2)
        glFogfv(GL_FOG_COLOR, (sh[0], sh[1], sh[2], 1.0))
        glFogf(GL_FOG_DENSITY, env["fog_den"] / self._L)

        glCallList(self._lists["terrain"])
        glCallList(self._lists["structures"])
        if self._traffic_on:
            self._draw_vehicles(eye)

        sp = env["water_spec"]                       # animated bay water (alpha blended, after opaque)
        glMaterialfv(GL_FRONT_AND_BACK, GL_SPECULAR, (sp[0], sp[1], sp[2], 1.0))
        glMaterialf(GL_FRONT_AND_BACK, GL_SHININESS, env["water_shine"])
        glCallList(self._lists["water_ring"])
        self._draw_water_patch(env, eye)
        glMaterialfv(GL_FRONT_AND_BACK, GL_SPECULAR, (0.0, 0.0, 0.0, 1.0))

        self._draw_shadows(env)
        self._draw_additive(env, eye)                # lamps, floodlights, headlights, reflections
        if self._fog_on:
            glFogfv(GL_FOG_COLOR, (sh[0], sh[1], sh[2], 1.0))
            self._draw_wisps(env, eye)
        glDisable(GL_FOG)

    # =========================================================================
    # DISPLAY-LIST PLUMBING
    # =========================================================================
    def _free_lists(self):
        for lst in self._lists.values():
            try:
                glDeleteLists(lst, 1)
            except Exception:
                pass
        self._lists = {}

    def _compile(self, fn):
        lst = glGenLists(1)
        glNewList(lst, GL_COMPILE)
        try:
            fn()
        except Exception:
            traceback.print_exc()
        finally:
            glEndList()
        return lst

    def _build_scene(self):
        self._free_lists()
        self._ensure_textures()
        self._init_sky_arrays()
        self._init_cloud_arrays()
        self._lists["stars"] = self._compile(self._build_stars)
        self._lists["terrain"] = self._compile(self._build_terrain)
        self._lamps = []
        self._lists["structures"] = self._compile(self._build_structures)
        self._lamp_pos = np.array(self._lamps, dtype=np.float64).reshape(-1, 3)
        self._lists["shadow"] = self._compile(self._build_shadow_geometry)
        self._lists["flood"] = self._compile(self._build_flood_geometry)
        self._init_flood_sources()
        self._lists["beams"] = self._compile(self._build_beams)
        self._prepare_water()
        self._lists["water_ring"] = self._compile(self._build_water_ring)
        self._build_vehicle_lists()
        self._init_traffic()
        self._init_wisps()
        self._scene_dirty = False

    # =========================================================================
    # SKY + CLOUDS (eye-centred, recoloured every frame from the lighting preset)
    # =========================================================================
    def _init_sky_arrays(self):
        R = self._L * 5.0
        n_az, n_el = 48, 28
        e_lo, e_hi = -0.12, math.pi / 2.0
        els = np.array([e_lo + (e_hi - e_lo) * (k / n_el) ** 1.5 for k in range(n_el + 1)])
        azs = np.linspace(0.0, 2.0 * math.pi, n_az + 1)
        E, A = np.meshgrid(els, azs, indexing="ij")
        dirs = np.stack([np.cos(E) * np.cos(A), np.sin(E), np.cos(E) * np.sin(A)], axis=-1).reshape(-1, 3)
        self._sky_dirs = dirs
        self._sky_el = E.reshape(-1)
        self._sky_verts = np.ascontiguousarray(dirs * R, dtype=np.float32)
        idx = np.arange((n_el + 1) * (n_az + 1), dtype=np.uint32).reshape(n_el + 1, n_az + 1)
        a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel()
        self._sky_idx = np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)]).astype(np.uint32).ravel()

    def _sky_colors(self, env):
        t = np.clip(np.sin(self._sky_el), 0.0, 1.0) ** 0.55
        h, m, z = np.array(env["sky_h"]), np.array(env["sky_m"]), np.array(env["sky_z"])
        lo = _mix(h, m, np.clip(t / 0.45, 0.0, 1.0))
        hi = _mix(m, z, np.clip((t - 0.45) / 0.55, 0.0, 1.0))
        c = np.where((t < 0.45)[:, None], lo, hi)
        dot = np.clip(self._sky_dirs @ np.array(env["light_dir"]), 0.0, 1.0)
        glow = env["glow_broad"] * dot ** 4 + env["glow_tight"] * (0.30 * dot ** 12 + 0.90 * dot ** 300)
        c = c + glow[:, None] * np.array(env["glow_col"])[None, :]
        return np.ascontiguousarray(np.clip(c, 0.0, 1.0), dtype=np.float32)

    def _build_stars(self):
        rng = random.Random(77)
        R = self._L * 4.9
        glBegin(GL_POINTS)
        for _ in range(2200):
            az = rng.uniform(0.0, 2.0 * math.pi)
            el = math.asin(rng.uniform(0.05, 1.0))
            glVertex3f(R * math.cos(el) * math.cos(az), R * math.sin(el), R * math.cos(el) * math.sin(az))
        glEnd()

    def _init_cloud_arrays(self):
        rng = random.Random(101)
        R = self._L * 4.6
        P, UV, SH, AL = [], [], [], []
        for _ in range(self.N_CLOUDS):
            az0 = rng.uniform(0.0, 2.0 * math.pi)
            el0 = rng.uniform(math.radians(8.0), math.radians(52.0))
            base_a = rng.uniform(0.55, 0.90)
            scale = rng.uniform(0.7, 1.4)
            for _p in range(rng.randint(8, 15)):
                az = az0 + rng.gauss(0.0, 0.06 * scale) / max(0.35, math.cos(el0))
                el = el0 + rng.gauss(0.0, 0.010 * scale)
                hh = rng.uniform(0.020, 0.045) * scale
                ww = hh * rng.uniform(1.8, 2.8)
                d = (math.cos(el) * math.cos(az), math.sin(el), math.cos(el) * math.sin(az))
                right = _vnorm(_vcross((0.0, 1.0, 0.0), d))
                upv = _vcross(d, right)
                c = (d[0] * R, d[1] * R, d[2] * R)
                w, h = ww * R, hh * R
                a = base_a * rng.uniform(0.7, 1.0)
                for sx, sy, u, v, sh in ((-1, -1, 0.0, 0.0, 0.0), (1, -1, 1.0, 0.0, 0.0),
                                         (1, 1, 1.0, 1.0, 1.0), (-1, 1, 0.0, 1.0, 1.0)):
                    P.append((c[0] + right[0] * w * sx + upv[0] * h * sy,
                              c[1] + right[1] * w * sx + upv[1] * h * sy,
                              c[2] + right[2] * w * sx + upv[2] * h * sy))
                    UV.append((u, v))
                    SH.append(sh)
                    AL.append(a)
        self._cl_pos = np.array(P, dtype=np.float64)
        self._cl_uv = np.ascontiguousarray(UV, dtype=np.float32)
        self._cl_shade = np.array(SH, dtype=np.float64)
        self._cl_alpha = np.array(AL, dtype=np.float64)

    def _draw_sky(self, env):
        cols = self._sky_colors(env)
        glEnableClientState(GL_VERTEX_ARRAY)
        glEnableClientState(GL_COLOR_ARRAY)
        glVertexPointer(3, GL_FLOAT, 0, self._sky_verts)
        glColorPointer(3, GL_FLOAT, 0, cols)
        glDrawElements(GL_TRIANGLES, int(self._sky_idx.size), GL_UNSIGNED_INT, self._sky_idx)
        glDisableClientState(GL_COLOR_ARRAY)
        glDisableClientState(GL_VERTEX_ARRAY)
        if env["star"] > 0.02:
            glEnable(GL_POINT_SMOOTH)
            glPointSize(1.8)
            glColor4f(0.92, 0.95, 1.0, min(1.0, env["star"]))
            glCallList(self._lists["stars"])
            glDisable(GL_POINT_SMOOTH)
        self._draw_discs(env)
        self._draw_clouds(env)

    def _draw_discs(self, env):
        d, a = env["light_dir"], env["disc_a"]
        if a < 0.02 or d[1] < -0.04:
            return
        R = self._L * 4.8
        right = _vnorm(_vcross((0.0, 1.0, 0.0), d))
        upv = _vcross(d, right)
        c = (d[0] * R, d[1] * R, d[2] * R)
        base = env["disc_size"] * R
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, self._glow_tex)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE)
        for scale, am, col in ((1.0, 1.0, env["disc_col"]), (5.0, 0.35, env["glow_col"])):
            wd = base * scale
            glColor4f(col[0], col[1], col[2], min(1.0, a * am))
            glBegin(GL_QUADS)
            for sx, sy, u, v in ((-1, -1, 0.0, 0.0), (1, -1, 1.0, 0.0), (1, 1, 1.0, 1.0), (-1, 1, 0.0, 1.0)):
                glTexCoord2f(u, v)
                glVertex3f(c[0] + (right[0] * sx + upv[0] * sy) * wd,
                           c[1] + (right[1] * sx + upv[1] * sy) * wd,
                           c[2] + (right[2] * sx + upv[2] * sy) * wd)
            glEnd()
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glBindTexture(GL_TEXTURE_2D, 0)
        glDisable(GL_TEXTURE_2D)

    def _draw_clouds(self, env):
        th = self._time * 0.004                       # slow drift around the sky dome
        c, sn = math.cos(th), math.sin(th)
        P = self._cl_pos
        Q = np.empty_like(P)
        Q[:, 0] = P[:, 0] * c + P[:, 2] * sn
        Q[:, 1] = P[:, 1]
        Q[:, 2] = -P[:, 0] * sn + P[:, 2] * c
        top, bot = np.array(env["cloud_top"]), np.array(env["cloud_bot"])
        rgb = bot[None, :] + (top - bot)[None, :] * self._cl_shade[:, None]
        a = self._cl_alpha * env["cloud_a"]
        cols = np.ascontiguousarray(np.concatenate([rgb, a[:, None]], axis=1), dtype=np.float32)
        Qf = np.ascontiguousarray(Q, dtype=np.float32)
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, self._cloud_tex)
        glEnableClientState(GL_VERTEX_ARRAY)
        glEnableClientState(GL_COLOR_ARRAY)
        glEnableClientState(GL_TEXTURE_COORD_ARRAY)
        glVertexPointer(3, GL_FLOAT, 0, Qf)
        glColorPointer(4, GL_FLOAT, 0, cols)
        glTexCoordPointer(2, GL_FLOAT, 0, self._cl_uv)
        glDrawArrays(GL_QUADS, 0, int(len(Qf)))
        glDisableClientState(GL_TEXTURE_COORD_ARRAY)
        glDisableClientState(GL_COLOR_ARRAY)
        glDisableClientState(GL_VERTEX_ARRAY)
        glBindTexture(GL_TEXTURE_2D, 0)
        glDisable(GL_TEXTURE_2D)

    # =========================================================================
    # TERRAIN
    # =========================================================================
    def _shore_s(self, w):
        """South (San Francisco) shoreline position, in fractions of L from xmin."""
        wf = self._fort_z / self._L
        return (0.014 + 0.006 * np.sin(9.0 * w + 0.6) + 0.003 * np.sin(23.0 * w + 1.7)
                + 0.016 * np.exp(-((w - wf) / 0.03) ** 2))

    def _shore_n(self, w):
        """North (Marin) shoreline, in fractions of L from xmax: right next to the north tower."""
        return 0.140 + 0.008 * np.sin(8.0 * w + 2.0) + 0.004 * np.sin(19.0 * w + 0.4)

    def _terrain_y(self, x, z, raw=False):
        """Ground height (model units) at world (x, z). Vectorised. raw=True: natural ground only."""
        M, L = self._m, self._L
        xmin, xmax = self._model_xmin, self._model_xmax
        x = np.asarray(x, dtype=np.float64)
        z = np.asarray(z, dtype=np.float64)
        u = (x - xmin) / L
        w = z / L
        d_s = (self._shore_s(w) - u) * L / M            # metres inland, south side
        d_n = (u - (1.0 - self._shore_n(w))) * L / M    # metres inland, north side
        south = d_s >= d_n
        dist = np.where(south, d_s, d_n)                # >0 land, <0 water
        dl = np.maximum(dist, 0.0)
        rough = _noise(x / M, z / M)
        # south: Presidio (gentle). north: Marin Headlands - cliff at the water, then steep climb
        hills_s = 110.0 * _smoothstep(dl / 800.0) ** 1.2 + 60.0 * _smoothstep(dl / 2600.0)
        h_s = (0.06 * np.minimum(dl, 300.0) + hills_s * (0.78 + 0.22 * rough)
               + 3.5 * rough * _smoothstep(dl / 180.0))
        ridge = (1.0 - np.abs(_noise(x / M * 0.5 + 10.0, z / M * 0.5))) ** 2
        h_n = (26.0 * _smoothstep(dl / 60.0) + 14.0 * _smoothstep(dl / 290.0)
               + (190.0 * _smoothstep((dl - 300.0) / 450.0) + 110.0 * _smoothstep(dl / 2600.0))
               * (0.78 + 0.22 * rough)
               + 35.0 * ridge * _smoothstep((dl - 320.0) / 300.0)
               + (3.0 + 12.0 * _smoothstep((dl - 300.0) / 350.0)) * rough * _smoothstep(dl / 120.0))
        h_land = np.where(south, h_s, h_n)
        h_land = np.maximum(h_land, 0.02 * np.minimum(dl, 300.0))
        h_sea = np.maximum(np.minimum(dist, 0.0) * 0.10, -90.0)
        h = np.where(dist > 0.0, h_land, h_sea)
        if raw:
            return self._sea + h * M

        # road corridor: from the end of each viaduct the roadway is carried on a platform
        # (cut through the hill / fill below it) all the way to the tunnel portal
        cor = 1.0 - _smoothstep((np.abs(z) / M - 16.0) / 30.0)
        rs, rn = self._road_h
        xs_el, xn_el = self._x_el
        ms = (_smoothstep((xs_el + 60.0 * M - x) / (60.0 * M))
              * (1.0 - _smoothstep(((xs_el - 260.0 * M) - x) / (120.0 * M))))
        mn = (_smoothstep((x - (xn_el - 60.0 * M)) / (60.0 * M))
              * (1.0 - _smoothstep((x - (xn_el + 260.0 * M)) / (120.0 * M))))
        h = h * (1.0 - cor * ms) + rs * cor * ms
        h = h * (1.0 - cor * mn) + rn * cor * mn

        # flat apron around Fort Point: fort, both pylons S1/S2 and the rocky shore
        xf, zf = self._fort_xz
        cx_a = np.abs(x - (xmin - 57.5 * M)) / M
        cz_a = np.abs(z - zf) / M
        cheb = np.maximum(cx_a - 37.5, cz_a)
        mk = (1.0 - _smoothstep((cheb - 80.0) / 45.0)) * _smoothstep((dist + 14.0) / 18.0)
        h = h * (1.0 - mk) + 5.0 * mk

        # fade the outer rim of the world into open sea
        cx = 0.5 * (xmin + xmax)
        ex = (np.abs(x - cx) / (2.6 * L)) ** 0.625
        ez = (np.abs(z) / (2.2 * L)) ** 0.625
        edge = _smoothstep((np.maximum(ex, ez) - 0.74) / 0.26)
        h = h * (1.0 - edge) + np.minimum(h, -6.0) * edge
        return self._sea + h * M

    def _grid_axes(self):
        n = self.GRID_N
        s = np.linspace(-1.0, 1.0, n)
        warp = np.sign(s) * np.abs(s) ** 1.6            # dense near the bridge
        cx = 0.5 * (self._model_xmin + self._model_xmax)
        return cx + warp * (self._L * 2.6), warp * (self._L * 2.2)

    @staticmethod
    def _grid_indices(nz, nx):
        idx = np.arange(nz * nx, dtype=np.uint32).reshape(nz, nx)
        a = idx[:-1, :-1].ravel()
        b = idx[1:, :-1].ravel()
        c = idx[:-1, 1:].ravel()
        d = idx[1:, 1:].ravel()
        return np.concatenate([np.stack([a, b, c], 1), np.stack([c, b, d], 1)]).astype(np.uint32).ravel()

    def _draw_mesh(self, V, N, C, I):
        V = np.ascontiguousarray(V, dtype=np.float32)
        N = np.ascontiguousarray(N, dtype=np.float32)
        C = np.ascontiguousarray(C, dtype=np.float32)
        I = np.ascontiguousarray(I, dtype=np.uint32)
        glEnableClientState(GL_VERTEX_ARRAY)
        glEnableClientState(GL_NORMAL_ARRAY)
        glEnableClientState(GL_COLOR_ARRAY)
        glVertexPointer(3, GL_FLOAT, 0, V)
        glNormalPointer(GL_FLOAT, 0, N)
        glColorPointer(C.shape[1], GL_FLOAT, 0, C)
        glDrawElements(GL_TRIANGLES, int(I.size), GL_UNSIGNED_INT, I)
        glDisableClientState(GL_COLOR_ARRAY)
        glDisableClientState(GL_NORMAL_ARRAY)
        glDisableClientState(GL_VERTEX_ARRAY)

    def _build_terrain(self):
        M = self._m
        xs, zs = self._grid_axes()
        X, Z = np.meshgrid(xs, zs)
        Y = self._terrain_y(X, Z)
        hm = (Y - self._sea) / M

        gz, gx = np.gradient(Y, zs, xs)
        Nn = np.stack([-gx, np.ones_like(gx), -gz], axis=-1)
        Nn /= np.linalg.norm(Nn, axis=-1, keepdims=True)
        slope = 1.0 - Nn[..., 1]

        patch = np.clip(0.5 + 0.5 * _noise(X / M * 0.7 + 300.0, Z / M * 0.7), 0.0, 1.0)
        col = _mix(GOLD, GREEN, patch)
        col = _mix(col, SCRUB, _smoothstep(hm / 240.0))
        col = _mix(col, SAND, 1.0 - _smoothstep((hm - 0.8) / 4.5))
        col = _mix(col, ROCK_COL, _smoothstep((slope - 0.12) / 0.20))
        col = _mix(col, SEABED, _smoothstep(-hm / 2.0))
        col *= (0.92 + 0.12 * _noise(X / M * 2.3, Z / M * 2.3))[..., None]
        col = np.clip(col, 0.0, 1.0)

        V = np.stack([X, Y, Z], axis=-1).reshape(-1, 3)
        self._draw_mesh(V, Nn.reshape(-1, 3), col.reshape(-1, 3),
                        self._grid_indices(len(zs), len(xs)))

    # =========================================================================
    # WATER
    # =========================================================================
    def _wave_field(self, X, Z, t=0.0, small=False):
        M = self._m
        h = np.zeros_like(X)
        gx = np.zeros_like(X)
        gz = np.zeros_like(X)
        for lam, amp, dx, dz, ph in self.WAVES:
            n = math.hypot(dx, dz)
            dx, dz = dx / n, dz / n
            k = 2.0 * math.pi / (lam * M)
            om = math.sqrt(9.81 * 2.0 * math.pi / lam)            # deep-water dispersion
            arg = k * (dx * X + dz * Z) + ph - om * t
            h += amp * M * np.sin(arg)
            c = amp * M * k * np.cos(arg)
            gx += c * dx
            gz += c * dz
        if small:
            for lam, amp, dx, dz, ph in self.SMALL_WAVES:
                n = math.hypot(dx, dz)
                dx, dz = dx / n, dz / n
                k = 2.0 * math.pi / (lam * M)
                om = math.sqrt(9.81 * 2.0 * math.pi / lam)
                c = amp * M * k * np.cos(k * (dx * X + dz * Z) + ph - om * t)
                gx += c * dx
                gz += c * dz
        return h, gx, gz

    def _prepare_water(self):
        M = self._m
        xs, zs = self._grid_axes()
        X, Z = np.meshgrid(xs, zs)
        ground = self._terrain_y(X, Z)
        depth = (self._sea - ground) / M                 # metres, >0 offshore
        dpos = np.maximum(depth, 0.0)
        t = 1.0 - np.exp(-dpos / 10.0)
        col = _mix(WATER_SHALLOW, WATER_DEEP, t)
        col *= (0.93 + 0.10 * _noise(X / M * 0.25 + 50.0, Z / M * 0.25))[..., None]
        foam = np.exp(-(dpos / 1.4) ** 2) * (depth > 0.0)
        col = _mix(col, FOAM, foam * 0.85)
        alpha = np.clip(0.40 + 0.58 * t, 0.0, 0.96) * _smoothstep(depth / 1.0)
        alpha = np.maximum(alpha, 0.9 * foam * _smoothstep(depth / 0.5))
        C = np.concatenate([np.clip(col, 0.0, 1.0), alpha[..., None]], axis=-1)
        self._water = {"X": X, "Z": Z, "C": C}
        a0, a1 = self.PATCH
        sl = (slice(a0, a1), slice(a0, a1))
        n = a1 - a0
        ii, jj = np.mgrid[0:n, 0:n]
        edge = np.minimum(np.minimum(ii, n - 1 - ii), np.minimum(jj, n - 1 - jj)).astype(np.float64)
        self._water_patch = {
            "X": X[sl], "Z": Z[sl], "C": C[sl],
            "fade": _smoothstep(depth[sl] / 8.0),
            "mask": _smoothstep(edge / 14.0),                 # flat at the patch rim: no seams
            "idx": self._grid_indices(n, n),
        }

    def _ring_indices(self):
        nz = nx = self.GRID_N
        a0, a1 = self.PATCH
        idx = np.arange(nz * nx, dtype=np.uint32).reshape(nz, nx)
        a, b, c, d = idx[:-1, :-1], idx[1:, :-1], idx[:-1, 1:], idx[1:, 1:]
        keep = np.ones((nz - 1, nx - 1), dtype=bool)
        keep[a0:a1 - 1, a0:a1 - 1] = False
        a, b, c, d = a[keep], b[keep], c[keep], d[keep]
        return np.concatenate([np.stack([a, b, c], 1), np.stack([c, b, d], 1)]).astype(np.uint32).ravel()

    def _build_water_ring(self):
        W = self._water
        X, Z, C = W["X"], W["Z"], W["C"]
        V = np.stack([X, np.full_like(X, self._sea), Z], axis=-1).reshape(-1, 3)
        N = np.zeros_like(V)
        N[:, 1] = 1.0
        self._draw_mesh(V, N, C.reshape(-1, 4), self._ring_indices())

    def _draw_water_patch(self, env, eye):
        P = self._water_patch
        h, gx, gz = self._wave_field(P["X"], P["Z"], self._time, small=True)
        fm = P["fade"] * P["mask"]
        Y = self._sea + h * fm
        N = np.stack([-gx * fm * 10.0, np.ones_like(h), -gz * fm * 10.0], axis=-1)
        N /= np.linalg.norm(N, axis=-1, keepdims=True)
        V = np.stack([P["X"], Y, P["Z"]], axis=-1)
        view = np.array(eye)[None, None, :] - V
        view /= np.maximum(np.linalg.norm(view, axis=-1, keepdims=True), 1e-9)
        fres = (1.0 - np.clip((N * view).sum(-1), 0.0, 1.0)) ** 3
        refl = np.clip(env["water_refl"] * fres * P["mask"], 0.0, 1.0)       # sky reflection
        C = P["C"].copy()
        C[..., :3] = _mix(C[..., :3], np.array(env["sky_h"]), refl)
        C[..., 3] = np.clip(C[..., 3] + refl * 0.4 * (C[..., 3] > 0.05), 0.0, 0.97)
        self._draw_mesh(V.reshape(-1, 3), N.reshape(-1, 3), C.reshape(-1, 4), P["idx"])

    # =========================================================================
    # STRUCTURES (bridge + landmarks) - compiled into ONE display list
    # =========================================================================
    def _core_steps(self):
        return (self._build_anchorages_and_pylons, self._build_towers, self._build_cables,
                self._build_main_deck, self._build_approaches, self._build_arch, self._build_fort)

    def _run_steps(self, steps):
        for fn in steps:
            try:
                fn()
            except Exception:
                traceback.print_exc()

    def _build_structures(self):
        self._run_steps(self._core_steps() + (self._build_suspenders, self._build_rocks, self._build_trees))

    def _build_shadow_geometry(self):
        """Colour-less copy of the bridge geometry; projected onto the water for shadows."""
        self._shadow_mode = True
        try:
            with _NoGL(("glColor3f", "glColor4f", "glNormal3f")):
                self._run_steps(self._core_steps())
        finally:
            self._shadow_mode = False

    def _build_flood_geometry(self):
        """Colour-less towers + cables + arch: overlaid additively with a vertical gradient at night."""
        self._shadow_mode = True
        try:
            with _NoGL(("glColor3f", "glColor4f", "glNormal3f")):
                self._run_steps((self._build_towers, self._build_cables, self._build_arch))
        finally:
            self._shadow_mode = False

    def _deck_samples(self, x0, x1):
        n = max(2, int(round((x1 - x0) / (self.PANEL_M * self._m))) + 1)
        xs = np.linspace(x0, x1, n)
        ys = np.interp(xs, self._deck_x, self._deck_y)
        return xs.tolist(), ys.tolist()

    # ---- primitives ---------------------------------------------------------
    def _box(self, x0, x1, y0, y1, z0, z1, color):
        glColor3f(color[0], color[1], color[2])
        glBegin(GL_QUADS)
        _emit_quad((x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (0, 0, -1))
        _emit_quad((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), (0, 0, 1))
        _emit_quad((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0), (-1, 0, 0))
        _emit_quad((x1, y0, z0), (x1, y0, z1), (x1, y1, z1), (x1, y1, z0), (1, 0, 0))
        _emit_quad((x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1), (0, 1, 0))
        _emit_quad((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (0, -1, 0))
        glEnd()

    def _frustum(self, c0, h0, y0, c1, h1, y1, color):
        """Rectangular tapered prism. c = (cx, cz) centre, h = (half_x, half_z)."""
        glColor3f(color[0], color[1], color[2])
        b = [(c0[0] - h0[0], y0, c0[1] - h0[1]), (c0[0] + h0[0], y0, c0[1] - h0[1]),
             (c0[0] + h0[0], y0, c0[1] + h0[1]), (c0[0] - h0[0], y0, c0[1] + h0[1])]
        t = [(c1[0] - h1[0], y1, c1[1] - h1[1]), (c1[0] + h1[0], y1, c1[1] - h1[1]),
             (c1[0] + h1[0], y1, c1[1] + h1[1]), (c1[0] - h1[0], y1, c1[1] + h1[1])]
        mid = ((c0[0] + c1[0]) * 0.5, (y0 + y1) * 0.5, (c0[1] + c1[1]) * 0.5)
        glBegin(GL_QUADS)
        for i in range(4):
            j = (i + 1) % 4
            fc = ((b[i][0] + b[j][0] + t[i][0] + t[j][0]) * 0.25,
                  (b[i][1] + b[j][1] + t[i][1] + t[j][1]) * 0.25,
                  (b[i][2] + b[j][2] + t[i][2] + t[j][2]) * 0.25)
            n = _vnorm(_vcross(_vsub(b[j], b[i]), _vsub(t[i], b[i])))
            out = _vsub(fc, mid)
            if n[0] * out[0] + n[1] * out[1] + n[2] * out[2] < 0.0:
                n = (-n[0], -n[1], -n[2])
            _emit_quad(b[i], b[j], t[j], t[i], n)
        _emit_quad(t[0], t[1], t[2], t[3], (0.0, 1.0, 0.0))
        glEnd()

    def _seg(self, p1, p2, color, radius, sides=6):
        """Smooth-shaded tube from p1 to p2 (no end caps)."""
        dx, dy, dz = p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        if length < 1e-6:
            return
        ax = (dx / length, dy / length, dz / length)
        ref = (0.0, 1.0, 0.0) if abs(ax[1]) < 0.9 else (1.0, 0.0, 0.0)
        u = _vnorm(_vcross(ax, ref))
        v = _vcross(ax, u)
        ring_n, r1, r2 = [], [], []
        for i in range(sides):
            a = 2.0 * math.pi * i / sides
            ca, sa = math.cos(a), math.sin(a)
            n = (ca * u[0] + sa * v[0], ca * u[1] + sa * v[1], ca * u[2] + sa * v[2])
            ring_n.append(n)
            r1.append((p1[0] + n[0] * radius, p1[1] + n[1] * radius, p1[2] + n[2] * radius))
            r2.append((p2[0] + n[0] * radius, p2[1] + n[1] * radius, p2[2] + n[2] * radius))
        glColor3f(color[0], color[1], color[2])
        glBegin(GL_QUADS)
        for i in range(sides):
            j = (i + 1) % sides
            glNormal3f(*ring_n[i]); glVertex3f(*r1[i])
            glNormal3f(*ring_n[j]); glVertex3f(*r1[j])
            glNormal3f(*ring_n[j]); glVertex3f(*r2[j])
            glNormal3f(*ring_n[i]); glVertex3f(*r2[i])
        glEnd()

    def _prism(self, xa, ya, xb, yb, z0, z1, top, bot, color, side_color=None):
        """Sloped slab between two stations. top/bot are y offsets from ya/yb."""
        sc = side_color or color
        nt = _vnorm((-(yb - ya), (xb - xa), 0.0))
        glBegin(GL_QUADS)
        glColor3f(color[0], color[1], color[2])
        _emit_quad((xa, ya + top, z0), (xb, yb + top, z0), (xb, yb + top, z1), (xa, ya + top, z1), nt)
        glColor3f(sc[0], sc[1], sc[2])
        _emit_quad((xa, ya + bot, z0), (xb, yb + bot, z0), (xb, yb + bot, z1), (xa, ya + bot, z1),
                   (-nt[0], -nt[1], -nt[2]))
        _emit_quad((xa, ya + bot, z0), (xb, yb + bot, z0), (xb, yb + top, z0), (xa, ya + top, z0), (0, 0, -1))
        _emit_quad((xa, ya + bot, z1), (xb, yb + bot, z1), (xb, yb + top, z1), (xa, ya + top, z1), (0, 0, 1))
        glEnd()

    def _column_seg(self, cx, cz, ya, yb, h0, h1, color, rib_color, ribs=0, rib_w=0.0):
        """One tapered column segment (+ vertical fluting ribs). h = (half_x, half_z)."""
        hx0, hz0 = h0
        hx1, hz1 = h1
        self._frustum((cx, cz), (hx0, hz0), ya, (cx, cz), (hx1, hz1), yb, color)
        if ribs and rib_w > 0.0 and not self._shadow_mode:
            for i in range(ribs):
                off = (-1.0 + (2 * i + 1) / ribs) * 0.62
                for sgn in (-1.0, 1.0):
                    self._frustum((cx + sgn * (hx0 + rib_w * 0.6), cz + off * hz0), (rib_w * 0.6, rib_w), ya,
                                  (cx + sgn * (hx1 + rib_w * 0.6), cz + off * hz1), (rib_w * 0.6, rib_w), yb,
                                  rib_color)
                    self._frustum((cx + off * hx0, cz + sgn * (hz0 + rib_w * 0.6)), (rib_w, rib_w * 0.6), ya,
                                  (cx + off * hx1, cz + sgn * (hz1 + rib_w * 0.6)), (rib_w, rib_w * 0.6), yb,
                                  rib_color)

    def _column(self, cx, cz, y0, y1, prof, color, rib_color, segs=10, ribs=2, rib_w=0.0):
        """Tapered column built from segments; prof(f) -> (half_x, half_z) model units."""
        for k in range(segs):
            f0, f1 = k / segs, (k + 1) / segs
            self._column_seg(cx, cz, y0 + (y1 - y0) * f0, y0 + (y1 - y0) * f1,
                             prof(f0), prof(f1), color, rib_color, ribs, rib_w)

    # ---- fender / pier ------------------------------------------------------
    @staticmethod
    def _stadium_pts(cx, cz, rx, hzs, n=14):
        pts = []
        for i in range(n + 1):
            a = math.pi * i / n
            pts.append((cx + rx * math.cos(a), cz + hzs + rx * math.sin(a)))
        for i in range(n + 1):
            a = math.pi + math.pi * i / n
            pts.append((cx + rx * math.cos(a), cz - hzs + rx * math.sin(a)))
        return pts

    def _stadium_wall(self, pts, cx, cz, y0, y1, color, inward=False):
        glColor3f(color[0], color[1], color[2])
        glBegin(GL_QUADS)
        for i in range(len(pts)):
            p, q = pts[i], pts[(i + 1) % len(pts)]
            n = _vnorm((q[1] - p[1], 0.0, -(q[0] - p[0])))
            mx = (p[0] + q[0]) * 0.5 - cx
            mz = (p[1] + q[1]) * 0.5 - cz
            if n[0] * mx + n[2] * mz < 0.0:
                n = (-n[0], 0.0, -n[2])
            if inward:
                n = (-n[0], 0.0, -n[2])
            _emit_quad((p[0], y0, p[1]), (q[0], y0, q[1]), (q[0], y1, q[1]), (p[0], y1, p[1]), n)
        glEnd()

    def _stadium_ring_top(self, outer, inner, y, color):
        glColor3f(color[0], color[1], color[2])
        glBegin(GL_QUADS)
        for i in range(len(outer)):
            j = (i + 1) % len(outer)
            _emit_quad((outer[i][0], y, outer[i][1]), (outer[j][0], y, outer[j][1]),
                       (inner[j][0], y, inner[j][1]), (inner[i][0], y, inner[i][1]), (0.0, 1.0, 0.0))
        glEnd()

    def _stadium_floor(self, pts, cx, cz, y, color):
        glColor3f(color[0], color[1], color[2])
        glBegin(GL_TRIANGLES)
        for i in range(len(pts)):
            p, q = pts[i], pts[(i + 1) % len(pts)]
            _emit_tri((cx, y, cz), (p[0], y, p[1]), (q[0], y, q[1]), (0.0, 1.0, 0.0))
        glEnd()

    def _build_fender(self, tx, y_bot, ring=True):
        """South tower: big oval concrete fender wall rising out of the water.
        North tower: solid rounded concrete pier."""
        M = self._m
        rx, hzs = 21.0 * M, 15.0 * M
        outer = self._stadium_pts(tx, 0.0, rx, hzs)
        inner = self._stadium_pts(tx, 0.0, rx - 5.5 * M, hzs)
        base = max(y_bot, self._sea)
        floor = base + 6.0 * M
        if ring:
            top = base + 11.0 * M
            self._stadium_wall(outer, tx, 0.0, self._sea - 12.0 * M, top, CONCRETE)
            self._stadium_ring_top(outer, inner, top, CONCRETE_D)
            self._stadium_wall(inner, tx, 0.0, floor, top, CONCRETE_D, inward=True)
            self._stadium_floor(inner, tx, 0.0, floor, CONCRETE)
        else:
            self._stadium_wall(outer, tx, 0.0, self._sea - 12.0 * M, floor, CONCRETE)
            self._stadium_floor(outer, tx, 0.0, floor, CONCRETE)

    # ---- towers -------------------------------------------------------------
    def _build_towers(self):
        if not self._towers:
            return
        M = self._m
        y_bot, y_top = self._tower_y
        y_shaft_top = y_top - 2.6 * M
        H = y_shaft_top - y_bot
        zl = self._tower_z_half

        # four Art-Deco portal struts above the roadway: (height fraction, depth in m)
        upper = ((0.36, 7.0), (0.55, 7.0), (0.74, 7.0), (0.93, 9.0))
        # each leg steps inward just ABOVE every strut
        brk = [0.0] + [f + 0.5 * hh * M / H for f, hh in upper] + [1.0]
        HX0 = (4.9, 4.15, 3.50, 2.90, 2.40)
        HX1 = (4.5, 3.80, 3.20, 2.65, 2.20)
        HZ0 = (1.90, 1.70, 1.50, 1.30, 1.15)
        HZ1 = (1.80, 1.60, 1.40, 1.22, 1.05)
        secs = [(brk[i], brk[i + 1], HX0[i] * M, HZ0[i] * M, HX1[i] * M, HZ1[i] * M) for i in range(5)]

        def prof(f):
            for f0, f1, a, b, c, d in secs:
                if f <= f1 + 1e-9:
                    u = 0.0 if f1 <= f0 else min(1.0, max(0.0, (f - f0) / (f1 - f0)))
                    return (a + (c - a) * u, b + (d - b) * u)
            return (secs[-1][4], secs[-1][5])

        def strut(tx, yc, hh):
            hx, hz = prof((yc - y_bot) / H)
            self._box(tx - hx * 0.92, tx + hx * 0.92, yc - hh * 0.5 * M, yc + hh * 0.5 * M,
                      -zl + hz - 0.05 * M, zl - hz + 0.05 * M, INTL_ORANGE)
            return hx, hz

        for ti, tx in enumerate(self._towers):
            yd = float(np.interp(tx, self._deck_x, self._deck_y))
            self._build_fender(tx, y_bot, ring=(ti == 0))      # south tower: fender; north: pier

            for zc in (-zl, zl):
                for f0, f1, a, b, c, d in secs:
                    ya, yb = y_bot + H * f0, y_bot + H * f1
                    self._column_seg(tx, zc, ya, yb, (a, b), (c, d), INTL_ORANGE, INTL_ORANGE_D,
                                     ribs=2, rib_w=0.30 * M)
                    if f1 < 1.0:                                # cornice on each step
                        self._box(tx - c - 0.30 * M, tx + c + 0.30 * M, yb - 0.55 * M, yb - 0.02 * M,
                                  zc - d - 0.22 * M, zc + d + 0.22 * M, INTL_ORANGE_L)
                hx, hz = prof(1.0)                              # cable saddle housing
                self._box(tx - hx * 1.25, tx + hx * 1.25, y_top - 2.6 * M, y_top - 0.2 * M,
                          zc - hz * 1.2, zc + hz * 1.2, INTL_ORANGE_L)

            # horizontal portal struts with Art-Deco ribbing (NO diagonals above the roadway)
            for fs, hh in upper:
                yc = y_bot + H * fs
                hx, hz = strut(tx, yc, hh)
                for k in range(1, 4):
                    yy = yc - hh * 0.5 * M + k * hh * M / 4.0
                    for sx in (-1.0, 1.0):
                        xe = tx + sx * hx * 0.92
                        self._box(min(xe, xe + sx * 0.25 * M), max(xe, xe + sx * 0.25 * M),
                                  yy - 0.17 * M, yy + 0.17 * M,
                                  -zl + hz + 0.8 * M, zl - hz - 0.8 * M, INTL_ORANGE_D)

            # below the roadway: base strut (on the pier/fender), mid strut, under-deck strut, 2 X-bays
            y_u = yd - 10.5 * M
            y_b = max(y_bot, self._sea) + 9.0 * M
            y_m = 0.5 * (y_u + y_b)
            lv = []
            for yc in (y_b, y_m, y_u):
                hx, hz = strut(tx, yc, 2.5)
                lv.append((yc, hx, hz))
            for (ya, hxa, hza), (yb, hxb, hzb) in zip(lv[:-1], lv[1:]):
                ylo, yhi = ya + 1.25 * M, yb - 1.25 * M
                zlo, zhi = zl - hza, zl - hzb
                for sx in (-1.0, 1.0):
                    x = tx + sx * 0.55 * hxa
                    self._seg((x, ylo, -zlo), (x, yhi, zhi), INTL_ORANGE, 0.55 * M, 4)
                    self._seg((x, ylo, zlo), (x, yhi, -zhi), INTL_ORANGE, 0.55 * M, 4)

    # ---- cables / suspenders ------------------------------------------------
    def _build_cables(self):
        M = self._m
        els = [el for el in self.model.elements.values() if el.group == "MainCable"]
        for z in (-self._tower_z_half, self._tower_z_half):
            for el in els:
                a, b = self.model.nodes[el.i], self.model.nodes[el.j]
                self._seg((a.x, a.y, z), (b.x, b.y, z), INTL_ORANGE, 0.55 * M, 8)

    def _build_suspenders(self):
        """Hangers every 50 ft along ALL spans (main + both side spans), from the cable polyline."""
        M = self._m
        zl = self._tower_z_half
        zd = self._deck_half_w - 0.3 * M
        if self._cable_x is None:
            return
        xmin, xmax = self._model_xmin, self._model_xmax
        spacing = 15.2 * M
        n = int((xmax - xmin) / spacing)
        for k in range(n):
            x = xmin + (k + 0.5) * spacing
            if any(abs(x - tx) < 9.0 * M for tx in self._towers):
                continue
            yc = float(np.interp(x, self._cable_x, self._cable_y))
            yd = float(np.interp(x, self._deck_x, self._deck_y)) - 1.0 * M
            if yc - yd < 2.5 * M:
                continue
            for s in (-1.0, 1.0):
                self._seg((x, yc, s * zl), (x, yd, s * zd), INTL_ORANGE_L, 0.17 * M, 4)

    # ---- deck ---------------------------------------------------------------
    def _build_main_deck(self):
        xs, ys = self._deck_samples(float(self._deck_x[0]), float(self._deck_x[-1]))
        self._build_deck(xs, ys)

    def _build_deck(self, xs, ys, truss=True):
        M = self._m
        hw = self._deck_half_w
        rw = 9.6 * M            # roadway half width (6 lanes)
        t = 1.0 * M             # half slab thickness
        sw = 0.18 * M           # sidewalk step
        n = len(xs)
        up = (0.0, 1.0, 0.0)

        for i in range(n - 1):
            xa, xb, ya, yb = xs[i], xs[i + 1], ys[i], ys[i + 1]
            self._prism(xa, ya, xb, yb, -rw, rw, t, -t, DECK_ASPHALT, DECK_UNDER)
            self._prism(xa, ya, xb, yb, rw, hw, t + sw, -t, SIDEWALK, INTL_ORANGE_D)
            self._prism(xa, ya, xb, yb, -hw, -rw, t + sw, -t, SIDEWALK, INTL_ORANGE_D)
            self._prism(xa, ya, xb, yb, -0.15 * M, 0.15 * M, t + 0.81 * M, t, BARRIER, BARRIER)   # zipper barrier 12in x 32in
            for sc_ in (-1.0, 1.0):                                                                # raised steel curb
                z0_, z1_ = (rw - 0.05 * M, rw + 0.30 * M) if sc_ > 0 else (-rw - 0.30 * M, -rw + 0.05 * M)
                self._prism(xa, ya, xb, yb, z0_, z1_, t + 0.38 * M, t, INTL_ORANGE, INTL_ORANGE)

        if self._shadow_mode:                         # shadows / floodlight overlay: structure only
            if truss:
                self._deck_truss(xs, ys)
            return

        # lane markings (polygon offset keeps them on top of the asphalt)
        glEnable(GL_POLYGON_OFFSET_FILL)
        glPolygonOffset(-2.0, -2.0)
        for i in range(n - 1):
            xa, xb = xs[i], xs[i + 1]
            ta, tb = ys[i] + t, ys[i + 1] + t
            glBegin(GL_QUADS)
            glColor3f(*ROAD_WHITE)
            xe = xa + 0.40 * (xb - xa)
            te = ta + 0.40 * (tb - ta)
            for zc in (-6.4 * M, -3.2 * M, 3.2 * M, 6.4 * M):
                w = 0.08 * M
                _emit_quad((xa, ta, zc - w), (xe, te, zc - w), (xe, te, zc + w), (xa, ta, zc + w), up)
            for zc in (-9.2 * M, 9.2 * M):
                w = 0.09 * M
                _emit_quad((xa, ta, zc - w), (xb, tb, zc - w), (xb, tb, zc + w), (xa, ta, zc + w), up)
            glEnd()
        glDisable(GL_POLYGON_OFFSET_FILL)

        # steel curb rail (pedestrians | traffic) + tall vertical-picket railing on the outer edge
        rail_z = hw - 0.15 * M
        top_sw = t + sw
        pitch = 0.45 * M
        for s in (-1.0, 1.0):
            zo = s * rail_z
            zi = s * (rw + 0.22 * M)
            for i in range(n - 1):
                xa, ya, xb, yb = xs[i], ys[i], xs[i + 1], ys[i + 1]
                self._seg((xa, ya + top_sw + 0.80 * M, zi), (xb, yb + top_sw + 0.80 * M, zi), INTL_ORANGE, 0.08 * M, 4)
                self._seg((xa, ya + top_sw + 0.30 * M, zi), (xb, yb + top_sw + 0.30 * M, zi), INTL_ORANGE, 0.05 * M, 4)
                self._seg((xa, ya + top_sw + 1.45 * M, zo), (xb, yb + top_sw + 1.45 * M, zo), INTL_ORANGE, 0.07 * M, 4)
                self._seg((xa, ya + top_sw + 0.15 * M, zo), (xb, yb + top_sw + 0.15 * M, zo), INTL_ORANGE, 0.05 * M, 4)
                if i % 2 == 0:
                    self._seg((xa, ya + top_sw, zi), (xa, ya + top_sw + 0.80 * M, zi), INTL_ORANGE, 0.09 * M, 4)
                    self._seg((xa, ya + top_sw, zo), (xa, ya + top_sw + 1.45 * M, zo), INTL_ORANGE, 0.09 * M, 4)
                npk = max(1, int(round((xb - xa) / pitch)))
                glColor3f(*INTL_ORANGE)
                glBegin(GL_QUADS)
                for j in range(npk):
                    f = (j + 0.5) / npk
                    x = xa + (xb - xa) * f
                    y = ya + (yb - ya) * f + top_sw
                    w = 0.03 * M
                    for sz in (-1.0, 1.0):
                        _emit_quad((x - w, y + 0.15 * M, zo), (x + w, y + 0.15 * M, zo),
                                   (x + w, y + 1.45 * M, zo), (x - w, y + 1.45 * M, zo), (0.0, 0.0, sz))
                glEnd()

        # slender Art-Deco light poles, evenly spaced on both outer edges (between suspenders);
        # lamp positions are remembered so the bulbs can glow at night
        for s in (-1.0, 1.0):
            z = s * (hw - 0.45 * M)
            for i in range(2, n - 1, 4):
                x, y = xs[i], ys[i] + top_sw
                self._seg((x, y, z), (x, y + 1.3 * M, z), INTL_ORANGE, 0.26 * M, 6)
                self._seg((x, y + 1.3 * M, z), (x, y + 8.5 * M, z), INTL_ORANGE, 0.15 * M, 6)
                zz = z - s * 2.3 * M
                self._seg((x, y + 8.5 * M, z), (x, y + 8.95 * M, zz), INTL_ORANGE, 0.09 * M, 4)
                self._box(x - 0.5 * M, x + 0.5 * M, y + 8.70 * M, y + 8.95 * M, zz - 0.3 * M, zz + 0.3 * M, LAMP)
                self._lamps.append((x, y + 8.62 * M, zz))

        if truss:
            self._deck_truss(xs, ys)

    def _deck_truss(self, xs, ys):
        M = self._m
        hw = self._deck_half_w
        t = 1.0 * M
        D = 7.6 * M
        n = len(xs)
        tz = hw - 0.3 * M
        for i in range(n):
            x, y = xs[i], ys[i]
            # floor beam under the slab
            self._seg((x, y - t, -tz), (x, y - t, tz), INTL_ORANGE_D, 0.35 * M, 4)
            for s in (-tz, tz):
                self._seg((x, y - t, s), (x, y - t - D, s), INTL_ORANGE, 0.28 * M, 4)
                if i < n - 1:
                    xb, yb = xs[i + 1], ys[i + 1]
                    self._seg((x, y - t, s), (xb, yb - t, s), INTL_ORANGE, 0.42 * M, 4)
                    self._seg((x, y - t - D, s), (xb, yb - t - D, s), INTL_ORANGE, 0.42 * M, 4)
                    if i % 2 == 0:
                        self._seg((x, y - t - D, s), (xb, yb - t, s), INTL_ORANGE_D, 0.24 * M, 4)
                    else:
                        self._seg((x, y - t, s), (xb, yb - t - D, s), INTL_ORANGE_D, 0.24 * M, 4)
            if i < n - 1 and i % 2 == 0:                       # bottom lateral X-bracing
                xb, yb = xs[i + 1], ys[i + 1]
                self._seg((x, y - t - D, -tz), (xb, yb - t - D, tz), INTL_ORANGE_D, 0.20 * M, 4)
                self._seg((x, y - t - D, tz), (xb, yb - t - D, -tz), INTL_ORANGE_D, 0.20 * M, 4)

    # ---- approaches, arch, pylons, anchorage housings -----------------------
    def _cable_end_y(self, xend, yd):
        if self._cable_x is None:
            return yd
        return float(np.interp(xend, self._cable_x, self._cable_y))

    def _build_approaches(self):
        """Viaduct on steel bents until the hill meets it, then a road slab in a cutting that
        ends in a concrete tunnel portal (so the road visibly goes INTO the land)."""
        M = self._m
        xmin, xmax = self._model_xmin, self._model_xmax
        hw = self._deck_half_w
        t, D = 1.0 * M, 7.6 * M
        for si, (sign, xend) in enumerate(((-1.0, xmin), (1.0, xmax))):
            x_el = self._x_el[si]
            x_land = x_el + sign * 260.0 * M
            x_p = x_land + sign * 45.0 * M
            xs, ys = self._deck_samples(min(xend, x_el), max(xend, x_el))
            self._build_deck(xs, ys, truss=True)
            xs, ys = self._deck_samples(min(x_el, x_p), max(x_el, x_p))
            self._build_deck(xs, ys, truss=False)
            k = 1
            while True:
                x = xend + sign * k * 38.0 * M
                k += 1
                if sign * (x - x_el) >= 0.0:
                    break
                if sign < 0 and (xmin - 156.0 * M <= x <= xmin + 14.0 * M):
                    continue                          # arch + pylons carry the deck here
                yd = float(np.interp(x, self._deck_x, self._deck_y))
                ybot = yd - t - D
                for s in (-1.0, 1.0):
                    z = s * (hw - 0.5 * M)
                    g = float(self._terrain_y(x, z))
                    if ybot - g < 3.0 * M:
                        continue
                    self._box(x - 0.9 * M, x + 0.9 * M, g - 2.0 * M, ybot, z - 0.9 * M, z + 0.9 * M, INTL_ORANGE_D)
                yb = ybot - 3.0 * M
                if yb > min(float(self._terrain_y(x, -hw)), float(self._terrain_y(x, hw))) + 2.0 * M:
                    self._seg((x, yb, -(hw - 0.5 * M)), (x, yb, hw - 0.5 * M), INTL_ORANGE_D, 0.45 * M, 4)
            self._build_portal(sign, x_land, x_p)

    def _build_portal(self, sign, x_land, x_p):
        M = self._m
        hw = self._deck_half_w
        yd = float(np.interp(x_p, self._deck_x, self._deck_y))
        road = yd + 1.0 * M
        clear = 7.5 * M
        zi = hw + 0.6 * M
        xa, xb = min(x_land, x_p), max(x_land, x_p)
        for s in (-1.0, 1.0):
            z0, z1 = (zi, zi + 2.0 * M) if s > 0 else (-zi - 2.0 * M, -zi)
            self._box(xa, xb, yd - 1.0 * M, road + 6.0 * M, z0, z1, CONCRETE_D)         # cutting wall
            z0, z1 = (zi, zi + 4.0 * M) if s > 0 else (-zi - 4.0 * M, -zi)
            self._box(x_p - 1.5 * M, x_p + 1.5 * M, yd - 1.0 * M, road + clear + 3.0 * M, z0, z1, CONCRETE)
        self._box(x_p - 1.5 * M, x_p + 1.5 * M, road + clear, road + clear + 3.0 * M,
                  -zi - 4.0 * M, zi + 4.0 * M, CONCRETE)                                   # lintel
        glColor3f(*FORT_DARK)                                                                 # dark tunnel mouth
        glBegin(GL_QUADS)
        xq = x_p + sign * 0.5 * M
        _emit_quad((xq, road, -zi), (xq, road, zi), (xq, road + clear, zi), (xq, road + clear, -zi),
                   (-sign, 0.0, 0.0))
        glEnd()

    def _build_arch(self):
        """Fort Point Arch: two lattice ribs spanning from pylon S1 to pylon S2 over the fort."""
        M = self._m
        xmin = self._model_xmin
        t, D = 1.0 * M, 7.6 * M
        hw = self._deck_half_w
        xa0, xa1 = xmin - 143.0 * M, xmin - 7.0 * M      # from face of pylon S1 to face of pylon S2
        zr = hw - 0.5 * M
        yd = float(np.interp(xmin, self._deck_x, self._deck_y))
        deck_bot = yd - t - D
        n = 22
        for side in (-zr, zr):
            y0 = max(float(self._terrain_y(xa0, side)), self._sea + 1.0 * M)
            y1 = max(float(self._terrain_y(xa1, side)), self._sea + 1.0 * M)
            rc = (deck_bot - 2.0 * M) - 0.5 * (y0 + y1)
            top, bot, xx = [], [], []
            for i in range(n + 1):
                s = i / n
                x = xa0 + (xa1 - xa0) * s
                c = y0 + (y1 - y0) * s + 4.0 * rc * s * (1.0 - s)
                thick = (4.0 + 5.0 * (1.0 - 4.0 * s * (1.0 - s))) * M
                xx.append(x)
                top.append(c + 0.5 * thick)
                bot.append(c - 0.5 * thick)
            for i in range(n + 1):
                self._seg((xx[i], bot[i], side), (xx[i], top[i], side), INTL_ORANGE, 0.30 * M, 4)
                if top[i] < deck_bot - 1.5 * M:                    # spandrel column up to the deck
                    self._seg((xx[i], top[i], side), (xx[i], deck_bot, side), INTL_ORANGE, 0.35 * M, 4)
                if i < n:
                    self._seg((xx[i], top[i], side), (xx[i + 1], top[i + 1], side), INTL_ORANGE, 0.70 * M, 4)
                    self._seg((xx[i], bot[i], side), (xx[i + 1], bot[i + 1], side), INTL_ORANGE, 0.70 * M, 4)
                    if i % 2 == 0:
                        self._seg((xx[i], bot[i], side), (xx[i + 1], top[i + 1], side), INTL_ORANGE_D, 0.28 * M, 4)
                    else:
                        self._seg((xx[i], top[i], side), (xx[i + 1], bot[i + 1], side), INTL_ORANGE_D, 0.28 * M, 4)
        y0 = max(float(self._terrain_y(xa0, 0.0)), self._sea + 1.0 * M)
        y1 = max(float(self._terrain_y(xa1, 0.0)), self._sea + 1.0 * M)
        rc = (deck_bot - 2.0 * M) - 0.5 * (y0 + y1)
        for i in range(2, n - 1, 2):                               # cross bracing between the ribs
            s = i / n
            x = xa0 + (xa1 - xa0) * s
            c = y0 + (y1 - y0) * s + 4.0 * rc * s * (1.0 - s)
            thick = (4.0 + 5.0 * (1.0 - 4.0 * s * (1.0 - s))) * M
            self._seg((x, c + 0.5 * thick, -zr), (x, c + 0.5 * thick, zr), INTL_ORANGE_D, 0.35 * M, 4)
            self._seg((x, c - 0.5 * thick, -zr), (x, c - 0.5 * thick, zr), INTL_ORANGE_D, 0.35 * M, 4)

    def _stepped_pylon(self, xa, xb, zc, hz, base_x, top):
        """Massive stepped Art-Deco concrete pylon: 3 tiers, ledges, vertical fluting."""
        M = self._m
        base = float(self._terrain_y(base_x, zc)) - 3.0 * M
        H = top - base
        if H < 12.0 * M:
            return
        last = None
        for f0, f1, ins in ((0.00, 0.34, 0.0), (0.34, 0.66, 1.4), (0.66, 1.00, 2.8)):
            x0, x1 = xa + ins * M, xb - ins * M
            h = (hz - 0.45 * ins) * M
            y0, y1 = base + H * f0, base + H * f1
            self._box(x0, x1, y0, y1, zc - h, zc + h, CONCRETE)
            if f1 < 1.0:
                self._box(x0 - 0.4 * M, x1 + 0.4 * M, y1 - 0.6 * M, y1,
                          zc - h - 0.4 * M, zc + h + 0.4 * M, STONE_LIGHT)
            for k in (-0.6, -0.2, 0.2, 0.6):                      # fluting on the long faces
                xr = 0.5 * (x0 + x1) + k * 0.5 * (x1 - x0)
                self._box(xr - 0.3 * M, xr + 0.3 * M, y0, y1 - 0.6 * M, zc + h, zc + h + 0.28 * M, CONCRETE_D)
                self._box(xr - 0.3 * M, xr + 0.3 * M, y0, y1 - 0.6 * M, zc - h - 0.28 * M, zc - h, CONCRETE_D)
            for k in (-0.5, 0.0, 0.5):                            # fluting on the end faces
                zr = zc + k * h
                self._box(x1, x1 + 0.28 * M, y0, y1 - 0.6 * M, zr - 0.3 * M, zr + 0.3 * M, CONCRETE_D)
                self._box(x0 - 0.28 * M, x0, y0, y1 - 0.6 * M, zr - 0.3 * M, zr + 0.3 * M, CONCRETE_D)
            last = (x0, x1, h)
        x0, x1, h = last
        self._box(x0 - 0.5 * M, x1 + 0.5 * M, top, top + 1.2 * M, zc - h - 0.5 * M, zc + h + 0.5 * M, STONE_LIGHT)

    def _build_anchorages_and_pylons(self):
        """Shore pylon (cables run over its top) -> Fort Point arch -> far pylon, with the
        anchorage housing BEHIND the far pylon. The main cables pass over the arch and end inside
        the housing; they never drop in front of the arch."""
        M = self._m
        zl = self._tower_z_half
        for sign, xend in ((-1.0, self._model_xmin), (1.0, self._model_xmax)):
            yd = float(np.interp(xend, self._deck_x, self._deck_y))
            ye = self._cable_end_y(xend, yd)
            for s in (-1.0, 1.0):                                   # shore pylon: saddle on top
                self._stepped_pylon(xend - 7.0 * M, xend + 7.0 * M, s * 18.8 * M, 6.2, xend, ye - 0.6 * M)
            c1 = xend + sign * (143.0 if sign < 0 else 25.0) * M
            for s in (-1.0, 1.0):                                   # far pylon: outboard of the cables
                self._stepped_pylon(c1 - 7.0 * M, c1 + 7.0 * M, s * 23.5 * M, 5.0, c1, yd + 10.0 * M)
            front = xend + sign * (160.0 if sign < 0 else 45.0) * M
            back = front + sign * 56.0 * M
            ground = float(self._terrain_y(front, zl))
            y_end = min(ye - 6.0 * M, max(ye - 14.0 * M, ground + 7.0 * M))
            top = max(y_end + 5.0 * M, ground + 4.0 * M)
            xa, xb = min(front, back), max(front, back)
            for s in (-1.0, 1.0):
                zc = s * 19.0 * M
                self._box(xa, xb, self._sea - 12.0 * M, top, zc - 7.0 * M, zc + 7.0 * M, CONCRETE)
                self._box(xa - 0.6 * M, xb + 0.6 * M, top - 1.0 * M, top, zc - 7.6 * M, zc + 7.6 * M, CONCRETE_D)
                self._box(xa + 6.0 * M, xb - 6.0 * M, top, top + 5.0 * M, zc - 5.0 * M, zc + 5.0 * M, CONCRETE)
                self._seg((xend, ye, s * zl), (front + sign * 1.0 * M, y_end, s * zl),
                          INTL_ORANGE, 0.55 * M, 8)

    # ---- Fort Point ---------------------------------------------------------
    def _build_fort(self):
        M = self._m
        xf, zf = self._fort_xz
        y0 = self._sea + 5.0 * M
        hx, hz = 24.0 * M, 21.0 * M
        wy0, wy1 = y0 + 1.2 * M, y0 + 13.5 * M

        self._box(xf - hx - 1.5 * M, xf + hx + 1.5 * M, y0 - 6.0 * M, y0 + 1.2 * M,
                  zf - hz - 1.5 * M, zf + hz + 1.5 * M, STONE)
        self._box(xf - hx, xf + hx, wy0, wy1, zf - hz, zf + hz, FORT_BRICK)
        self._box(xf - hx - 0.6 * M, xf + hx + 0.6 * M, wy1, wy1 + 1.0 * M,
                  zf - hz - 0.6 * M, zf + hz + 0.6 * M, STONE_LIGHT)
        for k in (1, 2):                                          # stone belt courses
            yb = wy0 + k * 4.1 * M
            self._box(xf - hx - 0.25 * M, xf + hx + 0.25 * M, yb - 0.25 * M, yb + 0.25 * M,
                      zf - hz - 0.25 * M, zf + hz + 0.25 * M, STONE_LIGHT)

        if self._shadow_mode:
            return
        up = (0.0, 1.0, 0.0)
        faces = (((0.0, 0.0, 1.0), (xf, zf + hz), hx), ((0.0, 0.0, -1.0), (xf, zf - hz), hx),
                 ((1.0, 0.0, 0.0), (xf + hx, zf), hz), ((-1.0, 0.0, 0.0), (xf - hx, zf), hz))
        eps = 0.06 * M
        ww, wh = 1.5 * M, 2.2 * M
        for nrm, (px, pz), half in faces:
            tan = _vcross(up, nrm)
            count = int(2.0 * half / (3.4 * M))
            for k in range(count):
                s = -half + (k + 0.5) * (2.0 * half / count)
                for tier in range(3):
                    yb = wy0 + 0.8 * M + tier * 4.1 * M

                    def pt(ss, yy):
                        return (px + tan[0] * ss + nrm[0] * eps, yy, pz + tan[2] * ss + nrm[2] * eps)

                    glColor3f(*FORT_DARK)
                    glBegin(GL_QUADS)
                    _emit_quad(pt(s - ww / 2, yb), pt(s + ww / 2, yb), pt(s + ww / 2, yb + wh),
                               pt(s - ww / 2, yb + wh), nrm)
                    glEnd()
                    glBegin(GL_TRIANGLE_FAN)                      # arched head
                    glNormal3f(*nrm)
                    cc = pt(s, yb + wh)
                    glVertex3f(*cc)
                    for a_i in range(7):
                        a = math.pi * a_i / 6.0
                        q = pt(s + (ww / 2) * math.cos(a), yb + wh + (ww / 2) * math.sin(a))
                        glVertex3f(*q)
                    glEnd()

    def _draw_blobs(self, spots, palette, rng, sxz, sy, jitter, lift):
        """Low-poly jittered ellipsoids (rocks, trees) merged into ONE vertex-array draw."""
        if self._ico is None:
            self._ico = _icosphere(1)
        base_v, base_f = self._ico
        Vs, Ns, Cs = [], [], []
        for (x, z, r) in spots:
            g = float(self._terrain_y(x, z))
            sc = np.array([r * rng.uniform(*sxz), r * rng.uniform(*sy), r * rng.uniform(*sxz)])
            c = np.array([x, g + sc[1] * lift, z])
            rad = 1.0 + np.array([rng.uniform(*jitter) for _ in range(len(base_v))])
            ang = rng.uniform(0.0, 2.0 * math.pi)
            ca, sa = math.cos(ang), math.sin(ang)
            P = base_v * rad[:, None] * sc[None, :]
            P = np.stack([P[:, 0] * ca + P[:, 2] * sa, P[:, 1], -P[:, 0] * sa + P[:, 2] * ca], axis=1) + c
            tri = P[base_f]                                         # (nf, 3, 3)
            nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            cen = tri.mean(axis=1) - c
            flip = (nrm * cen).sum(axis=1) < 0.0
            tri2 = tri.copy()
            tri2[flip, 1], tri2[flip, 2] = tri[flip, 2], tri[flip, 1]
            nrm[flip] *= -1.0
            nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
            base_col = np.array(rng.choice(palette))
            tone = np.array([rng.uniform(0.9, 1.1) for _ in range(len(base_f))])[:, None]
            Vs.append(tri2.reshape(-1, 3))
            Ns.append(np.repeat(nrm, 3, axis=0))
            Cs.append(np.repeat(np.clip(base_col[None, :] * tone, 0.0, 1.0), 3, axis=0))
        if Vs:
            V = np.concatenate(Vs)
            self._draw_mesh(V, np.concatenate(Ns), np.concatenate(Cs), np.arange(len(V), dtype=np.uint32))

    def _build_rocks(self):
        rng = random.Random(7)
        M, L = self._m, self._L
        xf, zf = self._fort_xz
        spots = []
        for _ in range(90):                                        # rocky shore below Fort Point
            z = zf + rng.uniform(-130.0, 130.0) * M
            x = self._model_xmin + L * float(self._shore_s(z / L)) + rng.uniform(-8.0, 26.0) * M
            spots.append((x, z, rng.uniform(1.4, 4.8) * M))
        for _ in range(40):                                        # Marin shore
            z = rng.uniform(-300.0, 300.0) * M
            x = self._model_xmax - L * float(self._shore_n(z / L)) + rng.uniform(-26.0, 8.0) * M
            spots.append((x, z, rng.uniform(1.4, 4.8) * M))
        palette = ((0.36, 0.31, 0.26), (0.44, 0.36, 0.27), (0.30, 0.28, 0.26), (0.52, 0.44, 0.30))
        self._draw_blobs(spots, palette, rng, (0.9, 1.5), (0.55, 0.9), (-0.22, 0.18), 0.3)

    def _build_trees(self):
        """Presidio / Marin tree clumps (cypress + eucalyptus look-alikes)."""
        rng = random.Random(21)
        M = self._m
        xmin, xmax = self._model_xmin, self._model_xmax
        xf, zf = self._fort_xz
        spots = []
        tries = 0
        while len(spots) < 900 and tries < 8000:
            tries += 1
            if rng.random() < 0.6:
                x = xmin - rng.uniform(-60.0, 1300.0) * M
            else:
                x = xmax + rng.uniform(-60.0, 1300.0) * M
            z = rng.uniform(-1200.0, 1200.0) * M
            hm = (float(self._terrain_y(x, z)) - self._sea) / M
            if hm < 6.0 or hm > 190.0:
                continue
            if abs(z) < 60.0 * M and (x < xmin + 30.0 * M or x > xmax - 30.0 * M):
                continue                                           # keep road / arch / housing clear
            if xmin - 190.0 * M < x < xmin + 70.0 * M and abs(z - zf) < 95.0 * M:
                continue                                           # fort / pylon apron
            if float(_noise(x / M * 0.4, z / M * 0.4)) < -0.15:
                continue                                           # clumpy distribution
            spots.append((x, z, rng.uniform(3.5, 7.0) * M))
        palette = ((0.12, 0.24, 0.12), (0.16, 0.30, 0.14), (0.10, 0.20, 0.11), (0.22, 0.33, 0.15))
        self._draw_blobs(spots, palette, rng, (0.8, 1.1), (1.5, 2.2), (-0.12, 0.12), 0.85)

    # =========================================================================
    # LIGHTING MODES, SHADOWS, NIGHT LIGHTS, TRAFFIC, FOG  (all animated)
    # =========================================================================
    def _tick(self):
        now = time.perf_counter()
        dt = min(0.1, max(0.0, now - self._last_t))
        self._last_t = now
        changing = False
        target = float(self._mode)
        if abs(self._tod - target) > 1e-4:                  # smooth Day <-> Golden <-> Night blend
            step = 0.9 * dt
            self._tod += max(-step, min(step, target - self._tod))
            changing = True
        if not self._paused:
            self._time += dt
        if (changing or not self._paused) and self._gl_ready and self.model is not None:
            self.update()

    def set_lighting_mode(self, mode):
        """mode: 0/'day', 1/'golden', 2/'night'."""
        if isinstance(mode, str):
            mode = {"day": 0, "golden": 1, "golden hour": 1, "night": 2}.get(mode.lower(), 0)
        self._mode = max(0, min(2, int(mode)))
        self.update()

    def cycle_lighting(self):
        self.set_lighting_mode((self._mode + 1) % 3)

    def set_fog(self, on):
        self._fog_on = bool(on)
        self.update()

    def set_traffic(self, on):
        self._traffic_on = bool(on)
        self.update()

    # ---- projected shadows on the water --------------------------------------
    def _draw_shadows(self, env):
        a = env["shadow"]
        lx, ly, lz = env["light_dir"]
        if a < 0.02 or ly < 0.06 or "shadow" not in self._lists:
            return
        ys = self._sea + 0.9 * self._m
        mat = (1.0, 0.0, 0.0, 0.0,
               -lx / ly, 0.0, -lz / ly, 0.0,
               0.0, 0.0, 1.0, 0.0,
               lx * ys / ly, ys, lz * ys / ly, 1.0)
        glDisable(GL_LIGHTING)
        glDisable(GL_CULL_FACE)
        glDepthMask(False)
        glEnable(GL_STENCIL_TEST)                           # each water pixel darkened only once
        glStencilFunc(GL_EQUAL, 0, 0xFF)
        glStencilOp(GL_KEEP, GL_KEEP, GL_INCR)
        glColor4f(0.02, 0.03, 0.07, a)
        glPushMatrix()
        glMultMatrixf(mat)
        glCallList(self._lists["shadow"])
        glPopMatrix()
        glDisable(GL_STENCIL_TEST)
        glDepthMask(True)
        glEnable(GL_CULL_FACE)
        glEnable(GL_LIGHTING)

    # ---- additive light pass --------------------------------------------------
    def _draw_textured_quads(self, corners, uv, rgba=None):
        corners = np.ascontiguousarray(corners, dtype=np.float32)
        uv = np.ascontiguousarray(uv, dtype=np.float32)
        glEnableClientState(GL_VERTEX_ARRAY)
        glEnableClientState(GL_TEXTURE_COORD_ARRAY)
        glVertexPointer(3, GL_FLOAT, 0, corners)
        glTexCoordPointer(2, GL_FLOAT, 0, uv)
        if rgba is not None:
            rgba = np.ascontiguousarray(rgba, dtype=np.float32)
            glEnableClientState(GL_COLOR_ARRAY)
            glColorPointer(4, GL_FLOAT, 0, rgba)
        glDrawArrays(GL_QUADS, 0, int(len(corners)))
        if rgba is not None:
            glDisableClientState(GL_COLOR_ARRAY)
        glDisableClientState(GL_TEXTURE_COORD_ARRAY)
        glDisableClientState(GL_VERTEX_ARRAY)

    def _draw_additive(self, env, eye):
        veh = self._traffic_on and env["veh_light"] > 0.02
        if env["flood"] < 0.02 and env["lamp"] < 0.02 and not veh:
            return
        glDisable(GL_LIGHTING)
        glDisable(GL_CULL_FACE)
        glDepthMask(False)
        glFogfv(GL_FOG_COLOR, (0.0, 0.0, 0.0, 1.0))         # additive light must not be tinted by haze
        glBlendFunc(GL_SRC_ALPHA, GL_ONE)
        self._draw_flood(env)
        self._draw_flood_beams(env)
        self._draw_lamps(env, eye)
        self._draw_reflections(env, eye)
        if veh:
            self._draw_vehicle_lights(env)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glDepthMask(True)
        glEnable(GL_CULL_FACE)
        glEnable(GL_LIGHTING)

    def _draw_flood(self, env):
        """Floodlit towers / cables / arch: warm additive glow, brightest low, fading with height."""
        k = env["flood"]
        if k < 0.02:
            return
        hf = 170.0 * self._m
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, self._flood_tex)
        glEnable(GL_TEXTURE_GEN_S)
        glTexGeni(GL_S, GL_TEXTURE_GEN_MODE, GL_OBJECT_LINEAR)
        glTexGenfv(GL_S, GL_OBJECT_PLANE, (0.0, 1.0 / hf, 0.0, -self._sea / hf))
        glTexCoord2f(0.0, 0.25)
        glEnable(GL_CULL_FACE)
        glEnable(GL_POLYGON_OFFSET_FILL)
        glPolygonOffset(-2.0, -2.0)
        glColor4f(1.0, 0.74, 0.40, 0.55 * k)
        glCallList(self._lists["flood"])
        glDisable(GL_POLYGON_OFFSET_FILL)
        glDisable(GL_CULL_FACE)
        glDisable(GL_TEXTURE_GEN_S)
        glBindTexture(GL_TEXTURE_2D, 0)
        glDisable(GL_TEXTURE_2D)

    def _init_flood_sources(self):
        M = self._m
        zl = self._tower_z_half
        y_bot = self._tower_y[0]
        src = []
        for ti, tx in enumerate(self._towers):
            base = max(y_bot, self._sea) + (11.5 if ti == 0 else 6.5) * M    # fender ring / pier top
            for zc in (-zl, zl):
                for sx in (-1.0, 1.0):
                    src.append((tx + sx * 8.0 * M, base, zc, 125.0 * M, 6.0 * M))
        xmin = self._model_xmin
        zr = self._deck_half_w + 2.0 * M
        for xa in (xmin - 140.0 * M, xmin - 75.0 * M, xmin - 10.0 * M):      # Fort Point arch
            for sg in (-1.0, 1.0):
                g = float(self._terrain_y(xa, sg * zr))
                src.append((xa, g, sg * zr, 62.0 * M, 7.0 * M))
        self._flood_src = src

    def _build_beams(self):
        for (x, y, z, h, w) in self._flood_src:
            glBegin(GL_QUADS)
            glTexCoord2f(0.0, 0.25); glVertex3f(x - w, y, z)
            glTexCoord2f(0.0, 0.25); glVertex3f(x + w, y, z)
            glTexCoord2f(1.0, 0.25); glVertex3f(x + 2.2 * w, y + h, z)
            glTexCoord2f(1.0, 0.25); glVertex3f(x - 2.2 * w, y + h, z)
            glTexCoord2f(0.0, 0.25); glVertex3f(x, y, z - w)
            glTexCoord2f(0.0, 0.25); glVertex3f(x, y, z + w)
            glTexCoord2f(1.0, 0.25); glVertex3f(x, y + h, z + 2.2 * w)
            glTexCoord2f(1.0, 0.25); glVertex3f(x, y + h, z - 2.2 * w)
            glEnd()

    def _draw_flood_beams(self, env):
        k = env["flood"]
        if k < 0.02:
            return
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, self._flood_tex)
        glColor4f(1.0, 0.78, 0.45, 0.30 * k)
        glCallList(self._lists["beams"])
        glBindTexture(GL_TEXTURE_2D, 0)
        glDisable(GL_TEXTURE_2D)

    def _draw_lamps(self, env, eye):
        """Glowing bulbs inside every roadway streetlight."""
        k = env["lamp"]
        if k < 0.02 or len(self._lamp_pos) == 0:
            return
        M = self._m
        P = self._lamp_pos
        d = P - np.array(eye)[None, :]
        dist = np.linalg.norm(d, axis=1)
        keep = dist < 2.2 * self._L
        P, d, dist = P[keep], d[keep], dist[keep]
        if len(P) == 0:
            return
        right = np.stack([d[:, 2], np.zeros(len(P)), -d[:, 0]], axis=1)
        right /= np.maximum(np.linalg.norm(right, axis=1, keepdims=True), 1e-9)
        up = np.array([0.0, 1.0, 0.0])[None, :]
        uv = np.tile(np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float32), (len(P), 1))
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, self._glow_tex)
        for size, col, a in ((0.9 * M + dist * 0.0006, (1.0, 0.95, 0.75), min(1.0, k)),
                             (3.2 * M + dist * 0.0025, (1.0, 0.78, 0.40), 0.55 * k)):
            w = size[:, None]
            corners = np.stack([P - right * w - up * w, P + right * w - up * w,
                                P + right * w + up * w, P - right * w + up * w], axis=1).reshape(-1, 3)
            glColor4f(col[0], col[1], col[2], a)
            self._draw_textured_quads(corners, uv)
        glBindTexture(GL_TEXTURE_2D, 0)
        glDisable(GL_TEXTURE_2D)

    def _draw_reflections(self, env, eye):
        """Shimmering reflections of the streetlights on the bay (mirror-image geometry)."""
        k = env["lamp"]
        M = self._m
        sea = self._sea
        e = eye[1] - sea
        if k < 0.05 or len(self._lamp_pos) == 0 or e <= 0.5 * M:
            return
        P = self._lamp_pos
        hh = P[:, 1] - sea
        tt = e / (e + hh)
        cx = eye[0] + (P[:, 0] - eye[0]) * tt
        cz = eye[2] + (P[:, 2] - eye[2]) * tt
        dist = np.hypot(P[:, 0] - eye[0], P[:, 2] - eye[2])
        ok = (np.asarray(self._terrain_y(cx, cz)) < sea - 1.0 * M) & (dist < 2.0 * self._L)
        if not ok.any():
            return
        idxs = np.nonzero(ok)[0]
        cx, cz, dist = cx[ok], cz[ok], dist[ok]
        rx, rz = cx - eye[0], cz - eye[2]
        rn = np.maximum(np.hypot(rx, rz), 1e-9)
        rx, rz = rx / rn, rz / rn
        px, pz = -rz, rx
        ln = 0.10 * dist + 6.0 * M
        wd = 1.6 * M + 0.002 * dist
        y = np.full_like(cx, sea + 0.9 * M)
        corners = np.stack([np.stack([cx - rx * ln - px * wd, y, cz - rz * ln - pz * wd], 1),
                            np.stack([cx + rx * ln - px * wd, y, cz + rz * ln - pz * wd], 1),
                            np.stack([cx + rx * ln + px * wd, y, cz + rz * ln + pz * wd], 1),
                            np.stack([cx - rx * ln + px * wd, y, cz - rz * ln + pz * wd], 1)], axis=1).reshape(-1, 3)
        flick = 0.65 + 0.35 * np.sin(self._time * 2.6 + idxs * 1.7)
        rgba = np.zeros((len(cx), 4, 4))
        rgba[..., 0], rgba[..., 1], rgba[..., 2] = 1.0, 0.80, 0.45
        rgba[..., 3] = (0.50 * k * flick)[:, None]
        uv = np.tile(np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float32), (len(cx), 1))
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, self._glow_tex)
        glEnable(GL_POLYGON_OFFSET_FILL)
        glPolygonOffset(-2.0, -2.0)
        self._draw_textured_quads(corners, uv, rgba.reshape(-1, 4))
        glDisable(GL_POLYGON_OFFSET_FILL)
        glBindTexture(GL_TEXTURE_2D, 0)
        glDisable(GL_TEXTURE_2D)

    # ---- traffic: proper 3D vehicles ---------------------------------------------
    _KINDS = ("sedan", "suv", "pickup", "truck", "bus")

    # Lofted bodies. Each station: (x, y_bottom, y_top, half_width_bottom, half_width_top) in metres.
    _SEDAN_BODY = ((-2.30, 0.46, 0.86, 0.72, 0.70), (-2.20, 0.34, 0.97, 0.84, 0.80), (-1.80, 0.28, 1.00, 0.88, 0.84),
                   (-0.60, 0.26, 1.01, 0.91, 0.86), (0.60, 0.26, 1.00, 0.91, 0.86), (1.30, 0.27, 0.95, 0.90, 0.85),
                   (1.85, 0.30, 0.86, 0.87, 0.81), (2.15, 0.36, 0.75, 0.82, 0.75), (2.30, 0.44, 0.64, 0.74, 0.68))
    _SEDAN_GLASS = ((-1.55, 0.96, 1.04, 0.70, 0.60), (-1.30, 0.96, 1.26, 0.71, 0.60), (-0.95, 0.96, 1.46, 0.72, 0.58),
                    (0.20, 0.96, 1.48, 0.72, 0.58), (0.80, 0.96, 1.28, 0.72, 0.62), (1.12, 0.96, 1.06, 0.72, 0.66))
    _SEDAN_ROOF = ((-1.05, 1.43, 1.50, 0.60, 0.55), (-0.60, 1.455, 1.53, 0.62, 0.56), (0.00, 1.47, 1.54, 0.62, 0.56),
                   (0.35, 1.46, 1.52, 0.60, 0.55))
    _SUV_BODY = ((-2.35, 0.52, 1.00, 0.80, 0.76), (-2.25, 0.40, 1.12, 0.90, 0.86), (-1.60, 0.34, 1.15, 0.94, 0.90),
                 (0.80, 0.34, 1.13, 0.94, 0.90), (1.55, 0.35, 1.05, 0.92, 0.88), (2.05, 0.40, 0.95, 0.88, 0.82),
                 (2.25, 0.46, 0.85, 0.82, 0.76), (2.36, 0.52, 0.78, 0.76, 0.70))
    _SUV_GLASS = ((-2.22, 1.08, 1.22, 0.78, 0.68), (-1.95, 1.08, 1.60, 0.79, 0.67), (-1.60, 1.08, 1.74, 0.80, 0.66),
                  (0.55, 1.08, 1.76, 0.80, 0.66), (1.05, 1.08, 1.50, 0.80, 0.68), (1.35, 1.08, 1.20, 0.80, 0.72))
    _SUV_ROOF = ((-1.70, 1.72, 1.80, 0.66, 0.62), (-1.00, 1.74, 1.82, 0.67, 0.62), (0.50, 1.75, 1.82, 0.67, 0.62),
                 (0.80, 1.70, 1.78, 0.66, 0.62))
    _PICKUP_BODY = ((-2.65, 0.55, 1.00, 0.84, 0.82), (-2.50, 0.42, 1.06, 0.92, 0.90), (-1.20, 0.38, 1.08, 0.95, 0.93),
                    (-0.30, 0.38, 1.10, 0.95, 0.91), (1.40, 0.38, 1.08, 0.94, 0.90), (2.00, 0.40, 0.96, 0.90, 0.84),
                    (2.45, 0.46, 0.86, 0.84, 0.76), (2.66, 0.54, 0.78, 0.76, 0.70))
    _PICKUP_GLASS = ((-0.45, 1.04, 1.10, 0.76, 0.66), (-0.25, 1.04, 1.50, 0.78, 0.64), (0.35, 1.04, 1.60, 0.78, 0.62),
                     (0.95, 1.04, 1.60, 0.78, 0.62), (1.45, 1.04, 1.30, 0.78, 0.66), (1.70, 1.04, 1.06, 0.78, 0.72))
    _PICKUP_ROOF = ((-0.20, 1.58, 1.66, 0.64, 0.60), (0.60, 1.59, 1.67, 0.64, 0.60), (1.25, 1.56, 1.64, 0.63, 0.60))
    _TRUCK_CAB = ((1.15, 0.55, 2.30, 1.15, 1.10), (2.40, 0.55, 2.12, 1.16, 1.10), (3.00, 0.55, 1.55, 1.12, 1.04),
                  (3.30, 0.58, 1.20, 1.05, 0.95), (3.40, 0.62, 1.00, 0.98, 0.90))
    _TRUCK_GLASS = ((1.20, 1.40, 2.20, 1.17, 1.08), (2.35, 1.40, 2.02, 1.18, 1.10), (2.90, 1.30, 1.60, 1.14, 1.06),
                    (3.15, 1.25, 1.34, 1.10, 1.02))
    _BUS_BODY = ((-6.00, 0.55, 3.05, 1.20, 1.12), (-5.60, 0.50, 3.12, 1.26, 1.18), (5.20, 0.50, 3.12, 1.28, 1.20),
                 (5.75, 0.55, 3.00, 1.26, 1.12), (6.00, 0.70, 2.65, 1.14, 0.98))
    # (head_x, head_y, head_z, tail_x, tail_y, tail_z)
    _LAMPS = {"sedan": (2.30, 0.62, 0.62, -2.30, 0.80, 0.62), "suv": (2.36, 0.80, 0.66, -2.35, 0.98, 0.66),
              "pickup": (2.66, 0.84, 0.68, -2.65, 0.98, 0.70), "truck": (3.40, 0.88, 0.80, -4.62, 1.00, 0.90),
              "bus": (6.00, 1.00, 0.90, -6.02, 1.35, 0.95)}
    _BEAMS = {"sedan": (2.45, 20.0, -2.45, -8.0), "suv": (2.50, 21.0, -2.50, -8.5), "pickup": (2.80, 21.0, -2.80, -9.0),
              "truck": (3.55, 24.0, -4.80, -11.0), "bus": (6.20, 24.0, -6.20, -11.0)}

    def _loft(self, stations, n=22, p=0.42, color=None):
        """Smooth, rounded-section sweep with per-vertex normals (this is what makes bodies look 3D)."""
        M = self._m
        if color is not None:
            glColor3f(color[0], color[1], color[2])
        S = len(stations)
        th = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
        c, sn = np.cos(th), np.sin(th)
        sc = np.sign(c) * np.abs(c) ** p
        ss = np.sign(sn) * np.abs(sn) ** p
        P = np.zeros((S, n, 3))
        for i, (x, y0, y1, w0, w1) in enumerate(stations):
            y = 0.5 * (y0 + y1) + 0.5 * (y1 - y0) * ss
            frac = (y - y0) / max(1e-6, y1 - y0)
            P[i, :, 0] = x
            P[i, :, 1] = y
            P[i, :, 2] = (w0 + (w1 - w0) * frac) * sc
        P *= M
        dU = np.zeros_like(P)
        dU[1:-1] = P[2:] - P[:-2]
        dU[0] = P[1] - P[0]
        dU[-1] = P[-1] - P[-2]
        dV = np.roll(P, -1, axis=1) - np.roll(P, 1, axis=1)
        Nr = np.cross(dU, dV)
        ctr = P.mean(axis=1, keepdims=True)
        rev = ((Nr * (P - ctr)).sum(-1) >= 0.0).mean() < 0.5
        N = -Nr if rev else Nr
        N = N / np.maximum(np.linalg.norm(N, axis=-1, keepdims=True), 1e-12)
        glBegin(GL_QUADS)
        for i in range(S - 1):
            for k in range(n):
                k2 = (k + 1) % n
                idx = ((i, k), (i + 1, k), (i + 1, k2), (i, k2))
                if rev:
                    idx = idx[::-1]
                for a, b in idx:
                    glNormal3f(N[a, b, 0], N[a, b, 1], N[a, b, 2])
                    glVertex3f(P[a, b, 0], P[a, b, 1], P[a, b, 2])
        glEnd()
        glBegin(GL_TRIANGLES)
        for end, sg in ((0, -1.0), (S - 1, 1.0)):
            cen = tuple(P[end].mean(axis=0))
            for k in range(n):
                _emit_tri(cen, tuple(P[end, k]), tuple(P[end, (k + 1) % n]), (sg, 0.0, 0.0))
        glEnd()

    def _disc(self, cx, cy, cz, r, side, color, n=16):
        M = self._m
        glColor3f(color[0], color[1], color[2])
        glBegin(GL_TRIANGLE_FAN)
        glNormal3f(0.0, 0.0, side)
        glVertex3f(cx * M, cy * M, cz * M)
        for i in range(n + 1):
            a = 2.0 * math.pi * i / n * (1.0 if side > 0 else -1.0)
            glVertex3f((cx + r * math.cos(a)) * M, (cy + r * math.sin(a)) * M, cz * M)
        glEnd()

    def _wheel(self, cx, cy, cz, r, hw, side):
        """Tyre (tread cylinder + sidewall discs), alloy rim, hub cap and a dark wheel-arch shadow."""
        M = self._m
        self._disc(cx, cy, cz + side * 0.08, r * 1.22, side, (0.03, 0.03, 0.035))            # wheel arch
        self._seg((cx * M, cy * M, (cz - hw) * M), (cx * M, cy * M, (cz + hw) * M), TYRE, r * M, 16)
        zf = cz + side * hw
        self._disc(cx, cy, zf + side * 0.010, r * 0.97, side, TYRE2)
        self._disc(cx, cy, zf + side * 0.030, r * 0.66, side, TYRE)                          # sidewall step
        self._disc(cx, cy, zf + side * 0.045, r * 0.60, side, RIM)
        self._disc(cx, cy, zf + side * 0.060, r * 0.22, side, HUB)
        for j in range(5):                                                                   # rim spokes
            a = 2.0 * math.pi * j / 5.0 + 0.3
            self._seg(((cx + 0.20 * r * math.cos(a)) * M, (cy + 0.20 * r * math.sin(a)) * M, (zf + side * 0.07) * M),
                      ((cx + 0.58 * r * math.cos(a)) * M, (cy + 0.58 * r * math.sin(a)) * M, (zf + side * 0.07) * M),
                      HUB, 0.03 * r * M, 4)

    def _mirrors(self, x, y, z0, z1):
        M = self._m
        for sg in (-1.0, 1.0):
            za, zb = sorted((sg * z0, sg * z1))
            self._box((x - 0.10) * M, (x + 0.10) * M, y * M, (y + 0.10) * M, za * M, zb * M, (1.0, 1.0, 1.0))
            self._box((x - 0.04) * M, (x + 0.04) * M, (y - 0.05) * M, y * M,
                      min(sg * z0, sg * (z0 - 0.04)) * M, max(sg * z0, sg * (z0 - 0.04)) * M, (1.0, 1.0, 1.0))

    def _pillar(self, x, y0, y1, hz0, hz1, hx=0.07):
        M = self._m
        self._frustum((x * M, 0.0), (hx * M, hz0 * M), y0 * M, (x * M, 0.0), (hx * M, hz1 * M), y1 * M, (1, 1, 1))

    def _veh_body(self, kind):
        """Painted body (colour chosen per vehicle at draw time)."""
        M = self._m
        W = (1.0, 1.0, 1.0)
        if kind == "sedan":
            self._loft(self._SEDAN_BODY)
            self._loft(self._SEDAN_ROOF, n=14)
            self._pillar(-0.10, 1.00, 1.47, 0.735, 0.595)
            self._pillar(-1.12, 1.00, 1.30, 0.725, 0.605)
            self._box(-2.30 * M, -2.00 * M, 0.955 * M, 1.00 * M, -0.70 * M, 0.70 * M, W)     # boot-lid lip
            self._mirrors(0.95, 1.05, 0.88, 1.03)
        elif kind == "suv":
            self._loft(self._SUV_BODY)
            self._loft(self._SUV_ROOF, n=14)
            self._pillar(-0.20, 1.10, 1.76, 0.815, 0.665)
            self._pillar(-1.55, 1.10, 1.74, 0.805, 0.665)
            self._mirrors(1.20, 1.22, 0.92, 1.07)
            for sg in (-1.0, 1.0):                                                          # roof rails
                self._box(-1.7 * M, 0.4 * M, 1.81 * M, 1.87 * M, (sg * 0.56 - 0.03) * M, (sg * 0.56 + 0.03) * M, W)
        elif kind == "pickup":
            self._loft(self._PICKUP_BODY)
            self._loft(self._PICKUP_ROOF, n=14)
            self._pillar(0.00, 1.04, 1.60, 0.785, 0.625)
            self._mirrors(1.55, 1.30, 0.90, 1.05)
            for sg in (-1.0, 1.0):                                                          # bed rails
                self._box(-2.58 * M, -0.50 * M, 1.04 * M, 1.14 * M, (sg * 0.84 - 0.04) * M, (sg * 0.84 + 0.04) * M, W)
            self._box(-2.62 * M, -2.54 * M, 1.04 * M, 1.14 * M, -0.84 * M, 0.84 * M, W)
        elif kind == "truck":
            self._loft(self._TRUCK_CAB)
            self._mirrors(2.90, 2.00, 1.14, 1.42)
        else:
            self._loft(self._BUS_BODY, p=0.30)
            self._box(-3.0 * M, -0.5 * M, 3.10 * M, 3.45 * M, -0.8 * M, 0.8 * M, W)         # roof A/C unit
            self._mirrors(5.60, 2.30, 1.25, 1.55)

    def _veh_detail(self, kind):
        """Glass, wheels, bumpers, lamp lenses, plates, small hardware, contact shadow."""
        M = self._m
        glass, dark, plate = (0.06, 0.09, 0.13), (0.05, 0.05, 0.06), (0.93, 0.93, 0.90)
        lens, red, chrome = (0.85, 0.88, 0.92), (0.42, 0.03, 0.03), (0.66, 0.68, 0.72)
        hx, hy, hz, tx, ty, tz = self._LAMPS[kind]
        if kind == "sedan":
            self._loft(self._SEDAN_GLASS, n=18, p=0.5, color=glass)
            wheels, wid, bump = ((1.40, 0.33, 0.76, 0.33), (-1.35, 0.33, 0.76, 0.33)), 0.88, (0.28, 0.50)
            self._seg((-1.25 * M, 1.52 * M, 0.0), (-1.45 * M, 1.95 * M, 0.0), dark, 0.012 * M, 4)       # antenna
            self._seg((-2.26 * M, 0.34 * M, 0.45 * M), (-2.40 * M, 0.34 * M, 0.45 * M), chrome, 0.05 * M, 8)  # exhaust
        elif kind == "suv":
            self._loft(self._SUV_GLASS, n=18, p=0.5, color=glass)
            wheels, wid, bump = ((1.45, 0.38, 0.80, 0.38), (-1.50, 0.38, 0.80, 0.38)), 0.92, (0.36, 0.62)
            self._seg((-2.30 * M, 0.40 * M, 0.50 * M), (-2.44 * M, 0.40 * M, 0.50 * M), chrome, 0.05 * M, 8)
        elif kind == "pickup":
            self._loft(self._PICKUP_GLASS, n=18, p=0.5, color=glass)
            self._box(-2.55 * M, -0.50 * M, 1.045 * M, 1.075 * M, -0.78 * M, 0.78 * M, dark)           # bed liner
            wheels, wid, bump = ((1.65, 0.40, 0.80, 0.40), (-1.60, 0.40, 0.80, 0.40)), 0.94, (0.38, 0.66)
        elif kind == "truck":
            self._loft(self._TRUCK_GLASS, n=18, p=0.5, color=glass)
            self._box(-4.60 * M, 1.00 * M, 0.85 * M, 3.30 * M, -1.25 * M, 1.25 * M, (0.93, 0.93, 0.95))    # cargo box
            self._box(-4.60 * M, 1.00 * M, 3.30 * M, 3.36 * M, -1.28 * M, 1.28 * M, (0.78, 0.79, 0.82))    # roof cap
            self._box(-4.60 * M, 3.20 * M, 0.50 * M, 0.85 * M, -0.90 * M, 0.90 * M, dark)                 # chassis
            wheels = ((2.50, 0.50, 1.02, 0.50), (-3.10, 0.50, 1.02, 0.50), (-4.10, 0.50, 1.02, 0.50))
            wid, bump = 1.05, (0.50, 0.85)
        else:
            self._box(-5.60 * M, 4.80 * M, 1.65 * M, 2.75 * M, -1.272 * M, 1.272 * M, glass)               # side windows
            self._box(5.96 * M, 6.01 * M, 1.45 * M, 2.85 * M, -1.00 * M, 1.00 * M, glass)                   # windscreen
            self._box(-6.03 * M, -5.98 * M, 1.70 * M, 2.70 * M, -1.00 * M, 1.00 * M, glass)                # rear window
            self._box(4.90 * M, 5.80 * M, 0.65 * M, 2.60 * M, -1.278 * M, 1.278 * M, dark)                 # doors
            self._box(5.97 * M, 6.04 * M, 2.90 * M, 3.05 * M, -0.80 * M, 0.80 * M, (0.90, 0.55, 0.10))     # route sign
            wheels = ((4.30, 0.52, 1.06, 0.52), (-3.80, 0.52, 1.06, 0.52))
            wid, bump = 1.12, (0.45, 0.70)
        fx, rx = hx, tx
        self._box((fx - 0.20) * M, (fx + 0.04) * M, bump[0] * M, bump[1] * M, -wid * M, wid * M, dark)    # bumpers
        self._box((rx - 0.04) * M, (rx + 0.20) * M, bump[0] * M, bump[1] * M, -wid * M, wid * M, dark)
        self._box((fx - 0.06) * M, (fx + 0.04) * M, (hy - 0.20) * M, (hy - 0.02) * M, -0.40 * M, 0.40 * M, dark)  # grille
        self._box((fx - 0.07) * M, (fx + 0.05) * M, (hy - 0.21) * M, (hy - 0.19) * M, -0.42 * M, 0.42 * M, chrome)
        for sg in (-1.0, 1.0):
            za, zb = sorted((sg * (hz - 0.18), sg * (hz + 0.18)))
            self._box((fx - 0.10) * M, (fx + 0.03) * M, (hy - 0.08) * M, (hy + 0.08) * M, za * M, zb * M, lens)
            self._box((rx - 0.03) * M, (rx + 0.10) * M, (ty - 0.09) * M, (ty + 0.09) * M, za * M, zb * M, red)
        self._box((fx - 0.02) * M, (fx + 0.05) * M, (bump[0] + 0.02) * M, (bump[0] + 0.14) * M, -0.26 * M, 0.26 * M, plate)
        self._box((rx - 0.05) * M, (rx + 0.02) * M, (ty - 0.30) * M, (ty - 0.18) * M, -0.26 * M, 0.26 * M, plate)
        for (wx, wy, wz, wr) in wheels:
            for sg in (-1.0, 1.0):
                self._wheel(wx, wy, sg * wz, wr, 0.13 if wr < 0.45 else 0.17, sg)
        glColor4f(0.0, 0.0, 0.0, 0.35)                                                                        # contact shadow
        glBegin(GL_QUADS)
        glNormal3f(0.0, 1.0, 0.0)
        y = 0.04 * M
        glVertex3f((rx - 0.1) * M, y, -wid * M)
        glVertex3f((rx - 0.1) * M, y, wid * M)
        glVertex3f((fx + 0.1) * M, y, wid * M)
        glVertex3f((fx + 0.1) * M, y, -wid * M)
        glEnd()

    def _core_list(self, x, y, zz):
        M = self._m
        for sg in (-1.0, 1.0):
            za, zb = sorted((sg * zz - 0.22, sg * zz + 0.22))
            self._box((x - 0.08) * M, (x + 0.08) * M, (y - 0.10) * M, (y + 0.10) * M, za * M, zb * M, (1.0, 1.0, 1.0))

    def _beam_list(self, x0, x1, w0, w1):
        M = self._m
        y = 0.06 * M
        glBegin(GL_QUADS)
        glTexCoord2f(0.0, 0.0); glVertex3f(x0 * M, y, -w0 * M)
        glTexCoord2f(0.0, 1.0); glVertex3f(x0 * M, y, w0 * M)
        glTexCoord2f(1.0, 1.0); glVertex3f(x1 * M, y, w1 * M)
        glTexCoord2f(1.0, 0.0); glVertex3f(x1 * M, y, -w1 * M)
        glEnd()

    def _build_vehicle_lists(self):
        L = self._lists
        for kind in self._KINDS:
            hx, hy, hz, tx, ty, tz = self._LAMPS[kind]
            b0, b1, t0, t1 = self._BEAMS[kind]
            with _NoGL(("glColor3f", "glColor4f")):                # body colour is set per vehicle
                L[kind + "_body"] = self._compile(lambda k=kind: self._veh_body(k))
                L[kind + "_head_core"] = self._compile(lambda a=hx, b=hy, c=hz: self._core_list(a, b, c))
                L[kind + "_tail_core"] = self._compile(lambda a=tx, b=ty, c=tz: self._core_list(a, b, c))
            L[kind + "_detail"] = self._compile(lambda k=kind: self._veh_detail(k))
            L[kind + "_head_beam"] = self._compile(lambda a=b0, b=b1: self._beam_list(a, b, 1.0, 3.2))
            L[kind + "_tail_beam"] = self._compile(lambda a=t0, b=t1: self._beam_list(a, b, 1.0, 1.5))

    def _init_traffic(self):
        M = self._m
        rng = random.Random(5)
        self._road_x0 = self._x_el[0] - 305.0 * M
        self._road_x1 = self._x_el[1] + 305.0 * M
        self._road_len = max(100.0, (self._road_x1 - self._road_x0) / M)
        palette = ((0.92, 0.92, 0.94), (0.92, 0.92, 0.94), (0.70, 0.72, 0.75), (0.55, 0.57, 0.60), (0.08, 0.08, 0.10),
                   (0.08, 0.08, 0.10), (0.12, 0.18, 0.38), (0.45, 0.07, 0.08), (0.62, 0.55, 0.42), (0.10, 0.28, 0.18))
        S, Z, D, V, T, C = [], [], [], [], [], []
        for sgn in (1.0, -1.0):                                  # one direction per side of the barrier
            for lane, (zc, spd) in enumerate(((1.7, 23.0), (4.8, 20.0), (8.0, 17.0))):
                sp = rng.uniform(0.0, 80.0)
                while sp < self._road_len:
                    r = rng.random()
                    if lane == 2 and r < 0.18:
                        kind = 4
                    elif lane == 2 and r < 0.28:
                        kind = 3
                    else:
                        r2 = rng.random()
                        kind = 2 if r2 < 0.14 else (1 if r2 < 0.44 else 0)
                    S.append(sp)
                    Z.append(sgn * zc * M)
                    D.append(sgn)
                    V.append(spd)
                    T.append(kind)
                    if kind == 4:
                        C.append(rng.choice(((0.82, 0.10, 0.10), (0.15, 0.38, 0.72), (0.90, 0.55, 0.10))))
                    elif kind == 3:
                        C.append(rng.choice(((0.85, 0.85, 0.88), (0.15, 0.30, 0.55), (0.75, 0.15, 0.12))))
                    else:
                        C.append(rng.choice(palette))
                    sp += rng.uniform(45.0, 120.0) + (14.0 if kind >= 3 else 6.0)
        self._tr_s = np.array(S)
        self._tr_z = np.array(Z)
        self._tr_d = np.array(D)
        self._tr_v = np.array(V)
        self._tr_t = T
        self._tr_c = C

    def _traffic_pose(self):
        M = self._m
        p = (self._tr_s + self._tr_v * self._time) % self._road_len
        x = np.where(self._tr_d > 0, self._road_x0 + p * M, self._road_x1 - p * M)
        y = np.interp(x, self._deck_x, self._deck_y) + 1.0 * M
        dy = (np.interp(x + 3.0 * M, self._deck_x, self._deck_y)
              - np.interp(x - 3.0 * M, self._deck_x, self._deck_y)) / (6.0 * M)
        return x, y, np.degrees(np.arctan(dy))

    def _visible_vehicles(self, eye, reach=1.5):
        x, y, ang = self._traffic_pose()
        z = self._tr_z
        sel = np.nonzero((x - eye[0]) ** 2 + (z - eye[2]) ** 2 < (reach * self._L) ** 2)[0]
        return x, y, z, ang, sel

    def _draw_vehicles(self, eye):
        x, y, z, ang, sel = self._visible_vehicles(eye, 1.2)
        L = self._lists
        glMaterialfv(GL_FRONT_AND_BACK, GL_SPECULAR, (0.45, 0.45, 0.45, 1.0))      # glossy paint + glass
        glMaterialf(GL_FRONT_AND_BACK, GL_SHININESS, 48.0)
        for i in sel:
            glPushMatrix()
            glTranslatef(x[i], y[i], z[i])
            glRotatef(ang[i], 0.0, 0.0, 1.0)
            if self._tr_d[i] < 0:
                glRotatef(180.0, 0.0, 1.0, 0.0)
            c = self._tr_c[i]
            glColor3f(c[0], c[1], c[2])
            kind = self._KINDS[self._tr_t[i]]
            glCallList(L[kind + "_body"])
            glCallList(L[kind + "_detail"])
            glPopMatrix()
        glMaterialfv(GL_FRONT_AND_BACK, GL_SPECULAR, (0.0, 0.0, 0.0, 1.0))

    def _draw_vehicle_lights(self, env):
        """Glowing white headlights / red taillights with light trails on the road."""
        k = min(1.0, env["veh_light"])
        x, y, z, ang, sel = self._visible_vehicles(self._eye_now, 0.7)
        L = self._lists

        def run(suffix, rgba):
            glColor4f(*rgba)
            for i in sel:
                glPushMatrix()
                glTranslatef(x[i], y[i], z[i])
                glRotatef(ang[i], 0.0, 0.0, 1.0)
                if self._tr_d[i] < 0:
                    glRotatef(180.0, 0.0, 1.0, 0.0)
                glCallList(L[self._KINDS[self._tr_t[i]] + "_" + suffix])
                glPopMatrix()

        glDisable(GL_TEXTURE_2D)
        run("head_core", (1.0, 0.97, 0.85, k))
        run("tail_core", (1.0, 0.08, 0.05, k))
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, self._streak_tex)
        run("head_beam", (1.0, 0.93, 0.72, 0.60 * k))
        run("tail_beam", (1.0, 0.10, 0.06, 0.55 * k))
        glBindTexture(GL_TEXTURE_2D, 0)
        glDisable(GL_TEXTURE_2D)

    # ---- drifting coastal fog ---------------------------------------------------
    def _init_wisps(self):
        rng = np.random.default_rng(11)
        N = self.N_WISPS
        M, L = self._m, self._L
        xmin, xmax = self._model_xmin, self._model_xmax
        near_n = rng.random(N) < 0.55                         # clinging to the Marin Headlands
        x = np.where(near_n, rng.normal(xmax - 300.0 * M, 380.0 * M, N), rng.uniform(xmin - 300.0 * M, xmax + 300.0 * M, N))
        z = rng.uniform(-1.1 * L, 1.1 * L, N)
        ground = np.asarray(self._terrain_y(x, z))
        base = np.where(near_n, np.maximum(ground, self._sea), self._sea)
        y = base + rng.uniform(12.0, 90.0, N) * M
        v = rng.uniform(2.0, 5.0, N) * M
        for tx in self._towers:                               # wisps hugging the tower bases
            for _ in range(5):
                x = np.append(x, tx + rng.uniform(-90.0, 90.0) * M)
                y = np.append(y, self._sea + rng.uniform(12.0, 45.0) * M)
                z = np.append(z, rng.uniform(-90.0, 90.0) * M)
                v = np.append(v, 0.5 * M)
        n = len(x)
        self._wisps = {"x": x, "y": y, "z": z, "v": v,
                       "w": rng.uniform(260.0, 620.0, n) * M, "h": rng.uniform(35.0, 95.0, n) * M,
                       "a": rng.uniform(0.5, 1.0, n), "ph": rng.uniform(0.0, 6.28, n)}

    def _draw_wisps(self, env, eye):
        W = self._wisps
        M, L, t = self._m, self._L, self._time
        z = ((W["z"] + W["v"] * t + 1.1 * L) % (2.2 * L)) - 1.1 * L      # drifting through the strait
        x = W["x"] + np.sin(0.05 * t + W["ph"]) * 60.0 * M               # gentle curling
        y = W["y"] + np.sin(0.07 * t + W["ph"] * 1.7) * 8.0 * M
        P = np.stack([x, y, z], axis=1)
        d = P - np.array(eye)[None, :]
        dist = np.linalg.norm(d, axis=1)
        order = np.argsort(-dist)                                         # back to front
        P, d, dist = P[order], d[order], dist[order]
        wv, hv = W["w"][order][:, None], W["h"][order][:, None]
        edge = _smoothstep((1.1 * L - np.abs(z[order])) / (0.25 * L))
        cam = _smoothstep((dist - 120.0 * M) / (300.0 * M))
        a = W["a"][order] * env["wisp_a"] * edge * cam
        right = np.stack([d[:, 2], np.zeros(len(P)), -d[:, 0]], axis=1)
        right /= np.maximum(np.linalg.norm(right, axis=1, keepdims=True), 1e-9)
        up = np.array([0.0, 1.0, 0.0])[None, :]
        corners = np.stack([P - right * wv - up * hv, P + right * wv - up * hv,
                            P + right * wv + up * hv, P - right * wv + up * hv], axis=1).reshape(-1, 3)
        rgba = np.zeros((len(P), 4, 4))
        c = env["wisp_col"]
        rgba[..., 0], rgba[..., 1], rgba[..., 2] = c[0], c[1], c[2]
        rgba[..., 3] = a[:, None]
        uv = np.tile(np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float32), (len(P), 1))
        glDisable(GL_LIGHTING)
        glDisable(GL_CULL_FACE)
        glDepthMask(False)
        glEnable(GL_TEXTURE_2D)
        glBindTexture(GL_TEXTURE_2D, self._glow_tex)
        self._draw_textured_quads(corners, uv, rgba.reshape(-1, 4))
        glBindTexture(GL_TEXTURE_2D, 0)
        glDisable(GL_TEXTURE_2D)
        glDepthMask(True)
        glEnable(GL_CULL_FACE)
        glEnable(GL_LIGHTING)

    # =========================================================================
    # HUD + INPUT
    # =========================================================================
    @staticmethod
    def _hud_text(p, x, y, text):
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(text)
        h = fm.height()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawRoundedRect(x - 6, y - h + fm.descent() - 2, w + 12, h + 4, 5, 5)
        p.setPen(QColor(255, 255, 255))
        p.drawText(x, y, text)

    def _layout_buttons(self):
        spec = (("Day", "day", 60), ("Golden Hour", "golden", 112), ("Night", "night", 64),
                ("Fog", "fog", 52), ("Traffic", "traffic", 72))
        gap, hgt = 6, 26
        x = self.width() - 12 - sum(w for _, _, w in spec) - gap * (len(spec) - 1)
        out = []
        for label, act, w in spec:
            out.append((label, act, x, 12, w, hgt))
            x += w + gap
        return out

    def _button_active(self, act):
        if act == "day":
            return self._mode == 0
        if act == "golden":
            return self._mode == 1
        if act == "night":
            return self._mode == 2
        if act == "fog":
            return self._fog_on
        return self._traffic_on

    def _click_button(self, act):
        if act in ("day", "golden", "night"):
            self.set_lighting_mode(act)
        elif act == "fog":
            self.set_fog(not self._fog_on)
        else:
            self.set_traffic(not self._traffic_on)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.title:
            p.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
            self._hud_text(p, 12, 28, self.title)
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        fm = p.fontMetrics()
        self._buttons = self._layout_buttons()
        for label, act, x, y, w, h in self._buttons:
            active = self._button_active(act)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 220) if active else QColor(0, 0, 0, 125))
            p.drawRoundedRect(x, y, w, h, 6, 6)
            p.setPen(QColor(20, 20, 20) if active else QColor(255, 255, 255))
            tw = fm.horizontalAdvance(label)
            p.drawText(x + (w - tw) // 2, y + (h + fm.ascent() - fm.descent()) // 2, label)
        p.setFont(QFont("Segoe UI", 9))
        self._hud_text(p, 12, self.height() - 14,
                       "Drag: orbit  \u00b7  Shift+drag: pan  \u00b7  Wheel: zoom  \u00b7  "
                       "1 Fort Point  2 Overview  3 Tower  4 Deck  \u00b7  5 Lighting  F Fog  T Traffic  Space Pause")
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            mx, my = event.position().x(), event.position().y()
            for label, act, x, y, w, h in self._buttons:
                if x <= mx <= x + w and y <= my <= y + h:
                    self._click_button(act)
                    return
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self._panning = True
            else:
                self._dragging = True
            self._last_mx, self._last_my = mx, my

    def mouseMoveEvent(self, event):
        mx, my = event.position().x(), event.position().y()
        dx, dy = mx - self._last_mx, my - self._last_my
        if self._dragging:
            self.yaw -= dx * 0.006
            self.pitch += dy * 0.006
            self.pitch = max(-math.radians(80), min(math.radians(80), self.pitch))
        elif self._panning:
            cp = math.cos(self.pitch)
            fwd = (-cp * math.sin(self.yaw), -math.sin(self.pitch), -cp * math.cos(self.yaw))
            right = _vnorm(_vcross(fwd, (0.0, 1.0, 0.0)))
            upv = _vcross(right, fwd)
            k = 2.0 * self._cam_d * math.tan(math.radians(self.FOV_DEG) / 2.0) / max(1, self.height())
            for i in range(3):
                self._pan[i] += -right[i] * dx * k + upv[i] * dy * k
        else:
            return
        self._last_mx, self._last_my = mx, my
        self.update()

    def mouseReleaseEvent(self, event):
        self._dragging = False
        self._panning = False

    def mouseDoubleClickEvent(self, event):
        self.reset_view()

    def wheelEvent(self, event):
        if event.angleDelta().y() > 0:
            self.distance *= 1.12
        else:
            self.distance /= 1.12
        self.distance = max(0.08, min(8.0, self.distance))
        self.update()

    def keyPressEvent(self, event):
        k = event.key()
        views = {Qt.Key.Key_1: "hero", Qt.Key.Key_2: "overview", Qt.Key.Key_3: "tower", Qt.Key.Key_4: "deck"}
        if k in views:
            self.set_preset(views[k])
        elif k == Qt.Key.Key_5:
            self.cycle_lighting()
        elif k == Qt.Key.Key_F:
            self.set_fog(not self._fog_on)
        elif k == Qt.Key.Key_T:
            self.set_traffic(not self._traffic_on)
        elif k == Qt.Key.Key_Space:
            self._paused = not self._paused
        else:
            super().keyPressEvent(event)


if __name__ == "__main__":
    from PyQt6.QtWidgets import QApplication, QMainWindow
    from bridge.geometry import build_golden_gate_elevation

    app = QApplication(sys.argv)
    win = QMainWindow()
    win.setWindowTitle("Golden Gate Bridge \u2014 Architectural View")
    win.resize(1400, 900)

    viewer = Viewer3DGL()
    model = build_golden_gate_elevation()
    viewer.set_model(model, title="Golden Gate Bridge \u2014 Architectural View")
    win.setCentralWidget(viewer)
    win.show()

    print(f"Loaded: {len(model.nodes)} nodes, {len(model.elements)} members")
    sys.exit(app.exec())
