"""Solid viewport geometry derived from the analytical bridge model."""
from functools import lru_cache
from math import isfinite, sqrt
from pathlib import Path

import numpy as np

from analysis.frame3d_adapter import _load_solver


@lru_cache(maxsize=1)
def solver_axes():
    return _load_solver().member_axes


@lru_cache(maxsize=1)
def catalog():
    from openpyxl import load_workbook

    path = Path(__file__).resolve().parents[1] / "member_sizes" / "aisc-shapes-database-v160-2.xlsx"
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = book["Database v16.0"].values
        headers = next(rows)
        return {str(row[label]).upper().replace(" ", ""): dict(zip(headers[:84], row[:84]))
                for row in rows if row[0] for label in (1, 2) if row[label]}
    finally:
        book.close()


def section_rectangles(section):
    """Return local y/z center, width and depth for each solid component in metres."""
    shape = catalog().get(section.name.upper().replace(" ", ""))
    if shape:
        def dim(key):
            value = shape.get(key)
            return value * .0254 if isinstance(value, (float, int)) else 0.

        kind = shape["Type"]
        outer, inner = dim("OD"), dim("ID")
        if kind in ("HSS", "PIPE") and outer > 0:
            if not 0 < inner < outer:
                inner = outer - 2 * (dim("tdes") or dim("t"))
            if 0 < inner < outer:
                return [(outer / 2, inner / 2)], "AISC circular hollow profile"
        d, b, tw, tf = (dim(key) for key in ("d", "bf", "tw", "tf"))
        if kind in ("W", "M", "S", "HP", "C", "MC") and b >= tw > 0 and d > 2 * tf > 0:
            web = 0. if kind in ("W", "M", "S", "HP") else tw / 2 - dim("x")
            flange = 0. if kind in ("W", "M", "S", "HP") else b / 2 - dim("x")
            # The analytical catalog stores the strong inertia about local z.
            description = ("AISC catalog profile (fillets and flange taper omitted)" if kind in ("S", "C", "MC")
                           else "AISC catalog profile (fillets omitted)")
            return [((d-tf)/2, flange, tf, b), (-(d-tf)/2, flange, tf, b),
                    (0., web, d-2*tf, tw)], description
        box_b, box_d, t = dim("B"), dim("Ht"), dim("tdes")
        if kind == "HSS" and box_b > 2*t > 0 and box_d > 2*t:
            return [((box_d-t)/2, 0., t, box_b), (-(box_d-t)/2, 0., t, box_b),
                    (0., (box_b-t)/2, box_d-2*t, t), (0., -(box_b-t)/2, box_d-2*t, t)], "AISC hollow profile (square corners)"
        if kind == "L":
            b, d, t = dim("b"), dim("d"), dim("t")
            if b > t > 0 and d > t:
                yc, zc = dim("x"), dim("y")
                return [(t/2-zc, b/2-yc, t, b), ((d+t)/2-zc, t/2-yc, d-t, t)], "AISC angle profile (fillets omitted)"
        if kind in ("WT", "MT", "ST") and b >= tw > 0 and d > tf > 0:
            centroid = dim("y")
            if 0 < centroid < d:
                return [(centroid-tf/2, 0., tf, b), (centroid-(d+tf)/2, 0., d-tf, tw)], "AISC tee profile (fillets omitted)"
    if not isfinite(section.A) or section.A <= 0:
        return [], "Profile unavailable"
    ratio = sqrt(section.Iy / section.Iz) if min(section.Iy, section.Iz) > 0 else 1.
    depth = sqrt(section.A * ratio)
    return [(0., 0., section.A / depth, depth)], "Profile dimensions unavailable — simplified solid based on modeled area and inertia ratio"


BOX_FACES = np.array([[0,2,1],[0,3,2],[4,5,6],[4,6,7],[0,1,5],[0,5,4],
                      [1,2,6],[1,6,5],[2,3,7],[2,7,6],[3,0,4],[3,4,7]])


def member_mesh(model, member, profile):
    return generate_steel_member(model.nodes[member.node_i].coords(), model.nodes[member.node_j].coords(), profile, member.beta)


@lru_cache(maxsize=512)
def local_shell(profile):
    """Extrude a rectangular union over a unit length with welded boundary faces."""
    rectangles = [tuple(round(value, 12) for value in (y-w/2,y+w/2,z-h/2,z+h/2))
                  for y,z,w,h in profile]
    ys = sorted({v for a,b,_,_ in rectangles for v in (a,b)})
    zs = sorted({v for _,_,a,b in rectangles for v in (a,b)})
    cells = {(i,j) for i,(y0,y1) in enumerate(zip(ys,ys[1:])) for j,(z0,z1) in enumerate(zip(zs,zs[1:]))
             if any(a<=y0 and y1<=b and c<=z0 and z1<=d for a,b,c,d in rectangles)}
    vertices, faces, indices = [], [], {}
    for i,j in sorted(cells):
        y0,y1 = ys[i:i+2]
        z0,z1 = zs[j:j+2]
        corners = [(x,y,z) for x in (0.,1.) for y,z in ((y0,z0),(y1,z0),(y1,z1),(y0,z1))]
        sides = [(i,j-1),(i+1,j),(i,j+1),(i-1,j)]
        triangles = list(BOX_FACES[:4])
        for side, neighbor in enumerate(sides):
            if neighbor not in cells:
                triangles.extend(BOX_FACES[4+2*side:6+2*side])
        for face in triangles:
            row = []
            for k in face:
                point = corners[k]
                if point not in indices:
                    indices[point] = len(vertices)
                    vertices.append(point)
                row.append(indices[point])
            faces.append(row)
    return np.asarray(vertices).reshape(-1,3), np.asarray(faces,dtype=int).reshape(-1,3)


def generate_steel_member(start, end, profile, beta=0.):
    """Transform a section's watertight shell using the solver's rotation and span."""
    profile = tuple(tuple(part) for part in profile)
    start = np.asarray(start)
    length, axes = solver_axes()(tuple(start), end, beta)
    for part in profile:
        if len(part) == 2:
            outer, inner = part
            faces = []
            n = 32
            theta = np.arange(n) * 2 * np.pi / n
            circle = np.column_stack((np.cos(theta), np.sin(theta)))
            points = np.concatenate([np.column_stack((np.full(n, x), radius * circle))
                                     for x in (0., length) for radius in (outer, inner)])
            for a in range(n):
                b = (a + 1) % n
                faces.extend(((a,b,2*n+b),(a,2*n+b,2*n+a),
                              (n+a,3*n+b,n+b),(n+a,3*n+a,3*n+b),
                              (a,n+b,b),(a,n+a,n+b),
                              (2*n+a,2*n+b,3*n+b),(2*n+a,3*n+b,3*n+a)))
            return start + points @ axes, np.asarray(faces, dtype=int)
    points, faces = local_shell(tuple(profile))
    return start + (points * (length,1.,1.)) @ axes, faces

