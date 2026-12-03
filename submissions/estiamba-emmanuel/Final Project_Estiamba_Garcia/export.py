"""Exports: Excel (model / results), CSV, DXF, flat file (export + import), drawing-set PDF, calculation report (HTML / PDF)."""
from __future__ import annotations

import csv
import datetime
import json
import math
import os
import re
import textwrap
from typing import List

import numpy as np

from . import combos as C, codecheck as CC
from .databases import MaterialProps, SectionProps
from .model3d import (Model3D, LoadCase, NodalLoad, MemberDistributedLoad, MemberPointLoad, TemperatureLoad, LoadCombination)
from .pdfwriter import Pdf, A3

GROUP_COLORS = {"Tower": (0.80, 0.22, 0.17), "Deck": (0.15, 0.15, 0.15), "MainCable": (0.85, 0.45, 0.05), "Suspender": (0.55, 0.30, 0.10),
                "TowerBrace": (0.60, 0.15, 0.55), "FloorBeam": (0.10, 0.45, 0.70), "LateralBracing": (0.20, 0.55, 0.35)}
DXF_COLORS = {"Tower": 1, "Deck": 7, "MainCable": 30, "Suspender": 40, "TowerBrace": 6, "FloorBeam": 5, "LateralBracing": 3}


# ============================================================================= tables
def _units(units=None):
    from .unitsys import UnitSystem
    return units or UnitSystem.preset("Metric (kN, m, mm)")


def _model_tables(model: Model3D, units=None):
    """Tables of the model in the selected DISPLAY units (headers carry the unit)."""
    u = _units(units)
    c = lambda q, v: None if v is None else u.to_display(q, v)
    H = u.header
    T = {}
    T["Nodes"] = (["id", H("x", "length"), H("y", "length"), H("z", "length")], [[n.id, c("length", n.x), c("length", n.y), c("length", n.z)] for n in model.nodes.values()])
    T["Members"] = (["id", "i", "j", "group", "kind", "section", "material", "beta [deg]", "mult", H("length", "length")],
                    [[m.id, m.i, m.j, m.group, m.kind, m.section, m.material, m.beta, m.mult, c("length", model.member_length(m))] for m in model.members.values()])
    T["Sections"] = (["label", "type", H("A", "area"), H("Iz", "inertia"), H("Iy", "inertia"), H("J", "inertia"), H("d", "small_length"), "source"],
                     [[s.label, s.shape_type, c("area", s.A), c("inertia", s.Iz), c("inertia", s.Iy), c("inertia", s.J), c("small_length", s.d), s.source] for s in model.sections.values()])
    T["Materials"] = (["label", H("E", "stress"), H("G", "stress"), "nu", H("alpha", "ratio") + " 1/degC", H("unit weight", "unit_weight"), H("Fy", "stress"), H("Fu", "stress"), "source"],
                      [[m.label, c("stress", m.E), c("stress", m.G), m.nu, m.alpha, c("unit_weight", m.gamma), c("stress", m.fy), c("stress", m.fu), m.source] for m in model.materials.values()])
    T["Supports"] = (["node", "UX", "UY", "UZ", "RX", "RY", "RZ", "note"], [[s.node, *map(int, s.restraint), s.note] for s in model.supports.values()])
    T["Links"] = (["master", "slave", "dofs", "note"], [[l.master, l.slave, ",".join(l.dofs), l.note] for l in model.links])
    rows = []
    for cs in model.cases.values():
        if cs.self_weight_factor:
            rows.append([cs.id, cs.name, cs.category, "self-weight", "all members", "-Y", "global", cs.self_weight_factor, None, None, None, "factor"])
        for k, l in enumerate(cs.loads):
            if l.kind == "nodal":
                for nm, q, val in (("Fx", "force", l.fx), ("Fy", "force", l.fy), ("Fz", "force", l.fz), ("Mx", "moment", l.mx), ("My", "moment", l.my), ("Mz", "moment", l.mz)):
                    if val:
                        rows.append([cs.id, cs.name, cs.category, "nodal", f"node {l.node}", nm, "global", c(q, val), None, None, None, u.label(q)])
            elif l.kind == "udl":
                t = "linear" if l.magnitude_end is not None else "udl"
                rows.append([cs.id, cs.name, cs.category, t, f"member {l.member}", l.direction, l.coord, c("dist_force", l.magnitude * l.direction_factor),
                             None if l.magnitude_end is None else c("dist_force", l.magnitude_end * l.direction_factor), l.start, l.end, u.label("dist_force")])
            elif l.kind == "point":
                rows.append([cs.id, cs.name, cs.category, "point", f"member {l.member}", l.direction, l.coord, c("force", l.magnitude * l.direction_factor), None, l.location, None, u.label("force")])
            elif l.kind == "temperature":
                rows.append([cs.id, cs.name, cs.category, "temperature", "all" if l.members is None else str(l.members), "", "", c("temperature", l.temperature_change), None, None, None, u.label("temperature")])
    T["Loads"] = (["case", "case name", "category", "type", "target", "direction", "coord", "value (start)", "value (end)", "start / location (frac.)", "end (frac.)", "unit"], rows)
    T["LoadCases"] = (["id", "name", "category", "enabled", "alternative", "dead-load state", "self-weight factor", "verified", "description"],
                      [[x.id, x.name, x.category, x.enabled, x.alternative, x.initial_state, x.self_weight_factor, x.verified, x.description] for x in model.cases.values()])
    T["Combinations"] = (["id", "name", "method", "factors", "verified"], [[x.id, x.name, x.design_method, json.dumps(x.factors), x.verified] for x in model.combinations])
    return T


