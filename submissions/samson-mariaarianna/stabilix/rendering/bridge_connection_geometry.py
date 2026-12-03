"""Display-only connection and bearing symbols at analytical coordinates."""
import numpy as np
from vispy.geometry import create_sphere

from rendering.solid_bridge_geometry import BOX_FACES

ROTATION = (3,4,5)


def connection_kind(model, mid, nid):
    member = model.members[mid]
    end = "i" if member.node_i==nid else "j"
    flags = member.effective_releases(end)
    if member.behavior=="tension_only" or all(flags[i] for i in ROTATION):
        return "Pin"
    return "Partial release" if any(flags) else "Continuous"


def bearing_kind(flags):
    if any(flags[3:]):
        return "Rotationally restrained support"
    x,y,z = map(bool,flags[:3])
    if x and y and z:
        return "Pinned / translation-fixed"
    if z and x != y:
        return "Guided · free "+("Y" if x else "X")
    if z and not(x or y):
        return "Expansion · free X and Y"
    return "Custom restraint"


def coordinates(model,nid):
    return np.asarray(model.nodes[nid].coords(),dtype=float)


def joint_mesh(model, ids, size, solid_meshes, connected, *, displayed=None):
    sphere = create_sphere(8,12,radius=1.)
    vertices = sphere.get_vertices()
    faces = sphere.get_faces()
    points, triangles = [],[]
    for nid in ids:
        world = coordinates(model,nid)
        radii = []
        for mid in connected.get(nid,()):
            solid = solid_meshes.get(mid)
            if solid is not None:
                member = model.members[mid]
                other = member.node_j if member.node_i==nid else member.node_i
                delta = coordinates(model,other)-world
                length = np.linalg.norm(delta)
                if length:
                    axis = delta/length
                    relative = solid[0]-world
                    normal = relative-(relative@axis)[:,None]*axis
                    radii.append(np.max(np.linalg.norm(normal,axis=1)))
        radius = np.clip(max(radii,default=.25)*1.12,.08,1.75)*size
        triangles.extend(faces+len(points))
        origin = displayed.get(nid,world) if displayed else world
        points.extend(vertices*radius+origin)
    return np.asarray(points).reshape(-1,3),np.asarray(triangles,dtype=int).reshape(-1,3)


def bearing_mesh(model,nids):
    vertices,faces,colors = [],[],[]

    def block(center,dimensions,color):
        corners = np.array([(x,y,z) for z in (-.5,.5) for x,y in ((-.5,-.5),(.5,-.5),(.5,.5),(-.5,.5))])
        faces.extend(BOX_FACES+len(vertices))
        vertices.extend(center+corners*np.asarray(dimensions))
        colors.extend([(*color,1.)]*len(BOX_FACES))

    coords = np.asarray([n.coords() for n in model.nodes.values()])
    size = np.clip(np.linalg.norm(np.ptp(coords,axis=0))*.012,.3,5.5) if len(coords) else .3
    for nid in nids:
        origin = coordinates(model,nid)
        kind = bearing_kind(model.supports[nid])
        color = ((.31,.39,.48) if kind.startswith("Pinned") else
                 (.30,.54,.56) if kind.startswith("Guided") else
                 (.67,.48,.32) if kind.startswith("Expansion") else (.44,.42,.47))
        if not model.supports[nid][2]:
            block(origin,(size*.46,size*.46,size*.46),color)
            continue
        block(origin+(0,0,-size*.53),(size,size*.85,size*.24),(.53,.54,.55))
        block(origin+(0,0,-size*.29),(size*.57,size*.56,size*.25),color)
        block(origin+(0,0,-size*.075),(size*.77,size*.70,size*.15),(.39,.41,.42))
        if kind.startswith("Guided"):
            along_x = kind.endswith("X")
            for side in (-1,1):
                offset = (0,side*.33,-.28) if along_x else (side*.34,0,-.28)
                dims = (.78,.10,.24) if along_x else (.10,.74,.24)
                block(origin+size*np.asarray(offset),size*np.asarray(dims),color)
    return np.asarray(vertices).reshape(-1,3),np.asarray(faces,dtype=int).reshape(-1,3),np.asarray(colors).reshape(-1,4)
