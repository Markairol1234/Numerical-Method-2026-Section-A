"""core/load_system.py

Engineering load system for the Sydney Harbour Bridge model.

Design goals
------------
* Every load has a documented **magnitude, unit, direction, source and target**.
* Self-weight is derived from **actual material density x modelled section area x
  member length** (``w = rho * A * g``), never typed in by hand.
* Self-weight is included **exactly once** (automatic vs manual provenance).
* Area loads are resolved into **tributary member line loads** and equivalent
  **nodal loads**, with a traceable transfer path (area -> member -> joint ->
  support) and are then *converted* (never applied twice).
* Load cases and combinations are first-class objects, so the existing solver is
  called once per case and results are superposed for combinations (the solver is
  linear, so this preserves the original load definitions and never mutates them).

Engineering conventions
-----------------------
* **Units** — internal SI: force [N], force/length [N/m], force/area [Pa = N/m2],
  length [m], mass [kg], density [kg/m3].  User-entered units are converted on
  input through :data:`UNIT_FACTORS` (documented per entry).
* **Gravity** — ``g = 9.80665 m/s2`` acting on **global -Z** (the model's Z axis is
  vertical: deck z = 52 m, arch crown z = 134 m).
* **Solver load format** (see :mod:`analysis.frame3d_adapter`):
  - nodal: ``{node_id: (FX, FY, FZ, MX, MY, MZ)}`` global, [N, N.m]
  - uniform member: ``(member_id, wx, wy, wz, system)`` [N/m], ``system`` in
    ``{"global", "local"}``
  - member point: ``(member_id, a, Px, Py, Pz, system)`` [N], ``a`` in [m] from
    node *i*

Reference documents
-------------------
* **NSCP 2015** (C101-15) Volume 1 — *Loading and Combinations* (Chapter 2 sets
  load magnitude/combination philosophy; §203 strength/serviceability
  combinations are the defaults used by :meth:`LoadSystem.combinations`).
* Bridge-specific traffic loading: **AASHTO LRFD Bridge Design Specifications**
  (HL-93 / LRFD design truck + lane) is the governing bridge live-load model.
  NSCP 2015 contains no bridge lane-load model; floor loads from NSCP 2015 are
  **not** substituted for bridge traffic loading — the LIVE case here is a
  user-defined lane load and must be verified against AASHTO LRFD (or the
  governing bridge standard) before use.
* Wind, temperature, seismic: NSCP 2015 Chapters 2/4 and Part 2
  (Wind), §2.6 (Seismic) as applicable; values are user inputs.

Limitations (stated, not hidden)
--------------------------------
* No dynamic/impact amplification, no fatigue, no second-order effects.
* Wind pressure must be supplied by the user (no exposure/velocity-pressure
  engine here).
* Temperature is applied as a user-defined equivalent nodal load pattern; the
  solver has no direct thermal-DOF formulation.
* Seismic is static-equivalent only (no response spectrum).
"""

from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from core.structural_model import StructuralModel

# ---------------------------------------------------------------------------
# Constants / units
# ---------------------------------------------------------------------------
GRAVITY = 9.80665          # m/s2 (standard gravity)
DEFAULT_UNIT = "kN"

#: Conversion factors **to SI** (multiply a value in the given unit).
UNIT_FACTORS: Dict[str, Tuple[float, str]] = {
    # force
    "N": (1.0, "N"),
    "kN": (1.0e3, "N"),
    "kg": (GRAVITY, "N"),            # kgf -> N (documented: 1 kgf = 9.80665 N)
    "kip": (4.4482216152605e3, "N"),
    "N*m": (1.0, "N*m"),
    "kN*m": (1.0e3, "N*m"),
    # force per length
    "N/m": (1.0, "N/m"),
    "kN/m": (1.0e3, "N/m"),
    "kg/m": (GRAVITY, "N/m"),        # kgf/m -> N/m
    "kip/ft": (4.4482216152605e3 / 0.3048, "N/m"),
    # force per area
    "Pa": (1.0, "N/m2"),
    "kPa": (1.0e3, "N/m2"),
    "kN/m2": (1.0e3, "N/m2"),
    "N/mm2": (1.0e6, "N/m2"),
    "MPa": (1.0e6, "N/m2"),
    "kg/m2": (GRAVITY, "N/m2"),      # kgf/m2 -> N/m2
    "kip/ft2": (4.4482216152605e3 / 0.3048 ** 2, "N/m2"),
}

UNIT_GROUPS: Dict[str, Tuple[str, ...]] = {
    "force": ("N", "kN", "kg", "kip"),
    "moment": ("N*m", "kN*m"),
    "line": ("N/m", "kN/m", "kg/m", "kip/ft"),
    "area": ("Pa", "kPa", "kN/m2", "N/mm2", "MPa", "kg/m2", "kip/ft2"),
}


def to_si(value: float, unit: str) -> float:
    """Convert ``value`` expressed in ``unit`` to SI base units."""
    if unit not in UNIT_FACTORS:
        raise ValueError(
            f"unsupported unit {unit!r}; choose one of {sorted(UNIT_FACTORS)}")
    return float(value) * UNIT_FACTORS[unit][0]


def si_dimension(unit: str) -> str:
    """Return the SI dimension symbol for a supported unit."""
    if unit not in UNIT_FACTORS:
        raise ValueError(f"unsupported unit {unit!r}")
    return UNIT_FACTORS[unit][1]


# ---------------------------------------------------------------------------
# Load cases
# ---------------------------------------------------------------------------
#: Built-in case categories with the document basis for their factors.
CASE_CATEGORIES: Dict[str, str] = {
    "DEAD": "Modeled structural self-weight from density × area × gravity in global −Z. "
            "NSCP 2015 §§204.1–204.2 and ASCE 7-02 §§3.1–3.2 describe permanent weights.",
    "SDL": "Permanent weights not represented in member self-weight, including surfacing and fixed "
           "equipment. See NSCP 2015 §§204.1–204.2 and ASCE 7-02 §§3.1–3.3.",
    "LIVE": "Bridge users require separate roadway, railway, pedestrian and cycle load models as "
            "applicable. NSCP 2015 §205 and ASCE 7-02 Chapter 4 are general live-load references.",
    "WIND": "Wind using project-supplied pressure or documented bridge-study inputs.",
    "TEMPERATURE": "Uniform temperature change as initial member axial strain. "
                   "ASCE 7-02 §1.3.3 describes self-straining actions.",
    "CENTRIFUGAL": "Centrifugal force on curved alignment (AASHTO LRFD §3.6.5).",
    "SEISMIC": "Equivalent static seismic actions using project-supplied parameters.",
    "IMPACT": "Impact / dynamic allowance (AASHTO LRFD §3.6.2 IM).",
    "CUSTOM": "User-defined case.",
}