def _modal_tables(project):
    u, T = project.units, {}
    md = project.modal
    if md is not None and not project.modal_stale():
        T["ModalAnalysis"] = (["mode", "period T [s]", "frequency f [Hz]", "w [rad/s]", "mass ratio X", "mass ratio Y", "mass ratio Z", "cumulative X", "cumulative Y", "cumulative Z",
                               "Gamma X", "Gamma Y", "Gamma Z"],
                              [[k + 1, float(md.period[k]), float(md.freq[k]), float(md.omega[k])] + [float(md.ratio[d][k]) for d in "XYZ"] +
                               [float(md.cum_ratio[d][k]) for d in "XYZ"] + [float(md.gamma[d][k]) for d in "XYZ"] for k in range(md.n_modes)])
    if project.rsa_info:
        T["ResponseSpectrum"] = (["direction", "modes", "mass ratio of the modes", f"unscaled CQC base shear [{u.label('force')}]", "scale factor", f"base shear [{u.label('force')}]"],
                                 [[d, i.n_modes, i.mass_ratio, u.to_display("force", i.base_shear_unscaled), i.scale_factor, u.to_display("force", i.base_shear)]
                                  for d, i in project.rsa_info.items()])
    return T


def _result_tables(project):
    model, T, u = project.model, {}, project.units
    cres = project.combo_results or {f"Case {k}: {project.model.cases[k].name}": r for k, r in project.case_results.items()}
    if not cres:
        T = _modal_tables(project)
        if not T:
            raise ValueError("no results: solve the model first")
        return T
    H = u.header
    rows = []
    for k, nm in enumerate(("UX", "UY", "UZ", "RX", "RY", "RZ")):
        q = "small_length" if k < 3 else "rotation"
        for n, env in C.displacement_envelope(cres, k).items():
            rows.append([n, nm, u.to_display(q, env["max"]), env["max_combo"], u.to_display(q, env["min"]), env["min_combo"]])
    T["Displacements"] = (["node", "dof", f"max [{u.label('small_length')} | rad]", "max combo", "min", "min combo"], rows)
    rows = []
    for k, nm in enumerate(("Fx", "Fy", "Fz", "Mx", "My", "Mz")):
        q = "force" if k < 3 else "moment"
        for n, env in C.reaction_envelope(cres, k).items():
            rows.append([n, nm, u.to_display(q, env["max"]), env["max_combo"], u.to_display(q, env["min"]), env["min_combo"]])
    T["Reactions"] = (["node", "component", f"max [{u.label('force')} | {u.label('moment')}]", "max combo", "min", "min combo"], rows)
    rows = []
    for qn in ("N", "Vy", "Vz", "T", "My", "Mz"):
        q = "force" if qn in ("N", "Vy", "Vz") else "moment"
        env = C.envelope(cres, qn)
        for mid, e in env.items():
            i, j = int(np.argmax(e["max"])), int(np.argmin(e["min"]))
            rows.append([mid, qn, u.to_display(q, float(e["max"][i])), u.to_display("length", float(e["x"][i])), e["max_combo"][i],
                         u.to_display(q, float(e["min"][j])), u.to_display("length", float(e["x"][j])), e["min_combo"][j]])
    T["MemberForces"] = (["member", "quantity", f"max [{u.label('force')} | {u.label('moment')}]", H("x at max", "length"), "max combo", "min", H("x at min", "length"), "min combo"], rows)
    if project.checks:
        T["CodeCheck"] = (["member", "group", "section", "supported", "unity", "result", "governing", "combination"],
                          [[mid, model.members[mid].group, c.section, c.supported, c.unity, c.result, c.governing, c.governing_combo] for mid, c in project.checks.items()])
    T.update(_modal_tables(project))
    if model.levels:
        res = next(iter(cres.values()))
        T["StoryDrift"] = (["level", H("y", "length"), H("displacement", "small_length"), H("interstory", "small_length"), "drift ratio"],
                           [[r["level"], u.to_display("length", r["y"]), u.to_display("small_length", r["displacement"]), u.to_display("small_length", r["interstory"]),
                             r["drift_ratio"]] for r in C.story_drifts(model, res, "X")])
    return T


