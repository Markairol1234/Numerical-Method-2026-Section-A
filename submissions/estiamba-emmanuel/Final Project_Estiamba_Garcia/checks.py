"""Model checks run before every analysis (PDF p.9).

Errors (analysis refused):
  NODE_DUPLICATE, ZERO_LENGTH, BAD_PROPERTY, MEMBER_NODE, MEMBER_PROP_REF, NO_SUPPORTS, FEW_RESTRAINTS,
  RELEASE_MECHANISM, LOAD_REF, LOAD_POS, LOAD_DIR, DIAPHRAGM
Warnings:
  NODE_DISCONNECTED, SEPARATE_PARTS, UNITS_SUSPECT, SELF_WEIGHT_ZERO, EMPTY_CASE
Stability / conditioning is checked on the assembled stiffness matrix inside solver3d.analyze().
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .model3d import MemberDistributedLoad, MemberPointLoad, NodalLoad, TemperatureLoad

_GDIR = ("X", "Y", "Z")
_LDIR = ("x", "y", "z")


@dataclass
class Issue:
    level: str
    code: str
    message: str
    objects: tuple = ()

    def __str__(self):
        return f"[{self.level.upper()}] {self.code}: {self.message}"


def check_model(model, len_tol=1e-6):
    out = []

    def add(level, code, msg, *obj):
        out.append(Issue(level, code, msg, tuple(obj)))

    linked = {frozenset((l.master, l.slave)) for l in model.links}
    grid = {}
    for n in model.nodes.values():
        if not all(math.isfinite(v) for v in (n.x, n.y, n.z)):
            add("error", "BAD_PROPERTY", f"node {n.id} has non-finite coordinates", n.id)
            continue
        grid.setdefault((round(n.x / len_tol), round(n.y / len_tol), round(n.z / len_tol)), []).append(n.id)
    for ids in grid.values():
        if len(ids) > 1 and not all(frozenset((a, b)) in linked for a in ids for b in ids if a < b):
            add("error", "NODE_DUPLICATE", f"duplicate nodes at the same location: {ids}", *ids)
    if model.dimension == "2D":
        off = [n.id for n in model.nodes.values() if abs(n.z) > 1e-9]
        if off:
            add("error", "DIMENSION", f"2D model but nodes have z != 0: {off[:5]}")

    used, parent = set(), {k: k for k in model.nodes}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for m in model.members.values():
        if m.i not in model.nodes or m.j not in model.nodes:
            add("error", "MEMBER_NODE", f"member {m.id} references a missing node ({m.i}, {m.j})", m.id)
            continue
        if m.material not in model.materials or m.section not in model.sections:
            add("error", "MEMBER_PROP_REF", f"member {m.id}: missing material '{m.material}' or section '{m.section}'", m.id)
            continue
        used.update((m.i, m.j))
        parent[find(m.i)] = find(m.j)
        L = model.member_length(m)
        if L < len_tol:
            add("error", "ZERO_LENGTH", f"member {m.id} has zero length", m.id)
        mat, sec = model.materials[m.material], model.sections[m.section]
        for nm, v in (("E", mat.E), ("G", mat.G), ("A", sec.A), ("Iy", sec.Iy), ("Iz", sec.Iz)):
            if not (v is not None and math.isfinite(v) and v > 0):
                add("error", "BAD_PROPERTY", f"member {m.id}: {nm} must be > 0 (material {mat.label}, section {sec.label})", m.id)
        if m.kind not in ("frame", "truss"):
            add("error", "BAD_PROPERTY", f"member {m.id}: unknown kind '{m.kind}'", m.id)
        if m.release_i[0] and m.release_j[0]:
            add("error", "RELEASE_MECHANISM", f"member {m.id}: axial release at BOTH ends leaves no axial stiffness", m.id)
        if m.release_i[3] and m.release_j[3]:
            add("error", "RELEASE_MECHANISM", f"member {m.id}: torsion released at BOTH ends leaves a rigid-body twist mode", m.id)

    for nid in model.nodes:
        if nid not in used:
            add("warning", "NODE_DISCONNECTED", f"node {nid} is not connected to any member (its DOFs are ignored)", nid)
    comps = {}
    for nid in used:
        comps.setdefault(find(nid), []).append(nid)
    if len(comps) > 1:
        add("warning", "SEPARATE_PARTS", f"the model has {len(comps)} disconnected parts; each must be supported")

    n_restr = 0
    for s in model.supports.values():
        if s.node not in model.nodes:
            add("error", "MEMBER_NODE", f"support on missing node {s.node}", s.node)
        n_restr += sum(bool(r) for r in s.restraint)
    springs = any(any(k) for k in (s.spring for s in model.supports.values()))
    if not model.supports:
        add("error", "NO_SUPPORTS", "the model has no supports")
    elif model.dimension == "3D" and n_restr < 6 and not springs:
        add("error", "FEW_RESTRAINTS", f"only {n_restr} restrained DOF: a 3D body needs at least 6 (rigid-body motion)")
    elif model.dimension == "2D" and not springs:
        inplane = sum(bool(s.restraint[k]) for s in model.supports.values() for k in (0, 1, 5))
        if inplane < 3:
            add("error", "FEW_RESTRAINTS", f"only {inplane} in-plane restrained DOF (UX, UY, RZ): a plane frame needs at least 3")
    for comp in comps.values():
        if model.supports and not any(n in model.supports for n in comp):
            add("error", "FEW_RESTRAINTS", f"a connected part ({len(comp)} nodes) has no support")

    for c in model.cases.values():
        if not c.loads and not c.self_weight_factor:
            add("warning", "EMPTY_CASE", f"load case {c.id} '{c.name}' has no loads", c.id)
        if c.self_weight_factor and all(model.materials[m.material].gamma == 0 for m in model.members.values()
                                        if m.material in model.materials):
            add("warning", "SELF_WEIGHT_ZERO", f"case {c.id}: self-weight requested but every material has unit weight 0", c.id)
        for l in c.loads:
            if isinstance(l, NodalLoad) and l.node not in model.nodes:
                add("error", "LOAD_REF", f"case {c.id}: nodal load on missing node {l.node}", c.id)
            if isinstance(l, (MemberDistributedLoad, MemberPointLoad)):
                if l.member not in model.members:
                    add("error", "LOAD_REF", f"case {c.id}: member load on missing member {l.member}", c.id)
                ok = l.direction in (_GDIR if l.coord == "global" else _LDIR)
                if not ok:
                    add("error", "LOAD_DIR", f"case {c.id}: bad direction '{l.direction}' for coord '{l.coord}'", c.id)
            if isinstance(l, MemberPointLoad) and not (0.0 <= l.location <= 1.0):
                add("error", "LOAD_POS", f"case {c.id}: point-load location {l.location} must be within 0..1", c.id)
            if isinstance(l, MemberDistributedLoad) and not (0.0 <= l.start < l.end <= 1.0):
                add("error", "LOAD_POS", f"case {c.id}: distributed load extent [{l.start}, {l.end}] invalid", c.id)
            if isinstance(l, TemperatureLoad) and l.members:
                for mid in l.members:
                    if mid not in model.members:
                        add("error", "LOAD_REF", f"case {c.id}: temperature load on missing member {mid}", c.id)

    for d in model.diaphragms:
        for n in [d.master_node] + list(d.constrained_nodes):
            if n not in model.nodes:
                add("error", "DIAPHRAGM", f"diaphragm '{d.name}' references missing node {n}")
            elif n in model.supports and n != d.master_node and any(model.supports[n].restraint[k] for k in (0, 2, 4)):
                add("error", "DIAPHRAGM", f"diaphragm '{d.name}': slave node {n} is also restrained in UX/UZ/RY")
        if set(d.degrees_of_freedom) != {"UX", "UZ", "RY"}:
            add("error", "DIAPHRAGM", f"diaphragm '{d.name}': only the horizontal rigid floor (UX, UZ, RY) is implemented")

    dn = ("UX", "UY", "UZ", "RX", "RY", "RZ")
    slaves = set()
    for l in model.links:
        if l.master not in model.nodes or l.slave not in model.nodes:
            add("error", "LINK", f"link {l.master}->{l.slave} references a missing node"); continue
        if any(d not in dn for d in l.dofs):
            add("error", "LINK", f"link {l.master}->{l.slave}: bad DOF names {l.dofs}"); continue
        for d in l.dofs:
            key = (l.slave, d)
            if key in slaves:
                add("error", "LINK", f"node {l.slave} {d} is the slave of more than one link")
            slaves.add(key)
            sup = model.supports.get(l.slave)
            if sup and sup.restraint[dn.index(d)]:
                add("error", "LINK", f"slave node {l.slave} {d} is also restrained by a support")
    for l in model.links:
        for d in l.dofs:
            if (l.master, d) in slaves:
                add("error", "LINK", f"chained link: master node {l.master} {d} is itself a slave")
    if model.dimension == "2D":
        for c in model.cases.values():
            for l in c.loads:
                if isinstance(l, NodalLoad) and (l.fz or l.mx or l.my):
                    add("error", "DIMENSION", f"case {c.id}: out-of-plane nodal load (Fz/Mx/My) in a 2D model", c.id)
    big = max([abs(v) for n in model.nodes.values() for v in (n.x, n.y, n.z)] or [0.0])
    if big > 1.0e5:
        add("warning", "UNITS_SUSPECT", f"coordinates up to {big:.3g}: the solver expects METRES (converted from mm / ft?)")
    return out