PRIMARY_LOAD_GROUPS = ("Dead", "SDL", "Live", "Wind", "Temp", "Seismic")
_LOAD_GROUP_ALIASES = {group.upper(): group for group in PRIMARY_LOAD_GROUPS}
_LOAD_GROUP_ALIASES.update(TEMPERATURE="Temp", CENTRIFUGAL="Live", IMPACT="Live")


def case_group(case):
    category = (case.category or "").strip().upper()
    prefix = case.id.upper().replace("-", "_").split("_", 1)[0]
    return _LOAD_GROUP_ALIASES.get(category) or _LOAD_GROUP_ALIASES.get(prefix, "Unclassified")


#: Strength / serviceability combination defaults.
#: Source: NSCP 2015 Volume 1 §203 (strength and serviceability load
#: combinations), which adopt the ASCE 7-10 format.  Factors are user-editable;
#: each entry records its source so no factor is applied undocumented.
DEFAULT_COMBINATIONS: Tuple[dict, ...] = (
    {"name": "LRFD-1 (strength, gravity)",
     "type": "strength",
     "factors": {"DEAD": 1.2, "SDL": 1.2, "LIVE": 1.6},
     "source": "NSCP 2015 §203.4 combination 1 (1.2D + 1.6L)"},
    {"name": "LRFD-2 (strength, with wind)",
     "type": "strength",
     "factors": {"DEAD": 1.2, "SDL": 1.2, "LIVE": 1.0, "WIND": 1.0},
     "source": "NSCP 2015 §203.4 (1.2D + 1.0L + 1.0W, L >= 0.5 factor basis)"},
    {"name": "LRFD-3 (strength, with seismic)",
     "type": "strength",
     "factors": {"DEAD": 1.2, "SDL": 1.2, "SEISMIC": 1.0},
     "source": "NSCP 2015 §203.4 (1.2D + 1.0E)"},
    {"name": "LRFD-4 (strength, uplift check)",
     "type": "strength",
     "factors": {"DEAD": 0.9, "SDL": 0.9, "WIND": 1.0},
     "source": "NSCP 2015 §203.4 (0.9D + 1.0W)"},
    {"name": "SERVICE-1 (serviceability, D+L)",
     "type": "service",
     "factors": {"DEAD": 1.0, "SDL": 1.0, "LIVE": 1.0},
     "source": "NSCP 2015 §203.3 serviceability (D + L)"},
    {"name": "SERVICE-2 (serviceability, D+0.5L)",
     "type": "service",
     "factors": {"DEAD": 1.0, "SDL": 1.0, "LIVE": 0.5},
     "source": "NSCP 2015 §203.3 serviceability (D + 0.5L)"},
)


def retired_case(key, category="", name=""):
    """Match retired keys and labels at the legacy import boundary."""
    retired = {"TRACTION", "CONSTRUCTION", "TRAFFIC", "ROADWAY_TRAFFIC", "PEDESTRIAN", "OTHER_BRIDGE_LOADS"}
    legacy_name = name.casefold()
    if key == "LIVE" and any(label in legacy_name for label in ("traffic", "pedestrian")):
        return True
    for value in (key, category, name):
        label = "_".join(str(value).strip().upper().replace("-", " ").replace("_", " ").split())
        if (label in retired or label.removesuffix("_LOADS").removesuffix("_LOAD") in retired
            or "BRAKING" in label.split("_")):
            return True
    return False


def remove_retired_cases(data):
    """Drop legacy cases and dependent entries without modifying the input."""
    cases = data.get("cases", {})
    retired = {key for key, case in cases.items()
               if retired_case(key, case.get("category", ""), case.get("name", ""))}

    def retained(key):
        return key not in retired and not retired_case(key)

    clean = dict(data, cases={key: case for key, case in cases.items() if retained(key)})
    for key in ("assignments", "thermal"):
        if key in data:
            clean[key] = [row for row in data[key] if retained(row["case_id"])]
    if "combinations" in data:
        clean["combinations"] = [combo for combo in data["combinations"]
                                 if all(retained(key) for key in combo.get("factors", {}))]
    return clean, retired


@dataclass
class LoadCase:
    """A named collection of load assignments."""

    id: str
    name: str
    category: str = "CUSTOM"
    description: str = ""
    self_weight: bool = False
    self_weight_factor: float = 1.0
    active: bool = True
    color: str = "#58a6ff"

    def basis(self) -> str:
        """Human-readable engineering basis for this case."""
        base = CASE_CATEGORIES.get(self.category, "User-defined case.")
        if self.self_weight:
            base += (" Self-weight included with factor "
                     f"{self.self_weight_factor:.3f}.")
        return base


