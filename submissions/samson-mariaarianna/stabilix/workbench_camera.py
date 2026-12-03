"""Camera views for the bridge workbench (Phase 3.1).

Workbench-side adapter around the protected GeometryViewer: it changes only
the VisPy TurntableCamera's public attributes (azimuth, elevation, fov, up,
center, scale_factor).  Model coordinates are never touched.

Model axes (source metadata + importer conventions, checked against the
extents x 0-503 m, y +/-24.5 m, z 16-134 m):
    X  along the bridge (stated in model_metadata.json)
    Y  transverse        (stated)
    Z  vertical          (inferred by the importer; viewer up = +z)

Turntable angles were measured by projecting +X/+Y/+Z to the screen:
    az   0, el  0  ->  +X right, +Z up, camera looks along +Y   (front elevation)
    az  90, el  0  ->  +Y right, +Z up, camera looks along -X   (transverse side)
    az   0, el 90  ->  +X right, +Y up, camera looks along -Z   (plan)
    az -45, el 35.264 -> true isometric from the (-X, -Y, +Z) octant
A turntable camera has no roll angle, so no view can be rolled or inverted.
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

import numpy as np

ISO_ELEVATION = float(np.degrees(np.arctan(1 / np.sqrt(2))))   # 35.264 deg

VIEWS: Dict[str, dict] = {
    "isometric": {"label": "Isometric", "azimuth": -45.0, "elevation": ISO_ELEVATION,
                  "tip": "Isometric (front-left) from the -X / -Y side, from above (X, Y, Z equally "
                         "foreshortened; Z up)"},
    "front": {"label": "Front", "azimuth": 0.0, "elevation": 0.0,
              "tip": "Front elevation: longitudinal view, looking along +Y "
                     "(X to the right, Z up)"},
    "side": {"label": "Side", "azimuth": 90.0, "elevation": 0.0,
             "tip": "Side view: transverse, looking along -X from the x = 503 m end "
                    "(Y to the right, Z up)"},
    "top": {"label": "Top", "azimuth": 0.0, "elevation": 90.0,
            "tip": "Top (plan) view: looking down -Z (X to the right, Y up)"},
    # Phase 3.1A (view-cube grid).  Same turntable convention, measured the
    # same way: the camera sits at camera_direction(azimuth, elevation).
    "iso_front_right": {"label": "Isometric front-right", "azimuth": 45.0,
                        "elevation": ISO_ELEVATION,
                        "tip": "Isometric from the +X / -Y side, from above (Z up)"},
    "iso_back_left": {"label": "Isometric back-left", "azimuth": -135.0,
                      "elevation": ISO_ELEVATION,
                      "tip": "Isometric from the -X / +Y side, from above (Z up)"},
    "iso_back_right": {"label": "Isometric back-right", "azimuth": 135.0,
                       "elevation": ISO_ELEVATION,
                       "tip": "Isometric from the +X / +Y side, from above (Z up)"},
    "side_opposite": {"label": "Opposite Side", "azimuth": -90.0, "elevation": 0.0,
                      "tip": "Opposite side: transverse, looking along +X from the x = 0 m end "
                             "(Y to the left, Z up)"},
    "bottom": {"label": "Bottom", "azimuth": 0.0, "elevation": -90.0,
               "tip": "Bottom view: looking up +Z from below (X to the right, Y down)"},
}

# 3 x 3 view-cube grid: columns = camera on the -X side / axis views / +X side;
# rows = front isometrics / side-and-plan views / back isometrics.
VIEW_GRID = (("isometric", "top", "iso_front_right"),
             ("side_opposite", "front", "side"),
             ("iso_back_left", "bottom", "iso_back_right"))


def camera_direction(azimuth: float, elevation: float) -> np.ndarray:
    """Unit vector from the model centre toward the camera, in model axes.
    Checked against projected depth for all VIEWS (azimuth 0 = camera on -Y)."""
    a, e = np.radians(azimuth), np.radians(elevation)
    return np.array([np.sin(a) * np.cos(e), -np.cos(a) * np.cos(e), np.sin(e)])

FILL_W, FILL_H = 0.90, 0.86     # share of the canvas the model may occupy


def project(viewer, points) -> np.ndarray:
    """Canvas pixel coordinates (n x 2) of model points with the current camera."""
    p = viewer.lines.get_transform("visual", "canvas").map(np.asarray(points, dtype=float))
    return p[:, :2] / p[:, 3:4]


def camera_state(cam) -> dict:
    return {"azimuth": float(cam.azimuth), "elevation": float(cam.elevation),
            "fov": float(cam.fov), "center": tuple(float(c) for c in cam.center),
            "scale_factor": float(cam.scale_factor)}


def apply_state(cam, state: dict, up: Optional[str] = None) -> None:
    if up is not None:
        cam.up = up
    cam.fov = state["fov"]
    cam.azimuth = state["azimuth"]
    cam.elevation = state["elevation"]
    cam.center = tuple(state["center"])
    cam.scale_factor = state["scale_factor"]


def _homog(viewer, points) -> np.ndarray:
    return viewer.lines.get_transform("visual", "canvas").map(np.asarray(points, dtype=float))


def fit(viewer, points, orientation: dict, start_center, start_scale,
        fill_w: float = FILL_W, fill_h: float = FILL_H) -> Optional[dict]:
    """Camera state that shows every point inside fill_w x fill_h of the
    canvas, centred, for the given orientation (azimuth / elevation / fov / up).
    The camera is restored afterwards; the caller applies the result.

    Zoom is found by bisection (a larger scale_factor always shows the model
    smaller), and the model is re-centred at every trial zoom.  A simple
    ratio update oscillated for the Side view, which looks down the 503 m
    length of the bridge with strong perspective.  Trials that put points
    behind the camera count as "too close".
    Returns None if the canvas is degenerate or no fit lies inside the canvas
    (e.g. transforms not yet updated after a resize)."""
    cam = viewer.view.camera
    w, h = viewer.canvas.size
    if w < 50 or h < 50:
        return None
    pts = np.asarray(points, dtype=float)
    saved, saved_up = camera_state(cam), cam.up
    target = np.array([w / 2, h / 2])
    step = 0.01 * max(float(np.ptp(pts, axis=0).max()), 1.0)

    base = np.asarray(start_center, dtype=float)

    def offset(center, sf):
        """(offset of the bounding-box midpoint from the canvas centre, lo, hi),
        or None if any point is behind the camera."""
        cam.center, cam.scale_factor = tuple(center), sf
        p = _homog(viewer, pts)
        if np.any(p[:, 3] <= 1e-9):
            return None
        px = p[:, :2] / p[:, 3:4]
        lo, hi = px.min(0), px.max(0)
        return (lo + hi) / 2 - target, lo, hi

    def measure(sf):
        """Centre the model at this zoom with Newton steps on the actual
        bounding-box offset (captures perspective parallax), always starting
        from the same base centre; return (ratio, centre).  Points behind the
        camera or unsettled centring count as "too close"."""
        center = base.copy()
        for _ in range(10):
            res = offset(center, sf)
            if res is None:
                return np.inf, center
            off, lo, hi = res
            if np.all(np.abs(off) < 0.25):
                break
            jac = np.empty((2, 3))
            for k in range(3):
                rk = offset(center + np.eye(3)[k] * step, sf)
                if rk is None:
                    return np.inf, center
                jac[:, k] = (rk[0] - off) / step
            center = center - np.linalg.pinv(jac) @ off
        else:
            res = offset(center, sf)
            if res is None or np.any(np.abs(res[0]) > 1.0):
                return np.inf, center
            off, lo, hi = res
        ratio = max((hi[0] - lo[0]) / (w * fill_w), (hi[1] - lo[1]) / (h * fill_h))
        return ratio, center

    try:
        cam.up = orientation["up"]
        cam.fov = orientation["fov"]
        cam.azimuth = orientation["azimuth"]
        cam.elevation = orientation["elevation"]
        sf = float(start_scale)
        r, center = measure(sf)
        lo_sf = hi_sf = sf                                  # bracket: lo too big, hi fits
        for _ in range(40):
            if r > 1:
                lo_sf, hi_sf = hi_sf, hi_sf * 2
                r, center = measure(hi_sf)
            else:
                break
        if r > 1:
            return None
        if lo_sf == hi_sf:                                  # started inside: find a too-big zoom
            for _ in range(40):
                lo_sf = lo_sf / 2
                r_lo, c_lo = measure(lo_sf)
                if r_lo > 1:
                    break
                hi_sf, center = lo_sf, c_lo
        best = (hi_sf, center)
        for _ in range(30):                                 # bisection in log space
            mid = float(np.sqrt(lo_sf * hi_sf))
            r, c = measure(mid)
            if r > 1:
                lo_sf = mid
            else:
                hi_sf, best = mid, (mid, c)
                if r > 0.995:
                    break
        sf, center = best
        r, center = measure(sf)
        cam.center, cam.scale_factor = tuple(center), sf
        px = project(viewer, pts)
        ok = (r <= 1.0005 and np.all(np.isfinite(px)) and px.min() >= 0
              and np.all(px.max(0) <= (w, h)))
        result = camera_state(cam) if ok else None
    finally:
        apply_state(cam, saved, saved_up)
    return result


def screen_axes(viewer, origin, length: float) -> Dict[str, Tuple[float, float]]:
    """Screen direction (dx, dy; dy > 0 is down) of +X, +Y, +Z at origin."""
    o = np.asarray(origin, dtype=float)
    px = project(viewer, np.vstack([o, o + np.eye(3) * length]))
    d = px[1:] - px[0]
    return {ax: (float(d[i, 0]), float(d[i, 1])) for i, ax in enumerate("XYZ")}


def view_name_for(cam, tol: float = 1e-6) -> Optional[str]:
    """Name of the standard view the camera currently matches, if any."""
    for name, v in VIEWS.items():
        if abs(cam.azimuth - v["azimuth"]) < tol and abs(cam.elevation - v["elevation"]) < tol:
            return name
    return None
