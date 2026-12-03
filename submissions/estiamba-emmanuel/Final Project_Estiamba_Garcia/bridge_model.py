"""Golden Gate Bridge structural model for the solver - 2D plane frame OR 3D space frame (switchable).

Built from the constants of your bridge/geometry.py, with these CORRECTIONS (geometry.py cannot be analysed as is):
  1. approach-ramp nodes got cable nodes BELOW the deck (frac < 0 -> y down to -26 m, below sea level); the cable
     must end at the anchorage.
  2. the 'tower strut' members joined the LEFT tower to the RIGHT tower across the whole 1280 m span (they are meant
     to join the two LEGS of one tower; in a 2-D elevation they do not exist) - they would carry the cable tension.
  3. the cable end was not anchored to the ground (the anchorage deck node is skipped) and the deck anchor node was free.
  4. side spans had only 4 panels (3 hangers) instead of ~15 m panels.
  5. deck at 67 m: 67 m is the navigation CLEARANCE under the deck; roadway at the towers is 227 - 152 = 75 m
     (their TOWER_ABOVE_DECK = 152 is inconsistent with their own DECK_ELEVATION).
  6. cable parabola touched the deck at mid-span (sag 160 m); the Golden Gate sag is 144 m (hangers ~8 m at mid-span).

MODEL CHOICES (all declared in model.assumptions and in the report)
  * Geometry = the dead-load (design) shape: main cable parabola, side-span cables are the funicular for the SAME horizontal
    tension H (sag k = 4 f / Lm^2 below the chord), hangers every ~15.24 m.
  * 2D: ONE plane, the two cable / truss / leg planes are lumped (properties x2).  3D: two planes at z = +/-13.7 m,
    two tower legs with 4 portal struts + 2 X-braced bays below the deck, floor beams and lateral bracing at every panel.
  * Linear analysis about the design shape. Cables and hangers get geometric (tension-stiffening) stiffness from the
    statical dead-load tension N0 (model.prestress). Cables are NOT tension-only (no slackening).
  * Deck is supported vertically (and laterally in 3D) at the towers through equal-DOF links, longitudinally fixed at the
    LEFT tower only (the right tower, and the ends, slide).  Anchorage and tower bases are fixed.
  * Section LABELS are the placeholders of geometry.py (ASSUMED_SECTION_LABELS).  They are far smaller than the real built-up
    tower legs / trusses: use the 'equivalent' options in BridgeParams or replace them.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from . import units as U
from .databases import (Catalog, MaterialProps, SectionProps, circular_section, custom_section, scaled_section,
                        equivalent_truss_section)
from .model3d import Model3D, LoadCase, MemberDistributedLoad, MemberPointLoad, TemperatureLoad, FIX6

STEEL_UNIT_WEIGHT = 76.98


@dataclass
class BridgeParams:
    main_span: float = 1280.0            # m
    side_span: float = 343.0
    tower_top: float = 227.0             # saddle level above the tower base (water level)
    deck_y: float = 75.0                 # roadway level at the towers = 227 - 152
    sag: float = 144.0                   # main-cable sag
    hanger_spacing: float = 15.24
    plane_z: float = 13.7                # half the distance between cable planes (3D)
    anchor_rise: float = 3.0             # cable anchor above the deck end
    strut_above_deck: tuple = (18.0, 55.0, 92.0, 140.0)   # 4 Art-Deco portal struts (3D)
    brace_levels: tuple = (10.0, None, None)              # lower strut levels: base, mid, under deck (filled in)
    # catalogue shapes (labels of geometry.py ASSUMED_SECTION_LABELS)
    # fabricated boxes (depth X width X thickness in m, like the professor's FB_BOX shapes) + catalogue shapes
    tower_leg: str = "FB_BOX 5.20X5.20X0.180"
    tower_strut: str = "FB_BOX 4.00X2.00X0.060"
    deck_chord: str = "FB_BOX 1.00X1.00X0.040"
    floor_beam: str = "FB_BOX 1.80X1.00X0.035"
    diagonal: str = "FB_BOX 1.40X1.40X0.060"
    tower_beta: float = 90.0             # rotate legs so the strong axis resists longitudinal bending
    truss_depth: float = 7.62
    chords_per_plane: int = 2
    cable_diameter: float = 0.92
    cable_fill: float = 0.80
    hanger_diameter: float = 0.080
    hanger_fill: float = 0.80
    steel: str = "A36 Gr.36"
    w_sdl: float = 170.0                 # superimposed dead load, WHOLE bridge [kN/m]   ASSUMED
    w_live: float = 56.0                 # uniform lane load, whole bridge [kN/m] (6 x 9.3)   ASSUMED
    prestress: bool = True


def cable_material():
    E = 2.0e8
    return MaterialProps("Cable steel (assumed)", "Cable", E=E, G=E / 2.6, nu=0.3, alpha=11.7e-6, gamma=STEEL_UNIT_WEIGHT,
                         fy=1.2e6, fu=1.6e6, source="assumed (as geometry.py)")


class BridgeBuild:
    """Holds ids/handles produced by build_bridge (useful for loads and results)."""
    pass


def build_bridge(dimension="2D", catalog: Optional[Catalog] = None, params: Optional[BridgeParams] = None) -> Model3D:
    P = params or BridgeParams()
    cat = catalog or Catalog("Standard Metric")
    dim3 = dimension.upper() == "3D"
    m = Model3D(f"Golden Gate Bridge ({'3D' if dim3 else '2D'})")
    m.set_dimension("3D" if dim3 else "2D")
    mult = 1.0 if dim3 else 2.0                          # 2D: both planes lumped into one
    planes = [-P.plane_z, +P.plane_z] if dim3 else [0.0]

    Lm, Ls, Ht, yd, f = P.main_span, P.side_span, P.tower_top, P.deck_y, P.sag
    xt = Lm / 2.0
    xa = xt + Ls
    ya = yd + P.anchor_rise
    k = 4.0 * f / Lm ** 2

    # ---- materials / sections ---------------------------------------------------------------------------
    steel = cat.material(P.steel)
    cab_mat = cable_material()
    m.add_material(steel); m.add_material(cab_mat)
    leg = cat.section(P.tower_leg); strut = cat.section(P.tower_strut); chord = cat.section(P.deck_chord)
    fbeam = cat.section(P.floor_beam); diag = cat.section(P.diagonal)
    deck_eq = equivalent_truss_section(chord, P.truss_depth, P.chords_per_plane)
    cable = circular_section(f"Cable D={P.cable_diameter * 1000:.0f}mm", P.cable_diameter, "assumed (geometry.py)", P.cable_fill)
    hanger = circular_section(f"Hanger D={P.hanger_diameter * 1000:.0f}mm", P.hanger_diameter, "assumed (geometry.py)", P.hanger_fill)
    S = {"leg": scaled_section(leg, mult) if mult != 1 else leg, "deck": scaled_section(deck_eq, mult) if mult != 1 else deck_eq,
         "cable": scaled_section(cable, mult) if mult != 1 else cable, "hanger": scaled_section(hanger, mult) if mult != 1 else hanger,
         "strut": strut, "fbeam": fbeam, "diag": diag}
    for sec in S.values():
        m.add_section(sec)

    # ---- plan of node positions -------------------------------------------------------------------------
    n_main = max(2, int(round(Lm / P.hanger_spacing)))
    n_side = max(2, int(round(Ls / P.hanger_spacing)))
    xs_L = list(np.linspace(-xa, -xt, n_side + 1))
    xs_M = list(np.linspace(-xt, xt, n_main + 1))
    xs_R = list(np.linspace(xt, xa, n_side + 1))
    deck_x = xs_L[:-1] + xs_M[:-1] + xs_R                # left anchorage ... right anchorage (towers inside)

    def cable_y(x):
        ax = abs(x)
        if ax <= xt:
            t = (x + xt) / Lm
            return Ht - 4.0 * f * t * (1.0 - t)
        xp = xa - ax                                      # distance from the nearer anchorage
        return ya + (Ht - ya) * xp / Ls - k * xp * (Ls - xp)

    nid = [0]

    def new_node(x, y, z):
        nid[0] += 1
        m.add_node(nid[0], x, y, z)
        return nid[0]

    eid = [0]

    def new_member(i, j, mat, sec, mult_=None, base=None, design="member", **kw):
        eid[0] += 1
        mem = m.add_member(eid[0], i, j, mat.label, sec.label, **kw)
        mem.mult = mult if mult_ is None else mult_
        mem.base_section = base.label if base is not None else ""
        mem.design_mode = design
        return eid[0]

    TRUSS = dict(kind="truss")
    towers = {}                                           # (plane index, 'L'|'R') -> {'nodes': {y: id}, ...}
    deck_ids = {}                                         # plane index -> {x: id}
    cable_ids = {}
    cable_members, hanger_members, deck_members, tower_members = [], [], [], []

    strut_y = [yd + a for a in P.strut_above_deck]
    brace_y = [10.0, None, yd - 10.5]
    brace_y[1] = 0.5 * (brace_y[0] + brace_y[2])

    for pi, z in enumerate(planes):
        # --- tower legs
        for side, x in (("L", -xt), ("R", xt)):
            levels = sorted(set([0.0] + brace_y + [yd] + strut_y + [Ht])) if dim3 else [0.0, yd, 0.5 * (yd + Ht), Ht]
            ids = {y: new_node(x, y, z) for y in levels}
            towers[(pi, side)] = {"x": x, "z": z, "nodes": ids}
            ys = sorted(ids)
            for a, b in zip(ys[:-1], ys[1:]):
                tower_members.append(new_member(ids[a], ids[b], steel, S["leg"], base=leg, beta=(P.tower_beta if dim3 else 0.0), group="Tower"))
        # --- deck chain (stringers of the stiffening truss)
        dids = {}
        for x in deck_x:
            dids[round(x, 6)] = new_node(x, yd, z)
        deck_ids[pi] = dids
        xs_sorted = sorted(dids)
        for a, b in zip(xs_sorted[:-1], xs_sorted[1:]):
            deck_members.append(new_member(dids[a], dids[b], steel, S["deck"], base=chord, design="chord", group="Deck"))
        # --- main cable chain: anchor, interior nodes, tower tops, anchor
        cids = {}
        for x in deck_x:
            ax = abs(x)
            if abs(ax - xt) < 1e-6:
                cids[round(x, 6)] = towers[(pi, "L" if x < 0 else "R")]["nodes"][Ht]
            elif abs(ax - xa) < 1e-6:
                cids[round(x, 6)] = new_node(x, ya, z)           # anchorage node (fixed)
            else:
                cids[round(x, 6)] = new_node(x, cable_y(x), z)
        cable_ids[pi] = cids
        for a, b in zip(xs_sorted[:-1], xs_sorted[1:]):
            cable_members.append(new_member(cids[a], cids[b], cab_mat, S["cable"], base=cable, group="MainCable", **TRUSS))
        # --- hangers
        for x in xs_sorted:
            ax = abs(x)
            if abs(ax - xt) < 1e-6 or abs(ax - xa) < 1e-6:
                continue
            if cable_y(x) - yd > 1.0:
                hanger_members.append(new_member(cids[x], dids[x], cab_mat, S["hanger"], base=hanger, group="Suspender", **TRUSS))
        # --- supports and links for this plane
        for x in (xs_sorted[0], xs_sorted[-1]):
            m.add_support(cids[x], (1, 1, 1, 0, 0, 0), note="cable anchorage")
            m.add_support(dids[x], (0, 1, 1 if dim3 else 0, 0, 0, 0), note="deck end bearing (slides longitudinally)")
        for side in ("L", "R"):
            t = towers[(pi, side)]
            m.add_support(t["nodes"][0.0], FIX6, note="tower foundation")
            dofs = ("UX", "UY", "UZ") if (side == "L" and dim3) else ("UX", "UY") if side == "L" else ("UY", "UZ") if dim3 else ("UY",)
            m.add_link(t["nodes"][yd], dids[round(t["x"], 6)], dofs, note="deck bearing at tower" + (" (fixed longitudinally)" if side == "L" else " (slides)"))

    # ---- 3D-only members: portal struts, X-bracing, floor beams, lateral bracing ---------------------------
    if dim3:
        for side in ("L", "R"):
            a, b = towers[(0, side)]["nodes"], towers[(1, side)]["nodes"]
            for y in strut_y + brace_y:
                tower_members.append(new_member(a[y], b[y], steel, S["strut"], mult_=1.0, group="Tower"))
            for y0, y1 in zip(brace_y[:-1], brace_y[1:]):
                tower_members.append(new_member(a[y0], b[y1], steel, S["diag"], mult_=1.0, group="TowerBrace", **TRUSS))
                tower_members.append(new_member(b[y0], a[y1], steel, S["diag"], mult_=1.0, group="TowerBrace", **TRUSS))
        xs_sorted = sorted(deck_ids[0])
        for x in xs_sorted:
            new_member(deck_ids[0][x], deck_ids[1][x], steel, S["fbeam"], mult_=1.0, group="FloorBeam")
        for kk, (x0, x1) in enumerate(zip(xs_sorted[:-1], xs_sorted[1:])):
            i, j = (deck_ids[0][x0], deck_ids[1][x1]) if kk % 2 == 0 else (deck_ids[1][x0], deck_ids[0][x1])
            new_member(i, j, steel, S["diag"], mult_=1.0, group="LateralBracing", **TRUSS)

    # ---- dead-load tension for geometric stiffness (statics, funicular) --------------------------------------
    w_deck_sw = steel.gamma * S["deck"].A * (1.0 if dim3 else 1.0) * (2.0 if dim3 else 1.0)   # whole bridge [kN/m]
    w_cable_sw = steel.gamma * (S["cable"].A * (1.0 if dim3 else 1.0)) * (2.0 if dim3 else 1.0)   # both cables [kN/m]
    w_total = w_deck_sw + P.w_sdl + w_cable_sw                                               # whole bridge (cable weight included)
    w_plane = w_total / (2.0 if dim3 else 1.0)                                               # per modelled plane
    H = w_plane * Lm ** 2 / (8.0 * f)
    m.prestress = {}
    m.design_params = {"truss_depth": P.truss_depth, "chords": float(P.chords_per_plane)}
    m.dead_state_release_groups = ["Deck"]               # dead load is carried by the hangers (deck articulated in the dead-load state)
    m.dead_state_release_torsion_groups = ["FloorBeam"] if dim3 else []
    if P.prestress:
        for mid in cable_members:
            mem = m.members[mid]
            a, b = m.nodes[mem.i], m.nodes[mem.j]
            slope = (b.y - a.y) / (b.x - a.x)
            m.prestress[mid] = H * math.sqrt(1.0 + slope ** 2)
        for mid in hanger_members:
            mem = m.members[mid]
            x = m.nodes[mem.i].x
            ids = sorted(deck_ids[0])
            kx = min(range(len(ids)), key=lambda q: abs(ids[q] - x))
            dxl = ids[kx] - ids[kx - 1] if kx > 0 else ids[kx + 1] - ids[kx]
            dxr = ids[kx + 1] - ids[kx] if kx + 1 < len(ids) else dxl
            m.prestress[mid] = w_plane * 0.5 * (dxl + dxr)
    m.assumptions += [
        f"{'3D space frame, two planes at z=+/-%.1f m' % P.plane_z if dim3 else '2D plane frame; the two cable / truss / tower-leg planes are lumped (properties x2)'}.",
        "Geometry is the dead-load design shape: main cable parabola (sag %.0f m), side-span cables funicular for the same H, hangers ~%.2f m." % (f, P.hanger_spacing),
        "Linear analysis about that shape; cables and hangers are NOT tension-only. Tension-stiffening from statical dead-load tension N0 "
        f"(H = {H / 1000:.1f} MN per modelled plane for w = {w_plane:.0f} kN/m, ASSUMED).",
        "Superimposed dead load %.0f kN/m and lane load %.0f kN/m (whole bridge) are ASSUMED inputs." % (P.w_sdl, P.w_live),
        "Member sizes are ASSUMED conceptual sections (not surveyed): tower leg %s, portal strut %s, truss chords %s, floor beam %s, bracing %s. "
        "FB_BOX = fabricated box (depth X width X thickness, m). Replace with design sizes." % (P.tower_leg, P.tower_strut, P.deck_chord, P.floor_beam, P.diagonal),
        "Deck bearings: vertical%s support at each tower through equal-DOF links, longitudinally fixed at the LEFT tower only; "
        "tower foundations and cable anchorages fixed." % (" and lateral" if dim3 else ""),
        "NSCP 2015 building wind / seismic procedures do not cover suspension bridges: bridge wind uses drag coefficients (ASSUMED) "
        "with the NSCP velocity-pressure equation; seismic is not applied yet. Instructor approval needed.",
    ]
    b = BridgeBuild()
    b.params, b.H_plane, b.w_total, b.w_plane = P, H, w_total, w_plane
    b.deck_ids, b.cable_ids, b.towers = deck_ids, cable_ids, towers
    b.cable_members, b.hanger_members, b.deck_members, b.tower_members = cable_members, hanger_members, deck_members, tower_members
    b.planes, b.deck_x = planes, sorted(deck_ids[0])
    m.bridge = b
    return m


# ============================================================================= load cases
def add_bridge_cases(model: Model3D, P: Optional[BridgeParams] = None, wind=None, temperature=25.0):
    """Standard bridge cases: dead (self-weight), SDL, live patterns (alternatives), temperature +/-.  wind: dict(V=.., exposure='D')
    adds transverse wind cases (3D only).  Returns the list of added LoadCase."""
    b = model.bridge
    P = P or b.params
    dim3 = model.dimension == "3D"
    share = 0.5 if dim3 else 1.0                               # whole-bridge line loads -> per modelled plane
    ids = b.deck_members
    xmid = lambda mid: 0.5 * (model.nodes[model.members[mid].i].x + model.nodes[model.members[mid].j].x)
    xt = P.main_span / 2.0
    added = []

    def udl_case(cid, name, cat, w, sel, desc, alt=False):
        c = LoadCase(cid, name, cat, desc, alternative=alt)
        for plane_members in _members_by_plane(model, ids):
            for mid in plane_members:
                if sel(xmid(mid)):
                    c.loads.append(MemberDistributedLoad(mid, "Y", w * share, -1.0))
        model.add_case(c); added.append(c)

    model.add_case(LoadCase(1, "Dead: self-weight", "D", "member self-weight from catalogue A and unit weight", self_weight_factor=1.0,
                            initial_state=True)); added.append(model.cases[1])
    udl_case(2, "Dead: superimposed (roadway, utilities)", "D", P.w_sdl, lambda x: True, "SDL %.0f kN/m whole bridge (ASSUMED)" % P.w_sdl)
    model.cases[2].initial_state = True
    udl_case(3, "Live: full length", "L", P.w_live, lambda x: True, "uniform lane load over the whole deck (ASSUMED %.0f kN/m)" % P.w_live, alt=True)
    udl_case(4, "Live: main span", "L", P.w_live, lambda x: abs(x) <= xt, "lane load on the main span only", alt=True)
    udl_case(5, "Live: side spans", "L", P.w_live, lambda x: abs(x) > xt, "lane load on both side spans only", alt=True)
    udl_case(6, "Live: left half of main span", "L", P.w_live, lambda x: -xt <= x <= 0, "lane load on the left half of the main span", alt=True)
    for cid, name, sgn in ((7, f"Temperature +{temperature:g} C", +1.0), (8, f"Temperature -{temperature:g} C", -1.0)):
        c = LoadCase(cid, name, "T", "uniform temperature change of every member (ASSUMED value)", alternative=True)
        c.loads.append(TemperatureLoad(sgn * temperature)); model.add_case(c); added.append(c)
    if wind and dim3:
        added += add_bridge_wind(model, P, **wind)
    return added


def _members_by_plane(model, ids):
    planes = {}
    for mid in ids:
        z = model.nodes[model.members[mid].i].z
        planes.setdefault(round(z, 6), []).append(mid)
    return list(planes.values())


def add_bridge_wind(model: Model3D, P: BridgeParams, V=50.0, exposure="D", Cd_deck=1.3, Cd_cable=1.2, Cd_tower=2.0,
                    deck_depth=9.1, start_id=100):
    """Transverse wind (global Z) as drag: p = q(z) * G * Cd * (projected width).  q(z) = NSCP velocity pressure equation
    (0.613 Kz Kzt Kd V^2).  Cd values and the projected deck depth (truss + barrier) are ASSUMED (flagged UNVERIFIED).
    NSCP 2015 buildings provisions do not cover bridges - instructor approval required."""
    from . import nscp2015 as N
    inp = N.WindInput(V=V, exposure=exposure)
    G = N.reg("wind.G")
    cases = []
    for sgn, name in ((+1.0, "W +Z (transverse)"), (-1.0, "W -Z (transverse)")):
        c = LoadCase(start_id + len(cases), name, "W", f"drag wind, V={V} m/s exposure {exposure}, Cd deck/cable/tower = {Cd_deck}/{Cd_cable}/{Cd_tower}",
                     source="NSCP 2015 velocity pressure + ASSUMED drag coefficients", verified=False)
        for mid, mem in model.members.items():
            a, b = model.nodes[mem.i], model.nodes[mem.j]
            zc = 0.5 * (a.y + b.y)
            q = N.wind_q(max(zc, 5.0), inp)
            if mem.group == "Deck":
                w = q * G * Cd_deck * deck_depth / 2.0         # per plane
            elif mem.group == "MainCable":
                w = q * G * Cd_cable * math.sqrt(model.sections[mem.section].A / 0.8 / math.pi) * 2.0 * 1.0
            elif mem.group == "Tower":
                w = q * G * Cd_tower * 3.0 / 1.0               # 3 m projected leg width (ASSUMED)
            else:
                continue
            c.loads.append(MemberDistributedLoad(mid, "Z", w, sgn, projected=False))
        model.add_case(c); cases.append(c)
    return cases


# ============================================================================= viewer / other-solver adapters
class _VNode:
    def __init__(self, id, x, y, z, restraint=(0,) * 6):
        self.id, self.x, self.y, self.z, self.restraint = id, x, y, z, restraint


class _VElement:
    def __init__(self, id, i, j, group, section="", material=""):
        self.id, self.i, self.j, self.group, self.section, self.material = id, i, j, group, section, material


class ViewerModel:
    """What ui/viewer3d_gl.py needs: nodes[id].x/.y and elements[id].group/.i/.j, coordinates in MILLIMETRES.
    Built from the SAME solver model, so the architectural and the structural view show the same geometry (PDF p.19)."""

    def __init__(self):
        self.nodes, self.elements = {}, {}
        self.source = None


def to_viewer_model(model: Model3D) -> ViewerModel:
    vm = ViewerModel()
    vm.source = model
    zs = [n.z for n in model.nodes.values()]
    zsel = max(zs) if zs else 0.0                         # 3D: one plane is enough for the viewer (it draws both itself)
    keep = {i for i, n in model.nodes.items() if abs(n.z - zsel) < 1e-6}
    for i in keep:
        n = model.nodes[i]
        sup = model.supports.get(i)
        vm.nodes[i] = _VNode(i, n.x * 1000.0, n.y * 1000.0, 0.0, tuple(int(v) for v in sup.restraint) if sup else (0,) * 6)
    for mid, mem in model.members.items():
        if mem.i in keep and mem.j in keep and mem.group in ("Tower", "Deck", "MainCable", "Suspender"):
            vm.elements[mid] = _VElement(mid, mem.i, mem.j, mem.group, mem.section, mem.material)
    return vm


def audit_core_geometry(core_model):
    """Finds the problems of bridge/geometry.py (duck-typed on core.solver.Model).  Returns a list of messages."""
    out = []
    nodes, els = core_model.nodes, core_model.elements
    deck = [e for e in els.values() if e.group == "Deck"]
    deck_nodes = {i for e in deck for i in (e.i, e.j)}
    yd = sorted(nodes[i].y for i in deck_nodes)[len(deck_nodes) // 2] if deck_nodes else None
    cable = [e for e in els.values() if e.group == "MainCable"]
    cn = {i for e in cable for i in (e.i, e.j)}
    if yd is not None and cn:
        low = [i for i in cn if nodes[i].y < yd - 1000.0]
        if low:
            ymin = min(nodes[i].y for i in low) / 1000.0
            out.append(f"CABLE BELOW DECK: {len(low)} main-cable nodes lie more than 1 m below the deck (down to y = {ymin:.1f} m): "
                       f"the cable must end at the anchorage.")
    towers = [e for e in els.values() if e.group == "Tower"]
    if towers:
        top = max(nodes[i].y for e in towers for i in (e.i, e.j))
        long_ = [e for e in towers if abs(nodes[e.i].x - nodes[e.j].x) > 0.5 * top]
        if long_:
            L = abs(nodes[long_[0]].x - nodes[long_[0]].x) if False else max(abs(nodes[e.i].x - nodes[e.j].x) for e in long_) / 1000.0
            out.append(f"TOWER MEMBERS SPAN BETWEEN TOWERS: {len(long_)} 'Tower' members connect the left and right towers (up to {L:.0f} m long). "
                       f"Portal struts join the two LEGS of one tower; in a 2-D elevation they do not exist.")
    ends = []
    if cn:
        xs = sorted(cn, key=lambda i: nodes[i].x)
        for i in (xs[0], xs[-1]):
            r = getattr(nodes[i], "restraint", None)
            if r is None or not (r[0] and r[1]):
                ends.append(i)
    if ends:
        out.append(f"CABLE ENDS NOT ANCHORED: cable end node(s) {ends} have free UX/UY (the anchorage deck node is skipped), so the cable has no anchorage.")
    if deck_nodes:
        xs = sorted(nodes[i].x for i in deck_nodes)
        gaps = [b - a for a, b in zip(xs[:-1], xs[1:])]
        if gaps and max(gaps) > 40000.0:
            out.append(f"COARSE PANELS: largest deck panel is {max(gaps) / 1000:.0f} m (the main span uses ~15 m hangers).")
    return out


def from_core_model(core_model, dimension=None):
    """Convert a model built with YOUR core.solver (mm, N-based, restraint tuples, Element.release_i/j) into a solver Model3D.
    Duck-typed: needs nodes{id: .x .y .z .restraint}, elements{id: .i .j .section .material .group .release_i .release_j}.
    Units: mm -> m, MPa -> kPa, density t/mm3 -> kN/m3."""
    nodes, els = core_model.nodes, core_model.elements
    zs = {round(getattr(n, "z", 0.0), 6) for n in nodes.values()}
    plane = len(zs) == 1 and all(getattr(n, "restraint", (0,) * 6)[2] for n in nodes.values())
    m = Model3D("imported from core.solver")
    m.set_dimension(dimension or ("2D" if plane else "3D"))
    secs, mats = {}, {}

    def sec_of(e):
        s = getattr(e, "section", None) or getattr(e, "sec")
        return s

    def mat_of(e):
        return getattr(e, "material", None) or getattr(e, "mat")

    for e in els.values():
        s, mt = sec_of(e), mat_of(e)
        label = getattr(mt, "label", None) or getattr(mt, "name", "material")
        if label not in mats:
            E = float(mt.E) * 1000.0
            G = float(getattr(mt, "G", 0.0) or E / (2 * (1 + float(getattr(mt, "Nu", 0.3)))) / 1000.0) * 1000.0 if getattr(mt, "G", None) else E / 2.6
            dens = float(getattr(mt, "density", 7.85e-9))
            mats[label] = MaterialProps(label, "imported", E=E, G=G, nu=float(getattr(mt, "Nu", 0.3)),
                                        alpha=float(getattr(mt, "alpha", 11.7e-6)), gamma=dens * 1e9 * U.G_STD,
                                        fy=float(getattr(mt, "Fy", 0.0)) * 1000.0, fu=float(getattr(mt, "Fu", 0.0)) * 1000.0,
                                        source="core.solver (converted)")
            m.add_material(mats[label])
        if s.label not in secs:
            secs[s.label] = SectionProps(label=s.label, shape_type="imported", A=U.area(s.A, "mm2"), Iz=U.inertia(s.Ix, "mm4"),
                                         Iy=U.inertia(s.Iy, "mm4"), J=U.inertia(s.J, "mm4") if getattr(s, "J", 0) else None,
                                         d=U.length(getattr(s, "d", 0.0), "mm"), source="core.solver (converted)")
            m.add_section(secs[s.label])
    for nid, n in nodes.items():
        m.add_node(nid, U.length(n.x, "mm"), U.length(n.y, "mm"), U.length(getattr(n, "z", 0.0), "mm"))
        r = tuple(bool(v) for v in getattr(n, "restraint", (0,) * 6))
        if m.dimension == "2D":
            sup_dofs = (r[0], r[1], False, False, False, r[5])
        else:
            sup_dofs = r
        if any(sup_dofs):
            m.add_support(nid, sup_dofs)
    for eid, e in els.items():
        ri = tuple(bool(v) for v in getattr(e, "release_i", (0,) * 6))
        rj = tuple(bool(v) for v in getattr(e, "release_j", (0,) * 6))
        kind = "truss" if (ri[3:] == (True, True, True) and rj[3:] == (True, True, True)) else "frame"
        mt = mat_of(e)
        m.add_member(eid, e.i, e.j, getattr(mt, "label", None) or getattr(mt, "name", "material"), sec_of(e).label,
                     kind=kind, release_i=ri if kind == "frame" else (False,) * 6, release_j=rj if kind == "frame" else (False,) * 6,
                     group=getattr(e, "group", ""))
    m.assumptions.append("Imported from core.solver. Check the geometry with audit_core_geometry() - geometry.py has known defects.")
    return m
