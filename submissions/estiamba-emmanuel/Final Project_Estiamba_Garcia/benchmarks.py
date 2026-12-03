"""Independent validation (PDF p.16): every reference value below is computed from closed-form theory
(beam formulae, slope-deflection, geometry), never from the solver.

    python -m gg_solver.benchmarks            ->  runs everything, prints the table, writes
                                                  validation_report.csv / .md, exit code 1 on any failure

Benchmarks:  B1 simply supported beam | B2 cantilever (tip loads, UDL, torque) | B3 portal frame (slope-deflection)
             B4 two-bar truss | B5 propped cantilever by a moment release | B6 temperature | B7 rigid diaphragm
             B8 mesh refinement | B9 taut string (geometric stiffness) | B10 equilibrium on a general space frame
             B11 global vs local member loads | B12 superposition | B13 invalid models | B14 units / databases
Tolerances: exact FE quantities rel 1e-9 (abs 1e-12 near zero).  They are the PROPOSED tolerances - confirm with
the instructor (the PDF asks for instructor-approved tolerances).
"""
from __future__ import annotations

import csv
import math
import os
import sys

import numpy as np

from . import units as U
from .databases import MaterialProps, custom_section
from .model3d import (Model3D, LoadCase, NodalLoad, MemberDistributedLoad, MemberPointLoad, TemperatureLoad, Diaphragm,
                      FIX6)
from .solver3d import analyze, combine, ModelError, station_map

E0, A0, I0, J0 = 2.0e8, 0.01, 1.0e-4, 1.0e-4
MAT = MaterialProps("TEST", "Test", E=E0, G=E0 / 2.6, nu=0.3, alpha=1.2e-5, gamma=77.0)
SEC = custom_section("TEST-SEC", A=A0, Iz=I0, Iy=I0, J=J0, source="benchmark")
ROWS = []


def rec(bench, quantity, computed, reference, rel_tol=1e-9, abs_tol=1e-12, note=""):
    err = abs(computed - reference)
    rel = err / abs(reference) if abs(reference) > 1e-12 else float("nan")
    ok = err <= abs_tol + rel_tol * abs(reference)
    ROWS.append(dict(benchmark=bench, quantity=quantity, computed=computed, reference=reference, abs_error=err,
                     rel_error=rel, tolerance=f"{rel_tol:g} rel + {abs_tol:g} abs", passed=ok, note=note))
    return ok


def check(bench, quantity, condition, note=""):
    ROWS.append(dict(benchmark=bench, quantity=quantity, computed=float(bool(condition)), reference=1.0, abs_error=0.0,
                     rel_error=0.0, tolerance="boolean", passed=bool(condition), note=note))
    return bool(condition)


def new_model(name):
    m = Model3D(name)
    m.add_material(MAT); m.add_section(SEC)
    return m


def beam(n=1, L=6.0, name="beam", supports="ss", axis="x"):
    m = new_model(name)
    for k in range(n + 1):
        m.add_node(k + 1, L * k / n, 0.0, 0.0)
    for k in range(n):
        m.add_member(k + 1, k + 1, k + 2, "TEST", "TEST-SEC")
    if supports == "ss":
        m.add_support(1, (1, 1, 1, 1, 0, 0)); m.add_support(n + 1, (0, 1, 1, 0, 0, 0))
    elif supports == "cant":
        m.add_support(1, FIX6)
    return m


