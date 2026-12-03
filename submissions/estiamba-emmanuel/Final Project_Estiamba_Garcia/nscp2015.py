"""NSCP 2015 load procedures (wind Sec.207, seismic Sec.208) as SOLVER INPUT GENERATORS.

IMPORTANT - verification status (PDF p.11: 'Use an instructor-approved NSCP 2015 copy. Flag unverified code items.')
    Every constant, table value and equation below is recorded in CODE_REGISTER with verified=False, the reference
    it was taken from, and a note.  The formulas follow the ASCE 7-10-type wind procedure and the UBC-97-type static
    force procedure that the NSCP 2010/2015 chapters are based on.  They were entered from the author's knowledge of those
    documents, NOT from the instructor-approved NSCP 2015 copy.  Edit the register (or load a JSON override with
    load_register_overrides()) and set verified=True item by item after checking the approved copy; every report prints the
    list of still-unverified items.

APPLICABILITY: these are BUILDING procedures (rigid enclosed buildings / static force procedure with story weights).
    They are fully usable for the building test structures.  For the Golden Gate Bridge (suspension bridge) they do not
    apply as written - see applicability_warnings(); the bridge module must use an instructor-approved alternative
    (drag-based wind loads, site-specific seismic loads).
UNITS: m, kN, kPa, m/s.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

import numpy as np

from .model3d import Model3D, LoadCase, NodalLoad


# ============================================================================= code register
@dataclass
class CodeItem:
    key: str
    description: str
    value: object
    reference: str
    verified: bool = False
    note: str = ""
    cross_check: str = ""        # e.g. "agrees with secondary sources (not the primary code)"


def _items():
    R = "NSCP 2015 Sec.207 (ASCE 7-10 type) - to verify"
    S = "NSCP 2015 Sec.208 (UBC-97 type static force) - to verify"
    L = [
        CodeItem("wind.qz.coef", "velocity pressure qz = coef*Kz*Kzt*Kd*V^2 [N/m2, V in m/s]", 0.613, R),
        CodeItem("wind.Kz.z_min", "Kz is evaluated at no less than z = 15 ft", 4.572, R, note="m"),
        CodeItem("wind.Kz.coef", "Kz = 2.01 (z/zg)^(2/alpha)", 2.01, R),
        CodeItem("wind.exposure", "exposure constants {alpha, zg[m]}", {"B": [7.0, 365.76], "C": [9.5, 274.32], "D": [11.5, 213.36]}, R),
        CodeItem("wind.Kd", "directionality factor, buildings MWFRS", 0.85, R),
        CodeItem("wind.G", "gust-effect factor, rigid structure", 0.85, R),
        CodeItem("wind.Cp.windward", "external pressure coefficient, windward wall", 0.8, R),
        CodeItem("wind.Cp.leeward", "leeward wall Cp vs L/B: (L/B, Cp) pairs, linear interpolation", [[1.0, -0.5], [2.0, -0.3], [4.0, -0.2]], R),
        CodeItem("wind.GCpi", "internal pressure coefficient, enclosed building (+/-)", 0.18, R, note="cancels in the whole-building force"),
        CodeItem("wind.torsion.load_factor", "torsional case: fraction of full wind load", 0.75, R),
        CodeItem("wind.torsion.ecc", "torsional case: eccentricity as fraction of the plan dimension", 0.15, R),
        CodeItem("wind.importance", "importance factor multiplying the pressure (1.0 = none)", 1.0, R, note="user input; set per risk category of the approved copy"),
        CodeItem("seis.Ca", "Ca by zone factor Z and soil profile; entries are [coefficient, uses_Na]",
                 {"0.2": {"SA": [0.16, 0], "SB": [0.20, 0], "SC": [0.24, 0], "SD": [0.28, 0], "SE": [0.34, 0]},
                  "0.4": {"SA": [0.32, 1], "SB": [0.40, 1], "SC": [0.40, 1], "SD": [0.44, 1], "SE": [0.36, 1]}}, S),
        CodeItem("seis.Cv", "Cv by zone factor Z and soil profile; entries are [coefficient, uses_Nv]",
                 {"0.2": {"SA": [0.16, 0], "SB": [0.20, 0], "SC": [0.32, 0], "SD": [0.40, 0], "SE": [0.64, 0]},
                  "0.4": {"SA": [0.32, 1], "SB": [0.40, 1], "SC": [0.56, 1], "SD": [0.64, 1], "SE": [0.96, 1]}}, S),
        CodeItem("seis.R", "R and Omega0 by structural system {R, Omega0}",
                 {"steel SMRF": [8.5, 2.8], "steel OMRF": [4.5, 2.8], "steel SCBF": [6.4, 2.2], "steel OCBF": [5.6, 2.2],
                  "steel EBF": [7.0, 2.8], "concrete SMRF": [8.5, 2.8], "concrete IMRF": [5.5, 2.8], "concrete OMRF": [3.5, 2.8],
                  "concrete shear wall": [5.5, 2.8]}, S),
        CodeItem("seis.Ct", "Method A period coefficient Ct [SI, hn in m]: T = Ct*hn^(3/4)",
                 {"steel MRF": 0.0853, "concrete MRF / EBF": 0.0731, "all other": 0.0488}, S),
        CodeItem("seis.V.Cv", "V = Cv*I*W/(R*T)", 1.0, S),
        CodeItem("seis.V.max", "V <= 2.5*Ca*I*W/R", 2.5, S),
        CodeItem("seis.V.min", "V >= 0.11*Ca*I*W", 0.11, S),
        CodeItem("seis.V.min.zone4", "Zone 4: V >= 0.8*Z*Nv*I*W/R", 0.8, S),
        CodeItem("seis.Ft", "top force Ft = 0.07*T*V (<= 0.25 V), zero when T <= 0.7 s: [coef, cap, T_limit]", [0.07, 0.25, 0.7], S),
        CodeItem("seis.ecc", "accidental eccentricity, fraction of the plan dimension perpendicular to the force", 0.05, S),
        CodeItem("seis.orthogonal", "orthogonal-direction fraction (100% + 30%)", 0.30, S),
        CodeItem("seis.I", "seismic importance factor (user input)", 1.0, S, note="set per occupancy category of the approved copy"),
    ]
    return {i.key: i for i in L}


CODE_REGISTER: Dict[str, CodeItem] = _items()

# Cross-check performed by web search (secondary sources only: course notes, an NSCP-based wind-load worked example,
# the IISEE seismic-code summary).  The PRIMARY code (instructor-approved copy) is still required to set verified=True.
_SEC = "agrees with secondary sources (course notes / worked examples); primary NSCP 2015 text NOT checked"
for _k in ("wind.qz.coef", "wind.Kz.coef", "wind.exposure", "wind.Kd", "wind.G", "wind.Cp.windward", "wind.GCpi",
           "seis.V.Cv", "seis.V.max", "seis.V.min", "seis.V.min.zone4", "seis.Ft", "seis.Ct"):
    CODE_REGISTER[_k].cross_check = _SEC
CODE_REGISTER["wind.importance"].note = ("NSCP 2015 (ASCE 7-10 type) builds the risk category into the basic wind speed V "
                                         "(separate maps per risk category), so the pressure is NOT multiplied by an importance "
                                         "factor: keep 1.0 and take V for the right risk category (Figure 207A.5-1A/B/C).")
CODE_REGISTER["wind.Kz.z_min"].note = "m (about 4.6 m / 15 ft)"
CODE_REGISTER["seis.Ca"].cross_check = "Z=0.4,SD: Ca=0.44Na agrees with secondary sources; remaining entries not cross-checked"
CODE_REGISTER["seis.Cv"].cross_check = "Z=0.4,SD: Cv=0.64Nv agrees with secondary sources; remaining entries not cross-checked"
CODE_REGISTER["seis.R"].cross_check = "steel SMRF R=8.5 agrees with secondary sources; other systems not cross-checked"


def reg(key):
    return CODE_REGISTER[key].value


def unverified_items():
    return [i for i in CODE_REGISTER.values() if not i.verified]


def load_register_overrides(path):
    """JSON {key: {"value": ..., "verified": true, "note": "..."}} - applies values checked against the approved copy."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    for k, v in data.items():
        it = CODE_REGISTER[k]
        it.value = v.get("value", it.value)
        it.verified = bool(v.get("verified", it.verified))
        it.note = v.get("note", it.note)


