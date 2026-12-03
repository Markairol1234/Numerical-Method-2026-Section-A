"""Closed-form solver checks and verification of the available model inputs."""
from functools import lru_cache

import numpy as np

from core.structural_model import FIXED, StructuralModel


def finite_numbers(values):
    try:
        return bool(np.isfinite(values).all())
    except (TypeError, ValueError):
        return False


@lru_cache(maxsize=1)
def structural_benchmarks():
    from analysis.frame3d_adapter import solve_static
    from core.structural_response import StructuralResponse

    rows = []
    for name in ("Axial extension", "Cantilever deflection", "Simply supported beam", "Saint-Venant torsion"):
        m = StructuralModel()
        L, P = 4., 1800.
        m.add_node(1,0,0,0)
        m.add_node(2,L,0,0)
        m.add_member(1,1,2)
        member = m.members[1]
        mat, sect = m.materials[member.material], m.sections[member.section]
        m.set_support(1,FIXED)
        if name == "Axial extension":
            m.set_nodal_load(2,(P,0,0,0,0,0))
            expected = {"tip UX (m)": (P*L/(mat.E*sect.A),1,0), "support FX (N)": (-P,0,0)}
        elif name == "Cantilever deflection":
            m.set_nodal_load(2,(0,0,-P,0,0,0))
            expected = {"tip UZ (m)": (-P*L**3/(3*mat.E*sect.Iy),1,2), "support MY (N·m)": (-P*L,0,4)}
        elif name == "Simply supported beam":
            m.set_support(1,(1,1,1,1,0,0))
            m.set_support(2,(0,1,1,0,0,0))
            m.add_uniform_load(1,wz=-P/L,system="local")
            expected = {"I support FZ (N)": (P/2,0,2), "J support FZ (N)": (P/2,0,8)}
        else:
            m.set_nodal_load(2,(0,0,0,P,0,0))
            expected = {"tip RX (rad)": (P*L/(mat.G*sect.J),1,3), "support MX (N·m)": (-P,0,3)}
        try:
            result = solve_static(m)
            audit = StructuralResponse(m,result)
            _,_,res,tol,*_ = audit.balance(np.zeros(3))
            balanced = bool(np.all(np.abs(res)<=tol))
            for measurement,(reference,displacement,index) in expected.items():
                actual = float((result.U[6:] if displacement else result.reactions)[index])
                rows.append((name,measurement,reference,actual,
                             "PASS" if balanced and np.isclose(actual,reference,rtol=1e-8,atol=1e-10) else "CHECK"))
        except (ValueError, RuntimeError, KeyError, np.linalg.LinAlgError):
            rows.append((name,"Solver did not provide a usable solution",None,None,"NOT VERIFIED"))
    return tuple(rows)


def model_input_checks(model):
    """Check recorded inputs and component restraints, with no external design assumptions."""
    issues = []
    nodes = {nid:np.asarray(node.coords(),dtype=float) for nid,node in model.nodes.items()}
    adjacent = {nid:set() for nid in nodes}
    if not nodes or not model.members:
        issues.append("The model needs nodes and members.")
    for mid,m in model.members.items():
        if (m.node_i not in nodes or m.node_j not in nodes or
                not np.isfinite(nodes[m.node_i]).all() or not np.isfinite(nodes[m.node_j]).all() or
                np.linalg.norm(nodes[m.node_i]-nodes[m.node_j]) <= 1e-10):
            issues.append(f"Member {mid} has invalid endpoints or length.")
            continue
        adjacent[m.node_i].add(m.node_j)
        adjacent[m.node_j].add(m.node_i)
        mat = model.materials.get(m.material) if isinstance(m.material,str) else None
        sec = model.sections.get(m.section) if isinstance(m.section,str) else None
        if mat is None or sec is None or not all(finite_numbers(p) and p>0 for p in (*mat.as_tuple(),*sec.as_tuple())):
            issues.append(f"Member {mid} needs positive finite material and section properties.")
        if (not finite_numbers(m.beta) or any(not isinstance(flags,(tuple,list)) or len(flags)!=6
                                              for flags in (m.releases_i,m.releases_j))):
            issues.append(f"Member {mid} has incomplete orientation or release data.")
    remaining = set(nodes)
    components = 0
    while remaining:
        pending = [remaining.pop()]
        component = set(pending)
        while pending:
            new = adjacent[pending.pop()] & remaining
            remaining.difference_update(new)
            component.update(new)
            pending.extend(new)
        components += 1
        if not any(adjacent[n] for n in component):
            issues.append(f"Joint {min(component)} is isolated.")
            continue
        center = np.mean([nodes[n] for n in component],axis=0)
        length = max(1.,max(np.linalg.norm(nodes[n]-center) for n in component))
        rigid = []
        for n in sorted(component):
            r = (nodes[n]-center)/length
            flags = model.supports.get(n,())
            indices = [i for i,flag in enumerate(flags) if flag==1] if isinstance(flags,(tuple,list)) and len(flags)==6 else []
            basis = np.block([[np.eye(3), np.cross(np.eye(3),r).T], [np.zeros((3,3)), np.eye(3)]])
            rigid.extend(basis[indices])
        rank = np.linalg.matrix_rank(np.asarray(rigid)) if rigid else 0
        if rank < 6:
            issues.append(f"Component at joint {min(component)} restrains {rank}/6 global rigid-body modes.")
    for n in set(model.supports)|set(model.nodal_loads):
        if n not in adjacent or not adjacent[n]:
            issues.append(f"Support or nodal load at joint {n} has no connected element.")
    for kind, values, size in (("uniform",model.uniform_loads,5),("point",model.point_loads,6)):
        for entry in values:
            if not isinstance(entry,(tuple,list)) or len(entry)!=size:
                issues.append(f"Invalid {kind} load record {entry!r}.")
                continue
            mid,*row = entry
            if mid not in model.members or row[-1] not in ("local","global") or not finite_numbers(row[:-1]):
                issues.append(f"Invalid {kind} load on member {mid}.")
            elif kind == "point":
                member = model.members[mid]
                if member.node_i in nodes and member.node_j in nodes:
                    length = np.linalg.norm(nodes[member.node_j]-nodes[member.node_i])
                    if not 0 <= row[0] <= length + 1e-9:
                        issues.append(f"Point load lies outside member {mid}.")
    return components, issues


def level_kinematics(coords, result, joints):
    """Least-squares planar translation and small-angle yaw from solved XY DOFs."""
    if len(joints)<3:
        return None
    xy = np.array([coords[n][:2] for n in joints])
    centered = xy-xy.mean(axis=0)
    if np.linalg.matrix_rank(centered,tol=1e-8)<2:
        return None
    u = np.array([result.U[6*result.index[n]:6*result.index[n]+2] for n in joints])
    arm = np.column_stack((-centered[:,1],centered[:,0]))
    shift = u.mean(axis=0)
    yaw = float(np.sum(arm*(u-shift))/np.sum(arm**2))
    residual = np.linalg.norm(u-shift-yaw*arm,axis=1)
    return yaw, float(np.sqrt(np.mean(residual**2))), float(residual.max())
