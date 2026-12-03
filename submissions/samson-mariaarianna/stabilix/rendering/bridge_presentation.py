"""Presentation-only deck surfaces aligned to the modeled floor system."""
from csv import DictReader

import numpy as np
from vispy.visuals.filters import Filter

from rendering.solid_bridge_geometry import BOX_FACES


def reference_outlines(path):
    """Read the reference's visual lines without creating solver entities."""
    if not path.is_file():
        return np.empty((0, 3))
    points = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = DictReader(stream)
        for row in rows:
            if row.get("status") != "VISUAL_ONLY_NOT_FEM":
                continue
            ends = [[float(row[f"{axis}{end}_m"]) for axis in "xyz"] for end in (1, 2)]
            if not np.isfinite(ends).all():
                raise ValueError(f"Nonfinite architectural outline at visual_context.csv line {rows.line_num}.")
            points.extend(ends)
    return np.asarray(points).reshape(-1, 3)


def steel_surface_grain(visual):
    """Apply subtle world-space variations to the lit steel color."""
    grain = Filter(
        vcode="""
            varying vec3 v_steel_position;
            void steel_position() { v_steel_position = $position; }
        """,
        fcode="""
            varying vec3 v_steel_position;
            void steel_grain() {
                vec3 p = v_steel_position;
                float grain = sin(dot(p, vec3(22.3, 41.7, 35.9))) *
                              sin(dot(p, vec3(-32.9, 9.1, 20.7)));
                float tone = sin(dot(p, vec3(0.9, -1.1, 1.5)));
                gl_FragColor.rgb *= 1.0 + 0.020 * grain + 0.021 * tone;
            }
        """, fpos=10,
    )
    grain.vshader["position"] = visual._vertices
    visual.attach(grain)


def deck_panels(model, solids, *, anchors=None):
    """Use adjacent transverse floor-beam stations linked by deck chord members."""
    beams = [m for m in model.members.values() if m.group.upper() == "FLOOR_BEAM" and m.id in solids]
    if not beams:
        return []
    positions = {key: np.asarray(node.coords()) for key, node in model.nodes.items()}
    rows = {}
    for beam in beams:
        a, b = (positions[key] for key in (beam.node_i, beam.node_j))
        if not np.isclose(a[0], b[0], atol=.001, rtol=0):
            continue
        key = (round(float(a[0]), 3), round(float((a[2]+b[2])/2), 3))
        row = rows.setdefault(key, [set(), [], []])
        row[0].update((beam.node_i, beam.node_j))
        row[1].extend((a[1], b[1]))
        z = solids[beam.id][0][:,2]
        row[2].append((z.min(), z.max()))
    node_row = {node: key for key, (nodes, _, _) in rows.items() for node in nodes}
    links = set()
    for m in model.members.values():
        if m.group.upper() == "DECK_CHORD" and m.node_i in node_row and m.node_j in node_row:
            a, b = sorted((node_row[m.node_i], node_row[m.node_j]))
            if b[0] > a[0]:
                links.add((a, b))
    panels = []
    for a, b in sorted(links):
        corners = []
        heights = []
        for key in (a,b):
            nodes, widths, levels = rows[key]
            top = max(level[1] for level in levels)
            heights.append(max(top - level[0] for level in levels))
            corner = (key[0], min(widths), max(widths), top)
            corners.append(corner)
            if anchors is not None:
                anchors[corner] = sorted(nodes, key=lambda node: (positions[node][1], node))
        panels.append((*corners, min(heights)*.26))
    return panels


def deck_warp(anchors, positions, displaced):
    """Interpolate the displayed floor-beam translations across each deck bay."""
    stations = {}
    for row, nodes in anchors.items():
        offsets = {}
        for node in nodes:
            origin = np.asarray(positions[node])
            offsets.setdefault(origin[1], []).append(np.asarray(displaced.get(node, origin)) - origin)
        stations[row] = (sorted(offsets), np.asarray([np.mean(offsets[y], axis=0) for y in sorted(offsets)]))

    def warp(a, b, vertices):
        points = np.asarray(vertices, dtype=float).reshape(-1, 3)
        u = np.clip((points[:, 0] - a[0]) / (b[0] - a[0]), 0, 1)
        low = a[1] + u * (b[1] - a[1])
        high = a[2] + u * (b[2] - a[2])
        t = np.divide(points[:, 1] - low, high - low, out=np.zeros_like(u), where=high != low)
        offsets = []
        for row in (a, b):
            ys, translations = stations[row]
            y = row[1] + t * (row[2] - row[1])
            offsets.append(np.column_stack([np.interp(y, ys, component) for component in translations.T]))
        return points + (1 - u[:, None]) * offsets[0] + u[:, None] * offsets[1]

    return warp