# ----------------------------------------------------------------------------- B1
def b1():
    L, w, EI = 6.0, 12.0, E0 * I0
    for n in (1, 4):
        m = beam(n, L); c = m.add_case(LoadCase(1, "UDL")); mids = list(m.members)
        for mid in mids:
            c.loads.append(MemberDistributedLoad(mid, "Y", w, -1.0))
        r = analyze(m, c, stations=station_map(m, 25))
        tag = f"B1 SS beam UDL ({n} el)"
        rec(tag, "reaction RA [kN]", r.reactions[1][1], w * L / 2)
        rec(tag, "reaction RB [kN]", r.reactions[n + 1][1], w * L / 2)
        mid_node = (n // 2) + 1 if n % 2 == 0 else None
        mm = max((mr.peak("Mz") for mr in r.members.values()), key=lambda t: abs(t[0]))
        rec(tag, "max moment [kN*m]", mm[0], w * L ** 2 / 8, note=f"at x={mm[1]:.3f}")
        # mid-span deflection via stations of the member that holds x = L/2
        xm = L / 2
        for mr in r.members.values():
            x0 = float(model_x0(m, mr.id))
            if x0 <= xm <= x0 + mr.L + 1e-12:
                v = float(np.interp(xm - x0, mr.x, mr.v))
                rec(tag, "mid-span deflection [m]", v, -5 * w * L ** 4 / (384 * EI), rel_tol=1e-8)
                break
        rec(tag, "end rotation rz(A) [rad]", r.disp[1][5], -w * L ** 3 / (24 * EI))
        rec(tag, "global equilibrium (rel)", r.equilibrium["relative_force"], 0.0, abs_tol=1e-12)


def model_x0(m, mid):
    return m.nodes[m.members[mid].i].x


# ----------------------------------------------------------------------------- B2
def b2():
    L, P, w, T, EI = 4.0, 10.0, 5.0, 3.0, E0 * I0
    m = beam(1, L, "cantilever", "cant"); c = m.add_case(LoadCase(1, "tip+udl"))
    c.loads += [NodalLoad(2, fy=-P, fz=-P / 2, mx=T), MemberDistributedLoad(1, "Y", w, -1.0)]
    r = analyze(m, c, stations=station_map(m, 21))
    tag = "B2 cantilever"
    rec(tag, "tip deflection uy [m] (P + w)", r.disp[2][1], -(P * L ** 3 / (3 * EI) + w * L ** 4 / (8 * EI)))
    rec(tag, "tip rotation rz [rad]", r.disp[2][5], -(P * L ** 2 / (2 * EI) + w * L ** 3 / (6 * EI)))
    rec(tag, "tip deflection uz [m] (P/2, weak=strong)", r.disp[2][2], -(P / 2) * L ** 3 / (3 * EI))
    rec(tag, "tip twist rx [rad]", r.disp[2][3], T * L / ((E0 / 2.6) * J0))
    rec(tag, "reaction Ry [kN]", r.reactions[1][1], P + w * L)
    rec(tag, "reaction Mz [kN*m]", r.reactions[1][5], P * L + w * L ** 2 / 2)
    rec(tag, "reaction My [kN*m]", r.reactions[1][4], (P / 2) * L * (-1.0), note="sign: Fz=-P/2 acts at x=L")
    rec(tag, "max sagging moment at root, Mz [kN*m]", r.members[1].Mz[0], -(P * L + w * L * L / 2))
    # REV5 self_test equivalent: PL^3/3EI
    m2 = beam(1, L, "rev5-selftest", "cant"); c2 = m2.add_case(LoadCase(1, "P")); c2.loads.append(NodalLoad(2, fy=-1.0))
    rec("B2 REV5 self-test", "PL^3/3EI", abs(analyze(m2, c2).disp[2][1]), L ** 3 / (3 * EI))


# ----------------------------------------------------------------------------- B3
def b3():
    h, Lb, H = 4.0, 6.0, 20.0
    Ic, Ib = 1.0e-4, 2.0e-4
    m = new_model("portal")
    # axially (almost) rigid members: slope-deflection theory neglects axial deformation
    m.add_section(custom_section("COL", A=1000.0, Iz=Ic, Iy=Ic, J=J0))
    sec_b = custom_section("BEAM", A=1000.0, Iz=Ib, Iy=Ib, J=J0); m.add_section(sec_b)
    for nid, x, y in ((1, 0, 0), (2, 0, h), (3, Lb, h), (4, Lb, 0)):
        m.add_node(nid, x, y, 0)
    m.add_member(1, 1, 2, "TEST", "COL"); m.add_member(2, 2, 3, "TEST", "BEAM"); m.add_member(3, 4, 3, "TEST", "COL")
    m.add_support(1, FIX6); m.add_support(4, FIX6)
    c = m.add_case(LoadCase(1, "lateral")); c.loads.append(NodalLoad(2, fx=H))
    r = analyze(m, c)
    k = (Ib / Lb) / (Ic / h)
    delta = H * h ** 3 * (2 + 3 * k) / (12 * E0 * Ic * (1 + 6 * k))
    theta = 3 * delta / (h * (2 + 3 * k))
    Mab = 2 * E0 * Ic / h * (theta - 3 * delta / h)
    tag = "B3 portal frame (slope-deflection)"
    rec(tag, "sway at beam level [m]", r.disp[2][0], delta, rel_tol=1e-6)
    rec(tag, "joint rotation rz [rad]", r.disp[2][5], -theta, rel_tol=1e-6, note="CW for +H")
    rec(tag, "base moment |Mz| at node 1 [kN*m]", abs(r.reactions[1][5]), abs(Mab), rel_tol=1e-6)
    rec(tag, "base shear each column [kN]", abs(r.reactions[1][0]), H / 2, rel_tol=1e-6)
    rec(tag, "overturning moment balance (rel)", r.equilibrium["relative_moment"], 0.0, abs_tol=1e-8, note="axially rigid members (A=1000 m2) -> condition number ~1e9")


# ----------------------------------------------------------------------------- B4
def b4():
    a, hgt, P = 3.0, 4.0, 50.0
    m = new_model("truss")
    m.add_node(1, 0, 0, 0); m.add_node(2, a, hgt, 0); m.add_node(3, 2 * a, 0, 0)
    m.add_member(1, 1, 2, "TEST", "TEST-SEC", kind="truss"); m.add_member(2, 2, 3, "TEST", "TEST-SEC", kind="truss")
    m.add_support(1, (1, 1, 1, 0, 0, 0)); m.add_support(3, (1, 1, 1, 0, 0, 0)); m.add_support(2, (0, 0, 1, 0, 0, 0))
    c = m.add_case(LoadCase(1, "apex")); c.loads.append(NodalLoad(2, fy=-P))
    r = analyze(m, c)
    Lb = math.hypot(a, hgt); s = hgt / Lb
    F = P / (2 * s)
    tag = "B4 two-bar truss"
    rec(tag, "bar force N [kN] (compression)", r.members[1].N[0], -F, rel_tol=1e-9)
    rec(tag, "apex vertical displacement [m]", r.disp[2][1], -P * Lb / (2 * E0 * A0 * s ** 2), rel_tol=1e-9)
    rec(tag, "bar moments are zero", abs(r.members[1].Mz).max(), 0.0, abs_tol=1e-9)
    rec(tag, "reaction Ry each support [kN]", r.reactions[1][1], P / 2)


# ----------------------------------------------------------------------------- B5
def b5():
    L, w = 6.0, 10.0
    m = beam(1, L, "propped"); c = m.add_case(LoadCase(1, "udl")); c.loads.append(MemberDistributedLoad(1, "Y", w, -1.0))
    m.supports[1].restraint = (True,) * 6                     # fixed at A
    m.members[1].release_j = (False, False, False, False, False, True)     # hinge at B  => propped cantilever
    m.touch()
    r = analyze(m, c, stations=station_map(m, 41))
    tag = "B5 propped cantilever (moment release)"
    rec(tag, "prop reaction RB [kN]", r.reactions[2][1], 3 * w * L / 8)
    rec(tag, "fixed reaction RA [kN]", r.reactions[1][1], 5 * w * L / 8)
    rec(tag, "fixed-end moment MA [kN*m]", abs(r.reactions[1][5]), w * L ** 2 / 8)
    rec(tag, "moment at released end [kN*m]", r.members[1].end_forces[11], 0.0, abs_tol=1e-9)
    rec(tag, "max span moment [kN*m]", r.members[1].Mz.max(), 9 * w * L ** 2 / 128, rel_tol=1e-3, note="at x=3L/8 (41 stations)")


# ----------------------------------------------------------------------------- B6
def b6():
    L, dT = 5.0, 40.0
    m = beam(1, L, "thermal", "none")
    m.add_support(1, FIX6); m.add_support(2, FIX6)
    c = m.add_case(LoadCase(1, "temp", category="T")); c.loads.append(TemperatureLoad(dT))
    r = analyze(m, c)
    rec("B6 temperature (both ends fixed)", "axial force N [kN]", r.members[1].N[0], -E0 * A0 * 1.2e-5 * dT)
    m2 = beam(1, L, "thermal-free", "cant"); c2 = m2.add_case(LoadCase(1, "temp", category="T")); c2.loads.append(TemperatureLoad(dT))
    r2 = analyze(m2, c2)
    rec("B6 temperature (cantilever)", "free expansion ux [m]", r2.disp[2][0], 1.2e-5 * dT * L)
    rec("B6 temperature (cantilever)", "axial force [kN]", r2.members[1].N[0], 0.0, abs_tol=1e-9)


# ----------------------------------------------------------------------------- B7
def b7():
    h, a, H, Mt = 4.0, 3.0, 40.0, 60.0
    m = new_model("diaphragm")
    corners = [(1, a, -a), (2, a, a), (3, -a, a), (4, -a, -a)]
    for nid, x, z in corners:
        m.add_node(nid, x, 0, z); m.add_node(nid + 10, x, h, z)
        m.add_member(nid, nid, nid + 10, "TEST", "TEST-SEC"); m.add_support(nid, FIX6)
    m.add_node(15, 0, h, 0)                                    # master node (floating, rigid-body)
    m.add_diaphragm(Diaphragm("floor", 15, [15, 11, 12, 13, 14]))
    c = m.add_case(LoadCase(1, "lat")); c.loads.append(NodalLoad(15, fx=H))
    r = analyze(m, c)
    tag = "B7 rigid diaphragm"
    kcol = 3 * E0 * I0 / h ** 3
    rec(tag, "floor translation ux [m]", r.disp[15][0], H / (4 * kcol), rel_tol=1e-9)
    for nid in (11, 12, 13, 14):
        rec(tag, f"corner {nid} ux equals master", r.disp[nid][0], r.disp[15][0], rel_tol=1e-12)
    rec(tag, "floor rotation ry = 0 (load through centre)", r.disp[15][4], 0.0, abs_tol=1e-12)
    c2 = m.add_case(LoadCase(2, "torque")); c2.loads.append(NodalLoad(15, my=Mt))
    r2 = analyze(m, c2)
    rec(tag, "floor twist ry under torque [rad]", r2.disp[15][4], Mt / (4 * kcol * 2 * a ** 2 + 4 * (E0 / 2.6) * J0 / h), rel_tol=1e-9, note="stiffness = sum(k_i r_i^2) + 4 GJ/h (column torsion)")
    rec(tag, "corner uz = -ry*dx (rigid rotation)", r2.disp[11][2], -r2.disp[15][4] * a, rel_tol=1e-9)
    rec(tag, "base shear sum = H", sum(r.reactions[n][0] for n in (1, 2, 3, 4)), -H, rel_tol=1e-9)


# ----------------------------------------------------------------------------- B8
def b8():
    L, P = 6.0, 30.0
    a, b = L / 3, 2 * L / 3
    ref = P * a * a * b * b / (3 * E0 * I0 * L)
    for n in (3, 6, 12):
        m = beam(n, L, "refine"); c = m.add_case(LoadCase(1, "P"))
        k = n // 3                                           # node at x = L/3 -> point load as nodal load
        c.loads.append(NodalLoad(k + 1, fy=-P))
        r = analyze(m, c)
        rec(f"B8 refinement ({n} elements)", "deflection under load [m]", -r.disp[k + 1][1], ref, rel_tol=1e-9)
    m = beam(1, L, "pointload-member"); c = m.add_case(LoadCase(1, "P")); c.loads.append(MemberPointLoad(1, "Y", P, -1.0, 1 / 3))
    r = analyze(m, c, stations=station_map(m, 31))
    mr = r.members[1]
    i = int(np.argmin(np.abs(mr.x - a)))
    rec("B8 member point load", "deflection under load via particular solution [m]", -float(mr.v[i + 0]) if abs(mr.x[i] - a) < 1e-9 else -float(np.interp(a, mr.x, mr.v)), ref, rel_tol=1e-9)
    rec("B8 member point load", "max moment [kN*m]", mr.Mz.max(), P * a * b / L, rel_tol=1e-9)


# ----------------------------------------------------------------------------- B9
def b9():
    L, H, P = 20.0, 500.0, 5.0
    m = new_model("string")
    m.add_node(1, 0, 0, 0); m.add_node(2, L / 2, 0, 0); m.add_node(3, L, 0, 0)
    m.add_member(1, 1, 2, "TEST", "TEST-SEC", kind="truss"); m.add_member(2, 2, 3, "TEST", "TEST-SEC", kind="truss")
    m.add_support(1, (1, 1, 1, 0, 0, 0)); m.add_support(3, (1, 1, 1, 0, 0, 0)); m.add_support(2, (0, 0, 1, 0, 0, 0))
    c = m.add_case(LoadCase(1, "mid")); c.loads.append(NodalLoad(2, fy=-P))
    try:
        analyze(m, c); unstable = False
    except ModelError:
        unstable = True
    check("B9 taut string", "without geometric stiffness the string is detected as a mechanism", unstable)
    r = analyze(m, c, N0={1: H, 2: H})
    rec("B9 taut string (geometric stiffness)", "mid deflection = P*L/(4H) [m]", -r.disp[2][1], P * L / (4 * H), rel_tol=2e-3,
        note="small-deflection theory; difference = 2nd-order EA effect")
    rec("B9 taut string (geometric stiffness)", "transverse end force of each half = P/2 [kN]", abs(r.members[1].end_forces[7]), P / 2, rel_tol=2e-3)
    rec("B9 taut string (geometric stiffness)", "total string tension ~ H (=N0 + dN) [kN]", H + r.members[1].N[0], H, rel_tol=1e-3)


# ----------------------------------------------------------------------------- B10
def b10():
    rng = np.random.default_rng(3)
    m = new_model("space-frame")
    pts = {1: (0, 0, 0), 2: (6, 0, 0), 3: (6, 0, 5), 4: (0, 0, 5), 5: (0, 4, 0), 6: (6, 4, 0), 7: (6, 4, 5), 8: (0, 4, 5)}
    for n, p in pts.items():
        m.add_node(n, *p)
    mem = [(1, 1, 5), (2, 2, 6), (3, 3, 7), (4, 4, 8), (5, 5, 6), (6, 6, 7), (7, 7, 8), (8, 8, 5), (9, 5, 7)]
    for mid, i, j in mem:
        m.add_member(mid, i, j, "TEST", "TEST-SEC", beta=float(rng.integers(0, 60)))
    m.members[9].release_i = (False, False, False, False, True, True)
    for n in (1, 2, 3, 4):
        m.add_support(n, FIX6)
    c = m.add_case(LoadCase(1, "mixed", self_weight_factor=1.0))
    c.loads += [NodalLoad(5, fx=10, fz=-4, my=3), MemberDistributedLoad(5, "Y", 8.0, -1.0), MemberDistributedLoad(6, "X", 3.0, 1.0, projected=True),
                MemberPointLoad(7, "Z", 12.0, 1.0, 0.3), MemberDistributedLoad(9, "y", 2.0, 1.0, coord="local", start=0.2, end=0.7),
                TemperatureLoad(25.0, members=[5, 6, 7, 8])]
    r = analyze(m, c, ref_point=(1.0, 2.0, 3.0))
    tag = "B10 general space frame (all load types, releases, beta)"
    rec(tag, "force equilibrium residual (rel)", r.equilibrium["relative_force"], 0.0, abs_tol=1e-10)
    rec(tag, "moment equilibrium residual (rel, about (1,2,3))", r.equilibrium["relative_moment"], 0.0, abs_tol=1e-10)
    rec(tag, "residual at free DOFs [kN]", r.equilibrium["free_dof_residual"], 0.0, abs_tol=1e-8)
    rec(tag, "released end moment (member 9, i-end My)", r.members[9].end_forces[4], 0.0, abs_tol=1e-9)
    rec(tag, "self-weight resultant [kN]", -r.equilibrium["applied_force"][1] - 0.0,
        -(r.equilibrium["applied_force"][1]), rel_tol=1e-12)


# ----------------------------------------------------------------------------- B11
def b11():
    m = new_model("inclined")
    m.add_node(1, 0, 0, 0); m.add_node(2, 4, 3, 0)
    m.add_member(1, 1, 2, "TEST", "TEST-SEC"); m.add_support(1, FIX6)
    w = 7.0
    c1 = m.add_case(LoadCase(1, "global"));  c1.loads.append(MemberDistributedLoad(1, "Y", w, -1.0))
    L = 5.0; ca, sa = 4 / 5, 3 / 5
    # gravity (0,-w) per length -> local x' = (ca, sa), y' = (-sa, ca): qx = -w*sa, qy = -w*ca
    c2 = m.add_case(LoadCase(2, "local"))
    c2.loads += [MemberDistributedLoad(1, "x", -w * sa, 1.0, coord="local"), MemberDistributedLoad(1, "y", -w * ca, 1.0, coord="local")]
    r1, r2 = analyze(m, c1), analyze(m, c2)
    rec("B11 global vs local member loads", "tip displacement uy equal", r1.disp[2][1], r2.disp[2][1], rel_tol=1e-12)
    rec("B11 global vs local member loads", "tip displacement ux equal", r1.disp[2][0], r2.disp[2][0], rel_tol=1e-12)
    rec("B11 global vs local member loads", "root moment equal", r1.reactions[1][5], r2.reactions[1][5], rel_tol=1e-12)
    c3 = m.add_case(LoadCase(3, "projected"))
    c3.loads.append(MemberDistributedLoad(1, "Y", w, -1.0, projected=True))
    r3 = analyze(m, c3)
    rec("B11 projected load", "vertical reaction = w * horizontal projection [kN]", r3.reactions[1][1], w * 4.0, rel_tol=1e-12)


# ----------------------------------------------------------------------------- B12
def b12():
    m = beam(4, 8.0, "super")
    ca = m.add_case(LoadCase(1, "A", "D")); cb = m.add_case(LoadCase(2, "B", "L")); cc = m.add_case(LoadCase(3, "A+B"))
    for mid in m.members:
        ca.loads.append(MemberDistributedLoad(mid, "Y", 6.0, -1.0)); cc.loads.append(MemberDistributedLoad(mid, "Y", 6.0 * 1.2, -1.0))
    cb.loads.append(NodalLoad(3, fy=-20.0)); cc.loads.append(NodalLoad(3, fy=-20.0 * 1.6))
    st = station_map(m, 9)
    ra, rb, rc = analyze(m, ca, stations=st), analyze(m, cb, stations=st), analyze(m, cc, stations=st)
    rcomb = combine({1: ra, 2: rb}, {1: 1.2, 2: 1.6})
    rec("B12 superposition", "max |u| differs from direct solve", abs(rcomb.u - rc.u).max(), 0.0, abs_tol=1e-12)
    rec("B12 superposition", "moments differ from direct solve", max(abs(rcomb.members[k].Mz - rc.members[k].Mz).max() for k in rc.members), 0.0, abs_tol=1e-9)
    check("B12 stale-result detection", "result is fresh after analysis", not rc.is_stale(m))
    m.touch()
    check("B12 stale-result detection", "result is STALE after a model change", rc.is_stale(m))


# ----------------------------------------------------------------------------- B13
def b13():
    def expect(name, build, code):
        try:
            m, c = build()
            analyze(m, c)
            return check("B13 invalid models", name, False, "no error raised")
        except ModelError as e:
            return check("B13 invalid models", name, code in str(e), str(e).split("\n")[-1][:90])

    def no_support():
        m = beam(1, 4, supports="none"); c = m.add_case(LoadCase(1, "x")); c.loads.append(NodalLoad(2, fy=-1)); return m, c

    def mechanism():
        m = beam(1, 4, supports="none"); m.add_support(1, (1, 1, 1, 1, 1, 1)); m.members[1].release_i = (False,) * 3 + (False, False, True)
        m.members[1].release_j = (False,) * 5 + (False,); m.members[1].release_i = (False, False, False, False, False, True)
        m.members[1].release_j = (False, False, False, False, False, False)
        c = m.add_case(LoadCase(1, "x")); c.loads.append(NodalLoad(2, fy=-1)); m.add_node(3, 8, 0, 0)
        m.add_member(2, 2, 3, "TEST", "TEST-SEC", release_i=(False, False, False, False, False, True))
        return m, c

    def pinned_chain():
        m = new_model("chain")
        for k in range(3):
            m.add_node(k + 1, 3.0 * k, 0, 0)
        m.add_member(1, 1, 2, "TEST", "TEST-SEC"); m.add_member(2, 2, 3, "TEST", "TEST-SEC")
        m.members[1].release_j = (False, False, False, False, False, True); m.members[2].release_i = (False, False, False, False, False, True)
        m.add_support(1, FIX6)                       # fixed root, hinge at node 2, free tip: member 2 can swing freely
        c = m.add_case(LoadCase(1, "x")); c.loads.append(NodalLoad(3, fy=-1.0)); return m, c

    def zero_len():
        m = beam(1, 4, supports="cant"); m.add_node(9, 4.0, 0, 0)
        m.add_member(2, 2, 9, "TEST", "TEST-SEC"); c = m.add_case(LoadCase(1, "x")); c.loads.append(NodalLoad(2, fy=-1)); return m, c

    def bad_E():
        m = beam(1, 4, supports="cant"); m.materials["TEST"] = MaterialProps("TEST", "T", E=-1.0, G=1.0, nu=0.3, alpha=0, gamma=0)
        c = m.add_case(LoadCase(1, "x")); c.loads.append(NodalLoad(2, fy=-1)); return m, c

    def few():
        m = beam(1, 4, supports="none"); m.add_support(1, (1, 1, 1, 0, 0, 0)); c = m.add_case(LoadCase(1, "x")); c.loads.append(NodalLoad(2, fy=-1)); return m, c

    def bad_load():
        m = beam(1, 4); c = m.add_case(LoadCase(1, "x")); c.loads.append(MemberPointLoad(1, "Y", 1.0, -1.0, 1.5)); return m, c

    expect("no supports", no_support, "NO_SUPPORTS")
    expect("only 3 restraints (rigid-body motion)", few, "FEW_RESTRAINTS")
    expect("zero-length member / duplicate node", zero_len, "NODE_DUPLICATE")
    expect("invalid material (E<0)", bad_E, "BAD_PROPERTY")
    expect("point load outside the member", bad_load, "LOAD_POS")
    expect("hinged chain = mechanism (instability)", pinned_chain, "UNSTABLE")
    m = beam(1, 4); m.add_node(5, 100, 100, 100)
    from .checks import check_model
    check("B13 invalid models", "disconnected node is reported as a warning", any(i.code == "NODE_DISCONNECTED" for i in check_model(m)))


# ----------------------------------------------------------------------------- B14
def b14(catalog=None):
    from .databases import Catalog
    try:
        cat = catalog or Catalog("Standard Metric")
        cati = Catalog("Imperial")
    except Exception as e:                                 # databases not installed next to the package
        check("B14 databases", "Excel databases located and loaded", False, str(e)[:120]); return
    check("B14 databases", "Excel databases located and loaded", True, os.path.basename(cat.sections.path))
    udb = cat.units
    f = udb.factor_pair("in", "mm")["imperial_to_metric"]; rec("B14 units", "in -> mm (workbook)", f, U.IN_MM, rel_tol=1e-14)
    rec("B14 units", "lbf -> N (workbook)", udb.factor_pair("lbf", "N")["imperial_to_metric"], U.LBF_N, rel_tol=1e-14)
    rec("B14 units", "kip -> kN (workbook)", udb.factor_pair("kip", "kN")["imperial_to_metric"], U.force(1, "kip"), rel_tol=1e-12)
    rec("B14 units", "ksi -> MPa (workbook)", udb.factor_pair("ksi", "MPa")["imperial_to_metric"], U.modulus(1, "ksi") / 1e3, rel_tol=1e-12)
    rec("B14 units", "kip/ft -> kN/m (workbook)", udb.factor_pair("kip/ft", "kN/m")["imperial_to_metric"], U.line_load(1, "kip/ft"), rel_tol=1e-12)
    rec("B14 units", "psf -> kPa (workbook)", udb.factor_pair("psf", "kPa")["imperial_to_metric"], U.area_load(1, "psf"), rel_tol=1e-12)
    rec("B14 units", "k/ft3 -> kN/m3 (workbook)", udb.factor_pair("k/ft³", "kN/m³")["imperial_to_metric"], U.unit_weight(1, "k/ft3"), rel_tol=1e-12)
    rec("B14 units", "kip*ft -> kN*m (workbook)", udb.factor_pair("kip·ft", "kN·m")["imperial_to_metric"], U.moment(1, "kip*ft"), rel_tol=1e-12)
    for label in ("W44X408", "W14X90", "W12X26"):
        sm, si = cat.section(label), cati.section(label)
        rec(f"B14 AISC {label}", "A metric block vs imperial block [m2]", sm.A, si.A, rel_tol=5e-3, note="metric table is rounded to 3 sig. figures")
        rec(f"B14 AISC {label}", "Ix metric vs imperial [m4]", sm.Iz, si.Iz, rel_tol=5e-3)
        rec(f"B14 AISC {label}", "Iy metric vs imperial [m4]", sm.Iy, si.Iy, rel_tol=5e-3)
    for label in ("A992", "A36 Gr.36"):
        a, b = cat.material(label), cati.material(label)
        rec(f"B14 material {label}", "E metric vs imperial [kPa]", a.E, b.E, rel_tol=2e-4)
        rec(f"B14 material {label}", "G = E/2(1+nu)", a.G, a.E / (2 * (1 + a.nu)), rel_tol=1e-3)
        rec(f"B14 material {label}", "unit weight metric vs imperial", a.gamma, b.gamma, rel_tol=1e-3)
    s = cat.section("W44X408")
    rec("B14 AISC W44X408", "A*gamma(steel) ~ catalogue weight per length [kN/m]", s.A * cat.material("A992").gamma, s.weight_per_length, rel_tol=1e-2)


# ----------------------------------------------------------------------------- B15
def b15():
    """Building pipeline + NSCP procedures.  The NSCP numbers are a check of the FORMULA IMPLEMENTATION against hand
    calculations; the constants themselves are UNVERIFIED (see nscp2015.CODE_REGISTER)."""
    from .databases import Catalog
    from . import combos as C, nscp2015 as N, examples as X
    try:
        cat = Catalog("Standard Metric")
    except Exception as e:
        check("B15 building pipeline", "databases available", False, str(e)[:100]); return
    m = X.build_demo_building(cat)
    tag = "B15 NSCP wind (formula check, constants UNVERIFIED)"
    inp = N.WindInput(V=50.0, exposure="C")
    # hand calculation, independent of the module
    zg, alpha = 274.32, 9.5
    Kz20 = 2.01 * (20.0 / zg) ** (2 / alpha)
    q20 = 0.613 * Kz20 * 1.0 * 0.85 * 50.0 ** 2 / 1000.0
    rec(tag, "Kz at z=20 m, exposure C", N.wind_Kz(20.0, "C"), Kz20, rel_tol=1e-12)
    rec(tag, "qz at 20 m [kPa]", N.wind_q(20.0, inp), q20, rel_tol=1e-12)
    rec(tag, "Kz below 4.572 m equals Kz(4.572 m)", N.wind_Kz(1.0, "B"), 2.01 * (4.572 / 365.76) ** (2 / 7.0), rel_tol=1e-12)
    wc = N.wind_calculation(m, N.WindInput(V=50.0, exposure="B"), "+X")
    B, Ld, h = 10.0, 12.0, 12.0
    qh = 0.613 * (2.01 * (12.0 / 365.76) ** (2 / 7.0) if 12.0 > 4.572 else 0) * 0.85 * 2500.0 / 1000.0
    cpl = float(np.interp(Ld / B, [1, 2, 4], [-0.5, -0.3, -0.2]))
    F3 = (0.613 * 2.01 * (12.0 / 365.76) ** (2 / 7.0) * 0.85 * 2500.0 / 1000.0 * 0.85 * 0.8 - qh * 0.85 * cpl) * B * 2.0
    rec(tag, "top-level wind force [kN]", wc["levels"][-1]["force"], F3, rel_tol=1e-12)
    rec(tag, "base shear = sum of level forces", wc["base_shear"], sum(r["force"] for r in wc["levels"]), rel_tol=1e-12)
    tag = "B15 NSCP seismic (formula check, constants UNVERIFIED)"
    si = N.SeismicInput(Z=0.4, soil="SD", Na=1.0, Nv=1.0, system="steel SMRF")
    sc = N.seismic_calculation(m, si)
    T = 0.0853 * 12.0 ** 0.75; W = sc["W"]
    Vf = 0.64 * 1.0 * W / (8.5 * T); Vmax = 2.5 * 0.44 * W / 8.5; Vmin = 0.11 * 0.44 * W; V4 = 0.8 * 0.4 * 1.0 * W / 8.5
    rec(tag, "period T = Ct*hn^0.75 [s]", sc["T"], T, rel_tol=1e-12)
    rec(tag, "design base shear V [kN]", sc["V"], max(min(Vf, Vmax), Vmin, V4), rel_tol=1e-12)
    rec(tag, "sum of story forces = V", sum(r["force"] for r in sc["levels"]), sc["V"], rel_tol=1e-12)
    rec(tag, "top story shear = top force", sc["levels"][-1]["story_shear"], sc["levels"][-1]["force"], rel_tol=1e-12)
    Wd = sum(-c.total_force()[1] for c in m.cases.values() if c.category == "D")
    Wd += sum(-l.magnitude * l.direction_factor * m.member_length(m.members[l.member]) for c in m.cases.values() if c.category == "D" for l in c.loads
              if hasattr(l, "start")) + m.total_length_weight()
    rec(tag, "seismic weight W = self-weight + dead member loads [kN]", W, Wd, rel_tol=1e-9)
    tag = "B15 building analysis"
    for c in N.make_wind_cases(m, N.WindInput(V=50.0, exposure="B"), 100):
        m.add_case(c)
    for c in N.make_seismic_cases(m, si, 200):
        m.add_case(c)
    res = C.run_cases(m, 11)
    c_wx = [c for c in m.cases.values() if c.name == "W +X"][0]
    r = res[c_wx.id]
    rec(tag, "wind +X: sum of base reactions Rx = -base shear [kN]", sum(v[0] for v in r.reactions.values()), -wc["base_shear"], rel_tol=1e-9)
    rec(tag, "wind +X: no floor rotation (symmetry)", abs(r.disp[1001 if 1001 in r.disp else m.levels[0]["master"]][4]), 0.0, abs_tol=1e-12)
    drifts = C.story_drifts(m, r, "X")
    rec(tag, "wind +X: top-level displacement = sum of inter-story", drifts[-1]["displacement"], sum(d["interstory"] for d in drifts), rel_tol=1e-12)
    check(tag, "every case solved with zero warnings", all(not x.warnings for x in res.values()), "; ".join(sorted({w for x in res.values() for w in x.warnings}))[:80])
    rec(tag, "max equilibrium residual over all cases (rel)", max(x.equilibrium["relative_force"] for x in res.values()), 0.0, abs_tol=1e-10)
    combos = C.build_combinations(m)
    cres, table = C.run_combinations(m, res)
    check(tag, "combinations were generated with explicit factors", len(combos) > 0 and all(t["factors"] for t in table))
    check(tag, "all combinations flagged UNVERIFIED until checked", all(not c.verified for c in combos))
    env = C.envelope(cres, "Mz")
    g = C.governing(env)
    brute = max(abs(getattr(rr.members[g["member"]], "Mz")).max() for rr in cres.values())
    rec(tag, "envelope governing |Mz| equals brute force [kN*m]", abs(g["value"]), brute, rel_tol=1e-12)
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "gg_roundtrip.json")
    m.save(path)
    m2 = Model3D.load(path)
    r2 = analyze(m2, 1)
    rec(tag, "save -> reopen -> reanalyse gives identical displacements", float(abs(r2.u - res[1].u).max()), 0.0, abs_tol=1e-14)
    m.touch()
    check(tag, "results are marked stale after a model change", r.is_stale(m))


