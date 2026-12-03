"""core/structural_model.py

Single authoritative, mutable structural model data store.

This module holds *all* structural model data (nodes, members, materials,
sections, supports, loads) as plain Python objects so the viewport, the
property editors and the analysis engine always refer to the same model.
Every mutating operation bumps ``revision`` and pushes an undo command, so
the GUI can react to changes and the user can undo/redo.

Design notes:
  * Coordinates are in metres (global Z vertical), matching the frame3d
    solver convention.
  * Six DOFs per node: UX, UY, UZ, RX, RY, RZ.
  * Member local axes follow the solver: x_local from node i to node j,
    y_local = Z x x_local (or X for vertical members), z_local = x x y,
    roll angle beta rotates y toward z about x.
  * Member end forces use the solver's sign convention (force of node on
    member, local axes).
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple

import numpy as np


DOF_NAMES = ("UX", "UY", "UZ", "RX", "RY", "RZ")
FIXED = (1, 1, 1, 1, 1, 1)
PINNED = (1, 1, 1, 0, 0, 0)
FREE = (0, 0, 0, 0, 0, 0)

DEFAULT_MATERIAL = "UNASSIGNED"
DEFAULT_SECTION = "UNASSIGNED"

# ---------------------------------------------------------------------------
# Load case management
# ---------------------------------------------------------------------------

class LoadCase:
    """Represents a single load case with its associated loads."""

    def __init__(self, name: str, description: str = ""):
        self.name = name
        self.description = description
        self.loads: List[Dict] = []  # List of load dicts
        self.category: str = "Dead"  # Dead, SDL, Live, Wind, Temperature, Seismic
        self.factor: float = 1.0  # Combination factor
        self.active: bool = True

    def add_load(self, load_dict: Dict) -> None:
        """Add a load to this case."""
        self.loads.append(load_dict)

    def clear(self) -> None:
        """Remove all loads from this case."""
        self.loads.clear()

    def to_dict(self) -> Dict:
        """Convert to dict for serialization."""
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "factor": self.factor,
            "active": self.active,
            "loads": self.loads,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "LoadCase":
        """Create from dict deserialization."""
        lc = cls(data["name"], data.get("description", ""))
        lc.category = data.get("category", "Dead")
        lc.factor = data.get("factor", 1.0)
        lc.active = data.get("active", True)
        lc.loads = data.get("loads", [])
        return lc


# ---------------------------------------------------------------------------
# Self-weight tracking
# ---------------------------------------------------------------------------

class SelfWeightInfo:
    """Tracks self-weight assignment status per member."""

    def __init__(self, member_id: int, auto_generated: bool = False):
        self.member_id = member_id
        self.auto_generated = auto_generated
        # Weight in Newtons (total) or distributed load in N/m
        self.distributed_load: float = 0.0  # N/m distributed load
        self.calculated_weight: float = 0.0  # N (total weight)
        # For reference: material density, section area, member length
        self.material_density: float = 0.0  # kg/m^3
        self.section_area: float = 0.0  # m^2
        self.member_length: float = 0.0  # m


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------

@dataclass
class Node:
    node_id: int
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def set_coords(self, x: float, y: float, z: float) -> None:
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)

    def coords(self) -> tuple:
        return (self.x, self.y, self.z)



@dataclass
class Member:
    id: int
    node_i: int
    node_j: int
    material: str = DEFAULT_MATERIAL
    section: str = DEFAULT_SECTION
    beta: float = 0.0
    releases_i: Tuple[int, ...] = field(default_factory=lambda: (0, 0, 0, 0, 0, 0))
    releases_j: Tuple[int, ...] = field(default_factory=lambda: (0, 0, 0, 0, 0, 0))
    group: str = ""
    behavior: str = "frame"

    def effective_releases(self, end):
        flags = self.releases_i if end == "i" else self.releases_j
        return (*flags[:3],1,1,1) if self.behavior=="pin_ended" else flags


@dataclass
class Material:
    name: str
    E: float = 200e9
    G: float = 77e9
    density: float = 7850.0

    alpha: Optional[float] = None

    def as_tuple(self) -> Tuple[float, float, float]:
        return (self.E, self.G, self.density)


@dataclass
class Section:
    name: str
    A: float = 8.0e-3
    Iy: float = 1.5e-4
    Iz: float = 4.0e-5
    J: float = 6.0e-7

    def as_tuple(self) -> Tuple[float, float, float, float]:
        return (self.A, self.Iy, self.Iz, self.J)


@dataclass
class AnalysisResults:
    """Snapshot of the latest analysis outcome."""
    revision: int = -1
    ok: bool = False
    message: str = ""
    U: Optional[np.ndarray] = None          # (ndof,) global displacements
    reactions: Optional[np.ndarray] = None  # (ndof,) global reactions
    F: Optional[np.ndarray] = None          # (ndof,) applied loads
    fixed: Optional[np.ndarray] = None      # (ndof,) bool restrained DOFs
    node_ids: List[int] = field(default_factory=list)
    index: Dict[int, int] = field(default_factory=dict)
    members: List[dict] = field(default_factory=list)  # solver member dicts
    axial: List[float] = field(default_factory=list)   # engineering axial (tension +)
    end_forces: Dict[int, np.ndarray] = field(default_factory=dict)  # mid -> (12,)
    equilibrium_ok: bool = False
    freqs: Optional[np.ndarray] = None
    mode_shapes: Optional[np.ndarray] = None
    outdated: bool = True
    dof: int = 0
    n_nodes: int = 0
    n_members: int = 0


# ---------------------------------------------------------------------------
# Structural model (single source of truth)
# ---------------------------------------------------------------------------

class StructuralModel:
    """Mutable structural model with undo/redo and revision tracking."""

    def __init__(self) -> None:
        self.nodes: Dict[int, Node] = {}
        self.members: Dict[int, Member] = {}
        self.materials: Dict[str, Material] = {
            DEFAULT_MATERIAL: Material(DEFAULT_MATERIAL),
        }
        self.sections: Dict[str, Section] = {
            DEFAULT_SECTION: Section(DEFAULT_SECTION),
        }
        self.supports: Dict[int, Tuple[int, ...]] = {}
        self.nodal_loads: Dict[int, Tuple[float, ...]] = {}
        self.uniform_loads: List[Tuple[int, float, float, float, str]] = []
        self.point_loads: List[Tuple[int, float, float, float, float, str]] = []
        self.revision: int = 0
        self.load_cases: Dict[str, LoadCase] = {}
        self.self_weight_info: Dict[int, SelfWeightInfo] = {}
        self.self_weight_active: bool = True
        self.self_weight_multiplier: float = 1.0
        self.area_loads: Dict[int, Tuple[float, float, float, str, str]] = {}
        self._undo: List[Tuple[str, dict]] = []
        self._redo: List[Tuple[str, dict]] = []
        self.results: AnalysisResults = AnalysisResults()
        self._listeners: List = []
        self.dashboard_loads = None
        self.model_check_history = {}
        self.project_metadata = {}

    # ------------------------------------------------------------------ events
    def add_listener(self, callback) -> None:
        self._listeners.append(callback)

    def _notify(self, op: str, **kwargs) -> None:
        self.revision += 1
        self.results.outdated = True
        for cb in self._listeners:
            try:
                cb(op, revision=self.revision, **kwargs)
            except Exception:  # pragma: no cover - listener must not kill the model
                pass

    # ------------------------------------------------------------------ undo/redo
    def _push(self, op: str, payload: dict) -> None:
        self._undo.append((op, payload))
        self._redo.clear()
        self.revision += 1
        self.results.outdated = True
        for cb in self._listeners:
            try:
                cb(op, revision=self.revision, **payload)
            except Exception:
                pass

    def undo(self) -> bool:
        if not self._undo:
            return False
        op, payload = self._undo.pop()
        inverse = self._apply_inverse(op, payload)
        self._redo.append((op, payload))
        self.revision += 1
        self.results.outdated = True
        self._notify("undo", inverse=inverse, **payload)
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        op, payload = self._redo.pop()
        self._apply(op, payload, record=False)
        self._undo.append((op, payload))
        self.revision += 1
        self.results.outdated = True
        self._notify("redo", **payload)
        return True

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    # ------------------------------------------------------------------ nodes
    def add_node(self, node_id: int, x: float = 0.0, y: float = 0.0, z: float = 0.0,
                 record: bool = True) -> None:
        if node_id in self.nodes:
            raise ValueError(f"node {node_id} already exists")
        self.nodes[node_id] = Node(int(node_id), float(x), float(y), float(z))
        if record:
            self._push("add_node", {"node_id": node_id, "x": x, "y": y, "z": z})

    def delete_node(self, node_id: int, record: bool = True) -> None:
        if node_id not in self.nodes:
            raise ValueError(f"node {node_id} does not exist")
        # delete all connected members first
        connected = [mid for mid, m in self.members.items()
                     if m.node_i == node_id or m.node_j == node_id]
        for mid in connected:
            self.delete_member(mid, record=False)
        coords = self.nodes[node_id].coords()
        del self.nodes[node_id]
        if record:
            self._push("delete_node", {"node_id": node_id, "x": coords[0],
                                       "y": coords[1], "z": coords[2],
                                       "deleted_members": connected})

    def move_node(self, node_id: int, x: float, y: float, z: float,
                  record: bool = True) -> None:
        if node_id not in self.nodes:
            raise ValueError(f"node {node_id} does not exist")
        node = self.nodes[node_id]
        old = node.coords()
        node.set_coords(x, y, z)
        if record:
            self._push("move_node", {"node_id": node_id,
                                     "old_x": old[0], "old_y": old[1], "old_z": old[2],
                                     "new_x": x, "new_y": y, "new_z": z})

    def set_node_coords(self, node_id: int, x: float, y: float, z: float) -> None:
        self.move_node(node_id, x, y, z)

    # ------------------------------------------------------------------ members
    def add_member(self, member_id: int, node_i: int, node_j: int,
                   material: str = DEFAULT_MATERIAL, section: str = DEFAULT_SECTION,
                   beta: float = 0.0, releases_i: Optional[Tuple[int, ...]] = None,
                   releases_j: Optional[Tuple[int, ...]] = None,
                   group: str = "", record: bool = True, behavior: str = "frame") -> None:
        if member_id in self.members:
            raise ValueError(f"member {member_id} already exists")
        if node_i not in self.nodes or node_j not in self.nodes:
            raise ValueError("member endpoints must be existing nodes")
        if releases_i is None:
            releases_i = (0, 0, 0, 0, 0, 0)
        if releases_j is None:
            releases_j = (0, 0, 0, 0, 0, 0)
        self.members[member_id] = Member(
            int(member_id), int(node_i), int(node_j),
            material=material, section=section, beta=float(beta),
            releases_i=tuple(int(v) for v in releases_i),
            releases_j=tuple(int(v) for v in releases_j),
            group=group, behavior=behavior,
        )
        if record:
            self._push("add_member", {
                "member_id": member_id, "node_i": node_i, "node_j": node_j,
                "material": material, "section": section, "beta": beta,
                "releases_i": list(releases_i), "releases_j": list(releases_j),
                "group": group, "behavior": behavior,
            })

    def delete_member(self, member_id: int, record: bool = True) -> None:
        if member_id not in self.members:
            raise ValueError(f"member {member_id} does not exist")
        m = self.members[member_id]
        payload = {
            "member_id": member_id, "node_i": m.node_i, "node_j": m.node_j,
            "material": m.material, "section": m.section, "beta": m.beta,
            "releases_i": list(m.releases_i), "releases_j": list(m.releases_j),
            "group": m.group, "behavior": m.behavior,
        }
        del self.members[member_id]
        if record:
            self._push("delete_member", payload)

    def set_member_connectivity(self, member_id: int, node_i: int, node_j: int,
                                record: bool = True) -> None:
        if member_id not in self.members:
            raise ValueError(f"member {member_id} does not exist")
        m = self.members[member_id]
        if node_i not in self.nodes or node_j not in self.nodes:
            raise ValueError("endpoints must be existing nodes")
        old = (m.node_i, m.node_j)
        m.node_i = int(node_i)
        m.node_j = int(node_j)
        if record:
            self._push("set_member_connectivity", {
                "member_id": member_id, "old_node_i": old[0], "old_node_j": old[1],
                "new_node_i": node_i, "new_node_j": node_j,
            })

    def set_member_properties(self, member_id: int, material: Optional[str] = None,
                              section: Optional[str] = None, beta: Optional[float] = None,
                              group: Optional[str] = None,
                              record: bool = True, behavior: Optional[str] = None) -> None:
        if member_id not in self.members:
            raise ValueError(f"member {member_id} does not exist")
        m = self.members[member_id]
        changes = {}
        if material is not None:
            changes["material"] = (m.material, material)
            m.material = material
        if section is not None:
            changes["section"] = (m.section, section)
            m.section = section
        if beta is not None:
            changes["beta"] = (m.beta, beta)
            m.beta = float(beta)
        if group is not None:
            changes["group"] = (m.group, group)
            m.group = group
        if behavior is not None:
            if behavior not in ("frame","pin_ended","tension_only"):
                raise ValueError(f"Unsupported member behavior: {behavior}")
            changes["behavior"] = (m.behavior, behavior)
            m.behavior = behavior
        if record and changes:
            self._push("set_member_properties", {"member_id": member_id, "changes": changes})

    def set_member_releases(self, member_id: int, releases_i: Tuple[int, ...],
                            releases_j: Tuple[int, ...], record: bool = True) -> None:
        if member_id not in self.members:
            raise ValueError(f"member {member_id} does not exist")
        m = self.members[member_id]
        old_i, old_j = m.releases_i, m.releases_j
        m.releases_i = tuple(int(v) for v in releases_i)
        m.releases_j = tuple(int(v) for v in releases_j)
        if record:
            self._push("set_member_releases", {
                "member_id": member_id,
                "old_releases_i": list(old_i), "old_releases_j": list(old_j),
                "new_releases_i": list(m.releases_i), "new_releases_j": list(m.releases_j),
            })

    # ------------------------------------------------------------------ materials / sections
    def update_catalog_properties(self, kind, name, values, record=True):
        fields, library = (("E G density", self.materials) if kind == "material"
                           else ("A Iy Iz J", self.sections))
        entry = library[name]
        changes = {key: (getattr(entry,key), float(values[key])) for key in fields.split()
                   if key in values and getattr(entry,key)!=values[key]}
        if not changes:
            return
        for key, (_, value) in changes.items():
            setattr(entry,key,value)
        if record:
            self._push("update_catalog_properties", {"kind":kind,"name":name,"changes":changes})

    def add_material(self, name: str, E: float, G: float, density: float,
                     record: bool = True) -> None:
        self.materials[name] = Material(name, float(E), float(G), float(density))
        if record:
            self._push("add_material", {"name": name, "E": E, "G": G, "density": density})

    def add_section(self, name: str, A: float, Iy: float, Iz: float, J: float,
                    record: bool = True) -> None:
        self.sections[name] = Section(name, float(A), float(Iy), float(Iz), float(J))
        if record:
            self._push("add_section", {"name": name, "A": A, "Iy": Iy, "Iz": Iz, "J": J})

    # ------------------------------------------------------------------ supports
    def set_support(self, node_id: int, flags: Tuple[int, ...], record: bool = True) -> None:
        if node_id not in self.nodes:
            raise ValueError(f"node {node_id} does not exist")
        flags = tuple(int(v) for v in flags)
        if len(flags) != 6:
            raise ValueError("support flags must have 6 entries (UX UY UZ RX RY RZ)")
        old = self.supports.get(node_id, FREE)
        self.supports[node_id] = flags
        if record:
            self._push("set_support", {
                "node_id": node_id,
                "old_flags": list(old), "new_flags": list(flags),
            })

    def delete_support(self, node_id: int, record: bool = True) -> None:
        if node_id not in self.supports:
            raise ValueError(f"no support at node {node_id}")
        flags = self.supports.pop(node_id)
        if record:
            self._push("delete_support", {"node_id": node_id, "flags": list(flags)})

    # ------------------------------------------------------------------ loads
    def set_nodal_load(self, node_id: int, load: Tuple[float, ...], record: bool = True) -> None:
        if node_id not in self.nodes:
            raise ValueError(f"node {node_id} does not exist")
        load = tuple(float(v) for v in load)
        if len(load) != 6:
            raise ValueError("nodal load must have 6 entries (FX FY FZ MX MY MZ)")
        old = self.nodal_loads.get(node_id, (0.0,) * 6)
        self.nodal_loads[node_id] = load
        if record:
            self._push("set_nodal_load", {
                "node_id": node_id, "old_load": list(old), "new_load": list(load),
            })

    def delete_nodal_load(self, node_id: int, record: bool = True) -> None:
        if node_id not in self.nodal_loads:
            raise ValueError(f"no nodal load at node {node_id}")
        load = self.nodal_loads.pop(node_id)
        if record:
            self._push("delete_nodal_load", {"node_id": node_id, "load": list(load)})

    def calculate_self_weight(self) -> Dict[int, float]:
        """Calculate self-weight for all members based on material density and section area."""
        return {}

    def generate_self_weight(self, multiplier: float = 1.0) -> Dict[int, float]:
        """Generate automatic self-weight loads for all members.
        
        Calculates self-weight from material density, section area, and member length.
        Activates self-weight and deactivates any manually entered self-weight for the same members.
        Returns dict of member_id -> distributed_load (N/m).
        """
        self.self_weight_multiplier = multiplier
        self.self_weight_active = True
        weights: Dict[int, float] = {}
        gw = 9.81  # gravity m/s^2
        for mid, member in self.members.items():
            if mid not in self.self_weight_info:
                continue
            sw = self.self_weight_info[mid]
            if not sw.auto_generated:
                continue  # Skip manually assigned self-weight
            # Calculate member length from node coordinates
            ni, nj = member.node_i, member.node_j
            if ni not in self.nodes or nj not in self.nodes:
                continue
            xi, yi, zi = self.nodes[ni].coords()
            xj, yj, zj = self.nodes[nj].coords()
            length = math.sqrt((xj-xi)**2 + (yj-yi)**2 + (zj-zi)**2)
            if length == 0:
                continue
            # Get material density
            density = 7850.0  # default steel if material not found
            if member.material in self.materials:
                density = self.materials[member.material].density
            # Get section area
            area = 8.0e-3  # default if section not found
            if member.section in self.sections:
                area = self.sections[member.section].A
            # Calculate total weight: density * area * length * gravity * multiplier
            total_weight = density * area * length * multiplier * gw
            sw.calculated_weight = total_weight
            sw.section_area = area
            sw.member_length = length
            sw.material_density = density
            # Distributed load N/m
            sw.distributed_load = total_weight / length if length > 0 else 0.0
            weights[mid] = sw.distributed_load
            
            # Add uniform load to the member (global Z direction for gravity)
            self.add_uniform_load(mid, sw.distributed_load, 0.0, 0.0, "global", record=True)
        return weights

    def clear_self_weight(self) -> None:
        """Remove all automatic self-weight loads from the model."""
        self.self_weight_active = False
        # Remove uniform loads that were self-weight
        for mid in list(self.uniform_loads.keys()):
            # Check if this uniform load was self-weight
            if mid in self.self_weight_info:
                sw = self.self_weight_info[mid]
                if sw.auto_generated:
                    self.uniform_loads.pop(mid, None)
                    self._push("clear_self_weight", {"member_id": mid})
        self._mark_outdated()

    def clear_manual_self_weight(self) -> None:
        """Remove manually assigned self-weight, keeping automatic self-weight."""
        for mid in list(self.self_weight_info.keys()):
            sw = self.self_weight_info[mid]
            if not sw.auto_generated:
                # Remove any associated uniform loads
                if mid in self.uniform_loads:
                    self.uniform_loads.pop(mid, None)
                self.self_weight_info.pop(mid, None)
        self._mark_outdated()

    def add_load_case(self, name: str, category: str = "Dead") -> LoadCase:
        """Add a new load case.

        Args:
            name: Name of the load case
            category: Category (Dead, SDL, Live, Wind, Temperature, Seismic)

        Returns:
            The newly created LoadCase instance
        """
        from core.load_system import retired_case

        if retired_case(name, category, name):
            raise ValueError("This load category is retired.")
        if name in self.load_cases:
            raise ValueError(f"Load case '{name}' already exists")
        lc = LoadCase(name)
        lc.category = category
        self.load_cases[name] = lc
        return lc

    def remove_load_case(self, name: str) -> None:
        """Remove a load case and all its loads."""
        if name not in self.load_cases:
            return
        # Don't remove built-in cases
        built_in = {"DEAD", "SDL", "LIVE", "WIND", "TEMP", "SEISMIC", "CONSTR"}
        if name in built_in:
            return
        self.load_cases.pop(name, None)
        self._mark_outdated()

    def add_area_load(self, member_id: int, wx: float, wy: float, wz: float,
                       system: str = "global", distribution: str = "uniform", record: bool = True) -> None:
        """Add a distributed member load (area load equivalent).
        
        Args:
            member_id: Target member ID
            wx: Load in global X direction (or local x if local system)
            wy: Load in global Y direction
            wz: Load in global Z direction (typically gravity/self-weight direction)
            system: "global" or "local" coordinate system
            distribution: "uniform" or "triangulated"
            record: Whether to record for undo/redo
        """
        entry = (member_id, wx, wy, wz, system, distribution)
        self.area_loads[member_id] = (wx, wy, wz, system, distribution)
        if record:
            self._push("add_area_load", {"member_id": member_id, "wx": wx, "wy": wy, "wz": wz,
                                         "system": system, "distribution": distribution})
        else:
            self._notify("add_area_load", member_id=member_id)

    def clear_area_loads(self) -> None:
        """Remove all area loads from the model."""
        for mid in list(self.area_loads.keys()):
            self.area_loads.pop(mid, None)
            if mid in self.uniform_loads:
                self.uniform_loads.pop(mid, None)
        self._mark_outdated()

    def add_uniform_load(self, member_id: int, wx: float = 0.0, wy: float = 0.0,
                         wz: float = 0.0, system: str = "global", record: bool = True) -> None:
        if member_id not in self.members:
            raise ValueError(f"member {member_id} does not exist")
        entry = (int(member_id), float(wx), float(wy), float(wz), system)
        self.uniform_loads.append(entry)
        if record:
            self._push("add_uniform_load", {"member_id": member_id, "wx": wx, "wy": wy,
                                            "wz": wz, "system": system})

    def add_point_load(self, member_id: int, a: float, Px: float, Py: float, Pz: float,
                       system: str = "global", record: bool = True) -> None:
        if member_id not in self.members:
            raise ValueError(f"member {member_id} does not exist")
        entry = (int(member_id), float(a), float(Px), float(Py), float(Pz), system)
        self.point_loads.append(entry)
        if record:
            self._push("add_point_load", {"member_id": member_id, "a": a, "Px": Px,
                                          "Py": Py, "Pz": Pz, "system": system})

    # ------------------------------------------------------------------ inverse ops for undo
    def _apply_inverse(self, op: str, payload: dict) -> str:
        if op == "add_node":
            self.delete_node(payload["node_id"], record=False)
            return "delete_node"
        if op == "delete_node":
            nid = payload["node_id"]
            self.add_node(nid, payload["x"], payload["y"], payload["z"], record=False)
            for mid in payload.get("deleted_members", []):
                pass  # members were already re-added by their own undo entries
            return "add_node"
        if op == "move_node":
            self.move_node(payload["node_id"], payload["old_x"], payload["old_y"],
                           payload["old_z"], record=False)
            return "move_node"
        if op == "add_member":
            self.delete_member(payload["member_id"], record=False)
            return "delete_member"
        if op == "delete_member":
            self.add_member(payload["member_id"], payload["node_i"], payload["node_j"],
                            payload.get("material", DEFAULT_MATERIAL),
                            payload.get("section", DEFAULT_SECTION),
                            payload.get("beta", 0.0),
                            tuple(payload.get("releases_i", [0]*6)),
                            tuple(payload.get("releases_j", [0]*6)),
                            payload.get("group", ""), record=False, behavior=payload.get("behavior","frame"))
            return "add_member"
        if op == "set_member_connectivity":
            m = self.members[payload["member_id"]]
            m.node_i = payload["old_node_i"]
            m.node_j = payload["old_node_j"]
            return "set_member_connectivity"
        if op == "set_member_properties":
            m = self.members[payload["member_id"]]
            for key, (old_val, _new_val) in payload["changes"].items():
                setattr(m, key, old_val)
            return "set_member_properties"
        if op == "set_member_releases":
            m = self.members[payload["member_id"]]
            m.releases_i = tuple(payload["old_releases_i"])
            m.releases_j = tuple(payload["old_releases_j"])
            return "set_member_releases"
        if op == "update_catalog_properties":
            self.update_catalog_properties(payload["kind"],payload["name"],
                                           {key:old for key,(old,_) in payload["changes"].items()},record=False)
            return op
        if op == "add_material":
            self.materials.pop(payload["name"], None)
            return "delete_material"
        if op == "add_section":
            self.sections.pop(payload["name"], None)
            return "delete_section"
        if op == "set_support":
            if payload["new_flags"] == list(FREE):
                self.supports.pop(payload["node_id"], None)
            else:
                self.supports[payload["node_id"]] = tuple(payload["new_flags"])
            return "set_support"
        if op == "delete_support":
            self.supports[payload["node_id"]] = tuple(payload["flags"])
            return "add_support"
        if op == "set_nodal_load":
            self.nodal_loads[payload["node_id"]] = tuple(payload["old_load"])
            return "set_nodal_load"
        if op == "delete_nodal_load":
            self.nodal_loads[payload["node_id"]] = tuple(payload["load"])
            return "add_nodal_load"
        if op == "add_uniform_load":
            entry = (payload["member_id"], payload["wx"], payload["wy"],
                     payload["wz"], payload["system"])
            if entry in self.uniform_loads:
                self.uniform_loads.remove(entry)
            return "delete_uniform_load"
        if op == "add_point_load":
            entry = (payload["member_id"], payload["a"], payload["Px"], payload["Py"],
                     payload["Pz"], payload["system"])
            if entry in self.point_loads:
                self.point_loads.remove(entry)
            return "delete_point_load"
        return op

    def _apply(self, op: str, payload: dict, record: bool) -> None:
        if op == "add_node":
            self.add_node(payload["node_id"], payload["x"], payload["y"],
                          payload["z"], record=record)
        elif op == "delete_node":
            self.delete_node(payload["node_id"], record=record)
        elif op == "move_node":
            self.move_node(payload["node_id"], payload["new_x"], payload["new_y"],
                           payload["new_z"], record=record)
        elif op == "add_member":
            self.add_member(payload["member_id"], payload["node_i"], payload["node_j"],
                            payload.get("material", DEFAULT_MATERIAL),
                            payload.get("section", DEFAULT_SECTION),
                            payload.get("beta", 0.0),
                            tuple(payload.get("releases_i", [0]*6)),
                            tuple(payload.get("releases_j", [0]*6)),
                            payload.get("group", ""), record=record, behavior=payload.get("behavior","frame"))
        elif op == "delete_member":
            self.delete_member(payload["member_id"], record=record)
        elif op == "set_member_connectivity":
            self.set_member_connectivity(payload["member_id"], payload["new_node_i"],
                                         payload["new_node_j"], record=record)
        elif op == "set_member_properties":
            changes = payload["changes"]
            self.set_member_properties(
                payload["member_id"],
                material=changes.get("material", (None, None))[1] if "material" in changes else None,
                section=changes.get("section", (None, None))[1] if "section" in changes else None,
                beta=changes.get("beta", (None, None))[1] if "beta" in changes else None,
                group=changes.get("group", (None, None))[1] if "group" in changes else None,
                behavior=changes.get("behavior", (None, None))[1],
                record=record,
            )
        elif op == "set_member_releases":
            self.set_member_releases(payload["member_id"],
                                     tuple(payload["new_releases_i"]),
                                     tuple(payload["new_releases_j"]), record=record)
        elif op == "update_catalog_properties":
            self.update_catalog_properties(payload["kind"],payload["name"],
                                           {key:new for key,(_,new) in payload["changes"].items()},record=record)
        elif op == "add_material":
            self.add_material(payload["name"], payload["E"], payload["G"],
                              payload["density"], record=record)
        elif op == "add_section":
            self.add_section(payload["name"], payload["A"], payload["Iy"],
                             payload["Iz"], payload["J"], record=record)
        elif op == "set_support":
            self.set_support(payload["node_id"], tuple(payload["new_flags"]), record=record)
        elif op == "delete_support":
            self.delete_support(payload["node_id"], record=record)
        elif op == "set_nodal_load":
            self.set_nodal_load(payload["node_id"], tuple(payload["new_load"]), record=record)
        elif op == "delete_nodal_load":
            self.delete_nodal_load(payload["node_id"], record=record)
        elif op == "add_uniform_load":
            self.add_uniform_load(payload["member_id"], payload["wx"], payload["wy"],
                                  payload["wz"], payload["system"], record=record)
        elif op == "add_point_load":
            self.add_point_load(payload["member_id"], payload["a"], payload["Px"],
                                payload["Py"], payload["Pz"], payload["system"],
                                record=record)

    # ------------------------------------------------------------------ export for solver
    def solver_export(self):
        """Export the model in the frame3d solver input format.

        Returns (node_ids, index, members, materials, sections, supports,
        nodal_loads, uniform_loads, point_loads).
        """
        node_ids = sorted(self.nodes)
        index = {n: i for i, n in enumerate(node_ids)}
        members = []
        for mid in sorted(self.members):
            m = self.members[mid]
            members.append({
                "id": mid, "ni": m.node_i, "nj": m.node_j,
                "material": m.material, "section": m.section,
                "beta": m.beta,
                "releases_i": m.releases_i, "releases_j": m.releases_j,
            })
        return (node_ids, index, members, dict(self.materials), dict(self.sections),
                dict(self.supports), dict(self.nodal_loads),
                list(self.uniform_loads), list(self.point_loads))

    # ------------------------------------------------------------------ save / load
    def to_dict(self) -> dict:
        dashboard_loads = self.dashboard_loads
        if dashboard_loads is not None:
            from core.load_system import remove_retired_cases

            dashboard_loads, _ = remove_retired_cases(dashboard_loads)
        return {
            "version": 1,
            "dashboard_loads": dashboard_loads,
            "model_check_history": self.model_check_history,
            **({"project_metadata": self.project_metadata} if self.project_metadata else {}),
            "nodes": {str(n.node_id): [n.x, n.y, n.z] for n in self.nodes.values()},
            "members": {
                str(m.id): [m.node_i, m.node_j, m.material, m.section, m.beta,
                            list(m.releases_i), list(m.releases_j), m.group,
                            *([m.behavior] if m.behavior != "frame" else [])]
                for m in self.members.values()
            },
            "materials": {
                name: ([mat.E, mat.G, mat.density, mat.alpha] if mat.alpha is not None else [mat.E, mat.G, mat.density]) for name, mat in self.materials.items()
            },
            "sections": {
                name: [sec.A, sec.Iy, sec.Iz, sec.J] for name, sec in self.sections.items()
            },
            "supports": {str(n): list(f) for n, f in self.supports.items()},
            "nodal_loads": {str(n): list(l) for n, l in self.nodal_loads.items()},
            "uniform_loads": [list(u) for u in self.uniform_loads],
            "point_loads": [list(p) for p in self.point_loads],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "StructuralModel":
        model = cls()
        model.nodes = {}
        metadata = data.get("project_metadata")
        model.project_metadata = dict(metadata) if isinstance(metadata,dict) else {}
        model.dashboard_loads = data.get('dashboard_loads')
        model.model_check_history = data.get("model_check_history") or {}
        for nid, xyz in data.get("nodes", {}).items():
            model.nodes[int(nid)] = Node(int(nid), float(xyz[0]), float(xyz[1]), float(xyz[2]))
        model.members = {}
        for mid, vals in data.get("members", {}).items():
            mid = int(mid)
            model.members[mid] = Member(
                mid, int(vals[0]), int(vals[1]),
                material=vals[2], section=vals[3], beta=float(vals[4]),
                releases_i=tuple(vals[5]), releases_j=tuple(vals[6]),
                group=vals[7] if len(vals) > 7 else "",
                behavior=vals[8] if len(vals) > 8 else "frame",
            )
        model.materials = {}
        for name, vals in data.get("materials", {}).items():
            model.materials[name] = Material(name, float(vals[0]), float(vals[1]), float(vals[2]), float(vals[3]) if len(vals) > 3 and vals[3] is not None else None)
        model.sections = {}
        for name, vals in data.get("sections", {}).items():
            model.sections[name] = Section(name, float(vals[0]), float(vals[1]), float(vals[2]), float(vals[3]))
        model.supports = {int(n): tuple(f) for n, f in data.get("supports", {}).items()}
        model.nodal_loads = {int(n): tuple(l) for n, l in data.get("nodal_loads", {}).items()}
        model.uniform_loads = [tuple(u) for u in data.get("uniform_loads", [])]
        model.point_loads = [tuple(p) for p in data.get("point_loads", [])]
        model.revision = 0
        model._undo.clear()
        model._redo.clear()
        return model

    def save_json(self, path: str) -> None:
        with open(path, "w") as f:
            json.dump(self.to_dict(), f, indent=2)

    @classmethod
    def load_json(cls, path: str) -> "StructuralModel":
        with open(path, "r") as f:
            data = json.load(f)
        return cls.from_dict(data)

    def save_to_json(self, path: str) -> None:
        """Alias for :meth:`save_json` (dashboard call-site name)."""
        self.save_json(path)

    def load_from_json(self, path: str) -> None:
        """Replace this model's contents in place from a JSON file.

        Object identity is preserved so the viewport, editors and analysis
        engine that already reference this instance keep working.
        """
        other = type(self).load_json(path)
        self.nodes = other.nodes
        self.members = other.members
        self.materials = other.materials
        self.sections = other.sections
        self.supports = other.supports
        self.nodal_loads = other.nodal_loads
        self.uniform_loads = other.uniform_loads
        self.point_loads = other.point_loads
        self.results = other.results
        self.dashboard_loads = other.dashboard_loads
        self.model_check_history = other.model_check_history
        self.project_metadata = other.project_metadata
        self.area_loads = other.area_loads
        self.self_weight_info = other.self_weight_info
        self.self_weight_active = other.self_weight_active
        self._undo.clear()
        self._redo.clear()
        self._notify("load_model")

    # ------------------------------------------------------------------ validation / warnings
    def validation_report(self) -> List[str]:
        """Return human-readable validation warnings (not errors).

        Combines the original dashboard checks with NSCP 2015
        (C101-15, Vol. I, 7th Ed.) structural validation:

          1. Restraints correspond to explicitly supported DOFs
             (NSCP 2015 §104.3, §406.6.5.5)
          2. Member releases and connection idealisations match the model
             (NSCP 2015 §107.7.4, §404.10.2.1)
          3. Duplicate/disconnected nodes, zero-length members,
             invalid properties (geometry sanity)
          4. Instability, singularity or poor conditioning
             (NSCP 2015 §1043.1, §406.6.4.4)
          5. Stale results flag (NSCP 2015 §104.3)
        """
        warnings: List[str] = []
        if not self.nodes:
            warnings.append("Model is empty.")
            return warnings

        # --- original dashboard checks (kept for backward compatibility) ---
        unassigned_sec = [mid for mid, m in self.members.items()
                          if m.section == DEFAULT_SECTION]
        unassigned_mat = [mid for mid, m in self.members.items()
                          if m.material == DEFAULT_MATERIAL]
        if unassigned_sec:
            warnings.append(
                f"Sections unassigned for {len(unassigned_sec)} member(s) "
                f"(placeholder '{DEFAULT_SECTION}') — results are NOT analysis-grade.")
        if unassigned_mat:
            warnings.append(
                f"Materials unassigned for {len(unassigned_mat)} member(s) "
                f"(placeholder '{DEFAULT_MATERIAL}') — results are NOT analysis-grade.")
        if not self.supports:
            warnings.append("No supports defined — model is unstable / unconstrained.")
        if not self.nodal_loads and not self.uniform_loads and not self.point_loads:
            warnings.append("No loads defined — static solution will be trivially zero.")

        # --- NSCP 2015 validation (all five commands) ---
        from core.nscp_2015_validation import nscp_validation_messages
        warnings.extend(nscp_validation_messages(self))

        return warnings

    def is_analysis_ready(self) -> bool:
        if not self.nodes or not self.members:
            return False
        if not self.supports:
            return False
        for m in self.members.values():
            if m.section == DEFAULT_SECTION or m.material == DEFAULT_MATERIAL:
                return False
        return True