def export_model_excel(model, path, units=None):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Info"
    for r in (["Golden Gate solver model"], ["name", model.name], ["dimension", model.dimension], ["units", repr(_units(units)) + " (the solver itself works in m, kN, kPa)"],
              ["exported", datetime.datetime.now().isoformat(timespec="seconds")], [], ["assumptions"]) + tuple([a] for a in model.assumptions):
        ws.append(list(r))
    for name, (hdr, rows) in _model_tables(model, units).items():
        w = wb.create_sheet(name)
        w.append(hdr)
        for r in rows:
            w.append(list(r))
    wb.save(path)
    return path


def export_results_excel(project, path):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "Info"
    wb.active.append(["Results export", project.model.name])
    wb.active.append(["method", project.method])
    wb.active.append(["display units", repr(project.units)])
    wb.active.append(["results are", "STALE" if project.is_stale() else "current"])
    for name, (hdr, rows) in _result_tables(project).items():
        w = wb.create_sheet(name)
        w.append(hdr)
        for r in rows:
            w.append([(v.item() if hasattr(v, "item") else v) for v in r])
    wb.save(path)
    return path


def export_results_csv(project, folder):
    os.makedirs(folder, exist_ok=True)
    out = []
    for name, (hdr, rows) in _result_tables(project).items():
        p = os.path.join(folder, f"{name}.csv")
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(hdr)
            w.writerows(rows)
        out.append(p)
    return out


# ============================================================================= DXF (ASCII R12)
def export_dxf(model, path):
    pts = lambda n: (n.x, n.y, 0.0) if model.dimension == "2D" else (n.x, -n.z, n.y)       # 3D: CAD Z is up
    groups = sorted({m.group or "MEMBER" for m in model.members.values()})
    L = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "6", "0", "ENDSEC",
         "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", str(len(groups) + 2)]
    for g in groups + ["NODES", "SUPPORTS"]:
        L += ["0", "LAYER", "2", g, "70", "0", "62", str(DXF_COLORS.get(g, 7)), "6", "CONTINUOUS"]
    L += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for m in model.members.values():
        a, b = pts(model.nodes[m.i]), pts(model.nodes[m.j])
        L += ["0", "LINE", "8", m.group or "MEMBER", "10", f"{a[0]:.4f}", "20", f"{a[1]:.4f}", "30", f"{a[2]:.4f}", "11", f"{b[0]:.4f}", "21", f"{b[1]:.4f}", "31", f"{b[2]:.4f}"]
    for n in model.nodes.values():
        a = pts(n)
        layer = "SUPPORTS" if n.id in model.supports else "NODES"
        L += ["0", "POINT", "8", layer, "10", f"{a[0]:.4f}", "20", f"{a[1]:.4f}", "30", f"{a[2]:.4f}"]
    L += ["0", "ENDSEC", "0", "EOF"]
    with open(path, "w", encoding="ascii", errors="replace") as f:
        f.write("\n".join(L) + "\n")
    return path