def deck_mesh(panels, *, warp=None):
    rng = np.random.default_rng(720)
    vertices, faces, colors = [], [], []
    for a,b,depth in panels:
        first_vertex = len(vertices)
        x0,y0,y1,z0 = a
        x1,y2,y3,z1 = b
        base = len(vertices)
        vertices.extend(((x0,y0,z0),(x1,y2,z1),(x1,y3,z1),(x0,y1,z0),
                         (x0,y0,z0+depth),(x1,y2,z1+depth),(x1,y3,z1+depth),(x0,y1,z0+depth)))
        # Tessellate the top independently for fine roadway color variation.
        faces.extend(BOX_FACES[[0,1,4,5,6,7,8,9,10,11]]+base)
        colors.extend([(0.34,0.35,0.35,1.)]*10)
        for i in range(5):
            for j in range(24):
                base = len(vertices)
                for u,v in ((i/5,j/24),((i+1)/5,j/24),((i+1)/5,(j+1)/24),(i/5,(j+1)/24)):
                    low, high = y0+(y2-y0)*u,y1+(y3-y1)*u
                    vertices.append((x0+(x1-x0)*u,low+(high-low)*v,z0+(z1-z0)*u+depth))
                shade = rng.uniform(.33,.349)
                faces.extend(((base,base+1,base+2),(base,base+2,base+3)))
                colors.extend([(shade,shade+.006,shade+.009,1.)]*2)
        if warp is not None:
            vertices[first_vertex:] = warp(a, b, vertices[first_vertex:])
    return np.asarray(vertices), np.asarray(faces,dtype=int), np.asarray(colors)


def deck_shadow_segments(panels, members, positions):
    """Project member centerlines along the key light and clip them to each deck bay."""
    if not panels or not members:
        return np.empty((0, 3))
    lines = np.asarray([(positions[m.node_i], positions[m.node_j]) for m in members])
    direction = np.array((-.45, .32, -.83))
    shadows = []
    for a, b, thickness in panels:
        x0, y0, y1, z0 = a
        x1, y2, y3, z1 = b
        dx = x1 - x0
        rise = (z1-z0) / dx
        denominator = rise*direction[0]-direction[2]
        if abs(denominator) < 1e-9:
            continue
        z = z0 + thickness + (lines[:,:,0]-x0)*rise
        height = lines[:,:,2] - z
        projected = lines + height[:,:,None] / denominator * direction
        x, y = projected[:,:,0], projected[:,:,1]
        u = (x-x0) / dx
        bounds = (x-x0, x1-x, y-y0-(y2-y0)*u, y1+(y3-y1)*u-y, height)
        low = np.zeros(len(lines))
        high = np.ones(len(lines))
        for bound in bounds:
            first, last = bound.T
            crossing = np.divide(-first, last-first, out=np.zeros_like(first), where=first!=last)
            low = np.where(first < 0, np.maximum(low, np.where(last >= 0, crossing, 2)), low)
            high = np.where(last < 0, np.minimum(high, crossing), high)
        valid = high > low
        p, q = projected[valid,0], projected[valid,1]
        clipped = p[:,None] + np.column_stack((low[valid],high[valid]))[:,:,None] * (q-p)[:,None]
        clipped[:,:,2] = z0 + thickness + (clipped[:,:,0]-x0)*rise + .008
        shadows.extend(clipped.reshape(-1,3))
    return np.asarray(shadows).reshape(-1,3)

def pylon_envelopes(points):
    """Recover closed rectangular envelopes only where all twelve reference edges exist."""
    edges = {tuple(sorted((tuple(a),tuple(b)))) for a,b in np.asarray(points).reshape(-1,2,3)}
    upright = {}
    for a,b in edges:
        if a[:2] == b[:2] and a[2] < b[2]:
            upright.setdefault((a[2],b[2]),set()).add(a[:2])
    vertices,faces = [],[]
    for (low,high), corners in sorted(upright.items()):
        for x,y in sorted(corners):
            xs = sorted(xx for xx,yy in corners if xx>x and yy==y)
            ys = sorted(yy for xx,yy in corners if xx==x and yy>y)
            for xx in xs:
                for yy in ys:
                    ring = [(x,y),(xx,y),(xx,yy),(x,yy)]
                    if (xx,yy) not in corners:
                        continue
                    v = [(*p,z) for z in (low,high) for p in ring]
                    if all(tuple(sorted((v[i],v[j]))) in edges
                           for i,j in ((0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4))):
                        faces.extend(BOX_FACES+len(vertices))
                        vertices.extend(v)
    return np.asarray(vertices).reshape(-1,3),np.asarray(faces,dtype=int).reshape(-1,3)


def deck_details(panels, *, warp=None):
    """Construct teaching-only surface strips and railings on each existing deck bay."""
    rails, paint, walk = [],[],[]
    for a,b,depth in panels:
        starts = (len(rails), len(paint), len(walk))
        def point(row,t,offset=0):
            x,left,right,z = row
            return np.array((x,left+(right-left)*t,z+depth+offset))
        for low,high in ((.01,.08),(.92,.99)):
            walk.extend((point(a,low,.035),point(b,low,.035),point(b,high,.035),point(a,high,.035)))
        for side in (.015,.985):
            for height in (.58,1.12):
                rails.extend((point(a,side,height),point(b,side,height)))
            sections = max(1,int(np.linalg.norm(point(b,side)-point(a,side))/2.5))
            for ratio in np.linspace(0,1,sections,endpoint=False):
                pos = (1-ratio)*point(a,side)+ratio*point(b,side)
                rails.extend((pos,pos+(0,0,1.12)))
        for center in (.35,.5,.65):
            points = [point(row,t,.045) for row,t in ((a,center-.0015),(b,center-.0015),
                                                       (b,center+.0015),(a,center+.0015))]
            paint.extend(points)
        if warp is not None:
            for vertices, start in zip((rails, paint, walk), starts):
                vertices[start:] = warp(a, b, vertices[start:])
    def surfaces(vertices):
        return (np.asarray(vertices).reshape(-1,3),
                (np.arange(0,len(vertices),4)[:,None,None]+np.array(((0,1,2),(0,2,3)))).reshape(-1,3))
    return np.asarray(rails).reshape(-1,3),surfaces(paint),surfaces(walk)
