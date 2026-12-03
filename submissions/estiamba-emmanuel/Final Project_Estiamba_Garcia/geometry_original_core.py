"""
bridge/geometry.py

Golden Gate Bridge — two analytical models.
FIXED: approach spans to land + full-length suspenders.
"""

import math
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core.solver import Model, Node, Element, Section, Material
from core.sections import load_sections

GGB_DIMENSIONS = {
    "main_span_m": 1280.0, "side_span_m": 343.0, "tower_height_m": 227.0,
    "tower_above_deck_m": 152.0, "suspender_spacing_m": 15.24,
}

MM = 1000.0
MAIN_SPAN         = GGB_DIMENSIONS["main_span_m"] * MM
SIDE_SPAN         = GGB_DIMENSIONS["side_span_m"] * MM
TOWER_HEIGHT      = GGB_DIMENSIONS["tower_height_m"] * MM
TOWER_ABOVE_DECK  = GGB_DIMENSIONS["tower_above_deck_m"] * MM
SUSPENDER_SPACING = GGB_DIMENSIONS["suspender_spacing_m"] * MM
DECK_ELEVATION    = 67.0 * MM
TOWER_BASE_Y      = 0.0
TOWER_TOP_Y       = TOWER_HEIGHT
TOWER_LEFT_X      = -MAIN_SPAN / 2.0
TOWER_RIGHT_X     =  MAIN_SPAN / 2.0
ANCHOR_LEFT_X     = TOWER_LEFT_X - SIDE_SPAN
ANCHOR_RIGHT_X    = TOWER_RIGHT_X + SIDE_SPAN

DECK_WIDTH        = 27.4 * MM    # 27.4 m wide roadway, used by loads.py

# Approach ramps to land
APPROACH_LENGTH   = 200.0 * MM
APPROACH_SEGMENTS = 8
# (LANDING_Y removed)

ASSUMED_SECTION_LABELS = {
    "tower_leg": "W920X1377", "tower_strut": "W360X1299",
    "deck_chord": "W360X1086", "vertical": "W460X464", "diagonal": "W310X454",
}

CABLE_DIAMETER_MM = 920.0
CABLE_AREA_MM2    = math.pi * (CABLE_DIAMETER_MM / 2.0)**2 * 0.80
CABLE_I_MM4       = math.pi * CABLE_DIAMETER_MM**4 / 64.0
CABLE_J_MM4       = 2.0 * CABLE_I_MM4
CABLE_S_MM3       = CABLE_I_MM4 / (CABLE_DIAMETER_MM / 2.0)

SUSPENDER_DIAMETER_MM = 70.0
SUSPENDER_AREA_MM2    = math.pi * (SUSPENDER_DIAMETER_MM / 2.0)**2 * 0.80
SUSPENDER_I_MM4       = math.pi * SUSPENDER_DIAMETER_MM**4 / 64.0
SUSPENDER_J_MM4       = 2.0 * SUSPENDER_I_MM4
SUSPENDER_S_MM3       = SUSPENDER_I_MM4 / (SUSPENDER_DIAMETER_MM / 2.0)


def _material_steel():
    return Material("A36 Gr.36", E=199948.0, G=76904.0, Nu=0.3,
                    alpha=11.7e-6, density=7.85e-9, Fy=248.2, Fu=399.9)

def _material_cable():
    return Material("Cable steel (assumed)", E=200000.0, G=76923.0, Nu=0.3,
                    alpha=11.7e-6, density=7.85e-9, Fy=1200.0, Fu=1600.0)

def _section_from_aisc(label, steel_sections):
    if label not in steel_sections:
        raise KeyError(f"AISC shape {label!r} not found.")
    s = steel_sections[label]
    return Section(label=label, A=s["A"], Ix=s["Ix"], Iy=s["Iy"], J=s["J"],
                   Sx=s["Sx"], Sy=s["Sy"], d=s["d"], bf=s["bf"], tw=s["tw"], tf=s["tf"])

def _cable_section():
    return Section(label=f"Cable D={CABLE_DIAMETER_MM:.0f}mm",
                   A=CABLE_AREA_MM2, Ix=CABLE_I_MM4, Iy=CABLE_I_MM4, J=CABLE_J_MM4,
                   Sx=CABLE_S_MM3, Sy=CABLE_S_MM3,
                   d=CABLE_DIAMETER_MM, bf=CABLE_DIAMETER_MM, tw=0.0, tf=0.0)