# ============================================================================= flat file (export + import)
def _j(o):
    if hasattr(o, "item"):
        return o.item()
    raise TypeError(f"not serialisable: {type(o)}")


def _dump(o):
    return json.dumps(o, default=_j)


def export_flat_file(model, path):
    o = ["# GG FLAT FILE v1  (units m, kN, kPa, degC; Y up). Fields are separated by '|'.", f"NAME|{model.name}", f"DIMENSION|{model.dimension}"]
    for m in model.materials.values():
        o.append("MATERIAL|" + _dump([m.label, m.category, m.E, m.G, m.nu, m.alpha, m.gamma, m.fy, m.fu, m.source]))
    for s in model.sections.values():
        o.append("SECTION|" + _dump(s.__dict__))
    for n in model.nodes.values():
        o.append(f"NODE|{n.id}|{float(n.x)!r}|{float(n.y)!r}|{float(n.z)!r}")
    for m in model.members.values():
        o.append("MEMBER|" + _dump({k: (list(v) if isinstance(v, tuple) else v) for k, v in m.__dict__.items()}))
    for s in model.supports.values():
        o.append("SUPPORT|" + _dump({k: (list(v) if isinstance(v, tuple) else v) for k, v in s.__dict__.items()}))
    for l in model.links:
        o.append("LINK|" + _dump({k: (list(v) if isinstance(v, tuple) else v) for k, v in l.__dict__.items()}))
    for k, v in model.prestress.items():
        o.append(f"PRESTRESS|{k}|{float(v)!r}")
    for c in model.cases.values():
        o.append("CASE|" + _dump({k: v for k, v in c.__dict__.items() if k != "loads"}))
        for l in c.loads:
            o.append(f"LOAD|{c.id}|" + _dump(l.__dict__))
    for c in model.combinations:
        o.append("COMBO|" + _dump(c.__dict__))
    for g in model.dead_state_release_groups:
        o.append(f"DEADRELEASE|{g}")
    for g in model.dead_state_release_torsion_groups:
        o.append(f"DEADRELEASETORSION|{g}")
    o.append("DESIGNPARAMS|" + _dump(model.design_params))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(o) + "\n")
    return path