def register_table():
    return [asdict(i) for i in CODE_REGISTER.values()]


def applicability_warnings(model: Model3D):
    w = []
    if any("cable" in (m.group or "").lower() or "suspender" in (m.group or "").lower() for m in model.members.values()):
        w.append("The model contains cables / suspenders: the NSCP 2015 building wind (Sec.207) and static seismic (Sec.208) "
                 "procedures do not cover suspension bridges. Use them only if the instructor approves, and state the idealisation.")
    if not model.levels:
        w.append("No story levels are defined (Model3D.add_level): story-based wind / seismic forces cannot be generated.")
    return w


# ============================================================================= helpers
def _level_data(model: Model3D):
    lv = sorted(model.levels, key=lambda l: l["y"])
    if not lv:
        raise ValueError("define story levels with Model3D.add_level() first")
    return lv


def _plan_dims(model: Model3D, lv):
    xs = [model.nodes[n].x for l in lv for n in l["nodes"]]
    zs = [model.nodes[n].z for l in lv for n in l["nodes"]]
    return max(xs) - min(xs), max(zs) - min(zs)


def _apply(model, level, Fx, Fz, Mt, case, notes):
    if level.get("master") is not None:
        case.loads.append(NodalLoad(level["master"], fx=Fx, fz=Fz, my=Mt))
    else:
        n = len(level["nodes"])
        for nid in level["nodes"]:
            case.loads.append(NodalLoad(nid, fx=Fx / n, fz=Fz / n))
        if Mt:
            notes.append(f"level {level['name']}: torsion not applied (no master node / diaphragm).")