def _suspender_section():
    return Section(label=f"Suspender D={SUSPENDER_DIAMETER_MM:.0f}mm",
                   A=SUSPENDER_AREA_MM2, Ix=SUSPENDER_I_MM4, Iy=SUSPENDER_I_MM4,
                   J=SUSPENDER_J_MM4, Sx=SUSPENDER_S_MM3, Sy=SUSPENDER_S_MM3,
                   d=SUSPENDER_DIAMETER_MM, bf=SUSPENDER_DIAMETER_MM, tw=0.0, tf=0.0)


def build_golden_gate_elevation():
    """
    FIXED version:
        - Approach ramps added at both ends, connecting deck to land.
        - Suspenders generated for EVERY cable node on the main span
          (symmetric).
    """
    steel_sections = load_sections("metric")
    steel_mat = _material_steel()
    cable_mat = _material_cable()

    sec_tower = _section_from_aisc(ASSUMED_SECTION_LABELS["tower_leg"], steel_sections)
    sec_strut = _section_from_aisc(ASSUMED_SECTION_LABELS["tower_strut"], steel_sections)
    sec_deck  = _section_from_aisc(ASSUMED_SECTION_LABELS["deck_chord"], steel_sections)
    sec_cable = _cable_section()
    sec_susp  = _suspender_section()

    model = Model()
    node_id = 1

    def add_node(x, y, restraint=(0, 0, 1, 1, 1, 0)):
        nonlocal node_id
        n = Node(node_id, x, y, 0.0, restraint=restraint)
        model.add_node(n)
        nid = node_id
        node_id += 1
        return nid

    # ---- Tower nodes ----
    L_base  = add_node(TOWER_LEFT_X, TOWER_BASE_Y,   restraint=(1, 1, 1, 1, 1, 0))
    L_deck  = add_node(TOWER_LEFT_X, DECK_ELEVATION)
    L_strut = add_node(TOWER_LEFT_X, DECK_ELEVATION + TOWER_ABOVE_DECK * 0.5)
    L_top   = add_node(TOWER_LEFT_X, TOWER_TOP_Y)
    R_base  = add_node(TOWER_RIGHT_X, TOWER_BASE_Y,   restraint=(1, 1, 1, 1, 1, 0))
    R_deck  = add_node(TOWER_RIGHT_X, DECK_ELEVATION)
    R_strut = add_node(TOWER_RIGHT_X, DECK_ELEVATION + TOWER_ABOVE_DECK * 0.5)
    R_top   = add_node(TOWER_RIGHT_X, TOWER_TOP_Y)

    # ---- Approach ramp nodes (LANDWARD side) ----
    # Left approach: from ANCHOR_LEFT_X back to ANCHOR_LEFT_X - APPROACH_LENGTH
    left_ramp_nodes = []
    for k in range(APPROACH_SEGMENTS, 0, -1):
        t = k / APPROACH_SEGMENTS
        x = ANCHOR_LEFT_X - APPROACH_LENGTH * (1.0 - t) if k > 0 else ANCHOR_LEFT_X
        # Actually interpolate: at k=APPROACH_SEGMENTS, x = ANCHOR_LEFT_X - APPROACH_LENGTH; at k=0, x = ANCHOR_LEFT_X
        x = ANCHOR_LEFT_X - (k / APPROACH_SEGMENTS) * APPROACH_LENGTH
        y = DECK_ELEVATION
        restraint = (1, 1, 1, 1, 1, 0) if k == APPROACH_SEGMENTS else (0, 0, 1, 1, 1, 0)
        nid = add_node(x, y, restraint=restraint)
        left_ramp_nodes.append((nid, x, y))

    # Right approach
    right_ramp_nodes = []
    for k in range(1, APPROACH_SEGMENTS + 1):
        x = ANCHOR_RIGHT_X + (k / APPROACH_SEGMENTS) * APPROACH_LENGTH
        y = DECK_ELEVATION
        restraint = (1, 1, 1, 1, 1, 0) if k == APPROACH_SEGMENTS else (0, 0, 1, 1, 1, 0)
        nid = add_node(x, y, restraint=restraint)
        right_ramp_nodes.append((nid, x, y))

    # ---- Side span deck nodes ----
    n_side = 4
    left_side_deck = []
    for k in range(n_side, 0, -1):
        x = TOWER_LEFT_X - k * (SIDE_SPAN / n_side)
        restraint = (0, 0, 1, 1, 1, 0)
        nid = add_node(x, DECK_ELEVATION, restraint=restraint)
        left_side_deck.append((nid, x))

    # ---- Main span deck nodes ----
    n_main = int(round(MAIN_SPAN / SUSPENDER_SPACING))
    main_deck = []
    for k in range(1, n_main):
        x = TOWER_LEFT_X + k * (MAIN_SPAN / n_main)
        nid = add_node(x, DECK_ELEVATION)
        main_deck.append((nid, x))

    # ---- Right side span deck nodes ----
    right_side_deck = []
    for k in range(1, n_side + 1):
        x = TOWER_RIGHT_X + k * (SIDE_SPAN / n_side)
        restraint = (0, 0, 1, 1, 1, 0)
        nid = add_node(x, DECK_ELEVATION, restraint=restraint)
        right_side_deck.append((nid, x))

    # ---- Build the full deck chain (left landing -> right landing) ----
    # Entries are (node_id, x, y, is_tower_deck, is_anchor)
    deck_chain = []
    for nid, x, y in left_ramp_nodes:
        deck_chain.append((nid, x, y, False, False))
    for nid, x in left_side_deck:
        is_anchor = (abs(x - ANCHOR_LEFT_X) < 1.0)
        deck_chain.append((nid, x, DECK_ELEVATION, False, is_anchor))
    deck_chain.append((L_deck, TOWER_LEFT_X, DECK_ELEVATION, True, False))
    for nid, x in main_deck:
        deck_chain.append((nid, x, DECK_ELEVATION, False, False))
    deck_chain.append((R_deck, TOWER_RIGHT_X, DECK_ELEVATION, True, False))
    for nid, x in right_side_deck:
        is_anchor = (abs(x - ANCHOR_RIGHT_X) < 1.0)
        deck_chain.append((nid, x, DECK_ELEVATION, False, is_anchor))
    for nid, x, y in right_ramp_nodes:
        deck_chain.append((nid, x, y, False, False))

    # ---- Cable nodes: one above every deck node EXCEPT approach / anchor nodes ----
    anchor_left_id  = next(nid for nid, x, y, t, a in deck_chain if a and x < TOWER_LEFT_X)
    anchor_right_id = next(nid for nid, x, y, t, a in deck_chain if a and x > TOWER_RIGHT_X)
    cable_sag = TOWER_TOP_Y - DECK_ELEVATION

    cable_nodes = []
    for nid, x, y_deck, is_tower, is_anchor in deck_chain:
        if is_anchor:
            continue       # anchor: cable terminates
        if is_tower:
            cable_nodes.append((L_top if nid == L_deck else R_top,
                                x, TOWER_TOP_Y, nid))
            continue
        if x < TOWER_LEFT_X:
            frac = (x - ANCHOR_LEFT_X) / (TOWER_LEFT_X - ANCHOR_LEFT_X)
            y = DECK_ELEVATION + frac * (TOWER_TOP_Y - DECK_ELEVATION)
        elif x > TOWER_RIGHT_X:
            frac = (ANCHOR_RIGHT_X - x) / (ANCHOR_RIGHT_X - TOWER_RIGHT_X)
            y = DECK_ELEVATION + frac * (TOWER_TOP_Y - DECK_ELEVATION)
        else:
            t = (x - TOWER_LEFT_X) / MAIN_SPAN
            y = TOWER_TOP_Y - 4.0 * cable_sag * t * (1.0 - t)
        cable_nodes.append((add_node(x, y), x, y, nid))

    # ---- Members ----
    eid = 1
    def add_el(i, j, sec, mat, group, release_i=(0, 0, 0, 0, 0, 0),
                                    release_j=(0, 0, 0, 0, 0, 0)):
        nonlocal eid
        el = Element(eid, i, j, sec, mat, group=group,
                     release_i=release_i, release_j=release_j)
        model.add_element(el)
        eid += 1

    # Tower legs
    for base, deck, strut, top in [(L_base, L_deck, L_strut, L_top),
                                    (R_base, R_deck, R_strut, R_top)]:
        add_el(base, deck,  sec_tower, steel_mat, "Tower")
        add_el(deck, strut, sec_tower, steel_mat, "Tower")
        add_el(strut, top,  sec_tower, steel_mat, "Tower")
    add_el(L_deck,  R_deck,  sec_strut, steel_mat, "Tower")
    add_el(L_strut, R_strut, sec_strut, steel_mat, "Tower")
    add_el(L_top,   R_top,   sec_strut, steel_mat, "Tower")

    # Deck chain
    for k in range(len(deck_chain) - 1):
        add_el(deck_chain[k][0], deck_chain[k+1][0], sec_deck, steel_mat, "Deck")

    # Main cable
    truss_rel = (0, 0, 0, 1, 1, 1)
    for k in range(len(cable_nodes) - 1):
        i_id = cable_nodes[k][0]
        j_id = cable_nodes[k+1][0]
        if i_id == j_id:
            continue
        add_el(i_id, j_id, sec_cable, cable_mat, "MainCable",
               release_i=truss_rel, release_j=truss_rel)

    # Suspenders — SYMMETRIC: every cable node connects to its deck node
    # cable_nodes[3] is the underlying deck node id (the 4th element)
    for cnid, cx, cy, deck_nid in cable_nodes:
        if cnid in (L_top, R_top):
            continue
        # Only create suspender if cable is meaningfully above the deck
        if deck_nid is None:
            continue
        dy = cy - model.nodes[deck_nid].y
        if dy <= 1.0:
            continue
        add_el(cnid, deck_nid, sec_susp, cable_mat, "Suspender",
               release_i=truss_rel, release_j=truss_rel)

    return model


