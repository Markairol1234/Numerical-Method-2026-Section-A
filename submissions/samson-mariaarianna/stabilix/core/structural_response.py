"""Independent static-result audits in solver SI units."""
from dataclasses import dataclass

import numpy as np

from core.dashboard_load_analysis import member_force_profile


ABS = 1e-4  # N / N·m, component-wise floor for roundoff
REL = 1e-7


@dataclass(frozen=True)
class Action:
    label: str
    where: np.ndarray
    force: np.ndarray
    moment: np.ndarray

    def wrench(self, origin):
        return np.r_[self.force, self.moment + np.cross(self.where-origin, self.force)]


def sum_wrenches(actions, origin):
    rows = np.asarray([a.wrench(origin) for a in actions]).reshape(-1,6)
    return rows.sum(axis=0), np.abs(rows).sum(axis=0)


def level_chord(coords, result, joints):
    """Measure the rotation of the widest horizontal pair, using solved joint DOFs."""
    if len(joints) < 2:
        return None
    points = np.array([coords[n][:2] for n in joints])
    separation = np.linalg.norm(points[:,None]-points[None,:],axis=2)
    i,j = np.unravel_index(np.argmax(separation),separation.shape)
    if separation[i,j] <= 1e-9:
        return None
    ni,nj = joints[i],joints[j]
    u,v = (result.U[6*result.index[n]:6*result.index[n]+2] for n in (ni,nj))
    chord = points[j]-points[i]
    other = chord + v-u
    if np.linalg.norm(other) <= 1e-9:
        return None
    angle = np.arctan2(chord[0]*other[1]-chord[1]*other[0],chord@other)
    return ni,nj,u,v,separation[i,j],angle