def import_flat_file(path):
    from .model3d import Member, Support, Link
    m = Model3D()
    kinds = {"nodal": NodalLoad, "udl": MemberDistributedLoad, "point": MemberPointLoad, "temperature": TemperatureLoad}
    tup = lambda d, keys: {**d, **{k: tuple(d[k]) for k in keys if k in d}}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            tag, _, rest = line.partition("|")
            if tag == "NAME":
                m.name = rest
            elif tag == "DIMENSION":
                m.dimension = rest
            elif tag == "MATERIAL":
                a = json.loads(rest)
                m.materials[a[0]] = MaterialProps(a[0], a[1], *map(float, a[2:9]), source=a[9])
            elif tag == "SECTION":
                s = SectionProps(**json.loads(rest))
                m.sections[s.label] = s
            elif tag == "NODE":
                a = rest.split("|")
                m.add_node(int(a[0]), float(a[1]), float(a[2]), float(a[3]))
            elif tag == "MEMBER":
                d = tup(json.loads(rest), ("release_i", "release_j"))
                m.members[d["id"]] = Member(**d)
            elif tag == "SUPPORT":
                d = tup(json.loads(rest), ("restraint", "spring"))
                m.supports[d["node"]] = Support(**d)
            elif tag == "LINK":
                d = tup(json.loads(rest), ("dofs",))
                m.links.append(Link(**d))
            elif tag == "PRESTRESS":
                a = rest.split("|")
                m.prestress[int(a[0])] = float(a[1])
            elif tag == "CASE":
                d = json.loads(rest)
                m.cases[d["id"]] = LoadCase(**d)
            elif tag == "LOAD":
                cid, _, js = rest.partition("|")
                d = json.loads(js)
                m.cases[int(cid)].loads.append(kinds[d["kind"]](**d))
            elif tag == "COMBO":
                m.combinations.append(LoadCombination(**json.loads(rest)))
            elif tag == "DEADRELEASE":
                m.dead_state_release_groups.append(rest)
            elif tag == "DEADRELEASETORSION":
                m.dead_state_release_torsion_groups.append(rest)
            elif tag == "DESIGNPARAMS":
                m.design_params = json.loads(rest)
    m.revision = 1
    return m


# ============================================================================= reports
def export_report_html(project, path, include_members=None):
    from .report import full_report
    with open(path, "w", encoding="utf-8") as f:
        f.write(full_report(project, include_members))
    return path


def export_member_report_html(project, mid, path, expanded=True, loading="Envelope"):
    from .report import member_report
    with open(path, "w", encoding="utf-8") as f:
        f.write(member_report(project, mid, expanded=expanded, svg_mode="inline", loading=loading)[0])
    return path


def export_report_pdf(project, path):
    """Text calculation report as a vector PDF (summary, load cases, combinations, code-check list)."""
    pdf = Pdf(project.model.name)
    lines = [f"CALCULATION REPORT - {project.model.name}", f"Generated {datetime.datetime.now():%Y-%m-%d %H:%M}   dimension {project.model.dimension}   "
             f"units m, kN, kPa   results {'STALE' if project.is_stale() else 'current'}", "", "ASSUMPTIONS"]
    for a in project.model.assumptions:
        lines += textwrap.wrap("- " + a, 150)
    lines += ["", "LOAD CASES"] + [f"{c.id:>4}  {c.category:<3} {c.name}" + ("   [UNVERIFIED CODE CONSTANTS]" if not c.verified else "") for c in project.model.cases.values()]
    lines += ["", f"COMBINATIONS ({len(project.combo_table)})"] + [f"{t['label'][:70]:<72} {t['method']:<8} " + ", ".join(f"{v:g}x{k}" for k, v in t["factors"].items())[:60] for t in project.combo_table[:60]]
    if project.checks:
        s = CC.summary(project.checks)
        lines += ["", f"CODE CHECK {project.method}: {s['checked']} checked, {s['pass']} pass, {s['fail']} fail, max unity {s['max_unity']:.2f}", "member  group            section                    unity  governing"]
        for c in sorted((c for c in project.checks.values() if c.supported), key=lambda c: -c.unity)[:40]:
            lines.append(f"{c.member:<7} {project.model.members[c.member].group:<16} {c.section[:26]:<26} {c.unity:5.2f}  {c.governing}")
    lines += ["", "Simplifications: linear small-displacement analysis about the dead-load shape; NSCP 2015 constants UNVERIFIED; AISC 360-10 check with K=1, Lb=L."]
    per = 62
    for k in range(0, len(lines), per):
        pg = pdf.add_page((595.28, 841.89))
        y = 800
        for ln in lines[k:k + per]:
            pg.text(36, y, ln[:118], 7.5, bold=ln.isupper())
            y -= 12
        pg.text(36, 20, f"Page {k // per + 1}", 7)
    return pdf.save(path)


# ============================================================================= drawing set (vector PDF)
def _bounds(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), max(xs), min(ys), max(ys)