DIRS = {"+X": (1, 0), "-X": (-1, 0), "+Z": (0, 1), "-Z": (0, -1)}


# ============================================================================= WIND (Sec. 207)
@dataclass
class WindInput:
    V: float                              # basic wind speed [m/s]  (site input - record its source)
    exposure: str = "B"
    Kzt: float = 1.0
    Kd: Optional[float] = None
    G: Optional[float] = None
    importance: Optional[float] = None
    enclosure: str = "enclosed"
    risk_category: str = "II"
    site: str = ""                        # project / site description
    source_V: str = "user input"
    height: Optional[float] = None        # mean roof height h [m]; default top level


def wind_Kz(z, exposure):
    alpha, zg = reg("wind.exposure")[exposure.upper()]
    z = max(z, reg("wind.Kz.z_min"))
    return reg("wind.Kz.coef") * (z / zg) ** (2.0 / alpha)


def wind_q(z, inp: WindInput):
    """velocity pressure [kPa]"""
    Kd = inp.Kd if inp.Kd is not None else reg("wind.Kd")
    return reg("wind.qz.coef") * wind_Kz(z, inp.exposure) * inp.Kzt * Kd * inp.V ** 2 / 1000.0


def wind_Cp_leeward(L_over_B):
    pts = reg("wind.Cp.leeward")
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return float(np.interp(L_over_B, xs, ys))


def wind_calculation(model: Model3D, inp: WindInput, direction="+X"):
    """Full MWFRS calculation table for one wind direction (PDF p.11 items: exposure/enclosure, coefficients,
    pressures, loaded areas, resultant forces)."""
    lv = _level_data(model)
    dX, dZ = _plan_dims(model, lv)
    fx, fz = DIRS[direction]
    B, Ld = (dZ, dX) if fx else (dX, dZ)              # B normal to wind, L along wind
    h = inp.height or lv[-1]["y"]
    G = inp.G if inp.G is not None else reg("wind.G")
    Iw = inp.importance if inp.importance is not None else reg("wind.importance")
    Cpw, Cpl = reg("wind.Cp.windward"), wind_Cp_leeward(Ld / B if B else 1.0)
    qh = wind_q(h, inp)
    p_lee = qh * G * Cpl * Iw                           # kPa (negative = suction)
    ys = [0.0] + [l["y"] for l in lv]
    rows, base, mom = [], 0.0, 0.0
    for k, l in enumerate(lv):
        below = (l["y"] - ys[k]) / 2.0
        above = (lv[k + 1]["y"] - l["y"]) / 2.0 if k + 1 < len(lv) else 0.0
        trib = below + above
        z = l["y"]
        qz = wind_q(z, inp)
        p_w = qz * G * Cpw * Iw
        F = (p_w - p_lee) * B * trib                  # windward push + leeward suction (internal pressure cancels)
        base += F; mom += F * l["y"]
        rows.append({"level": l["name"], "z": z, "Kz": wind_Kz(z, inp.exposure), "qz": qz, "p_windward": p_w,
                     "p_leeward": p_lee, "tributary_height": trib, "loaded_width": B, "area": B * trib, "force": F})
    return {"direction": direction, "B": B, "L": Ld, "h": h, "L/B": Ld / B if B else 0.0, "G": G, "Cp_windward": Cpw,
            "Cp_leeward": Cpl, "qh": qh, "exposure": inp.exposure, "enclosure": inp.enclosure, "V": inp.V, "Kzt": inp.Kzt,
            "Kd": inp.Kd if inp.Kd is not None else reg("wind.Kd"), "importance": Iw, "levels": rows,
            "base_shear": base, "overturning_moment": mom}


