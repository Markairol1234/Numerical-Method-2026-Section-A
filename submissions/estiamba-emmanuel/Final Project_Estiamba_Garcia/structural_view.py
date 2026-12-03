"""Structural 3D/2D view (QPainter software renderer - no OpenGL needed).  Looks like the professor's MABE view:
ISO/XY/XZ/YZ presets, undeformed/deflected/reactions/axial/shear/moment/design/contour modes, click a member or node to select,
double-click (or right-click menu) to open the code-check report.  The Camera/pick maths are plain numpy and testable without Qt."""
from __future__ import annotations

import math

import numpy as np
from PyQt6.QtCore import Qt, QPointF, QRectF, pyqtSignal
from PyQt6.QtGui import QPainter, QPen, QColor, QPolygonF, QFont, QBrush, QAction
from PyQt6.QtWidgets import QWidget, QMenu

GROUP_RGB = {"Tower": (200, 50, 40), "Deck": (40, 40, 40), "MainCable": (225, 115, 10), "Suspender": (140, 80, 25),
             "TowerBrace": (150, 40, 140), "FloorBeam": (25, 115, 180), "LateralBracing": (50, 140, 90)}
MODES = ("undeformed", "deflected", "reactions", "axial", "shear", "moment", "design", "contour")


class Camera:
    """Orbit camera, Y up.  project() -> screen x, y (pixels) and depth; works for perspective and orthographic views."""

    def __init__(self):
        self.target = np.zeros(3)
        self.yaw, self.pitch, self.dist, self.fov = -60.0, 25.0, 100.0, 35.0
        self.ortho = False

    def eye(self):
        y, p = math.radians(self.yaw), math.radians(self.pitch)
        return self.target + self.dist * np.array([math.cos(p) * math.sin(y), math.sin(p), math.cos(p) * math.cos(y)])

    def axes(self):
        f = self.target - self.eye()
        f /= np.linalg.norm(f)
        r = np.cross(f, [0.0, 1.0, 0.0])
        if np.linalg.norm(r) < 1e-9:
            r = np.array([1.0, 0.0, 0.0])
        r /= np.linalg.norm(r)
        return r, np.cross(r, f), f

    def project(self, P, w, h):
        P = np.atleast_2d(np.asarray(P, float))
        r, u, f = self.axes()
        d = P - self.eye()
        xc, yc, zc = d @ r, d @ u, d @ f
        k = (h / 2.0) / math.tan(math.radians(self.fov) / 2.0)
        if self.ortho:
            s = k / self.dist
            return w / 2 + s * xc, h / 2 - s * yc, zc
        zc_safe = np.where(zc > 1e-6, zc, np.nan)
        return w / 2 + k * xc / zc_safe, h / 2 - k * yc / zc_safe, zc

    def preset(self, name, center, size):
        self.target = np.asarray(center, float)
        self.dist = size * 1.6
        self.ortho = name != "ISO"
        self.yaw, self.pitch = {"ISO": (-60.0, 25.0), "XY": (0.0, 0.0), "XZ": (0.0, 89.5), "YZ": (90.0, 0.0)}[name]

    def pan(self, dx, dy, h):
        r, u, _ = self.axes()
        k = 2.0 * self.dist * math.tan(math.radians(self.fov) / 2.0) / h
        self.target = self.target - r * dx * k + u * dy * k

    def orbit(self, dx, dy):
        self.yaw -= dx * 0.4
        self.pitch = max(-89.5, min(89.5, self.pitch + dy * 0.4))
        self.ortho = False

    def zoom(self, steps):
        self.dist *= 0.88 ** steps


def seg_dist(px, py, ax, ay, bx, by):
    """Distance from point to segments (vectorised, screen space)."""
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = np.where(L2 > 1e-12, ((px - ax) * dx + (py - ay) * dy) / np.where(L2 > 1e-12, L2, 1), 0.0)
    t = np.clip(t, 0, 1)
    return np.hypot(px - (ax + t * dx), py - (ay + t * dy))