class _Map:
    def __init__(self, box, data):
        x0, y0, w, h = box
        xmin, xmax, ymin, ymax = data
        self.s = min(w / max(xmax - xmin, 1e-9), h / max(ymax - ymin, 1e-9))
        self.ox, self.oy = x0 + (w - (xmax - xmin) * self.s) / 2 - xmin * self.s, y0 + (h - (ymax - ymin) * self.s) / 2 - ymin * self.s

    def __call__(self, x, y):
        return self.ox + x * self.s, self.oy + y * self.s


def _title_block(pg, project, sheet, title, scale_txt, total):
    W, H = pg.w, pg.h
    pg.rect(20, 20, W - 40, H - 40, width=1.5)
    bx, by, bw, bh = W - 330, 20, 310, 78
    pg.rect(bx, by, bw, bh, fill=(1, 1, 1), width=1)
    pg.text(bx + 8, by + bh - 16, "GOLDEN GATE BRIDGE - STRUCTURAL ANALYSIS", 8.5, bold=True)
    pg.text(bx + 8, by + bh - 31, f"Sheet {sheet}/{total}: {title}", 8)
    pg.text(bx + 8, by + bh - 45, f"Scale: {scale_txt}    Units: m, kN    Model: {project.model.dimension}", 7.5)
    pg.text(bx + 8, by + bh - 59, f"Date {datetime.date.today()}   Status: ANALYSIS MODEL - NOT FOR CONSTRUCTION", 7)
    pg.text(bx + 8, by + 8, "Model/analysis drawing: requires designed detailing before construction use.", 6.5)