def make_wind_cases(model: Model3D, inp: WindInput, start_id=100, torsional=True, directions=("+X", "-X", "+Z", "-Z")):
    """-> list of LoadCase (category 'W').  Case 1 = full load; optional torsional cases = 75% load with +/-15% eccentricity."""
    lv = _level_data(model)
    cases, cid = [], start_id
    for d in directions:
        calc = wind_calculation(model, inp, d)
        fx, fz = DIRS[d]
        variants = [("", 1.0, 0.0)]
        if torsional:
            e = reg("wind.torsion.ecc") * calc["B"]
            f75 = reg("wind.torsion.load_factor")
            variants += [(" torsion+", f75, +e), (" torsion-", f75, -e)]
        for suffix, fac, ecc in variants:
            c = LoadCase(cid, f"W {d}{suffix}", "W", f"NSCP 2015 Sec.207 MWFRS, V={inp.V} m/s, exposure {inp.exposure}, {d}",
                         source="NSCP 2015 Sec.207 (UNVERIFIED constants)", verified=False)
            notes = []
            for row, l in zip(calc["levels"], lv):
                F = row["force"] * fac
                Mt = (fz * F * ecc * -1.0 + fx * F * ecc) if ecc else 0.0       # torque about +Y from force x eccentricity
                _apply(model, l, fx * F, fz * F, Mt, c, notes)
            if notes:
                c.description += " | " + "; ".join(sorted(set(notes)))
            cases.append(c); cid += 1
    return cases


# ============================================================================= SEISMIC (Sec. 208)
@dataclass
class SeismicInput:
    Z: float = 0.4
    soil: str = "SD"
    Na: float = 1.0
    Nv: float = 1.0
    I: Optional[float] = None
    system: str = "steel SMRF"
    Ct_class: str = "steel MRF"
    T: Optional[float] = None             # period override [s] (e.g. from a modal analysis)
    hn: Optional[float] = None
    weights: Optional[Dict[str, float]] = None   # level name -> seismic weight [kN]; None -> use model levels / self-weight
    site: str = ""


def estimate_level_weights(model: Model3D, categories=("D",), extra: Optional[Dict[str, float]] = None):
    """Seismic weight per level [kN] = member self-weight (if the case requests it) + the vertical component of every
    NODAL / MEMBER load in the listed categories (default dead load D), each member load split half-half to its end nodes,
    each node assigned to the nearest level, + extra per level (e.g. a % of live load).  An APPROXIMATION - state it."""
    from .model3d import MemberDistributedLoad, MemberPointLoad, NodalLoad
    lv = _level_data(model)
    w = {l["name"]: 0.0 for l in lv}

    def level_of(nid):
        y = model.nodes[nid].y
        return min(lv, key=lambda l: abs(l["y"] - y))["name"]

    for c in model.cases.values():
        if c.category not in categories:
            continue
        if c.self_weight_factor:
            for m in model.members.values():
                mat, sec = model.materials[m.material], model.sections[m.section]
                wm = c.self_weight_factor * mat.gamma * sec.A * model.member_length(m)
                w[level_of(m.i)] += wm / 2.0; w[level_of(m.j)] += wm / 2.0
        for l in c.loads:
            if isinstance(l, NodalLoad):
                w[level_of(l.node)] += -l.fy
            elif isinstance(l, MemberDistributedLoad) and l.coord == "global" and l.direction.upper() == "Y":
                m = model.members[l.member]
                tot = -l.magnitude * l.direction_factor * model.member_length(m) * (l.end - l.start)
                w[level_of(m.i)] += tot / 2.0; w[level_of(m.j)] += tot / 2.0
            elif isinstance(l, MemberPointLoad) and l.coord == "global" and l.direction.upper() == "Y":
                m = model.members[l.member]
                tot = -l.magnitude * l.direction_factor
                w[level_of(m.i)] += tot * (1 - l.location); w[level_of(m.j)] += tot * l.location
    for k, v in (extra or {}).items():
        w[k] += v
    return w


def seismic_Ca_Cv(inp: SeismicInput):
    zk = f"{inp.Z:.1f}"
    ca_c, ca_n = reg("seis.Ca")[zk][inp.soil]
    cv_c, cv_n = reg("seis.Cv")[zk][inp.soil]
    return ca_c * (inp.Na if ca_n else 1.0), cv_c * (inp.Nv if cv_n else 1.0)


