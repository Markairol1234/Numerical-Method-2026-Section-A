"""Screen-space hit tests for analytical centerlines and solid member faces."""
import numpy as np

from rendering.orientation_cube import orientations


def project(transform,points):
    q = np.asarray(transform.map(points))
    return q[:,:2]/q[:,3,None]


def find_node(view,positions,point,threshold=8):
    if not positions:
        return None
    keys = list(positions)
    screen = project(view.scene.transform,np.asarray(list(positions.values())))
    distances = np.linalg.norm(screen-point,axis=1)
    distances = np.where(np.isfinite(distances),distances,np.inf)
    best = int(np.argmin(distances))
    return keys[best] if distances[best]<=threshold else None


def find_member(view,members,positions,point,solids=None):
    candidates = [m for m in members if m.node_i in positions and m.node_j in positions]
    if not candidates:
        return None
    transform = view.scene.transform
    if solids:
        world,owners = [],[]
        for member in candidates:
            mesh = solids.get(member.id)
            if mesh is not None:
                vertices,faces = mesh
                world.append(vertices[faces])
                owners.extend([member.id]*len(faces))
        if world:
            triangles = np.concatenate(world)
            pixels = project(transform,triangles.reshape(-1,3)).reshape(-1,3,2)
            a,b,c = pixels.transpose(1,0,2)
            u,v,w = b-a,c-a,point-a
            det = u[:,0]*v[:,1]-u[:,1]*v[:,0]
            nondegenerate = np.abs(det)>1e-9
            det = np.where(nondegenerate,det,1.)
            first = (w[:,0]*v[:,1]-w[:,1]*v[:,0])/det
            second = (u[:,0]*w[:,1]-u[:,1]*w[:,0])/det
            hits = np.flatnonzero(nondegenerate & (first>=0) & (second>=0) & (first+second<=1))
            if len(hits):
                _,eye = orientations(view.camera)
                hit = triangles[hits]
                xyz = hit[:,0]+first[hits,None]*(hit[:,1]-hit[:,0])+second[hits,None]*(hit[:,2]-hit[:,0])
                return owners[hits[np.argmax(xyz@eye)]]
    ends = np.asarray([positions[n] for m in candidates for n in (m.node_i,m.node_j)])
    line = project(transform,ends).reshape(-1,2,2)
    start,end = line.transpose(1,0,2)
    direction = end-start
    fraction = np.clip(np.sum((point-start)*direction,axis=1)/np.maximum(np.sum(direction**2,axis=1),1e-9),0,1)
    distances = np.linalg.norm(start+fraction[:,None]*direction-point,axis=1)
    distances = np.where(np.isfinite(distances),distances,np.inf)
    best = int(np.argmin(distances))
    return candidates[best].id if distances[best]<=(5 if solids else 9) else None