def export_drawing_set_pdf(project, path):
    model = project.model
    pdf = Pdf(model.name)
    total = 5 + (1 if project.combo_results else 0)
    zs = [n.z for n in model.nodes.values()]
    zsel = max(zs)
    plane = {i for i, n in model.nodes.items() if abs(n.z - zsel) < 1e-6}
    bridge = getattr(model, "bridge", None)
    # ---- S-01 notes + legend
    pg = pdf.add_page(A3)
    pg.text(60, A3[1] - 70, "S-01  GENERAL NOTES AND LEGEND", 16, bold=True)
    y = A3[1] - 110
    for a in ["Units: m, kN, kPa. Global Y up. " + f"Analysis dimension: {model.dimension}.", "Linear small-displacement analysis about the dead-load design shape; cables/hangers tension-stiffened."] + model.assumptions:
        for ln in textwrap.wrap("- " + a, 140):
            pg.text(60, y, ln, 8.5)
            y -= 12
    y -= 10
    pg.text(60, y, "LEGEND", 11, bold=True)
    for k, (g, col) in enumerate(GROUP_COLORS.items()):
        pg.line(60, y - 22 - 16 * k, 110, y - 22 - 16 * k, 3, col)
        pg.text(120, y - 25 - 16 * k, g, 8.5)
    _title_block(pg, project, "S-01", "General notes", "NTS", total)
    # ---- S-02 elevation
    pg = pdf.add_page(A3)
    pts = [(model.nodes[i].x, model.nodes[i].y) for i in plane]
    xmin, xmax, ymin, ymax = _bounds(pts)
    mp = _Map((70, 130, A3[0] - 140, A3[1] - 230), (xmin, xmax, ymin - 5, ymax + 20))
    for m in model.members.values():
        if m.i in plane and m.j in plane:
            a, b = mp(model.nodes[m.i].x, model.nodes[m.i].y), mp(model.nodes[m.j].x, model.nodes[m.j].y)
            pg.line(*a, *b, 1.4 if m.group in ("Tower", "MainCable") else 0.6, GROUP_COLORS.get(m.group, (0, 0, 0)))
    towers = sorted({round(model.nodes[i].x, 3) for i in plane if any(model.members[k].group == "Tower" and i in (model.members[k].i, model.members[k].j) for k in model.members)})
    for gi, x in enumerate([xmin] + towers + [xmax]):                    # grid lines + bubbles
        a = mp(x, ymin - 5)
        pg.line(a[0], a[1], a[0], mp(x, ymax + 20)[1], 0.4, (0.5, 0.5, 0.5), dash=(6, 3))
        pg.circle(a[0], a[1] - 18, 9, fill=(1, 1, 1)); pg.text(a[0], a[1] - 21, chr(65 + gi), 8, True, anchor="c")
    deck_y = [model.nodes[i].y for i in plane if any(model.members[k].group == "Deck" and i in (model.members[k].i, model.members[k].j) for k in model.members)]
    ys_levels = sorted({round(ymin, 2), round(ymax, 2)} | ({round(float(np.median(deck_y)), 2)} if deck_y else set()))
    for yv in ys_levels:
        a, b = mp(xmin, yv), mp(xmax, yv)
        pg.line(a[0] - 40, a[1], a[0] - 10, a[1], 0.6)
        pg.text(a[0] - 42, a[1] + 2, f"EL {yv:.1f}", 7, anchor="r")
    ydim = mp(0, ymin - 5)[1] - 45
    xs = [xmin] + towers + [xmax]
    for x0, x1 in zip(xs[:-1], xs[1:]):
        a, b = mp(x0, 0), mp(x1, 0)
        pg.line(a[0], ydim, b[0], ydim, 0.6); pg.text((a[0] + b[0]) / 2, ydim + 4, f"{x1 - x0:.1f} m", 8, anchor="c")
    for m in model.members.values():
        if m.group == "Tower" and m.i in plane and m.j in plane:
            c = mp((model.nodes[m.i].x + model.nodes[m.j].x) / 2, (model.nodes[m.i].y + model.nodes[m.j].y) / 2)
            pg.text(c[0] + 6, c[1], f"M{m.id}", 6)
    _title_block(pg, project, "S-02", "Elevation (X-Y) - members and levels", f"1:{(xmax - xmin) * 1000 / ((A3[0] - 140) / 2.8346):.0f} (A3)", total)
    # ---- S-03 plan (3D) or deck cross-section schematic (2D)
    pg = pdf.add_page(A3)
    if model.dimension == "3D":
        pts = [(n.x, n.z) for n in model.nodes.values()]
        xmin3, xmax3, zmin, zmax = _bounds(pts)
        mp = _Map((70, 130, A3[0] - 140, A3[1] - 230), (xmin3, xmax3, zmin * 3, zmax * 3))
        for m in model.members.values():
            a, b = mp(model.nodes[m.i].x, model.nodes[m.i].z), mp(model.nodes[m.j].x, model.nodes[m.j].z)
            pg.line(*a, *b, 0.7, GROUP_COLORS.get(m.group, (0, 0, 0)))
        scale_txt = "NTS"
        title = "Plan (X-Z): deck planes, floor beams, lateral bracing"
    else:
        P = getattr(bridge, "params", None)
        zp, D = (P.plane_z, P.truss_depth) if P else (13.7, 7.62)
        mp = _Map((70, 130, A3[0] - 140, A3[1] - 230), (-zp * 1.6, zp * 1.6, -D * 1.5, D * 1.8))
        for sx in (-1, 1):
            pg.rect(*mp(sx * zp - 0.4, -D), 0.8 * mp.s, D * mp.s, fill=(0.95, 0.85, 0.8), width=0.8)
            pg.circle(*mp(sx * zp, D * 1.4), 4, fill=(0.85, 0.45, 0.05))
        pg.line(*mp(-zp, 0), *mp(zp, 0), 3, (0.15, 0.15, 0.15))
        pg.text(mp(0, -D * 1.3)[0], mp(0, -D * 1.3)[1], f"Typical deck section (schematic): planes {2 * zp:.1f} m apart, stiffening truss depth {D:.2f} m", 9, anchor="c")
        scale_txt, title = "NTS", "Typical deck section (2D model lumps both planes)"
    _title_block(pg, project, "S-03", title, scale_txt, total)
    # ---- S-04 tower transverse elevation
    pg = pdf.add_page(A3)
    tl = [m for m in model.members.values() if m.group in ("Tower", "TowerBrace")]
    if model.dimension == "3D" and tl:
        left = min(n.x for n in model.nodes.values() if any(k.group == "Tower" and n.id in (k.i, k.j) for k in model.members.values()))
        sel = {i for i, n in model.nodes.items() if abs(n.x - left) < 1e-6}
        pts = [(model.nodes[i].z, model.nodes[i].y) for i in sel]
        a0, a1, b0, b1 = _bounds(pts)
        mp = _Map((200, 120, A3[0] - 400, A3[1] - 220), (a0 - 5, a1 + 5, b0, b1 + 5))
        for m in tl:
            if m.i in sel and m.j in sel:
                a, b = mp(model.nodes[m.i].z, model.nodes[m.i].y), mp(model.nodes[m.j].z, model.nodes[m.j].y)
                pg.line(*a, *b, 2.0 if m.group == "Tower" else 0.8, GROUP_COLORS[m.group])
        txt = "Tower portal frame (transverse): legs, four portal struts, X-braced bays below the deck"
    else:
        txt = "Tower elevation requires the 3D model (2D model lumps the two legs)"
    pg.text(70, A3[1] - 70, "S-04  " + txt, 12, bold=True)
    _title_block(pg, project, "S-04", "Tower elevation", "NTS", total)
    # ---- S-05 member schedule
    pg = pdf.add_page(A3)
    pg.text(70, A3[1] - 70, "S-05  MEMBER SCHEDULE (section-size references)", 14, bold=True)
    take = {}
    for m in model.members.values():
        L = model.member_length(m)
        d = take.setdefault((m.group, m.section, m.material), [0, 0.0])
        d[0] += 1; d[1] += L
    y = A3[1] - 110
    pg.text(70, y, "GROUP", 8, True); pg.text(220, y, "SECTION", 8, True); pg.text(520, y, "MATERIAL", 8, True); pg.text(680, y, "COUNT", 8, True); pg.text(750, y, "TOTAL LENGTH [m]", 8, True)
    for (g, s, mat), (n, L) in sorted(take.items()):
        y -= 14
        pg.text(70, y, g, 8); pg.text(220, y, s, 8); pg.text(520, y, mat, 8); pg.text(680, y, str(n), 8); pg.text(750, y, f"{L:,.1f}", 8)
        if y < 70:
            break
    _title_block(pg, project, "S-05", "Member schedule", "NTS", total)
    # ---- S-06 analysis result: deflected shape
    if project.combo_results:
        pg = pdf.add_page(A3)
        key = next((k for k in project.combo_results if "L" in k and "1.2D" in k), next(iter(project.combo_results)))
        res = project.combo_results[key]
        pts = [(model.nodes[i].x, model.nodes[i].y) for i in plane]
        xmin, xmax, ymin, ymax = _bounds(pts)
        mp = _Map((70, 130, A3[0] - 140, A3[1] - 260), (xmin, xmax, ymin - 5, ymax + 20))
        umax = max(abs(res.disp[i][1]) for i in plane) or 1.0
        sc = 0.04 * (xmax - xmin) / umax / 4
        for m in model.members.values():
            if m.i in plane and m.j in plane:
                a, b = mp(model.nodes[m.i].x, model.nodes[m.i].y), mp(model.nodes[m.j].x, model.nodes[m.j].y)
                pg.line(*a, *b, 0.4, (0.7, 0.7, 0.7))
                da = mp(model.nodes[m.i].x + sc * res.disp[m.i][0], model.nodes[m.i].y + sc * res.disp[m.i][1])
                db = mp(model.nodes[m.j].x + sc * res.disp[m.j][0], model.nodes[m.j].y + sc * res.disp[m.j][1])
                pg.line(*da, *db, 0.8, (0.8, 0.1, 0.1))
        pg.text(70, A3[1] - 70, f"S-06  DEFORMED SHAPE: {key[:80]}  (magnified x{sc:.0f}, max |uy| = {umax * 1000:.0f} mm)", 11, bold=True)
        _title_block(pg, project, "S-06", "Analysis result", "NTS", total)
    return pdf.save(path)
