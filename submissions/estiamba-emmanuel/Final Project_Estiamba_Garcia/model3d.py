"""3D space-frame model: geometry, properties, supports, loads, load cases, combinations, diaphragms.

Load classes keep the REV4 names / fields (NodalLoad, MemberDistributedLoad, MemberPointLoad,
TemperatureLoad, LoadCase, Diaphragm, LoadCombination) so REV4/REV5 code keeps working, but every load type
is now actually SOLVED (REV4 only displayed distributed / point / temperature loads and did not enforce the
diaphragm).

UNITS: m, kN, kPa, kN/m, kN*m, degC.   AXES: global X, Z horizontal, Y UP (gravity = -Y).
LOCAL AXES (as REV4/REV5): x' from node i to node j; if the member is vertical the reference vector is +Z,
otherwise +Y;  z' = x' x ref;  y' = z' x x'.  A positive beta (deg) rotates y',z' about +x' (right-hand rule).
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple

import numpy as np

from .databases import MaterialProps, SectionProps

DOF_NAMES = ("UX", "UY", "UZ", "RX", "RY", "RZ")
FREE6 = (False,) * 6
FIX6 = (True,) * 6
PIN6 = (True, True, True, False, False, False)
CATEGORIES = ("D", "L", "Lr", "R", "S", "W", "E", "T", "F", "H", "Fa")


@dataclass
class Node:
    id: int
    x: float
    y: float
    z: float = 0.0


@dataclass
class Support:
    node: int
    restraint: Tuple[bool, ...] = FIX6                  # UX, UY, UZ, RX, RY, RZ
    spring: Tuple[float, ...] = (0.0,) * 6              # kN/m for translations, kN*m/rad for rotations
    note: str = ""


@dataclass
class Member:
    id: int
    i: int
    j: int
    material: str
    section: str
    beta: float = 0.0                                   # deg
    release_i: Tuple[bool, ...] = FREE6                 # released local DOFs at node i (u,v,w,rx,ry,rz)
    release_j: Tuple[bool, ...] = FREE6
    kind: str = "frame"                                 # 'frame' | 'truss' (axial only, with optional geometric stiffness)
    group: str = ""
    tension_only: bool = False                          # reserved for the cable phase (nonlinear)
    mult: float = 1.0                                   # members lumped in parallel (2D bridge: 2 planes) - code check divides the forces
    base_section: str = ""                              # label of the UNSCALED section used by the code check ('' = same as section)
    design_mode: str = "member"                         # 'member' | 'chord' (equivalent truss: checks one chord) | 'none' 


# ----------------------------------------------------------------------------- loads (REV4 names)
@dataclass
class NodalLoad:
    node: int
    fx: float = 0.0
    fy: float = 0.0
    fz: float = 0.0
    mx: float = 0.0
    my: float = 0.0
    mz: float = 0.0
    kind: str = "nodal"


@dataclass
class MemberDistributedLoad:
    """Uniform load along [start, end] (fractions of length).  Intensity = magnitude * direction_factor [kN/m].
    direction: 'X','Y','Z' (global) or 'x','y','z' (local, when coord='local').
    projected: intensity is per metre of PROJECTION on the plane normal to the load direction (e.g. roof live load per
    horizontal metre): w_along_member = w * |cos|."""
    member: int
    direction: str = "Y"
    magnitude: float = 0.0
    direction_factor: float = -1.0
    coord: str = "global"
    projected: bool = False
    start: float = 0.0
    end: float = 1.0
    kind: str = "udl"
    magnitude_end: Optional[float] = None               # None = uniform.  Otherwise LINEARLY VARYING: `magnitude` at `start`, `magnitude_end` at `end`


@dataclass
class MemberPointLoad:
    member: int
    direction: str = "Y"
    magnitude: float = 0.0
    direction_factor: float = -1.0
    location: float = 0.5                                # fraction of member length (REV4 convention)
    coord: str = "global"
    kind: str = "point"


@dataclass
class TemperatureLoad:
    """Uniform temperature change [degC] on all members (members=None) or a list of member ids.
    alpha=None -> use each member's material coefficient.  Solved as fixed-end axial forces E*A*alpha*dT
    (restrained) -> real thermal deformation / stresses in the structure."""
    temperature_change: float = 0.0
    alpha: Optional[float] = None
    members: Optional[List[int]] = None
    kind: str = "temperature"

    def thermal_strain(self, alpha=None):
        a = alpha if alpha is not None else self.alpha
        return a * self.temperature_change

    def free_expansion(self, length, alpha=None):
        return self.thermal_strain(alpha) * length

    def restrained_force(self, E, A, alpha=None):
        return E * A * self.thermal_strain(alpha)


@dataclass
class LoadCase:
    id: int
    name: str
    category: str = "D"
    description: str = ""
    self_weight_factor: float = 0.0                      # >0 : include member self-weight (gravity = -Y)
    loads: list = field(default_factory=list)            # (REV4 positional order: id, name, category, description, self_weight, loads)
    source: str = ""                                     # e.g. 'NSCP 2015 Sec.207 wind' / 'user'
    verified: bool = True                                # False -> shown as UNVERIFIED in reports
    alternative: bool = False                            # True: acts as an ALTERNATIVE (never summed with same-category cases)
    enabled: bool = True                                 # False: the case is not solved and is ignored by combinations
    spectrum: Optional[dict] = None                      # {"direction": "X"|"Y"|"Z", "sign": +1|-1}: response-spectrum case (filled by dynamics.py)
    initial_state: bool = False                          # True: dead-load STATE of a cable-supported structure: solved with the
                                                         # bending of model.dead_state_release_groups released (deck hangs on its
                                                         # hangers); displacements are reported as zero (geometry IS the dead-load shape)

    def total_force(self):
        fx = sum(l.fx for l in self.loads if isinstance(l, NodalLoad))
        fy = sum(l.fy for l in self.loads if isinstance(l, NodalLoad))
        fz = sum(l.fz for l in self.loads if isinstance(l, NodalLoad))
        return fx, fy, fz

    def total_udl_force(self, model=None):
        """Sum of (intensity x loaded length), model needed for member lengths."""
        tot = 0.0
        for l in self.loads:
            if isinstance(l, MemberDistributedLoad):
                L = model.member_length(model.members[l.member]) if model else 1.0
                w_avg = l.magnitude if l.magnitude_end is None else 0.5 * (l.magnitude + l.magnitude_end)
                tot += w_avg * l.direction_factor * L * (l.end - l.start)
        return tot


@dataclass
class Link:
    """Equal-DOF constraint: the listed DOFs of `slave` follow `master` (bearings, wind shoes, expansion joints).
    Nodes may coincide (a link pair is not a duplicate-node error)."""
    master: int
    slave: int
    dofs: Tuple[str, ...] = ("UX", "UY", "UZ")
    note: str = ""


@dataclass
class Diaphragm:
    """Rigid diaphragm.  Default: rigid in the horizontal (X,Z) plane about the vertical Y axis (floor):
    DOFs UX, UZ, RY of every constrained node follow the master node as a rigid body."""
    name: str
    master_node: int
    constrained_nodes: List[int]
    degrees_of_freedom: List[str] = field(default_factory=lambda: ["UX", "UZ", "RY"])

    def generate_constraint_equations(self):
        eqs = []
        for n in self.constrained_nodes:
            if n == self.master_node:
                continue
            for d in self.degrees_of_freedom:
                eqs.append(f"{d}(N{n}) = rigid-body({d}(N{self.master_node}), RY(N{self.master_node}))")
        return eqs


@dataclass
class LoadCombination:
    """REV4 order: (id, name, design_method, factors).  factors maps a load CATEGORY ('D','L','W','E','T',...) to a
    factor; use the key 'case:<id>' to address one specific case."""
    id: int
    name: str
    design_method: str = "LRFD"                          # 'LRFD' | 'ASD' | 'SERVICE'
    factors: Dict[str, float] = field(default_factory=dict)
    reference: str = ""
    verified: bool = False                               # True only after checking an instructor-approved code copy


# ----------------------------------------------------------------------------- model
class Model3D:
    def __init__(self, name="model"):
        self.name = name
        self.nodes: Dict[int, Node] = {}
        self.members: Dict[int, Member] = {}
        self.supports: Dict[int, Support] = {}
        self.materials: Dict[str, MaterialProps] = {}
        self.sections: Dict[str, SectionProps] = {}
        self.cases: Dict[int, LoadCase] = {}
        self.combinations: List[LoadCombination] = []
        self.diaphragms: List[Diaphragm] = []
        self.links: List[Link] = []
        self.dead_state_release_groups: List[str] = []   # member groups whose bending is released in 'initial_state' cases
        self.dead_state_release_torsion_groups: List[str] = []   # groups whose torsion is released at the j end (kills pure-rotation mechanisms)
        self.prestress: Dict[int, float] = {}            # member id -> axial force N0 [kN, tension +] used ONLY for geometric stiffness
        self.analysis_settings: Dict[str, dict] = {}       # {"spectrum": SpectrumInput dict, "modal": {"n_modes": 30, "mass_source": ...}}
        self.design_params: Dict[str, float] = {}        # e.g. {"truss_depth": 7.62, "chords": 2} for design_mode == 'chord'
        self.dimension = "3D"                            # "3D" space frame | "2D" plane frame in the global X-Y plane
        self.levels: List[dict] = []                     # story / level definitions (name, y, nodes) for wind / seismic
        self.assumptions: List[str] = []
        self.revision = 0

    # --- bookkeeping
    def touch(self):
        """Mark every previously computed result stale (call after ANY change to model or loads)."""
        self.revision += 1

    # --- builders
    def add_node(self, id, x, y, z=0.0):
        self.nodes[id] = Node(id, float(x), float(y), float(z)); self.touch(); return self.nodes[id]

    def add_material(self, mat: MaterialProps):
        self.materials[mat.label] = mat; self.touch(); return mat

    def add_section(self, sec: SectionProps):
        self.sections[sec.label] = sec; self.touch(); return sec

    def add_member(self, id, i, j, material, section, beta=0.0, kind="frame", release_i=FREE6, release_j=FREE6, group=""):
        self.members[id] = Member(id, i, j, material, section, beta, tuple(release_i), tuple(release_j), kind, group)
        self.touch(); return self.members[id]

    def add_support(self, node, restraint=FIX6, spring=(0.0,) * 6, note=""):
        self.supports[node] = Support(node, tuple(bool(r) for r in restraint), tuple(spring), note)
        self.touch(); return self.supports[node]

    def add_case(self, case: LoadCase):
        self.cases[case.id] = case; self.touch(); return case

    def set_dimension(self, dim):
        """'2D': plane frame in the X-Y plane (UZ, RX, RY are removed at every node, local z' = global Z, strong axis
        bending in the plane).  '3D': full space frame."""
        if dim not in ("2D", "3D"):
            raise ValueError("dimension must be '2D' or '3D'")
        self.dimension = dim; self.touch()

    def add_link(self, master, slave, dofs=("UX", "UY", "UZ"), note=""):
        self.links.append(Link(master, slave, tuple(dofs), note)); self.touch(); return self.links[-1]

    def add_level(self, name, y, nodes, master=None, weight=None):
        """Story / floor level used by the wind and seismic procedures.  master: diaphragm master node (loads and
        torsion are applied there); weight: seismic weight of the level [kN] (None -> estimated from self-weight)."""
        self.levels.append({"name": name, "y": float(y), "nodes": list(nodes), "master": master, "weight": weight})
        self.touch(); return self.levels[-1]

    def add_diaphragm(self, d: Diaphragm):
        self.diaphragms.append(d); self.touch(); return d

    # --- geometry
    def node_xyz(self, nid):
        n = self.nodes[nid]
        return np.array([n.x, n.y, n.z])

    def member_length(self, m: Member):
        return float(np.linalg.norm(self.node_xyz(m.j) - self.node_xyz(m.i)))

    def member_axes(self, m: Member):
        """Rows = local x', y', z' unit vectors in global coordinates (REV4/REV5 convention + beta)."""
        d = self.node_xyz(m.j) - self.node_xyz(m.i)
        lx = d / np.linalg.norm(d)
        if self.dimension == "2D":                      # plane frame: local z' is always global Z -> y' lies in the plane
            lz = np.array([0.0, 0.0, 1.0])
            ly = np.cross(lz, lx)
        else:
            ref = np.array([0.0, 0.0, 1.0]) if abs(lx[1]) > 0.999 else np.array([0.0, 1.0, 0.0])
            lz = np.cross(lx, ref); lz /= np.linalg.norm(lz)
            ly = np.cross(lz, lx)
        if m.beta:
            b = math.radians(m.beta)
            ly, lz = ly * math.cos(b) + lz * math.sin(b), -ly * math.sin(b) + lz * math.cos(b)
        return np.vstack([lx, ly, lz])

    def total_length_weight(self):
        W = 0.0
        for m in self.members.values():
            W += self.materials[m.material].gamma * self.sections[m.section].A * self.member_length(m)
        return W

    # --- persistence
    def to_dict(self):
        def load_dict(l):
            return asdict(l)
        return {
            "format": "gg-solver-model", "version": 1, "name": self.name,
            "units": "m, kN, kPa, degC (Y up)", "assumptions": self.assumptions,
            "nodes": [asdict(n) for n in self.nodes.values()],
            "materials": [asdict(m) for m in self.materials.values()],
            "sections": [asdict(s) for s in self.sections.values()],
            "members": [asdict(m) for m in self.members.values()],
            "supports": [asdict(s) for s in self.supports.values()],
            "levels": self.levels, "dimension": self.dimension,
            "prestress": {str(k): v for k, v in self.prestress.items()},
            "dead_state_release_groups": self.dead_state_release_groups, "design_params": self.design_params, "analysis_settings": self.analysis_settings,
            "dead_state_release_torsion_groups": self.dead_state_release_torsion_groups,
            "links": [asdict(l) for l in self.links],
            "diaphragms": [asdict(d) for d in self.diaphragms],
            "combinations": [asdict(c) for c in self.combinations],
            "cases": [{**{k: v for k, v in asdict(c).items() if k != "loads"}, "loads": [load_dict(l) for l in c.loads]}
                      for c in self.cases.values()],
        }

    @classmethod
    def from_dict(cls, d):
        m = cls(d.get("name", "model"))
        m.assumptions = list(d.get("assumptions", []))
        for n in d["nodes"]:
            m.nodes[n["id"]] = Node(**n)
        for x in d["materials"]:
            m.materials[x["label"]] = MaterialProps(**x)
        for x in d["sections"]:
            m.sections[x["label"]] = SectionProps(**x)
        tup = lambda v: tuple(v)
        for x in d["members"]:
            x["release_i"], x["release_j"] = tup(x["release_i"]), tup(x["release_j"])
            m.members[x["id"]] = Member(**x)
        for x in d["supports"]:
            x["restraint"], x["spring"] = tup(x["restraint"]), tup(x["spring"])
            m.supports[x["node"]] = Support(**x)
        m.levels = d.get("levels", [])
        m.dimension = d.get("dimension", "3D")
        m.prestress = {int(k): v for k, v in d.get("prestress", {}).items()}
        m.dead_state_release_groups = list(d.get("dead_state_release_groups", []))
        m.design_params = dict(d.get("design_params", {}))
        m.analysis_settings = dict(d.get("analysis_settings", {}))
        m.dead_state_release_torsion_groups = list(d.get("dead_state_release_torsion_groups", []))
        m.links = [Link(**{**x, "dofs": tuple(x["dofs"])}) for x in d.get("links", [])]
        m.diaphragms = [Diaphragm(**x) for x in d.get("diaphragms", [])]
        m.combinations = [LoadCombination(**x) for x in d.get("combinations", [])]
        kinds = {"nodal": NodalLoad, "udl": MemberDistributedLoad, "point": MemberPointLoad, "temperature": TemperatureLoad}
        for c in d["cases"]:
            loads = [kinds[l["kind"]](**l) for l in c["loads"]]
            c = {k: v for k, v in c.items() if k != "loads"}
            m.cases[c["id"]] = LoadCase(**c, loads=loads)
        m.revision = 1
        return m

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=1)

    @classmethod
    def load(cls, path):
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))