def pick(sx, sy, nx, ny, nid, ai, aj, mx, my, mid, node_tol=9.0, member_tol=7.0):
    """Nearest node within node_tol px, else nearest member within member_tol px -> ('node'|'member', id) or None."""
    if len(nid):
        d = np.hypot(nx - sx, ny - sy)
        d = np.where(np.isnan(d), 1e9, d)
        k = int(np.argmin(d))
        if d[k] <= node_tol:
            return "node", int(nid[k])
    if len(mid):
        d = seg_dist(sx, sy, mx[ai], my[ai], mx[aj], my[aj])
        d = np.where(np.isnan(d), 1e9, d)
        k = int(np.argmin(d))
        if d[k] <= member_tol:
            return "member", int(mid[k])
    return None


def unity_color(u):
    if u is None:
        return (150, 150, 150)
    stops = [(0.0, (40, 160, 70)), (0.5, (150, 200, 50)), (0.8, (245, 200, 30)), (1.0, (240, 90, 30)), (1.2, (200, 20, 20))]
    for (a, ca), (b, cb) in zip(stops[:-1], stops[1:]):
        if u <= b:
            t = max(0.0, (u - a) / (b - a))
            return tuple(int(ca[i] + t * (cb[i] - ca[i])) for i in range(3))
    return stops[-1][1]


def contour_color(t):
    t = max(0.0, min(1.0, t))
    stops = [(0.0, (40, 70, 200)), (0.35, (40, 190, 220)), (0.6, (60, 200, 80)), (0.8, (245, 210, 40)), (1.0, (220, 30, 30))]
    for (a, ca), (b, cb) in zip(stops[:-1], stops[1:]):
        if t <= b:
            u = (t - a) / (b - a)
            return tuple(int(ca[i] + u * (cb[i] - ca[i])) for i in range(3))
    return stops[-1][1]