class StructuralResponse:
    def __init__(self, model, result):
        if (not result.ok or result.revision != model.revision or result.fixed is None
                or result.reactions is None or result.U is None):
            raise ValueError("A current static solver result and its load snapshot are required.")
        self.model, self.result = model, result
        self.coords = {k: np.asarray(n.coords(),dtype=float) for k,n in model.nodes.items()}
        self.members = {m["id"]:m for m in result.members}
        self.applied, self.supports, self.uniform = [], [], []
        self.notes = []
        self.reactions = {}
        self.restraints = {}
        for nid, values in model.nodal_loads.items():
            vec = np.asarray(values)
            self.applied.append(Action(f"Joint {nid}",self.coords[nid],vec[:3],vec[3:]))
        for nid,index in result.index.items():
            r = result.reactions[6*index:6*index+6]
            fixed = np.asarray(result.fixed[6*index:6*index+6],dtype=bool)
            expected = np.asarray(model.supports.get(nid,(False,)*6),dtype=bool)
            if not np.array_equal(fixed,expected):
                self.notes.append(f"Node {nid} solver restraints differ from the snapshot.")
            if np.any(np.abs(r[~fixed]) > ABS):
                self.notes.append(f"Node {nid} has a reaction at an unrestrained DOF.")
            if np.any(fixed):
                vec = np.where(fixed,r,0.)
                self.reactions[nid], self.restraints[nid] = vec, fixed
                self.supports.append(Action(f"Support {nid}",self.coords[nid],vec[:3],vec[3:]))
        for mid, fx, fy, fz, system in model.uniform_loads:
            m = self.members[mid]
            a,b = (self.coords[m[k]] for k in ("ni","nj"))
            force = self.global_load(m,(fx,fy,fz),system) * np.linalg.norm(b-a)
            self.uniform.append((mid,a,b,force))
        for mid,x,fx,fy,fz,system in model.point_loads:
            m = self.members[mid]
            a,b = (self.coords[m[k]] for k in ("ni","nj"))
            where = a + x*(b-a)/np.linalg.norm(b-a)
            self.applied.append(Action(f"Member {mid} point",where,
                                       self.global_load(m,(fx,fy,fz),system),np.zeros(3)))
        if getattr(model,"area_loads",None):
            self.notes.append("Unconverted area loads are outside this audit.")
        if getattr(model,"thermal_strains",None):
            self.notes.append("Thermal strain is initial deformation. Its restraint actions are included through solved reactions and member forces.")
        self.transforms, self.joint_residual, self.joint_limit = self.audit_members()

    def independent_axes(self, member):
        actual = self.model.members[member["id"]]
        a,b = (self.coords[n] for n in (actual.node_i,actual.node_j))
        x = (b-a)/np.linalg.norm(b-a)
        up = (0,0,1) if np.linalg.norm(np.cross((0,0,1),x)) >= 1e-3 else (1,0,0)
        y = np.cross(up,x)
        y /= np.linalg.norm(y)
        z = np.cross(x,y)
        c,s = np.cos(np.deg2rad(actual.beta)),np.sin(np.deg2rad(actual.beta))
        return np.asarray((x,c*y+s*z,-s*y+c*z))

    def global_load(self, member, vector, system):
        if system == "local":
            return self.independent_axes(member).T @ vector
        if system != "global":
            raise ValueError(f"Unknown member load coordinate system {system}.")
        return np.asarray(vector)

    def distributed(self):
        return [Action(f"Member {mid} line",(a+b)/2,force,np.zeros(3)) for mid,a,b,force in self.uniform]

    def balance(self, origin):
        app, ap_scale = sum_wrenches([*self.applied,*self.distributed()],origin)
        react, re_scale = sum_wrenches(self.supports,origin)
        scale = ap_scale+re_scale
        independent = app+react
        ap_scale = np.linalg.norm(scale[:3]),np.linalg.norm(scale[3:])
        normalized = tuple(np.linalg.norm(row)/s if s > ABS else None
                           for row,s in zip((independent[:3],independent[3:]),ap_scale))
        r = self.result
        assembled = [Action(f"Joint {nid}",self.coords[nid],row[:3],row[3:])
                     for nid,i in r.index.items() for row in (r.F[6*i:6*i+6],)] if r.F is not None else None
        return app, react, independent, ABS+REL*scale, normalized, (
            sum_wrenches([*assembled,*self.supports],origin)[0] if assembled is not None else None)

    def level(self, z, joints=None):
        """External upper free body and independent member-section actions at a horizontal plane."""
        origin = np.array((0.,0.,z))
        on = lambda a: abs(a.where[2]-z) <= 1e-8
        on_joints = {nid for nid,pt in self.coords.items() if abs(pt[2]-z) <= 1e-8} if joints is None else joints
        # The plane force attributes only loads assigned there; a crossing line force is integrated above.
        nodal = np.array([self.model.nodal_loads[nid][:3] for nid in on_joints
                          if nid in self.model.nodal_loads]).reshape(-1,3).sum(axis=0)
        point = [a for a in self.applied if a.label.startswith("Member") and on(a)]
        line = [Action(f"Member {mid} line",(a+b)/2,f,np.zeros(3)) for mid,a,b,f in self.uniform
                if abs(a[2]-z)<=1e-8 and abs(b[2]-z)<=1e-8]
        distributed, _ = sum_wrenches([*point,*line],origin)
        above = [a for a in self.applied if a.where[2]>=z-1e-8]
        above_reactions = [a for a in self.supports if a.where[2]>=z-1e-8]
        for mid,a,b,f in self.uniform:
            low,high = sorted((a,b),key=lambda p:p[2])
            if high[2]<z-1e-8:
                continue
            t = float(np.clip((z-low[2])/(high[2]-low[2]),0,1)) if low[2]<z-1e-8 else 0.
            above.append(Action(f"Member {mid} line", (low+t*(high-low)+high)/2, f*(1-t),np.zeros(3)))
        applied,_ = sum_wrenches(above,origin)
        reactions,_ = sum_wrenches(above_reactions,origin)
        cuts = []
        for mid,m in self.members.items():
            a,b = (self.coords[m[k]] for k in ("ni","nj"))
            upper_j = b[2]>=z-1e-8
            if (a[2]>=z-1e-8)==upper_j:
                continue
            x = float(np.clip((z-a[2])/(b[2]-a[2])*m["L"],0,m["L"]))
            for key, station, *_ in self.model.point_loads:
                if key == mid and abs(station-x) <= 1e-10*m["L"]:
                    x = station
                    break
            profile = member_force_profile(self.model,self.result,mid,member=m,stations=(x,))
            # For a point load on the plane, use the cut limit on the lower side.
            rows = [row for stations,data in profile for t,row in zip(stations,data) if t==x]
            local = (-rows[0]) if upper_j else rows[-1]
            global_values = np.r_[m["R"].T@local[:3],m["R"].T@local[3:]]
            cuts.append(Action(f"Member {mid} cut",a+x*(b-a)/m["L"],global_values[:3],global_values[3:]))
        cut, scale = sum_wrenches(cuts,origin)
        external, extra = sum_wrenches([*above,*above_reactions],origin)
        return nodal, distributed[:3], applied, reactions, cut, external+cut, ABS+REL*(scale+extra), len(cuts)

    def audit_members(self):
        r = self.result
        nodal = {nid:np.zeros(6) for nid in r.index}
        scale = {nid:np.zeros(6) for nid in r.index}
        checks = []
        for mid,m in self.members.items():
            R,T = m["R"],m["T"]
            expected = self.independent_axes(m)
            end = np.asarray(r.end_forces[mid])
            g = T.T @ end
            u = r.U[m["dofs"]]
            original = self.model.members[mid]
            expected_dofs = np.concatenate([np.arange(6*r.index[n],6*r.index[n]+6) for n in (original.node_i,original.node_j)])
            block = np.kron(np.eye(4), R)
            roundtrip = np.max(np.abs(T.T@(T@u)-u))
            work = abs(end@(T@u)-g@u)/max(1.,np.linalg.norm(end)*np.linalg.norm(u))
            force_error = np.max(np.abs(T@g-end))/max(1.,np.max(np.abs(end)))
            release_error = max(np.abs(end[m["released"]]),default=0.)/max(1.,np.max(np.abs(end)))
            errors = (np.max(np.abs(R@R.T-np.eye(3))),abs(np.linalg.det(R)-1),
                      np.max(np.abs(R-expected)),np.max(np.abs(T-block)),float(not np.array_equal(m["dofs"],expected_dofs)),
                      roundtrip,force_error,work,release_error)
            checks.append((mid,R[0],errors,all(x<=1e-7 for x in errors)))
            for nid,row in zip((m["ni"],m["nj"]),g.reshape(2,6)):
                nodal[nid] += row
                scale[nid] += np.abs(row)
        for nid in nodal:
            load = np.asarray(self.model.nodal_loads.get(nid,np.zeros(6)))
            reaction = self.reactions.get(nid,np.zeros(6))
            nodal[nid] -= load+reaction
            scale[nid] = ABS+REL*(scale[nid]+np.abs(load)+np.abs(reaction))
        return checks,nodal,scale
