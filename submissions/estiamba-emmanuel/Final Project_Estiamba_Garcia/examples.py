"""Example models: a 3-storey steel building (exercises every solver feature: AISC sections, RISA materials, member loads,
rigid diaphragms, NSCP wind / seismic, combinations, envelopes, drift).  The Golden Gate model is built the same way."""
from __future__ import annotations

from .databases import Catalog
from .model3d import Model3D, LoadCase, MemberDistributedLoad, FIX6, Diaphragm


def build_demo_building(cat: Catalog, bays_x=2, bays_z=2, bx=6.0, bz=5.0, stories=3, h=4.0,
                        col="W14X90", beam_x="W16X31", beam_z="W16X31", material="A992"):
    m = Model3D("demo-building")
    m.add_material(cat.material(material))
    for lab in {col, beam_x, beam_z}:
        m.add_section(cat.section(lab))
    nid = {}
    k = 1
    for s in range(stories + 1):
        for i in range(bays_x + 1):
            for j in range(bays_z + 1):
                nid[(s, i, j)] = k
                m.add_node(k, i * bx, s * h, j * bz); k += 1
    mid = 1
    colsel = []
    for s in range(stories):
        for i in range(bays_x + 1):
            for j in range(bays_z + 1):
                m.add_member(mid, nid[(s, i, j)], nid[(s + 1, i, j)], material, col, group="Column"); mid += 1
    beams_x = []
    for s in range(1, stories + 1):
        for j in range(bays_z + 1):
            for i in range(bays_x):
                m.add_member(mid, nid[(s, i, j)], nid[(s, i + 1, j)], material, beam_x, group="BeamX"); beams_x.append(mid); mid += 1
        for i in range(bays_x + 1):
            for j in range(bays_z):
                m.add_member(mid, nid[(s, i, j)], nid[(s, i, j + 1)], material, beam_z, group="BeamZ"); mid += 1
    for i in range(bays_x + 1):
        for j in range(bays_z + 1):
            m.add_support(nid[(0, i, j)], FIX6)
    # master nodes (centre of every floor) + diaphragms + levels
    for s in range(1, stories + 1):
        floor = [nid[(s, i, j)] for i in range(bays_x + 1) for j in range(bays_z + 1)]
        if bays_x % 2 == 0 and bays_z % 2 == 0:
            master = nid[(s, bays_x // 2, bays_z // 2)]               # centre node already exists: use it as master
        else:
            master = 1000 + s
            m.add_node(master, bx * bays_x / 2, s * h, bz * bays_z / 2)
        m.add_diaphragm(Diaphragm(f"floor {s}", master, sorted(set([master] + floor))))
        m.add_level(f"L{s}", s * h, floor, master=master)
    # load cases
    D = LoadCase(1, "Dead", "D", "self-weight + superimposed dead (SDL)", self_weight_factor=1.0)
    Lc = LoadCase(2, "Live", "L", "floor live load")
    sdl, ll = 2.5, 2.4                                          # kPa (user input)
    floor_beams = [mm for mm in m.members.values() if mm.group in ("BeamX", "BeamZ")]
    for mm in floor_beams:
        trib = bz / 2 if mm.group == "BeamX" else bx / 2
        edge = 0.5 if (mm.group == "BeamX" and m.nodes[mm.i].z in (0.0, bz * bays_z)) or (mm.group == "BeamZ" and m.nodes[mm.i].x in (0.0, bx * bays_x)) else 1.0
        D.loads.append(MemberDistributedLoad(mm.id, "Y", sdl * trib * 2 * edge, -1.0))
        Lc.loads.append(MemberDistributedLoad(mm.id, "Y", ll * trib * 2 * edge, -1.0))
    m.add_case(D); m.add_case(Lc)
    m.assumptions += ["Demo building: SDL 2.5 kPa and LL 2.4 kPa are USER INPUTS, tributary widths are simplified.",
                      "Members are rigidly connected (moment frame); floors are rigid diaphragms in the horizontal plane."]
    return m
