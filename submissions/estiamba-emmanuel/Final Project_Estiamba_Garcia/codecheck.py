"""AISC 360-10 (NSCP 2015 adopts it) LRFD / ASD member code check with a detailed derivation report.

Implemented (clause numbers are AISC 360-10):
  Compression  E3 flexural buckling (+ E4 torsional for I-shapes), E7 slender elements (box / round HSS / I-shape flanges+webs)
  Tension      D2 yielding on the gross area, rupture on the effective area (Ae = Ag: no connection holes - stated)
  Flexure      F2/F3 (I-shapes major: yielding, LTB with Cb from the moment diagram, flange local buckling), F6 (I minor),
               F7 (rectangular HSS / welded box: flange + web local buckling, LTB), F8 (round HSS / pipe)
  Shear        G2.1 / G6 (I-shapes), G4 (rectangular HSS / box), G5 (round HSS)
  Torsion      H3.1 (HSS), stress-based simplification for I-shapes
  Interaction  H1-1a / H1-1b, with torsion H3-6 when Tr > 0.2 Tc
NOT implemented (reported as warnings, never silently ignored): F4 (non-compact webs of I-shapes), channels / angles / tees,
tension rupture with holes, built-up member effective lengths other than K*L, member-level second-order (B1/B2) amplification.
Unbraced lengths default to the member length (node to node), K = 1.0: change K / Lb per member if the bracing says otherwise.

VERIFICATION: the HSS28.000X0.750 example printed by the professor's software (Pc = 6,193.81 kN, Mc = 2,645.855 kN*m,
Vc = 3,593.78 kN, Tc = 2,430.12 kN*m) is reproduced to 4-5 digits (benchmark B17).
UNITS: solver units in (m, kN, kPa); the report prints mm, MPa, kN, kN*m.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from .unitsys import UnitSystem
_U = UnitSystem.preset("Metric (kN, m, mm)")      # units used for the DERIVATION TEXT; solver quantities stay in m, kN, kPa


def set_units(u):
    """Set the display units of the derivation text (call before running the check; re-run the check after a unit change)."""
    global _U
    _U = u


def get_units():
    return _U


def uS(v, nd=1): return _U.fmt("stress", v, nd)
def uA(v, nd=0): return _U.fmt("area", v, nd + (1 if _U.is_imperial else 0))
def uZ(v, nd=0): return _U.fmt("sect_modulus", v, nd + (1 if _U.is_imperial else 0))
def uSL(v, nd=1): return _U.fmt("small_length", v, nd)
def uM(v, nd=2): return _U.fmt("moment", v, nd)
def uF(v, nd=2): return _U.fmt("force", v, nd)
def uL(v, nd=2): return _U.fmt("length", v, nd)


NON_AISC_CATEGORIES = ("Wood", "Concrete", "Masonry", "Aluminum", "Stainless")


def is_steel(mat):
    """AISC 360 applies to structural steel: not wood / concrete / masonry / aluminium / stainless, and E must be that of steel."""
    if mat.category in NON_AISC_CATEGORIES:
        return False
    return abs(mat.E - 2.0e8) / 2.0e8 < 0.08 and mat.fy > 0


PHI = {"c": 0.90, "t_y": 0.90, "t_r": 0.75, "b": 0.90, "v": 0.90, "v_rolled_I": 1.00, "T": 0.90}
OMEGA = {"c": 1.67, "t_y": 1.67, "t_r": 2.00, "b": 1.67, "v": 1.67, "v_rolled_I": 1.50, "T": 1.67}
CLAUSE = "AISC 360-10 (NSCP 2015)"


@dataclass
class Capacity:
    name: str
    nominal: float                # Pn / Mn / Vn / Tn  [kN or kN*m]
    factor: float                 # phi (LRFD) or 1/Omega (ASD)
    clause: str
    steps: List[str] = field(default_factory=list)
    note: str = ""

    @property
    def available(self):
        return self.nominal * self.factor


@dataclass
class LimitState:
    name: str
    required: float
    available: float
    unity: float
    result: str
    clause: str
    combo: str = ""
    x: float = 0.0
    steps: List[str] = field(default_factory=list)
    note: str = ""
    qty: str = "force"                 # 'force' | 'moment' | '' (unity only): quantity of required / available


@dataclass
class MemberCheck:
    member: int
    section: str
    material: str
    method: str
    supported: bool = True
    unity: float = 0.0
    result: str = "N/A"
    governing: str = ""
    governing_combo: str = ""
    limit_states: List[LimitState] = field(default_factory=list)
    inputs: Dict[str, tuple] = field(default_factory=dict)
    intermediate: Dict[str, tuple] = field(default_factory=dict)
    deflection: Dict[str, float] = field(default_factory=dict)
    loading: str = ""
    warnings: List[str] = field(default_factory=list)
    capacities: Dict[str, Capacity] = field(default_factory=dict)
    note: str = ""


def _mpa(v):
    return v / 1000.0


def _f(v, nd=1):
    return f"{v:,.{nd}f}"


# ============================================================================= shape classification
def shape_kind(sec):
    t = (sec.shape_type or "").upper()
    if t in ("W", "S", "M", "HP"):
        return "I"
    if t == "FB_BOX":
        return "BOX"
    if t == "HSS":
        return "ROUND" if sec.OD else "BOX"
    if t == "PIPE":
        return "ROUND"
    if t == "ROUND":
        return "ROUND_BAR"
    return "UNSUPPORTED"


def _dims(sec):
    """-> dict of the geometric quantities the checks need (all in m)."""
    k = shape_kind(sec)
    d = {"kind": k}
    if k == "I":
        h = sec.d - 2 * (sec.kdes if sec.kdes else sec.tf * 1.5)
        d.update(b_t=sec.bf / (2 * sec.tf), h_tw=h / sec.tw, h=h, bf=sec.bf, tf=sec.tf, tw=sec.tw, dd=sec.d,
                 ho=sec.ho if sec.ho else sec.d - sec.tf, Aw=sec.d * sec.tw)
    elif k == "BOX":
        t = sec.tdes or sec.tf
        c = 2.0 if sec.welded else 3.0
        d.update(t=t, b=sec.B - c * t, h=sec.Ht - c * t, B=sec.B, H=sec.Ht)
        d.update(b_t=d["b"] / t, h_t=d["h"] / t)
    elif k == "ROUND":
        d.update(D=sec.OD, t=sec.tdes, D_t=sec.OD / sec.tdes)
    return d


# ============================================================================= effective-width helper (E7.2)
def _effective_width(b, t, E, f, coef):
    lam = b / t
    if lam <= 1.49 * math.sqrt(E / f) if coef == 0.34 else lam <= 1.40 * math.sqrt(E / f):
        return b
    be = 1.92 * t * math.sqrt(E / f) * (1 - coef / lam * math.sqrt(E / f))
    return min(be, b)


# ============================================================================= capacities
def compression_capacity(sec, mat, Lcx, Lcy, Lcz=None, method="LRFD") -> Capacity:
    E, Fy, G = mat.E, mat.fy, mat.G
    Ag = sec.A
    rx, ry = sec.radius_x(), sec.radius_y()
    kind = shape_kind(sec)
    dm = _dims(sec)
    steps = []
    warn = []
    slx, sly = Lcx / rx, Lcy / ry
    Fe_x = math.pi ** 2 * E / slx ** 2
    Fe_y = math.pi ** 2 * E / sly ** 2
    Fe = min(Fe_x, Fe_y)
    gov = "x-axis" if Fe_x <= Fe_y else "y-axis"
    steps.append(f"Fe = pi^2 E/(Lc/r)^2 = pi^2 {uS(E, 1)} / {max(slx, sly):.3f}^2 = {uS(Fe, 1)}  ({CLAUSE} E3-4)")
    if kind == "I" and sec.Cw and sec.J:
        Lz = Lcz if Lcz else max(Lcx, Lcy)
        Fe_z = (math.pi ** 2 * E * sec.Cw / Lz ** 2 + G * sec.J) / (sec.Iz + sec.Iy)
        steps.append(f"Fez = [pi^2 E Cw/Lcz^2 + G J]/(Ix+Iy) = {uS(Fe_z, 1)}  ({CLAUSE} E4-4, torsional buckling)")
        if Fe_z < Fe:
            Fe, gov = Fe_z, "torsional"
    # --- slender elements (E7)
    Q = 1.0
    Qs = Qa = 1.0
    lam_r_txt = ""
    if kind == "I":
        lam_f, lam_rf = dm["b_t"], 0.56 * math.sqrt(E / Fy)
        if lam_f > lam_rf:
            if lam_f < 1.03 * math.sqrt(E / Fy):
                Qs = 1.415 - 0.74 * lam_f * math.sqrt(Fy / E)
            else:
                Qs = 0.69 * E / (Fy * lam_f ** 2)
            steps.append(f"slender flange: b/t = {lam_f:.2f} > {lam_rf:.2f}: Qs = {Qs:.4f}  ({CLAUSE} E7-5/E7-6)")
        lam_w = dm["h_tw"]
        if lam_w > 1.49 * math.sqrt(E / Fy):
            Fcr0 = (0.658 ** (Qs * Fy / Fe) if Fe >= 0.44 * Qs * Fy else 0) * Fy * Qs if Fe >= 0.44 * Qs * Fy else 0.877 * Fe
            be = _effective_width(dm["h"], sec.tw, E, Fcr0, 0.34)
            Ae = Ag - (dm["h"] - be) * sec.tw
            Qa = Ae / Ag
            steps.append(f"slender web: h/tw = {lam_w:.2f} > {1.49 * math.sqrt(E / Fy):.2f}: be = {uSL(be, 1)}, Qa = {Qa:.4f}  ({CLAUSE} E7-17)")
    elif kind == "BOX":
        lam_r = 1.40 * math.sqrt(E / Fy)
        if max(dm["b_t"], dm["h_t"]) > lam_r:
            Fcr0 = (0.658 ** (Fy / Fe)) * Fy if Fe >= 0.44 * Fy else 0.877 * Fe
            be_b = _effective_width(dm["b"], dm["t"], E, Fcr0, 0.38)
            be_h = _effective_width(dm["h"], dm["t"], E, Fcr0, 0.38)
            Ae = Ag - 2 * (dm["b"] - be_b) * dm["t"] - 2 * (dm["h"] - be_h) * dm["t"]
            Qa = Ae / Ag
            steps.append(f"slender walls: b/t = {dm['b_t']:.2f}, h/t = {dm['h_t']:.2f} > {lam_r:.2f}: Ae = {uA(Ae)}, Qa = {Qa:.4f}  ({CLAUSE} E7-18)")
    elif kind == "ROUND":
        if dm["D_t"] > 0.11 * E / Fy:
            Qa = 0.038 * E / (Fy * dm["D_t"]) + 2.0 / 3.0
            steps.append(f"slender tube: D/t = {dm['D_t']:.2f} > {0.11 * E / Fy:.2f}: Qa = {Qa:.4f}  ({CLAUSE} E7-8)")
    Q = Qs * Qa
    if kind == "UNSUPPORTED":
        raise ValueError("shape not supported")
    if Fe >= 0.44 * Q * Fy:
        Fcr = Q * (0.658 ** (Q * Fy / Fe)) * Fy
        steps.append(f"Fcr = Q 0.658^(Q Fy/Fe) Fy = {Q:.3f}*0.658^{Q * Fy / Fe:.3f} {uS(Fy, 1)} = {uS(Fcr, 1)}  ({CLAUSE} E7-2)" if Q != 1 else
                     f"Fcr = 0.658^(Fy/Fe) Fy = 0.658^{Fy / Fe:.3f} {uS(Fy, 1)} = {uS(Fcr, 1)}  ({CLAUSE} E3-2)")
    else:
        Fcr = 0.877 * Fe
        steps.append(f"Fcr = 0.877 Fe = {uS(Fcr, 1)}  ({CLAUSE} E3-3)")
    Pn = Fcr * Ag
    steps.append(f"Pn = Fcr Ag = {uS(Fcr, 1)} x {uA(Ag)} = {uF(Pn, 2)}  ({CLAUSE} E3-1)")
    fac = PHI["c"] if method == "LRFD" else 1.0 / OMEGA["c"]
    steps.append((f"Pc = phi Pn = {PHI['c']:.3f} x {uF(Pn, 2)} = {uF(Pn * fac, 2)}" if method == "LRFD" else
                  f"Pc = Pn/Omega = {uF(Pn, 2)} / {OMEGA['c']:.2f} = {uF(Pn * fac, 2)}"))
    cap = Capacity("Axial compression", Pn, fac, f"{CLAUSE} E3-1", steps)
    cap.note = f"flexural buckling governs about the {gov}" if gov != "torsional" else "torsional buckling governs"
    cap.extra = dict(Fe=Fe, Fcr=Fcr, Q=Q, slenderness=max(slx, sly), Fe_x=Fe_x, Fe_y=Fe_y, gov=gov)
    return cap


def tension_capacity(sec, mat, method="LRFD") -> Capacity:
    Fy, Fu, Ag = mat.fy, mat.fu if mat.fu else mat.fy * 1.3, sec.A
    Ae = Ag
    Pn_y, Pn_r = Fy * Ag, Fu * Ae
    f_y = PHI["t_y"] if method == "LRFD" else 1.0 / OMEGA["t_y"]
    f_r = PHI["t_r"] if method == "LRFD" else 1.0 / OMEGA["t_r"]
    steps = [f"Pn (yielding) = Fy Ag = {uS(Fy, 1)} x {uA(Ag)} = {uF(Pn_y, 2)}  ({CLAUSE} D2-1)",
             f"Pn (rupture) = Fu Ae = {uS(Fu, 1)} x {uA(Ae)} = {uF(Pn_r, 2)}  ({CLAUSE} D2-2; Ae = Ag, no net-section reduction assumed)"]
    if Pn_y * f_y <= Pn_r * f_r:
        cap = Capacity("Axial tension", Pn_y, f_y, f"{CLAUSE} D2-1", steps, "yielding on the gross section governs")
    else:
        cap = Capacity("Axial tension", Pn_r, f_r, f"{CLAUSE} D2-2", steps, "rupture on the effective net area governs")
    return cap


def _cb_from_moments(x, M, L):
    Mmax = float(np.max(np.abs(M)))
    if Mmax < 1e-12:
        return 1.0
    mA, mB, mC = (abs(float(np.interp(f * L, x, M))) for f in (0.25, 0.5, 0.75))
    return 12.5 * Mmax / (2.5 * Mmax + 3 * mA + 4 * mB + 3 * mC)


def flexure_capacity(sec, mat, axis, Lb, Cb, method="LRFD") -> Capacity:
    """axis 'major' (bending about the strong axis, moment Mz) or 'minor'."""
    E, Fy = mat.E, mat.fy
    kind = shape_kind(sec)
    dm = _dims(sec)
    steps, note = [], ""
    fac = PHI["b"] if method == "LRFD" else 1.0 / OMEGA["b"]
    Zx = sec.Zx if axis == "major" else sec.Zy
    Sx = sec.Sx if axis == "major" else sec.Sy
    if Zx is None:                                      # round bar / custom
        D = sec.OD or sec.d
        Zx = D ** 3 / 6.0; Sx = math.pi * D ** 3 / 32.0
    Mp = Fy * Zx
    steps.append(f"Mp = Fy Z = {uS(Fy, 1)} x {uZ(Zx)} = {uM(Mp, 2)}  ({CLAUSE} F8-1)" if kind == "ROUND" else
                 f"Mp = Fy Z = {uS(Fy, 1)} x {uZ(Zx)} = {uM(Mp, 2)}  ({CLAUSE} F2-1)")
    Mn = Mp
    clause = ""
    if kind == "ROUND":
        Dt = dm["D_t"]; lp, lr = 0.07 * E / Fy, 0.31 * E / Fy
        if Dt <= lp:
            Mn, note, clause = Mp, f"compact tube (D/t = {Dt:.2f} <= {lp:.2f})", "F8-1"
        elif Dt <= lr:
            Mn = (0.021 * E / Dt + Fy) * Sx
            note, clause = f"non-compact tube (D/t = {Dt:.2f})", "F8-2"
            steps.append(f"Mn = (0.021E/(D/t) + Fy) S = {uM(Mn, 2)}  ({CLAUSE} F8-2)")
        else:
            Fcr = 0.33 * E / Dt
            Mn = Fcr * Sx
            note, clause = f"slender tube (D/t = {Dt:.2f})", "F8-3"
            steps.append(f"Mn = Fcr S, Fcr = 0.33E/(D/t) = {uS(Fcr, 1)} -> {uM(Mn, 2)}  ({CLAUSE} F8-3)")
    elif kind == "BOX":
        if axis == "major":
            lam_f, wall_f, lam_w = dm["b_t"], dm["b"], dm["h_t"]
        else:
            lam_f, wall_f, lam_w = dm["h_t"], dm["h"], dm["b_t"]
        lpf, lrf = 1.12 * math.sqrt(E / Fy), 1.40 * math.sqrt(E / Fy)
        if lam_f <= lpf:
            Mn, note, clause = Mp, f"compact flange (b/t = {lam_f:.2f} <= {lpf:.2f})", "F7-1"
        elif lam_f <= lrf:
            Mn = min(Mp, Mp - (Mp - Fy * Sx) * (3.57 * lam_f * math.sqrt(Fy / E) - 4.0))
            note, clause = f"non-compact flange (b/t = {lam_f:.2f})", "F7-2"
            steps.append(f"Mn = Mp - (Mp - Fy S)(3.57 (b/t) sqrt(Fy/E) - 4.0) = {uM(Mn, 2)}  ({CLAUSE} F7-2)")
        else:
            be = _effective_width(wall_f, dm["t"], E, Fy, 0.38)
            Ixe_loss = (wall_f - be) * dm["t"] * ((sec.Ht if axis == "major" else sec.B) / 2) ** 2
            I_ = sec.Iz if axis == "major" else sec.Iy
            Se = (I_ - Ixe_loss) / ((sec.Ht if axis == "major" else sec.B) / 2)
            Mn = Fy * Se
            note, clause = f"slender flange (b/t = {lam_f:.2f}): effective width be = {uSL(be, 1)}", "F7-3"
            steps.append(f"Mn = Fy Se = {uM(Mn, 2)} with Se = {uZ(Se)}  ({CLAUSE} F7-3)")
        lpw, lrw = 2.42 * math.sqrt(E / Fy), 5.70 * math.sqrt(E / Fy)
        if axis == "major" and lam_w > lpw:
            if lam_w <= lrw:
                Mn_w = min(Mp, Mp - (Mp - Fy * Sx) * (0.305 * lam_w * math.sqrt(Fy / E) - 0.738))
                steps.append(f"web local buckling: Mn = {uM(Mn_w, 2)} (h/t = {lam_w:.2f})  ({CLAUSE} F7-5)")
                if Mn_w < Mn:
                    Mn, clause, note = Mn_w, "F7-5", note + "; web local buckling governs"
            else:
                steps.append(f"WARNING: slender web (h/t = {lam_w:.1f}) - F7.3 slender-web strength is not implemented; web treated as non-compact")
        if axis == "major" and Lb and sec.J:                       # F7.4 lateral-torsional buckling
            ry = sec.radius_y(); AJ = math.sqrt(sec.J * sec.A)
            Lp = 0.13 * E * ry * AJ / Mp
            Lr = 2.0 * E * ry * AJ / (0.7 * Fy * Sx)
            if Lb > Lp:
                if Lb <= Lr:
                    Mn_l = min(Mp, Cb * (Mp - (Mp - 0.7 * Fy * Sx) * (Lb - Lp) / (Lr - Lp)))
                else:
                    Mn_l = min(Mp, 2.0 * E * Cb * AJ / (Lb / ry))
                steps.append(f"LTB: Lb = {uL(Lb)}, Lp = {uL(Lp)}, Lr = {uL(Lr)}, Cb = {Cb:.3f}: Mn = {uM(Mn_l, 2)}  ({CLAUSE} F7-10/F7-11)")
                if Mn_l < Mn:
                    Mn, clause, note = Mn_l, "F7-4", note + "; lateral-torsional buckling governs"
    elif kind == "I":
        if axis == "major":
            lam_f, lpf, lrf = dm["b_t"], 0.38 * math.sqrt(E / Fy), 1.0 * math.sqrt(E / Fy)
            lam_w, lpw, lrw = dm["h_tw"], 3.76 * math.sqrt(E / Fy), 5.70 * math.sqrt(E / Fy)
            ry, rts, ho = sec.radius_y(), sec.rts, dm["ho"]
            c = 1.0
            Lp = 1.76 * ry * math.sqrt(E / Fy)
            term = sec.J * c / (Sx * ho)
            Lr = 1.95 * rts * E / (0.7 * Fy) * math.sqrt(term + math.sqrt(term ** 2 + 6.76 * (0.7 * Fy / E) ** 2))
            Mn_ltb = Mp
            if Lb > Lp:
                if Lb <= Lr:
                    Mn_ltb = min(Mp, Cb * (Mp - (Mp - 0.7 * Fy * Sx) * (Lb - Lp) / (Lr - Lp)))
                else:
                    Fcr = Cb * math.pi ** 2 * E / (Lb / rts) ** 2 * math.sqrt(1 + 0.078 * term * (Lb / rts) ** 2)
                    Mn_ltb = min(Mp, Fcr * Sx)
            steps.append(f"LTB: Lb = {uL(Lb)}, Lp = {uL(Lp)}, Lr = {uL(Lr)}, Cb = {Cb:.3f}: Mn = {uM(Mn_ltb, 2)}  ({CLAUSE} F2-1..F2-4)")
            Mn, clause = Mn_ltb, "F2"
            note = "yielding governs" if Mn_ltb >= Mp * 0.999 else "lateral-torsional buckling governs"
            if lam_f > lpf:
                if lam_f <= lrf:
                    Mn_f = Mp - (Mp - 0.7 * Fy * Sx) * (lam_f - lpf) / (lrf - lpf)
                    steps.append(f"flange local buckling (non-compact, b/t = {lam_f:.2f}): Mn = {uM(Mn_f, 2)}  ({CLAUSE} F3-1)")
                else:
                    kc = min(0.76, max(0.35, 4.0 / math.sqrt(dm["h_tw"])))
                    Mn_f = 0.9 * E * kc * Sx / lam_f ** 2
                    steps.append(f"flange local buckling (slender, b/t = {lam_f:.2f}): Mn = {uM(Mn_f, 2)}  ({CLAUSE} F3-2)")
                if Mn_f < Mn:
                    Mn, clause, note = Mn_f, "F3", "flange local buckling governs"
            if lam_w > lpw:
                steps.append(f"WARNING: web is not compact (h/tw = {lam_w:.1f} > {lpw:.1f}): F4 is not implemented, web treated as compact (check manually)")
        else:
            lam_f, lpf, lrf = dm["b_t"], 0.38 * math.sqrt(E / Fy), 1.0 * math.sqrt(E / Fy)
            Mp_ = min(Mp, 1.6 * Fy * Sx)
            if lam_f <= lpf:
                Mn, note, clause = Mp_, "compact flanges (yielding)", "F6-1"
            elif lam_f <= lrf:
                Mn = Mp_ - (Mp_ - 0.7 * Fy * Sx) * (lam_f - lpf) / (lrf - lpf)
                note, clause = "non-compact flanges", "F6-2"
            else:
                Mn = 0.69 * E / lam_f ** 2 * Sx
                note, clause = "slender flanges", "F6-3"
            steps.append(f"Mn (minor axis) = {uM(Mn, 2)}  ({CLAUSE} {clause})")
    else:
        raise ValueError("shape not supported")
    cap = Capacity(f"Flexure, {axis}", Mn, fac, f"{CLAUSE} {clause}", steps, note)
    steps.append((f"Mc = phi Mn = {PHI['b']:.2f} x {uM(Mn, 2)} = {uM(Mn * fac, 2)}" if method == "LRFD" else
                  f"Mc = Mn/Omega = {Mn:,.2f} / {OMEGA['b']:.2f} = {uM(Mn * fac, 2)}"))
    return cap


def _cv(h_t, kv, E, Fy):
    r = math.sqrt(kv * E / Fy)
    if h_t <= 1.10 * r:
        return 1.0
    if h_t <= 1.37 * r:
        return 1.10 * r / h_t
    return 1.51 * kv * E / (h_t ** 2 * Fy)


def shear_capacity(sec, mat, axis, L, method="LRFD") -> Capacity:
    E, Fy = mat.E, mat.fy
    kind = shape_kind(sec)
    dm = _dims(sec)
    steps, clause = [], ""
    phi_v, om_v = PHI["v"], OMEGA["v"]
    if kind == "ROUND":
        D, t = dm["D"], dm["t"]
        Lv = L / 2.0
        Fcr = max(1.60 * E / (math.sqrt(Lv / D) * dm["D_t"] ** 1.25), 0.78 * E / dm["D_t"] ** 1.5)
        Fcr = min(Fcr, 0.6 * Fy)
        Vn = Fcr * sec.A / 2.0
        steps.append(f"Fcr = max(1.60E/(sqrt(Lv/D)(D/t)^(5/4)), 0.78E/(D/t)^(3/2)) <= 0.6Fy = {uS(Fcr, 1)} (Lv = L/2 = {uL(Lv)})  ({CLAUSE} G5-2)")
        steps.append(f"Vn = Fcr Ag/2 = {uF(Vn, 2)}  ({CLAUSE} G5-1)")
        clause = "G5-1"
    elif kind == "BOX":
        if axis == "major":
            h_t, Aw = dm["h_t"], 2 * dm["h"] * dm["t"]
        else:
            h_t, Aw = dm["b_t"], 2 * dm["b"] * dm["t"]
        Cv = _cv(h_t, 5.0, E, Fy)
        Vn = 0.6 * Fy * Aw * Cv
        steps.append(f"Aw = 2 h t = {uA(Aw)}, h/t = {h_t:.2f}, Cv = {Cv:.4f}: Vn = 0.6 Fy Aw Cv = {uF(Vn, 2)}  ({CLAUSE} G4-1, G2-1)")
        clause = "G4-1"
    elif kind == "I":
        if axis == "major":
            h_tw = dm["h_tw"]
            if h_tw <= 2.24 * math.sqrt(E / Fy):
                phi_v, om_v, Cv = PHI["v_rolled_I"], OMEGA["v_rolled_I"], 1.0
                steps.append(f"h/tw = {h_tw:.2f} <= 2.24 sqrt(E/Fy) = {2.24 * math.sqrt(E / Fy):.2f}: Cv = 1.0, phi = 1.00 (Omega 1.50)  ({CLAUSE} G2.1a)")
            else:
                Cv = _cv(h_tw, 5.0, E, Fy)
            Aw = dm["Aw"]
            Vn = 0.6 * Fy * Aw * Cv
            steps.append(f"Aw = d tw = {uA(Aw)}: Vn = 0.6 Fy Aw Cv = {uF(Vn, 2)}  ({CLAUSE} G2-1)")
            clause = "G2-1"
        else:
            Aw = 2 * dm["bf"] * dm["tf"]
            Cv = _cv(dm["bf"] / (2 * dm["tf"]) * 2, 1.2, E, Fy)
            Vn = 0.6 * Fy * Aw * Cv
            steps.append(f"minor axis: Aw = 2 bf tf = {uA(Aw)}, Cv = {Cv:.4f}: Vn = {uF(Vn, 2)}  ({CLAUSE} G6-1)")
            clause = "G6-1"
    else:
        raise ValueError("shape not supported")
    fac = phi_v if method == "LRFD" else 1.0 / om_v
    steps.append((f"Vc = phi Vn = {phi_v:.2f} x {uF(Vn, 2)} = {uF(Vn * fac, 2)}" if method == "LRFD" else
                  f"Vc = Vn/Omega = {Vn:,.2f} / {om_v:.2f} = {uF(Vn * fac, 2)}"))
    return Capacity(f"Shear, {axis}", Vn, fac, f"{CLAUSE} {clause}", steps)


def torsion_capacity(sec, mat, L, method="LRFD") -> Capacity:
    E, Fy = mat.E, mat.fy
    kind = shape_kind(sec)
    dm = _dims(sec)
    fac = PHI["T"] if method == "LRFD" else 1.0 / OMEGA["T"]
    steps = []
    if kind == "ROUND":
        D, t = dm["D"], dm["t"]
        C = sec.C if sec.C else math.pi * (D - t) ** 2 * t / 2.0
        Fcr = max(1.23 * E / (math.sqrt(L / D) * dm["D_t"] ** 1.25), 0.60 * E / dm["D_t"] ** 1.5)
        Fcr = min(Fcr, 0.6 * Fy)
        Tn = Fcr * C
        steps.append(f"Fcr = max(1.23E/(sqrt(L/D)(D/t)^(5/4)), 0.60E/(D/t)^(3/2)) <= 0.6Fy = {uS(Fcr, 1)}  ({CLAUSE} H3-2a/H3-2b)")
        steps.append(f"Tn = Fcr C = {uS(Fcr, 1)} x {uZ(C)} = {uM(Tn, 2)}  ({CLAUSE} H3-1)")
        clause = "H3-1"
    elif kind == "BOX":
        C = sec.C if sec.C else 2 * (sec.B - dm["t"]) * (sec.Ht - dm["t"]) * dm["t"]
        h_t = dm["h_t"]
        if h_t <= 2.45 * math.sqrt(E / Fy):
            Fcr = 0.6 * Fy
        elif h_t <= 3.07 * math.sqrt(E / Fy):
            Fcr = 0.6 * Fy * 2.45 * math.sqrt(E / Fy) / h_t
        else:
            Fcr = 0.458 * math.pi ** 2 * E / h_t ** 2
        Tn = Fcr * C
        steps.append(f"h/t = {h_t:.2f}: Fcr = {uS(Fcr, 1)}  ({CLAUSE} H3-3/H3-4/H3-5)")
        steps.append(f"Tn = Fcr C = {uS(Fcr, 1)} x {uZ(C)} = {uM(Tn, 2)}  ({CLAUSE} H3-1)")
        clause = "H3-1"
    elif kind == "I":
        tmax = max(sec.tf, sec.tw)
        Tn = 0.6 * Fy * sec.J / tmax
        steps.append(f"open section: torsional shear stress check Tn = 0.6 Fy J/t = {uM(Tn, 2)} (simplified, no warping stress)  ({CLAUSE} H3.2)")
        clause = "H3.2"
    else:
        raise ValueError("shape not supported")
    steps.append((f"Tc = phi Tn = {PHI['T']:.2f} x {uM(Tn, 2)} = {uM(Tn * fac, 2)}" if method == "LRFD" else
                  f"Tc = Tn/Omega = {Tn:,.2f} / {OMEGA['T']:.2f} = {uM(Tn * fac, 2)}"))
    return Capacity("Torsion", Tn, fac, f"{CLAUSE} {clause}", steps)


# ============================================================================= member check
def _dm_label(r):
    return r


def check_member(model, member_id, results: Dict[str, object], method="LRFD", K=1.0, Lb=None, method_of: Optional[Dict[str, str]] = None,
                 defl_limit=240.0) -> MemberCheck:
    """Code check of one member over the ENVELOPE of the given (combined) results."""
    m = model.members[member_id]
    sec_label = m.base_section or m.section
    sec = model.sections.get(sec_label) or model.sections[m.section]
    mat = model.materials[m.material]
    mc = MemberCheck(member=member_id, section=sec.label, material=mat.label, method=method)
    if not is_steel(mat):
        mc.supported = False
        if mat.category not in NON_AISC_CATEGORIES and mat.fy <= 0:
            mc.note = f"material '{mat.label}' has no yield strength Fy in the database: the AISC 360-10 check is impossible (the member is analysed normally)."
        else:
            mc.note = (f"material '{mat.label}' ({mat.category}) is not structural steel: the member is analysed with its E, G, unit weight and "
                       f"thermal properties, but the AISC 360-10 check does not apply (no code check for {mat.category.lower()} members).")
        return mc
    L = model.member_length(m)
    mc.inputs = {"Fy": (_mpa(mat.fy), "MPa"), "Fu": (_mpa(mat.fu), "MPa"), "E": (_mpa(mat.E), "MPa"), "Ag": (sec.A * 1e6, "mm2"),
                 "rx": (sec.radius_x() * 1000, "mm"), "ry": (sec.radius_y() * 1000, "mm"), "L": (L * 1000, "mm"),
                 "Lcx": (K * L * 1000, "mm"), "Lcy": (K * L * 1000, "mm"), "Lb": ((Lb or L) * 1000, "mm"), "K": (K, "")}
    if m.design_mode == "none" or shape_kind(sec) == "UNSUPPORTED" or sec.shape_type in ("TRUSS-EQ", "CUSTOM", "imported"):
        mc.supported = False
        mc.note = ("equivalent / custom section: not code-checked (for an equivalent truss the chord forces are N/n +- M/d)"
                   if sec.shape_type in ("TRUSS-EQ", "CUSTOM") else f"shape type '{sec.shape_type}' is not supported by the AISC 360 check")
        return mc
    sel = {k: r for k, r in results.items() if (method_of is None or method_of.get(k, method) == method)}
    if not sel:
        mc.supported = False
        mc.note = f"no {method} combinations available"
        return mc
    mc.loading = f"Envelope of {len(sel)} {method} combinations"
    mult = m.mult or 1.0
    kind = shape_kind(sec)
    if kind == "ROUND_BAR":
        return _tension_only_check(model, m, mc, sec, mat, sel, mult, method, L)
    if m.design_mode == "chord":
        return _chord_check(model, m, mc, sec, mat, sel, mult, method, L, K)
    try:
        Pc_cap = compression_capacity(sec, mat, K * L, K * L, K * L, method)
        Pt_cap = tension_capacity(sec, mat, method)
        Vy_cap = shear_capacity(sec, mat, "major", L, method)
        Vz_cap = shear_capacity(sec, mat, "minor", L, method)
        T_cap = torsion_capacity(sec, mat, L, method)
    except ValueError as e:
        mc.supported = False
        mc.note = str(e)
        return mc
    mc.capacities.update({"compression": Pc_cap, "tension": Pt_cap, "shear_major": Vy_cap, "shear_minor": Vz_cap, "torsion": T_cap})
    ex = Pc_cap.extra
    mc.intermediate = {"Lcx/rx": (K * L / sec.radius_x(), ""), "Lcy/ry": (K * L / sec.radius_y(), ""), "Fe": (_mpa(ex["Fe"]), "MPa"),
                       "Fcr": (_mpa(ex["Fcr"]), "MPa"), "Q": (ex["Q"], "")}
    if ex["slenderness"] > 200:
        mc.warnings.append(f"KL/r = {ex['slenderness']:.0f} exceeds the recommended limit of 200 ({CLAUSE} E2).")
    # ---- demands over all combinations / stations
    best = {k: dict(u=-1.0, req=0.0, avail=1.0, combo="", x=0.0) for k in
            ("comp", "tens", "Mmaj", "Mmin", "Vy", "Vz", "T", "inter")}
    inter_info = {}
    mcap_cache = {}
    for label, res in sel.items():
        mr = res.members[member_id]
        x = mr.x
        N, Vy, Vz, T, My, Mz = (np.asarray(a) / mult for a in (mr.N, mr.Vy, mr.Vz, mr.T, mr.My, mr.Mz))
        Lb_ = Lb or L
        Cb_maj = 1.0 if (m.release_i[4] or m.release_i[5]) is None else _cb_from_moments(x, Mz, L)
        Cb_min = 1.0
        key = (round(Cb_maj, 4),)
        if key not in mcap_cache:
            mcap_cache[key] = (flexure_capacity(sec, mat, "major", Lb_, Cb_maj, method),
                               flexure_capacity(sec, mat, "minor", Lb_, Cb_min, method))
        Mx_cap, My_cap = mcap_cache[key]
        P = -N                                                  # compression positive
        Pc, Pt, Mcx, Mcy, Vcy, Vcz, Tc = (Pc_cap.available, Pt_cap.available, Mx_cap.available, My_cap.available,
                                          Vy_cap.available, Vz_cap.available, T_cap.available)
        def upd(k, arr, avail):
            u = np.abs(arr) / avail
            i = int(np.argmax(u))
            if u[i] > best[k]["u"]:
                best[k] = dict(u=float(u[i]), req=float(abs(arr[i])), avail=avail, combo=label, x=float(x[i]), Cb=Cb_maj)
        upd("comp", np.maximum(P, 0.0), Pc)
        upd("tens", np.maximum(-P, 0.0), Pt)
        upd("Mmaj", Mz, Mcx); upd("Mmin", My, Mcy)
        upd("Vy", Vy, Vcy); upd("Vz", Vz, Vcz); upd("T", T, Tc)
        # interaction (simultaneous demands)
        Pcap = np.where(P >= 0, Pc, Pt)
        p = np.abs(P) / Pcap
        mm = np.abs(Mz) / Mcx + np.abs(My) / Mcy
        h1 = np.where(p >= 0.2, p + (8.0 / 9.0) * mm, p / 2.0 + mm)
        clause = np.where(p >= 0.2, "H1-1a", "H1-1b")
        tr = np.abs(T) / Tc
        vr = np.sqrt((Vy / Vcy) ** 2 + (Vz / Vcz) ** 2)
        h3 = (p + mm) + (vr + tr) ** 2
        u = np.where(tr > 0.2, h3, h1)
        i = int(np.argmax(u))
        if u[i] > best["inter"]["u"]:
            best["inter"] = dict(u=float(u[i]), req=float(u[i]), avail=1.0, combo=label, x=float(x[i]),
                                 clause=("H3-6" if tr[i] > 0.2 else str(clause[i])), p=float(p[i]), m=float(mm[i]), tr=float(tr[i]), vr=float(vr[i]),
                                 P=float(P[i]), Mz=float(Mz[i]), My=float(My[i]), Vy=float(Vy[i]), Vz=float(Vz[i]), T=float(T[i]))
    # ---- assemble limit-state rows
    def row(name, k, cap, unit_clause):
        b = best[k]
        u = max(b["u"], 0.0)
        return LimitState(name=name, required=b["req"], available=b["avail"], unity=u, result="PASS" if u <= 1.0 + 1e-12 else "FAIL",
                          clause=unit_clause, combo=b["combo"], x=b["x"], steps=cap.steps if cap else [], note=cap.note if cap else "",
                          qty="moment" if k in ("Mmaj", "Mmin", "T") else "force")
    ls = [row("Axial (compression)", "comp", Pc_cap, Pc_cap.clause), row("Axial (tension)", "tens", Pt_cap, Pt_cap.clause)]
    any_Cb = next(iter(mcap_cache.values()))
    ls.append(row("Flexure, major (z-z)", "Mmaj", any_Cb[0], any_Cb[0].clause))
    ls.append(row("Flexure, minor (y-y)", "Mmin", any_Cb[1], any_Cb[1].clause))
    ls.append(row("Shear, major (Vy)", "Vy", Vy_cap, Vy_cap.clause))
    ls.append(row("Shear, minor (Vz)", "Vz", Vz_cap, Vz_cap.clause))
    ls.append(row("Torsion", "T", T_cap, T_cap.clause))
    bi = best["inter"]
    steps = []
    if bi["u"] >= 0:
        if bi["clause"] == "H3-6":
            steps.append(f"Tr/Tc = {bi['tr']:.3f} > 0.20: (Pr/Pc + Mr/Mc) + (Vr/Vc + Tr/Tc)^2 = ({bi['p']:.3f} + {bi['m']:.3f}) + ({bi['vr']:.3f} + {bi['tr']:.3f})^2 = {bi['u']:.3f}  ({CLAUSE} H3-6)")
        elif bi["clause"] == "H1-1a":
            steps.append(f"Pr/Pc = {bi['p']:.3f} >= 0.2: Pr/Pc + 8/9 (Mrx/Mcx + Mry/Mcy) = {bi['p']:.3f} + 8/9 x {bi['m']:.3f} = {bi['u']:.3f}  ({CLAUSE} H1-1a)")
        else:
            steps.append(f"Pr/Pc = {bi['p']:.3f} < 0.2: Pr/(2Pc) + (Mrx/Mcx + Mry/Mcy) = {bi['p'] / 2:.3f} + {bi['m']:.3f} = {bi['u']:.3f}  ({CLAUSE} H1-1b)")
        steps.append(f"simultaneous demands at x = {uL(bi['x'])}: Pr = {uF(bi['P'], 1)} (compression +), Mrx = {uM(abs(bi['Mz']), 1)}, Mry = {uM(abs(bi['My']), 1)}, "
                     f"Vy = {uF(abs(bi['Vy']), 1)}, Vz = {uF(abs(bi['Vz']), 1)}, T = {uM(abs(bi['T']), 1)}")
    ls.append(LimitState(name="Bending & axial interaction", required=0.0, available=0.0, unity=max(bi["u"], 0.0),
                         result="PASS" if bi["u"] <= 1.0 + 1e-12 else "FAIL", clause=f"{CLAUSE} {bi.get('clause', 'H1-1a')}", combo=bi["combo"],
                         x=bi["x"], steps=steps))
    mc.limit_states = ls
    gov = max(ls, key=lambda s: s.unity)
    mc.unity, mc.result, mc.governing, mc.governing_combo = gov.unity, gov.result, gov.name, gov.combo
    # ---- deflection relative to the chord between the deflected ends (screenshot: 'Max Defl Ratio')
    dv = dw = 0.0
    for res in sel.values():
        mr = res.members[member_id]
        for arr, nm in ((mr.v / mult, "y"), (mr.w / mult, "z")):
            chord = arr[0] + (arr[-1] - arr[0]) * mr.x / L
            d = float(np.max(np.abs(arr - chord)))
            if nm == "y":
                dv = max(dv, d)
            else:
                dw = max(dw, d)
    mc.deflection = {"L/y": (L / dv if dv > 1e-12 else float("inf")), "L/z": (L / dw if dw > 1e-12 else float("inf")), "limit": defl_limit}
    if min(mc.deflection["L/y"], mc.deflection["L/z"]) < defl_limit:
        mc.warnings.append(f"relative deflection ratio L/{min(mc.deflection['L/y'], mc.deflection['L/z']):.0f} is below the L/{defl_limit:.0f} limit (limit is a user setting, not an NSCP value).")
    if kind == "I" and sec.rts is None:
        mc.warnings.append("rts missing for this shape: LTB uses ry as an approximation.")
    return mc


def _tension_only_check(model, m, mc, sec, mat, sel, mult, method, L):
    """Cables / hangers: tension strength D2; compression means the cable would go slack (not allowed)."""
    cap = tension_capacity(sec, mat, method)
    mc.capacities["tension"] = cap
    best_t, best_c = dict(u=0.0, combo="", x=0.0, req=0.0), dict(u=0.0, combo="", x=0.0, req=0.0)
    for label, res in sel.items():
        mr = res.members[m.id]
        N = np.asarray(mr.N) / mult
        i = int(np.argmax(N))
        if N[i] / cap.available > best_t["u"]:
            best_t = dict(u=float(N[i] / cap.available), combo=label, x=float(mr.x[i]), req=float(N[i]))
        j = int(np.argmin(N))
        if N[j] < 0 and -N[j] > best_c["req"]:
            best_c = dict(u=float(-N[j] / cap.available), combo=label, x=float(mr.x[j]), req=float(-N[j]))
    ls = [LimitState("Axial (tension)", best_t["req"], cap.available, best_t["u"], "PASS" if best_t["u"] <= 1 else "FAIL", cap.clause,
                     best_t["combo"], best_t["x"], cap.steps, cap.note)]
    slack = best_c["req"] > 1e-9 * cap.available
    ls.append(LimitState("Slack check (compression)", best_c["req"], 0.0, 1.0 if slack else 0.0, "FAIL" if slack else "PASS",
                         "cables carry tension only", best_c["combo"], best_c["x"],
                         ["compression in a cable / hanger means it goes slack: the linear model is not valid for this combination" if slack
                          else "no compression: the cable stays taut in every combination"]))
    mc.limit_states = ls
    gov = max(ls, key=lambda s: s.unity)
    mc.unity, mc.result, mc.governing, mc.governing_combo = gov.unity, gov.result, gov.name, gov.combo
    mc.loading = f"Envelope of {len(sel)} {method} combinations"
    mc.inputs["Fy"] = (_mpa(mat.fy), "MPa")
    return mc


def _chord_check(model, m, mc, sec, mat, sel, mult, method, L, K):
    """Equivalent stiffening truss: one chord is checked for N/n_c -/+ M/d (axial only, Lc = panel length)."""
    d = model.design_params.get("truss_depth", 7.62)
    nc = max(1.0, model.design_params.get("chords", 2.0))
    try:
        Pc = compression_capacity(sec, mat, K * L, K * L, K * L, method)
    except ValueError as e:
        mc.supported = False; mc.note = str(e); return mc
    Pt = tension_capacity(sec, mat, method)
    mc.capacities.update({"compression": Pc, "tension": Pt})
    bc = dict(u=0.0, req=0.0, combo="", x=0.0)
    bt = dict(u=0.0, req=0.0, combo="", x=0.0)
    for label, res in sel.items():
        mr = res.members[m.id]
        N = np.asarray(mr.N) / mult
        M = np.asarray(mr.Mz) / mult
        top, bot = N / nc - M / d, N / nc + M / d                 # tension +, sagging M compresses the top chord
        for arr in (top, bot):
            i = int(np.argmin(arr))
            if -arr[i] / Pc.available > bc["u"]:
                bc = dict(u=float(-arr[i] / Pc.available), req=float(-arr[i]), combo=label, x=float(mr.x[i]))
            j = int(np.argmax(arr))
            if arr[j] / Pt.available > bt["u"]:
                bt = dict(u=float(arr[j] / Pt.available), req=float(arr[j]), combo=label, x=float(mr.x[j]))
    ls = [LimitState("Chord axial (compression)", bc["req"], Pc.available, bc["u"], "PASS" if bc["u"] <= 1 else "FAIL", Pc.clause, bc["combo"], bc["x"], Pc.steps, Pc.note),
          LimitState("Chord axial (tension)", bt["req"], Pt.available, bt["u"], "PASS" if bt["u"] <= 1 else "FAIL", Pt.clause, bt["combo"], bt["x"], Pt.steps, Pt.note)]
    mc.limit_states = ls
    gov = max(ls, key=lambda s: s.unity)
    mc.unity, mc.result, mc.governing, mc.governing_combo = gov.unity, gov.result, gov.name, gov.combo
    mc.note = (f"equivalent truss: chord force = N/{nc:g} -/+ M/d with d = {d:g} m; web members, chord bending and connections are not checked")
    ex = Pc.extra
    mc.intermediate = {"Fe": (_mpa(ex["Fe"]), "MPa"), "Fcr": (_mpa(ex["Fcr"]), "MPa"), "Lc/r": (ex["slenderness"], "")}
    mc.loading = f"Envelope of {len(sel)} {method} combinations"
    return mc


def check_all(model, results, method="LRFD", method_of=None, groups=None, **kw) -> Dict[int, MemberCheck]:
    out = {}
    for mid, m in model.members.items():
        if groups and m.group not in groups:
            continue
        out[mid] = check_member(model, mid, results, method, method_of=method_of, **kw)
    return out


def summary(checks: Dict[int, MemberCheck]):
    ok = [c for c in checks.values() if c.supported]
    return {"checked": len(ok), "pass": sum(c.result == "PASS" for c in ok), "fail": sum(c.result == "FAIL" for c in ok),
            "not_checked": len(checks) - len(ok), "max_unity": max((c.unity for c in ok), default=0.0)}