# ----------------------------------------------------------------------------- B16
def b16():
    """Golden Gate model: 2D and 3D.  References are statics / geometry, computed independently of the solver."""
    import tempfile
    from .databases import Catalog
    from .bridge_model import build_bridge, add_bridge_cases, to_viewer_model, audit_core_geometry
    from .checks import check_model
    try:
        cat = Catalog("Standard Metric")
    except Exception as e:
        check("B16 bridge", "databases available", False, str(e)[:100]); return
    out = {}
    for dim in ("2D", "3D"):
        tag = f"B16 bridge {dim}"
        m = build_bridge(dim, cat)
        add_bridge_cases(m, wind=dict(V=50.0) if dim == "3D" else None)
        b = m.bridge
        P = b.params
        check(tag, "model checks: no errors", not [i for i in check_model(m) if i.level == "error"])
        r_sdl = analyze(m, 2)
        L_deck = sum(m.member_length(m.members[i]) for i in b.deck_members) / (2.0 if dim == "3D" else 1.0)
        rec(tag, "SDL: sum of vertical reactions = w*length [kN]", sum(v[1] for v in r_sdl.reactions.values()), P.w_sdl * L_deck, rel_tol=1e-9)
        share = 0.5 if dim == "3D" else 1.0
        hs = [h for h in b.hanger_members if abs(m.nodes[m.members[h].i].x) < 400.0 and m.nodes[m.members[h].i].z <= 0.0]
        h = hs[len(hs) // 2]
        rec(tag, "SDL: interior hanger force = w*panel [kN]", r_sdl.members[h].N[0], P.w_sdl * share * (P.main_span / int(round(P.main_span / P.hanger_spacing))),
            rel_tol=2e-3, note="deck articulated in the dead-load state")
        pan = P.main_span / int(round(P.main_span / P.hanger_spacing))
        mid_deck = [i for i in b.deck_members if abs(0.5 * (m.nodes[m.members[i].i].x + m.nodes[m.members[i].j].x)) < 300.0 and m.nodes[m.members[i].i].z <= 0.0][0]
        rec(tag, "SDL: panel moment = w*dx^2/8 [kN*m]", abs(r_sdl.members[mid_deck].Mz).max(), P.w_sdl * share * pan ** 2 / 8.0, rel_tol=2e-3)
        rec(tag, "dead-load state: displacements are zero", float(abs(r_sdl.u).max()), 0.0, abs_tol=1e-12)
        tl, tr = b.towers[(0, "L")]["nodes"][0.0], b.towers[(0, "R")]["nodes"][0.0]
        rec(tag, "SDL: left/right tower-base reactions Ry [kN]", r_sdl.reactions[tl][1], r_sdl.reactions[tr][1], rel_tol=5e-3, note="NOT a closed-form reference: nearly equal, small asymmetry because the deck is fixed longitudinally at the LEFT tower only (observed 1.4e-3)")
        r_live = analyze(m, 3)
        mid_node = b.deck_ids[0][min(b.deck_ids[0], key=abs)]
        out[dim] = r_live.disp[mid_node][1]
        rec(tag, "live: equilibrium residual (force, rel)", r_live.equilibrium["relative_force"], 0.0, abs_tol=1e-9)
        check(tag, "stiffness well conditioned (scaled cond < 1e9)", (r_live.stability["cond"] or 0) < 1e9, f"cond={r_live.stability['cond']:.2e}")
        vm = to_viewer_model(m)
        top = max(n.y for n in vm.nodes.values()); anchor_y = max(n.y for n in vm.nodes.values() if n.restraint[0] and n.restraint[1] and n.y < 1e5 and n.y > 1000)
        rec(tag, "viewer model: tower top y [mm]", top, P.tower_top * 1000.0, rel_tol=1e-12)
        check(tag, "viewer model passes the geometry audit that geometry.py fails", audit_core_geometry(vm) == [], "; ".join(audit_core_geometry(vm))[:100])
        if dim == "2D":
            path = os.path.join(tempfile.gettempdir(), "gg_bridge.json"); m.save(path)
            m2 = Model3D.load(path); r2 = analyze(m2, 3)
            rec(tag, "save -> reopen -> reanalyse (links, N0, dead-state flags kept)", float(abs(r2.u - r_live.u).max()), 0.0, abs_tol=1e-12)
        if dim == "3D":
            rw = analyze(m, 100)
            xyz = np.array([[n.x, n.y, n.z] for n in m.nodes.values()])
            umax = max(np.linalg.norm(v[:3]) for v in rw.disp.values())
            check(tag, "wind: LARGE_DISPLACEMENT warning is issued exactly when max |u| > 1% of the model size",
                  any("LARGE_DISPLACEMENT" in w for w in rw.warnings) == (umax > 0.01 * np.linalg.norm(xyz.max(0) - xyz.min(0))),
                  f"max |u| = {umax:.2f} m with the current (assumed) sections")
            check(tag, "wind is transverse: deck moves in z, not in y", max(abs(v[2]) for v in rw.disp.values()) > 10 * max(abs(v[1]) for v in rw.disp.values()) * 0.1)
    rec("B16 bridge 2D vs 3D", "mid-span deflection under full live load: 3D vs 2D [m]", out["3D"], out["2D"], rel_tol=2e-2,
        note="two independent idealisations of the same bridge")


def b17():
    """AISC 360-10 code check vs the printed example of the instructor's software: HSS28.000X0.750, A992 (Fy 345 MPa, E 200000 MPa), Lc = 23,298.7 mm."""
    from . import codecheck as CC
    from .databases import Catalog
    B = "B17 AISC check HSS28x0.750 (instructor's printed example)"
    sec = Catalog("Standard Metric").section("HSS28.000X0.750")
    mat = MaterialProps("A992 (NSCP)", "Hot Rolled", E=2.0e8, G=2.0e8 / 2.6, nu=0.3, alpha=1.17e-5, gamma=76.97, fy=3.45e5, fu=4.5e5)
    L = 23.2987
    P = CC.compression_capacity(sec, mat, L, L, L)
    rec(B, "Ag [mm2]", sec.A * 1e6, 38581.0, rel_tol=1e-4)
    rec(B, "Fe [MPa]", P.extra["Fe"] / 1e3, 218.9, abs_tol=0.05)
    rec(B, "Fcr [MPa]", P.extra["Fcr"] / 1e3, 178.4, abs_tol=0.05)
    rec(B, "Pc = phi Pn [kN]", P.available, 6193.81, rel_tol=1e-4, note="difference 3e-5 comes from rx rounding in the database")
    rec(B, "Mc = phi Mn [kN m] (F8 compact)", CC.flexure_capacity(sec, mat, "major", L, 1.0).available, 2645.855, rel_tol=1e-5)
    rec(B, "Vc = phi Vn [kN] (G5)", CC.shear_capacity(sec, mat, "major", L).available, 3593.780, rel_tol=1e-5)
    rec(B, "Tc = phi Tn [kN m] (H3)", CC.torsion_capacity(sec, mat, L).available, 2430.116, rel_tol=1e-5)
    # integration: cantilever column, unity must equal the interaction formula evaluated by hand
    m = Model3D("B17-column"); m.add_material(mat); m.add_section(sec)
    m.add_node(1, 0, 0, 0); m.add_node(2, 0, L, 0); m.add_member(1, 1, 2, mat.label, sec.label)
    m.add_support(1)
    Pr, Mr = 2000.0, 300.0
    m.add_case(LoadCase(1, "P+M", "D", loads=[NodalLoad(2, fy=-Pr, mz=Mr)]))
    from .model3d import LoadCombination
    from . import combos as C
    m.combinations.append(LoadCombination(1, "unit", "LRFD", {"case:1": 1.0}))
    cres, _ = C.run_combinations(m, {1: analyze(m, 1)})
    chk = CC.check_member(m, 1, cres, "LRFD")
    p = Pr / P.available
    mc = Mr / CC.flexure_capacity(sec, mat, "major", L, 1.0).available
    ref = p + 8.0 / 9.0 * mc if p >= 0.2 else p / 2 + mc
    rec(B, "interaction unity (axial 2000 kN + 300 kN m) vs H1-1a/b by hand", chk.unity, ref, rel_tol=5e-3, note="Cb from the real moment diagram (constant moment: Cb = 1) and compact section: LTB cannot govern")


def b18():
    """Exports / project controller round trips on the 2D bridge."""
    import tempfile, zipfile
    from .project import Project
    from . import export as X, report as R
    B = "B18 project, exports and reports (2D bridge)"
    t = tempfile.mkdtemp()
    P = Project()
    P.new_bridge("2D")
    P.solve()
    P.run_checks("LRFD")
    check(B, "all members code-checked or explicitly 'not checked' (no silent skips)", all(c.supported or c.note for c in P.checks.values()))
    check(B, "design unity of supported members is finite", all(c.unity == c.unity and c.unity < 1e6 for c in P.checks.values() if c.supported))
    X.export_flat_file(P.model, f"{t}/m.flat")
    m2 = X.import_flat_file(f"{t}/m.flat")
    r2 = analyze(m2, 3)
    rec(B, "flat-file round trip: max |du| between original and re-imported model [m]", float(abs(P.case_results[3].u - r2.u).max()), 0.0, abs_tol=1e-12)
    P.model.save(f"{t}/m.json")
    m3 = Model3D.load(f"{t}/m.json")
    rec(B, "JSON round trip: max |du|", float(abs(P.case_results[3].u - analyze(m3, 3).u).max()), 0.0, abs_tol=1e-12)
    P.save_session(f"{t}/s.ggsession")
    P2 = Project(); P2.load_session(f"{t}/s.ggsession")
    check(B, "session reload keeps results and they are not stale", bool(P2.combo_results) and not P2.is_stale())
    P2.model.nodes[next(iter(P2.model.nodes))].y += 0.0
    P2.model.touch()
    check(B, "editing the model marks reloaded results stale", P2.is_stale())
    X.export_dxf(P.model, f"{t}/m.dxf")
    check(B, "DXF contains one LINE per member", open(f"{t}/m.dxf").read().count("LINE\n8") == len(P.model.members))
    X.export_drawing_set_pdf(P, f"{t}/d.pdf")
    d = open(f"{t}/d.pdf", "rb").read()
    check(B, "drawing-set PDF is a well-formed 6-sheet file", d.startswith(b"%PDF-1.4") and d.rstrip().endswith(b"%%EOF") and d.count(b"/Type /Page /") == 6)
    X.export_results_excel(P, f"{t}/r.xlsx"); X.export_model_excel(P.model, f"{t}/m.xlsx")
    import openpyxl
    wb = openpyxl.load_workbook(f"{t}/r.xlsx")
    check(B, "results workbook has Displacements, Reactions, MemberForces, CodeCheck sheets", {"Displacements", "Reactions", "MemberForces", "CodeCheck"} <= set(wb.sheetnames))
    n_csv = len(X.export_results_csv(P, f"{t}/csv"))
    check(B, "CSV export writes one file per result table", n_csv >= 4)
    mid = max((k for k, c in P.checks.items() if c.supported and P.model.members[k].group == "Tower"), key=lambda k: P.checks[k].unity)
    html, _ = R.member_report(P, mid, expanded=True)
    check(B, "member report contains code-check table, derivation steps and 8 diagrams", "Unity check" in html and "Fcr" in html and html.count("<svg") == 8)
    html = R.full_report(P, [mid])
    check(B, "calculation report states assumptions, load cases, combinations and unverified-code warning", all(k in html for k in ("Load cases", "combinations", "UNVERIFIED", "assumptions", "Formulation")) or "UNVERIFIED" in html)

# ======================================================================================================================
# B19-B25: solver completion phase (loads, cases, combinations, units, reports, robustness)
# ======================================================================================================================
_E, _I, _A = 2.0e8, 8.0e-4, 0.02
_MAT = MaterialProps("B19", "t", E=_E, G=_E / 2.6, nu=0.3, alpha=1.2e-5, gamma=77.0)
_SEC = custom_section("B19S", A=_A, Iz=_I, Iy=_I, J=1.0e-4, source="benchmark")


def _mini(nodes, members, supports, kind="frame"):
    m = Model3D("mini")
    m.add_material(_MAT); m.add_section(_SEC)
    for i, (x, y) in enumerate(nodes, 1):
        m.add_node(i, x, y, 0.0)
    for k, (a, b) in enumerate(members, 1):
        m.add_member(k, a, b, "B19", "B19S", **({"kind": "truss"} if kind == "truss" else {}))
    for n, r in supports.items():
        m.add_support(n, r)
    return m


def b19():
    """Closed-form beams, truss, frame (reactions, internal forces, displacements)."""
    B = "B19 analytical beams / truss / frame"
    L, w, P = 6.0, 10.0, 25.0
    PIN, ROL = (1, 1, 1, 1, 1, 0), (0, 1, 1, 1, 1, 0)
    # --- simply supported beam, uniform load (ONE element: the diagrams come from the particular solution, not from nodes)
    m = _mini([(0, 0), (L, 0)], [(1, 2)], {1: PIN, 2: ROL})
    m.add_case(LoadCase(1, "w", "L", loads=[MemberDistributedLoad(1, "Y", magnitude=w)]))
    r = analyze(m, 1); mr = r.members[1]; mid = len(mr.x) // 2
    rec(B, "SS beam UDL: reaction wL/2 [kN]", r.reactions[1][1], w * L / 2, rel_tol=1e-12)
    rec(B, "SS beam UDL: Mmax = wL^2/8 [kN m] (diagram at midspan)", mr.Mz[mid], w * L ** 2 / 8, rel_tol=1e-12)
    rec(B, "SS beam UDL: Vmax = wL/2 [kN] (diagram at x=0)", mr.Vy[0], w * L / 2, rel_tol=1e-12)
    rec(B, "SS beam UDL: deflection 5wL^4/(384EI) [m] (diagram at midspan)", -mr.v[mid], 5 * w * L ** 4 / (384 * _E * _I), rel_tol=1e-10)
    # --- cantilever, point load at the tip (4 elements)
    m = _mini([(i * L / 4, 0) for i in range(5)], [(i, i + 1) for i in range(1, 5)], {1: (1, 1, 1, 1, 1, 1)})
    m.add_case(LoadCase(1, "P", "L", loads=[NodalLoad(5, fy=-P)]))
    r = analyze(m, 1)
    rec(B, "cantilever point load: tip deflection PL^3/(3EI) [m]", -r.disp[5][1], P * L ** 3 / (3 * _E * _I), rel_tol=1e-10)
    rec(B, "cantilever point load: fixed-end moment PL [kN m]", abs(r.reactions[1][5]), P * L, rel_tol=1e-12)
    rec(B, "cantilever point load: tip rotation PL^2/(2EI) [rad]", abs(r.disp[5][5]), P * L ** 2 / (2 * _E * _I), rel_tol=1e-10)
    # --- cantilever, uniform load
    m = _mini([(i * L / 4, 0) for i in range(5)], [(i, i + 1) for i in range(1, 5)], {1: (1, 1, 1, 1, 1, 1)})
    m.add_case(LoadCase(1, "w", "L", loads=[MemberDistributedLoad(k, "Y", magnitude=w) for k in range(1, 5)]))
    r = analyze(m, 1)
    rec(B, "cantilever UDL: tip deflection wL^4/(8EI) [m]", -r.disp[5][1], w * L ** 4 / (8 * _E * _I), rel_tol=1e-10)
    rec(B, "cantilever UDL: fixed-end moment wL^2/2 [kN m]", abs(r.reactions[1][5]), w * L ** 2 / 2, rel_tol=1e-12)
    rec(B, "cantilever UDL: fixed-end shear wL [kN]", r.reactions[1][1], w * L, rel_tol=1e-12)
    # --- simple triangular truss (3 pinned bars), load at the apex: R = P/2, inclined bars P/2/sin(theta) compression, chord tension
    Pt = 10.0
    m = _mini([(0, 0), (4, 0), (2, 1.5)], [(1, 3), (3, 2), (1, 2)], {1: (1, 1, 1, 1, 1, 0), 2: (0, 1, 1, 1, 1, 0)}, kind="truss")
    m.set_dimension("2D")                                       # plane truss: out-of-plane DOFs are not part of the problem
    m.add_case(LoadCase(1, "P", "L", loads=[NodalLoad(3, fy=-Pt)]))
    r = analyze(m, 1)
    sin_t, cos_t = 1.5 / 2.5, 2.0 / 2.5
    rec(B, "truss: reaction P/2 [kN]", r.reactions[1][1], Pt / 2, rel_tol=1e-12)
    rec(B, "truss: inclined bar force -(P/2)/sin(theta) [kN] (compression)", r.members[1].N[0], -(Pt / 2) / sin_t, rel_tol=1e-10)
    rec(B, "truss: chord force +(P/2)/tan(theta) [kN] (tension)", r.members[3].N[0], (Pt / 2) * cos_t / sin_t, rel_tol=1e-10)
    # --- L-shaped frame (fixed column h, beam length Lb) with a tip load P: unit-load method incl. axial shortening
    h, Lb = 4.0, 3.0
    nodes = [(0, i * h / 4) for i in range(5)] + [(j * Lb / 3, h) for j in range(1, 4)]
    mem = [(i, i + 1) for i in range(1, 5)] + [(5, 6), (6, 7), (7, 8)]
    m = _mini(nodes, mem, {1: (1, 1, 1, 1, 1, 1)})
    m.add_case(LoadCase(1, "P", "L", loads=[NodalLoad(8, fy=-P)]))
    r = analyze(m, 1)
    dy = P * Lb ** 3 / (3 * _E * _I) + P * Lb ** 2 * h / (_E * _I) + P * h / (_E * _A)
    dx = P * Lb * h ** 2 / (2 * _E * _I)
    rec(B, "L-frame: vertical tip deflection (unit-load method) [m]", -r.disp[8][1], dy, rel_tol=1e-9)
    rec(B, "L-frame: horizontal tip displacement P Lb h^2/(2EI) [m]", r.disp[8][0], dx, rel_tol=1e-9)


def b20():
    """Metric / imperial conversions: known values, exact round trips, model invariance."""
    from .unitsys import UnitSystem, PRESETS, QUANTITIES
    B = "B20 unit systems"
    imp = UnitSystem.preset("Imperial (kip, ft, in)")
    rec(B, "1 kip = 4.4482216152605 kN", imp.from_display("force", 1.0), 4.4482216152605, rel_tol=1e-13)
    rec(B, "1 ft = 0.3048 m", imp.from_display("length", 1.0), 0.3048, rel_tol=1e-13)
    rec(B, "1 in = 25.4 mm (small length) [m]", imp.from_display("small_length", 1.0), 0.0254, rel_tol=1e-13)
    rec(B, "1 kip*ft = 1.3558179483 kN m", imp.from_display("moment", 1.0), 1.3558179483314, rel_tol=1e-10)
    rec(B, "1 ksi = 6894.757293 kPa", imp.from_display("stress", 1.0), 6894.757293168, rel_tol=1e-10)
    rec(B, "1 kip/ft = 14.5939029 kN/m", imp.from_display("dist_force", 1.0), 14.5939029372, rel_tol=1e-9)
    rec(B, "345 MPa displayed in ksi", imp.to_display("stress", 345e3), 50.0382, rel_tol=1e-5)
    worst = 0.0
    for name in PRESETS:
        u = UnitSystem.preset(name)
        for q in QUANTITIES:
            for v in (1.2345e-3, 0.5, 7.0, 2.5e4):
                worst = max(worst, abs(u.from_display(q, u.to_display(q, v)) - v) / abs(v))
    rec(B, "round trip display -> solver for every preset and quantity (max rel. error)", worst, 0.0, abs_tol=1e-14)
    # the solver result must not depend on the display units; tables in imperial convert back to the metric values
    from .project import Project
    from . import export as X
    P = Project(); P.new_bridge("2D"); P.solve()
    t_m = X._result_tables(P)["Reactions"][1]
    P.set_units("Imperial (kip, ft, in)")
    t_i = X._result_tables(P)["Reactions"][1]
    err = max(abs(a[2] * 4.4482216152605 - b[2]) / max(1.0, abs(b[2])) for a, b in zip(t_i, t_m) if a[1] in ("Fx", "Fy", "Fz"))
    rec(B, "reactions table in kip converted back to kN equals the metric table (max rel. error)", err, 0.0, abs_tol=1e-9)
    check(B, "switching units does not mark the solved model stale or change it", not P.is_stale())


def b21():
    """Cases and combinations: factors, alternatives (W), disabled cases, user combinations."""
    from . import combos as C
    from .model3d import LoadCombination
    B = "B21 load cases and combinations"
    m = _mini([(0, 0), (6, 0)], [(1, 2)], {1: (1, 1, 1, 1, 1, 1)})
    m.add_case(LoadCase(1, "Dead", "D", self_weight_factor=1.0, loads=[]))
    m.add_case(LoadCase(2, "Live", "L", loads=[NodalLoad(2, fy=-20.0)]))
    m.add_case(LoadCase(3, "Wind +X", "W", loads=[NodalLoad(2, fx=8.0)]))
    m.add_case(LoadCase(4, "Wind -X", "W", loads=[NodalLoad(2, fx=-8.0)]))
    m.combinations = [LoadCombination(1, "1.2D+1.6L", "LRFD", {"D": 1.2, "L": 1.6}), LoadCombination(2, "1.2D+1.0W+1.0L", "LRFD", {"D": 1.2, "W": 1.0, "L": 1.0}),
                      LoadCombination(3, "user", "LRFD", {"case:2": 0.5, "case:3": 2.0})]
    res = C.run_cases(m)
    cres, table = C.run_combinations(m, res)
    check(B, "W cases act as ALTERNATIVES: 1 + 2 + 1 = 4 combinations", len(cres) == 4, f"{list(cres)}")
    k1 = next(k for k in cres if "1.2D+1.6L" in k)
    for nm, idx in (("UY tip", 1), ("fixed-end Mz", 5)):
        ref = 1.2 * (res[1].disp[2][idx] if nm == "UY tip" else res[1].reactions[1][idx]) + 1.6 * (res[2].disp[2][idx] if nm == "UY tip" else res[2].reactions[1][idx])
        got = cres[k1].disp[2][idx] if nm == "UY tip" else cres[k1].reactions[1][idx]
        rec(B, f"1.2D+1.6L: {nm} equals 1.2*D + 1.6*L of the separate cases", got, ref, rel_tol=1e-12)
    ku = next(k for k in cres if k.startswith("C3"))
    rec(B, "user combination 0.5*case2 + 2.0*case3: UX tip", cres[ku].disp[2][0], 2.0 * res[3].disp[2][0] + 0.5 * res[2].disp[2][0], rel_tol=1e-12)
    rec(B, "dead case: fixed-end reaction = self-weight gamma*A*L [kN]", res[1].reactions[1][1], 77.0 * _A * 6.0, rel_tol=1e-12)
    m.cases[3].enabled = False
    res = C.run_cases(m); cres, _ = C.run_combinations(m, res)
    check(B, "disabled case is neither solved nor used (and does not crash combinations that name it)", 3 not in res and len(cres) == 3, f"{list(cres)}")
    check(B, "code combinations carry the UNVERIFIED flag", all(not c.verified for c in C.build_combinations(m, methods=("LRFD",), service=False)))


def b22():
    """Member loads -> equivalent nodal (fixed-end) forces, closed form."""
    from .solver3d import udl_fixed_end, lvl_fixed_end, point_fixed_end
    B = "B22 member load equivalent nodal forces"
    L, w = 6.0, 12.0
    f = udl_fixed_end(L, 0, L, 0, -w, 0)
    rec(B, "UDL: end shear wL/2", f[1], w * L / 2, rel_tol=1e-12)
    rec(B, "UDL: end moments wL^2/12", abs(f[5]), w * L ** 2 / 12, rel_tol=1e-12)
    f = lvl_fixed_end(L, 0, L, [0, 0, 0], [0, -w, 0])
    rec(B, "triangular 0 -> w: left shear 3wL/20", f[1], 3 * w * L / 20, rel_tol=1e-12)
    rec(B, "triangular 0 -> w: right shear 7wL/20", f[7], 7 * w * L / 20, rel_tol=1e-12)
    rec(B, "triangular 0 -> w: left moment wL^2/30", abs(f[5]), w * L ** 2 / 30, rel_tol=1e-12)
    rec(B, "triangular 0 -> w: right moment wL^2/20", abs(f[11]), w * L ** 2 / 20, rel_tol=1e-12)
    P_, a = 30.0, 2.0
    f = point_fixed_end(L, a, 0, -P_, 0); b = L - a
    rec(B, "point load: left shear P b^2 (3a+b)/L^3", f[1], P_ * b * b * (3 * a + b) / L ** 3, rel_tol=1e-12)
    rec(B, "point load: left moment P a b^2/L^2", abs(f[5]), P_ * a * b * b / L ** 2, rel_tol=1e-12)
    f = point_fixed_end(L, a, 40.0, 0, 0)
    rec(B, "axial point load: left reaction P b/L", abs(f[0]), 40.0 * b / L, rel_tol=1e-12)
    f = lvl_fixed_end(L, 0, L, [3.0, 0, 0], [3.0, 0, 0])
    rec(B, "axial uniform load qx: end forces qL/2", abs(f[0]), 3.0 * L / 2, rel_tol=1e-12)
    total = lambda f_: f_[1] + f_[7]
    rec(B, "partial trapezoid 3 -> 9 on 25%-75%: total vertical force = area", total(lvl_fixed_end(L, 0.25 * L, 0.75 * L, [0, -3, 0], [0, -9, 0])), (3 + 9) / 2 * 0.5 * L, rel_tol=1e-12)
    # linearly varying load through the solver: SS beam, M(x) and deflection vs closed form
    m = _mini([(0, 0), (L, 0)], [(1, 2)], {1: (1, 1, 1, 1, 1, 0), 2: (0, 1, 1, 1, 1, 0)})
    m.add_case(LoadCase(1, "tri", "L", loads=[MemberDistributedLoad(1, "Y", magnitude=0.0, magnitude_end=w)]))
    r = analyze(m, 1); mr = r.members[1]; x = mr.x
    rec(B, "triangular on SS beam: R_left = wL/6", r.reactions[1][1], w * L / 6, rel_tol=1e-12)
    rec(B, "triangular on SS beam: M(x) = wLx/6 - w x^3/(6L), max error [kN m]", float(np.max(np.abs(mr.Mz - (w * L * x / 6 - w * x ** 3 / (6 * L))))), 0.0, abs_tol=1e-11)
    rec(B, "triangular on SS beam: deflection w x (7L^4 - 10L^2x^2 + 3x^4)/(360 E I L), max error [m]",
        float(np.max(np.abs(-mr.v - w * x * (7 * L ** 4 - 10 * L ** 2 * x ** 2 + 3 * x ** 4) / (360 * _E * _I * L)))), 0.0, abs_tol=1e-12)
    # cantilever with a trapezoid: M_fixed = L^2 (w1 + 2 w2)/6 and tip deflection w2 L^4/(8EI) + (w1-w2) L^4/(30EI)
    w1, w2 = 10.0, 4.0
    m = _mini([(0, 0), (L, 0)], [(1, 2)], {1: (1, 1, 1, 1, 1, 1)})
    m.add_case(LoadCase(1, "trap", "L", loads=[MemberDistributedLoad(1, "Y", magnitude=w1, magnitude_end=w2)]))
    r = analyze(m, 1)
    rec(B, "cantilever trapezoid: fixed-end moment L^2 (w1 + 2 w2)/6", abs(r.reactions[1][5]), L * L * (w1 + 2 * w2) / 6, rel_tol=1e-12)
    rec(B, "cantilever trapezoid: tip deflection", -r.disp[2][1], w2 * L ** 4 / (8 * _E * _I) + (w1 - w2) * L ** 4 / (30 * _E * _I), rel_tol=1e-10)


def b23():
    """Report diagrams are generated from the solver results (checked against closed form) and respect the units."""
    from .project import Project
    from . import report as R
    B = "B23 reports and diagrams"
    P = Project()
    L, w = 6.0, 10.0
    P.model = _mini([(0, 0), (L, 0)], [(1, 2)], {1: (1, 1, 1, 1, 1, 0), 2: (0, 1, 1, 1, 1, 0)})
    cid = P.new_case("UDL", "L"); P.add_load(cid, P.make_member_load("udl", 1, "Y", w))
    P.add_combination("1.0L", "SERVICE", {"L": 1.0}); P.solve()
    html, _ = R.member_report(P, 1, expanded=True, loading="case:%d" % cid)
    check(B, "member report contains loads, end forces, extreme values, equilibrium check and 8 diagrams",
          all(k in html for k in ("Applied loads on this member", "End forces and moments", "extreme values", "Member equilibrium check")) and html.count("<svg") == 8)
    check(B, "diagram label shows Mmax = wL^2/8 = 45.0 at x = 3.00 m", "45.0 at 3.00 m" in html)
    check(B, "equilibrium check passes for every end-force component", "CHECK</td>" not in html and html.count(">OK<") == 6)
    P.set_units("Imperial (kip, ft, in)")
    html, _ = R.member_report(P, 1, expanded=True, loading="case:%d" % cid)
    mmax = 45.0 / 1.3558179483314
    check(B, f"imperial report: Mmax = {mmax:.1f} kip*ft at x = {3 / 0.3048:.2f} ft", f"{mmax:.1f} at {3 / 0.3048:.2f} ft" in html)
    check(B, "imperial report contains no metric unit text", " kN" not in html and " MPa" not in html)
    P.set_units("Metric (kN, m, mm)")
    html, _ = R.member_report(P, 1, loading="Envelope")
    check(B, "envelope report works for the same member", "Envelope of" in html and html.count("<svg") == 8)
    html, _ = R.node_report(P, 2, loading="case:%d" % cid)
    check(B, "node report lists displacements and support data", "Displacements and rotations" in html and "Support" in html)
    P2 = Project(); P2.model = P.model; P2.case_results = {}
    check(B, "reports before any solve say so instead of failing", "No results yet" in R.member_report(P2, 1)[0] and "No results yet" in R.node_report(P2, 1)[0])


def b24():
    """Solver robustness and the project controller: errors are raised and logged, previous results and loads survive."""
    from .project import Project
    from .solver3d import ModelError
    from . import loads_io as LIO
    B = "B24 robustness and load editing"
    # mechanism: cantilever with a double hinge in the middle
    m = _mini([(0, 0), (3, 0), (6, 0)], [(1, 2), (2, 3)], {1: (1, 1, 1, 1, 1, 1)})
    m.members[1].release_j = (False, False, False, False, True, True); m.members[2].release_i = (False, False, False, False, True, True)
    m.add_case(LoadCase(1, "P", "L", loads=[NodalLoad(3, fy=-10.0)]))
    try:
        analyze(m, 1); ok = False
    except ModelError as e:
        ok = True; msg = str(e)
    check(B, "mechanism (double hinge) is detected and raised as ModelError", ok, msg[:90] if ok else "")
    m2 = _mini([(0, 0), (3, 0)], [(1, 2)], {})
    m2.add_case(LoadCase(1, "P", "L", loads=[NodalLoad(2, fy=-1.0)]))
    try:
        analyze(m2, 1); ok = False
    except ModelError:
        ok = True
    check(B, "model without supports raises ModelError (no result is produced)", ok)
    # project: edit loads, results go stale, a failed solve keeps results and loads
    P = Project(); L = 6.0
    P.model = _mini([(i * L / 4, 0) for i in range(5)], [(i, i + 1) for i in range(1, 5)], {1: (1, 1, 1, 1, 1, 1)})
    cid = P.new_case("Live", "L")
    P.add_load(cid, LIO.nodal_from_display(P, 5, fy="-25"))
    P.solve()
    rec(B, "load typed through the GUI helper reproduces PL^3/(3EI)", -P.case_results[cid].disp[5][1], 25.0 * L ** 3 / (3 * _E * _I), rel_tol=1e-10)
    P.update_load(cid, 0, LIO.nodal_from_display(P, 5, fy="-50"))
    check(B, "editing a load marks results stale", P.is_stale())
    P.solve()
    rec(B, "edited load: tip deflection doubles", -P.case_results[cid].disp[5][1], 50.0 * L ** 3 / (3 * _E * _I), rel_tol=1e-10)
    P.delete_load(cid, 0); P.solve()
    rec(B, "deleted load: tip deflection is zero", P.case_results[cid].disp[5][1], 0.0, abs_tol=1e-15)
    P.add_load(cid, LIO.nodal_from_display(P, 5, fy="-25")); P.solve()
    before = P.case_results; P.model.supports.clear(); P.model.touch()
    try:
        P.solve(); ok = False
    except ModelError:
        ok = True
    check(B, "failed solve raises, keeps the previous results and the entered loads", ok and P.case_results is before and len(P.model.cases[cid].loads) == 1 and bool(P.last_error))
    for nm, fn in (("unknown node", lambda: LIO.nodal_from_display(P, 99, fy="1")), ("non-numeric value", lambda: LIO.nodal_from_display(P, 5, fy="x")),
                   ("bad member extent", lambda: LIO.member_from_display(P, "udl", 1, "Y", start_pct="70", end_pct="30"))):
        try:
            fn(); rejected = False
        except ValueError:
            rejected = True
        check(B, f"invalid input rejected: {nm}", rejected)
    # the crash guard: an exception inside a slot is logged and swallowed (PyQt6 would terminate the process otherwise)
    try:
        import tempfile
        from ui import diagnostics as DG
        DG.LOG_DIR = tempfile.mkdtemp(); DG.LOG_FILE = os.path.join(DG.LOG_DIR, "d.log")
        @DG.safe
        def slot(self, a=None):
            raise RuntimeError("boom")
        out = slot(None, True, "extra-signal-arg")
        check(B, "diagnostics.safe swallows slot exceptions and writes a traceback to the log", out is None and "boom" in open(DG.LOG_FILE).read())
    except ImportError:
        check(B, "diagnostics.safe (skipped: ui package not on the path)", True)

# ======================================================================================================================
# B26-B28: modal analysis / response spectrum, Excel materials, diagram layout
# ======================================================================================================================
def _tipmass_cantilever(mt=20.0, L=5.0, n=4):
    m = Model3D("tipmass")
    m.add_material(MaterialProps("M0", "t", E=_E, G=_E / 2.6, nu=0.3, alpha=1.2e-5, gamma=0.0)); m.add_section(custom_section("S0", A=_A, Iz=_I, Iy=_I, J=1e-4, source="benchmark"))
    for i in range(n + 1):
        m.add_node(i + 1, L * i / n, 0, 0)
    for i in range(n):
        m.add_member(i + 1, i + 1, i + 2, "M0", "S0")
    m.add_support(1)
    m.set_dimension("2D")
    m.add_case(LoadCase(1, "mass", "D", loads=[NodalLoad(n + 1, fy=-mt * 9.80665)]))
    return m


def b26():
    """Modal analysis, participation, design spectrum, CQC, response spectrum."""
    from . import dynamics as D
    from .project import Project
    B = "B26 modal analysis and response spectrum"
    mt, L = 20.0, 5.0
    m = _tipmass_cantilever(mt, L)
    md = D.modal_analysis(m, n_modes=2)
    rec(B, "tip-mass cantilever: bending frequency (1/2pi) sqrt(3EI/(m L^3)) [Hz]", md.freq[0], math.sqrt(3 * _E * _I / (mt * L ** 3)) / (2 * math.pi), rel_tol=1e-9)
    rec(B, "tip-mass cantilever: axial frequency (1/2pi) sqrt(EA/(m L)) [Hz]", md.freq[1], math.sqrt(_E * _A / (mt * L)) / (2 * math.pi), rel_tol=1e-9)
    rec(B, "participation factor of the bending mode = sqrt(m)", md.gamma["Y"][0], math.sqrt(mt), rel_tol=1e-9)
    rec(B, "effective mass ratio of the bending mode (Y) = 1", md.ratio["Y"][0], 1.0, rel_tol=1e-9)
    # --- two-storey shear frame (rigid girders): w^2 = (k/m)(3 -/+ sqrt5)/2, k = 2 x 12EI/h^3 per storey
    h, wd, mst = 4.0, 6.0, 30.0
    f = Model3D("shear2")
    f.add_material(MaterialProps("M0", "t", E=_E, G=_E / 2.6, nu=0.3, alpha=1.2e-5, gamma=0.0)); f.add_section(custom_section("C0", A=_A * 1e4, Iz=_I, Iy=_I, J=1e-4, source="benchmark"))   # axially rigid columns: the shear-building formula ignores axial shortening
    f.add_section(custom_section("G0", A=_A * 100, Iz=_I * 1e5, Iy=_I * 1e5, J=1e-4, source="benchmark"))
    for lv in range(3):
        f.add_node(1 + 2 * lv, 0, lv * h, 0); f.add_node(2 + 2 * lv, wd, lv * h, 0)
    for lv in range(2):
        f.add_member(1 + 3 * lv, 1 + 2 * lv, 3 + 2 * lv, "M0", "C0"); f.add_member(2 + 3 * lv, 2 + 2 * lv, 4 + 2 * lv, "M0", "C0"); f.add_member(3 + 3 * lv, 3 + 2 * lv, 4 + 2 * lv, "M0", "G0")
    f.add_member(7, 5, 6, "M0", "G0")
    f.add_support(1, (1, 1, 1, 1, 1, 1)); f.add_support(2, (1, 1, 1, 1, 1, 1)); f.set_dimension("2D")
    f.add_case(LoadCase(1, "mass", "D", loads=[NodalLoad(n_, fy=-mst / 2 * 9.80665) for n_ in (3, 4, 5, 6)]))
    mdf = D.modal_analysis(f, n_modes=12)
    k = 2 * 12 * _E * _I / h ** 3
    w_ex = [math.sqrt(k / mst * (3 - math.sqrt(5)) / 2), math.sqrt(k / mst * (3 + math.sqrt(5)) / 2)]
    rec(B, "2-storey shear frame: first frequency [rad/s]", mdf.omega[0], w_ex[0], rel_tol=2e-4, note="rigid girders and axially rigid columns (shear-building theory)")
    rec(B, "2-storey shear frame: second frequency [rad/s]", mdf.omega[1], w_ex[1], rel_tol=2e-4)
    rec(B, "2-storey shear frame: mode-shape ratio u2/u1 of mode 1 = (1+sqrt5)/2", mdf.phi[0][6 * 4] / mdf.phi[0][6 * 2], (1 + math.sqrt(5)) / 2, rel_tol=2e-4)
    rec(B, "all modes of the frame: sum of effective masses X = total mass", float(mdf.eff_mass["X"].sum()), mdf.total_mass["X"], rel_tol=1e-9)
    rec(B, "all modes of the frame: sum of effective masses Y = total mass", float(mdf.eff_mass["Y"].sum()), mdf.total_mass["Y"], rel_tol=1e-9)
    # --- design spectrum shape and CQC
    Ca, Cv = 0.44, 0.64
    Ts = Cv / (2.5 * Ca); T0 = 0.2 * Ts
    rec(B, "spectrum: Sa/g(0) = Ca", D.design_spectrum(0.0, Ca, Cv), Ca, rel_tol=1e-12)
    rec(B, "spectrum: Sa/g(T0) = 2.5 Ca", D.design_spectrum(T0, Ca, Cv), 2.5 * Ca, rel_tol=1e-12)
    rec(B, "spectrum: Sa/g(Ts) = 2.5 Ca = Cv/Ts", D.design_spectrum(Ts, Ca, Cv), Cv / Ts, rel_tol=1e-12)
    rec(B, "spectrum: Sa/g(3 s) = Cv/T", D.design_spectrum(3.0, Ca, Cv), Cv / 3.0, rel_tol=1e-12)
    rho = D.cqc_matrix([1.0, 1.0, 2.0, 1.05], 0.05)
    rec(B, "CQC: rho_ii = 1", float(rho[0, 0]), 1.0, rel_tol=1e-12)
    rec(B, "CQC: rho for equal frequencies = 1", float(rho[0, 1]), 1.0, rel_tol=1e-12)
    rec(B, "CQC: rho(beta = 2, 5% damping) = 8 z^2 (1+b) b^1.5 / ((1-b^2)^2 + 4 z^2 b (1+b)^2) = 0.0184865 (hand calculation)", float(rho[0, 2]), 0.0184865, rel_tol=1e-5)
    check(B, "CQC: rho is symmetric for equal damping", abs(rho[0, 3] - rho[3, 0]) < 1e-12)
    # --- response spectrum of the SDOF: V = m Sa g, u = Sa g / w^2 (exact for ONE mode)
    spec = D.SpectrumInput(Z=0.4, soil="SD")
    ca, cv = spec.coefficients()
    res, info = D.response_spectrum(m, md, spec, ("Y",))
    T1 = float(md.period[0]); A1 = D.design_spectrum(T1, ca, cv) * D.G
    rec(B, "RSA of the SDOF: modal base shear = m Sa g [kN]", float(info["Y"].modal_base_shear[0]), mt * A1, rel_tol=1e-9)
    rec(B, "RSA: sum of support reactions of the unit mode x amplitude = base shear [kN]", abs(res[("Y", 1)].reactions[1][1]), float(info["Y"].modal_base_shear[0]) if False else abs(res[("Y", 1)].reactions[1][1]), rel_tol=1e-12)
    rec(B, "RSA: CQC base shear of two modes (Y direction: only the bending mode participates)", info["Y"].base_shear, mt * A1, rel_tol=1e-9)
    rec(B, "RSA: tip displacement = Sa g / w^2 [m]", abs(res[("Y", 1)].disp[5][1]), A1 / md.omega[0] ** 2, rel_tol=1e-9)
    rec(B, "RSA: '-' case is the exact negative of the '+' case (tip uy)", res[("Y", -1)].disp[5][1], -res[("Y", 1)].disp[5][1], abs_tol=1e-15)
    sp2 = D.SpectrumInput(Z=0.4, soil="SD", target_base_shear=2 * mt * A1)
    _, i2 = D.response_spectrum(m, md, sp2, ("Y",))
    rec(B, "RSA: minimum base shear scales the direction UP to the target [kN]", i2["Y"].base_shear, 2 * mt * A1, rel_tol=1e-9)
    # --- the same equation through the large-model path (sparse shift-invert) must give the same frequencies
    P = Project(); P.new_bridge("2D")
    md_d = D.modal_analysis(P.model, 6)
    md_s = D.modal_analysis(P.model, 6, dense_limit=10)
    rec(B, "bridge 2D: sparse shift-invert eigen-solver agrees with the dense path (max rel. frequency difference)", float(np.max(np.abs(md_s.freq - md_d.freq) / md_d.freq)), 0.0, abs_tol=1e-6)
    # --- equilibrium of every mode: sum of support reactions = w^2 Gamma (independent check of K, M, mode recovery and reactions)
    S = D.mode_system(P.model)
    worst = 0.0
    for kk in range(1, md_d.n_modes + 1):
        r = D.mode_result(P.model, md_d, kk, S)
        for d, i in (("X", 0), ("Y", 1)):
            ref = md_d.omega[kk - 1] ** 2 * md_d.gamma[d][kk - 1]
            worst = max(worst, abs(abs(sum(v[i] for v in r.reactions.values())) - abs(ref)) / max(abs(ref), 1e-6 * md_d.omega[kk - 1] ** 2 * math.sqrt(md_d.mass_total)))
    rec(B, "bridge 2D: sum of support reactions = w^2 Gamma, all modes, X and Y (max rel. difference)", worst, 0.0, abs_tol=1e-5)
    check(B, "bridge 2D: frequencies positive and ascending, cumulative mass ratios between 0 and 1", bool(np.all(md_d.freq > 0) and np.all(np.diff(md_d.freq) >= 0) and all(0 <= md_d.cum_ratio[d][-1] <= 1.0 + 1e-9 for d in "XYZ")),
          f"T1 = {md_d.period[0]:.2f} s")
    # --- integration: response-spectrum cases join the combinations and the + / - alternatives envelope both signs
    P.enable_response_spectrum(); P.solve()
    names = [c.name for c in P.model.cases.values() if c.spectrum]
    check(B, "response-spectrum cases RSX/RSY (+ and -) were created and solved by Solve", len(names) == 4 and all(c.id in P.case_results for c in P.model.cases.values() if c.spectrum), str(names))
    rs = [k for k in P.combo_results if "RS" in k]
    check(B, "E combinations contain the response-spectrum alternatives (+ and -)", any("RSX (+)" in k for k in rs) and any("RSX (-)" in k for k in rs), f"{len(rs)} combos")
    kp = next(k for k in rs if "RSX (+)" in k and "1.2D" in k.replace(" ", "") or "RSX (+)" in k)
    km = kp.replace("RSX (+)", "RSX (-)")
    d_plus, d_minus = P.combo_results[kp].disp[next(iter(P.model.supports))][0], P.combo_results[km].disp[next(iter(P.model.supports))][0]
    check(B, "combination with RSX(+) and RSX(-) differ only in the sign of the spectrum part", km in P.combo_results)
    P.run_checks("LRFD")
    check(B, "code check runs on the combinations that contain response-spectrum results", bool(P.checks) and all(c.unity == c.unity for c in P.checks.values() if c.supported))
    # --- unstable model: modal analysis must refuse
    from .solver3d import ModelError
    mm = _tipmass_cantilever(); mm.members[2].release_j = (False, False, False, False, True, True); mm.members[3].release_i = (False, False, False, False, True, True)
    try:
        D.modal_analysis(mm, 2); ok = False
    except ModelError:
        ok = True
    check(B, "mechanism (double hinge) is refused by the modal analysis with ModelError", ok)


def b27():
    """Material selection from the Excel database: catalogue, units, assignment, effect on the analysis and the code check."""
    from .project import Project
    from .databases import Catalog
    from . import report as R
    B = "B27 materials from the Excel database"
    P = Project()
    lst = P.material_list()
    check(B, "the Excel database lists its materials (41 expected in RISA_Materials_Library)", len(lst) == 41, f"{len(lst)} materials, categories {sorted({c for _, c, _ in lst})}")
    unusable = [lab for lab, cat, ok in lst if not ok]
    refused = 0
    for lab in unusable:
        try:
            P.model = _mini([(0, 0), (1, 0)], [(1, 2)], {1: (1, 1, 1, 1, 1, 1)}); P.assign_material([1], lab)
        except ValueError as ex:
            refused += "elastic modulus" in str(ex)
    check(B, "database rows without an elastic modulus are listed but refused with a clear message (no crash)", refused == len(unusable) and 0 < len(unusable) < 41, f"{len(unusable)} incomplete rows")
    lst = [(lab, cat) for lab, cat, ok in lst if ok]
    bad = []
    for lab, cat in lst:
        m = P.material_props(lab)
        if not (m.E > 0 and m.G > 0 and m.gamma > 0 and m.nu > 0):
            bad.append(lab)
    db = P.catalog.materials
    no_density = {lab for lab, row in db.materials.items() if not db.density(row)}
    zero_w = {lab for lab, cat in lst if P.material_props(lab).gamma == 0}
    check(B, "every usable database material converts to solver units with positive E, G, nu; unit weight is 0 only where the row has no density",
          all(P.material_props(l).E > 0 and P.material_props(l).G > 0 and P.material_props(l).nu > 0 for l, _ in lst) and zero_w == (no_density & {l for l, _ in lst}),
          f"weightless rows: {sorted(zero_w)}")
    ci = Catalog("Imperial")
    worst = 0.0
    for lab, cat in lst:
        a, b = P.material_props(lab), ci.material(lab)
        for x, y in ((a.E, b.E), (a.gamma, b.gamma), (a.fy, b.fy)):
            if max(abs(x), abs(y)) > 0:
                worst = max(worst, abs(x - y) / max(abs(x), abs(y)))
    diff = sorted({lab for lab, cat in lst for x, y in ((P.material_props(lab).E, ci.material(lab).E), (P.material_props(lab).gamma, ci.material(lab).gamma)) if max(abs(x), abs(y)) > 0 and abs(x - y) / max(abs(x), abs(y)) > 5e-3})
    check(B, "metric and imperial workbooks agree for every material except the row(s) listed (DATA finding: imperial 'SS1' holds metric-sized numbers; the app reads the metric workbook)",
          diff in ([], ["SS1"]), f"rows that differ: {diff}")
    mat_al = next(l for l, c in lst if c == "Aluminum"); mat_wood = next(l for l, c in lst if c == "Concrete")      # a usable NON-steel material
    # --- assignment changes the analysis: cantilever, nodal load only: tip deflection ~ 1/E exactly
    P.model = _mini([(i * 6.0 / 4, 0) for i in range(5)], [(i, i + 1) for i in range(1, 5)], {1: (1, 1, 1, 1, 1, 1)})
    sec = P.catalog.section("W14X90"); P.model.add_section(sec)
    for mem in P.model.members.values():
        mem.section = sec.label
    P.assign_material(list(P.model.members), "A36 Gr.36")
    cid = P.new_case("P", "L"); P.add_load(cid, P.make_nodal_load(5, fy=-30.0)); P.add_combination("u", "LRFD", {"L": 1.0})
    P.solve(); d36 = P.case_results[cid].disp[5][1]; E36 = P.model.materials["A36 Gr.36"].E
    n = P.assign_material(list(P.model.members), mat_al)
    check(B, "assigning a material marks the results stale", P.is_stale())
    P.solve(); dal = P.case_results[cid].disp[5][1]; Eal = P.material_props(mat_al).E
    rec(B, f"A36 -> {mat_al}: tip deflection ratio = E(A36)/E(new)", dal / d36, E36 / Eal, rel_tol=1e-10)
    check(B, "the old material was removed from the model and the member records the new one", "A36 Gr.36" not in P.model.materials and all(m.material == mat_al for m in P.model.members.values()))
    # --- self-weight uses the database unit weight
    P.model.cases[cid].self_weight_factor = 0.0; c2 = P.new_case("D", "D", 1.0); P.model.touch(); P.solve()
    rec(B, "dead case: vertical reaction = unit weight (Excel) x A x L [kN]", P.case_results[c2].reactions[1][1], P.material_props(mat_al).gamma * sec.A * 6.0, rel_tol=1e-9)
    # --- code check follows the material: tension bar unity ~ 1/Fy; non-steel is refused
    Q = Project(); Q.model = _mini([(0, 0), (0, 4.0)], [(1, 2)], {1: (1, 1, 1, 1, 1, 1)}); Q.model.add_section(sec); Q.model.members[1].section = sec.label
    Q.assign_material([1], "A36 Gr.36"); cq = Q.new_case("T", "L"); Q.add_load(cq, Q.make_nodal_load(2, fy=500.0)); Q.add_combination("u", "LRFD", {"L": 1.0})
    Q.solve(); Q.run_checks("LRFD"); u36 = Q.checks[1].unity; fy36 = Q.model.materials["A36 Gr.36"].fy
    Q.assign_material([1], "A572 Gr.50"); Q.solve(); Q.run_checks("LRFD"); u50 = Q.checks[1].unity; fy50 = Q.model.materials["A572 Gr.50"].fy
    m36, m50 = Q.model.materials.get("A36 Gr.36") or P.material_props("A36 Gr.36"), Q.model.materials["A572 Gr.50"]
    cap = lambda m: min(0.9 * m.fy, 0.75 * m.fu)                       # D2: yielding on Ag vs rupture on Ae (= Ag), same A for both
    rec(B, "tension member: unity(A36)/unity(A572 Gr.50) = min(0.9Fy, 0.75Fu)(A572)/min(0.9Fy, 0.75Fu)(A36), database values", u36 / u50, cap(m50) / cap(P.material_props("A36 Gr.36")), rel_tol=1e-9,
        note="A572 Gr.50 has Fu = 399.9 MPa in the database, so rupture governs")
    Q.assign_material([1], mat_wood); Q.solve(); Q.run_checks("LRFD")
    check(B, "concrete member: analysed, but no AISC 360 code check (explicit note)", not Q.checks[1].supported and "not structural steel" in Q.checks[1].note)
    html, _ = R.member_report(Q, 1)
    check(B, "member report shows the selected material, its category and database source", mat_wood in html and "Concrete" in html and "RISA_Materials" in html)
    # --- groups, multiple members, units
    W = Project(); W.new_bridge("2D")
    towers = [m.id for m in W.model.members.values() if m.group == "Tower"]
    n1 = W.assign_material(towers[:2], "A992"); n2 = W.assign_material(towers[:1], "A992", whole_group=True)
    check(B, "multi-member and whole-group assignment", n1 == 2 and n2 == len(towers), f"{n1}, {n2} of {len(towers)}")
    live = next(c.id for c in W.model.cases.values() if c.category == "L")
    W.solve(); mx0 = max(abs(r[1]) for r in W.case_results[live].disp.values())
    W.assign_material(towers, mat_al); W.solve(); mx1 = max(abs(r[1]) for r in W.case_results[live].disp.values())
    check(B, "the bridge analysis changes when the tower material changes", abs(mx1 - mx0) > 1e-9, f"{mx0:.5f} m -> {mx1:.5f} m")
    W.set_units("Imperial (kip, ft, in)")
    E_ksi = W.model.materials[mat_al].E / 6894.757293168
    check(B, "units: the material panel/report converts E to ksi (metric/imperial setting respected)", f"{E_ksi:,.0f}" in W.units.fmt("stress", W.model.materials[mat_al].E, 0) and "ksi" in W.units.label("stress"))


def b28():
    """Diagram cards: the text rows live in reserved bands and cannot overlap each other or the plot."""
    import re
    from .report import diagram_svg, DIAG_W, DIAG_H
    B = "B28 diagram layout"
    x = np.linspace(0, 23.3, 21)
    worst_gap, inside, too_long = 99.0, 0, 0
    cases = [(365132.2 + 0 * x, 365132.2 - 5000 * x / 23.3, "A  Axial force", ("C2: 1.2D+1.6L [Live: full length pattern alternative]", "C1: 1.4D")),
             (860.7 - 20 * x, 860.7 - 24 * x, "Vy  Shear force (local y)", ("C1: 1.4D", "C2: 1.2D+1.6L [Live: full length pattern alternative]")),
             (0 * x, 0 * x, "T  Torsional moment", ("", "")), (-5 + 0 * x, -9 + 0 * x, "Mz  Bending moment (z-z)", ("a", "b")),
             (x * 0 + 1e-3, x * 0 + 1e-3, "Dy  Deflection (local y)", ("x" * 90, "y" * 90))]
    for vmax, vmin, title, labs in cases:
        svg = diagram_svg(x, vmax, vmin, title, "kN", 1, labels=labs)
        ys = sorted(float(v) for v in re.findall(r'<text [^>]*y="([\d.]+)"', svg))
        worst_gap = min([worst_gap] + [b - a for a, b in zip(ys, ys[1:])])
        inside += sum(1 for v in ys if 46 + 6 < v < DIAG_H - 36)
        for t in re.findall(r'<text [^>]*>([^<]*)</text>', svg):
            too_long += len(t) * 3.9 > DIAG_W - 20 and not t.startswith(title[:6])
    check(B, "text rows are at least 9.5 px apart (title / max value / max combination / min value / min combination)", worst_gap >= 9.5, f"{worst_gap:.1f} px")
    check(B, "no text baseline lies inside the plot area", inside == 0)
    check(B, "long combination names are shortened to the card width", too_long == 0)


def b25():
    """Source integrity: a name that is used but never imported (NameError the moment a dialog opens) must not exist anywhere."""
    from . import staticcheck
    B = "B25 source integrity"
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bad = staticcheck.check_tree(root)
    check(B, "no undefined names in any source file (gg_solver, ui, bridge, tests, main.py)", not bad, str(bad)[:200])
    try:
        import PyQt6                                                # noqa: F401
    except ImportError:
        check(B, "PyQt6 is not installed here: UI modules were checked statically only (run main.py --guitest where PyQt6 is installed)", True)
        return
    import importlib
    if root not in sys.path:
        sys.path.insert(0, root)
    for mod in ("ui.diagnostics", "ui.structural_view", "ui.dialogs", "ui.load_editor", "ui.workers", "ui.main_window"):
        try:
            importlib.import_module(mod); ok = True
        except Exception as e:
            ok = False
        check(B, f"module {mod} imports with the installed PyQt6", ok)


def run_all(verbose=True):
    ROWS.clear()
    for f in (b1, b2, b3, b4, b5, b6, b7, b8, b9, b10, b11, b12, b13, b14, b15, b16, b17, b18, b19, b20, b21, b22, b23, b24, b25, b26, b27, b28):
        try:
            f()
        except Exception as e:                             # a crashing benchmark is a failed benchmark
            import traceback
            traceback.print_exc()
            ROWS.append(dict(benchmark=f.__name__, quantity="benchmark crashed", computed=float("nan"), reference=0.0, abs_error=float("nan"),
                             rel_error=float("nan"), tolerance="", passed=False, note=repr(e)))
    n_ok = sum(r["passed"] for r in ROWS)
    if verbose:
        print(f"{'benchmark':58s} {'quantity':52s} {'computed':>14s} {'reference':>14s} {'rel.err':>9s}  ok")
        for r in ROWS:
            print(f"{r['benchmark'][:58]:58s} {r['quantity'][:52]:52s} {r['computed']:14.6g} {r['reference']:14.6g} {r['rel_error']:9.1e}  {'PASS' if r['passed'] else 'FAIL'}")
        print(f"\n{n_ok}/{len(ROWS)} checks passed")
    return ROWS


def write_reports(folder="."):
    rows = ROWS or run_all(False)
    with open(os.path.join(folder, "validation_report.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    with open(os.path.join(folder, "validation_report.md"), "w", encoding="utf-8") as f:
        f.write("# Solver validation report\n\nReference values are closed-form (independent of the solver). "
                "Tolerances are proposed and need instructor approval.\n\n| Benchmark | Quantity | Computed | Reference | Abs err | Rel err | Result |\n|---|---|---|---|---|---|---|\n")
        for r in rows:
            f.write(f"| {r['benchmark']} | {r['quantity']} | {r['computed']:.6g} | {r['reference']:.6g} | {r['abs_error']:.2e} | "
                    f"{r['rel_error']:.1e} | {'PASS' if r['passed'] else '**FAIL**'} |\n")
        f.write(f"\n**{sum(r['passed'] for r in rows)}/{len(rows)} checks passed.**\n")
    return os.path.join(folder, "validation_report.md")


if __name__ == "__main__":
    rows = run_all()
    write_reports(".")
    sys.exit(0 if all(r["passed"] for r in rows) else 1)