def build_truss_panel(n_bays=5, panel_width_m=7.62, panel_height_m=7.62):
    """5-bay stiffening truss panel for member-level analysis."""
    steel_sections = load_sections("metric")
    steel_mat = _material_steel()
    sec_chord = _section_from_aisc(ASSUMED_SECTION_LABELS["deck_chord"], steel_sections)
    sec_vert  = _section_from_aisc(ASSUMED_SECTION_LABELS["vertical"],   steel_sections)
    sec_diag  = _section_from_aisc(ASSUMED_SECTION_LABELS["diagonal"],   steel_sections)

    w = panel_width_m * MM
    h = panel_height_m * MM
    model = Model()
    node_id = 1

    def add_node(x, y):
        nonlocal node_id
        n = Node(node_id, x, y, 0.0, restraint=(0, 0, 1, 1, 1, 1))
        model.add_node(n)
        nid = node_id
        node_id += 1
        return nid

    lower = [add_node(k * w, 0.0) for k in range(n_bays + 1)]
    upper = [add_node(k * w, h)   for k in range(n_bays + 1)]
    model.nodes[lower[0]].restraint  = (1, 1, 1, 1, 1, 1)
    model.nodes[lower[-1]].restraint = (0, 1, 1, 1, 1, 1)

    eid = 1
    truss_rel = (0, 0, 0, 1, 1, 1)
    def add_el(i, j, sec, group):
        nonlocal eid
        el = Element(eid, i, j, sec, steel_mat, group=group,
                     release_i=truss_rel, release_j=truss_rel)
        model.add_element(el)
        eid += 1

    for k in range(n_bays):
        add_el(lower[k], lower[k+1], sec_chord, "LowerChord")
        add_el(upper[k], upper[k+1], sec_chord, "UpperChord")
    for k in range(n_bays + 1):
        add_el(lower[k], upper[k], sec_vert, "Vertical")
    for k in range(n_bays):
        if k % 2 == 0:
            add_el(lower[k], upper[k+1], sec_diag, "Diagonal")
        else:
            add_el(upper[k], lower[k+1], sec_diag, "Diagonal")

    return model


if __name__ == "__main__":
    print("=" * 70)
    print("bridge/geometry.py — self-test")
    print("=" * 70)
    print()
    print("Building whole-bridge elevation model...")
    elev = build_golden_gate_elevation()
    print(f"  Nodes:   {len(elev.nodes)}")
    print(f"  Members: {len(elev.elements)}")
    groups = {}
    for el in elev.elements.values():
        groups[el.group] = groups.get(el.group, 0) + 1
    for g, n in sorted(groups.items()):
        print(f"    {g:<14} {n}")
    print()
    print("Building stiffening-truss panel model...")
    panel = build_truss_panel()
    print(f"  Nodes:   {len(panel.nodes)}")
    print(f"  Members: {len(panel.elements)}")