def seismic_calculation(model: Model3D, inp: SeismicInput):
    lv = _level_data(model)
    I = inp.I if inp.I is not None else reg("seis.I")
    R, omega = reg("seis.R")[inp.system]
    hn = inp.hn or lv[-1]["y"]
    Ct = reg("seis.Ct")[inp.Ct_class]
    T = inp.T if inp.T else Ct * hn ** 0.75
    Ca, Cv = seismic_Ca_Cv(inp)
    wts = inp.weights or {l["name"]: (l["weight"] if l.get("weight") is not None else None) for l in lv}
    if any(v is None for v in wts.values()):
        est = estimate_level_weights(model)
        wts = {k: (est[k] if v is None else v) for k, v in wts.items()}
    W = sum(wts.values())
    V_cv = reg("seis.V.Cv") * Cv * I * W / (R * T)
    V_max = reg("seis.V.max") * Ca * I * W / R
    V_min = reg("seis.V.min") * Ca * I * W
    V_min4 = reg("seis.V.min.zone4") * inp.Z * inp.Nv * I * W / R if abs(inp.Z - 0.4) < 1e-9 else 0.0
    V = max(min(V_cv, V_max), V_min, V_min4)
    cf, cap, tlim = reg("seis.Ft")
    Ft = min(cf * T * V, cap * V) if T > tlim else 0.0
    sum_wh = sum(wts[l["name"]] * l["y"] for l in lv)
    rows, shear, mom = [], 0.0, 0.0
    for l in lv:
        Fx = (V - Ft) * wts[l["name"]] * l["y"] / sum_wh + (Ft if l is lv[-1] else 0.0)
        rows.append({"level": l["name"], "y": l["y"], "weight": wts[l["name"]], "w_h": wts[l["name"]] * l["y"], "force": Fx})
    for r in reversed(rows):
        shear += r["force"]; r["story_shear"] = shear
    for r in rows:
        mom += r["force"] * r["y"]
    return {"Z": inp.Z, "soil": inp.soil, "Na": inp.Na, "Nv": inp.Nv, "Ca": Ca, "Cv": Cv, "I": I, "R": R, "Omega0": omega,
            "system": inp.system, "T": T, "Ct": Ct, "hn": hn, "W": W, "V_formula": V_cv, "V_max": V_max, "V_min": V_min,
            "V_min_zone4": V_min4, "V": V, "Ft": Ft, "levels": rows, "overturning_moment": mom,
            "governing": ("max" if V_cv > V_max and V == V_max else "min" if V == max(V_min, V_min4) and V > min(V_cv, V_max) else "formula")}


def make_seismic_cases(model: Model3D, inp: SeismicInput, start_id=200, orthogonal=False, directions=("+X", "-X", "+Z", "-Z")):
    """-> LoadCase list (category 'E'): each direction with +/- accidental eccentricity (5%), optionally with 30% orthogonal."""
    lv = _level_data(model)
    calc = seismic_calculation(model, inp)
    dX, dZ = _plan_dims(model, lv)
    cases, cid = [], start_id
    for d in directions:
        fx, fz = DIRS[d]
        perp = dZ if fx else dX
        for sgn in (+1, -1):
            orth = [0.0] if not orthogonal else [reg("seis.orthogonal"), -reg("seis.orthogonal")]
            for o in orth:
                name = f"E {d} ecc{'+' if sgn > 0 else '-'}" + (f" & {o:+.1f}x({'Z' if fx else 'X'})" if o else "")
                c = LoadCase(cid, name, "E", f"NSCP 2015 Sec.208 static force procedure, V={calc['V']:.1f} kN, T={calc['T']:.3f} s",
                             source="NSCP 2015 Sec.208 (UNVERIFIED constants)", verified=False)
                notes = []
                for row, l in zip(calc["levels"], lv):
                    F = row["force"]
                    e = reg("seis.ecc") * perp * sgn
                    Mt = (-fz * F * e + fx * F * e)
                    Fx_ = fx * F + (o * F if fz else 0.0)
                    Fz_ = fz * F + (o * F if fx else 0.0)
                    _apply(model, l, Fx_, Fz_, Mt, c, notes)
                if notes:
                    c.description += " | " + "; ".join(sorted(set(notes)))
                cases.append(c); cid += 1
    return cases
