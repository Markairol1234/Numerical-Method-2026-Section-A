"""Display unit system (metric / imperial).  The SOLVER always works in SI-like units (m, kN, kPa, kN/m3, degC, rad);
this module only converts what is shown to / typed by the user, and what is written into tables and reports.
Conversion factors come from units.py (exact definitions: 1 in = 25.4 mm, 1 lbf = 4.4482216152605 N, 1 kip = 1000 lbf, 1 ft = 12 in)."""
from __future__ import annotations

import math

from . import units as U

LENGTH = {"m": 1.0, "mm": 1e-3, "ft": U._M["ft"], "in": U._M["in"]}                   # metres per unit
FORCE = {"kN": 1.0, "N": 1e-3, "kip": U._KN["kip"], "lb": U._KN["lbf"]}                # kN per unit
STRESS = {"kPa": 1.0, "MPa": 1e3, "ksi": U.modulus(1.0, "ksi"), "psi": U.modulus(1.0, "psi")}   # kPa per unit

PRESETS = {
    "Metric (kN, m, mm)": dict(length="m", small="mm", force="kN", stress="MPa"),
    "Metric (N, mm)": dict(length="mm", small="mm", force="N", stress="MPa"),
    "Imperial (kip, ft, in)": dict(length="ft", small="in", force="kip", stress="ksi"),
    "Imperial (kip, in)": dict(length="in", small="in", force="kip", stress="ksi"),
    "Imperial (lb, in)": dict(length="in", small="in", force="lb", stress="psi"),
}
QUANTITIES = ("length", "small_length", "area", "inertia", "sect_modulus", "force", "moment", "dist_force", "area_load", "stress",
              "unit_weight", "rotation", "temperature", "ratio")
_DIGITS = {"length": 3, "small_length": 2, "area": 0, "inertia": 0, "sect_modulus": 0, "force": 2, "moment": 2, "dist_force": 3,
           "area_load": 3, "stress": 1, "unit_weight": 3, "rotation": 5, "temperature": 1, "ratio": 3}


class UnitSystem:
    def __init__(self, length="m", small="mm", force="kN", stress="MPa", name=""):
        if length not in LENGTH or small not in LENGTH or force not in FORCE or stress not in STRESS:
            raise ValueError("unknown unit")
        self.length, self.small, self.force, self.stress, self.name = length, small, force, stress, name

    @classmethod
    def preset(cls, name):
        return cls(name=name, **PRESETS[name])

    @property
    def is_imperial(self):
        return self.force in ("kip", "lb")

    def scale(self, q):
        """display value = solver value x scale(q)."""
        L, S, F, T = LENGTH[self.length], LENGTH[self.small], FORCE[self.force], STRESS[self.stress]
        return {"length": 1 / L, "small_length": 1 / S, "area": 1 / S ** 2, "inertia": 1 / S ** 4, "sect_modulus": 1 / S ** 3,
                "force": 1 / F, "moment": 1 / (F * L), "dist_force": L / F, "area_load": L ** 2 / F, "stress": 1 / T,
                "unit_weight": L ** 3 / F, "rotation": 1.0, "temperature": 1.8 if self.is_imperial else 1.0, "ratio": 1.0}[q]

    def label(self, q):
        L, S, F = self.length, self.small, self.force
        return {"length": L, "small_length": S, "area": f"{S}2", "inertia": f"{S}4", "sect_modulus": f"{S}3", "force": F,
                "moment": f"{F}\u00b7{L}", "dist_force": f"{F}/{L}", "area_load": f"{F}/{L}2", "stress": self.stress,
                "unit_weight": f"{F}/{L}3", "rotation": "rad", "temperature": "\u00b0F" if self.is_imperial else "\u00b0C", "ratio": ""}[q]

    def to_display(self, q, v):
        return v * self.scale(q)

    def from_display(self, q, v):
        return v / self.scale(q)

    def fmt(self, q, v, nd=None, unit=True):
        x = v * self.scale(q)
        if nd is None:
            nd = _DIGITS[q] if x == 0 else min(6, max(0, 4 - int(math.floor(math.log10(abs(x))))))
        s = f"{x:,.{nd}f}"
        lab = self.label(q)
        return f"{s} {lab}" if (unit and lab) else s

    def header(self, text, q):
        lab = self.label(q)
        return f"{text} [{lab}]" if lab else text

    def convert_tagged(self, v, tag):
        """Value that the code check stored as (value, 'MPa'|'mm2'|'mm'|'kN'|'kN*m'|'') in metric -> (value, label) in display units."""
        q = {"MPa": "stress", "mm2": "area", "mm": "small_length", "kN": "force", "kN*m": "moment"}.get(tag)
        if q is None:
            return v, tag
        si = {"MPa": 1e3, "mm2": 1e-6, "mm": 1e-3, "kN": 1.0, "kN*m": 1.0}[tag]     # tag -> solver unit
        return v * si * self.scale(q), self.label(q)

    def to_dict(self):
        return dict(length=self.length, small=self.small, force=self.force, stress=self.stress, name=self.name)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: d[k] for k in ("length", "small", "force", "stress") if k in d}, name=d.get("name", ""))

    def __repr__(self):
        return f"UnitSystem({self.name or ''} L={self.length} small={self.small} F={self.force} stress={self.stress})"
