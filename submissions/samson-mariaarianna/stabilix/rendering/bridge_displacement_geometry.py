"""Displacement display geometry derived from the solved global translation DOFs."""
import numpy as np


def translations(result):
    vector = np.asarray(result.U)
    return {nid: vector[6*index:6*index+3].copy() for nid,index in result.index.items()
            if vector.ndim == 1 and 6*index+3 <= len(vector)
            and np.all(np.isfinite(vector[6*index:6*index+3]))}


def joint_motion(result, key):
    """Return solved global translations, their magnitude and any global rotations."""
    start = 6*result.index[key]
    row = np.asarray(result.U)[start:start+6]
    angular = row[3:6] if len(row) == 6 and np.all(np.isfinite(row[3:6])) else None
    return row[:3], float(np.linalg.norm(row[:3])), angular


def member_motion(result, member, vectors):
    """Project solved joint translations into the element frame without interpolating."""
    a,b = (vectors[member[end]] for end in ("ni", "nj"))
    axes = np.asarray(member["R"])
    local = np.asarray((axes@a, axes@b))
    rotations = [joint_motion(result, member[end])[2] for end in ("ni", "nj")]
    return local, local[1]-local[0], [axes@angle if angle is not None else None for angle in rotations]


def deform_solid(vertices, a, b, da, db):
    """Move the two ends and transport the unchanged section to the new member chord."""
    a,b,da,db = map(np.asarray, (a,b,da,db))
    chord = b-a
    length = np.linalg.norm(chord)
    deformed = chord+db-da
    new_length = np.linalg.norm(deformed)
    if min(length,new_length) <= 1e-10:
        return None
    old,new = chord/length,deformed/new_length
    axis = np.cross(old,new)
    cosine = np.clip(old@new, -1, 1)
    relative = vertices-a
    s = relative@old
    section = relative - s[:,None]*old
    if cosine < -1+1e-10:
        axis = np.cross(old, np.eye(3)[np.argmin(np.abs(old))])
        axis /= np.linalg.norm(axis)
        section = 2*(section@axis)[:,None]*axis-section
    else:
        section = section + np.cross(axis,section) + np.cross(axis,np.cross(axis,section))/(1+cosine)
    return a+da+s[:,None]/length*deformed+section


def references(model, vectors):
    """Select actual bridge joints; multiple sections may share an elevation."""
    xyz = {key: node.coords() for key,node in model.nodes.items() if key in vectors}
    members = model.members.values()
    supports = [key for key in model.supports if key in xyz and any(model.supports[key])]
    deck = {nid for m in members if m.group.upper() in ("DECK_CHORD","FLOOR_BEAM")
            for nid in (m.node_i,m.node_j) if nid in xyz}
    arch = {nid for m in members if m.group.upper() == "ARCH_CHORD"
            for nid in (m.node_i,m.node_j) if nid in xyz}
    refs = []
    if supports:
        refs.append(("Support", min(supports,key=lambda n:(xyz[n][2],n))))
    if deck:
        center = np.mean([xyz[n] for n in deck],axis=0)
        refs.append(("Deck", min(deck,key=lambda n:(np.linalg.norm(np.asarray(xyz[n])-center),n))))
    if arch:
        refs.extend((("Arch springing", min(arch,key=lambda n:(xyz[n][2],n))),
                     ("Arch crown", min(arch,key=lambda n:(-xyz[n][2],n)))))
    return refs


def arrow(a, b, scene_span):
    delta = b-a
    length = np.linalg.norm(delta)
    if length <= 1e-12:
        return []
    unit = delta/length
    axis = np.eye(3)[np.argmin(np.abs(unit))]
    side = np.cross(unit,axis)
    side /= np.linalg.norm(side)
    head = min(.32*length,.018*scene_span)
    base = b-head*unit
    return [a,b,b,base+head*.45*side,b,base-head*.45*side]


def relative_movement(xyz, vectors, first, second):
    """Compare actual motion ordered by elevation, with a ratio only for nonzero rise."""
    lower, upper = sorted((first,second),key=lambda key:xyz[key][2])
    delta = vectors[upper] - vectors[lower]
    rise = float(xyz[upper][2] - xyz[lower][2])
    return lower, upper, delta, rise, delta[:2]/rise if rise > 0 else None

def moment_arrow(origin,vector,length):
    """Right-hand-rule curved arrow about the supplied signed moment axis."""
    n = np.asarray(vector,dtype=float)
    mag = np.linalg.norm(n)
    if mag<=0 or length<=0:
        return []
    n /= mag
    u = np.cross(n,np.eye(3)[np.argmin(abs(n))])
    u /= np.linalg.norm(u)
    v = np.cross(n,u)
    angles = np.linspace(0,1.55*np.pi,17)
    radius = length*.4
    points = origin + radius*(np.cos(angles)[:,None]*u+np.sin(angles)[:,None]*v)
    tangent = -np.sin(angles[-1])*u+np.cos(angles[-1])*v
    wing = np.cross(n,tangent)*radius*.22
    head,base = points[-1],points[-1]-tangent*radius*.45
    return [*np.stack((points[:-1],points[1:]),axis=1).reshape(-1,3),head,base+wing,head,base-wing]