class StructuralView(QWidget):
    memberClicked = pyqtSignal(int)
    nodeClicked = pyqtSignal(int)
    memberActivated = pyqtSignal(int)          # double click / context menu -> report
    nodeActivated = pyqtSignal(int)
    hoverText = pyqtSignal(str)

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.cam = Camera()
        self.mode = "undeformed"
        self.result_key = None
        self.show_labels = False
        self.show_nodes = False
        self.show_supports = True
        self.show_loads = True
        self.pick_mode = "member"                 # 'member' | 'node': nodes are dense along the deck, so the default must not steal member clicks
        self.defl_factor = 1.0
        self.sel_members: set = set()
        self.sel_node = None
        self._geo = None
        self._geo_key = None
        self._curve_key = None
        self._last = None
        self._press = None
        self.setMouseTracking(True)
        self.setMinimumSize(500, 400)

    # ---- geometry cache -------------------------------------------------------------------------------------------
    def _geometry(self):
        m = self.project.model
        key = (id(m), m.revision, len(m.members))
        if key == self._geo_key:
            return self._geo
        nid = np.array(sorted(m.nodes), int)
        idx = {n: k for k, n in enumerate(nid)}
        XYZ = np.array([[m.nodes[n].x, m.nodes[n].y, m.nodes[n].z] for n in nid])
        mid = np.array(sorted(m.members), int)
        ai = np.array([idx[m.members[k].i] for k in mid])
        aj = np.array([idx[m.members[k].j] for k in mid])
        axes = np.array([m.member_axes(m.members[k]) for k in mid])
        L = np.linalg.norm(XYZ[aj] - XYZ[ai], axis=1)
        size = float(np.linalg.norm(XYZ.max(0) - XYZ.min(0))) or 1.0
        self._geo = dict(nid=nid, idx=idx, XYZ=XYZ, mid=mid, ai=ai, aj=aj, axes=axes, L=L, size=size, center=(XYZ.max(0) + XYZ.min(0)) / 2,
                         midx={int(k): n for n, k in enumerate(mid)})
        self._geo_key, self._curve_key = key, None
        return self._geo

    def zoom_extents(self, name=None):
        if not self.project.has_model:
            return
        g = self._geometry()
        name = name or ("XY" if self.project.model.dimension == "2D" else "ISO")
        self.cam.preset(name, g["center"], g["size"])
        self.update()

    def set_mode(self, mode, key=None):
        self.mode = mode
        if key is not None:
            self.result_key = key
        self._curve_key = None
        self.update()

    # ---- curves (member polylines: straight, deformed, or diagram) --------------------------------------------------
    def _result(self):
        return self.project.result_for(self.result_key)

    def _curves(self):
        """-> base (M,K,3), shown (M,K,3), values (M,K) or None."""
        g = self._geometry()
        res = self._result()
        key = (self._geo_key, self.mode, self.result_key, round(self.defl_factor, 3), id(res), self.project.checks_stale())
        if key == self._curve_key:
            return self._curve_val
        M, K = len(g["mid"]), 11
        t = np.linspace(0, 1, K)
        Pi, Pj = g["XYZ"][g["ai"]], g["XYZ"][g["aj"]]
        base = Pi[:, None, :] + (Pj - Pi)[:, None, :] * t[None, :, None]
        shown, vals = base, None
        if res is not None and self.mode in ("deflected", "contour", "axial", "shear", "moment"):
            xs = np.linspace(0, 1, K)
            q = {"axial": "N", "shear": "Vy", "moment": "Mz"}.get(self.mode)
            V = np.zeros((M, K))
            D = np.zeros((M, K, 3))
            for n, mid in enumerate(g["mid"]):
                mr = res.members.get(int(mid))
                if mr is None:
                    continue
                ax = g["axes"][n]
                xm = mr.x / max(mr.L, 1e-12)
                if self.mode in ("deflected", "contour"):
                    ul = mr.u_local
                    u_ax = ul[0] + (ul[6] - ul[0]) * xs
                    v, w = np.interp(xs, xm, mr.v), np.interp(xs, xm, mr.w)
                    D[n] = np.outer(u_ax, ax[0]) + np.outer(v, ax[1]) + np.outer(w, ax[2])
                else:
                    V[n] = np.interp(xs, xm, getattr(mr, q))
            if self.mode in ("deflected", "contour"):
                mx = float(np.abs(D).max()) or 1.0
                self._auto = 0.05 * g["size"] / mx
                shown = base + D * self._auto * self.defl_factor
                vals = np.linalg.norm(D, axis=2)
            else:
                mx = float(np.abs(V).max()) or 1.0
                off = 0.06 * g["size"] / mx * self.defl_factor
                shown = base + g["axes"][:, 1, :][:, None, :] * (V * off)[:, :, None]
                vals = V
        self._curve_key, self._curve_val = key, (base, shown, vals)
        return self._curve_val

    # ---- painting ------------------------------------------------------------------------------------------------------
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(255, 255, 255))
        if not self.project.has_model:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No model - use File > New")
            return
        W, H = self.width(), self.height()
        g = self._geometry()
        model = self.project.model
        base, shown, vals = self._curves()
        M, K = shown.shape[:2]
        sx, sy, _ = self.cam.project(shown.reshape(-1, 3), W, H)
        sx, sy = sx.reshape(M, K), sy.reshape(M, K)
        # node screen positions (undeformed, or deformed if the result is shown deflected)
        nsx, nsy, _ = self.cam.project(g["XYZ"], W, H)
        if self.mode in ("deflected", "contour") and self._result() is not None:
            nxyz = g["XYZ"].copy()
            res = self._result()
            for n, nid in enumerate(g["nid"]):
                nxyz[n] += res.disp[int(nid)][:3] * self._auto * self.defl_factor
            nsx, nsy, _ = self.cam.project(nxyz, W, H)
        self._last = (nsx, nsy, sx, sy)
        checks = self.project.checks if not self.project.checks_stale() else {}
        if self.mode in ("deflected", "contour"):                                         # ghost of undeformed
            bx, by, _ = self.cam.project(base[:, [0, -1], :].reshape(-1, 3), W, H)
            p.setPen(QPen(QColor(200, 200, 200), 1))
            for k in range(M):
                p.drawLine(QPointF(bx[2 * k], by[2 * k]), QPointF(bx[2 * k + 1], by[2 * k + 1]))
        vmax_c = float(vals.max()) if (self.mode == "contour" and vals is not None and vals.size) else 1.0
        for n in range(M):
            mid = int(g["mid"][n])
            x, y = sx[n], sy[n]
            if np.isnan(x).any():
                continue
            grp = model.members[mid].group
            if self.mode == "design":
                col, wd = unity_color(checks[mid].unity if mid in checks and checks[mid].supported else None), 2.0
            elif self.mode == "contour" and vals is not None:
                col, wd = contour_color(float(vals[n].mean()) / vmax_c), 2.0
            else:
                col, wd = GROUP_RGB.get(grp, (60, 60, 60)), (2.2 if grp in ("Tower", "MainCable") else 1.0)
            if mid in self.sel_members:
                col, wd = (20, 90, 255), 3.5
            p.setPen(QPen(QColor(*col), wd))
            if self.mode in ("axial", "shear", "moment") and vals is not None:
                bxy = self.cam.project(base[n, [0, -1], :], W, H)
                p.setPen(QPen(QColor(150, 150, 150), 1))
                p.drawLine(QPointF(bxy[0][0], bxy[1][0]), QPointF(bxy[0][1], bxy[1][1]))
                v = vals[n]
                if np.abs(v).max() < 1e-9 * max(1.0, float(np.abs(vals).max())):
                    continue
                poly = QPolygonF([QPointF(bxy[0][0], bxy[1][0])] + [QPointF(a, b) for a, b in zip(x, y)] + [QPointF(bxy[0][1], bxy[1][1])])
                c = QColor(220, 60, 60, 70) if v.mean() >= 0 else QColor(60, 90, 220, 70)
                p.setBrush(QBrush(c))
                p.setPen(QPen(QColor(*(200, 40, 40) if v.mean() >= 0 else (40, 70, 200)), 1))
                p.drawPolygon(poly)
                p.setBrush(Qt.BrushStyle.NoBrush)
                continue
            if self.mode not in ("deflected", "contour"):
                p.drawLine(QPointF(x[0], y[0]), QPointF(x[-1], y[-1]))
            else:
                p.drawPolyline(QPolygonF([QPointF(a, b) for a, b in zip(x, y)]))
        if self.show_supports:
            p.setPen(QPen(QColor(0, 110, 50), 1.5))
            p.setBrush(QBrush(QColor(120, 200, 150)))
            for nid in model.supports:
                k = g["idx"].get(nid)
                if k is None or np.isnan(nsx[k]):
                    continue
                x, y = nsx[k], nsy[k]
                p.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x - 7, y + 12), QPointF(x + 7, y + 12)]))
            p.setBrush(Qt.BrushStyle.NoBrush)
        if self.show_nodes:
            p.setPen(QPen(QColor(30, 30, 30), 1))
            for k in range(len(g["nid"])):
                if not np.isnan(nsx[k]):
                    p.drawEllipse(QPointF(nsx[k], nsy[k]), 2, 2)
        if self.mode == "reactions" and self._result() is not None:
            self._draw_reactions(p, g, nsx, nsy, W, H)
        if self.show_loads:
            self._draw_loads(p, g, nsx, nsy)
        if self.sel_node is not None and self.sel_node in g["idx"]:
            k = g["idx"][self.sel_node]
            p.setPen(QPen(QColor(20, 90, 255), 2))
            p.drawEllipse(QPointF(nsx[k], nsy[k]), 7, 7)
        if self.show_labels and M < 450:
            p.setPen(QColor(90, 90, 90))
            p.setFont(QFont("Arial", 7))
            for n in range(M):
                if not np.isnan(sx[n, 0]):
                    p.drawText(QPointF((sx[n, 0] + sx[n, -1]) / 2 + 3, (sy[n, 0] + sy[n, -1]) / 2 - 3), str(int(g["mid"][n])))
        self._draw_overlay(p, W, H, vals, checks)

    def _draw_loads(self, p, g, nsx, nsy):
        """Arrows for the nodal / member loads of the selected CASE (visual aid: the loads themselves are in the analysis)."""
        key = self.result_key or ""
        model = self.project.model
        cid = int(key[5:]) if key.startswith("case:") and key[5:].isdigit() else None
        cases = [model.cases[cid]] if cid in model.cases else ([c for c in model.cases.values() if c.enabled and any(l.kind != "temperature" for l in c.loads) and c.source == "user"] if cid is None else [])
        p.setPen(QPen(QColor(200, 0, 120), 2))
        for c in cases:
            for l in c.loads:
                if l.kind == "nodal" and l.node in g["idx"]:
                    k = g["idx"][l.node]
                    if np.isnan(nsx[k]):
                        continue
                    v = np.array([l.fx, l.fy, l.fz])
                    if np.linalg.norm(v) > 0:
                        d = v / np.linalg.norm(v)
                        tip = g["XYZ"][k] - d * 0.05 * g["size"]
                        tx, ty, _ = self.cam.project(tip, self.width(), self.height())
                        p.drawLine(QPointF(tx[0], ty[0]), QPointF(nsx[k], nsy[k]))
                        p.drawEllipse(QPointF(nsx[k], nsy[k]), 3, 3)
                elif l.kind in ("udl", "point") and l.member in g["midx"]:
                    n = g["midx"][l.member]
                    a, b = g["XYZ"][g["ai"][n]], g["XYZ"][g["aj"][n]]
                    e = np.eye(3)["XYZ".index(l.direction.upper())] if l.coord == "global" else g["axes"][n]["xyz".index(l.direction.lower())]
                    e = e * np.sign(l.direction_factor or -1)
                    for t in ((0.5,) if l.kind == "point" else (0.2, 0.5, 0.8)):
                        base = a + (b - a) * (t if l.kind == "udl" else l.location)
                        bx, by, _ = self.cam.project(base - e * 0.03 * g["size"], self.width(), self.height())
                        ex, ey, _ = self.cam.project(base, self.width(), self.height())
                        p.drawLine(QPointF(bx[0], by[0]), QPointF(ex[0], ey[0]))

    def _draw_reactions(self, p, g, nsx, nsy, W, H):
        res = self._result()
        mx = max((np.linalg.norm(r[:3]) for r in res.reactions.values()), default=1.0) or 1.0
        for nid, r in res.reactions.items():
            k = g["idx"].get(nid)
            if k is None:
                continue
            tip = g["XYZ"][k] + r[:3] / mx * 0.08 * g["size"]
            tx, ty, _ = self.cam.project(tip, W, H)
            p.setPen(QPen(QColor(0, 140, 60), 2))
            p.drawLine(QPointF(nsx[k], nsy[k]), QPointF(tx[0], ty[0]))
            p.setFont(QFont("Arial", 8))
            p.drawText(QPointF(tx[0] + 4, ty[0]), self.project.units.fmt("force", float(np.linalg.norm(r[:3])), 0))

    def _draw_overlay(self, p, W, H, vals, checks):
        m = self.project.model
        p.setPen(QColor(40, 40, 40))
        p.setFont(QFont("Arial", 9))
        res_txt = self.result_key.split(":", 1)[-1] if self.result_key else "no result"
        p.drawText(QPointF(10, 18), f"{m.name} | {m.dimension} | {self.mode} | {res_txt[:70]}")
        if self.project.is_stale() and self.project.case_results:
            p.setPen(QColor(200, 0, 0))
            p.drawText(QPointF(10, 34), "RESULTS ARE STALE - model changed, solve again")
        if self.mode in ("deflected", "contour") and self._result() is not None:
            p.setPen(QColor(40, 40, 40))
            p.drawText(QPointF(10, H - 10), f"displacement magnification x{self._auto * self.defl_factor:,.0f}")
        if self.mode in ("design", "contour"):
            for k in range(100):
                t = k / 99
                col = unity_color(t * 1.2) if self.mode == "design" else contour_color(t)
                p.fillRect(QRectF(W - 28, 40 + (99 - k) * 2.5, 16, 2.6), QColor(*col))
            p.setPen(QColor(40, 40, 40))
            p.drawText(QPointF(W - 90, 48), "unity 1.2" if self.mode == "design" else "max")
            p.drawText(QPointF(W - 70, 292), "0")

    # ---- interaction ---------------------------------------------------------------------------------------------------
    def _do_pick(self, pos):
        if not self.project.has_model or self._last is None:
            return None
        g = self._geometry()
        nsx, nsy, sx, sy = self._last
        return self._pick_impl(pos, g, nsx, nsy, sx[:, 0], sy[:, 0], sx[:, -1], sy[:, -1])

    def _pick_impl(self, pos, g, nsx, nsy, ax, ay, bx, by):
        if self.pick_mode == "node":
            d = np.hypot(nsx - pos.x(), nsy - pos.y())
            d = np.where(np.isnan(d), 1e9, d)
            k = int(np.argmin(d))
            return ("node", int(g["nid"][k])) if d[k] <= 12 else None
        dm = seg_dist(pos.x(), pos.y(), ax, ay, bx, by)
        dm = np.where(np.isnan(dm), 1e9, dm)
        k = int(np.argmin(dm))
        return ("member", int(g["mid"][k])) if dm[k] <= 8 else None

    def mousePressEvent(self, e):
        self._press = (e.position(), e.button(), e.position())
        self.setFocus()

    def mouseMoveEvent(self, e):
        if self._press and e.buttons():
            pos0, btn, last = self._press
            dx, dy = e.position().x() - last.x(), e.position().y() - last.y()
            if btn == Qt.MouseButton.LeftButton and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                self.cam.orbit(dx, dy)
            else:
                self.cam.pan(dx, dy, self.height())
            self._press = (pos0, btn, e.position())
            self.update()
            return
        hit = self._do_pick(e.position())
        if hit and self.project.has_model:
            self.hoverText.emit(self._describe(*hit))

    def _describe(self, kind, i):
        m = self.project.model
        if kind == "node":
            n = m.nodes[i]
            u = self.project.units
            return f"Node {i}  ({u.fmt('length', n.x, 2, False)}, {u.fmt('length', n.y, 2, False)}, {u.fmt('length', n.z, 2, False)}) {u.label('length')}" + ("  [support]" if i in m.supports else "")
        mm = m.members[i]
        c = self.project.checks.get(i)
        u = f"  unity {c.unity:.2f} {c.result}" if c is not None and c.supported else ""
        return f"Member {i} [{mm.group}]  {mm.section}  L = {self.project.units.fmt('length', m.member_length(mm), 2)}{u}"

    def mouseReleaseEvent(self, e):
        if not self._press:
            return
        pos0, btn, _ = self._press
        moved = abs(e.position().x() - pos0.x()) + abs(e.position().y() - pos0.y())
        self._press = None
        if moved > 4 or btn != Qt.MouseButton.LeftButton:
            return
        hit = self._do_pick(e.position())
        ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if not ctrl:
            self.sel_members.clear()
            self.sel_node = None
        if hit:
            if hit[0] == "member":
                self.sel_members.add(hit[1]); self.memberClicked.emit(hit[1])
            else:
                self.sel_node = hit[1]; self.nodeClicked.emit(hit[1])
        self.update()

    def mouseDoubleClickEvent(self, e):
        hit = self._do_pick(e.position())
        if hit:
            (self.memberActivated if hit[0] == "member" else self.nodeActivated).emit(hit[1])

    def wheelEvent(self, e):
        self.cam.zoom(e.angleDelta().y() / 120.0)
        self.update()

    def contextMenuEvent(self, e):
        hit = self._do_pick(QPointF(e.pos()))
        if not hit:
            return
        menu = QMenu(self)
        act = QAction(("Member %d report..." if hit[0] == "member" else "Node %d report...") % hit[1], self)
        act.triggered.connect(lambda: (self.memberActivated if hit[0] == "member" else self.nodeActivated).emit(hit[1]))
        menu.addAction(act)
        menu.exec(e.globalPos())


from . import diagnostics  # noqa: E402
diagnostics.wrap_class(StructuralView)