@dataclass
class LoadAssignment:
    """One user-visible load assignment.

    ``kind`` is one of ``nodal``, ``member_uniform``, ``member_point``, ``area``.

    Provenance / double-count control
    ---------------------------------
    ``origin`` is ``"auto_self_weight"`` for loads generated from the member
    self-weight engine and ``"manual"`` for user entries.  ``includes_self_weight``
    marks a manual load that *already contains* structural self-weight, which
    excludes the matching automatic contribution for its target.

    ``status`` is ``"applied"`` (goes to the solver) or ``"converted"``
    (area load that has been resolved into member/nodal loads; the area itself is
    not applied again).
    """

    uid: str
    case_id: str
    kind: str
    label: str
    source: str
    magnitude: float          # SI: N, N/m or N/m2 depending on kind
    unit: str                 # original unit string (for reporting)
    direction: Tuple[float, float, float] = (0.0, 0.0, -1.0)
    system: str = "global"    # global | local
    target: Optional[int] = None            # node id or member id
    target_group: Optional[str] = None      # member group (line loads)
    target_members: List[int] = field(default_factory=list)
    includes_self_weight: bool = False
    origin: str = "manual"
    status: str = "applied"
    notes: str = ""
    meta: dict = field(default_factory=dict)   # region, tributary, transfer data
    created: float = field(default_factory=time.time)

    # ---------------------------------------------------------------- helpers
    def si_magnitude(self) -> float:
        """Magnitude already stored in SI (values are converted on input)."""
        return float(self.magnitude)

    def direction_unit(self) -> np.ndarray:
        d = np.asarray(self.direction, float)
        n = float(np.linalg.norm(d))
        if n < 1e-12:
            return np.array([0.0, 0.0, -1.0])
        return d / n

    def as_dict(self) -> dict:
        return {
            "uid": self.uid, "case_id": self.case_id, "kind": self.kind,
            "label": self.label, "source": self.source,
            "magnitude": self.magnitude, "unit": self.unit,
            "direction": list(self.direction), "system": self.system,
            "target": self.target, "target_group": self.target_group,
            "target_members": list(self.target_members),
            "includes_self_weight": self.includes_self_weight,
            "origin": self.origin, "status": self.status, "notes": self.notes,
            "meta": self.meta, "created": self.created,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "LoadAssignment":
        return cls(
            uid=str(d["uid"]), case_id=str(d["case_id"]), kind=str(d["kind"]),
            label=str(d.get("label", "")), source=str(d.get("source", "")),
            magnitude=float(d.get("magnitude", 0.0)),
            unit=str(d.get("unit", "kN")),
            direction=tuple(float(v) for v in d.get("direction",
                                                    (0.0, 0.0, -1.0))),
            system=str(d.get("system", "global")),
            target=d.get("target"), target_group=d.get("target_group"),
            target_members=[int(m) for m in d.get("target_members", [])],
            includes_self_weight=bool(d.get("includes_self_weight", False)),
            origin=str(d.get("origin", "manual")),
            status=str(d.get("status", "applied")),
            notes=str(d.get("notes", "")), meta=dict(d.get("meta", {})),
            created=float(d.get("created", time.time())),
        )

    def describe(self) -> str:
        """One-line engineering description (magnitude, unit, source, target)."""
        units = {"nodal": "kN", "nodal_moment": "kN*m", "member_point": "kN",
                 "member_uniform": "kN/m", "area": "kPa"}
        magnitude, unit = (self.magnitude, self.unit) if self.unit == "-" else (
            self.si_magnitude() / 1000, units.get(self.kind, self.unit))
        return (f"{self.label} | {magnitude:.3f} {unit} "
                f"{self.direction} ({self.system}) -> {self.target_desc()}"
                f" | {self.source}")

    def target_desc(self) -> str:
        if self.kind in ("nodal", "nodal_moment"):
            return f"node {self.target}"
        if self.kind in ("member_uniform", "member_point"):
            if self.target_members:
                return f"members {self.target_members[:6]}"
            return f"member {self.target}"
        if self.kind == "area":
            r = self.meta.get("region", {})
            return (f"area x[{r.get('x0')},{r.get('x1')}] "
                    f"y[{r.get('y0')},{r.get('y1')}] z={r.get('z')}")
        return self.kind


@dataclass
class TributaryResult:
    """Result of an area-load tributary / transfer computation."""

    area_uid: str
    region: dict
    load: float                    # N/m2
    direction: Tuple[float, float, float]
    two_way: bool
    supporting_members: List[int]
    member_loads: List[dict]       # per supporting member: L, width, w (N/m), ends
    nodal_loads: Dict[int, np.ndarray]   # equivalent joint loads (6 dof)
    transfer: List[dict]           # area -> member -> joint -> girder chain
    total_applied: float           # N (total transferred, for verification)
    method: str = ""

    def as_dict(self) -> dict:
        return {
            "area_uid": self.area_uid,
            "region": dict(self.region),
            "load": self.load,
            "direction": list(self.direction),
            "two_way": self.two_way,
            "supporting_members": list(self.supporting_members),
            "member_loads": [
                {k: (v if not isinstance(v, np.ndarray) else v.tolist())
                 for k, v in ml.items()} for ml in self.member_loads
            ],
            "nodal_loads": {str(k): v.tolist() for k, v in self.nodal_loads.items()},
            "transfer": self.transfer,
            "total_applied": self.total_applied,
            "method": self.method,
        }


# ---------------------------------------------------------------------------
# Load system
# ---------------------------------------------------------------------------
class LoadSystem:
    """Owns load cases, assignments, self-weight, tributary transfer, combos."""

    def __init__(self, model: StructuralModel,
                 on_change=None, notify=None) -> None:
        self.model = model
        self.on_change = on_change          # optional GUI refresh callback
        self._notify = notify               # optional status callback
        self.cases: Dict[str, LoadCase] = {}
        self.assignments: List[LoadAssignment] = []
        self.combinations: List[dict] = [dict(c) for c in DEFAULT_COMBINATIONS]
        self.tributary_results: Dict[str, TributaryResult] = {}
        self._counter = 0
        self.ensure_default_cases()

    # -------------------------------------------------------------- utilities
    def _uid(self, prefix: str = "L") -> str:
        self._counter += 1
        return f"{prefix}{self._counter:04d}"

    def _changed(self, message: str = "") -> None:
        """Mark results stale and refresh interested listeners."""
        try:
            self.model._notify("load_system_changed")
        except Exception:  # noqa: BLE001 - never break the model
            pass
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:  # noqa: BLE001
                pass
        if message and self._notify is not None:
            try:
                self._notify(message)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------ load cases
    def ensure_default_cases(self) -> None:
        """Create the standard case set if it is not already present."""
        defaults = (
            ("DEAD", "DEAD — structural self-weight", "DEAD"),
            ("SDL", "SDL — superimposed dead load", "SDL"),
            ("LIVE", "LIVE — static live load", "LIVE"),
            ("WIND", "WIND — wind pressure", "WIND"),
            ("TEMPERATURE", "TEMP — temperature change / gradient", "TEMPERATURE"),
            ("SEISMIC", "SEISMIC — static-equivalent earthquake", "SEISMIC"),
        )
        for cid, name, cat in defaults:
            if cid in self.cases:
                continue
            self.cases[cid] = LoadCase(
                id=cid, name=name, category=cat,
                description=CASE_CATEGORIES.get(cat, ""),
                self_weight=(cid == "DEAD"),
                self_weight_factor=1.0 if cid == "DEAD" else 0.0,
            )

    def add_case(self, name: str, category: str = "CUSTOM",
                 description: str = "", self_weight: bool = False) -> LoadCase:
        cid = name.strip().upper().replace(" ", "_") or self._uid("CASE")
        if retired_case(cid, category, name):
            raise ValueError('This load category is retired.')
        if cid in self.cases:
            raise ValueError(f'case {cid!r} already exists')
        case = LoadCase(id=cid, name=name, category=category,
                        description=description or CASE_CATEGORIES.get(category, ""),
                        self_weight=self_weight,
                        self_weight_factor=1.0 if self_weight else 0.0)
        self.cases[cid] = case
        self._changed(f"case {cid} added")
        return case

    def remove_case(self, case_id: str) -> None:
        if case_id not in self.cases:
            raise ValueError(f"unknown case {case_id!r}")
        self.assignments = [a for a in self.assignments if a.case_id != case_id]
        self.tributary_results = {
            k: v for k, v in self.tributary_results.items()
            if self._assignment(v.area_uid) is None
            or self._assignment(v.area_uid).case_id != case_id
        }
        del self.cases[case_id]
        self._changed(f"case {case_id} removed")

    def get_case(self, case_id: str) -> LoadCase:
        if case_id not in self.cases:
            raise ValueError(f"unknown case {case_id!r}")
        return self.cases[case_id]

    def active_cases(self) -> List[LoadCase]:
        return [c for c in self.cases.values() if c.active]

    # ------------------------------------------------------------ assignments
    def _assignment(self, uid: str) -> Optional[LoadAssignment]:
        for a in self.assignments:
            if a.uid == uid:
                return a
        return None

    def cases_of(self, assignment: LoadAssignment) -> LoadCase:
        return self.cases[assignment.case_id]

    def assignments_for(self, case_id: Optional[str] = None,
                        origin: Optional[str] = None) -> List[LoadAssignment]:
        out = self.assignments
        if case_id is not None:
            out = [a for a in out if a.case_id == case_id]
        if origin is not None:
            out = [a for a in out if a.origin == origin]
        return list(out)

    def add_assignment(self, case_id: str, kind: str, label: str, source: str,
                       magnitude: float, unit: str,
                       direction: Sequence[float] = (0.0, 0.0, -1.0),
                       system: str = "global",
                       target: Optional[int] = None,
                       target_group: Optional[str] = None,
                       target_members: Optional[Iterable[int]] = None,
                       includes_self_weight: bool = False,
                       notes: str = "", meta: Optional[dict] = None,
                       origin: str = "manual") -> LoadAssignment:
        """Create a load assignment, validating units/targets.

        ``magnitude`` is converted from ``unit`` to SI before storage so the
        solver always receives N, N/m or N/m2.
        """
        if case_id not in self.cases:
            raise ValueError(f"unknown case {case_id!r}")
        if kind not in ("nodal", "nodal_moment", "member_uniform", "member_point", "area"):
            raise ValueError(f"unsupported load kind {kind!r}")
        if system not in ("global", "local"):
            raise ValueError("system must be 'global' or 'local'")

        # --- unit dimension check per kind
        expected_dim = {"nodal": "N", "nodal_moment": "N*m", "member_uniform": "N/m",
                        "member_point": "N", "area": "N/m2"}[kind]
        if unit not in UNIT_FACTORS:
            raise ValueError(f"unsupported unit {unit!r}")
        if si_dimension(unit) != expected_dim:
            raise ValueError(
                f"unit {unit!r} has dimension {si_dimension(unit)!r}, "
                f"expected {expected_dim!r} for {kind}")

        magnitude_si = to_si(float(magnitude), unit)

        # --- target validation (reject silently-invalid input)
        if kind in ("nodal", "nodal_moment"):
            if target is None or int(target) not in self.model.nodes:
                raise ValueError(f"nodal load needs an existing node, got {target!r}")
            target = int(target)
        elif kind in ("member_uniform", "member_point"):
            members = [int(m) for m in (target_members or [])]
            if not members and target is not None:
                members = [int(target)]
            if not members and target_group:
                members = self.members_in_group(target_group)
            bad = [m for m in members if m not in self.model.members]
            if not members:
                raise ValueError(
                    f"{kind} load needs a member, member group or member list")
            if bad:
                raise ValueError(f"{kind} load references unknown members {bad[:5]}")
            target_members = members
            target = members[0]
        elif kind == "area":
            region = dict((meta or {}).get("region", {}))
            required = ("x0", "x1", "y0", "y1")
            missing = [k for k in required if k not in region]
            if missing:
                raise ValueError(f"area load region missing {missing}")
            if float(region["x1"]) <= float(region["x0"]):
                raise ValueError("area region x1 must exceed x0")
            if float(region["y1"]) <= float(region["y0"]):
                raise ValueError("area region y1 must exceed y0")

        a = LoadAssignment(
            uid=self._uid("LD"), case_id=case_id, kind=kind, label=label,
            source=source, magnitude=magnitude_si, unit=unit,
            direction=tuple(float(v) for v in direction), system=system,
            target=target, target_group=target_group,
            target_members=list(target_members or []),
            includes_self_weight=bool(includes_self_weight),
            origin=origin, status="applied", notes=notes,
            meta=dict(meta or {}),
        )
        self.assignments.append(a)
        self._changed(f"added {kind} load to {case_id}")
        return a

    def update_assignment(self, uid: str, **changes) -> LoadAssignment:
        """Update fields of an existing assignment (magnitude in SI)."""
        a = self._assignment(uid)
        if a is None:
            raise ValueError(f"unknown assignment {uid!r}")
        unit = changes.pop("unit", a.unit)
        mag = changes.pop("magnitude", a.magnitude)
        if "unit" in changes or "magnitude" in changes:
            # treat the given magnitude as expressed in ``unit``
            a.magnitude = to_si(float(mag), unit)
            a.unit = unit
        for key, value in changes.items():
            if hasattr(a, key):
                setattr(a, key, value)
        self._changed(f"updated {uid}")
        return a

    def remove_assignment(self, uid: str) -> None:
        a = self._assignment(uid)
        if a is None:
            raise ValueError(f"unknown assignment {uid!r}")
        self.assignments.remove(a)
        self.tributary_results.pop(uid, None)
        # drop derived member loads produced by a removed area load
        if a.kind == "area":
            self.assignments = [
                x for x in self.assignments
                if x.meta.get("derived_from") != uid
            ]
        self._changed(f"removed {uid}")

    def duplicate_assignment(self, uid: str, new_case: Optional[str] = None
                             ) -> LoadAssignment:
        a = self._assignment(uid)
        if a is None:
            raise ValueError(f"unknown assignment {uid!r}")
        copy = LoadAssignment.from_dict(a.as_dict())
        copy.uid = self._uid("LD")
        copy.case_id = new_case or a.case_id
        copy.label = f"{a.label} (copy)"
        copy.created = time.time()
        copy.meta = dict(a.meta)
        self.assignments.append(copy)
        self._changed(f"duplicated {uid} -> {copy.uid}")
        return copy

    def clear_case(self, case_id: str, include_self_weight: bool = True) -> int:
        """Remove all assignments of a case (self-weight included by default)."""
        before = len(self.assignments)
        self.assignments = [
            a for a in self.assignments
            if not (a.case_id == case_id and (include_self_weight or
                                              a.origin != "auto_self_weight"))
        ]
        for uid in list(self.tributary_results):
            a = self._assignment(uid)
            if a is None or a.case_id == case_id:
                self.tributary_results.pop(uid, None)
        removed = before - len(self.assignments)
        self._changed(f"cleared {removed} load(s) from {case_id}")
        return removed

    # ----------------------------------------------------------- member access
    def members_in_group(self, group: str) -> List[int]:
        return [mid for mid, m in self.model.members.items()
                if (m.group or "").upper() == group.upper()]

    def member_length(self, mid: int) -> float:
        m = self.model.members[mid]
        a, b = self.model.nodes[m.node_i], self.model.nodes[m.node_j]
        return float(np.linalg.norm(np.array(b.coords()) - np.array(a.coords())))

    def member_area(self, mid: int) -> float:
        m = self.model.members[mid]
        sec = self.model.sections.get(m.section)
        return float(sec.A) if sec is not None else 0.0

    def member_density(self, mid: int) -> float:
        m = self.model.members[mid]
        mat = self.model.materials.get(m.material)
        return float(mat.density) if mat is not None else 0.0

    # --------------------------------------------------------- self-weight
    def member_self_weight(self, mid: int) -> dict:
        """Self-weight of one member from its real geometry and material.

        ``w = rho * A * g`` [N/m]; total weight ``W = w * L`` [N].
        """
        if mid not in self.model.members:
            raise ValueError(f"unknown member {mid!r}")
        L = self.member_length(mid)
        A = self.member_area(mid)
        rho = self.member_density(mid)
        w = rho * A * GRAVITY
        return {
            "member_id": mid,
            "length_m": L,
            "area_m2": A,
            "density_kg_m3": rho,
            "line_load_N_per_m": w,
            "weight_N": w * L,
            "mass_kg": rho * A * L,
            "section": self.model.members[mid].section,
            "material": self.model.members[mid].material,
            "group": self.model.members[mid].group,
        }

    def total_self_weight(self, exclude_manual: bool = True) -> dict:
        """Total model self-weight and totals per member group."""
        per_group: Dict[str, float] = {}
        total = 0.0
        for mid in self.model.members:
            sw = self.member_self_weight(mid)
            if (exclude_manual and self._has_manual_self_weight(mid)):
                continue
            total += sw["weight_N"]
            g = sw["group"] or "UNASSIGNED"
            per_group[g] = per_group.get(g, 0.0) + sw["weight_N"]
        return {"total_N": total, "per_group_N": per_group}

    def _has_manual_self_weight(self, mid: int) -> bool:
        """True when a manual load on this member already includes self-weight."""
        for a in self.assignments:
            if a.origin == "manual" and a.includes_self_weight:
                if a.kind in ("member_uniform", "member_point") and \
                        a.target_members and mid in a.target_members:
                    return True
                if a.kind == "area" and \
                        mid in a.meta.get("covers_members", []):
                    return True
        return False

    def generate_self_weight(self, case_id: str = "DEAD",
                             factor: Optional[float] = None,
                             replace: bool = True) -> LoadAssignment:
        """Create (or refresh) the automatic self-weight assignment.

        The assignment is stored once per case (``origin="auto_self_weight"``);
        regenerating replaces it, so repeated analysis can never duplicate
        self-weight.  Members whose manual loads already include self-weight are
        excluded and reported in ``meta["excluded_members"]``.
        """
        case = self.get_case(case_id)
        if factor is None:
            factor = case.self_weight_factor or 1.0

        if replace:
            self.assignments = [a for a in self.assignments
                                if not (a.case_id == case_id and
                                        a.origin == "auto_self_weight")]

        excluded = [mid for mid in self.model.members
                    if self._has_manual_self_weight(mid)]
        detail = {}
        total_w = 0.0
        for mid in self.model.members:
            if mid in excluded:
                continue
            sw = self.member_self_weight(mid)
            detail[mid] = sw
            total_w += sw["weight_N"] * factor

        a = LoadAssignment(
            uid=self._uid("SW"), case_id=case_id, kind="member_uniform",
            label="Self-weight (rho*A*g)",
            source=("NSCP 2015 §203.3 dead load D — computed from assigned "
                    "material density x section area x member length x g "
                    f"(g = {GRAVITY} m/s2, global -Z)"),
            magnitude=factor, unit="-",          # factor multiplier, not a unit load
            direction=(0.0, 0.0, -1.0), system="global",
            target=None, target_members=list(self.model.members),
            includes_self_weight=False, origin="auto_self_weight",
            status="applied",
            notes=(f"Automatic self-weight. Total W = {total_w:.3e} N "
                   f"({total_w / 1.0e3:.1f} kN). "
                   f"Excluded (manual SW already includes it): {excluded or 'none'}"),
            meta={
                "factor": factor,
                "detail": {str(k): v for k, v in detail.items()},
                "excluded_members": excluded,
                "total_weight_N": total_w,
            },
        )
        self.assignments.append(a)
        self._changed(f"self-weight generated for {case_id} "
                      f"({total_w / 1.0e3:.1f} kN)")
        return a

    def remove_self_weight(self, case_id: str = "DEAD") -> None:
        """Delete the automatic self-weight assignment (deactivate)."""
        self.assignments = [
            a for a in self.assignments
            if not (a.case_id == case_id and a.origin == "auto_self_weight")
        ]
        self._changed(f"self-weight removed from {case_id}")

    def self_weight_table(self, case_id: str = "DEAD",
                          limit: int = 0) -> List[dict]:
        """Per-member self-weight rows (optionally limited) for display."""
        rows = []
        for mid in sorted(self.model.members):
            if self._has_manual_self_weight(mid):
                continue
            sw = self.member_self_weight(mid)
            sw["skipped"] = False
            rows.append(sw)
        for mid in sorted(self.model.members):
            if self._has_manual_self_weight(mid):
                sw = self.member_self_weight(mid)
                sw["skipped"] = True
                rows.append(sw)
        if limit:
            rows = rows[:limit]
        return rows

    # ------------------------------------------------- solver input per case
    def solver_loads(self, case_id: str) -> Tuple[Dict[int, Tuple[float, ...]],
                                                  List[tuple], List[tuple]]:
        """Return ``(nodal, uniform, point)`` solver inputs for one case.

        Self-weight is expanded here from real geometry (no double counting:
        members with manual self-weight are skipped, and area loads are not
        re-applied because they are stored as ``converted``).
        """
        case = self.get_case(case_id)
        nodal: Dict[int, Tuple[float, ...]] = {}
        uniform: List[tuple] = []
        point: List[tuple] = []

        for a in self.assignments:
            if a.case_id != case_id or a.status != "applied":
                continue
            # The automatic self-weight assignment is a *marker* record; its
            # load is expanded from real geometry below (never emitted twice).
            if a.origin == "auto_self_weight":
                continue

            if a.kind in ("nodal", "nodal_moment"):
                load = nodal.setdefault(int(a.target), (0.0,) * 6)
                vector = a.direction_unit() * a.si_magnitude()
                active_indices = range(3) if a.kind == "nodal" else range(3, 6)
                nodal[int(a.target)] = tuple(
                    value + vector[index % 3] if index in active_indices else value
                    for index, value in enumerate(load)
                )

            elif a.kind == "member_uniform":
                w = a.direction_unit() * a.si_magnitude()
                for mid in (a.target_members or ([a.target] if a.target else [])):
                    if int(mid) not in self.model.members:
                        continue
                    uniform.append((int(mid), float(w[0]), float(w[1]),
                                    float(w[2]), a.system))

            elif a.kind == "member_point":
                p = a.direction_unit() * a.si_magnitude()
                mid = int(a.target)
                if mid not in self.model.members:
                    continue
                L = self.member_length(mid)
                pos = float(a.meta.get("position", 0.5)) * L
                pos = min(max(pos, 0.0), L)
                point.append((mid, pos, float(p[0]), float(p[1]), float(p[2]),
                              a.system))

            elif a.kind == "area":
                # Area loads are resolved by compute_tributary(); the resulting
                # member loads are separate assignments with derived_from = uid.
                continue

        # ---- automatic self-weight (single source, never duplicated)
        if case.self_weight:
            sw = self._self_weight_assignment(case_id)
            factor = case.self_weight_factor if case.self_weight_factor else 1.0
            if sw is not None:
                factor = float(sw.meta.get("factor", factor))
            excluded = self._self_weight_excluded(case_id)
            for mid in self.model.members:
                if mid in excluded:
                    continue
                w = self.member_self_weight(mid)["line_load_N_per_m"] * factor
                uniform.append((int(mid), 0.0, 0.0, -w, "global"))

        return nodal, uniform, point

    def _self_weight_assignment(self, case_id: str) -> Optional[LoadAssignment]:
        for a in self.assignments:
            if a.case_id == case_id and a.origin == "auto_self_weight":
                return a
        return None

    def _self_weight_excluded(self, case_id: str) -> List[int]:
        sw = self._self_weight_assignment(case_id)
        if sw is None:
            return [mid for mid in self.model.members
                    if self._has_manual_self_weight(mid)]
        return [int(m) for m in sw.meta.get("excluded_members", [])]

    def apply_case_to_model(self, case_id: str) -> None:
        """Project one case onto the live model's solver load lists.

        The model's ``nodal_loads`` / ``uniform_loads`` / ``point_loads`` are
        **rebuilt** from the case (never appended), which is what prevents
        duplicate loads accumulating across repeated analyses.
        """
        nodal, uniform, point = self.solver_loads(case_id)
        self.model.nodal_loads = {int(k): tuple(float(v) for v in vec)
                                  for k, vec in nodal.items()}
        self.model.uniform_loads = [tuple(float(v) if isinstance(v, (int, float))
                                          else v for v in row)
                                    for row in uniform]
        self.model.point_loads = [tuple(float(v) if isinstance(v, (int, float))
                                        else v for v in row)
                                  for row in point]
        self.model._notify("load_case_applied", case=case_id)
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:  # noqa: BLE001
                pass

    def case_summary(self, case_id: str) -> dict:
        """Totals for one case (forces in N, moments in N.m)."""
        nodal, uniform, point = self.solver_loads(case_id)
        total_nodal = np.zeros(6)
        for vec in nodal.values():
            total_nodal += np.asarray(vec, float)
        line_total = 0.0
        for (_, wx, wy, wz, _sys) in uniform:
            pass  # per-member; summed below with lengths
        line_total_N = 0.0
        for (mid, wx, wy, wz, _sys) in uniform:
            if mid in self.model.members:
                line_total_N += math.sqrt(wx * wx + wy * wy + wz * wz) * \
                    self.member_length(mid)
        point_total_N = 0.0
        for (_mid, _a, px, py, pz, _sys) in point:
            point_total_N += math.sqrt(px * px + py * py + pz * pz)
        sw = self.total_self_weight() if case_id == "DEAD" else None
        return {
            "case": case_id,
            "nodal_count": len(nodal),
            "uniform_count": len(uniform),
            "point_count": len(point),
            "total_nodal_N": total_nodal.tolist(),
            "total_line_N": line_total_N,
            "total_point_N": point_total_N,
            "self_weight_N": (sw["total_N"] if sw else None),
            "self_weight_per_group_N": (sw["per_group_N"] if sw else None),
            "basis": self.get_case(case_id).basis(),
        }

    # ------------------------------------------------------- tributary areas
    def detect_deck_members(self, deck_z: float, z_tol: float = 1.5,
                            groups: Sequence[str] = ("FLOOR_BEAM",),
                            transverse: bool = True) -> List[int]:
        """Find members that directly support a deck at ``deck_z``.

        A member qualifies when its midpoint is within ``z_tol`` of the deck
        level and (for ``transverse=True``) its plan direction is predominantly
        transverse (|dy| > |dx|) — i.e. a floor beam spanning between the main
        trusses in this model.
        """
        out: List[int] = []
        for mid, m in self.model.members.items():
            if groups and (m.group or "").upper() not in {g.upper() for g in groups}:
                continue
            a, b = self.model.nodes[m.node_i], self.model.nodes[m.node_j]
            zm = 0.5 * (a.z + b.z)
            if abs(zm - deck_z) > z_tol:
                continue
            dx, dy = abs(b.x - a.x), abs(b.y - a.y)
            if transverse and dx >= dy:
                continue
            out.append(mid)
        return sorted(out)

    def compute_tributary(self, area_uid: str,
                          method: str = "one_way",
                          groups: Sequence[str] = ("FLOOR_BEAM",),
                          deck_z: Optional[float] = None,
                          z_tol: float = 1.5,
                          apply_to_case: bool = True) -> TributaryResult:
        """Resolve an area load into member line loads and joint loads.

        Method (documented):
          * ``one_way`` — the deck spans transversely between the floor beams.
            Each supporting beam receives ``q * tributary_width`` where the
            tributary width is half the distance to the neighbouring beam on
            each side (clipped to the loaded region).  This is the correct
            idealisation for the SHB deck plate spanning between transverse
            floor beams.
          * ``two_way_stiffness`` — the panel load is shared between the
            transverse (floor-beam) and longitudinal (deck-chord) directions in
            proportion to relative flexural stiffness ``EI/L`` of each
            direction (a grillage approximation; it is *not* a yield-line or
            code-based two-way distribution and is flagged as such).

        The returned ``member_loads`` are applied to the solver as
        ``member_uniform`` assignments tagged ``derived_from = area_uid``; the
        area assignment itself becomes ``status="converted"`` so the same load
        is never applied twice.
        """
        a = self._assignment(area_uid)
        if a is None:
            raise ValueError(f"unknown area load {area_uid!r}")
        if a.kind != "area":
            raise ValueError(f"assignment {area_uid} is not an area load")

        region = dict(a.meta.get("region", {}))
        x0, x1 = float(region["x0"]), float(region["x1"])
        y0, y1 = float(region["y0"]), float(region["y1"])
        z = float(region.get("z", deck_z if deck_z is not None else 52.0))
        q = a.si_magnitude()                      # N/m2
        direction = a.direction_unit()
        two_way = (method == "two_way_stiffness")
        region_area = (x1 - x0) * (y1 - y0)

        supporting = self.detect_deck_members(z, z_tol=z_tol, groups=groups)
        # keep only beams inside (or crossing) the loaded region in plan
        in_region: List[int] = []
        for mid in supporting:
            m = self.model.members[mid]
            na, nb = self.model.nodes[m.node_i], self.model.nodes[m.node_j]
            mx = 0.5 * (na.x + nb.x)
            my = 0.5 * (na.y + nb.y)
            if x0 - 1e-6 <= mx <= x1 + 1e-6 and y0 - 1e-6 <= my <= y1 + 1e-6:
                in_region.append(mid)
        if not in_region:
            # fall back to all detected deck members (region may be generous)
            in_region = supporting
        if not in_region:
            raise ValueError(
                f"no supporting members found for area load {area_uid} at "
                f"z={z} (groups={list(groups)}); check the deck level and group")

        # ---- tributary widths from member spacing (transverse beams)
        info = []
        for mid in in_region:
            m = self.model.members[mid]
            na, nb = self.model.nodes[m.node_i], self.model.nodes[m.node_j]
            px = 0.5 * (na.x + nb.x)
            py = 0.5 * (na.y + nb.y)
            info.append((mid, px, py, na, nb))
        info.sort(key=lambda t: t[1])      # sort along x (beam index direction)

        member_loads: List[dict] = []
        nodal_loads: Dict[int, np.ndarray] = {}
        transfer: List[dict] = []
        total_applied = 0.0
        share_total = 0.0

        # spacing-based tributary width in x for each beam
        widths: Dict[int, float] = {}
        for i, (mid, px, py, na, nb) in enumerate(info):
            left = info[i - 1][1] if i > 0 else x0
            right = info[i + 1][1] if i < len(info) - 1 else x1
            w_left = max(px - max(left, x0), 0.0)
            w_right = max(min(right, x1) - px, 0.0)
            widths[mid] = 0.5 * (w_left + w_right)

        # relative stiffness for the optional two-way split
        stiff_long = 0.0
        if two_way:
            for mid in self.model.members:
                if (self.model.members[mid].group or "").upper() != "DECK_CHORD":
                    continue
                sec = self.model.sections.get(self.model.members[mid].section)
                mat = self.model.materials.get(self.model.members[mid].material)
                if sec is None or mat is None:
                    continue
                L = max(self.member_length(mid), 1e-6)
                stiff_long += (mat.E * max(sec.Iy, sec.Iz)) / L

        for (mid, px, py, na, nb) in info:
            trib_w = widths.get(mid, 0.0)
            # clipped length of the beam inside the loaded region
            dx, dy = nb.x - na.x, nb.y - na.y
            L = math.hypot(dx, dy)
            if L <= 0:
                continue
            # fraction of the member inside y-range of the region
            ymin, ymax = min(na.y, nb.y), max(na.y, nb.y)
            y_lo, y_hi = max(ymin, y0), min(ymax, y1)
            frac = max(0.0, (y_hi - y_lo)) / L if ymax > ymin else 1.0
            L_eff = L * min(max(frac, 0.0), 1.0)
            if L_eff <= 0:
                continue

            share = 1.0
            if two_way and stiff_long > 0:
                sec = self.model.sections.get(self.model.members[mid].section)
                mat = self.model.materials.get(self.model.members[mid].material)
                if sec is not None and mat is not None:
                    stiff_t = (mat.E * max(sec.Iy, sec.Iz)) / max(L_eff, 1e-6) \
                        * len(in_region)
                    share = stiff_t / (stiff_t + stiff_long)
            w_line = q * trib_w * share                 # N/m on this beam
            total_w = w_line * L_eff
            total_applied += total_w
            share_total += share

            ends = []
            for node_id in (na.node_id, nb.node_id):
                f = np.zeros(6)
                f[:3] = direction * (w_line * L_eff / 2.0)
                nodal_loads[node_id] = nodal_loads.get(node_id, np.zeros(6)) + f
                ends.append((node_id, w_line * L_eff / 2.0))
            member_loads.append({
                "member_id": mid,
                "group": self.model.members[mid].group,
                "tributary_width_m": trib_w,
                "length_m": L_eff,
                "line_load_N_per_m": w_line,
                "total_N": total_w,
                "ends": ends,
            })
            # load path: beam -> its end joints -> longitudinal girders
            girders = []
            for node_id in (na.node_id, nb.node_id):
                for other in self.model.members.values():
                    if other.id == mid:
                        continue
                    if node_id not in (other.node_i, other.node_j):
                        continue
                    if (other.group or "").upper() in ("DECK_CHORD", "DECK_WEB"):
                        girders.append((node_id, other.id))
            transfer.append({
                "area_uid": area_uid,
                "member_id": mid,
                "tributary_width_m": trib_w,
                "line_load_N_per_m": w_line,
                "total_N": total_w,
                "joints": [e[0] for e in ends],
                "supporting_girders": girders,
            })

        method_label = (
            "one-way (deck spans transversely between floor beams; tributary "
            "width = half distance to adjacent beam)"
            if not two_way else
            "two-way by relative flexural stiffness (EI/L) — grillage "
            "approximation, NOT a yield-line/code two-way distribution")
        result = TributaryResult(
            area_uid=area_uid, region=region, load=q, direction=tuple(direction),
            two_way=two_way, supporting_members=[m for m, *_ in info],
            member_loads=member_loads, nodal_loads=nodal_loads,
            transfer=transfer, total_applied=total_applied,
            method=method_label,
        )
        self.tributary_results[area_uid] = result

        if apply_to_case:
            # remove any previous derived loads for this area, then add the new
            self.assignments = [x for x in self.assignments
                                if x.meta.get("derived_from") != area_uid]
            for ml in member_loads:
                self.assignments.append(LoadAssignment(
                    uid=self._uid("TR"), case_id=a.case_id, kind="member_uniform",
                    label=f"Tributary from {a.label}",
                    source=(f"Area load {a.label} transferred to member "
                            f"{ml['member_id']} (tributary width "
                            f"{ml['tributary_width_m']:.3f} m)"),
                    magnitude=ml["line_load_N_per_m"], unit="N/m",
                    direction=tuple(direction), system="global",
                    target=ml["member_id"], target_members=[ml["member_id"]],
                    origin="derived", status="applied",
                    notes=f"area uid {area_uid}",
                    meta={"derived_from": area_uid, "tributary_width_m":
                          ml["tributary_width_m"],
                          "equivalent_nodal_N": ml["total_N"]},
                ))
            a.status = "converted"
            a.meta["transfer"] = {
                "total_N": total_applied,
                "region_area_m2": region_area,
                "equiv_pressure_check": (total_applied / region_area
                                         if region_area > 0 else 0.0),
                "supporting_members": result.supporting_members,
                "method": method_label,
            }
            self._changed(f"tributary transfer applied for {area_uid} "
                          f"({total_applied / 1.0e3:.1f} kN)")
        return result

    # ---------------------------------------------------------- combinations
    def combination_loads(self, comb: dict) -> Tuple[Dict[int, Tuple[float, ...]],
                                                      List[tuple], List[tuple]]:
        """Superpose case load sets with a combination's factors.

        Factors are taken only from the documented ``source`` recorded on each
        combination; the underlying case definitions are never modified.
        """
        nodal: Dict[int, np.ndarray] = {}
        uniform: List[tuple] = []
        point: List[tuple] = []
        for case_id, factor in comb["factors"].items():
            if case_id not in self.cases:
                continue
            c_nodal, c_uniform, c_point = self.solver_loads(case_id)
            for nid, vec in c_nodal.items():
                v = np.asarray(nodal.get(nid, np.zeros(6)), float)
                nodal[nid] = v + np.asarray(vec, float) * float(factor)
            for row in c_uniform:
                uniform.append(tuple([row[0]] +
                                     [float(v) * float(factor) for v in row[1:4]] +
                                     [row[4]]))
            for row in c_point:
                point.append(tuple([row[0], row[1]] +
                                   [float(v) * float(factor) for v in row[2:5]] +
                                   [row[5]]))
        return ({k: tuple(float(v) for v in vec) for k, vec in nodal.items()},
                uniform, point)

    def apply_combination_to_model(self, comb_name: str) -> None:
        """Project a combination onto the model load lists (rebuild, not append)."""
        comb = next((c for c in self.combinations if c["name"] == comb_name), None)
        if comb is None:
            raise ValueError(f"unknown combination {comb_name!r}")
        nodal, uniform, point = self.combination_loads(comb)
        self.model.nodal_loads = {int(k): tuple(float(v) for v in vec)
                                  for k, vec in nodal.items()}
        self.model.uniform_loads = [tuple(row) for row in uniform]
        self.model.point_loads = [tuple(row) for row in point]
        self.model._notify("load_combination_applied", combination=comb_name,
                           source=comb["source"])
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------ persistence
    def to_dict(self) -> dict:
        return {
            "version": 1,
            "cases": {cid: {
                "id": c.id, "name": c.name, "category": c.category,
                "description": c.description, "self_weight": c.self_weight,
                "self_weight_factor": c.self_weight_factor,
                "active": c.active, "color": c.color,
            } for cid, c in self.cases.items()},
            "assignments": [a.as_dict() for a in self.assignments],
            "combinations": self.combinations,
        }

    @classmethod
    def from_dict(cls, model: StructuralModel, data: dict,
                  on_change=None, notify=None) -> "LoadSystem":
        ls = cls(model, on_change=on_change, notify=notify)
        ls.cases = {}
        default_combinations = data.get("combinations") or [dict(c) for c in DEFAULT_COMBINATIONS]
        data, _ = remove_retired_cases(dict(data,combinations=default_combinations))
        for cid, c in data["cases"].items():
            ls.cases[cid] = LoadCase(
                id=c["id"], name=c["name"], category=c.get("category", "CUSTOM"),
                description=c.get("description", ""),
                self_weight=bool(c.get("self_weight", False)),
                self_weight_factor=float(c.get("self_weight_factor", 0.0)),
                active=bool(c.get("active", True)),
                color=c.get("color", "#58a6ff"),
            )
        ls.assignments = [LoadAssignment.from_dict(a)
                          for a in data.get("assignments", [])]
        ls.combinations = data["combinations"]
        ls.ensure_default_cases()
        ls._counter = max((int(a.uid[2:]) for a in ls.assignments
                           if a.uid[2:].isdigit()), default=0)
        return ls

    def save_json(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2)

    @classmethod
    def load_json(cls, model: StructuralModel, path: str,
                  on_change=None, notify=None) -> "LoadSystem":
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return cls.from_dict(model, data, on_change=on_change, notify=notify)

    # -------------------------------------------------------------- reporting
    def report(self) -> str:
        """Full text report: cases, assignments, totals, transfer paths."""
        lines: List[str] = []
        lines.append("LOAD SYSTEM REPORT")
        lines.append("=" * 78)
        lines.append(f"gravity g = {GRAVITY} m/s2 acting on global -Z")
        lines.append("")
        sw = self.total_self_weight()
        lines.append("SELF-WEIGHT (rho * A * g, from modelled volume)")
        lines.append(f"  total = {sw['total_N'] / 1.0e3:,.1f} kN")
        for g, w in sorted(sw["per_group_N"].items()):
            lines.append(f"    {g:<18} {w / 1.0e3:>12,.1f} kN")
        lines.append("")
        for case in self.cases.values():
            summ = self.case_summary(case.id)
            lines.append(f"CASE {case.id} — {case.name}")
            lines.append(f"  basis: {case.basis()}")
            lines.append(f"  assignments: {len(self.assignments_for(case.id))}  "
                         f"nodal={summ['nodal_count']} "
                         f"line={summ['uniform_count']} "
                         f"point={summ['point_count']}")
            if case.id == "DEAD" and summ.get("self_weight_N"):
                lines.append(f"  self-weight: {summ['self_weight_N'] / 1.0e3:,.1f} kN")
            lines.append(f"  resultant nodal force: "
                         f"{np.array(summ['total_nodal_N']) / 1.0e3}")
            lines.append(f"  total member line load: {summ['total_line_N'] / 1.0e3:,.1f} kN")
            lines.append(f"  total member point load: {summ['total_point_N'] / 1.0e3:,.1f} kN")
            lines.append("")
        if self.assignments:
            lines.append("ASSIGNMENTS")
            for a in self.assignments:
                lines.append(f"  [{a.uid}] {a.case_id} {a.kind:<15} "
                             f"{a.describe()}")
                if a.kind == "area":
                    tr = a.meta.get("transfer")
                    if tr:
                        lines.append(
                            f"        transferred: {tr['total_N'] / 1.0e3:,.1f} kN "
                            f"to {len(tr['supporting_members'])} beam(s); "
                            f"method: {tr['method']}")
        lines.append("")
        lines.append("COMBINATIONS")
        for c in self.combinations:
            lines.append(f"  {c['name']} ({c['type']}): "
                         f"{', '.join(f'{k}={v:g}' for k, v in c['factors'].items())}")
            lines.append(f"      source: {c['source']}")
        return "\n".join(lines)

    def transfer_report(self, area_uid: str) -> str:
        """Traceable transfer path for one area load."""
        res = self.tributary_results.get(area_uid)
        if res is None:
            return f"no tributary result for {area_uid}"
        lines = [f"LOAD TRANSFER PATH — {area_uid}", "=" * 78,
                 f"region: {res.region}", f"pressure: {res.load / 1.0e3:.3f} kPa",
                 f"method: {res.method}", ""]
        lines.append("area -> supporting members -> joints -> girders")
        for t in res.transfer:
            lines.append(
                f"  member {t['member_id']:<5} w={t['line_load_N_per_m'] / 1.0e3:8.2f} kN/m "
                f"trib={t['tributary_width_m']:6.2f} m  "
                f"joints={t['joints']}  girders={t['supporting_girders'][:6]}")
        lines.append("")
        lines.append(f"total transferred: {res.total_applied / 1.0e3:,.1f} kN")
        return "\n".join(lines)
